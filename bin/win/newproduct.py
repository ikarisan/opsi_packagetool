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
import tomllib
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import archive                            # noqa: E402
import ofwhttp                            # noqa: E402
import probe as probe_mod                 # noqa: E402
from review import known_installer_types, toml_value  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]*$")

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

def base_name(display_name):
    """
    Schneidet die Versionsangabe und alles danach ab.
    "7-Zip 25.01 (x64 edition)" -> "7-Zip"
    "KeePassXC"                 -> "KeePassXC"
    """
    if not display_name:
        return ""
    parts = display_name.split()
    keep = []
    for index, part in enumerate(parts):
        if index > 0 and VERSION_TOKEN.match(part):
            break
        if index > 0 and part.startswith("(") :
            break
        keep.append(part)
    return " ".join(keep).strip(" -,")


def display_name_pattern(data):
    """
    Das Suchmuster fuer die Uninstall-Registry. Nur aus einer MSI
    ableitbar - dort steht der Wert, den Windows spaeter selbst
    eintraegt.
    """
    raw = (data.get("arp_display_name") or data.get("product_name") or "").strip()
    base = base_name(raw)
    return (base + "*") if base else ""


# Endungen, bei denen die Adresse selbst schon die Datei ist.
DIRECT = (".msi", ".exe", ".zip")


def resolve(url, cfg, log):
    """
    Ermittelt zu einer Adresse die tatsaechlich zu ladende Adresse und
    die Dateiendung. Drei Faelle, in dieser Reihenfolge:

    1. Die Adresse endet auf .msi, .exe oder .zip - fertig. Ein ZIP ist
       ein Archiv, in dem der Installer steckt; create() packt ihn aus.

    2. Sie enthaelt eine eingebettete Adresse in einem Parameter. So
       arbeiten Downloadseiten wie adoptium.net/de/download?link=...
       Die Seite selbst liefert HTML, der Parameter zeigt auf die Datei.

    3. Weder noch: dann wird der Server gefragt. Adressen wie
       api.adoptium.net/v3/installer/latest/... sehen nach nichts aus,
       nennen den Dateinamen aber im Content-Disposition-Kopf.

    Rueckgabe: (adresse, endung)
    """
    extension = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    if extension in DIRECT:
        return url, extension

    # 2. eingebettete Adresse in den Parametern
    for values in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).values():
        for value in values:
            if not value.lower().startswith(("http://", "https://")):
                continue
            inner = os.path.splitext(urllib.parse.urlparse(value).path)[1].lower()
            if inner in DIRECT:
                log("Die Adresse ist eine Downloadseite. Verwende die darin "
                    "enthaltene Adresse:")
                log("  " + value)
                return value, inner

    # 3. den Server nach dem Dateinamen fragen
    log("Der Adresse ist der Dateityp nicht anzusehen - frage den Server ...")
    target, name = ofwhttp.probe_download(url, cfg=cfg)
    inner = os.path.splitext(name)[1].lower()
    if inner not in DIRECT:
        inner = os.path.splitext(urllib.parse.urlparse(target).path)[1].lower()
    if inner in DIRECT:
        log("  Server nennt: " + (name or target))
        return url, inner
    return url, inner


# Ein Treiberpaket ist ein Ordner mit ein paar Dutzend Dateien. Wer die
# .inf aus C:\Windows\INF oder aus dem Wurzelverzeichnis einer Treiber-DVD
# waehlt, bekaeme sonst tausende Dateien ins Produkt kopiert.
DRIVER_MAX_FILES = 2000
DRIVER_MAX_BYTES = 2 * 1024 * 1024 * 1024


def driver_folder_extent(folder):
    """
    (anzahl, bytes) des Ordners, der als Treiberpaket uebernommen werden
    soll. Bricht ab, sobald er offenkundig kein einzelnes Paket ist.
    """
    count, size = 0, 0
    for base, _folders, names in os.walk(folder):
        for name in names:
            count += 1
            size += os.path.getsize(os.path.join(base, name))
            if count > DRIVER_MAX_FILES or size > DRIVER_MAX_BYTES:
                raise NewProductError(
                    "Der Ordner " + folder + " enthaelt mehr als "
                    + str(DRIVER_MAX_FILES) + " Dateien bzw. 2 GB - das ist kein "
                    "einzelnes Treiberpaket. Bitte die .inf mit ihren Dateien "
                    "in einen eigenen Ordner legen und von dort waehlen.")
    return count, size


