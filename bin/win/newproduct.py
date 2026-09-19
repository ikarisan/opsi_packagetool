#!/usr/bin/env python3
"""
newproduct.py - legt ein neues Produkt an.

Zwei Quellen:
  * eine URL   - die Datei wird heruntergeladen
  * eine Datei - sie wird ins Repository kopiert

Danach wird sie mit probe.py analysiert und daraus eine product.toml
erzeugt, die so weit vorbefuellt ist, wie es sich verantworten laesst.

Was sich ableiten laesst und was nicht:

  MSI   Version, ProductCode, Feature-Liste und der DisplayName. Windows
        nimmt als DisplayName die Eigenschaft ARPDISPLAYNAME, und wenn
        die fehlt, ProductName - genau diese Regel wird hier
        nachgebildet. Ein MSI-Produkt ist damit oft schon baubar.

  EXE   Version und Installertyp. Der DisplayName laesst sich NICHT
        ableiten; dafuer bleibt ein TODO stehen. Ohne ihn scheitert das
        Paket spaeter auf dem Client mit einer klaren Meldung, statt
        still das Falsche zu tun.

Aufruf:
    python bin\\win\\newproduct.py <id> --url <adresse>
    python bin\\win\\newproduct.py <id> --file <pfad>
"""

import os
import re
import shutil
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp                     # noqa: E402
import probe as probe_mod          # noqa: E402
from review import bekannte_typen  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ID_MUSTER = re.compile(r"^[a-z0-9][a-z0-9._-]*$")

# Ein Token gilt als Versionsangabe, wenn es aus Ziffern mit mindestens
# einem Punkt besteht - "25.01" ja, "7-Zip" nein. Genau diese
# Unterscheidung braucht es, damit aus "7-Zip 25.01 (x64 edition)" nicht
# versehentlich "*" wird.
VERSION_TOKEN = re.compile(r"^v?\d+(\.\d+)+", re.IGNORECASE)


class NewProductError(Exception):
    pass


# ---------------------------------------------------------------------
# Ableitungen
# ---------------------------------------------------------------------

def basisname(anzeigename):
    """
    Schneidet die Versionsangabe und alles danach ab.
    "7-Zip 25.01 (x64 edition)" -> "7-Zip"
    "KeePassXC"                 -> "KeePassXC"
    """
    if not anzeigename:
        return ""
    teile = anzeigename.split()
    behalten = []
    for index, teil in enumerate(teile):
        if index > 0 and VERSION_TOKEN.match(teil):
            break
        if index > 0 and teil.startswith("(") :
            break
        behalten.append(teil)
    return " ".join(behalten).strip(" -,")


def display_name_muster(daten):
    """
    Das Suchmuster fuer die Uninstall-Registry. Nur aus einer MSI
    ableitbar - dort steht der Wert, den Windows spaeter selbst
    eintraegt.
    """
    roh = (daten.get("arp_display_name") or daten.get("product_name") or "").strip()
    basis = basisname(roh)
    return (basis + "*") if basis else ""


def aufloesen(url, cfg, log):
    """
    Ermittelt zu einer Adresse die tatsaechlich zu ladende Adresse und
    die Dateiendung. Drei Faelle, in dieser Reihenfolge:

    1. Die Adresse endet auf .msi oder .exe - fertig.

    2. Sie enthaelt eine eingebettete Adresse in einem Parameter. So
       arbeiten Downloadseiten wie adoptium.net/de/download?link=...
       Die Seite selbst liefert HTML, der Parameter zeigt auf die Datei.

    3. Weder noch: dann wird der Server gefragt. Adressen wie
       api.adoptium.net/v3/installer/latest/... sehen nach nichts aus,
       nennen den Dateinamen aber im Content-Disposition-Kopf.

    Rueckgabe: (adresse, endung)
    """
    endung = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    if endung in (".msi", ".exe"):
        return url, endung

    # 2. eingebettete Adresse in den Parametern
    for werte in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).values():
        for wert in werte:
            if not wert.lower().startswith(("http://", "https://")):
                continue
            innen = os.path.splitext(urllib.parse.urlparse(wert).path)[1].lower()
            if innen in (".msi", ".exe"):
                log("Die Adresse ist eine Downloadseite. Verwende die darin "
                    "enthaltene Adresse:")
                log("  " + wert)
                return wert, innen

    # 3. den Server nach dem Dateinamen fragen
    log("Der Adresse ist der Dateityp nicht anzusehen - frage den Server ...")
    ziel, name = ofwhttp.probe_download(url, cfg=cfg)
    innen = os.path.splitext(name)[1].lower()
    if innen not in (".msi", ".exe"):
        innen = os.path.splitext(urllib.parse.urlparse(ziel).path)[1].lower()
    if innen in (".msi", ".exe"):
        log("  Server nennt: " + (name or ziel))
        return url, innen
    return url, innen


