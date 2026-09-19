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
import os
import re
import shutil
import sys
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
    # NOCH ZU KLAEREN, siehe docs/dell-bios.md:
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
    # NOCH ZU KLAEREN, siehe docs/windows-updates.md:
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

for _spec in INSTALLER_TYPES.values():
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
DETECT_MODES = ("", "osbuild", "kb", "bios")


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
    explizit = str(detect.get("mode", "")).strip()
    if explizit:
        if explizit not in DETECT_MODES:
            raise BuildError(
                "[detect] mode = \"" + explizit + "\" ist unbekannt. "
                "Moeglich sind: " + ", ".join(
                    m or '""  (Registry-Kaskade)' for m in DETECT_MODES) + "."
            )
        return explizit

    mode = spec["detect_mode"]
    if mode == "osbuild" and not str(detect.get("targetBuild", "")).strip():
        # Kein Zielbuild angegeben - dann ist es kein Kumulativupdate.
        # Was product.toml stattdessen anbietet, entscheidet.
        if str(detect.get("kb", "")).strip():
            return "kb"
        if str(detect.get("versionCommand", "")).strip():
            return ""
    return mode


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
    gesetzt = install.get("overinstall")
    if gesetzt is None:
        return not uninstall_possible
    if not isinstance(gesetzt, bool):
        raise BuildError(
            "[install] overinstall muss true oder false sein, nicht "
            + repr(gesetzt) + "."
        )
    if not uninstall_possible and not gesetzt:
        raise BuildError(
            "[install] overinstall = false und [uninstall] possible = false "
            "widersprechen sich: das Framework soll die Vorversion vor dem "
            "Aktualisieren entfernen,\nhat dafuer aber keinen Weg. Genau daran "
            "scheitert sonst jedes Update dieses Produkts."
        )
    return gesetzt


