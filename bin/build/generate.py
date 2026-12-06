#!/usr/bin/env python3
"""
generate.py - baut aus product.toml + probe.json + common/ ein
fertiges opsi-Quellverzeichnis unter build/<id>/.

Laeuft auf dem Ubuntu-24.04-opsi-Server. Braucht nichts ausser der
Standardbibliothek von Python 3.11+ (tomllib).

Aufruf:  python3 bin/build/generate.py <repo-root> <produkt-id>
Ausgabe: der Pfad des erzeugten Build-Verzeichnisses auf stdout.
"""

import base64
import json
import ntpath
import os
import re
import shutil
import stat
import sys
import tempfile
import tomllib

# =====================================================================
# Die Wahrheit ueber die Installertypen - einzige Stelle im ganzen
# Projekt, an der Silent-Schalter stehen.
# ---------------------------------------------------------------------
# install        Kommandozeile fuer die Installation. Platzhalter:
#                {installer}      %ScriptPath%\files\<datei>
#                {log}            %opsiLogDir%\<produkt>.installer.log
#                {msi_properties} aus install.msiProperties
#                {command}        aus install.command
# runtime_args   Bestandteile, die erst auf dem Client feststehen und
#                dort angehaengt werden:
#                  addlocal    Feature-Auswahl als ADDLOCAL=...
#                  setuptype   Inno-Setup-Typ als /TYPE=... - siehe
#                              resolve_setup_type()
#                  components  Inno-Komponenten als /COMPONENTS="..."
#                  tasks       Inno-Aufgaben als /TASKS="..." - oder
#                              /MERGETASKS="!a,!b", wenn ausdruecklich
#                              keine laufen soll; siehe resolve_tasks()
#                  transform   TRANSFORMS="..." fuer eine MST-Datei
#                  extra       install.args unveraendert
# uninstall_args Zusatz hinter dem UninstallString aus der Registry.
#                Leer bei MSI: dort wird ueber den ProductCode entfernt.
# reboot_codes   Exitcodes, die keinen Fehler bedeuten, sondern einen
#                angeforderten Neustart. Vorgabe (3010, 1641) - die
#                Windows-Installer-Codes, die fuer fast jeden Typ gelten.
# skip_codes     Exitcodes, die "es gab nichts zu tun" bedeuten. Kein
#                Fehler, aber auch kein Vollzug - wird als Warnung
#                protokolliert.
#
# Die folgenden vier Schluessel haben eine Vorgabe und stehen nur bei
# den Typen, die davon abweichen:
#
# needs_installer   ob es ueberhaupt eine Installerdatei gibt (Vorgabe
#                   ja; "files" rollt nur payload/ aus).
# copy_source_dir   ob das GANZE products/<id>/files/ ins Paket kommt
#                   statt nur der einen Installerdatei. Gebraucht fuer
#                   Windows-Updates: DISM loest die Checkpoint-Kette
#                   auf, indem es im Verzeichnis der Zieldatei nach den
#                   noetigen Vorgaengern sucht.
# detect_mode       die VORGABE dafuer, wie erkannt wird, ob schon
#                   installiert ist. Nur eine Vorgabe: das letzte Wort
#                   hat [detect] in product.toml, siehe
#                   resolve_detect_mode(). Ein .msu kann ein
#                   Kumulativupdate sein (Windows-Buildnummer) oder ein
#                   .NET-Rollup (die aendert es gar nicht) - der Typ der
#                   Datei sagt darueber nichts aus.
# reboot_style      "end"       ExitWindows /Reboot am Skriptende; opsi
#                               verbucht das Produkt als erledigt.
#                   "immediate" ExitWindows /ImmediateReboot; der
#                               ActionRequest bleibt stehen, das Skript
#                               laeuft nach dem Neustart erneut. Nur so
#                               laesst sich nachweisen, dass ein erst
#                               beim Booten wirksames Update ankam.
# version_required  ob [source] version in product.toml stehen MUSS,
#                   weil sich aus der Datei keine lesen laesst.
# removable         ob sich das Produkt ueberhaupt entfernen laesst.
#                   Vorgabe ja. Ein Windows-Update und eine geflashte
#                   Firmware lassen sich nur einspielen, nie
#                   zurueckziehen. Auch das ist nur eine Vorgabe:
#                   [uninstall] possible in product.toml entscheidet.
#                   Daraus folgt die Vorbelegung fuer
#                   [install] overinstall - siehe
#                   resolve_overinstall(): was sich nicht entfernen
#                   laesst, wird beim Aktualisieren ueberinstalliert.
# removal_note      Begruendung, die im Log steht, wenn jemand es doch
#                   versucht. [uninstall] note uebersteuert sie.
# environment       ob [install] environment bei diesem Typ wirken kann.
#                   Vorgabe ja. Nein dort, wo die eigentliche Arbeit
#                   nicht im aufgerufenen Prozess geschieht - siehe
#                   environment_entries().
# environment_note  Begruendung dafuer, steht in der Fehlermeldung.
#
# Und fuenf, die nur einzelne Typen brauchen:
#
# label             Klartextname fuer die Oberflaeche, wo der Schluessel
#                   allein nichts sagt ("treiberpaket").
# ok_codes          Exitcodes, die bei diesem Typ IMMER Erfolg bedeuten -
#                   zusaetzlich zu [install] exitCodesOk. Was ein Code
#                   heisst, haengt am Installer; stuende er nur in der
#                   product.toml, fehlte er in jeder aelteren Datei.
# code_notes        {code: text}: was ein Erfolgscode hier bedeutet. Steht
#                   am Client im Log neben dem Code - "259" allein sagt
#                   niemandem, dass bloss das Geraet nicht steckt.
# detect_command    Vorlage fuer [detect] versionCommand, solange in
#                   product.toml keiner steht. {installer_name} wird durch
#                   den Dateinamen ersetzt.
# uninstall_script  PowerShell, mit der sich der Typ entfernen laesst,
#                   solange [uninstall] command leer ist. Laeuft als
#                   -EncodedCommand, siehe encoded_powershell().
# overinstall       Vorgabe fuer [install] overinstall, wo sie nicht aus
#                   "removable" folgt.
#
# copy_source_dir kennt neben True (alle Dateien neben der Installerdatei)
# den Wert "tree": dann kommen auch die Unterordner mit.
#
# WICHTIG - siehe check_no_variables(): der gerenderte Aufruf darf
# ausschliesslich Konstanten (%ScriptPath%, %opsiLogDir%) und Literale
# enthalten, niemals opsi-script-Variablen ($...$). opsi-script ersetzt
# Variablen in einem einzigen Durchgang; eine Variable innerhalb eines
# Variablenwertes bliebe unersetzt stehen - und zwar still, denn die
# Kommandozeile saehe im Log fast richtig aus.
#
# Einen neuen Typ aufnehmen heisst: hier einen Eintrag ergaenzen.
# Beispiel fuer WiX-/Burn-Bundles, falls einmal gebraucht:
#   "wix": {
#       "install": '"{installer}" /quiet /norestart',
#       "runtime_args": ("extra",),
#       "uninstall_args": "/uninstall /quiet /norestart",
#   },
# Vorsicht bei SetupFactory, InstallAware und Wise: deren Silent-Modus
# funktioniert nur, wenn der Hersteller ihn beim Bauen aktiviert hat.
# =====================================================================

INSTALLER_TYPES = {
    "msi": {
        "install": 'msiexec /i "{installer}" /qn /norestart /l*v "{log}"{msi_properties}',
        "runtime_args": ("addlocal", "transform", "extra"),
        "uninstall_args": "",
        "environment": False,
        "environment_note": "Windows Installer arbeitet die Installation im "
                            "Dienst ab, nicht im aufgerufenen Prozess - laut "
                            "Microsoft wird die Execute-Sequenz \"in the "
                            "installer service\" verarbeitet. Dort kommen "
                            "Umgebungsvariablen des Aufrufs nicht an. "
                            "Einstellungen gehoeren als Eigenschaft nach "
                            "msiProperties.",
    },
    "advancedmsi": {
        "install": '"{installer}" /exenoui /qn /norestart{msi_properties}',
        "runtime_args": ("addlocal", "extra"),
        "uninstall_args": "/exenoui /qn /norestart",
        "environment": False,
        "environment_note": "Windows Installer arbeitet die Installation im "
                            "Dienst ab, nicht im aufgerufenen Prozess - laut "
                            "Microsoft wird die Execute-Sequenz \"in the "
                            "installer service\" verarbeitet. Dort kommen "
                            "Umgebungsvariablen des Aufrufs nicht an. "
                            "Einstellungen gehoeren als Eigenschaft nach "
                            "msiProperties.",
    },
    "inno": {
        "install": '"{installer}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /LOG="{log}"',
        "runtime_args": ("setuptype", "components", "tasks", "extra"),
        "uninstall_args": "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART",
    },
    "nsis": {
        "install": '"{installer}" /S',
        "runtime_args": ("extra",),
        "uninstall_args": "/S",
    },
    "installshield": {
        "install": '"{installer}" /s /w /v"/qn REBOOT=ReallySuppress"',
        "runtime_args": ("extra",),
        "uninstall_args": "/s",
    },
    # InstallShield PackageForTheWeb: ein Selbstentpacker, der eine
    # komplette InstallShield-Installation umschliesst. Er packt in ein
    # temporaeres Verzeichnis aus und startet das setup.exe darin.
    #
    # Der entscheidende Unterschied zu "installshield": /v kennt dieser
    # Entpacker NICHT. Sein /s macht nur ihn selbst still - Revenera
    # schreibt dazu ausdruecklich "this does not necessarily mean that
    # the underlying setup.exe will run silently". Schalter fuer das
    # innere setup.exe muessen hinter /a stehen.
    #
    # Deshalb steht /s hier zweimal: das erste fuer den Entpacker, das
    # zweite - hinter /a - fuer die Installation. Mit dem Aufruf von
    # "installshield" liefe der Entpacker still und danach ginge das
    # Installationsfenster auf.
    #
    # Erkennbar an der Zeichenkette "PackageForTheWeb" im Stub; probe.py
    # unterscheidet die beiden Bauarten daran.
    "installshield-pftw": {
        "install": '"{installer}" /s /a /s /v"/qn REBOOT=ReallySuppress"',
        "runtime_args": ("extra",),
        "uninstall_args": "/s",
    },
    "generic": {
        "install": "{command}",
        "runtime_args": (),
        "uninstall_args": "",
    },
    # Eine EXE, die von sich aus still laeuft und keine Schalter nimmt:
    # Defender-Signaturen (mpam-fe.exe), die Defender-Plattform, manche
    # Treiberpakete. Aufgerufen wird schlicht die Datei.
    #
    # Warum nicht "generic": dort ist [install] command Pflicht, und der
    # Eintrag waere jedes Mal derselbe - nur der Dateiname aendert sich.
    # Ein eigener Typ nimmt die Pflicht weg und macht in der Auswahl
    # sichtbar, dass es diesen Fall gibt.
    #
    # Der Name meint NICHT "selbstentpackend" - das sind Inno- und
    # NSIS-Installer auch. Gemeint ist: laeuft ohne Zutun still durch.
    "selfextract": {
        "install": '"{installer}"',
        "runtime_args": ("extra",),
        "uninstall_args": "",
    },
    # Dell Update Package (DUP) - BIOS/UEFI-Firmware fuer Dell-Geraete.
    #
    # Anders als bei einem Programminstaller flasht die EXE nicht selbst:
    # sie legt die Firmware bereit, geflasht wird beim naechsten POST,
    # vor Windows. Deshalb ist der Erfolgsfall nicht 0, sondern 2
    # (REBOOT_REQUIRED) - und deshalb laeuft der Nachweis wie beim
    # Kumulativupdate in zwei Stufen: bereitstellen, neu starten, dann
    # Win32_BIOS gegen [source] version vergleichen (detect_mode "bios").
    # Unmittelbar nach dem Bereitstellen meldet Win32_BIOS noch die alte
    # Version.
    #
    # Kein /r. Damit startete der DUP neu, waehrend opsi-script noch
    # laeuft: das Skript wuerde mitten im Lauf beendet, opsi bekaeme kein
    # Ergebnis, niemand pruefte nach, und andere Produkte in derselben
    # Warteschlange wuerden mit unterbrochen. Den Neustart loest das
    # Framework aus, gesteuert ueber die Property reboot_policy: "allow"
    # startet sofort neu und prueft danach, "suppress" ueberlaesst das
    # Flashen dem naechsten Neustart des Anwenders.
    #
    # Code 5 (QUAL_HARD_ERROR) heisst: das DUP passt nicht zu diesem
    # Modell. Es bricht dann ab, ohne zu flashen, und laesst sich laut
    # Dell auch mit /f nicht dazu ueberreden. Eine versehentliche
    # Zuweisung an das falsche Geraet scheitert also gefahrlos - und wird
    # als Fehler gemeldet, nicht als uebersprungen.
    #
    # version_required: probe.py liest aus der EXE die Version des
    # DUP-Rahmens, nicht die des BIOS. Die BIOS-Version steht auf der
    # Dell-Downloadseite und gehoert nach [source] version.
    #
    # NOCH ZU KLAEREN, siehe docs/dell-bios-updates.md:
    #   - ob bei gesetztem BIOS-Administratorkennwort "/p=" noetig ist
    #     (Code 7) und ob die Abfrage stattdessen beim POST erscheint
    "delldup": {
        "install": '"{installer}" /s /l="{log}"',
        "runtime_args": ("extra",),
        "uninstall_args": "",       # ein BIOS laesst sich nicht deinstallieren
        "reboot_codes": (2, 6, 14),
        "skip_codes": (3,),
        "detect_mode": "bios",
        "reboot_style": "immediate",
        "version_required": True,
        "removable": False,
        "removal_note": "Eine geflashte Firmware laesst sich nicht "
                        "zurueckrollen. Der einzige Weg zurueck ist, ein "
                        "aelteres Dell Update Package einzuspielen - und ob "
                        "der Hersteller das zulaesst, entscheidet er, nicht "
                        "dieses Framework.",
    },
    # Windows-Update-Paket (.msu) - Kumulativupdates, .NET-Rollups.
    #
    # DISM statt wusa.exe, aus drei Gruenden:
    #
    #   1. Nur DISM loest die Checkpoint-Kette auf. Seit Windows 11 24H2
    #      kann ein Kumulativupdat ein Vorgaenger-Update voraussetzen.
    #      Microsoft dazu in der DISM-Referenz: "call /Add-Package with
    #      the target cumulative update. The folder from -PackagePath
    #      will be used to discover and install one or more checkpoints
    #      as needed." Deshalb copy_source_dir - es muessen alle noetigen
    #      .msu im selben Verzeichnis liegen.
    #   2. wusa /quiet ist fuer die Deinstallation abgekuendigt.
    #   3. /Add-Package nimmt .msu auf einem LAUFENDEN System ab
    #      Windows 11 21H2. Fuer aeltere Windows waere nur der Weg ueber
    #      ein Offline-Image geblieben - hier kein Hindernis.
    #
    # Kein /Quiet-Aequivalent fuer "bereits installiert": DISM gibt in
    # dem Fall einen HRESULT zurueck (0x800f081e, CBS_E_NOT_APPLICABLE),
    # und wie opsi-script den durchreicht, ist unbekannt. Deshalb faellt
    # dieser Fall eine Stufe frueher, in Sub_ofw_decide_first_run: die
    # Buildnummer wird VOR dem Aufruf verglichen.
    #
    # NOCH ZU KLAEREN, siehe docs/windows-11-updates.md:
    #   - welchen Zahlenwert getLastExitCode fuer die DISM-HRESULTs
    #     liefert (vorzeichenbehaftet oder nicht)
    #   - ob ein zweiter Neustart noetig sein kann
    "msu": {
        "install": 'dism.exe /Online /Add-Package /PackagePath:"{installer}"'
                   ' /Quiet /NoRestart /LogPath:"{log}"',
        "runtime_args": ("extra",),
        "uninstall_args": "",       # ein Kumulativupdate wird nicht entfernt
        "reboot_codes": (3010,),
        "skip_codes": (),
        "copy_source_dir": True,
        "detect_mode": "osbuild",
        "reboot_style": "immediate",
        "version_required": True,
        "removable": False,
        # Ohne Anfuehrungszeichen formuliert: o_str() muesste sonst auf
        # einfache ausweichen, und die doppelten stuenden woertlich im Log.
        "removal_note": "Zurueckziehen liesse es sich nur von Hand: den "
                        "Paketnamen mit DISM /Online /Get-Packages ermitteln "
                        "und mit DISM /Online /Remove-Package "
                        "/PackageName:... entfernen. Achtung, der Client ist "
                        "danach nicht mehr auf dem aktuellen Patchstand.",
        "environment": False,
        "environment_note": "DISM spielt das Paket ueber die Windows-Wartung "
                            "ein. Ob Umgebungsvariablen des Aufrufs dort "
                            "ankommen, ist nicht dokumentiert.",
    },
    # Treiberpaket (.inf-Dateien) - ein Geraetetreiber, wie Windows ihn
    # selbst versteht: eine .inf, ein signierter Katalog (.cat) und die
    # Dateien dazu. Eingespielt wird nicht ueber das Setup des Herstellers,
    # sondern ueber pnputil in den Treiberspeicher von Windows.
    #
    # Anlass war der Treiber zum Brother PT-9700PC: ein WinZip-Entpacker,
    # darin ein Starter, darin ein InstallShield-InstallScript-Setup, das
    # ohne aufgezeichnete Antwortdatei nicht still laeuft und zum
    # Einstecken des Geraets auffordert. Der Treiber selbst liegt daneben
    # als gewoehnliches, von Microsoft signiertes Paket - und um den geht
    # es.
    #
    # /install: auf bereits angeschlossenen Geraeten gleich einrichten.
    # Ist keines angeschlossen, liegt der Treiber im Speicher bereit, und
    # Windows nimmt ihn, sobald das Geraet eingesteckt wird. pnputil meldet
    # das mit 259 (ERROR_NO_MORE_ITEMS) - laut Microsoft: "No devices match
    # the supplied driver or the target device is already using a better
    # or newer driver". Bei einem USB-Geraet, das gerade nicht steckt, ist
    # das der Normalfall, deshalb zaehlt 259 hier als Erfolg.
    #
    # copy_source_dir "tree": das ganze files/ samt Unterordnern. Eine INF
    # nennt ihre Dateien relativ zu sich selbst, haeufig in Unterordnern
    # je Architektur.
    #
    # Erkannt wird ueber den Treiberspeicher: gibt es dort ein Paket, das
    # aus dieser .inf entstanden ist, und in welcher Version. Der
    # veroeffentlichte Name (oem12.inf) ist auf jedem Client ein anderer,
    # der Originalname bleibt.
    #
    # overinstall: eine neuere Fassung kommt neben die alte in den
    # Speicher, Windows waehlt je Geraet die beste. Vorher entfernen hiesse,
    # ein angeschlossenes Geraet zwischendurch ohne Treiber zu lassen.
    #
    # NOCH ZU KLAEREN am ersten Client:
    #   - ob pnputil.exe aus der WinBatch-Sektion erreichbar ist. Es liegt
    #     nur im 64-Bit-Systemordner; fuer dism.exe (Typ msu) gilt dasselbe,
    #     und das laeuft.
    #   - ob Get-WindowsDriver -Online unter SYSTEM OriginalFileName und
    #     Version so liefert wie dokumentiert.
    "treiberpaket": {
        "install": 'pnputil.exe /add-driver "{installer}" /install',
        "runtime_args": ("extra",),
        "uninstall_args": "",
        "ok_codes": (259,),
        "code_notes": {
            259: "Es ist kein passendes Geraet angeschlossen, oder es nutzt "
                 "bereits einen gleich guten Treiber. Der Treiber liegt im "
                 "Treiberspeicher bereit; Windows nimmt ihn, sobald das Geraet "
                 "eingesteckt wird.",
        },
        "copy_source_dir": "tree",
        # try/catch: scheitert die Abfrage, soll NICHTS herauskommen - dann
        # gilt der Treiber als nicht vorhanden und wird eingespielt. Ohne
        # das stuende der Fehlertext als "Version" da, und ein Vergleich
        # damit entschiede zufaellig.
        "detect_command": 'try { (Get-WindowsDriver -Online -ErrorAction Stop | '
                          'Where-Object { $_.OriginalFileName -like "*\\{installer_name}" } | '
                          'Sort-Object { [version]$_.Version } -Descending | '
                          'Select-Object -First 1).Version } catch { }',
        "uninstall_script": '$found = @(Get-WindowsDriver -Online | Where-Object { '
                            '$_.OriginalFileName -like "*\\{installer_name}" })\n'
                            '$reboot = $false\n'
                            'foreach ($package in $found) {\n'
                            '    pnputil.exe /delete-driver $package.Driver /uninstall\n'
                            '    if ($LASTEXITCODE -eq 3010) { $reboot = $true }\n'
                            '    elseif ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\n'
                            '}\n'
                            'if ($reboot) { exit 3010 }\n'
                            'exit 0\n',
        "overinstall": True,
        "environment": False,
        "environment_note": "pnputil reicht das Paket an den Geraeteinstallations"
                            "dienst von Windows weiter; Umgebungsvariablen des "
                            "Aufrufs kommen dort nicht an.",
    },
    # Kein Installer, sondern reines Ausrollen von Dateien aus payload/.
    # Version, Erkennung und Deinstallation laufen ueber den opsi-Marker
    # bzw. die beim Bauen erzeugte Dateiliste - siehe collect_payload().
    "files": {
        "install": "",
        "runtime_args": (),
        "uninstall_args": "",
        "needs_installer": False,
    },
}