def geschaetzter_platz(groesse_bytes):
    """
    Grobe Schaetzung des Platzbedarfs: das Dreifache der Installerdatei,
    mindestens 200 MB, auf 50 aufgerundet. Bewusst grosszuegig - der Wert
    steht in product.toml und ist von Hand korrigierbar.
    """
    mb = (groesse_bytes * 3) // 1048576
    mb = max(mb, 200)
    return int((mb + 49) // 50 * 50)


# ---------------------------------------------------------------------
# TOML erzeugen
# ---------------------------------------------------------------------

def t(value):
    """TOML-String mit verdoppelten Backslashes."""
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_toml(product_id, daten, installer_name, url, hinweise):
    ist_msi = installer_name.lower().endswith(".msi")
    name = basisname(daten.get("product_name", "")) or product_id
    typ = daten.get("detected_type") or ""
    version = "" if not daten.get("version_trusted", True) else ""
    muster = display_name_muster(daten) if ist_msi else ""
    features = [f["name"] for f in daten.get("features", [])]
    platz = geschaetzter_platz(daten.get("size", 0))

    zeilen = [
        "# =====================================================================",
        "# {0} - erzeugt von bin/win/newproduct.py".format(product_id),
        "# ---------------------------------------------------------------------",
        "# Die mit TODO markierten Stellen muessen Sie noch ausfuellen.",
        "# Alles andere stammt aus der Analyse der Installerdatei.",
        "# =====================================================================",
        "",
        "[product]",
        "id              = " + t(product_id),
        "name            = " + t(name),
        'description     = ""            # TODO: kurze Beschreibung',
        'icon            = ""            # optional: Bild im Installationsfenster (PNG, 160x160)',
        'advice          = "Maschineninstallation fuer alle Benutzer."',
        "priority        = 0",
        "licenseRequired = false",
        'min_os_build    = "19045"',
        "",
        "[package]",
        "version = 1",
        "",
        "[source]",
        "installer = " + t("files/" + installer_name),
    ]

    if typ:
        zeilen.append("type      = " + t(typ) + "   # von probe.py erkannt")
    else:
        # Die Liste kommt aus der Typtabelle, nicht von Hand: sie stand
        # hier einmal fest im Text und war nach dem naechsten neuen Typ
        # veraltet, ohne dass es jemandem auffiel.
        zeilen.append('type      = ""   # TODO: probe.py konnte den Typ nicht')
        zeilen.append("                 # erkennen. Zulaessig sind:")
        zeile = "                 #"
        for name in bekannte_typen():
            if len(zeile) + len(name) + 2 > 74:
                zeilen.append(zeile)
                zeile = "                 #"
            zeile += " " + name + ","
        zeilen.append(zeile.rstrip(","))

    if typ == "delldup":
        zeilen.append('version   = ""   # TODO: BIOS-Version von der Dell-')
        zeilen.append("                 # Downloadseite, z. B. 1.28.0 - so, wie das")
        zeilen.append("                 # BIOS-Setup sie anzeigt. Die Version in der")
        zeilen.append("                 # EXE ist die des Update-Rahmens.")
    elif typ == "msu":
        zeilen.append('version   = ""   # TODO: Erscheinungsdatum des Updates als')
        zeilen.append("                 # JJJJ.MM.TT, z. B. 2026.06.09. Ein")
        zeilen.append("                 # Windows-Update traegt keine eigene Version.")
    elif daten.get("version_trusted", True):
        zeilen.append('version   = ""   # leer = Wert aus probe.json ('
                      + str(daten.get("version", "?")) + ")")
    else:
        # Die Datei gibt nichts Brauchbares her. Dann bleibt der Name,
        # unter dem der Hersteller sie ausliefert - probe.py legt die
        # Version daraus daneben. Sie steht als Vorschlag im Kommentar,
        # nicht im Wert: eingetragen wird sie erst nach dem Nachsehen
        # beim Hersteller.
        zeilen.append('version   = ""   # TODO: die aus der Datei gelesene Version')
        zeilen.append("                 # " + str(daten.get("version_note", "")))
        zeilen.append("                 # ist unbrauchbar. Echte Version eintragen,")
        zeilen.append("                 # sonst bricht der Build ab.")
        if daten.get("version_im_namen"):
            zeilen.append("                 # Vorschlag aus dem Namen beim Hersteller")
            zeilen.append("                 # ({0}): {1}".format(
                daten.get("version_im_namen_quelle", ""), daten["version_im_namen"]))

    zeilen.append('transform = ""')
    if url:
        if VERSION_TOKEN.search(url) or re.search(r"\d+\.\d+", url):
            zeilen.append("# ACHTUNG: diese Adresse enthaelt eine Versionsnummer und ist")
            zeilen.append("# beim naechsten Release des Herstellers tot. Dann entweder")
            zeilen.append("# hier anpassen oder die Datei von Hand ablegen.")
        zeilen.append("url       = " + t(url))
    else:
        zeilen.append('url       = ""   # optional: Adresse fuer "Von URL laden"')

    zeilen += ["", "[detect]"]
    if typ == "delldup":
        # Eine Firmware steht in keinem Uninstall-Schluessel. Erkannt wird
        # sie ueber Win32_BIOS, verglichen mit [source] version.
        zeilen.append('displayName    = ""   # bei delldup nicht benutzt')
    elif typ == "msu":
        # Ein Windows-Update steht in keinem Uninstall-Schluessel.
        # Erkannt wird es ueber die Buildnummer, die das Update
        # hinterlaesst - sie steht im Titel des Updates in Klammern.
        zeilen.append('targetBuild    = ""   # TODO: Ziel-Buildnummer, z. B.')
        zeilen.append("                      # 26200.8655. Steht im Titel des")
        zeilen.append("                      # Updates und in dessen readme.md.")
        zeilen.append('displayName    = ""   # bei msu nicht benutzt')
    elif muster:
        zeilen.append("displayName    = " + t(muster)
                      + "   # aus der MSI abgeleitet")
    else:
        zeilen.append('displayName    = ""   # TODO: so, wie das Programm in')
        zeilen.append("                      # Apps & Features steht, mit * am Ende.")
        zeilen.append("                      # Aus einer EXE nicht ableitbar - einmal")
        zeilen.append("                      # von Hand installieren und nachsehen.")
    if typ in ("msu", "delldup"):
        zeilen.append('msiProductCode = ""   # bei ' + typ + ' nicht benutzt')
        zeilen.append('exePath        = ""   # bei ' + typ + ' nicht benutzt')
    else:
        zeilen.append('msiProductCode = ""   # leer = Wert aus probe.json')
        zeilen.append('exePath        = ""   # optional: Rueckfallebene, z.B.')
        zeilen.append('                      # "%ProgramFiles64Dir%\\\\Programm\\\\app.exe"')

    zeilen += ["", "[install]"]
    if ist_msi:
        zeilen.append('msiProperties     = ["ALLUSERS=1", "REBOOT=ReallySuppress"]')
    else:
        zeilen.append("msiProperties     = []")
    if features:
        zeilen.append("# In der MSI vorhandene Features: " + ", ".join(features))
        zeilen.append("# Leere Liste bedeutet: der Standardumfang des Installers.")
    zeilen.append("addLocal          = []")
    if typ == "generic":
        zeilen.append('command           = ""   # TODO: volle Kommandozeile, z.B.')
        zeilen.append('                         # "\\"%ScriptPath%\\\\files\\\\setup.exe\\" /quiet /norestart"')
    zeilen.append('args              = ""')
    if typ == "delldup":
        # 3010 und 1641 sind Windows-Installer-Codes, die ein DUP nie
        # zurueckgibt. Neustart- und Skip-Codes kommen aus der Typtabelle.
        zeilen.append("exitCodesOk       = [0]")
    else:
        zeilen.append("exitCodesOk       = [0, 3010, 1641]")
    zeilen.append('blockingProcesses = []   # TODO: Programme, die vorher nicht')
    zeilen.append("                         # laufen duerfen, z.B. [\"app.exe\"]")
    if typ in ("msu", "delldup"):
        # Zwei verschiedene Listen, absichtlich getrennt: die obere
        # verhindert die Installation, diese hier nur den Neustart.
        zeilen.append("rebootBlockingProcesses = []   # TODO: Programme, bei denen")
        zeilen.append('                               # NIE von allein neu gestartet')
        zeilen.append('                               # wird, z.B. ["OUTLOOK"]')
    if typ == "msu":
        # Ein Windows-Update braucht neben der lokalen Kopie noch
        # Arbeitsraum fuer den Komponentenspeicher. Die uebliche
        # Schaetzung aus der Dateigroesse reicht dafuer nicht.
        zeilen.append("minSpaceMB        = {0}   # Datei plus Arbeitsraum fuer".format(
            max(platz * 3, 20000)))
        zeilen.append("                         # den Komponentenspeicher")
    else:
        zeilen.append("minSpaceMB        = {0}   # geschaetzt".format(platz))

    if typ == "delldup":
        # Den Neustart nach dem Bereitstellen loest das Framework aus, nicht
        # das DUP (kein /r) - siehe docs/dell-bios.md.
        zeilen += [
            "",
            "[property_defaults]",
            "# allow    : opsi startet nach dem Bereitstellen sofort neu und",
            "#            prueft danach, ob das BIOS angekommen ist.",
            "# suppress : geflasht wird beim naechsten Neustart des Anwenders.",
            "# Das ist nur die Vorgabe im Paket - je Client in configed aenderbar.",
            'reboot_policy = "allow"',
        ]

    # Nicht jedes Produkt laesst sich entfernen. Bei einem Windows-Update
    # oder einer Firmware ist das die Vorgabe des Typs; bei allem anderen
    # muss es jemand wissen - die Defender-Plattform etwa ist eine
    # gewoehnliche selbstentpackende EXE und trotzdem nicht entfernbar.
    # Ohne den Eintrag scheitert dort spaeter jede AKTUALISIERUNG, weil
    # das Framework zuerst die Vorversion entfernen will.
    zeilen += [
        "",
        "[uninstall]",
        'command  = ""   # optional: eigene Deinstallation statt der',
        "                # automatisch ermittelten",
        "# possible = false   # setzen, wenn sich das Produkt NUR installieren",
        "#                    # und aktualisieren laesst. Dann wird",
        "#                    # ueberinstalliert statt vorher entfernt.",
        '# note     = "Begruendung, die dann im Log steht."',
        "",
        "[post]",
        'icon_name        = ""   # optional: Desktop-Verknuepfung',
        'icon_target      = ""',
        'icon_working_dir = ""',
        "",
        "[cleanup]",
        'paths    = []   # TODO: Reste, die der Deinstaller stehen laesst',
        "registry = []",
        "",
    ]

    for hinweis in hinweise:
        zeilen.insert(6, "# HINWEIS: " + hinweis)

    return "\n".join(zeilen) + "\n"


# ---------------------------------------------------------------------
# Ablauf
# ---------------------------------------------------------------------

def create(product_id, quelle_art, quelle_wert, cfg=None, log=print):
    product_id = (product_id or "").strip().lower()
    if not ID_MUSTER.match(product_id):
        raise NewProductError(
            "Ungueltige Produkt-ID: " + (product_id or "(leer)") + "\n"
            "Erlaubt sind Kleinbuchstaben, Ziffern, Punkt, Bindestrich und "
            "Unterstrich; das erste Zeichen muss ein Buchstabe oder eine Ziffer sein."
        )

    product_dir = os.path.join(ROOT, "products", product_id)
    if os.path.exists(product_dir):
        raise NewProductError(
            "Das Produkt gibt es schon: " + product_dir + "\n"
            "Bitte einen anderen Namen waehlen oder das Verzeichnis vorher entfernen."
        )

    # Endung bestimmen
    if quelle_art == "url":
        quelle_wert, endung = aufloesen(quelle_wert, cfg, log)
    else:
        endung = os.path.splitext(quelle_wert)[1].lower()
    if endung not in (".msi", ".exe", ".msu"):
        raise NewProductError(
            "Es werden nur .msi-, .exe- und .msu-Dateien unterstuetzt, gefunden: "
            + (endung or "keine Endung")
        )

    # Stabiler Dateiname im Repository: die Version steckt in der Datei,
    # nicht im Namen. Dadurch aendert sich source.installer beim naechsten
    # Update nicht.
    installer_name = product_id + "-x64" + endung
    files_dir = os.path.join(product_dir, "files")
    ziel = os.path.join(files_dir, installer_name)

    os.makedirs(files_dir)
    hinweise = []
    try:
        if quelle_art == "url":
            log("Lade herunter: " + quelle_wert)
            _pfad, quellname = ofwhttp.download(quelle_wert, ziel, cfg=cfg, log=log)
        else:
            if not os.path.isfile(quelle_wert):
                raise NewProductError("Die Datei gibt es nicht: " + quelle_wert)
            log("Kopiere " + quelle_wert)
            shutil.copy2(quelle_wert, ziel)
            quellname = os.path.basename(quelle_wert)
        log("Abgelegt als files/" + installer_name)
        # Der Name beim Hersteller, bevor er verlorengeht - probe.py
        # liest daraus einen Versionsvorschlag, falls die Datei selbst
        # keinen brauchbaren Wert hergibt.
        probe_mod.merke_quellname(product_id, quellname, os.path.getsize(ziel))

        # Vorlaeufige product.toml, damit probe.py sie lesen kann
        vorlaeufig = "\n".join([
            "[product]", "id = " + t(product_id),
            "", "[source]",
            "installer = " + t("files/" + installer_name),
            'type = "msi"' if endung == ".msi" else 'type = "generic"',
            "",
        ])
        with open(os.path.join(product_dir, "product.toml"), "w",
                  encoding="utf-8", newline="\n") as handle:
            handle.write(vorlaeufig)

        log("Analysiere ...")
        daten, _pfad = probe_mod.probe_product(product_id)
        log("  Version : " + (daten.get("version") or "nicht ermittelbar"))
        log("  Typ     : " + (daten.get("detected_type") or "nicht erkannt"))
        if daten.get("product_code"):
            log("  Code    : " + daten["product_code"])
        if daten.get("features"):
            log("  Features: " + ", ".join(f["name"] for f in daten["features"]))
        if not daten.get("version_trusted", True):
            hinweise.append(daten.get("version_note", ""))
        if not daten.get("detected_type"):
            hinweise.append("Der Installertyp konnte nicht erkannt werden - "
                            "source.type von Hand setzen.")

        url = quelle_wert if quelle_art == "url" else ""
        with open(os.path.join(product_dir, "product.toml"), "w",
                  encoding="utf-8", newline="\n") as handle:
            handle.write(render_toml(product_id, daten, installer_name, url, hinweise))
    except Exception:
        # Halb angelegte Produkte sind schlimmer als gar keine.
        shutil.rmtree(product_dir, ignore_errors=True)
        raise

    return os.path.join(product_dir, "product.toml")


def offene_punkte(toml_pfad):
    """Die TODO-Zeilen der erzeugten Datei, fuer die Ausgabe im Panel."""
    treffer = []
    with open(toml_pfad, encoding="utf-8") as handle:
        for zeile in handle:
            if "TODO" in zeile:
                treffer.append(zeile.strip())
    return treffer


def main(argv):
    if len(argv) < 4 or argv[2] not in ("--url", "--file"):
        sys.stderr.write(__doc__ + "\n")
        return 2
    try:
        pfad = create(argv[1], "url" if argv[2] == "--url" else "file", argv[3])
    except (NewProductError, ofwhttp.DownloadError, probe_mod.ProbeError) as exc:
        sys.stderr.write("\nFEHLER: " + str(exc) + "\n")
        return 1
    print("")
    print("Angelegt: " + pfad)
    offen = offene_punkte(pfad)
    if offen:
        print("")
        print("Noch auszufuellen:")
        for zeile in offen:
            print("  " + zeile)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