# Wert der Properties "tasks" und "setup_type" fuer "so, wie der
# Installer es vorsieht".
# Ein eigener Wert statt einer leeren Auswahl, weil beides vorkommt und
# Verschiedenes bedeutet: leer heisst "ausdruecklich keine Aufgabe".
TASKS_VORGABE = "installer_default"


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
    gesetzt = str(install.get("setupType", "") or "").strip()
    if "setuptype" not in spec["runtime_args"]:
        if gesetzt:
            raise BuildError(
                "[install] setupType ist gesetzt, der Installertyp kennt aber keine "
                "Setup-Typen. Das gibt es nur bei Inno Setup.")
        return None, []
    vorhanden = [t["name"] for t in probe.get("setup_types", []) if t.get("name")]
    if not vorhanden:
        if gesetzt:
            raise BuildError(
                "[install] setupType ist gesetzt, aber probe.json kennt keine "
                "Setup-Typen dieses Installers.\nErst analysieren (probe.py {0}), "
                "dann bauen.".format(product_id))
        return None, []
    if not gesetzt:
        return TASKS_VORGABE, vorhanden
    if gesetzt.lower() not in {v.lower() for v in vorhanden}:
        raise BuildError(
            "[install] setupType = \"{0}\" gibt es in dieser Datei nicht.\n"
            "  vorhanden : {1}".format(gesetzt, ", ".join(vorhanden)))
    return gesetzt, vorhanden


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
    gesetzt = install.get("tasks")
    if "tasks" not in spec["runtime_args"]:
        if gesetzt:
            raise BuildError(
                "[install] tasks ist gesetzt, der Installertyp kennt aber keine "
                "Aufgaben. Das gibt es nur bei Inno Setup.")
        return None, []
    vorhanden = [t["name"] for t in probe.get("tasks", []) if t.get("name")]
    if gesetzt is None:
        return ([TASKS_VORGABE], vorhanden) if vorhanden else (None, [])
    if not isinstance(gesetzt, list) or not all(isinstance(t, str) for t in gesetzt):
        raise BuildError("[install] tasks muss eine Liste von Aufgabennamen aus "
                         'probe.json sein, z. B. tasks = ["name1", "name2"].')
    if not vorhanden:
        raise BuildError(
            "[install] tasks ist gesetzt, aber probe.json kennt keine Aufgaben dieses "
            "Installers.\nErst analysieren (probe.py {0}), dann bauen.".format(product_id))
    unbekannt = [t for t in gesetzt if t.lower() not in {v.lower() for v in vorhanden}]
    if unbekannt:
        raise BuildError(
            "[install] tasks nennt Aufgaben, die es in dieser Datei nicht gibt:\n"
            "  unbekannt : " + ", ".join(unbekannt) + "\n"
            "  vorhanden : " + ", ".join(vorhanden) + "\n\n"
            "Vermutlich hat der Hersteller sie umbenannt, oder es liegt ein "
            "Tippfehler vor.")
    return list(gesetzt), vorhanden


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
    moeglich = uninstall.get("possible", spec["removable"])
    if not isinstance(moeglich, bool):
        raise BuildError(
            "[uninstall] possible muss true oder false sein, nicht "
            + repr(moeglich) + "."
        )
    if uninstall.get("command") and not moeglich:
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
    return moeglich, (str(uninstall.get("note", "")).strip()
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

def o_str(value):
    """
    Ein opsi-script String-Literal. opsi-script kennt doppelte und
    einfache Anfuehrungszeichen; wir waehlen die Variante, die nicht
    im Wert vorkommt. Kommen beide vor, gewinnt der Abbruch - ein
    stillschweigend falsch gequoteter Installeraufruf waere schlimmer.
    """
    text = str(value)
    if '"' not in text:
        return '"' + text + '"'
    if "'" not in text:
        return "'" + text + "'"
    raise BuildError(
        "Der Wert enthaelt sowohl einfache als auch doppelte "
        "Anfuehrungszeichen und laesst sich in opsi-script nicht "
        "darstellen: " + text
    )


def set_line(name, value, width=22):
    return "Set ${0}$".format(name).ljust(width + 6) + " = " + o_str(value)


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


def load_framework(root):
    """
    framework.toml im Wurzelverzeichnis - gilt fuer beide Seiten.
    Fehlt sie, gelten die Vorgaben (kein Praefix).
    """
    path = os.path.join(root, "framework.toml")
    if not os.path.isfile(path):
        return {}
    return load_toml(path)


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
ICON_ENDUNGEN = (".png", ".bmp", ".jpg", ".jpeg")
ICON_KANTE = 160


def bildmasse(pfad):
    """
    (breite, hoehe) aus dem Dateikopf, (0, 0) wenn nicht lesbar.

    Nur fuer PNG und BMP - deren Kopf laesst sich in wenigen Zeilen
    lesen. Fuer JPEG waere ein Parser noetig, den dieses Projekt sich
    fuer eine Groessenangabe nicht einhandelt.
    """
    try:
        with open(pfad, "rb") as handle:
            kopf = handle.read(32)
    except OSError:
        return (0, 0)

    if kopf[:8] == b"\x89PNG\r\n\x1a\n" and kopf[12:16] == b"IHDR":
        return (int.from_bytes(kopf[16:20], "big"),
                int.from_bytes(kopf[20:24], "big"))
    if kopf[:2] == b"BM" and len(kopf) >= 26:
        return (int.from_bytes(kopf[18:22], "little", signed=True),
                abs(int.from_bytes(kopf[22:26], "little", signed=True)))
    return (0, 0)


def pruefe_bildgroesse(pfad):
    """
    Warnt, wenn das Bild nicht 160x160 gross ist.

    Nur eine Warnung, kein Abbruch: ein abweichendes Bild wird gebaut,
    es sieht am Client nur womoeglich nicht aus wie gedacht. Das
    Panel verkleinert groessere Vorlagen beim Uebernehmen von selbst;
    wer die product.toml von Hand pflegt, bekommt hier den Hinweis.
    """
    breite, hoehe = bildmasse(pfad)
    if breite and (breite, hoehe) != (ICON_KANTE, ICON_KANTE):
        return ["Das Bild {0} ist {1}x{2} gross. opsi verlangt {3}x{3} fuer "
                "das Installationsfenster.".format(
                    os.path.basename(pfad), breite, hoehe, ICON_KANTE)]
    return []


DEP_ACTIONS = ("setup", "uninstall", "update", "always", "once", "custom")
DEP_STATUS = ("installed", "not_installed", "unknown")
DEP_TYPES = ("before", "after")


def lies_abhaengigkeiten(root, pid):
    """Die [[dependency]]-Eintraege eines Produkts, roh aus product.toml."""
    pfad = os.path.join(root, "products", pid, "product.toml")
    if not os.path.isfile(pfad):
        return []
    try:
        with open(pfad, "rb") as handle:
            return tomllib.load(handle).get("dependency", [])
    except (OSError, tomllib.TOMLDecodeError):
        return []


def pruefe_dependency_zyklus(root, pid):
    """
    Sucht einen Ring in den Abhaengigkeiten, ausgehend von pid.

    opsi loest Abhaengigkeiten selbst auf - einen Ring kann es dabei aber
    nicht aufloesen, und der Fehler zeigt sich erst auf dem Client. Hier
    ist er billig zu finden, weil alle Produkte im selben Repository
    liegen.
    """
    pfad_bisher = []

    def gehe(aktuell):
        if aktuell in pfad_bisher:
            ring = pfad_bisher[pfad_bisher.index(aktuell):] + [aktuell]
            raise BuildError(
                "Die Abhaengigkeiten bilden einen Ring:\n  "
                + " -> ".join(ring) + "\n\n"
                "opsi kann das nicht aufloesen. Eine der Abhaengigkeiten muss "
                "entfallen oder auf requirementType = \"after\" wechseln."
            )
        pfad_bisher.append(aktuell)
        for dep in lies_abhaengigkeiten(root, aktuell):
            ziel = (dep.get("requiredProduct") or "").strip()
            if ziel and os.path.isdir(os.path.join(root, "products", ziel)):
                gehe(ziel)
        pfad_bisher.pop()

    gehe(pid)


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
    zeilen = []
    for nummer, dep in enumerate(cfg.get("dependency", []), start=1):
        ziel = (dep.get("requiredProduct") or "").strip()
        if not ziel:
            raise BuildError(
                "In [[dependency]] Nr. {0} fehlt requiredProduct.".format(nummer))

        action = dep.get("action", "setup")
        req_type = dep.get("requirementType", "before")
        req_status = dep.get("requiredStatus")
        req_action = dep.get("requiredAction")

        if action not in DEP_ACTIONS:
            raise BuildError(
                "Unbekannte action '{0}' in [[dependency]] fuer '{1}'. "
                "Zulaessig: {2}".format(action, ziel, ", ".join(DEP_ACTIONS)))
        if req_type not in DEP_TYPES:
            raise BuildError(
                "Unbekannter requirementType '{0}' in [[dependency]] fuer '{1}'. "
                "Zulaessig: {2}".format(req_type, ziel, ", ".join(DEP_TYPES)))
        if req_status is not None and req_status not in DEP_STATUS:
            raise BuildError(
                "Unbekannter requiredStatus '{0}' in [[dependency]] fuer '{1}'. "
                "Zulaessig: {2}".format(req_status, ziel, ", ".join(DEP_STATUS)))
        if req_action is not None and req_action not in DEP_ACTIONS:
            raise BuildError(
                "Unbekannte requiredAction '{0}' in [[dependency]] fuer '{1}'. "
                "Zulaessig: {2}".format(req_action, ziel, ", ".join(DEP_ACTIONS)))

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
                "Bitte nur eines von beiden angeben.".format(ziel))
        if not req_status and not req_action:
            req_status = "installed"

        # --- Praefix, aber nur fuer eigene Produkte -------------------
        # Der wahrscheinlichste Tippfehler: die ID gleich mit Praefix
        # hinschreiben. Das Paket funktioniert dann sogar - bis jemand
        # das Praefix in framework.toml aendert; danach zeigt die
        # Abhaengigkeit still ins Leere. Deshalb Abbruch, nicht Warnung.
        if prefix and ziel.startswith(prefix) \
                and os.path.isdir(os.path.join(root, "products",
                                               ziel[len(prefix):])):
            raise BuildError(
                "Die Abhaengigkeit nennt '{0}', also die opsi-ID mit Praefix.\n"
                "In product.toml steht der Verzeichnisname ohne Praefix, genau "
                "wie bei id:\n"
                "    requiredProduct = \"{1}\"\n\n"
                "Das Praefix '{2}' kommt beim Bauen aus framework.toml dazu. "
                "Fest hineingeschrieben ueberlebt es keine Aenderung dort."
                .format(ziel, ziel[len(prefix):], prefix))

        lokal = os.path.isdir(os.path.join(root, "products", ziel))
        if lokal:
            ziel_id = prefix + ziel
        else:
            ziel_id = ziel
            warnings.append(
                "Die Abhaengigkeit auf '{0}' zeigt auf kein Produkt in diesem "
                "Repository. Sie wird unveraendert als opsi-ID uebernommen, ohne "
                "Praefix - richtig fuer ein Fremdprodukt wie javavm, ein Fehler "
                "bei einem Tippfehler.".format(ziel))
        if ziel_id == prefix + pid:
            raise BuildError(
                "Das Produkt '{0}' haengt von sich selbst ab.".format(pid))

        zeilen.append("[[ProductDependency]]")
        zeilen.append("action = " + t_str(action))
        zeilen.append("requiredProduct = " + t_str(ziel_id))
        if req_status:
            zeilen.append("requiredStatus = " + t_str(req_status))
        else:
            zeilen.append("requiredAction = " + t_str(req_action))
        zeilen.append("requirementType = " + t_str(req_type))
        zeilen.append("")
    return zeilen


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
UMGEBUNG_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CMD_MAX_ZEICHEN = 8191
CMD_AUFRUF = '"%System%\\cmd.exe" /D /S /C "'