# Klartextnamen der Typen fuer die Oberflaeche. Der Schluessel steht in
# product.toml und bleibt kurz; hier steht, was gemeint ist - im
# Bestaetigungsfenster als Mouse-Over am Feld Installertyp.
TYPE_LABELS = {
    "msi": "Windows Installer (.msi)",
    "advancedmsi": "Advanced Installer (EXE mit eingebetteter MSI)",
    "inno": "Inno Setup",
    "nsis": "Nullsoft Installer (NSIS)",
    "installshield": "InstallShield (setup.exe mit MSI)",
    "installshield-pftw": "InstallShield PackageForTheWeb (Selbstentpacker)",
    "generic": "Eigene Kommandozeile aus [install] command",
    "selfextract": "EXE ohne Schalter, von sich aus still",
    "delldup": "Dell Update Package (BIOS/Firmware)",
    "msu": "Windows-Update (.msu)",
    "treiberpaket": "Treiberpaket (.inf-Dateien)",
    "files": "Nur Dateien ausrollen (payload/), kein Installer",
}

for _name, _spec in INSTALLER_TYPES.items():
    _spec.setdefault("label", TYPE_LABELS.get(_name, ""))
    _spec.setdefault("needs_installer", True)
    # 3010 und 1641 sind die Windows-Installer-Codes fuer "Neustart
    # noetig" und galten bisher fest verdrahtet fuer jeden Typ. Als
    # Vorgabe bleibt das genau so; nur wer eigene Codes nennt, weicht ab.
    _spec.setdefault("reboot_codes", (3010, 1641))
    _spec.setdefault("skip_codes", ())
    _spec.setdefault("copy_source_dir", False)
    _spec.setdefault("detect_mode", "")
    _spec.setdefault("reboot_style", "end")
    _spec.setdefault("version_required", False)
    _spec.setdefault("removable", True)
    _spec.setdefault("removal_note", "")
    _spec.setdefault("environment", _spec["needs_installer"])
    _spec.setdefault("environment_note", "")
    _spec.setdefault("ok_codes", ())
    _spec.setdefault("code_notes", {})
    _spec.setdefault("detect_command", "")
    _spec.setdefault("uninstall_script", "")

VALID_TYPES = tuple(INSTALLER_TYPES)

# Erkennungswege. Welcher gilt, haengt am Produkt, NICHT am Installertyp:
# eine .msu kann ein Kumulativupdate sein, ein .NET-Rollup, ein
# Servicing-Stack-Update oder die Defender-Plattform. Nur das erste
# aendert die Windows-Buildnummer.
#
#   "osbuild"  Windows-Buildnummer gegen [detect] targetBuild.
#              Nur fuer Kumulativupdates.
#   "kb"       Ist die KB-Nummer aus [detect] kb online als Paket
#              installiert? Der allgemeine Weg fuer jede andere .msu:
#              er braucht keinen von Hand eingetragenen Zielwert und
#              funktioniert auch dort, wo sich gar keine Versionsnummer
#              aendert - ein .NET-Sicherheitsrollup laesst die
#              Release-Nummer unter NDP\v4\Full unangetastet.
#   "bios"     die Version der laufenden Firmware (Win32_BIOS) gegen
#              [source] version. Fuer BIOS/UEFI-Updates: eine Firmware
#              steht in keinem Uninstall-Schluessel. Der Sollwert ist die
#              Paketversion selbst, ein eigener Eintrag wie targetBuild
#              ist nicht noetig.
#   ""         die Registry-Kaskade aus ofw-detect (Uninstall-Eintrag,
#              Programmdatei, opsi-Marker), ggf. vorweg
#              [detect] versionCommand.
DETECT_MODES = ("", "osbuild", "kb", "package", "bios")


def resolve_detect_mode(spec, detect):
    """
    Legt fest, wie auf dem Client erkannt wird, ob schon installiert ist.

    Reihenfolge: [detect] mode aus product.toml gewinnt immer. Sonst gilt
    die Vorgabe des Installertyps - aber nur, solange product.toml sie
    nicht widerlegt. Genau das war der Fehler: win11-dotnet-framework-4
    ist eine .msu und wurde deshalb ueber die Windows-Buildnummer
    gesucht, obwohl ein .NET-Rollup die gar nicht anfasst. Die Erkennung
    fand nie etwas.
    """
    explicit = str(detect.get("mode", "")).strip()
    if explicit:
        if explicit not in DETECT_MODES:
            raise BuildError(
                "[detect] mode = \"" + explicit + "\" ist unbekannt. "
                "Moeglich sind: " + ", ".join(
                    m or '""  (Registry-Kaskade)' for m in DETECT_MODES) + "."
            )
        return explicit

    mode = spec["detect_mode"]
    if mode == "osbuild" and not str(detect.get("targetBuild", "")).strip():
        # Kein Zielbuild angegeben - dann ist es kein Kumulativupdate.
        # Was product.toml stattdessen anbietet, entscheidet.
        if str(detect.get("packageName", "")).strip():
            return "package"
        if str(detect.get("kb", "")).strip():
            return "kb"
        if str(detect.get("versionCommand", "")).strip():
            return ""
    return mode


def configuration_errors(cfg):
    """Gemeinsame Vorpruefung fuer Bau, Review und Installerwerkzeuge."""
    errors = []
    for section in ("product", "source", "detect", "install", "uninstall",
                    "post", "cleanup", "package"):
        if not isinstance(cfg.get(section, {}), dict):
            errors.append("[" + section + "] muss eine TOML-Tabelle sein.")
    if errors:
        return errors
    for section, key in (("product", "licenseRequired"),
                         ("install", "overinstall"), ("uninstall", "possible")):
        values = cfg.get(section, {})
        if key in values and not isinstance(values[key], bool):
            errors.append("[{0}] {1} muss true oder false ohne Anfuehrungszeichen sein."
                          .format(section, key))
    installer = cfg.get("source", {}).get("installer", "")
    if not isinstance(installer, str) or installer != installer.strip():
        errors.append("[source] installer muss ein Text ohne aeussere Leerzeichen sein.")

    source_type = str(cfg.get("source", {}).get("type", "")).strip()
    detect = cfg.get("detect", {})
    package_name = str(detect.get("packageName", "")).strip()
    if source_type in INSTALLER_TYPES:
        try:
            detect_mode = resolve_detect_mode(INSTALLER_TYPES[source_type], detect)
        except BuildError as exc:
            errors.append(str(exc))
            detect_mode = ""
        if detect_mode == "package":
            if source_type != "msu":
                errors.append('Der Erkennungsweg "package" ist nur fuer MSU-Produkte verfuegbar.')
            if not package_name:
                errors.append(
                    'Der Erkennungsweg ist "package", aber [detect] packageName fehlt.')
        if package_name and not re.fullmatch(
            r"[A-Za-z0-9._-]+~[0-9A-Fa-f]{16}~[A-Za-z0-9_-]+~"
            r"[A-Za-z0-9-]*~\d+(?:\.\d+)+",
                package_name):
            errors.append(
                "[detect] packageName hat nicht die erwartete CBS-Form "
                "Name~PublicKeyToken~Architektur~Sprache~Version: "
                + package_name)
    return errors


def resolve_overinstall(spec, install, uninstall_possible):
    """
    Wird beim Aktualisieren die Vorversion entfernt oder darueber
    installiert?

    Zwei Fragen, die frueher an einem Schalter hingen und deshalb
    aneinandergekettet waren:

      1. Kann die Aktion "Deinstallieren" etwas ausrichten?
         -> [uninstall] possible
      2. Muss beim Aktualisieren vorher entfernt werden?
         -> [install] overinstall

    Bei einem Windows-Update und bei Firmware ist beides dasselbe: sie
    lassen sich nicht entfernen, also wird ueberinstalliert. Bei einem
    MSI kann es auseinandergehen. Microsoft Edge wechselt mit jeder
    Ausgabe den ProductCode, weshalb das Framework bei jedem Update
    zuerst entfernen wuerde - unnoetig, denn der Installer bringt den
    Client selbst auf den neuen Stand. Deinstallieren KANN man Edge
    trotzdem, und der msiexec-Aufruf dafuer soll erhalten bleiben.

    Vorgabe: was sich nicht entfernen laesst, wird ueberinstalliert.
    """
    is_set = install.get("overinstall")
    if is_set is None:
        # Ein Typ darf es anders vorgeben: ein Treiberpaket laesst sich
        # entfernen, eine neuere Fassung kommt aber neben die alte in den
        # Treiberspeicher - vorher entfernen liesse ein angeschlossenes
        # Geraet zwischendurch ohne Treiber.
        return bool(spec.get("overinstall", not uninstall_possible))
    if not isinstance(is_set, bool):
        raise BuildError(
            "[install] overinstall muss true oder false sein, nicht "
            + repr(is_set) + "."
        )
    if not uninstall_possible and not is_set:
        raise BuildError(
            "[install] overinstall = false und [uninstall] possible = false "
            "widersprechen sich: das Framework soll die Vorversion vor dem "
            "Aktualisieren entfernen,\nhat dafuer aber keinen Weg. Genau daran "
            "scheitert sonst jedes Update dieses Produkts."
        )
    return is_set


# Wert der Properties "tasks" und "setup_type" fuer "so, wie der
# Installer es vorsieht".
# Ein eigener Wert statt einer leeren Auswahl, weil beides vorkommt und
# Verschiedenes bedeutet: leer heisst "ausdruecklich keine Aufgabe".
TASKS_DEFAULT = "installer_default"


def resolve_setup_type(spec, install, probe, product_id):
    """
    Liefert (Vorgabe fuer die Property "setup_type", alle Typen) - oder
    (None, []), wenn das Produkt keine Typauswahl hat.

    Die Setup-Typen sind das, was die Installer-Oberflaeche zur Auswahl
    stellt; welche es gibt, legt jedes Setup selbst fest und steht
    ausschliesslich in probe.json. Jeder Typ ist eine vorbereitete
    Komponentenauswahl. /TYPE=name waehlt einen davon.

    [install] setupType fehlt -> installer_default: nichts angehaengt.

    Werden zusaetzlich Komponenten gewaehlt, gewinnen diese: Inno stellt
    bei /COMPONENTS von selbst auf den benutzerdefinierten Typ um.
    """
    is_set = str(install.get("setupType", "") or "").strip()
    if "setuptype" not in spec["runtime_args"]:
        if is_set:
            raise BuildError(
                "[install] setupType ist gesetzt, der Installertyp kennt aber keine "
                "Setup-Typen. Das gibt es nur bei Inno Setup.")
        return None, []
    existing = [t["name"] for t in probe.get("setup_types", []) if t.get("name")]
    if not existing:
        if is_set:
            raise BuildError(
                "[install] setupType ist gesetzt, aber probe.json kennt keine "
                "Setup-Typen dieses Installers.\nErst analysieren (probe.py {0}), "
                "dann bauen.".format(product_id))
        return None, []
    if not is_set:
        return TASKS_DEFAULT, existing
    if is_set.lower() not in {v.lower() for v in existing}:
        raise BuildError(
            "[install] setupType = \"{0}\" gibt es in dieser Datei nicht.\n"
            "  vorhanden : {1}".format(is_set, ", ".join(existing)))
    return is_set, existing


def resolve_tasks(spec, install, probe, product_id):
    """
    Liefert (Vorgabe fuer die Property, alle Aufgaben des Installers) -
    oder (None, []), wenn das Produkt keine Aufgabenauswahl hat.

    [install] tasks in product.toml:
      fehlt       -> Vorgabe des Installers, es wird nichts angehaengt
      ["a", "b"]  -> genau diese Aufgaben: /TASKS="a,b"
      []          -> ausdruecklich keine: /MERGETASKS="!a,!b,..."

    Warum nicht /TASKS="" fuer "keine": auf der Kommandozeile saehe das
    genauso aus wie gar keine Angabe, und Inno behielte die Vorgabe bei.
    """
    is_set = install.get("tasks")
    if "tasks" not in spec["runtime_args"]:
        if is_set:
            raise BuildError(
                "[install] tasks ist gesetzt, der Installertyp kennt aber keine "
                "Aufgaben. Das gibt es nur bei Inno Setup.")
        return None, []
    existing = [t["name"] for t in probe.get("tasks", []) if t.get("name")]
    if is_set is None:
        return ([TASKS_DEFAULT], existing) if existing else (None, [])
    if not isinstance(is_set, list) or not all(isinstance(t, str) for t in is_set):
        raise BuildError("[install] tasks muss eine Liste von Aufgabennamen aus "
                         'probe.json sein, z. B. tasks = ["name1", "name2"].')
    if not existing:
        raise BuildError(
            "[install] tasks ist gesetzt, aber probe.json kennt keine Aufgaben dieses "
            "Installers.\nErst analysieren (probe.py {0}), dann bauen.".format(product_id))
    unknown = [t for t in is_set if t.lower() not in {v.lower() for v in existing}]
    if unknown:
        raise BuildError(
            "[install] tasks nennt Aufgaben, die es in dieser Datei nicht gibt:\n"
            "  unbekannt : " + ", ".join(unknown) + "\n"
            "  vorhanden : " + ", ".join(existing) + "\n\n"
            "Vermutlich hat der Hersteller sie umbenannt, oder es liegt ein "
            "Tippfehler vor.")
    return list(is_set), existing