def estimated_space(size_bytes):
    """
    Grobe Schaetzung des Platzbedarfs: das Dreifache der Installerdatei,
    mindestens 200 MB, auf 50 aufgerundet. Bewusst grosszuegig - der Wert
    steht in product.toml und ist von Hand korrigierbar.
    """
    mb = (size_bytes * 3) // 1048576
    mb = max(mb, 200)
    return int((mb + 49) // 50 * 50)


# ---------------------------------------------------------------------
# TOML erzeugen
# ---------------------------------------------------------------------

def t(value):
    """TOML-String mit derselben Kodierung wie beim Bearbeiten."""
    return toml_value("text", str(value))


def _comment(value):
    return t(value)[1:-1]


def render_toml(product_id, data, installer_name, url, notes):
    is_msi = installer_name.lower().endswith(".msi")
    name = base_name(data.get("product_name", "")) or product_id
    installer_type = data.get("detected_type") or ""
    version = "" if not data.get("version_trusted", True) else ""
    pattern = display_name_pattern(data) if is_msi else ""
    features = [f["name"] for f in data.get("features", [])]
    space = estimated_space(data.get("size", 0))

    lines = [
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

    if installer_type:
        lines.append("type      = " + t(installer_type) + "   # von probe.py erkannt")
    else:
        # Die Liste kommt aus der Typtabelle, nicht von Hand: sie stand
        # hier einmal fest im Text und war nach dem naechsten neuen Typ
        # veraltet, ohne dass es jemandem auffiel.
        lines.append('type      = ""   # TODO: probe.py konnte den Typ nicht')
        lines.append("                 # erkennen. Zulaessig sind:")
        line = "                 #"
        for name in known_installer_types():
            if len(line) + len(name) + 2 > 74:
                lines.append(line)
                line = "                 #"
            line += " " + name + ","
        lines.append(line.rstrip(","))

    if installer_type == "delldup":
        lines.append('version   = ""   # TODO: BIOS-Version von der Dell-')
        lines.append("                 # Downloadseite, z. B. 1.28.0 - so, wie das")
        lines.append("                 # BIOS-Setup sie anzeigt. Die Version in der")
        lines.append("                 # EXE ist die des Update-Rahmens.")
    elif installer_type == "msu":
        lines.append('version   = ""   # TODO: Erscheinungsdatum des Updates als')
        lines.append("                 # JJJJ.MM.TT, z. B. 2026.06.09. Ein")
        lines.append("                 # Windows-Update traegt keine eigene Version.")
    elif data.get("version_trusted", True):
        lines.append('version   = ""   # leer = Wert aus probe.json ('
                      + _comment(data.get("version", "?")) + ")")
    else:
        # Die Datei gibt nichts Brauchbares her. Dann bleibt der Name,
        # unter dem der Hersteller sie ausliefert - probe.py legt die
        # Version daraus daneben. Sie steht als Vorschlag im Kommentar,
        # nicht im Wert: eingetragen wird sie erst nach dem Nachsehen
        # beim Hersteller.
        lines.append('version   = ""   # TODO: die aus der Datei gelesene Version')
        lines.append("                 # " + _comment(data.get("version_note", "")))
        lines.append("                 # ist unbrauchbar. Echte Version eintragen,")
        lines.append("                 # sonst bricht der Build ab.")
        if data.get("version_from_name"):
            lines.append("                 # Vorschlag aus dem Namen beim Hersteller")
            lines.append("                 # ({0}): {1}".format(
                _comment(data.get("version_from_name_source", "")),
                _comment(data["version_from_name"])))

    lines.append('transform = ""')
    if url:
        if VERSION_TOKEN.search(url) or re.search(r"\d+\.\d+", url):
            lines.append("# ACHTUNG: diese Adresse enthaelt eine Versionsnummer und ist")
            lines.append("# beim naechsten Release des Herstellers tot. Abhilfe im Panel:")
            lines.append("# Produkt -> Download-Adresse einrichten (urlRegex).")
        lines.append("url       = " + t(url))
    else:
        lines.append('url       = ""   # optional: Adresse fuer "Von URL laden"')

    lines += ["", "[detect]"]
    if installer_type == "delldup":
        # Eine Firmware steht in keinem Uninstall-Schluessel. Erkannt wird
        # sie ueber Win32_BIOS, verglichen mit [source] version.
        lines.append('displayName    = ""   # bei delldup nicht benutzt')
    elif installer_type == "msu":
        # Ein Windows-Update steht in keinem Uninstall-Schluessel.
        # Erkannt wird es ueber die Buildnummer, die das Update
        # hinterlaesst - sie steht im Titel des Updates in Klammern.
        lines.append('targetBuild    = ""   # TODO: Ziel-Buildnummer, z. B.')
        lines.append("                      # 26200.8655. Steht im Titel des")
        lines.append("                      # Updates und in dessen readme.md.")
        lines.append('displayName    = ""   # bei msu nicht benutzt')
    elif installer_type == "treiberpaket":
        # Ein Treiber steht in keinem Uninstall-Schluessel. Erkannt wird er
        # im Treiberspeicher von Windows, ueber den Namen der .inf - den
        # Befehl dafuer bringt der Typ selbst mit.
        lines.append('displayName    = ""   # bei treiberpaket nicht benutzt:')
        lines.append("                      # erkannt wird ueber den Treiberspeicher")
    elif pattern:
        lines.append("displayName    = " + t(pattern)
                      + "   # aus der MSI abgeleitet")
    else:
        lines.append('displayName    = ""   # TODO: so, wie das Programm in')
        lines.append("                      # Apps & Features steht, mit * am Ende.")
        lines.append("                      # Aus einer EXE nicht ableitbar - einmal")
        lines.append("                      # von Hand installieren und nachsehen.")
    if installer_type in ("msu", "delldup", "treiberpaket"):
        lines.append('msiProductCode = ""   # bei ' + installer_type + ' nicht benutzt')
        lines.append('exePath        = ""   # bei ' + installer_type + ' nicht benutzt')
    else:
        lines.append('msiProductCode = ""   # leer = Wert aus probe.json')
        lines.append('exePath        = ""   # optional: Rueckfallebene, z.B.')
        lines.append('                      # "%ProgramFiles64Dir%\\\\Programm\\\\app.exe"')

    lines += ["", "[install]"]
    if is_msi:
        lines.append('msiProperties     = ["ALLUSERS=1", "REBOOT=ReallySuppress"]')
    else:
        lines.append("msiProperties     = []")
    if features:
        lines.append("# In der MSI vorhandene Features: " + _comment(", ".join(features)))
        lines.append("# Leere Liste bedeutet: der Standardumfang des Installers.")
    lines.append("addLocal          = []")
    if installer_type == "generic":
        lines.append('command           = ""   # TODO: volle Kommandozeile, z.B.')
        lines.append('                         # "\\"%ScriptPath%\\\\files\\\\setup.exe\\" /quiet /norestart"')
    lines.append('args              = ""')
    if installer_type == "delldup":
        # 3010 und 1641 sind Windows-Installer-Codes, die ein DUP nie
        # zurueckgibt. Neustart- und Skip-Codes kommen aus der Typtabelle.
        lines.append("exitCodesOk       = [0]")
    else:
        lines.append("exitCodesOk       = [0, 3010, 1641]")
    lines.append('blockingProcesses = []   # TODO: Programme, die vorher nicht')
    lines.append("                         # laufen duerfen, z.B. [\"app.exe\"]")
    if installer_type in ("msu", "delldup"):
        # Zwei verschiedene Listen, absichtlich getrennt: die obere
        # verhindert die Installation, diese hier nur den Neustart.
        lines.append("rebootBlockingProcesses = []   # TODO: Programme, bei denen")
        lines.append('                               # NIE von allein neu gestartet')
        lines.append('                               # wird, z.B. ["OUTLOOK"]')
    if installer_type == "msu":
        # Ein Windows-Update braucht neben der lokalen Kopie noch
        # Arbeitsraum fuer den Komponentenspeicher. Die uebliche
        # Schaetzung aus der Dateigroesse reicht dafuer nicht.
        lines.append("minSpaceMB        = {0}   # Datei plus Arbeitsraum fuer".format(
            max(space * 3, 20000)))
        lines.append("                         # den Komponentenspeicher")
    else:
        lines.append("minSpaceMB        = {0}   # geschaetzt".format(space))

    if installer_type == "delldup":
        # Den Neustart nach dem Bereitstellen loest das Framework aus, nicht
        # das DUP (kein /r) - siehe docs/dell-bios-updates.md.
        lines += [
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
    lines += [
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

    for note in notes:
        lines.insert(6, "# HINWEIS: " + _comment(note))

    text = "\n".join(lines) + "\n"
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise NewProductError("Die Produktvorlage ergibt kein gueltiges TOML: "
                              + str(error)) from error
    return text


# ---------------------------------------------------------------------
# Ablauf
# ---------------------------------------------------------------------

def create(product_id, source_kind, source_value, cfg=None, log=print):
    product_id = (product_id or "").strip().lower()
    if not ID_PATTERN.match(product_id):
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
    if source_kind == "url":
        source_value, extension = resolve(source_value, cfg, log)
    else:
        extension = os.path.splitext(source_value)[1].lower()
    is_driver = extension == ".inf" and source_kind == "file"
    is_archive = extension == ".zip"
    if extension not in (".msi", ".exe", ".msu") and not is_driver and not is_archive:
        raise NewProductError(
            "Es werden nur .msi-, .exe- und .msu-Dateien unterstuetzt, ein "
            "ZIP-Archiv, in dem genau eine solche Datei steckt - und die .inf "
            "eines Treiberpakets, wenn sie als Datei gewaehlt wird. "
            "Gefunden: " + (extension or "keine Endung")
        )

    files_dir = os.path.join(product_dir, "files")
    notes = []
    os.makedirs(product_dir)
    try:
        member = ""
        if is_archive:
            # Der Installer steckt in einem Archiv. Erst wenn feststeht,
            # welche Datei das ist, steht auch die Endung fest.
            os.makedirs(files_dir)
            if source_kind == "url":
                packed = os.path.join(product_dir, "download.zip")
                log("Lade herunter: " + source_value)
                ofwhttp.download(source_value, packed, cfg=cfg, log=log)
            else:
                packed = source_value
                if not os.path.isfile(packed):
                    raise NewProductError("Die Datei gibt es nicht: " + packed)
            try:
                if not archive.is_plain_zip(packed):
                    raise archive.ArchiveError("Die Datei ist kein ZIP-Archiv.")
                names = archive.member_names(packed)
                member = archive.choose(names)
            except archive.ArchiveError as exc:
                raise NewProductError(
                    str(exc) + "\n\nAbhilfe: das Archiv von Hand auspacken und "
                    "die gewuenschte Datei unter \"Datei\" waehlen.")
            extension = os.path.splitext(member)[1].lower()
            log("Das ZIP-Archiv enthaelt {0} Dateien. Installer darin: {1}".format(
                len(names), member))

        # Stabiler Dateiname im Repository: die Version steckt in der Datei,
        # nicht im Namen. Dadurch aendert sich source.installer beim naechsten
        # Update nicht.
        #
        # Ausnahme Treiberpaket: die .inf behaelt ihren Namen. Unter ihm fuehrt
        # Windows das Paket im Treiberspeicher, und daran erkennt der Client es
        # wieder.
        installer_name = (os.path.basename(source_value) if is_driver
                          else product_id + "-x64" + extension)
        target = os.path.join(files_dir, installer_name)

        if is_archive:
            try:
                archive.extract(packed, member, target)
            except archive.ArchiveError as exc:
                raise NewProductError(str(exc))
            if source_kind == "url":
                os.remove(packed)
                notes.append(
                    "Der Hersteller liefert ein ZIP-Archiv; installiert wird daraus "
                    + member + ". \"Von URL laden\" packt die Datei bei jedem Laden "
                    "wieder aus - passen einmal mehrere, waehlt [source] urlUnpack.")
            vendor_filename = os.path.basename(member)
        elif is_driver:
            # Ein Treiberpaket ist der ganze Ordner: die .inf nennt ihre
            # Dateien relativ zu sich selbst, und der Katalog daneben ist
            # die Signatur.
            if not os.path.isfile(source_value):
                raise NewProductError("Die Datei gibt es nicht: " + source_value)
            folder = os.path.dirname(os.path.abspath(source_value))
            count, size = driver_folder_extent(folder)
            log("Kopiere das Treiberpaket {0} ({1} Dateien, {2:.1f} MB)".format(
                folder, count, size / 1048576))
            shutil.copytree(folder, files_dir)
            vendor_filename = ""
        elif source_kind == "url":
            os.makedirs(files_dir)
            log("Lade herunter: " + source_value)
            _path, vendor_filename = ofwhttp.download(source_value, target, cfg=cfg, log=log)
        else:
            os.makedirs(files_dir)
            if not os.path.isfile(source_value):
                raise NewProductError("Die Datei gibt es nicht: " + source_value)
            log("Kopiere " + source_value)
            shutil.copy2(source_value, target)
            vendor_filename = os.path.basename(source_value)
        log("Abgelegt als files/" + installer_name)
        # Der Name beim Hersteller, bevor er verlorengeht - probe.py
        # liest daraus einen Versionsvorschlag, falls die Datei selbst
        # keinen brauchbaren Wert hergibt.
        probe_mod.remember_vendor_filename(product_id, vendor_filename, os.path.getsize(target))

        # Vorlaeufige product.toml, damit probe.py sie lesen kann
        provisional = "\n".join([
            "[product]", "id = " + t(product_id),
            "", "[source]",
            "installer = " + t("files/" + installer_name),
            'type = "msi"' if extension == ".msi" else
            'type = "treiberpaket"' if is_driver else 'type = "generic"',
            "",
        ])
        with open(os.path.join(product_dir, "product.toml"), "w",
                  encoding="utf-8", newline="\n") as handle:
            handle.write(provisional)

        log("Analysiere ...")
        data, _path = probe_mod.probe_product(product_id)
        log("  Version : " + (data.get("version") or "nicht ermittelbar"))
        log("  Typ     : " + (data.get("detected_type") or "nicht erkannt"))
        if data.get("product_code"):
            log("  Code    : " + data["product_code"])
        if data.get("features"):
            log("  Features: " + ", ".join(f["name"] for f in data["features"]))
        if not data.get("version_trusted", True):
            notes.append(data.get("version_note", ""))
        if not data.get("detected_type"):
            notes.append("Der Installertyp konnte nicht erkannt werden - "
                            "source.type von Hand setzen.")
        # Ein Archiv statt eines Installers: was drinsteckt und wie es
        # weitergeht, gehoert ins Protokoll und als Hinweis in die Datei.
        if data.get("archive_hint"):
            for line in data["archive_hint"]:
                log("  " + line)
            notes.append(" ".join(line.strip() for line in data["archive_hint"]))

        url = source_value if source_kind == "url" else ""
        with open(os.path.join(product_dir, "product.toml"), "w",
                  encoding="utf-8", newline="\n") as handle:
            handle.write(render_toml(product_id, data, installer_name, url, notes))
    except Exception:
        # Halb angelegte Produkte sind schlimmer als gar keine.
        shutil.rmtree(product_dir, ignore_errors=True)
        raise

    return os.path.join(product_dir, "product.toml")


def open_points(toml_path):
    """Die TODO-Zeilen der erzeugten Datei, fuer die Ausgabe im Panel."""
    match = []
    with open(toml_path, encoding="utf-8") as handle:
        for line in handle:
            if "TODO" in line:
                match.append(line.strip())
    return match


def main(argv):
    if len(argv) < 4 or argv[2] not in ("--url", "--file"):
        sys.stderr.write(__doc__ + "\n")
        return 2
    try:
        path = create(argv[1], "url" if argv[2] == "--url" else "file", argv[3])
    except (NewProductError, ofwhttp.DownloadError, probe_mod.ProbeError) as exc:
        sys.stderr.write("\nFEHLER: " + str(exc) + "\n")
        return 1
    print("")
    print("Angelegt: " + path)
    open_items = open_points(path)
    if open_items:
        print("")
        print("Noch auszufuellen:")
        for line in open_items:
            print("  " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