def environment_entries(install, installer_type):
    """
    Die geprueften Eintraege aus [install] environment als Liste von
    (name, wert) in der Reihenfolge der Datei. Wirft BuildError mit
    Klartext.
    """
    umgebung = (install or {}).get("environment")
    if umgebung is None:
        return []
    if not isinstance(umgebung, dict):
        raise BuildError(
            "[install] environment muss eine Tabelle sein, zum Beispiel:\n"
            '    environment = { FOO = "bar" }'
        )
    if not umgebung:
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
    ergebnis = []
    gesehen = {}
    for name, wert in umgebung.items():
        if not UMGEBUNG_NAME.fullmatch(name):
            raise BuildError(
                "[install] environment: '" + name + "' ist kein brauchbarer "
                "Variablenname. Erlaubt sind Buchstaben, Ziffern und _, das "
                "erste Zeichen keine Ziffer."
            )
        if name.upper() in gesehen:
            raise BuildError(
                "[install] environment: '" + gesehen[name.upper()] + "' und '"
                + name + "' sind unter Windows dieselbe Variable."
            )
        gesehen[name.upper()] = name
        if not isinstance(wert, str):
            raise BuildError(
                "[install] environment: der Wert von " + name + " muss in "
                "Anfuehrungszeichen stehen, zum Beispiel " + name + ' = "1".'
            )
        if not wert:
            raise BuildError(
                "[install] environment: " + name + " hat keinen Wert. Soll die "
                "Variable nicht gesetzt werden, gehoert der Eintrag entfernt."
            )
        if '"' in wert:
            raise BuildError(
                "[install] environment: der Wert von " + name + " enthaelt ein "
                'doppeltes Anfuehrungszeichen. Es beendete set "' + name
                + '=..." vorzeitig und ist deshalb nicht moeglich.'
            )
        if any(ord(z) < 32 for z in wert):
            raise BuildError(
                "[install] environment: der Wert von " + name + " enthaelt "
                "einen Zeilenumbruch oder ein anderes Steuerzeichen."
            )
        if re.search(r"\$\w+\$", wert):
            raise BuildError(
                "[install] environment: der Wert von " + name + " enthaelt "
                "etwas der Form $Name$. opsi-script wuerde das als eigene "
                "Variable lesen: " + wert
            )
        ergebnis.append((name, wert))
    return ergebnis


def environment_set(eintraege):
    """Der Vorspann fuer cmd.exe: 'set "A=1" && set "B=2" && ' oder ""."""
    return "".join('set "' + name + "=" + wert + '" && ' for name, wert in eintraege)


def environment_wrap(zeile, vorspann):
    """Dasselbe wie Sub_ofw_run_installer am Client."""
    if not vorspann:
        return zeile
    return CMD_AUFRUF + vorspann + zeile + '"'


def o_ausdruck(value):
    """
    Wie o_str(), aber auch fuer Werte mit beiden Sorten Anfuehrungszeichen:
    dann als Verkettung, die doppelten einzeln in einfachen
    Anfuehrungszeichen. set "NAME=It's" braucht das.
    """
    text = str(value)
    if '"' not in text or "'" not in text:
        return o_str(text)
    teile = []
    for nummer, stueck in enumerate(text.split('"')):
        if nummer:
            teile.append("'\"'")
        if stueck:
            teile.append(o_str(stueck))
    return " + ".join(teile)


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
PROPERTY_ANGABEN = {"type", "name", "description", "default", "values",
                    "multivalue", "editable", "required"}
PROPERTY_TYPEN = ("unicode", "bool")
PROPERTY_NAME = re.compile(r"[a-z0-9_]+")
PROPERTY_PLATZHALTER = re.compile(r"\{property:([^{}]*)\}")


def own_property_entries(cfg):
    """
    Die geprueften [[property]]-Bloecke aus product.toml, unveraendert als
    Liste von Dictionaries. Wirft BuildError mit Klartext.
    """
    eintraege = (cfg or {}).get("property", []) or []
    if not isinstance(eintraege, list):
        raise BuildError("Eigene Properties werden als [[property]]-Bloecke angegeben, "
                         "nicht als [property].")
    for nummer, prop in enumerate(eintraege, start=1):
        ort = "[[property]] Nr. {0}".format(nummer)
        if not isinstance(prop, dict):
            raise BuildError(ort + ": ist kein Block mit type, name und description.")
        name = prop.get("name")
        if not isinstance(name, str) or not PROPERTY_NAME.fullmatch(name):
            raise BuildError(ort + ": name fehlt oder ist unbrauchbar ('{0}'). Erlaubt sind "
                             "Kleinbuchstaben, Ziffern und _.".format(name or ""))
        ort += " (" + name + ")"
        unbekannt = sorted(set(prop) - PROPERTY_ANGABEN)
        if unbekannt:
            raise BuildError(ort + ": unbekannte Angabe(n) " + ", ".join(unbekannt)
                             + ". Moeglich sind: " + ", ".join(sorted(PROPERTY_ANGABEN)) + ".")
        ptype = prop.get("type", "unicode")
        if ptype not in PROPERTY_TYPEN:
            raise BuildError(ort + ': type muss "unicode" oder "bool" sein.')
        for schalter in ("multivalue", "editable", "required"):
            if schalter in prop and not isinstance(prop[schalter], bool):
                raise BuildError(ort + ": " + schalter + " muss true oder false sein "
                                 "(ohne Anfuehrungszeichen).")
        if prop.get("required") and (ptype != "unicode" or prop.get("multivalue")):
            raise BuildError(ort + ': required gibt es nur bei type = "unicode" ohne '
                             "multivalue.")
        if (ptype == "unicode" and prop.get("editable") is False
                and not prop.get("values")):
            raise BuildError(ort + ": editable = false ohne values - in configed liesse "
                             "sich dann kein Wert eintragen.")
    return list(eintraege)