def resolve_uninstall(spec, uninstall, product_id="<produkt>"):
    """
    Laesst sich das Produkt entfernen, und mit welcher Begruendung nicht?

    Der Installertyp gibt die Vorgabe - ein Windows-Update und eine
    geflashte Firmware kennen kein Zurueck -, [uninstall] possible in
    product.toml entscheidet. Es gibt naemlich auch Programme, deren
    Installer sich nicht am Typ erkennen laesst: die Defender-Plattform
    ist eine gewoehnliche selbstentpackende EXE und trotzdem nicht
    entfernbar.

    Rueckgabe: (moeglich, begruendung)
    """
    possible = uninstall.get("possible", spec["removable"])
    if not isinstance(possible, bool):
        raise BuildError(
            "[uninstall] possible muss true oder false sein, nicht "
            + repr(possible) + "."
        )
    if uninstall.get("command") and not possible:
        raise BuildError(
            "In products/{0}/product.toml stehen [uninstall] possible = false "
            "und\n[uninstall] command zugleich. Das widerspricht sich: "
            "entweder es gibt einen Weg\nzum Entfernen, dann gehoert der "
            "Befehl dorthin, oder es gibt keinen.\n\n"
            "War der Befehl nur eine Notloesung, damit das Aktualisieren "
            "durchlaeuft, kann er\njetzt weg - possible = false erledigt das "
            "von sich aus, und zwar ohne dabei\neine Deinstallation "
            "vorzutaeuschen.".format(product_id)
        )
    return possible, (str(uninstall.get("note", "")).strip()
                      or spec["removal_note"])

FRAMEWORK_FILES = (
    "setup.opsiscript",
    "uninstall.opsiscript",
    "declarations.opsiinc",
    "ofw-core.opsiinc",
    "ofw-detect.opsiinc",
    "ofw-pre.opsiinc",
    "ofw-install.opsiinc",
    "ofw-uninstall.opsiinc",
    "ofw-post.opsiinc",
)


class BuildError(Exception):
    """Fehler, der dem Benutzer als Klartext gezeigt wird."""


# ---------------------------------------------------------------------
# kleine TOML-Ausgabehilfen (Python hat keinen Writer in der stdlib)
# ---------------------------------------------------------------------

def t_str(value):
    """Ein TOML-Basic-String mit korrektem Escaping."""
    out = str(value)
    out = out.replace("\\", "\\\\").replace('"', '\\"')
    out = out.replace("\n", "\\n").replace("\r", "").replace("\t", "\\t")
    return '"' + out + '"'


def t_list(values):
    return "[" + ", ".join(t_str(v) for v in values) + "]"


def t_bool(value):
    return "true" if value else "false"


# ---------------------------------------------------------------------
# opsi-script Ausgabehilfen
# ---------------------------------------------------------------------

def inline_text(value, context):
    """Text fuer eine einzelne opsi-script-Zeile, ohne stille Bereinigung."""
    text = str(value)
    for character in text:
        code = ord(character)
        if (code < 32 and character != "\t") or code == 127:
            raise BuildError(
                "{0}: unzulaessiges Steuerzeichen U+{1:04X} in einem "
                "einzeiligen opsi-script-Wert.".format(context, code)
            )
    return text


def o_str(value, context="opsi-script-Literal"):
    """
    Ein opsi-script String-Literal. opsi-script kennt doppelte und
    einfache Anfuehrungszeichen; wir waehlen die Variante, die nicht
    im Wert vorkommt. Kommen beide vor, gewinnt der Abbruch - ein
    stillschweigend falsch gequoteter Installeraufruf waere schlimmer.
    """
    text = inline_text(value, context)
    if '"' not in text:
        return '"' + text + '"'
    if "'" not in text:
        return "'" + text + "'"
    raise BuildError(
        context + ": Der Wert enthaelt sowohl einfache als auch doppelte "
        "Anfuehrungszeichen und laesst sich in opsi-script nicht "
        "darstellen: " + text
    )


def set_line(name, value, width=22):
    return ("Set ${0}$".format(name).ljust(width + 6) + " = "
            + o_str(value, context="${0}$".format(name)))


# ---------------------------------------------------------------------
# Einlesen und Pruefen
# ---------------------------------------------------------------------

def load_toml(path):
    try:
        with open(path, "rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        raise BuildError("Datei nicht gefunden: " + path)
    except tomllib.TOMLDecodeError as exc:
        raise BuildError("Fehler in " + path + ": " + str(exc))


FRAMEWORK_FILE = "framework.toml"

# Rechnerbezogene Abweichungen von framework.toml, nicht versioniert. Der
# Fall, fuer den es sie gibt: das Praefix der Produkte auf dem eigenen
# Depot soll nicht im (spaeter oeffentlichen) Repository stehen.
FRAMEWORK_LOCAL_FILE = "framework.local.toml"

# Was framework.local.toml ueberschreiben darf. [framework] gehoert nicht
# dazu: Name und Version beschreiben die Software selbst und sind auf
# jedem Rechner dieselben.
FRAMEWORK_LOCAL_SECTIONS = ("products", "depot")


def load_framework(root):
    """
    conf/framework.toml gilt fuer beide Seiten. Fehlt sie, wird der alte
    Pfad im Wurzelverzeichnis gelesen; andernfalls gelten die Vorgaben.

    Liegt daneben framework.local.toml, ueberschreibt sie einzelne Werte,
    etwa nur [products] prefix. Siehe merge_framework().
    """
    def location(name):
        new = os.path.join(root, "conf", name)
        old = os.path.join(root, name)
        if os.path.isfile(new) and os.path.isfile(old):
            raise BuildError("Konfiguration doppelt vorhanden: {0} und {1}. "
                             "Bitte eine Datei entfernen oder verschieben.".format(new, old))
        return new if os.path.isfile(new) else old

    path = location(FRAMEWORK_FILE)
    cfg = load_toml(path) if os.path.isfile(path) else {}
    local = location(FRAMEWORK_LOCAL_FILE)
    if os.path.isfile(local):
        cfg = merge_framework(cfg, load_toml(local), local)
    return cfg


def merge_framework(base, overrides, path):
    """
    framework.toml mit den Werten aus framework.local.toml.

    Ueberschrieben werden nur Schluessel, die es in framework.toml schon
    gibt, und nur mit einem Wert desselben Typs. Ein Tippfehler wie
    "prefx" wirkte sonst nicht, und gebaut wuerde still mit dem
    versionierten Praefix - fuer opsi ein anderes Produkt als das, das auf
    den Clients liegt. Deshalb ist jede Abweichung ein Fehler.
    """
    merged = {section: dict(values) if isinstance(values, dict) else values
              for section, values in base.items()}
    for section, values in overrides.items():
        if section not in FRAMEWORK_LOCAL_SECTIONS:
            raise BuildError(
                "{0}: [{1}] laesst sich nicht lokal ueberschreiben. Erlaubt sind "
                "{2}.".format(path, section, ", ".join(
                    "[" + name + "]" for name in FRAMEWORK_LOCAL_SECTIONS)))
        known = base.get(section)
        if not isinstance(values, dict) or not isinstance(known, dict):
            raise BuildError("{0}: [{1}] muss eine Tabelle sein, wie in {2}.".format(
                path, section, FRAMEWORK_FILE))
        for key, value in values.items():
            if key not in known:
                raise BuildError(
                    "{0}: [{1}] {2} gibt es in {3} nicht - Tippfehler? Bekannt "
                    "sind: {4}.".format(path, section, key, FRAMEWORK_FILE,
                                        ", ".join(sorted(known)) or "nichts"))
            if type(value) is not type(known[key]):
                raise BuildError(
                    "{0}: [{1}] {2} muss wie in {3} ein Wert vom Typ {4} sein.".format(
                        path, section, key, FRAMEWORK_FILE, type(known[key]).__name__))
            merged[section][key] = value
    return merged


def require(cfg, section, key, path):
    value = cfg.get(section, {}).get(key)
    if value in (None, ""):
        raise BuildError(
            "In {0} fehlt der Pflichteintrag [{1}] {2}.".format(path, section, key)
        )
    return value


def sanitize_version(raw):
    """
    opsi erlaubt in productVersion nur eine begrenzte Zeichenmenge.
    Alles andere wird auf '.' abgebildet, damit der Build nicht erst
    in opsi-makepackage scheitert.

    Vorher faellt ein Anhang ab "+" weg: nach Semantic Versioning sind das
    Build-Metadaten (etwa ein Commit-Hash in "1.3.315+420b08b2a9"), die fuer
    den Vergleich zweier Versionen ausdruecklich nicht zaehlen. Abgebildet
    auf "." wurde daraus "1.3.315.420b08b2a9" - eine Version, die neuer
    aussah als die in probe.json, und am Client nicht zur DisplayVersion
    passte.

    Dieselbe Funktion benutzen depot-list.py ("Version Server") und das
    Panel ("Version lokal"). Nur so zeigen alle drei Staende denselben Wert.
    """
    text = str(raw).split("+", 1)[0]
    clean = re.sub(r"[^A-Za-z0-9._-]", ".", text).strip(".")
    clean = re.sub(r"\.{2,}", ".", clean)
    if not clean:
        raise BuildError("Die Produktversion ist nach der Bereinigung leer: " + str(raw))
    if not re.fullmatch(r"[A-Za-z0-9.]{1,32}", clean):
        raise BuildError(
            "Ungueltige Produktversion: " + clean
            + ". Erlaubt sind 1 bis 32 Buchstaben, Ziffern oder Punkte.")
    return clean


# Das Bild im Installationsfenster. Beides an genau einer Stelle, weil
# auch das Bestaetigungsfenster im Panel danach fragt.
#
# Die 160x160 sind keine Schaetzung und keine Frage der
# Bildschirmaufloesung: das Bild landet im opsi-Notifier, dessen Skin
# einen fest gelayouteten Platz dieser Groesse hat, und opsi-script
# skaliert nicht hinein. Die opsi-4.3-Dokumentation schreibt dazu "The
# images must be as BMP, JPG or PNG files in the format 160 x 160
# pixels".
ICON_EXTENSIONS = (".png", ".bmp", ".jpg", ".jpeg")
ICON_EDGE = 160


def image_dimensions(path):
    """
    (breite, hoehe) aus dem Dateikopf, (0, 0) wenn nicht lesbar.

    Nur fuer PNG und BMP - deren Kopf laesst sich in wenigen Zeilen
    lesen. Fuer JPEG waere ein Parser noetig, den dieses Projekt sich
    fuer eine Groessenangabe nicht einhandelt.
    """
    try:
        with open(path, "rb") as handle:
            header = handle.read(32)
    except OSError:
        return (0, 0)

    if header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b"IHDR":
        return (int.from_bytes(header[16:20], "big"),
                int.from_bytes(header[20:24], "big"))
    if header[:2] == b"BM" and len(header) >= 26:
        return (int.from_bytes(header[18:22], "little", signed=True),
                abs(int.from_bytes(header[22:26], "little", signed=True)))
    return (0, 0)


def check_image_size(path):
    """
    Warnt, wenn das Bild nicht 160x160 gross ist.

    Nur eine Warnung, kein Abbruch: ein abweichendes Bild wird gebaut,
    es sieht am Client nur womoeglich nicht aus wie gedacht. Das
    Panel verkleinert groessere Vorlagen beim Uebernehmen von selbst;
    wer die product.toml von Hand pflegt, bekommt hier den Hinweis.
    """
    width, height = image_dimensions(path)
    if width and (width, height) != (ICON_EDGE, ICON_EDGE):
        return ["Das Bild {0} ist {1}x{2} gross. opsi verlangt {3}x{3} fuer "
                "das Installationsfenster.".format(
                    os.path.basename(path), width, height, ICON_EDGE)]
    return []


DEP_ACTIONS = ("setup", "uninstall", "update", "always", "once", "custom")
DEP_STATUS = ("installed", "not_installed", "unknown")
DEP_TYPES = ("before", "after")


def read_dependencies(root, pid):
    """Die [[dependency]]-Eintraege eines Produkts, roh aus product.toml."""
    path = os.path.join(root, "products", pid, "product.toml")
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "rb") as handle:
            return tomllib.load(handle).get("dependency", [])
    except (OSError, tomllib.TOMLDecodeError):
        return []


def check_dependency_cycle(root, pid):
    """
    Sucht einen Ring in den Abhaengigkeiten, ausgehend von pid.

    opsi loest Abhaengigkeiten selbst auf - einen Ring kann es dabei aber
    nicht aufloesen, und der Fehler zeigt sich erst auf dem Client. Hier
    ist er billig zu finden, weil alle Produkte im selben Repository
    liegen.
    """
    path_previous = []

    def go(current):
        if current in path_previous:
            ring = path_previous[path_previous.index(current):] + [current]
            raise BuildError(
                "Die Abhaengigkeiten bilden einen Ring:\n  "
                + " -> ".join(ring) + "\n\n"
                "opsi kann das nicht aufloesen. Eine der Abhaengigkeiten muss "
                "entfallen oder auf requirementType = \"after\" wechseln."
            )
        path_previous.append(current)
        for dep in read_dependencies(root, current):
            target = (dep.get("requiredProduct") or "").strip()
            if target and os.path.isdir(os.path.join(root, "products", target)):
                go(target)
        path_previous.pop()

    go(pid)


def render_dependencies(cfg, root, prefix, pid, warnings):
    """
    Erzeugt die [[ProductDependency]]-Abschnitte fuer control.toml.

    Die Feldnamen sind die der control.toml, nicht die des opsi-
    Datenmodells: dort heisst es requiredStatus, nicht
    requiredInstallationStatus.

    requiredProduct wird ohne Praefix geschrieben - genau wie id in
    product.toml. Das Praefix kommt hier dazu, aber nur, wenn das
    genannte Produkt in diesem Repository liegt: eine Abhaengigkeit auf
    ein opsi-Standardprodukt wie javavm traegt kein Praefix und muss
    unveraendert durchgereicht werden.
    """
    lines = []
    for number, dep in enumerate(cfg.get("dependency", []), start=1):
        target = (dep.get("requiredProduct") or "").strip()
        if not target:
            raise BuildError(
                "In [[dependency]] Nr. {0} fehlt requiredProduct.".format(number))

        action = dep.get("action", "setup")
        req_type = dep.get("requirementType", "before")
        req_status = dep.get("requiredStatus")
        req_action = dep.get("requiredAction")

        if action not in DEP_ACTIONS:
            raise BuildError(
                "Unbekannte action '{0}' in [[dependency]] fuer '{1}'. "
                "Zulaessig: {2}".format(action, target, ", ".join(DEP_ACTIONS)))
        if req_type not in DEP_TYPES:
            raise BuildError(
                "Unbekannter requirementType '{0}' in [[dependency]] fuer '{1}'. "
                "Zulaessig: {2}".format(req_type, target, ", ".join(DEP_TYPES)))
        if req_status is not None and req_status not in DEP_STATUS:
            raise BuildError(
                "Unbekannter requiredStatus '{0}' in [[dependency]] fuer '{1}'. "
                "Zulaessig: {2}".format(req_status, target, ", ".join(DEP_STATUS)))
        if req_action is not None and req_action not in DEP_ACTIONS:
            raise BuildError(
                "Unbekannte requiredAction '{0}' in [[dependency]] fuer '{1}'. "
                "Zulaessig: {2}".format(req_action, target, ", ".join(DEP_ACTIONS)))

        # Beides zugleich ist mehrdeutig: requiredStatus verlangt einen
        # Zustand, requiredAction erzwingt eine Aktion. Wer beides setzt,
        # meint fast immer nur eines davon.
        if req_status and req_action:
            raise BuildError(
                "In [[dependency]] fuer '{0}' sind requiredStatus und "
                "requiredAction gleichzeitig gesetzt.\n"
                "  requiredStatus  = \"installed\"  -> muss installiert SEIN; "
                "opsi installiert es, falls es fehlt (der Normalfall)\n"
                "  requiredAction  = \"setup\"       -> muss in diesem Lauf "
                "MITLAUFEN, auch wenn es schon installiert ist\n"
                "Bitte nur eines von beiden angeben.".format(target))
        if not req_status and not req_action:
            req_status = "installed"

        # --- Praefix, aber nur fuer eigene Produkte -------------------
        # Der wahrscheinlichste Tippfehler: die ID gleich mit Praefix
        # hinschreiben. Das Paket funktioniert dann sogar - bis jemand
        # das Praefix in framework.toml aendert; danach zeigt die
        # Abhaengigkeit still ins Leere. Deshalb Abbruch, nicht Warnung.
        if prefix and target.startswith(prefix) \
                and os.path.isdir(os.path.join(root, "products",
                                               target[len(prefix):])):
            raise BuildError(
                "Die Abhaengigkeit nennt '{0}', also die opsi-ID mit Praefix.\n"
                "In product.toml steht der Verzeichnisname ohne Praefix, genau "
                "wie bei id:\n"
                "    requiredProduct = \"{1}\"\n\n"
                "Das Praefix '{2}' kommt beim Bauen aus framework.toml (bzw. framework.local.toml) dazu. "
                "Fest hineingeschrieben ueberlebt es keine Aenderung dort."
                .format(target, target[len(prefix):], prefix))

        local = os.path.isdir(os.path.join(root, "products", target))
        if local:
            target_id = prefix + target
        else:
            target_id = target
            warnings.append(
                "Die Abhaengigkeit auf '{0}' zeigt auf kein Produkt in diesem "
                "Repository. Sie wird unveraendert als opsi-ID uebernommen, ohne "
                "Praefix - richtig fuer ein Fremdprodukt wie javavm, ein Fehler "
                "bei einem Tippfehler.".format(target))
        if target_id == prefix + pid:
            raise BuildError(
                "Das Produkt '{0}' haengt von sich selbst ab.".format(pid))

        lines.append("[[ProductDependency]]")
        lines.append("action = " + t_str(action))
        lines.append("requiredProduct = " + t_str(target_id))
        if req_status:
            lines.append("requiredStatus = " + t_str(req_status))
        else:
            lines.append("requiredAction = " + t_str(req_action))
        lines.append("requirementType = " + t_str(req_type))
        lines.append("")
    return lines


def split_display_name(pattern):
    """
    Loest die Wildcards aus detect.displayName auf, damit das
    opsi-script nur noch drei einfache Faelle kennt.
    Rueckgabe: (needle, mode)
    """
    if not pattern:
        return "", "exact"
    starts = pattern.startswith("*")
    ends = pattern.endswith("*")
    needle = pattern.strip("*")
    if starts and ends:
        return needle, "contains"
    if ends:
        return needle, "prefix"
    if starts:
        return needle, "contains"
    return needle, "exact"


def check_no_variables(text, installer_type):
    """
    Stellt sicher, dass in einer gerenderten Kommandozeile keine
    opsi-script-Variable steht. Siehe die Erlaeuterung an INSTALLER_TYPES:
    opsi-script ersetzt nur einmal, eine Variable in einem Variablenwert
    bliebe stehen und der Installeraufruf waere still kaputt.
    """
    if "$" in text:
        raise BuildError(
            "Der Aufruf fuer den Typ '{0}' enthaelt ein '$':\n    {1}\n"
            "In INSTALLER_TYPES sind nur Konstanten (%ScriptPath%, %opsiLogDir%) "
            "und Literale erlaubt. Von der Laufzeit abhaengige Teile gehoeren "
            "in runtime_args.".format(installer_type, text)
        )
    return text


def render_install_command(installer_type, installer_name, product_id, install_cfg):
    """
    Baut den festen Teil der Installations-Kommandozeile. Die von den
    Properties abhaengigen Teile haengt das opsi-Skript zur Laufzeit an.
    """
    spec = INSTALLER_TYPES[installer_type]
    # Optionale Bestandteile bringen ihr fuehrendes Leerzeichen selbst mit.
    # So entstehen bei leeren Werten erst gar keine doppelten Leerzeichen,
    # und es muss nichts nachtraeglich zusammengezogen werden - was sonst
    # Leerzeichen in einem Dateinamen beschaedigen wuerde.
    properties = " ".join(install_cfg.get("msiProperties", []))
    command = spec["install"].format(
        installer="%ScriptPath%\\files\\" + installer_name,
        log="%opsiLogDir%\\" + product_id + ".installer.log",
        msi_properties=(" " + properties) if properties else "",
        command=install_cfg.get("command", "").strip(),
    ).strip()
    if installer_type == "generic" and not command:
        raise BuildError(
            "Bei source.type = \"generic\" muss [install] command gesetzt sein - "
            "das ist die vollstaendige Kommandozeile."
        )
    return check_no_variables(command, installer_type)


# ---------------------------------------------------------------------
# [install] environment - Umgebungsvariablen nur fuer den Installer
#
#     [install]
#     environment = { FOO = "bar", LOGDIR = "%ProgramData%\\Logs" }
#
# opsi-script kann einem Prozess keine eigene Umgebung mitgeben. Eine
# systemweite Variable hilft nicht: laut Handbuch (UpdateEnvironment)
# erben WinBatch-Aufrufe trotzdem die alte Umgebung. Deshalb laeuft der
# Installer in diesem Fall ueber cmd.exe:
#
#     "%System%\cmd.exe" /D /S /C "set "FOO=bar" && <Installeraufruf>"
#
# Belegt in der Microsoft-Referenz zu cmd:
#   /D   AutoRun-Befehle aus der Registry werden nicht ausgefuehrt
#   /S   entfernt nur das erste und letzte Anfuehrungszeichen, der Rest
#        bleibt unveraendert - der Installeraufruf darf also selbst
#        Anfuehrungszeichen enthalten
#   &&   der naechste Befehl laeuft nur, wenn der vorige gelang
# cmd /C endet mit dem Exitcode des letzten Befehls, also des Installers
# (getestet: 0, 1603, 3010). Die Variablen gelten nur fuer diesen einen
# Aufruf und seine Kindprozesse, nicht fuer das System.
#
# Das Handbuch benutzt dieselbe Form selbst im Beispiel zu
# UpdateEnvironment: "%system%\cmd.exe" /c "..." in einer WinBatch-Sektion.
#
# Grenzen, die hier geprueft werden:
#   * Name: Buchstaben, Ziffern, Unterstrich; nicht mit Ziffer beginnend.
#     Windows unterscheidet bei Namen nicht nach Gross/Klein, zwei
#     Eintraege, die sich nur darin unterscheiden, sind ein Fehler.
#   * Wert: nicht leer, keine doppelten Anfuehrungszeichen (sie beendeten
#     set "NAME=Wert"), keine Steuerzeichen, nichts der Form $Name$.
#   * %NAME% im Wert: Konstanten von opsi-script (%ScriptPath%, ...)
#     ersetzt opsi-script, uebrige Variablen (%ProgramData%) ersetzt
#     cmd.exe. Das gilt dann auch fuer %...% im Installeraufruf selbst.
#   * cmd.exe verarbeitet hoechstens 8191 Zeichen. Am Client prueft das
#     Skript die fertige Zeile noch einmal - erst dort ist %ScriptPath%
#     aufgeloest.
# ---------------------------------------------------------------------
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CMD_MAX_CHAR = 8191
CMD_CALL = '"%System%\\cmd.exe" /D /S /C "'


def environment_entries(install, installer_type):
    """
    Die geprueften Eintraege aus [install] environment als Liste von
    (name, wert) in der Reihenfolge der Datei. Wirft BuildError mit
    Klartext.
    """
    env = (install or {}).get("environment")
    if env is None:
        return []
    if not isinstance(env, dict):
        raise BuildError(
            "[install] environment muss eine Tabelle sein, zum Beispiel:\n"
            '    environment = { FOO = "bar" }'
        )
    if not env:
        return []
    spec = INSTALLER_TYPES[installer_type]
    if not spec["needs_installer"]:
        raise BuildError(
            '[install] environment: source.type = "' + installer_type + '" ruft '
            "keinen Installer auf - es gibt nichts, das die Variablen sehen koennte."
        )
    if not spec["environment"]:
        raise BuildError(
            '[install] environment wirkt bei source.type = "' + installer_type
            + '" nicht. ' + spec["environment_note"]
        )
    result = []
    seen = {}
    for name, value in env.items():
        if not ENV_NAME.fullmatch(name):
            raise BuildError(
                "[install] environment: '" + name + "' ist kein brauchbarer "
                "Variablenname. Erlaubt sind Buchstaben, Ziffern und _, das "
                "erste Zeichen keine Ziffer."
            )
        if name.upper() in seen:
            raise BuildError(
                "[install] environment: '" + seen[name.upper()] + "' und '"
                + name + "' sind unter Windows dieselbe Variable."
            )
        seen[name.upper()] = name
        if not isinstance(value, str):
            raise BuildError(
                "[install] environment: der Wert von " + name + " muss in "
                "Anfuehrungszeichen stehen, zum Beispiel " + name + ' = "1".'
            )
        if not value:
            raise BuildError(
                "[install] environment: " + name + " hat keinen Wert. Soll die "
                "Variable nicht gesetzt werden, gehoert der Eintrag entfernt."
            )
        if '"' in value:
            raise BuildError(
                "[install] environment: der Wert von " + name + " enthaelt ein "
                'doppeltes Anfuehrungszeichen. Es beendete set "' + name
                + '=..." vorzeitig und ist deshalb nicht moeglich.'
            )
        if any(ord(z) < 32 for z in value):
            raise BuildError(
                "[install] environment: der Wert von " + name + " enthaelt "
                "einen Zeilenumbruch oder ein anderes Steuerzeichen."
            )
        if re.search(r"\$\w+\$", value):
            raise BuildError(
                "[install] environment: der Wert von " + name + " enthaelt "
                "etwas der Form $Name$. opsi-script wuerde das als eigene "
                "Variable lesen: " + value
            )
        result.append((name, value))
    return result


def environment_set(entries):
    """Der Vorspann fuer cmd.exe: 'set "A=1" && set "B=2" && ' oder ""."""
    return "".join('set "' + name + "=" + value + '" && ' for name, value in entries)


def environment_wrap(line, preamble):
    """Dasselbe wie Sub_ofw_run_installer am Client."""
    if not preamble:
        return line
    return CMD_CALL + preamble + line + '"'


def o_expression(value):
    """
    Wie o_str(), aber auch fuer Werte mit beiden Sorten Anfuehrungszeichen:
    dann als Verkettung, die doppelten einzeln in einfachen
    Anfuehrungszeichen. set "NAME=It's" braucht das.
    """
    text = str(value)
    if '"' not in text or "'" not in text:
        return o_str(text)
    parts = []
    for number, chunk in enumerate(text.split('"')):
        if number:
            parts.append("'\"'")
        if chunk:
            parts.append(o_str(chunk))
    return " + ".join(parts)


# ---------------------------------------------------------------------
# Eigene Properties im Installeraufruf - [install] property_args
#
#     [[property]]
#     type        = "unicode"
#     name        = "zabbix_server"
#     description = "IP-Adresse des Zabbix-Servers"
#     default     = "192.168.199.13"
#     editable    = true
#     required    = true
#
#     [install]
#     property_args = ['SERVER="{property:zabbix_server}"', '-p "{property:p}"']
#
# Jeder Listeneintrag ist EINE Einheit: ist eine Property darin leer,
# entfaellt der ganze Eintrag - Parametername eingeschlossen. Was
# zusammengehoert, steht damit ausdruecklich in der Datei und wird nicht
# aus Leerzeichen erraten; NAME="wert" geht so genauso wie -param "wert".
# Mit required = true bricht das Paket bei leerem Wert stattdessen ab,
# und zwar bevor am System etwas geaendert wird.
#
# Warum nicht einfach $zabbix_server$ in [install] args: opsi-script
# ersetzt Variablen nur einmal. Ein $Name$ im Wert von $InstallerArgs$
# bliebe am Client woertlich stehen - siehe check_no_variables(). Der Wert
# kommt deshalb erst am Client ueber GetProductProperty und eine
# Verkettung von Variablen hinein, dasselbe Muster wie bei $AddLocalArg$.
# Die Sektion dafuer erzeugt render_property_args().
# ---------------------------------------------------------------------
PROPERTY_SPECS = {"type", "name", "description", "default", "values",
                    "multivalue", "editable", "required"}
PROPERTY_KINDS = ("unicode", "bool")
PROPERTY_NAME = re.compile(r"[a-z0-9_]+")
PROPERTY_PLACEHOLDER = re.compile(r"\{property:([^{}]*)\}")


def own_property_entries(cfg):
    """
    Die geprueften [[property]]-Bloecke aus product.toml, unveraendert als
    Liste von Dictionaries. Wirft BuildError mit Klartext.
    """
    entries = (cfg or {}).get("property", []) or []
    if not isinstance(entries, list):
        raise BuildError("Eigene Properties werden als [[property]]-Bloecke angegeben, "
                         "nicht als [property].")
    for number, prop in enumerate(entries, start=1):
        place = "[[property]] Nr. {0}".format(number)
        if not isinstance(prop, dict):
            raise BuildError(place + ": ist kein Block mit type, name und description.")
        name = prop.get("name")
        if not isinstance(name, str) or not PROPERTY_NAME.fullmatch(name):
            raise BuildError(place + ": name fehlt oder ist unbrauchbar ('{0}'). Erlaubt sind "
                             "Kleinbuchstaben, Ziffern und _.".format(name or ""))
        place += " (" + name + ")"
        unknown = sorted(set(prop) - PROPERTY_SPECS)
        if unknown:
            raise BuildError(place + ": unbekannte Angabe(n) " + ", ".join(unknown)
                             + ". Moeglich sind: " + ", ".join(sorted(PROPERTY_SPECS)) + ".")
        ptype = prop.get("type", "unicode")
        if ptype not in PROPERTY_KINDS:
            raise BuildError(place + ': type muss "unicode" oder "bool" sein.')
        for flag in ("multivalue", "editable", "required"):
            if flag in prop and not isinstance(prop[flag], bool):
                raise BuildError(place + ": " + flag + " muss true oder false sein "
                                 "(ohne Anfuehrungszeichen).")
        if prop.get("required") and (ptype != "unicode" or prop.get("multivalue")):
            raise BuildError(place + ': required gibt es nur bei type = "unicode" ohne '
                             "multivalue.")
        if (ptype == "unicode" and prop.get("editable") is False
                and not prop.get("values")):
            raise BuildError(place + ": editable = false ohne values - in configed liesse "
                             "sich dann kein Wert eintragen.")
    return list(entries)


def property_arg_entries(install, installer_type=None, properties=None):
    """
    Die geprueften Eintraege aus [install] property_args, je Eintrag
    {"text": ..., "stuecke": [("text", s) | ("property", name, required)]}.

    installer_type None ueberspringt die Pruefung gegen den Typ,
    properties None die gegen die deklarierten Properties - so prueft das
    Fenster im Panel die Form, ohne das ganze Produkt zu kennen.
    Wirft BuildError mit Klartext.
    """
    raw = (install or {}).get("property_args")
    if raw is None or raw == []:
        return []
    if not isinstance(raw, list) or not all(isinstance(e, str) for e in raw):
        raise BuildError(
            "[install] property_args muss eine Liste von Zeichenketten sein, zum Beispiel:\n"
            "    property_args = ['SERVER=\"{property:zabbix_server}\"']")
    if installer_type is not None:
        spec = INSTALLER_TYPES[installer_type]
        if not spec["needs_installer"] or "extra" not in spec["runtime_args"]:
            raise BuildError(
                '[install] property_args: bei source.type = "' + installer_type + '" '
                "haengt das Framework nichts an den Installeraufruf an.")
    known = None
    if properties is not None:
        known = {p["name"]: p for p in properties}
    result = []
    for entry in raw:
        text = entry.strip()
        place = "[install] property_args '" + text + "'"
        if not text:
            raise BuildError("[install] property_args enthaelt einen leeren Eintrag.")
        if any(ord(z) < 32 for z in text):
            raise BuildError(place + ": enthaelt einen Zeilenumbruch oder ein anderes "
                                   "Steuerzeichen.")
        if re.search(r"\$\w+\$", text):
            raise BuildError(place + ": enthaelt etwas der Form $Name$. opsi-script wuerde "
                                   "das nicht ersetzen - Properties werden als "
                                   "{property:name} angesprochen.")
        chunks = []
        position = 0
        for match in PROPERTY_PLACEHOLDER.finditer(text):
            if match.start() > position:
                chunks.append(("text", text[position:match.start()]))
            name = match.group(1)
            required = False
            if known is not None:
                prop = known.get(name)
                if prop is None:
                    raise BuildError(
                        place + ": es gibt keine eigene Property '" + name + "'. Sie muss "
                        "als [[property]]-Block in product.toml stehen.")
                if prop.get("type", "unicode") != "unicode" or prop.get("multivalue"):
                    raise BuildError(
                        place + ": die Property '" + name + '\' muss type = "unicode" '
                        "ohne multivalue sein - sonst gibt es keinen einzelnen Wert.")
                required = bool(prop.get("required"))
            elif not PROPERTY_NAME.fullmatch(name):
                raise BuildError(place + ": '" + name + "' ist kein Property-Name.")
            chunks.append(("property", name, required))
            position = match.end()
        if position < len(text):
            chunks.append(("text", text[position:]))
        if not any(s[0] == "property" for s in chunks):
            raise BuildError(place + ": enthaelt keinen Platzhalter {property:name}. Feste "
                                   "Argumente gehoeren nach [install] args.")
        if any(s[0] == "text" and "{property:" in s[1] for s in chunks):
            raise BuildError(place + ": ein Platzhalter ist unvollstaendig. Die Form ist "
                                   "{property:name}.")
        for chunk in chunks:
            if chunk[0] == "text":
                o_expression(chunk[1])
        result.append({"text": text, "chunks": chunks})
    return result