def property_arg_entries(install, installer_type=None, properties=None):
    """
    Die geprueften Eintraege aus [install] property_args, je Eintrag
    {"text": ..., "stuecke": [("text", s) | ("property", name, required)]}.

    installer_type None ueberspringt die Pruefung gegen den Typ,
    properties None die gegen die deklarierten Properties - so prueft das
    Fenster im Panel die Form, ohne das ganze Produkt zu kennen.
    Wirft BuildError mit Klartext.
    """
    roh = (install or {}).get("property_args")
    if roh is None or roh == []:
        return []
    if not isinstance(roh, list) or not all(isinstance(e, str) for e in roh):
        raise BuildError(
            "[install] property_args muss eine Liste von Zeichenketten sein, zum Beispiel:\n"
            "    property_args = ['SERVER=\"{property:zabbix_server}\"']")
    if installer_type is not None:
        spec = INSTALLER_TYPES[installer_type]
        if not spec["needs_installer"] or "extra" not in spec["runtime_args"]:
            raise BuildError(
                '[install] property_args: bei source.type = "' + installer_type + '" '
                "haengt das Framework nichts an den Installeraufruf an.")
    bekannt = None
    if properties is not None:
        bekannt = {p["name"]: p for p in properties}
    ergebnis = []
    for eintrag in roh:
        text = eintrag.strip()
        ort = "[install] property_args '" + text + "'"
        if not text:
            raise BuildError("[install] property_args enthaelt einen leeren Eintrag.")
        if any(ord(z) < 32 for z in text):
            raise BuildError(ort + ": enthaelt einen Zeilenumbruch oder ein anderes "
                                   "Steuerzeichen.")
        if re.search(r"\$\w+\$", text):
            raise BuildError(ort + ": enthaelt etwas der Form $Name$. opsi-script wuerde "
                                   "das nicht ersetzen - Properties werden als "
                                   "{property:name} angesprochen.")
        stuecke = []
        position = 0
        for treffer in PROPERTY_PLATZHALTER.finditer(text):
            if treffer.start() > position:
                stuecke.append(("text", text[position:treffer.start()]))
            name = treffer.group(1)
            required = False
            if bekannt is not None:
                prop = bekannt.get(name)
                if prop is None:
                    raise BuildError(
                        ort + ": es gibt keine eigene Property '" + name + "'. Sie muss "
                        "als [[property]]-Block in product.toml stehen.")
                if prop.get("type", "unicode") != "unicode" or prop.get("multivalue"):
                    raise BuildError(
                        ort + ": die Property '" + name + '\' muss type = "unicode" '
                        "ohne multivalue sein - sonst gibt es keinen einzelnen Wert.")
                required = bool(prop.get("required"))
            elif not PROPERTY_NAME.fullmatch(name):
                raise BuildError(ort + ": '" + name + "' ist kein Property-Name.")
            stuecke.append(("property", name, required))
            position = treffer.end()
        if position < len(text):
            stuecke.append(("text", text[position:]))
        if not any(s[0] == "property" for s in stuecke):
            raise BuildError(ort + ": enthaelt keinen Platzhalter {property:name}. Feste "
                                   "Argumente gehoeren nach [install] args.")
        if any(s[0] == "text" and "{property:" in s[1] for s in stuecke):
            raise BuildError(ort + ": ein Platzhalter ist unvollstaendig. Die Form ist "
                                   "{property:name}.")
        for stueck in stuecke:
            if stueck[0] == "text":
                o_ausdruck(stueck[1])
        ergebnis.append({"text": text, "stuecke": stuecke})
    return ergebnis


def check_property_placeholders(install, uninstall):
    """
    {property:...} wirkt nur in [install] property_args, und $Name$ in
    [install] args bliebe am Client unersetzt. Beides bricht hier ab.
    """
    install = install or {}
    orte = [("[install] args", install.get("args", "")),
            ("[install] command", install.get("command", "")),
            ("[uninstall] command", (uninstall or {}).get("command", ""))]
    orte += [("[install] msiProperties", e) for e in install.get("msiProperties", []) or []]
    umgebung = install.get("environment")
    if isinstance(umgebung, dict):
        orte += [("[install] environment", w) for w in umgebung.values()]
    for ort, wert in orte:
        if isinstance(wert, str) and "{property:" in wert:
            raise BuildError(
                ort + " enthaelt {property:...}. Properties wirken nur in "
                "[install] property_args - dort ist jeder Eintrag eine Einheit, "
                "die bei leerem Wert entfaellt.")
    args = install.get("args", "")
    if isinstance(args, str) and re.search(r"\$\w+\$", args):
        raise BuildError(
            "[install] args enthaelt etwas der Form $Name$:\n    " + args + "\n"
            "opsi-script ersetzt das am Client nicht, es kaeme woertlich beim "
            "Installer an. Eigene Properties gehoeren als {property:name} nach "
            "[install] property_args.")