def check_property_placeholders(install, uninstall):
    """
    {property:...} wirkt nur in [install] property_args, und $Name$ in
    [install] args bliebe am Client unersetzt. Beides bricht hier ab.
    """
    install = install or {}
    places = [("[install] args", install.get("args", "")),
            ("[install] command", install.get("command", "")),
            ("[uninstall] command", (uninstall or {}).get("command", ""))]
    places += [("[install] msiProperties", e) for e in install.get("msiProperties", []) or []]
    env = install.get("environment")
    if isinstance(env, dict):
        places += [("[install] environment", w) for w in env.values()]
    for place, value in places:
        if isinstance(value, str) and "{property:" in value:
            raise BuildError(
                place + " enthaelt {property:...}. Properties wirken nur in "
                "[install] property_args - dort ist jeder Eintrag eine Einheit, "
                "die bei leerem Wert entfaellt.")
    args = install.get("args", "")
    if isinstance(args, str) and re.search(r"\$\w+\$", args):
        raise BuildError(
            "[install] args enthaelt etwas der Form $Name$:\n    " + args + "\n"
            "opsi-script ersetzt das am Client nicht, es kaeme woertlich beim "
            "Installer an. Eigene Properties gehoeren als {property:name} nach "
            "[install] property_args.")


def render_property_args(entries):
    """
    [Sub_ofw_product_property_args] - haengt die Eintraege aus
    [install] property_args an $InstallerArgs$ an. Aufgerufen aus
    setup.opsiscript, sobald feststeht, dass installiert wird, und bevor
    am System etwas geaendert wird.
    """
    out = ["", "[Sub_ofw_product_property_args]"]
    if not entries:
        out.append('comment "Keine Argumente aus Properties konfiguriert."')
        return out
    for entry in entries:
        out += [
            "; " + entry["text"],
            'Set $OfwPropArg$  = ""',
            'Set $OfwPropSkip$ = ""',
        ]
        for chunk in entry["chunks"]:
            if chunk[0] == "text":
                out.append("Set $OfwPropArg$  = $OfwPropArg$ + " + o_expression(chunk[1]))
                continue
            _kind, name, required = chunk
            out += [
                "Set $OfwPropValue$ = trim(GetProductProperty(" + o_str(name) + ', ""))',
                'if $OfwPropValue$ = ""',
                "\tSet $OfwPropSkip$ = " + o_str(name),
            ]
            if required:
                out += [
                    "\tSet $OfwFailMsg$ = " + o_str(
                        "Die Property " + name + " ist leer, wird fuer die Installation "
                        "aber benoetigt. Bitte in configed einen Wert eintragen."),
                    "\tSub_ofw_fail",
                ]
            out += [
                "endif",
                "if not(strPos($OfwPropValue$, '\"') = \"0\")",
                "\tSet $OfwFailMsg$ = " + o_str(
                    "Die Property " + name + " enthaelt ein doppeltes "
                    "Anfuehrungszeichen. Es zerbraeche den Installeraufruf."),
                "\tSub_ofw_fail",
                "endif",
            ]
            placeholder = "{property:" + name + "}"
            position = entry["text"].find(placeholder)
            if position >= 0:
                before = entry["text"][:position]
                after = entry["text"][position + len(placeholder):]
                quoted = before.count('"') % 2 == 1 and '"' in after
                if quoted:
                    out += [
                        "Set $OfwTmp$ = takeString(-1, splitString($OfwPropValue$, \"\\\"))",
                        "if (not(strPos($OfwPropValue$, \"\\\") = \"0\")) and ($OfwTmp$ = \"\")",
                        "\tSet $OfwFailMsg$ = " + o_str(
                            "Die Property " + name + " endet auf einen abschliessenden "
                            "Rueckwaertsschr. In Anfuehrungszeichen wuerde er das "
                            "schliessende Anfuehrungszeichen maskieren."),
                        "\tSub_ofw_fail",
                        "endif",
                    ]
            out += [
                "Set $OfwPropArg$  = $OfwPropArg$ + $OfwPropValue$",
            ]
        out += [
            'if $OfwPropSkip$ = ""',
            '\tif $InstallerArgs$ = ""',
            "\t\tSet $InstallerArgs$ = $OfwPropArg$",
            "\telse",
            '\t\tSet $InstallerArgs$ = $InstallerArgs$ + " " + $OfwPropArg$',
            "\tendif",
            "else",
            '\tcomment "Property " + $OfwPropSkip$ + " ist leer - Argument entfaellt: " + '
            + o_expression(entry["text"]),
            "endif",
        ]
    return out


def payload_inventory(base):
    """Alle paketierten Dateien; Links auch in ungenutzten Teilbaeumen ablehnen."""
    def checked_stat(path):
        try:
            info = os.lstat(path)
        except OSError as error:
            raise BuildError("Payload kann nicht geprueft werden: " + str(error)) from error
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
            raise BuildError(
                "Payload darf keine Links oder Verzeichnis-Verknuepfungen "
                "enthalten: " + path
            )
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise BuildError("Payload enthaelt keine regulaere Datei/Verzeichnis: " + path)
        return info

    try:
        os.lstat(base)
    except FileNotFoundError:
        return []
    except OSError as error:
        raise BuildError("Payload kann nicht geprueft werden: " + str(error)) from error
    if not stat.S_ISDIR(checked_stat(base).st_mode):
        raise BuildError("Payload muss ein Verzeichnis sein: " + base)

    def walk_error(error):
        raise BuildError("Payload kann nicht gelesen werden: " + str(error)) from error

    files = []
    for root, directories, names in os.walk(base, onerror=walk_error):
        directories.sort()
        for name in directories:
            checked_stat(os.path.join(root, name))
        for name in sorted(names):
            full = os.path.join(root, name)
            checked_stat(full)
            files.append(os.path.relpath(full, base))
    return files


def collect_payload(product_dir, cfg):
    """
    Ermittelt, welche Dateien aus payload/ wohin kopiert werden.

    Zwei Schreibweisen in product.toml:

        [[payload]]
        from = "plugins"
        to   = "%ProgramFiles64Dir%\\\\Notepad++\\\\plugins"

    und die aeltere, die ein einzelnes Ziel fuer das ganze payload/ setzt:

        [post]
        payload_target = "..."

    Rueckgabe: (paare, dateien)
      paare   -> [(quell-unterverzeichnis, zielpfad), ...]
      dateien -> [vollstaendiger zielpfad, ...]

    Die Dateiliste entsteht beim Bauen und wandert ins Paket. Die
    Deinstallation entfernt dadurch genau die Dateien, die dieses Produkt
    abgelegt hat - und nicht das ganze Zielverzeichnis, in dem auch
    fremde Dateien liegen koennen.
    """
    pairs = []
    for entry in cfg.get("payload", []):
        source = entry.get("from") or ""
        target = entry.get("to") or ""
        for key, value in (("from", source), ("to", target)):
            if not isinstance(value, str):
                raise BuildError("[[payload]] " + key + " muss ein Text sein.")
            inline_text(value, "[[payload]] " + key)
        source, target = source.strip(), target.strip()
        if not target:
            raise BuildError("Ein Eintrag unter [[payload]] hat kein Ziel (to).")
        pairs.append((source, target))

    single_target = cfg.get("post", {}).get("payload_target") or ""
    if not isinstance(single_target, str):
        raise BuildError("post.payload_target muss ein Text sein.")
    inline_text(single_target, "post.payload_target")
    single_target = single_target.strip()
    if single_target:
        if pairs:
            raise BuildError(
                "In product.toml stehen sowohl [[payload]]-Eintraege als auch "
                "[post] payload_target. Bitte nur eine der beiden Schreibweisen "
                "verwenden - [[payload]] ist die allgemeinere."
            )
        pairs.append(("", single_target))

    normalized = []
    for source, target in pairs:
        for value in (source, target):
            if "|" in value or ">>" in value:
                raise BuildError(
                    "Payload-Pfade duerfen weder '|' noch '>>' enthalten: " + value
                )
        parts = source.replace("\\", "/").split("/")
        if ntpath.splitdrive(source)[0] or source.startswith(("/", "\\")) or ".." in parts:
            raise BuildError(
                "[[payload]] from muss relativ unter payload/ liegen, ohne "
                "Laufwerk, absoluten Pfad oder '..': " + repr(source)
            )
        normalized.append(("\\".join(part for part in parts if part not in ("", ".")),
                           target))
    pairs = normalized

    payload_root = os.path.join(product_dir, "payload")
    inventory = payload_inventory(payload_root)
    files = []
    for source, target in pairs:
        relative_source = source.replace("\\", os.sep)
        base = os.path.join(payload_root, relative_source)
        if not os.path.isdir(base):
            raise BuildError(
                "Das Quellverzeichnis fuer die Payload gibt es nicht:\n    "
                + base + "\nEs muss unterhalb von products/<id>/payload/ liegen."
            )
        found = False
        prefix = relative_source + os.sep if relative_source else ""
        for path in inventory:
            if os.path.normcase(path).startswith(os.path.normcase(prefix)):
                relative = path[len(prefix):].replace(os.sep, "\\")
                files.append(target.rstrip("\\") + "\\" + relative)
                found = True
        if not found:
            raise BuildError(
                "Im Quellverzeichnis liegt keine einzige Datei:\n    " + base
            )

    for value in files:
        inline_text(value, "Payload-Zieldatei")
        if "|" in value or ">>" in value:
            raise BuildError(
                "Pfade duerfen weder '|' noch '>>' enthalten - diese Zeichen "
                "trennen die Listen im erzeugten Skript: " + value
            )
    return pairs, files


def normalize_processes(names):
    """Prozessnamen ohne .exe - Get-Process erwartet den blossen Namen."""
    out = []
    for name in names:
        clean = str(name).strip()
        if clean.lower().endswith(".exe"):
            clean = clean[:-4]
        if clean:
            out.append(clean)
    return out


# ---------------------------------------------------------------------
# Hauptarbeit
# ---------------------------------------------------------------------

def build(root, product_id):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", product_id):
        raise BuildError("Ungueltige Produkt-ID: " + product_id)
    parent = os.path.join(root, "build")
    os.makedirs(parent, exist_ok=True)
    final = os.path.join(parent, product_id)
    with tempfile.TemporaryDirectory(prefix=".ofw-build-", dir=parent) as folder:
        staged = os.path.join(folder, "new")
        _, version, package_version, warnings = _build(root, product_id, staged)
        backup = folder + ".previous"
        had_previous = os.path.exists(final)
        if had_previous:
            os.replace(final, backup)
        try:
            os.replace(staged, final)
        except OSError:
            if had_previous:
                try:
                    os.replace(backup, final)
                except OSError as exc:
                    raise BuildError(
                        "Build konnte nicht wiederhergestellt werden. "
                        "Der bisherige Build bleibt erhalten unter: " + backup) from exc
            raise
        if had_previous:
            shutil.rmtree(backup)
    return final, version, package_version, warnings