def render_property_args(eintraege):
    """
    [Sub_ofw_product_property_args] - haengt die Eintraege aus
    [install] property_args an $InstallerArgs$ an. Aufgerufen aus
    setup.opsiscript, sobald feststeht, dass installiert wird, und bevor
    am System etwas geaendert wird.
    """
    out = ["", "[Sub_ofw_product_property_args]"]
    if not eintraege:
        out.append('comment "Keine Argumente aus Properties konfiguriert."')
        return out
    for eintrag in eintraege:
        out += [
            "; " + eintrag["text"],
            'Set $OfwPropArg$  = ""',
            'Set $OfwPropSkip$ = ""',
        ]
        for stueck in eintrag["stuecke"]:
            if stueck[0] == "text":
                out.append("Set $OfwPropArg$  = $OfwPropArg$ + " + o_ausdruck(stueck[1]))
                continue
            _art, name, required = stueck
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
            + o_ausdruck(eintrag["text"]),
            "endif",
        ]
    return out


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
    paare = []
    for eintrag in cfg.get("payload", []):
        ziel = (eintrag.get("to") or "").strip()
        if not ziel:
            raise BuildError("Ein Eintrag unter [[payload]] hat kein Ziel (to).")
        paare.append(((eintrag.get("from") or "").strip(), ziel))

    einzelziel = (cfg.get("post", {}).get("payload_target") or "").strip()
    if einzelziel:
        if paare:
            raise BuildError(
                "In product.toml stehen sowohl [[payload]]-Eintraege als auch "
                "[post] payload_target. Bitte nur eine der beiden Schreibweisen "
                "verwenden - [[payload]] ist die allgemeinere."
            )
        paare.append(("", einzelziel))

    dateien = []
    for quelle, ziel in paare:
        basis = os.path.join(product_dir, "payload")
        if quelle:
            basis = os.path.join(basis, quelle.replace("/", os.sep))
        if not os.path.isdir(basis):
            raise BuildError(
                "Das Quellverzeichnis fuer die Payload gibt es nicht:\n    "
                + basis + "\nEs muss unterhalb von products/<id>/payload/ liegen."
            )
        gefunden = False
        for wurzel, _unterverzeichnisse, namen in os.walk(basis):
            for name in sorted(namen):
                voll = os.path.join(wurzel, name)
                relativ = os.path.relpath(voll, basis).replace(os.sep, "\\")
                dateien.append(ziel.rstrip("\\") + "\\" + relativ)
                gefunden = True
        if not gefunden:
            raise BuildError(
                "Im Quellverzeichnis liegt keine einzige Datei:\n    " + basis
            )

    for wert in [z for _q, z in paare] + dateien:
        if "|" in wert or ">>" in wert:
            raise BuildError(
                "Pfade duerfen weder '|' noch '>>' enthalten - diese Zeichen "
                "trennen die Listen im erzeugten Skript: " + wert
            )
    return paare, dateien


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
    product_dir = os.path.join(root, "products", product_id)
    if not os.path.isdir(product_dir):
        raise BuildError("Kein Produktverzeichnis: " + product_dir)

    toml_path = os.path.join(product_dir, "product.toml")
    cfg = load_toml(toml_path)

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
            "Zusammengesetzt aus dem Praefix '{1}' (framework.toml) und der "
            "id '{2}' (product.toml).".format(opsi_id, prefix, pid)
        )

    # Frueh pruefen: ein Ring in den Abhaengigkeiten laesst sich hier
    # billig finden, waehrend opsi ihn erst auf dem Client bemerkt.
    pruefe_dependency_zyklus(root, pid)

    installer_type = require(cfg, "source", "type", toml_path)
    if installer_type not in VALID_TYPES:
        raise BuildError(
            "Unbekannter source.type '{0}'. Zulaessig: {1}".format(
                installer_type, ", ".join(VALID_TYPES)
            )
        )
    spec = INSTALLER_TYPES[installer_type]
    braucht_installer = spec["needs_installer"]

    # Payload: welche Dateien werden wohin kopiert
    payload_paare, payload_dateien = collect_payload(product_dir, cfg)
    if not braucht_installer and not payload_paare:
        raise BuildError(
            'Bei source.type = "' + installer_type + '" muss mindestens ein '
            "[[payload]]-Eintrag angegeben sein - sonst wuerde das Paket nichts tun."
        )

    installer_rel = (source.get("installer") or "").strip()
    installer_name = ""
    installer_path = ""
    if braucht_installer:
        if not installer_rel:
            raise BuildError(
                "In {0} fehlt der Pflichteintrag [source] installer.".format(toml_path)
            )
        installer_path = os.path.join(product_dir, installer_rel)
        installer_name = os.path.basename(installer_rel)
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
    if braucht_installer:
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
        gewuenschte_features = install.get("addLocal", [])
        vorhandene_features = [f["name"] for f in probe.get("features", [])]
        if gewuenschte_features and vorhandene_features:
            fehlend = [f for f in gewuenschte_features
                       if f not in vorhandene_features]
            if fehlend:
                raise BuildError(
                    "install.addLocal nennt Features, die es in dieser Datei nicht "
                    "gibt:\n"
                    "  unbekannt : " + ", ".join(fehlend) + "\n"
                    "  vorhanden : " + ", ".join(vorhandene_features) + "\n\n"
                    "Entweder wurden die Features vom Hersteller umbenannt, dann "
                    "products/{0}/product.toml anpassen, oder es liegt ein Tippfehler "
                    "vor. Ein ADDLOCAL mit unbekanntem Feature bricht die Installation "
                    "auf dem Client mit einer Meldung ab, die den Namen nicht nennt."
                    .format(product_id)
                )
        elif gewuenschte_features and not vorhandene_features:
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
        if not braucht_installer:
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
        woher = probe.get("version_im_namen_quelle") or ""
        herkunft = ""
        if woher:
            herkunft = ("  Dieser Wert stammt aus dem Namen beim Hersteller\n"
                        "  (" + woher + ") und ist zu pruefen.\n")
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
            .format(product_id, probe.get("version_im_namen") or "140.3.0", herkunft)
        )
    version = sanitize_version(version)
    package_version = str(cfg.get("package", {}).get("version", 1))

    # --- MSI-ProductCode ---------------------------------------------
    product_code = detect.get("msiProductCode") or probe.get("product_code") or ""

    # --- Zielverzeichnis frisch anlegen -------------------------------
    build_dir = os.path.join(root, "build", product_id)
    if os.path.isdir(build_dir):
        shutil.rmtree(build_dir)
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

    if braucht_installer and spec["copy_source_dir"]:
        # Nicht nur die eine Datei: DISM sucht die noetigen
        # Checkpoint-Updates im Verzeichnis der Zieldatei. Sie muessen
        # also mit ins Paket, sonst scheitert ein Client, der die
        # Zwischenstufe noch nicht hat.
        quelle = os.path.dirname(installer_path)
        mitgenommen = []
        for name in sorted(os.listdir(quelle)):
            voll = os.path.join(quelle, name)
            if os.path.isfile(voll):
                shutil.copy2(voll, os.path.join(client_data, "files", name))
                mitgenommen.append(name)
        if len(mitgenommen) > 1:
            sys.stderr.write(
                "Hinweis: {0} Dateien aus {1} kommen ins Paket ({2}).\n"
                "Bei einem Windows-Update ist das gewollt - DISM waehlt daraus die "
                "noetigen\nCheckpoint-Updates aus. Alles andere gehoert dort nicht "
                "hin.\n".format(len(mitgenommen), quelle, ", ".join(mitgenommen))
            )
    elif braucht_installer:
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
        endung = os.path.splitext(icon_src)[1].lower()
        if endung not in ICON_ENDUNGEN:
            raise BuildError(
                "Als Bild im Installationsfenster kann opsi-script nur PNG, BMP "
                "oder JPG anzeigen, nicht '" + endung + "'."
            )
        icon_name = "product-icon" + endung
        shutil.copy2(icon_src, os.path.join(client_data, icon_name))
        icon_ref = "%ScriptPath%" + chr(92) + icon_name
        for hinweis in pruefe_bildgroesse(icon_src):
            warnings.append(hinweis)

    # --- product.opsiinc ---------------------------------------------
    needle, match_mode = split_display_name(detect.get("displayName", ""))
    features_default = ",".join(install.get("addLocal", []))
    tasks_default, tasks_all = resolve_tasks(spec, install, probe, product_id)
    type_default, types_all = resolve_setup_type(spec, install, probe, product_id)
    exit_codes = ",".join(str(c) for c in install.get("exitCodesOk", [0, 3010, 1641]))
    processes = ",".join(normalize_processes(install.get("blockingProcesses", [])))

    # Platzbedarf fuer die lokale Kopie (Property copy_to_local):
    # tatsaechliche Dateigroesse plus Reserve, aufgerundet auf MB. Wird
    # hier berechnet, damit im opsi-Skript nicht gerechnet werden muss.
    # Die Reserve war fest 50 MB. Das reicht fuer einen 60-MB-Installer,
    # nicht aber fuer ein 5 GB grosses Windows-Update, waehrend dessen
    # Einspielen Windows selbst noch Platz braucht. Deshalb 50 MB oder
    # 10 Prozent, je nachdem was mehr ist.
    copy_space_mb = ""
    if braucht_installer:
        groesse = 0
        for name in sorted(os.listdir(os.path.join(client_data, "files"))):
            voll = os.path.join(client_data, "files", name)
            if os.path.isfile(voll):
                groesse += os.path.getsize(voll)
        copy_space_mb = str(groesse // 1048576 + max(50, groesse // 10485760))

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

    if detect_kb and not re.fullmatch(r"KB\d{6,8}", detect_kb):
        raise BuildError(
            "[detect] kb = \"" + detect_kb + "\" hat nicht die erwartete "
            "Form KB gefolgt von Ziffern,\nzum Beispiel KB5120708."
        )

    install_cmd = ""
    if braucht_installer:
        install_cmd = render_install_command(
            installer_type, installer_name, opsi_id, install)

    # Eigene Properties im Installeraufruf - siehe property_arg_entries().
    check_property_placeholders(install, uninstall)
    eigene_properties = own_property_entries(cfg)
    eigene_argumente = property_arg_entries(install, installer_type, eigene_properties)

    # Umgebungsvariablen fuer den Installer - siehe environment_entries().
    # Die Laenge hier ist nur eine Untergrenze: %ScriptPath% und die
    # Properties kommen erst am Client dazu, dort wird noch einmal geprueft.
    umgebung_vorspann = environment_set(environment_entries(install, installer_type))
    if umgebung_vorspann:
        laenge = len(environment_wrap(
            " ".join([install_cmd, str(install.get("args", ""))]
                     + [e["text"] for e in eigene_argumente]), umgebung_vorspann))
        if laenge > CMD_MAX_ZEICHEN:
            raise BuildError(
                "Mit [install] environment laeuft der Installer ueber cmd.exe, und "
                "der Aufruf waere schon hier {0} Zeichen lang. cmd.exe verarbeitet "
                "hoechstens {1}.".format(laenge, CMD_MAX_ZEICHEN)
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
        set_line("UninstallCommand", uninstall.get("command", "")),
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
        "Set $InstallEnvSet$".ljust(28) + " = " + o_ausdruck(umgebung_vorspann),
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
            (q + ">>" + z) for q, z in payload_paare)),
        set_line("PayloadFiles", "|".join(payload_dateien)),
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
            property_args=eigene_argumente,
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
        own_properties=eigene_properties,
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

REGISTRY_TYPEN = {
    "string": "REG_SZ",
    "expandstring": "REG_EXPAND_SZ",
    "dword": "REG_DWORD",
    "qword": "REG_QWORD",
    "multistring": "REG_MULTI_SZ",
    "binary": "REG_BINARY",
}
REGISTRY_ANSICHTEN = {"64": "/64Bit", "32": "/32Bit"}
REGISTRY_RUECKBAU = ("remove", "keep")
REGISTRY_ANGABEN = {"key", "name", "type", "value", "view", "uninstall"}
# Stammschluessel, die unter SYSTEM das meinen, was man erwartet.
# HKEY_CURRENT_USER waere die Registry des Kontos SYSTEM - kein Benutzer
# saehe davon etwas.
REGISTRY_WURZELN = ("HKEY_LOCAL_MACHINE\\", "HKLM\\", "HKEY_CLASSES_ROOT\\", "HKCR\\",
                    "HKEY_USERS\\", "HKU\\")


class _RegistryFehler(Exception):
    pass


def registry_entries(cfg, abschnitt):
    """
    Die geprueften Eintraege aus [[<abschnitt>.registry]] - jeder als
    Dictionary mit key, name, typ, wert (fertig fuer die Sektion), ansicht,
    rueckbau. Wirft BuildError mit Klartext.

    Alles wird beim Bauen geprueft, nicht erst am Client: ein vertippter
    Typ wurde frueher still zum String, und ein Anfuehrungszeichen im Wert
    zerbrach die Sektion - bemerkt haette man beides erst im Log eines
    Clients.
    """
    eintraege = (cfg.get(abschnitt, {}) or {}).get("registry", []) or []
    if not isinstance(eintraege, list):
        raise BuildError("[{0}] registry muss als [[{0}.registry]]-Bloecke "
                         "angegeben werden.".format(abschnitt))
    ergebnis = []
    for nummer, eintrag in enumerate(eintraege, start=1):
        try:
            ergebnis.append(_registry_eintrag(eintrag))
        except _RegistryFehler as fehler:
            raise BuildError("[[{0}.registry]] Nr. {1}: {2}".format(
                abschnitt, nummer, fehler))
    return ergebnis