def _build(root, product_id, build_dir):
    product_dir = os.path.join(root, "products", product_id)
    if not os.path.isdir(product_dir):
        raise BuildError("Kein Produktverzeichnis: " + product_dir)

    toml_path = os.path.join(product_dir, "product.toml")
    cfg = load_toml(toml_path)
    errors = configuration_errors(cfg)
    if errors:
        raise BuildError("\n".join(errors))

    product = cfg.get("product", {})
    source = cfg.get("source", {})
    detect = cfg.get("detect", {})
    install = cfg.get("install", {})
    uninstall = cfg.get("uninstall", {})
    post = cfg.get("post", {})
    cleanup = cfg.get("cleanup", {})

    framework = load_framework(root)
    prefix = (framework.get("products", {}).get("prefix") or "").strip()

    pid = require(cfg, "product", "id", toml_path)
    if pid != product_id:
        raise BuildError(
            "Die id in product.toml ({0}) passt nicht zum Verzeichnisnamen ({1}).".format(
                pid, product_id
            )
        )

    # Die ID in opsi bekommt das Praefix aus framework.toml. Lokal
    # bleibt alles beim Verzeichnisnamen - das Praefix steht dadurch an
    # genau einer Stelle und laesst sich spaeter zentral aendern.
    opsi_id = prefix + pid
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", opsi_id):
        raise BuildError(
            "Die opsi-Produkt-ID '{0}' ist unzulaessig. Erlaubt sind "
            "Kleinbuchstaben, Ziffern, Punkt, Bindestrich und Unterstrich; "
            "das erste Zeichen muss ein Buchstabe oder eine Ziffer sein.\n"
            "Zusammengesetzt aus dem Praefix '{1}' (framework.toml bzw. framework.local.toml) und der "
            "id '{2}' (product.toml).".format(opsi_id, prefix, pid)
        )

    # Frueh pruefen: ein Ring in den Abhaengigkeiten laesst sich hier
    # billig finden, waehrend opsi ihn erst auf dem Client bemerkt.
    check_dependency_cycle(root, pid)

    installer_type = require(cfg, "source", "type", toml_path)
    if installer_type not in VALID_TYPES:
        raise BuildError(
            "Unbekannter source.type '{0}'. Zulaessig: {1}".format(
                installer_type, ", ".join(VALID_TYPES)
            )
        )
    spec = INSTALLER_TYPES[installer_type]
    needs_installer = spec["needs_installer"]

    # Payload: welche Dateien werden wohin kopiert
    payload_pairs, payload_files = collect_payload(product_dir, cfg)
    if not needs_installer and not payload_pairs:
        raise BuildError(
            'Bei source.type = "' + installer_type + '" muss mindestens ein '
            "[[payload]]-Eintrag angegeben sein - sonst wuerde das Paket nichts tun."
        )

    installer_rel = source.get("installer") or ""
    installer_name = ""
    installer_path = ""
    if needs_installer:
        if not installer_rel:
            raise BuildError(
                "In {0} fehlt der Pflichteintrag [source] installer.".format(toml_path)
            )
        installer_path = os.path.join(product_dir, installer_rel)
        installer_name = os.path.basename(installer_rel)
        # Bei einem Ordner als Quelle muss die genannte Datei oben in
        # files/ liegen: aufgerufen wird sie am Client als
        # %ScriptPath%\files\<name>, und mitkopiert wird ihr Ordner.
        if spec["copy_source_dir"] == "tree" and \
                os.path.dirname(installer_rel.replace("\\", "/")) != "files":
            raise BuildError(
                'Bei source.type = "' + installer_type + '" muss [source] installer '
                "direkt unter files/ liegen, zum Beispiel\n"
                '    installer = "files/treiber.inf"\n'
                "Gefunden: " + installer_rel + "\nDer ganze Ordner files/ kommt "
                "samt Unterordnern ins Paket - die .inf-Datei gehoert nach oben, "
                "ihre Dateien bleiben relativ dazu liegen.")
        if not os.path.isfile(installer_path):
            raise BuildError(
                "Die Installerdatei fehlt: {0}\n"
                "Datei ablegen und danach unter Windows bin/win/probe.py ausfuehren.".format(
                    installer_path
                )
            )
    elif installer_rel:
        raise BuildError(
            'Bei source.type = "' + installer_type + '" darf keine Installerdatei '
            "angegeben werden. [source] installer bitte entfernen."
        )

    # --- probe.json: Bruecke von der Windows-Seite --------------------
    # Ohne Installerdatei gibt es nichts zu analysieren.
    probe = {}
    warnings = []
    probe_path = os.path.join(product_dir, "probe.json")
    if needs_installer:
        if not os.path.isfile(probe_path):
            raise BuildError(
                "Es fehlt {0}.\n"
                "Unter Windows ausfuehren:  python bin\\win\\probe.py {1}".format(
                    probe_path, product_id
                )
            )
        with open(probe_path, encoding="utf-8") as handle:
            probe = json.load(handle)

        actual_size = os.path.getsize(installer_path)
        if probe.get("installer") != installer_name or probe.get("size") != actual_size:
            raise BuildError(
                "probe.json passt nicht zur vorliegenden Installerdatei.\n"
                "  probe.json : {0} ({1} Byte)\n"
                "  vorhanden  : {2} ({3} Byte)\n"
                "Vermutlich wurde eine neue Version abgelegt, ohne probe.py erneut "
                "auszufuehren. Unter Windows nachholen:  python bin\\win\\probe.py {4}".format(
                    probe.get("installer"), probe.get("size"),
                    installer_name, actual_size, product_id,
                )
            )

        detected = probe.get("detected_type")
        if detected and detected != installer_type:
            warnings.append(
                "probe.py hat den Installer als '{0}' erkannt, in product.toml steht "
                "'{1}'. Wenn der Hersteller den Installertyp gewechselt hat, muss "
                "source.type angepasst werden.".format(detected, installer_type)
            )

        # --- Featurenamen gegen die Datei pruefen ---------------------
        # Ein ADDLOCAL mit einem Feature, das die MSI nicht kennt, laesst
        # sich fehlerfrei bauen und scheitert erst auf dem Client - mit
        # einer Meldung, die den falschen Namen nicht nennt. Nach einem
        # Versionswechsel benennen Hersteller Features durchaus um.
        # Deshalb hier abbrechen, solange der Fehler noch billig ist.
        wanted_features = install.get("addLocal", [])
        existing_features = [f["name"] for f in probe.get("features", [])]
        if wanted_features and existing_features:
            missing = [f for f in wanted_features
                       if f not in existing_features]
            if missing:
                raise BuildError(
                    "install.addLocal nennt Features, die es in dieser Datei nicht "
                    "gibt:\n"
                    "  unbekannt : " + ", ".join(missing) + "\n"
                    "  vorhanden : " + ", ".join(existing_features) + "\n\n"
                    "Entweder wurden die Features vom Hersteller umbenannt, dann "
                    "products/{0}/product.toml anpassen, oder es liegt ein Tippfehler "
                    "vor. Ein ADDLOCAL mit unbekanntem Feature bricht die Installation "
                    "auf dem Client mit einer Meldung ab, die den Namen nicht nennt."
                    .format(product_id)
                )
        elif wanted_features and not existing_features:
            warnings.append(
                "install.addLocal ist gesetzt, aber probe.json kennt keine Features. "
                "Die Auswahl kann nicht geprueft werden und wird ungeprueft "
                "uebernommen."
            )

    # --- Version: product.toml uebersteuert probe.json ----------------
    # Bei manchen Typen gibt es in der Datei ueberhaupt keine brauchbare
    # Versionsangabe. Ein Windows-Update traegt keine; das, was opsi
    # vergleichen soll, ist das Erscheinungsdatum. Fuer diese Typen wird
    # probe.json als Versionsquelle gar nicht erst befragt, damit nicht
    # aus Versehen irgendein Rest daraus die Paketversion bestimmt.
    if spec["version_required"] and not source.get("version"):
        if spec["detect_mode"] == "bios":
            # Die Datei traegt schon eine Version - aber die des
            # Update-Rahmens. Gegen die Paketversion prueft der Client nach
            # dem Neustart, was Win32_BIOS meldet.
            raise BuildError(
                'Bei source.type = "' + installer_type + '" ist die Version in '
                "der Datei die des Update-Rahmens,\nnicht die des BIOS.\n"
                "Bitte in products/{0}/product.toml eintragen:\n"
                "    [source]\n"
                '    version = "1.28.0"    # BIOS-Version von der '
                "Dell-Downloadseite\n\n"
                "Gegen diesen Wert prueft der Client nach dem Neustart, was "
                "Win32_BIOS meldet.\nEr muss deshalb genau so aussehen, wie das "
                "BIOS-Setup die Version anzeigt.".format(product_id)
            )
        raise BuildError(
            'Bei source.type = "' + installer_type + '" traegt die Datei selbst '
            "keine Version.\n"
            "Bitte in products/{0}/product.toml eintragen:\n"
            "    [source]\n"
            '    version = "2026.06.09"    # Erscheinungsdatum des Updates\n\n'
            "Die Version ist das, was opsi vergleicht. Das Erscheinungsdatum in "
            "der Form JJJJ.MM.TT\nsortiert richtig und ist der Ausgabe des "
            "Herstellers eindeutig zuzuordnen.".format(product_id)
        )

    if spec["version_required"]:
        version = source.get("version")
    else:
        version = source.get("version") or probe.get("version") or ""
    if not version:
        if not needs_installer:
            raise BuildError(
                'Bei source.type = "' + installer_type + '" gibt es keine Datei, aus '
                "der sich eine Version lesen liesse.\n"
                "Bitte in products/{0}/product.toml eintragen:\n"
                "    [source]\n"
                '    version = "2026.09"\n\n'
                "Die Version ist das, was opsi vergleicht: erhoehen Sie sie bei jeder "
                "inhaltlichen Aenderung, sonst rollt das Paket nicht neu aus."
                .format(product_id)
            )
        raise BuildError(
            "Keine Produktversion ermittelbar. Entweder liefert die Datei keine "
            "Versionsangabe, dann source.version in product.toml eintragen, oder "
            "probe.py erneut ausfuehren."
        )

    # Eine unglaubwuerdige Version ist gefaehrlicher als gar keine: das
    # Paket liesse sich bauen, wuerde einmal installiert und danach nie
    # wieder aktualisiert, weil die auf dem Client gefundene Version
    # dauerhaft neuer waere als die Paketversion. Deshalb Abbruch.
    if not source.get("version") and probe.get("version_trusted") is False:
        # Der Name, unter dem der Hersteller die Datei ausliefert, traegt
        # die Version meist mit. probe.py legt sie daneben - dann steht
        # hier der tatsaechliche Wert statt einer erfundenen Beispielzahl.
        name_origin = probe.get("version_from_name_source") or ""
        origin = ""
        if name_origin:
            origin = ("  Dieser Wert stammt aus dem Namen beim Hersteller\n"
                        "  (" + name_origin + ") und ist zu pruefen.\n")
        raise BuildError(
            "Die aus der Datei gelesene Version ist nicht verwendbar.\n"
            "  " + (probe.get("version_note") or "") + "\n\n"
            "Die echte Programmversion in products/{0}/product.toml eintragen:\n"
            "    [source]\n"
            '    version = "{1}"\n'
            "{2}\n"
            "Warum das wichtig ist: mit einer falschen Paketversion wuerde das\n"
            "Produkt einmal installiert und danach als 'bereits neuer installiert'\n"
            "uebersprungen - spaetere Updates kaemen nie auf den Clients an."
            .format(product_id, probe.get("version_from_name") or "140.3.0", origin)
        )
    version = sanitize_version(version)
    package_version = str(cfg.get("package", {}).get("version", 1))
    if not re.fullmatch(r"[A-Za-z0-9.]{1,16}", package_version):
        raise BuildError(
            "Ungueltige package.version: " + package_version
            + ". Erlaubt sind 1 bis 16 Buchstaben, Ziffern oder Punkte.")

    # --- MSI-ProductCode ---------------------------------------------
    product_code = detect.get("msiProductCode") or probe.get("product_code") or ""

    # --- Zielverzeichnis frisch anlegen -------------------------------
    client_data = os.path.join(build_dir, "CLIENT_DATA")
    opsi_dir = os.path.join(build_dir, "OPSI")
    os.makedirs(os.path.join(client_data, "files"))
    os.makedirs(opsi_dir)

    common = os.path.join(root, "common")
    for name in FRAMEWORK_FILES:
        shutil.copy2(os.path.join(common, "CLIENT_DATA", name),
                     os.path.join(client_data, name))
    for name in ("preinst", "postinst"):
        target = os.path.join(opsi_dir, name)
        shutil.copy2(os.path.join(common, "OPSI", name), target)
        os.chmod(target, 0o755)

    if needs_installer and spec["copy_source_dir"] == "tree":
        # Der ganze Ordner samt Unterordnern: eine INF nennt ihre Dateien
        # relativ zu sich selbst. files/ gibt es im Paket schon, deshalb
        # dirs_exist_ok.
        shutil.copytree(os.path.dirname(installer_path),
                        os.path.join(client_data, "files"), dirs_exist_ok=True)
    elif needs_installer and spec["copy_source_dir"]:
        # Nicht nur die eine Datei: DISM sucht die noetigen
        # Checkpoint-Updates im Verzeichnis der Zieldatei. Sie muessen
        # also mit ins Paket, sonst scheitert ein Client, der die
        # Zwischenstufe noch nicht hat.
        source_dir = os.path.dirname(installer_path)
        carried_over = []
        for name in sorted(os.listdir(source_dir)):
            full = os.path.join(source_dir, name)
            if os.path.isfile(full):
                shutil.copy2(full, os.path.join(client_data, "files", name))
                carried_over.append(name)
        if len(carried_over) > 1:
            sys.stderr.write(
                "Hinweis: {0} Dateien aus {1} kommen ins Paket ({2}).\n"
                "Bei einem Windows-Update ist das gewollt - DISM waehlt daraus die "
                "noetigen\nCheckpoint-Updates aus. Alles andere gehoert dort nicht "
                "hin.\n".format(len(carried_over), source_dir, ", ".join(carried_over))
            )
    elif needs_installer:
        shutil.copy2(installer_path, os.path.join(client_data, "files", installer_name))

    transform_name = ""
    if source.get("transform"):
        transform_src = os.path.join(product_dir, source["transform"])
        if not os.path.isfile(transform_src):
            raise BuildError("Die konfigurierte Transform-Datei fehlt: " + transform_src)
        transform_name = os.path.basename(source["transform"])
        shutil.copy2(transform_src, os.path.join(client_data, "files", transform_name))

    payload_src = os.path.join(product_dir, "payload")
    if os.path.isdir(payload_src):
        shutil.copytree(payload_src, os.path.join(client_data, "payload"))

    # --- Bild fuer das Installationsfenster ---------------------------
    # Wird unter festem Namen abgelegt, damit die opsi-script-Zeile eine
    # Konstante bleibt; nur die Endung wandert mit, weil opsi-script das
    # Format daran erkennt.
    icon_ref = ""
    icon_rel = (product.get("icon") or "").strip()
    if icon_rel:
        icon_src = os.path.join(product_dir, icon_rel.replace("/", os.sep))
        if not os.path.isfile(icon_src):
            raise BuildError(
                "Das konfigurierte Bild fehlt: " + icon_src + "\n"
                "[product] icon verweist auf eine Datei relativ zum "
                "Produktverzeichnis, zum Beispiel icon = \"icon.png\"."
            )
        extension = os.path.splitext(icon_src)[1].lower()
        if extension not in ICON_EXTENSIONS:
            raise BuildError(
                "Als Bild im Installationsfenster kann opsi-script nur PNG, BMP "
                "oder JPG anzeigen, nicht '" + extension + "'."
            )
        icon_name = "product-icon" + extension
        shutil.copy2(icon_src, os.path.join(client_data, icon_name))
        icon_ref = "%ScriptPath%" + chr(92) + icon_name
        for note in check_image_size(icon_src):
            warnings.append(note)

    # --- product.opsiinc ---------------------------------------------
    needle, match_mode = split_display_name(detect.get("displayName", ""))
    features_default = ",".join(install.get("addLocal", []))
    tasks_default, tasks_all = resolve_tasks(spec, install, probe, product_id)
    type_default, types_all = resolve_setup_type(spec, install, probe, product_id)
    # Was der Typ selbst als Erfolg kennt, gilt immer - zusaetzlich zu dem,
    # was product.toml nennt. Sonst fehlte der Code in jeder Datei, die
    # ihre Liste ausdruecklich hinschreibt, und das tun alle erzeugten.
    ok_codes = list(install.get("exitCodesOk", [0, 3010, 1641]))
    ok_codes += [c for c in spec["ok_codes"] if c not in ok_codes]
    exit_codes = ",".join(str(c) for c in ok_codes)
    # "[259] Text|[...] Text": am Client sucht Sub_ofw_check_exitcode den
    # Eintrag zum Code heraus. Weder | noch Anfuehrungszeichen im Text.
    exit_code_notes = "|".join("[{0}] {1}".format(code, text)
                               for code, text in sorted(spec["code_notes"].items()))
    processes = ",".join(normalize_processes(install.get("blockingProcesses", [])))

    # Platzbedarf fuer die lokale Kopie (Property copy_to_local):
    # tatsaechliche Dateigroesse plus Reserve, aufgerundet auf MB. Wird
    # hier berechnet, damit im opsi-Skript nicht gerechnet werden muss.
    # Die Reserve war fest 50 MB. Das reicht fuer einen 60-MB-Installer,
    # nicht aber fuer ein 5 GB grosses Windows-Update, waehrend dessen
    # Einspielen Windows selbst noch Platz braucht. Deshalb 50 MB oder
    # 10 Prozent, je nachdem was mehr ist.
    copy_space_mb = ""
    if needs_installer:
        size = 0
        # Mit Unterordnern: die lokale Kopie nimmt sie mit (copy -s), und
        # ein Treiberpaket besteht haeufig aus mehreren.
        for folder, _subfolders, names in os.walk(os.path.join(client_data, "files")):
            for name in names:
                size += os.path.getsize(os.path.join(folder, name))
        copy_space_mb = str(size // 1048576 + max(50, size // 10485760))

    # detect.versionCommand: eine PowerShell-Zeile, die die installierte
    # Version ausgibt.
    #
    # Der Wert landet als $DetectVersionCommand$ in product.opsiinc und
    # wird von dort an powershellCall gereicht. opsi-script ersetzt
    # Variablen in einem Durchgang - stuende im Befehl selbst etwas der
    # Form $Name$, bliebe es unersetzt stehen oder wuerde durch eine
    # Frameworkvariable ersetzt. Beides waere still falsch, deshalb der
    # Abbruch. PowerShell-Schreibweisen ohne abschliessendes Dollar
    # ($_, $k, $($x.y)) sind unproblematisch und bleiben erlaubt.
    version_command = str(detect.get("versionCommand", "")).strip()
    if not version_command and spec["detect_command"]:
        # Der Typ weiss selbst, wie man nachsieht - bei einem Treiberpaket
        # im Treiberspeicher, ueber den Namen der .inf. Ein eigener
        # versionCommand in product.toml geht vor.
        version_command = spec["detect_command"].replace(
            "{installer_name}", installer_name)
    if version_command and re.search(r"\$\w+\$", version_command):
        raise BuildError(
            "detect.versionCommand enthaelt etwas der Form $Name$:\n"
            "    " + version_command + "\n"
            "opsi-script wuerde das als eigene Variable lesen. Den Befehl "
            "ohne diese\nSchreibweise formulieren - $_ und $($x.y) sind "
            "in Ordnung."
        )

    # Erkennungsweg. Haengt am Produkt, nicht am Installertyp - siehe
    # resolve_detect_mode(). Beide Fehler unten wuerden sonst erst auf dem
    # Client auffallen, und dort als Fehlschlag NACH dem Neustart.
    detect_mode = resolve_detect_mode(spec, detect)
    detect_kb = str(detect.get("kb", "")).strip().upper()
    detect_package_name = str(detect.get("packageName", "")).strip()

    # Laesst sich das Produkt entfernen? Der Typ gibt eine Vorgabe, das
    # Produkt entscheidet. Zwei Dinge haengen daran:
    #
    #   1. Die Deinstallation schlaegt mit Begruendung fehl, statt still
    #      Erfolg zu melden. Ein Paket darf nie "deinstalliert" melden,
    #      wenn nichts geschehen ist - dieselbe Regel wie bei "installed".
    #   2. Wichtiger im Alltag: eine Aktualisierung entfernt die
    #      Vorversion NICHT mehr, sondern installiert darueber. Ohne das
    #      brach jedes Update dieser Produkte im Schritt "vorher
    #      entfernen" ab, weil es keinen Weg zum Entfernen gibt.
    uninstall_possible, removal_note = resolve_uninstall(
        spec, uninstall, product_id)
    overinstall = resolve_overinstall(spec, install, uninstall_possible)

    if detect_mode == "osbuild" and not str(detect.get("targetBuild", "")).strip():
        raise BuildError(
            "Der Erkennungsweg ist \"osbuild\" (Vergleich der "
            "Windows-Buildnummer), aber\n[detect] targetBuild fehlt.\n\n"
            "Ist es ein Kumulativupdate, gehoert die Zielbuildnummer nach "
            "products/{0}/product.toml:\n"
            "    [detect]\n"
            '    targetBuild = "26200.9168"    # steht im Titel des Updates '
            "in Klammern\n\n"
            "Ist es etwas anderes - ein .NET-Rollup, ein "
            "Servicing-Stack-Update, die\nDefender-Plattform -, dann aendert "
            "es die Windows-Buildnummer nicht. Dann statt\ndessen die "
            "KB-Nummer eintragen:\n"
            "    [detect]\n"
            '    kb = "KB5120708"'.format(product_id)
        )

    if detect_mode == "kb" and not detect_kb:
        raise BuildError(
            "Der Erkennungsweg ist \"kb\", aber [detect] kb fehlt.\n"
            "Bitte in products/{0}/product.toml eintragen:\n"
            "    [detect]\n"
            '    kb = "KB5120708"    # so, wie sie im Dateinamen des '
            "Updates steht".format(product_id)
        )

    if detect_mode == "package" and not detect_package_name:
        raise BuildError(
            'Der Erkennungsweg ist "package", aber [detect] packageName fehlt.\n'
            "Die CBS-Paketidentitaet steht in der XML-Datei innerhalb der MSU."
        )

    if detect_package_name and not re.fullmatch(
            r"[A-Za-z0-9._-]+~[0-9A-Fa-f]{16}~[A-Za-z0-9_-]+~"
            r"[A-Za-z0-9-]*~\d+(?:\.\d+)+",
            detect_package_name):
        raise BuildError(
            "[detect] packageName hat nicht die erwartete CBS-Form "
            "Name~PublicKeyToken~Architektur~Sprache~Version: "
            + detect_package_name)

    if detect_kb and not re.fullmatch(r"KB\d{6,8}", detect_kb):
        raise BuildError(
            "[detect] kb = \"" + detect_kb + "\" hat nicht die erwartete "
            "Form KB gefolgt von Ziffern,\nzum Beispiel KB5120708."
        )

    install_cmd = ""
    if needs_installer:
        install_cmd = render_install_command(
            installer_type, installer_name, opsi_id, install)

    # Deinstallation: was product.toml sagt, sonst das Skript des Typs.
    # Ein Treiberpaket hat keinen Uninstall-Eintrag in der Registry; es
    # wird ueber seinen Originalnamen im Treiberspeicher gesucht und dort
    # entfernt.
    uninstall_command = str(uninstall.get("command", "") or "")
    if not uninstall_command.strip() and spec["uninstall_script"] and uninstall_possible:
        uninstall_command = encoded_powershell(spec["uninstall_script"].replace(
            "{installer_name}", installer_name))

    # Eigene Properties im Installeraufruf - siehe property_arg_entries().
    check_property_placeholders(install, uninstall)
    own_properties = own_property_entries(cfg)
    own_arguments = property_arg_entries(install, installer_type, own_properties)

    # Umgebungsvariablen fuer den Installer - siehe environment_entries().
    # Die Laenge hier ist nur eine Untergrenze: %ScriptPath% und die
    # Properties kommen erst am Client dazu, dort wird noch einmal geprueft.
    env_preamble = environment_set(environment_entries(install, installer_type))
    if env_preamble:
        length = len(environment_wrap(
            " ".join([install_cmd, str(install.get("args", ""))]
                     + [e["text"] for e in own_arguments]), env_preamble))
        if length > CMD_MAX_CHAR:
            raise BuildError(
                "Mit [install] environment laeuft der Installer ueber cmd.exe, und "
                "der Aufruf waere schon hier {0} Zeichen lang. cmd.exe verarbeitet "
                "hoechstens {1}.".format(length, CMD_MAX_CHAR)
            )

    lines = [
        "; =====================================================================",
        "; product.opsiinc - ERZEUGT von bin/build/generate.py",
        "; Nicht von Hand aendern. Quelle: products/{0}/product.toml".format(product_id),
        "; opsi-Produkt-ID: {0}".format(opsi_id),
        "; =====================================================================",
        "",
        set_line("ProductId", opsi_id),
        set_line("ProductName", product.get("name", pid)),
        # Bild im Installationsfenster; leer = es wird keines gezeigt.
        set_line("ProductIcon", icon_ref),
        set_line("ProductVersion", version),
        set_line("InstallerType", installer_type),
        set_line("InstallerFile", installer_name),
        set_line("MsiProductCode", product_code),
        set_line("MsiTransform", transform_name),
        set_line("DefaultFeatures", features_default),
        # Inno-Aufgaben. AllTasks leer = das Produkt hat keine Auswahl.
        # DefaultTasks "installer_default" = nichts anhaengen; leer =
        # ausdruecklich keine Aufgabe.
        set_line("DefaultTasks", ",".join(tasks_default or [])),
        set_line("AllTasks", ",".join(tasks_all)),
        # Inno-Setup-Typ. AllSetupTypes leer = keine Typauswahl.
        set_line("DefaultSetupType", type_default or ""),
        set_line("AllSetupTypes", ",".join(types_all)),
        set_line("InstallerArgs", install.get("args", "")),
        set_line("UninstallCommand", uninstall_command),
        # "false" = nur installieren und aktualisieren, nie entfernen.
        set_line("UninstallPossible",
                 "true" if uninstall_possible else "false"),
        set_line("UninstallNote", removal_note),
        # "true" = beim Aktualisieren nicht vorher entfernen, sondern
        # darueber installieren. Nicht dasselbe wie UninstallPossible:
        # Edge laesst sich sehr wohl deinstallieren, beim Update ist das
        # Entfernen aber ueberfluessig - der Installer kann es selbst.
        set_line("Overinstall", "true" if overinstall else "false"),
        "",
        "; Fester Teil des Installeraufrufs, zusammengesetzt aus",
        "; INSTALLER_TYPES in bin/build/generate.py. Die von den",
        "; Properties abhaengigen Teile haengt ofw-install.opsiinc an.",
        set_line("InstallCmdPrefix", install_cmd),
        # [install] environment als Vorspann fuer cmd.exe. Leer = der
        # Installer wird wie bisher direkt gestartet.
        "Set $InstallEnvSet$".ljust(28) + " = " + o_expression(env_preamble),
        set_line("RuntimeArgSlots", ",".join(spec["runtime_args"])),
        set_line("UninstallSilentArgs", spec["uninstall_args"]),
        "",
        set_line("DetectDisplayName", detect.get("displayName", "")),
        set_line("DetectNeedle", needle),
        set_line("DetectMatchMode", match_mode),
        set_line("DetectExePath", detect.get("exePath", "")),
        # Leer = Registry-Kaskade (Uninstall-Schluessel, Programmdatei,
        # opsi-Marker). "osbuild" = Vergleich der Windows-Buildnummer
        # gegen DetectTargetBuild; "kb" = ist diese KB online als Paket
        # installiert. Was gilt, entscheidet resolve_detect_mode() aus
        # product.toml - nicht der Installertyp.
        set_line("DetectMode", detect_mode),
        set_line("DetectTargetBuild", str(detect.get("targetBuild", ""))),
        set_line("DetectKb", detect_kb),
        set_line("DetectPackageName", detect_package_name),
        # PowerShell-Zeile, die die installierte Version ausgibt. Fuer
        # Produkte, die keinen Uninstall-Eintrag hinterlassen - etwa
        # Defender-Signaturen. Leer = die Registry-Kaskade entscheidet.
        set_line("DetectVersionCommand", version_command),
        "",
        set_line("ExitCodesOk", exit_codes),
        # Aus der Typtabelle, nicht aus product.toml: was ein Exitcode
        # bedeutet, haengt am Installer, nicht am einzelnen Programm.
        set_line("RebootExitCodes", ",".join(str(c) for c in spec["reboot_codes"])),
        set_line("SkipExitCodes", ",".join(str(c) for c in spec["skip_codes"])),
        # Was ein Erfolgscode bei diesem Typ bedeutet - steht am Client
        # neben dem Code im Log. Leer bei den meisten Typen.
        set_line("ExitCodeNotes", exit_code_notes),
        set_line("BlockingProcesses", processes),
        # Zweite, unabhaengige Liste: diese Prozesse verhindern nicht die
        # Installation, sondern ausschliesslich den automatischen
        # Neustart danach. Nur die VORGABE - der Client liest die
        # Property reboot_blocking_processes, die in configed je Client
        # abweichen darf.
        set_line("DefaultRebootBlockingProcesses",
                 ",".join(normalize_processes(
                     install.get("rebootBlockingProcesses", [])))),
        set_line("RebootStyle", spec["reboot_style"]),
        # Wirkt das Paket erst nach dem Neustart? Dann laeuft es zweimal:
        # einspielen, neu starten, nachweisen. Das haengt am Installertyp
        # (ein .msu wird immer erst beim Booten angewendet) und ist
        # unabhaengig davon, WIE nachgewiesen wird - genau deshalb eine
        # eigene Variable und nicht laenger $DetectMode$ = "osbuild".
        set_line("VerifyAfterReboot",
                 "true" if spec["reboot_style"] == "immediate" else "false"),
        set_line("MinSpaceMB", str(install.get("minSpaceMB", 500))),
        set_line("CopySpaceMB", copy_space_mb),
        set_line("MinOsBuild", str(product.get("min_os_build", ""))),
        "",
        set_line("AutoupdateServices", ",".join(post.get("services", []))),
        set_line("AutoupdateTasks", ",".join(post.get("tasks", []))),
        set_line("PayloadPairs", "|".join(
            (q + ">>" + z) for q, z in payload_pairs)),
        set_line("PayloadFiles", "|".join(payload_files)),
        set_line("IconName", post.get("icon_name", "")),
        set_line("IconTarget", post.get("icon_target", "")),
        set_line("IconWorkingDir", post.get("icon_working_dir", "")),
        "",
        set_line("CleanupPaths", "|".join(cleanup.get("paths", []))),
        set_line("CleanupRegistry", "|".join(cleanup.get("registry", []))),
        "",
    ]
    write_text(os.path.join(client_data, "product.opsiinc"), "\n".join(lines))

    # --- product-sections.opsiinc ------------------------------------
    write_text(
        os.path.join(client_data, "product-sections.opsiinc"),
        render_product_sections(
            product_id,
            pre_registry=registry_entries(cfg, "pre"),
            post_registry=registry_entries(cfg, "post"),
            pre_commands=command_entries(cfg, "pre"),
            post_commands=command_entries(cfg, "post"),
            property_args=own_arguments,
        ),
    )

    # --- control.toml -------------------------------------------------
    std_props = load_toml(os.path.join(common, "OPSI", "properties.d", "standard.toml"))
    control = render_control(
        cfg=cfg,
        pid=opsi_id,
        version=version,
        package_version=package_version,
        std_properties=std_props.get("property", []),
        own_properties=own_properties,
        defaults=cfg.get("property_defaults", {}),
        feature_values=[f["name"] for f in probe.get("features", [])],
        feature_default=install.get("addLocal", []),
        reboot_blocking=normalize_processes(
            install.get("rebootBlockingProcesses", [])),
        tasks=(tasks_default, tasks_all),
        setup_types=(type_default, types_all),
        dependencies=render_dependencies(cfg, root, prefix, pid, warnings),
    )
    write_text(os.path.join(opsi_dir, "control.toml"), control)

    return build_dir, version, package_version, warnings


def write_text(path, text):
    if not text.endswith("\n"):
        text += "\n"
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


# ---------------------------------------------------------------------
# Registry-Eintraege aus [[pre.registry]] und [[post.registry]]
# ---------------------------------------------------------------------
#
# Geschrieben wird ueber Registry-Sektionen von opsi-script. Was davon im
# Handbuch (4.3, Sekundaere Sektionen, "Registry-Sektionen") steht und
# hier gebraucht wird:
#
#   * Ohne Aufrufparameter schreibt eine Registry-Sektion in den
#     32-Bit-Zweig (/32Bit ist die Vorgabe). Die Ansicht steht deshalb
#     immer ausdruecklich da.
#   * set "name" = "wert" ohne Typ wird REG_EXPAND_SZ, sobald der Wert ein
#     % enthaelt. Strings werden deshalb immer als REG_SZ:"..." gesetzt.
#   * Namen und Werte stehen in Anfuehrungszeichen; eine Schreibweise fuer
#     ein Anfuehrungszeichen darin gibt es nicht.
#   * REG_MULTI_SZ trennt mit "|", REG_BINARY sind zweistellige Hexzahlen
#     mit Leerzeichen, REG_QWORD gibt es seit 4.12.6.
#   * DeleteVar loescht einen Wert im geoeffneten Schluessel.
#   * Der leere Name ist der "(Standard)"-Wert eines Schluessels.

REGISTRY_VALUE_TYPES = {
    "string": "REG_SZ",
    "expandstring": "REG_EXPAND_SZ",
    "dword": "REG_DWORD",
    "qword": "REG_QWORD",
    "multistring": "REG_MULTI_SZ",
    "binary": "REG_BINARY",
}
REGISTRY_VIEWS = {"64": "/64Bit", "32": "/32Bit"}
REGISTRY_ROLLBACK = ("remove", "keep")
REGISTRY_SPECS = {"key", "name", "type", "value", "view", "uninstall"}
# Stammschluessel, die unter SYSTEM das meinen, was man erwartet.
# HKEY_CURRENT_USER waere die Registry des Kontos SYSTEM - kein Benutzer
# saehe davon etwas.
REGISTRY_HIVES = ("HKEY_LOCAL_MACHINE\\", "HKLM\\", "HKEY_CLASSES_ROOT\\", "HKCR\\",
                    "HKEY_USERS\\", "HKU\\")


class _RegistryError(Exception):
    pass


def registry_entries(cfg, section):
    """
    Die geprueften Eintraege aus [[<section>.registry]] - jeder als
    Dictionary mit key, name, typ, wert (fertig fuer die Sektion), ansicht,
    rueckbau. Wirft BuildError mit Klartext.

    Alles wird beim Bauen geprueft, nicht erst am Client: ein vertippter
    Typ wurde frueher still zum String, und ein Anfuehrungszeichen im Wert
    zerbrach die Sektion - bemerkt haette man beides erst im Log eines
    Clients.
    """
    entries = (cfg.get(section, {}) or {}).get("registry", []) or []
    if not isinstance(entries, list):
        raise BuildError("[{0}] registry muss als [[{0}.registry]]-Bloecke "
                         "angegeben werden.".format(section))
    result = []
    for number, entry in enumerate(entries, start=1):
        try:
            result.append(_registry_entry(entry))
        except _RegistryError as error:
            raise BuildError("[[{0}.registry]] Nr. {1}: {2}".format(
                section, number, error))
    return result


def _registry_entry(entry):
    if not isinstance(entry, dict):
        raise _RegistryError("ist kein Block mit key, name, type, value.")
    unknown = sorted(set(entry) - REGISTRY_SPECS)
    if unknown:
        raise _RegistryError(
            "unbekannte Angabe(n) " + ", ".join(unknown) + ". Moeglich sind: "
            + ", ".join(sorted(REGISTRY_SPECS)) + ".")

    key = str(entry.get("key", "")).strip().strip("\\")
    if not key:
        raise _RegistryError("key fehlt.")
    if not (key + "\\").upper().startswith(tuple(w.upper() for w in REGISTRY_HIVES)):
        if key.upper().startswith(("HKEY_CURRENT_USER", "HKCU")):
            raise _RegistryError(
                "HKEY_CURRENT_USER ist hier die Registry des Kontos SYSTEM, unter dem "
                "opsi-script laeuft - kein angemeldeter Benutzer saehe den Wert. "
                "Benutzereinstellungen gehoeren als Richtlinie nach "
                "HKEY_LOCAL_MACHINE\\SOFTWARE\\Policies\\...")
        raise _RegistryError("key muss mit HKEY_LOCAL_MACHINE, HKEY_CLASSES_ROOT oder "
                              "HKEY_USERS beginnen, nicht: " + key)
    if any(char in key for char in '[]"'):
        raise _RegistryError("key darf weder eckige Klammern noch Anfuehrungszeichen "
                              "enthalten.")

    if "name" not in entry:
        raise _RegistryError('name fehlt. Fuer den "(Standard)"-Wert des Schluessels: '
                              'name = "".')
    name = str(entry["name"])
    if '"' in name:
        raise _RegistryError("name darf kein doppeltes Anfuehrungszeichen enthalten.")

    value_type = str(entry.get("type", "string")).strip().lower()
    if value_type not in REGISTRY_VALUE_TYPES:
        raise _RegistryError('type = "{0}" gibt es nicht. Moeglich sind: {1}.'.format(
            value_type, ", ".join(REGISTRY_VALUE_TYPES)))
    if "value" not in entry:
        raise _RegistryError("value fehlt.")
    value = _registry_value(value_type, entry["value"])

    view = str(entry.get("view", "64")).strip()
    if view not in REGISTRY_VIEWS:
        raise _RegistryError('view muss "64" oder "32" sein, nicht "{0}".'.format(view))
    rollback = str(entry.get("uninstall", "remove")).strip().lower()
    if rollback not in REGISTRY_ROLLBACK:
        raise _RegistryError('uninstall muss "remove" oder "keep" sein, nicht "{0}".'
                              .format(rollback))

    for text in (key, name, value):
        if re.search(r"\$\w+\$", text):
            raise _RegistryError("enthaelt etwas der Form $Name$ - opsi-script laese das "
                                  "als eigene Variable: " + text)

    return {"key": key, "name": name, "value_type": value_type, "value": value,
            "view": view, "rollback": rollback}


def _registry_value(value_type, value):
    """Der Wert so, wie er hinter 'set "name" =' steht."""
    if value_type in ("dword", "qword"):
        boundary = 0xFFFFFFFF if value_type == "dword" else 0xFFFFFFFFFFFFFFFF
        text = str(value).strip()
        try:
            number = int(text, 16) if text.lower().startswith("0x") else int(text)
        except ValueError:
            raise _RegistryError('value = "{0}" ist bei type = "{1}" keine Zahl '
                                  "(dezimal oder 0x...).".format(text, value_type))
        if isinstance(value, bool) or not 0 <= number <= boundary:
            raise _RegistryError("value = {0} liegt ausserhalb des Bereichs fuer {1}."
                                  .format(text, value_type))
        return "{0}:{1}".format(REGISTRY_VALUE_TYPES[value_type], number)
    if value_type == "binary":
        text = " ".join(str(value).split()).upper()
        if not re.fullmatch(r"[0-9A-F]{2}( [0-9A-F]{2})*", text):
            raise _RegistryError('value bei type = "binary" sind zweistellige Hexzahlen '
                                  'mit Leerzeichen, z. B. "00 01 0F".')
        return "REG_BINARY:" + text
    if value_type == "multistring":
        if not isinstance(value, list):
            raise _RegistryError('value bei type = "multistring" ist eine Liste, '
                                  'z. B. ["A", "B"].')
        parts = [str(t) for t in value]
        if any("|" in t or '"' in t for t in parts):
            raise _RegistryError('Die Eintraege einer multistring-Liste duerfen weder "|" '
                                  "noch doppelte Anfuehrungszeichen enthalten - opsi-script "
                                  "trennt an |.")
        return 'REG_MULTI_SZ:"' + "|".join(parts) + '"'
    if isinstance(value, (list, dict, bool)):
        raise _RegistryError('value bei type = "{0}" ist ein einzelner Text.'.format(value_type))
    text = str(value)
    if '"' in text:
        raise _RegistryError("value darf kein doppeltes Anfuehrungszeichen enthalten - "
                              "opsi-script kennt dafuer keine Schreibweise.")
    return '{0}:"{1}"'.format(REGISTRY_VALUE_TYPES[value_type], text)


def _registry_sections(hive, entries, command):
    """
    Aufrufe und Registry-Sektionen fuer eine Liste von Eintraegen - eine
    Sektion je Ansicht, weil /64Bit bzw. /32Bit fuer die ganze Sektion
    gilt. command(eintrag) liefert die Zeile unter openKey.
    """
    calls, sections = [], []
    for view in ("64", "32"):
        part = [e for e in entries if e["view"] == view]
        if not part:
            continue
        name = "Registry_{0}_{1}".format(hive, view)
        calls.append("{0} {1}".format(name, REGISTRY_VIEWS[view]))
        sections += ["", "[" + name + "]"]
        open_items = None
        for entry in part:
            if entry["key"] != open_items:
                sections.append("openKey [{0}]".format(entry["key"]))
                open_items = entry["key"]
            sections.append(command(entry))
    return calls, sections


def render_product_sections(product_id, pre_registry=(), post_registry=(),
                            pre_commands=(), post_commands=(), property_args=()):
    """
    product-sections.opsiinc: die Registry-Eintraege eines Produkts.

      Sub_ofw_product_pre        vor der Installation   ([[pre.registry]])
      Sub_ofw_product_post       nach der Installation  ([[post.registry]])
      Sub_ofw_product_uninstall  beim Deinstallieren: nimmt die Werte mit
                                 uninstall = "remove" wieder heraus
      Sub_ofw_product_pre_commands   Befehle vor der Installation
      Sub_ofw_product_post_commands  Befehle nach der Installation
      Sub_ofw_product_property_args  Argumente aus [install] property_args

    Die Eintraege kommen geprueft aus registry_entries(). Schluessel werden
    beim Rueckbau nicht geloescht, nur die einzelnen Werte: in einem
    Schluessel wie SOFTWARE\\Policies\\Mozilla\\Firefox koennen Werte
    anderer Pakete stehen.
    """
    out = [
        "; =====================================================================",
        "; product-sections.opsiinc - ERZEUGT von bin/build/generate.py",
        "; Produktspezifische Registry-Eintraege fuer {0}.".format(product_id),
        "; =====================================================================",
    ]

    def set_value(entry):
        return 'set "{0}" = {1}'.format(entry["name"], entry["value"])

    def delete(entry):
        return 'deleteVar "{0}"'.format(entry["name"])

    rollback = [e for e in list(pre_registry) + list(post_registry)
                if e["rollback"] == "remove"]
    parts = (
        ("pre", pre_registry, set_value,
         "Registry-Eintraege vor der Installation werden gesetzt.",
         "Keine Registry-Eintraege vor der Installation konfiguriert."),
        ("post", post_registry, set_value,
         "Registry-Eintraege nach der Installation werden gesetzt.",
         "Keine Registry-Eintraege nach der Installation konfiguriert."),
        ("uninstall", rollback, delete,
         "Die vom Paket gesetzten Registry-Werte werden entfernt.",
         "Keine Registry-Werte zurueckzunehmen."),
    )
    for part, entries, command, with_it, without in parts:
        calls, sections = _registry_sections("ofw_product_" + part, entries, command)
        out += ["", "[Sub_ofw_product_" + part + "]"]
        out.append('comment "{0}"'.format(with_it if calls else without))
        out += calls
        out += sections
    # Vor der Installation: nach dem ersten gescheiterten Befehl mit
    # on_error = "fail" laeuft keiner mehr. Danach: when = "always" auch nach
    # einem Fehlschlag, when = "success" nur ohne.
    out += _command_section("pre", pre_commands, lambda command: True)
    out += _command_section("post", post_commands,
                           lambda command: command["when"] == "success")
    out += render_property_args(property_args)
    out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------------
# Befehle aus [[pre.command]] und [[post.command]]
# ---------------------------------------------------------------------
#
# PowerShell, die vor bzw. nach dem Installer laeuft - Dateien anlegen,
# umbenennen, etwas aus dem Weg raeumen und hinterher zurueckholen.
#
# Ausgefuehrt ueber Sub_ofw_run_command (ofw-core.opsiinc). Der Befehl
# wird hier in eine einzige PowerShell-Zeile verpackt:
#
#   & "<powershell.exe>" -NoProfile -NonInteractive -ExecutionPolicy Bypass
#     -EncodedCommand <Base64> 2>&1 | ForEach-Object { "$_" };
#   "OFW-BEFEHL-EXITCODE:" + $LASTEXITCODE
#
#   * -EncodedCommand erwartet Base64 von UTF-16LE. Base64 besteht nur aus
#     Buchstaben, Ziffern, + / = - nichts davon kann die opsi-script-
#     Zeile zerbrechen oder als $Variable$ gelesen werden, egal was im
#     Befehl steht.
#   * Eine eigene powershell.exe, damit "exit 3" im Befehl ein Exitcode
#     wird und nicht die aeussere Zeile beendet.
#   * Vor den Befehl kommt $ErrorActionPreference = "Stop": ein Fehler in
#     einem Cmdlet bricht den Befehl ab und ergibt Exitcode 1, statt still
#     weiterzulaufen.
#   * Die Windows-Kommandozeile ist auf 32767 Zeichen begrenzt; Base64 von
#     UTF-16 braucht gut das 2,7-fache des Textes. Daher die Obergrenze.

COMMAND_SPECS = {"name", "run", "on_error", "when"}
COMMAND_ON_ERROR = ("fail", "warn")
COMMAND_WHEN = ("success", "always")
COMMAND_MAX_CHAR = 10000
COMMAND_TAG = "OFW-BEFEHL-EXITCODE:"
COMMAND_PREAMBLE = '$ErrorActionPreference = "Stop"\n'


def command_entries(cfg, section):
    """
    Die geprueften Befehle aus [[<section>.command]] - jeder als
    Dictionary mit name, on_error, when und aufruf (die fertige Zeile fuer
    $OfwCmdCall$). Wirft BuildError mit Klartext.
    """
    entries = (cfg.get(section, {}) or {}).get("command", []) or []
    if not isinstance(entries, list):
        raise BuildError("[{0}] command muss als [[{0}.command]]-Bloecke angegeben "
                         "werden.".format(section))
    result = []
    for number, entry in enumerate(entries, start=1):
        place = "[[{0}.command]] Nr. {1}".format(section, number)
        if not isinstance(entry, dict):
            raise BuildError(place + ": ist kein Block mit name und run.")
        allowed = COMMAND_SPECS if section == "post" else COMMAND_SPECS - {"when"}
        unknown = sorted(set(entry) - allowed)
        if unknown:
            extra = (" when gibt es nur bei [[post.command]] - vor der Installation "
                      "laeuft ein Befehl immer." if "when" in unknown else "")
            raise BuildError(place + ": unbekannte Angabe(n) " + ", ".join(unknown)
                             + ". Moeglich sind: " + ", ".join(sorted(allowed)) + "."
                             + extra)
        name = str(entry.get("name", "")).strip()
        if not name:
            raise BuildError(place + ": name fehlt - eine kurze Beschreibung fuer das Log.")
        if '"' in name or "'" in name or re.search(r"\$\w+\$", name):
            raise BuildError(place + ": name darf keine Anfuehrungszeichen und nichts der "
                             "Form $Name$ enthalten: " + name)
        run = entry.get("run", "")
        if not isinstance(run, str) or not run.strip():
            raise BuildError(place + " (" + name + "): run fehlt - der PowerShell-Befehl.")
        if len(run) > COMMAND_MAX_CHAR:
            raise BuildError(place + " (" + name + "): run ist {0} Zeichen lang, erlaubt sind "
                             "{1}. Laengeres gehoert in eine .ps1-Datei im Paket."
                             .format(len(run), COMMAND_MAX_CHAR))
        on_error = str(entry.get("on_error", "fail")).strip().lower()
        if on_error not in COMMAND_ON_ERROR:
            raise BuildError(place + ' (' + name + '): on_error muss "fail" oder "warn" sein.')
        when = str(entry.get("when", "success")).strip().lower()
        if when not in COMMAND_WHEN:
            raise BuildError(place + ' (' + name + '): when muss "success" oder "always" sein.')
        result.append({"name": name, "on_error": on_error, "when": when,
                         "call": command_call(run)})
    return result


def encoded_powershell(script):
    """
    Eine Kommandozeile fuer eine WinBatch-Sektion, die ein PowerShell-Skript
    ausfuehrt - Base64 von UTF-16LE hinter -EncodedCommand.

    Dieselbe Verpackung wie in command_call(), aus demselben Grund:
    Base64 kennt weder Anfuehrungszeichen noch $, es kann also weder das
    opsi-script-Literal zerbrechen noch als $Variable$ gelesen werden.
    Der Exitcode des Skripts ist der der Zeile; getLastExitCode liest ihn.
    """
    encoded = base64.b64encode((COMMAND_PREAMBLE + script).encode("utf-16-le")).decode("ascii")
    return ("powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass "
            "-EncodedCommand " + encoded)


def command_call(run):
    """Die PowerShell-Zeile fuer $OfwCmdCall$ - siehe oben."""
    encoded = base64.b64encode((COMMAND_PREAMBLE + run).encode("utf-16-le")).decode("ascii")
    return ('& "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" '
            "-NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand "
            + encoded + ' 2>&1 | ForEach-Object { "$_" }; "'
            + COMMAND_TAG + '" + $LASTEXITCODE')


def _command_section(part, commands, conditional_on_success):
    """
    Sub_ofw_product_<part>_commands. conditional_on_success(command) sagt, ob der
    Befehl nur ohne vorherigen Fehler laufen darf.
    """
    out = ["", "[Sub_ofw_product_{0}_commands]".format(part)]
    if not commands:
        out.append('comment "Keine Befehle {0} der Installation konfiguriert."'.format(
            "vor" if part == "pre" else "nach"))
        return out
    for command in commands:
        lines = [
            "Set $OfwCmdName$    = " + o_str(command["name"]),
            "Set $OfwCmdOnError$ = " + o_str(command["on_error"]),
            "Set $OfwCmdCall$    = " + o_str(command["call"]),
            "Sub_ofw_run_command",
        ]
        if conditional_on_success(command):
            out.append('if $OfwFailed$ = "false"')
            out += ["\t" + z for z in lines]
            out.append("endif")
        else:
            out += lines
    return out


def render_property(prop, defaults, feature_values, feature_default,
                    reboot_blocking=()):
    """Erzeugt einen [[ProductProperty]]-Block."""
    name = prop["name"]
    ptype = prop.get("type", "unicode")
    lines = ["[[ProductProperty]]",
             "type = " + t_str(ptype),
             "name = " + t_str(name),
             "description = " + t_str(prop.get("description", ""))]

    if ptype == "bool":
        default = defaults.get(name, prop.get("default", False))
        if isinstance(default, list):
            default = default[0] if default else False
        lines.append("default = [" + t_bool(default) + "]")
        return "\n".join(lines)

    values = list(prop.get("values", []))
    default = defaults.get(name, prop.get("default", []))
    if not isinstance(default, list):
        # default = "" heisst: keine Vorgabe - nicht der leere Text als
        # einziger Wert, den configed dann zur Auswahl anboete.
        default = [default] if default != "" else []

    # Aus dem Paket befuellt statt aus standard.toml: die Namen haengen
    # am Produkt, die Property gibt es trotzdem ueberall. Die Vorgabe
    # steht auch unter values - sonst zeigte configed eine Auswahl ohne
    # einen einzigen Eintrag, und die Vorgabe liesse sich nach dem
    # Abwaehlen nicht wieder herstellen.
    if name == "reboot_blocking_processes":
        if not default:
            default = list(reboot_blocking)
        values = list(values) + [v for v in default if v not in values]

    # Die features-Property wird aus dem Installer befuellt.
    if name == "features":
        values = list(feature_values)
        if not default:
            default = [v for v in feature_default]
        for item in default:
            if item not in values:
                values.append(item)

    for item in default:
        if values and item not in values:
            values.append(item)

    lines.append("default = " + t_list(default))
    lines.append("values = " + t_list(values))
    lines.append("multivalue = " + t_bool(prop.get("multivalue", False)))
    lines.append("editable = " + t_bool(prop.get("editable", True)))
    return "\n".join(lines)


def render_control(cfg, pid, version, package_version, std_properties,
                   own_properties, defaults, feature_values, feature_default,
                   dependencies=(), tasks=(None, []), setup_types=(None, []),
                   reboot_blocking=()):
    product = cfg.get("product", {})
    out = [
        "# ERZEUGT von bin/build/generate.py - nicht von Hand aendern.",
        "# Quelle: products/{0}/product.toml".format(pid),
        "",
        "[Package]",
        "version = " + t_str(package_version),
        "depends = []",
        "",
        "[Product]",
        'type = "localboot"',
        "id = " + t_str(pid),
        "name = " + t_str(product.get("name", pid)),
        "description = " + t_str(product.get("description", "")),
        "advice = " + t_str(product.get("advice", "")),
        "version = " + t_str(version),
        "priority = " + str(int(product.get("priority", 0))),
        "licenseRequired = " + t_bool(product.get("licenseRequired", False)),
        "productClasses = []",
        'setupScript = "setup.opsiscript"',
        'uninstallScript = "uninstall.opsiscript"',
        'updateScript = ""',
        'alwaysScript = ""',
        'onceScript = ""',
        'customScript = ""',
        'userLoginScript = ""',
        "windowsSoftwareIds = []",
        "",
    ]

    out.extend(dependencies)

    seen = set()
    for prop in list(std_properties) + list(own_properties):
        if prop["name"] in seen:
            raise BuildError(
                "Die Property '{0}' ist doppelt definiert. Standard-Properties "
                "werden ueber [property_defaults] angepasst, nicht neu "
                "deklariert.".format(prop["name"])
            )
        seen.add(prop["name"])
        out.append(render_property(prop, defaults, feature_values, feature_default,
                                   reboot_blocking))
        out.append("")

    # Typ- und Aufgaben-Property nur dort, wo es sie gibt - sonst stuende
    # in configed bei jedem Paket ein Feld, das nichts bewirkt.
    type_default, types_all = setup_types
    if type_default is not None:
        if "setup_type" in seen:
            raise BuildError("Die Property 'setup_type' erzeugt das Framework selbst "
                             "fuer Inno-Setups; sie darf nicht in product.toml stehen.")
        seen.add("setup_type")
        out.append(render_property(
            {"name": "setup_type", "type": "unicode", "multivalue": False,
             "editable": False,
             "description": ("Setup-Typ des Inno-Setups, wie ihn die Installer-"
                             "Oberflaeche anbietet. Die Werte stammen aus dem "
                             "Installer.\n"
                             + TASKS_DEFAULT + ": der Standardtyp des Installers.\n"
                             "Ist die Property features gesetzt, gilt deren Auswahl - "
                             "Inno wechselt dann selbst auf den benutzerdefinierten Typ."),
             "values": [TASKS_DEFAULT] + list(types_all),
             "default": [type_default]},
            defaults, feature_values, feature_default))
        out.append("")

    tasks_default, tasks_all = tasks
    if tasks_default is not None:
        if "tasks" in seen:
            raise BuildError("Die Property 'tasks' erzeugt das Framework selbst fuer "
                             "Inno-Setups; sie darf nicht in product.toml stehen.")
        seen.add("tasks")
        out.append(render_property(
            {"name": "tasks", "type": "unicode", "multivalue": True, "editable": False,
             "description": ("Aufgaben des Inno-Setups. Die Werte stammen aus dem "
                             "Installer.\n"
                             + TASKS_DEFAULT + ": so, wie der Installer es vorsieht.\n"
                             "Sonst genau die gewaehlten Aufgaben; nichts gewaehlt heisst: "
                             "keine."),
             "values": [TASKS_DEFAULT] + list(tasks_all),
             "default": list(tasks_default)},
            defaults, feature_values, feature_default))
        out.append("")

    for unknown in defaults:
        if unknown not in seen:
            raise BuildError(
                "[property_defaults] setzt '{0}', aber eine solche Property "
                "gibt es nicht.".format(unknown)
            )

    return "\n".join(out)


def selftest():
    """
    Rendert jeden Eintrag aus INSTALLER_TYPES und prueft die Invariante,
    dass keine opsi-script-Variable in der Kommandozeile landet.
    Aufruf: python3 bin/build/generate.py --selftest
    """
    example = {
        "msiProperties": ["ALLUSERS=1", "REBOOT=ReallySuppress"],
        "command": "setup.exe --mode unattended",
    }
    print("Selbsttest INSTALLER_TYPES ({0} Typen)".format(len(INSTALLER_TYPES)))
    error = 0
    for name in INSTALLER_TYPES:
        try:
            command = render_install_command(name, "setup-x64.exe", "demo", example)
        except BuildError as exc:
            print("  FEHLER  {0}: {1}".format(name, exc))
            error += 1
            continue
        spec = INSTALLER_TYPES[name]
        print("  ok      {0}".format(name))
        print("            Aufruf      : " + command)
        print("            runtime_args: "
              + (", ".join(spec["runtime_args"]) or "keine"))
        print("            Deinstall   : "
              + (spec["uninstall_args"]
                 or ("(eigenes PowerShell-Skript des Typs)" if spec["uninstall_script"]
                     else "(ueber ProductCode bzw. Registry)")))
    print("")
    print("Ergebnis: " + ("alle Typen in Ordnung" if not error
                          else "{0} fehlerhaft".format(error)))
    return 1 if error else 0


def main(argv):
    if len(argv) == 2 and argv[1] == "--selftest":
        return selftest()
    if len(argv) != 3:
        sys.stderr.write("Aufruf: generate.py <repo-root> <produkt-id>\n")
        sys.stderr.write("        generate.py --selftest\n")
        return 2
    try:
        build_dir, version, package_version, warnings = build(argv[1], argv[2])
    except BuildError as exc:
        sys.stderr.write("\nFEHLER: " + str(exc) + "\n\n")
        return 1
    for text in warnings:
        sys.stderr.write("WARNUNG: " + text + "\n")
    print(build_dir)
    print(version)
    print(package_version)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