def _registry_eintrag(eintrag):
    if not isinstance(eintrag, dict):
        raise _RegistryFehler("ist kein Block mit key, name, type, value.")
    unbekannt = sorted(set(eintrag) - REGISTRY_ANGABEN)
    if unbekannt:
        raise _RegistryFehler(
            "unbekannte Angabe(n) " + ", ".join(unbekannt) + ". Moeglich sind: "
            + ", ".join(sorted(REGISTRY_ANGABEN)) + ".")

    key = str(eintrag.get("key", "")).strip().strip("\\")
    if not key:
        raise _RegistryFehler("key fehlt.")
    if not (key + "\\").upper().startswith(tuple(w.upper() for w in REGISTRY_WURZELN)):
        if key.upper().startswith(("HKEY_CURRENT_USER", "HKCU")):
            raise _RegistryFehler(
                "HKEY_CURRENT_USER ist hier die Registry des Kontos SYSTEM, unter dem "
                "opsi-script laeuft - kein angemeldeter Benutzer saehe den Wert. "
                "Benutzereinstellungen gehoeren als Richtlinie nach "
                "HKEY_LOCAL_MACHINE\\SOFTWARE\\Policies\\...")
        raise _RegistryFehler("key muss mit HKEY_LOCAL_MACHINE, HKEY_CLASSES_ROOT oder "
                              "HKEY_USERS beginnen, nicht: " + key)
    if any(zeichen in key for zeichen in '[]"'):
        raise _RegistryFehler("key darf weder eckige Klammern noch Anfuehrungszeichen "
                              "enthalten.")

    if "name" not in eintrag:
        raise _RegistryFehler('name fehlt. Fuer den "(Standard)"-Wert des Schluessels: '
                              'name = "".')
    name = str(eintrag["name"])
    if '"' in name:
        raise _RegistryFehler("name darf kein doppeltes Anfuehrungszeichen enthalten.")

    typ = str(eintrag.get("type", "string")).strip().lower()
    if typ not in REGISTRY_TYPEN:
        raise _RegistryFehler('type = "{0}" gibt es nicht. Moeglich sind: {1}.'.format(
            typ, ", ".join(REGISTRY_TYPEN)))
    if "value" not in eintrag:
        raise _RegistryFehler("value fehlt.")
    wert = _registry_wert(typ, eintrag["value"])

    ansicht = str(eintrag.get("view", "64")).strip()
    if ansicht not in REGISTRY_ANSICHTEN:
        raise _RegistryFehler('view muss "64" oder "32" sein, nicht "{0}".'.format(ansicht))
    rueckbau = str(eintrag.get("uninstall", "remove")).strip().lower()
    if rueckbau not in REGISTRY_RUECKBAU:
        raise _RegistryFehler('uninstall muss "remove" oder "keep" sein, nicht "{0}".'
                              .format(rueckbau))

    for text in (key, name, wert):
        if re.search(r"\$\w+\$", text):
            raise _RegistryFehler("enthaelt etwas der Form $Name$ - opsi-script laese das "
                                  "als eigene Variable: " + text)

    return {"key": key, "name": name, "typ": typ, "wert": wert,
            "ansicht": ansicht, "rueckbau": rueckbau}


def _registry_wert(typ, wert):
    """Der Wert so, wie er hinter 'set "name" =' steht."""
    if typ in ("dword", "qword"):
        grenze = 0xFFFFFFFF if typ == "dword" else 0xFFFFFFFFFFFFFFFF
        text = str(wert).strip()
        try:
            zahl = int(text, 16) if text.lower().startswith("0x") else int(text)
        except ValueError:
            raise _RegistryFehler('value = "{0}" ist bei type = "{1}" keine Zahl '
                                  "(dezimal oder 0x...).".format(text, typ))
        if isinstance(wert, bool) or not 0 <= zahl <= grenze:
            raise _RegistryFehler("value = {0} liegt ausserhalb des Bereichs fuer {1}."
                                  .format(text, typ))
        return "{0}:{1}".format(REGISTRY_TYPEN[typ], zahl)
    if typ == "binary":
        text = " ".join(str(wert).split()).upper()
        if not re.fullmatch(r"[0-9A-F]{2}( [0-9A-F]{2})*", text):
            raise _RegistryFehler('value bei type = "binary" sind zweistellige Hexzahlen '
                                  'mit Leerzeichen, z. B. "00 01 0F".')
        return "REG_BINARY:" + text
    if typ == "multistring":
        if not isinstance(wert, list):
            raise _RegistryFehler('value bei type = "multistring" ist eine Liste, '
                                  'z. B. ["A", "B"].')
        teile = [str(t) for t in wert]
        if any("|" in t or '"' in t for t in teile):
            raise _RegistryFehler('Die Eintraege einer multistring-Liste duerfen weder "|" '
                                  "noch doppelte Anfuehrungszeichen enthalten - opsi-script "
                                  "trennt an |.")
        return 'REG_MULTI_SZ:"' + "|".join(teile) + '"'
    if isinstance(wert, (list, dict, bool)):
        raise _RegistryFehler('value bei type = "{0}" ist ein einzelner Text.'.format(typ))
    text = str(wert)
    if '"' in text:
        raise _RegistryFehler("value darf kein doppeltes Anfuehrungszeichen enthalten - "
                              "opsi-script kennt dafuer keine Schreibweise.")
    return '{0}:"{1}"'.format(REGISTRY_TYPEN[typ], text)


def _registry_sektionen(stamm, eintraege, befehl):
    """
    Aufrufe und Registry-Sektionen fuer eine Liste von Eintraegen - eine
    Sektion je Ansicht, weil /64Bit bzw. /32Bit fuer die ganze Sektion
    gilt. befehl(eintrag) liefert die Zeile unter openKey.
    """
    aufrufe, sektionen = [], []
    for ansicht in ("64", "32"):
        teil = [e for e in eintraege if e["ansicht"] == ansicht]
        if not teil:
            continue
        name = "Registry_{0}_{1}".format(stamm, ansicht)
        aufrufe.append("{0} {1}".format(name, REGISTRY_ANSICHTEN[ansicht]))
        sektionen += ["", "[" + name + "]"]
        offen = None
        for eintrag in teil:
            if eintrag["key"] != offen:
                sektionen.append("openKey [{0}]".format(eintrag["key"]))
                offen = eintrag["key"]
            sektionen.append(befehl(eintrag))
    return aufrufe, sektionen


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

    def setzen(eintrag):
        return 'set "{0}" = {1}'.format(eintrag["name"], eintrag["wert"])

    def loeschen(eintrag):
        return 'deleteVar "{0}"'.format(eintrag["name"])

    rueckbau = [e for e in list(pre_registry) + list(post_registry)
                if e["rueckbau"] == "remove"]
    teile = (
        ("pre", pre_registry, setzen,
         "Registry-Eintraege vor der Installation werden gesetzt.",
         "Keine Registry-Eintraege vor der Installation konfiguriert."),
        ("post", post_registry, setzen,
         "Registry-Eintraege nach der Installation werden gesetzt.",
         "Keine Registry-Eintraege nach der Installation konfiguriert."),
        ("uninstall", rueckbau, loeschen,
         "Die vom Paket gesetzten Registry-Werte werden entfernt.",
         "Keine Registry-Werte zurueckzunehmen."),
    )
    for teil, eintraege, befehl, mit, ohne in teile:
        aufrufe, sektionen = _registry_sektionen("ofw_product_" + teil, eintraege, befehl)
        out += ["", "[Sub_ofw_product_" + teil + "]"]
        out.append('comment "{0}"'.format(mit if aufrufe else ohne))
        out += aufrufe
        out += sektionen
    # Vor der Installation: nach dem ersten gescheiterten Befehl mit
    # on_error = "fail" laeuft keiner mehr. Danach: when = "always" auch nach
    # einem Fehlschlag, when = "success" nur ohne.
    out += _befehl_sektion("pre", pre_commands, lambda befehl: True)
    out += _befehl_sektion("post", post_commands,
                           lambda befehl: befehl["when"] == "success")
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

BEFEHL_ANGABEN = {"name", "run", "on_error", "when"}
BEFEHL_ON_ERROR = ("fail", "warn")
BEFEHL_WHEN = ("success", "always")
BEFEHL_MAX_ZEICHEN = 10000
BEFEHL_KENNUNG = "OFW-BEFEHL-EXITCODE:"
BEFEHL_VORSPANN = '$ErrorActionPreference = "Stop"\n'


def command_entries(cfg, abschnitt):
    """
    Die geprueften Befehle aus [[<abschnitt>.command]] - jeder als
    Dictionary mit name, on_error, when und aufruf (die fertige Zeile fuer
    $OfwCmdCall$). Wirft BuildError mit Klartext.
    """
    eintraege = (cfg.get(abschnitt, {}) or {}).get("command", []) or []
    if not isinstance(eintraege, list):
        raise BuildError("[{0}] command muss als [[{0}.command]]-Bloecke angegeben "
                         "werden.".format(abschnitt))
    ergebnis = []
    for nummer, eintrag in enumerate(eintraege, start=1):
        ort = "[[{0}.command]] Nr. {1}".format(abschnitt, nummer)
        if not isinstance(eintrag, dict):
            raise BuildError(ort + ": ist kein Block mit name und run.")
        erlaubt = BEFEHL_ANGABEN if abschnitt == "post" else BEFEHL_ANGABEN - {"when"}
        unbekannt = sorted(set(eintrag) - erlaubt)
        if unbekannt:
            zusatz = (" when gibt es nur bei [[post.command]] - vor der Installation "
                      "laeuft ein Befehl immer." if "when" in unbekannt else "")
            raise BuildError(ort + ": unbekannte Angabe(n) " + ", ".join(unbekannt)
                             + ". Moeglich sind: " + ", ".join(sorted(erlaubt)) + "."
                             + zusatz)
        name = str(eintrag.get("name", "")).strip()
        if not name:
            raise BuildError(ort + ": name fehlt - eine kurze Beschreibung fuer das Log.")
        if '"' in name or "'" in name or re.search(r"\$\w+\$", name):
            raise BuildError(ort + ": name darf keine Anfuehrungszeichen und nichts der "
                             "Form $Name$ enthalten: " + name)
        run = eintrag.get("run", "")
        if not isinstance(run, str) or not run.strip():
            raise BuildError(ort + " (" + name + "): run fehlt - der PowerShell-Befehl.")
        if len(run) > BEFEHL_MAX_ZEICHEN:
            raise BuildError(ort + " (" + name + "): run ist {0} Zeichen lang, erlaubt sind "
                             "{1}. Laengeres gehoert in eine .ps1-Datei im Paket."
                             .format(len(run), BEFEHL_MAX_ZEICHEN))
        on_error = str(eintrag.get("on_error", "fail")).strip().lower()
        if on_error not in BEFEHL_ON_ERROR:
            raise BuildError(ort + ' (' + name + '): on_error muss "fail" oder "warn" sein.')
        when = str(eintrag.get("when", "success")).strip().lower()
        if when not in BEFEHL_WHEN:
            raise BuildError(ort + ' (' + name + '): when muss "success" oder "always" sein.')
        ergebnis.append({"name": name, "on_error": on_error, "when": when,
                         "aufruf": befehl_aufruf(run)})
    return ergebnis


def befehl_aufruf(run):
    """Die PowerShell-Zeile fuer $OfwCmdCall$ - siehe oben."""
    kodiert = base64.b64encode((BEFEHL_VORSPANN + run).encode("utf-16-le")).decode("ascii")
    return ('& "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" '
            "-NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand "
            + kodiert + ' 2>&1 | ForEach-Object { "$_" }; "'
            + BEFEHL_KENNUNG + '" + $LASTEXITCODE')


def _befehl_sektion(teil, befehle, bedingt_auf_erfolg):
    """
    Sub_ofw_product_<teil>_commands. bedingt_auf_erfolg(befehl) sagt, ob der
    Befehl nur ohne vorherigen Fehler laufen darf.
    """
    out = ["", "[Sub_ofw_product_{0}_commands]".format(teil)]
    if not befehle:
        out.append('comment "Keine Befehle {0} der Installation konfiguriert."'.format(
            "vor" if teil == "pre" else "nach"))
        return out
    for befehl in befehle:
        zeilen = [
            "Set $OfwCmdName$    = " + o_str(befehl["name"]),
            "Set $OfwCmdOnError$ = " + o_str(befehl["on_error"]),
            "Set $OfwCmdCall$    = " + o_str(befehl["aufruf"]),
            "Sub_ofw_run_command",
        ]
        if bedingt_auf_erfolg(befehl):
            out.append('if $OfwFailed$ = "false"')
            out += ["\t" + z for z in zeilen]
            out.append("endif")
        else:
            out += zeilen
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
                             + TASKS_VORGABE + ": der Standardtyp des Installers.\n"
                             "Ist die Property features gesetzt, gilt deren Auswahl - "
                             "Inno wechselt dann selbst auf den benutzerdefinierten Typ."),
             "values": [TASKS_VORGABE] + list(types_all),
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
                             + TASKS_VORGABE + ": so, wie der Installer es vorsieht.\n"
                             "Sonst genau die gewaehlten Aufgaben; nichts gewaehlt heisst: "
                             "keine."),
             "values": [TASKS_VORGABE] + list(tasks_all),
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
    beispiel = {
        "msiProperties": ["ALLUSERS=1", "REBOOT=ReallySuppress"],
        "command": "setup.exe --mode unattended",
    }
    print("Selbsttest INSTALLER_TYPES ({0} Typen)".format(len(INSTALLER_TYPES)))
    fehler = 0
    for name in INSTALLER_TYPES:
        try:
            command = render_install_command(name, "setup-x64.exe", "demo", beispiel)
        except BuildError as exc:
            print("  FEHLER  {0}: {1}".format(name, exc))
            fehler += 1
            continue
        spec = INSTALLER_TYPES[name]
        print("  ok      {0}".format(name))
        print("            Aufruf      : " + command)
        print("            runtime_args: "
              + (", ".join(spec["runtime_args"]) or "keine"))
        print("            Deinstall   : "
              + (spec["uninstall_args"] or "(ueber ProductCode bzw. Registry)"))
    print("")
    print("Ergebnis: " + ("alle Typen in Ordnung" if not fehler
                          else "{0} fehlerhaft".format(fehler)))
    return 1 if fehler else 0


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
