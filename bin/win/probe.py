#!/usr/bin/env python3
"""
probe.py - liest unter Windows die Eckdaten aus einer Installerdatei
und schreibt sie nach products/<id>/probe.json.

Warum unter Windows und nicht auf dem Server: hier stehen die nativen
Schnittstellen zur Verfuegung, die Windows auch selbst benutzt -
msi.dll fuer MSI-Datenbanken und version.dll fuer den Versionsblock
einer EXE. Damit braucht der opsi-Server weder msitools noch pefile.

Es wird ausschliesslich die Standardbibliothek verwendet (ctypes),
also kein pywin32 und kein pip install.

Aufruf:
    python bin\\win\\probe.py                 # alle Produkte
    python bin\\win\\probe.py 7zip keepassxc  # nur diese
"""

import ctypes
import ctypes.wintypes as wt
import datetime
import json
import os
import re
import sys
import tomllib
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import inno  # noqa: E402
import review  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ERROR_NO_MORE_ITEMS = 259
ERROR_MORE_DATA = 234


class ProbeError(Exception):
    pass


# =====================================================================
# MSI-Datenbank ueber msi.dll
# =====================================================================

def _msi():
    if sys.platform != "win32":
        raise ProbeError("MSI-Dateien koennen nur unter Windows gelesen werden.")
    lib = ctypes.WinDLL("msi.dll")
    lib.MsiOpenDatabaseW.argtypes = [wt.LPCWSTR, ctypes.c_void_p,
                                     ctypes.POINTER(ctypes.c_uint32)]
    lib.MsiDatabaseOpenViewW.argtypes = [ctypes.c_uint32, wt.LPCWSTR,
                                         ctypes.POINTER(ctypes.c_uint32)]
    lib.MsiViewExecute.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    lib.MsiViewFetch.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    lib.MsiRecordGetStringW.argtypes = [ctypes.c_uint32, ctypes.c_uint32,
                                        wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    lib.MsiCloseHandle.argtypes = [ctypes.c_uint32]
    return lib


def _record_string(lib, record, field):
    size = wt.DWORD(0)
    buf = ctypes.create_unicode_buffer(1)
    rc = lib.MsiRecordGetStringW(record, field, buf, ctypes.byref(size))
    if rc == ERROR_MORE_DATA:
        size.value += 1
        buf = ctypes.create_unicode_buffer(size.value)
        rc = lib.MsiRecordGetStringW(record, field, buf, ctypes.byref(size))
    if rc != 0:
        return ""
    return buf.value


def msi_query(path, query, fields):
    """Fuehrt eine SQL-Abfrage gegen die MSI aus und liefert Tupel."""
    lib = _msi()
    db = ctypes.c_uint32(0)
    rc = lib.MsiOpenDatabaseW(path, ctypes.c_void_p(0), ctypes.byref(db))
    if rc != 0:
        raise ProbeError(
            "Die MSI-Datei konnte nicht geoeffnet werden (Fehler {0}): {1}".format(rc, path)
        )
    rows = []
    view = ctypes.c_uint32(0)
    try:
        rc = lib.MsiDatabaseOpenViewW(db, query, ctypes.byref(view))
        if rc != 0:
            raise ProbeError("MSI-Abfrage fehlgeschlagen (Fehler {0}): {1}".format(rc, query))
        if lib.MsiViewExecute(view, 0) != 0:
            raise ProbeError("MSI-Abfrage konnte nicht ausgefuehrt werden: " + query)
        while True:
            rec = ctypes.c_uint32(0)
            rc = lib.MsiViewFetch(view, ctypes.byref(rec))
            if rc == ERROR_NO_MORE_ITEMS:
                break
            if rc != 0:
                raise ProbeError("Fehler beim Lesen der MSI-Tabelle (Code {0}).".format(rc))
            rows.append(tuple(_record_string(lib, rec, i) for i in range(1, fields + 1)))
            lib.MsiCloseHandle(rec)
    finally:
        if view:
            lib.MsiCloseHandle(view)
        lib.MsiCloseHandle(db)
    return rows


def probe_msi(path):
    props = dict(msi_query(path, "SELECT `Property`,`Value` FROM `Property`", 2))
    result = {
        "version": props.get("ProductVersion", ""),
        "version_source": "MSI ProductVersion",
        "product_code": props.get("ProductCode", ""),
        "product_name": props.get("ProductName", ""),
        # Windows traegt als DisplayName in die Uninstall-Registry
        # ARPDISPLAYNAME ein - fehlt die Eigenschaft, gilt ProductName.
        # Genau diese Regel braucht newproduct.py, um detect.displayName
        # vorzubelegen.
        "arp_display_name": props.get("ARPDISPLAYNAME", ""),
        "upgrade_code": props.get("UpgradeCode", ""),
        "manufacturer": props.get("Manufacturer", ""),
        "detected_type": "msi",
        "features": [],
        # Die ProductVersion einer MSI ist die Version des Produkts,
        # nicht die eines Verpackungswerkzeugs - hier gibt es die
        # Verwechslungsgefahr der EXE-Rahmen nicht.
        "version_trusted": True,
        "version_note": "",
    }
    # Die Feature-Tabelle ist optional - manche MSI haben nur ein Feature.
    try:
        rows = msi_query(path, "SELECT `Feature`,`Title`,`Level` FROM `Feature`", 3)
        for name, title, level in rows:
            if name:
                result["features"].append(
                    {"name": name, "title": title or name, "level": level or ""}
                )
    except ProbeError:
        pass
    result["msi_wrapper"] = msi_is_wrapper(path)
    return result


# Custom-Action-Typen, die eine EXE starten (die unteren 6 Bits des Typs):
# 2 = aus der Binary-Tabelle, 18 = installierte Datei, 34 = Pfad in einem
# Verzeichnis, 50 = Pfad aus einer Eigenschaft.
EXE_ACTIONS = (2, 18, 34, 50)


def msi_is_wrapper(path):
    """
    True, wenn die MSI nur eine Huelle um einen eingebetteten Installer ist:
    sie installiert selbst keine einzige Datei (leere File-Tabelle) und
    startet stattdessen eine EXE.

    So sind etwa die MSI-Pakete von Firefox, Chrome und Edge gebaut. Den
    Eintrag in der Programmliste - Name und Version - schreibt dann der
    innere Installer, nicht die MSI. ProductName der MSI sagt ueber das
    Erkennungsmuster deshalb nichts aus: bei Firefox ESR heisst die MSI
    "Mozilla Firefox 140.16.0esr x64 de", der Eintrag "Mozilla Firefox ESR
    (x64 de)".

    Gewoehnliche MSI-Pakete haben Dateien, auch wenn sie nebenbei eine EXE
    aufrufen (etwa um ein Log anzuzeigen).
    """
    try:
        if msi_query(path, "SELECT `File` FROM `File`", 1):
            return False
    except ProbeError:
        pass   # keine File-Tabelle: ebenfalls keine Dateien
    try:
        actions = msi_query(path, "SELECT `Action`,`Type` FROM `CustomAction`", 2)
    except ProbeError:
        return False
    for _name, installer_type in actions:
        try:
            if (int(installer_type) & 0x3F) in EXE_ACTIONS:
                return True
        except (TypeError, ValueError):
            continue
    return False


# =====================================================================
# Versionsblock einer EXE ueber version.dll
# =====================================================================

# Eine Versionsangabe innerhalb eines laengeren Textes: Ziffern mit
# mindestens einem Punkt. "11.0.2772" ja, "11." nein, "2019" nein.
VERSION_IN_TEXT = re.compile(r"\d+(?:\.\d+)+")


def clean_version(raw):
    """
    Holt aus einem Versionsfeld die eigentliche Versionsangabe.

    Wohlgeformte Angaben bleiben unangetastet: alles ohne Leerzeichen,
    das mit einer Ziffer beginnt, wird unveraendert uebernommen - also
    auch "140.14.0", "18.05" oder "115.0.1esr".

    Nur wenn Text darin steht, wird herausgeloest. Anlass war
    "Usb Network Gate 11.0.2772                        " - Produktname,
    Version und Auffuellzeichen in einem Feld. Ohne Bereinigung landet
    der ganze Satz als Produktversion im opsi-Paket.

    Rueckgabe: (version, hinweis). Der Hinweis ist leer, wenn nichts zu
    tun war.
    """
    text = (raw or "").strip()
    if not text:
        return "", ""
    # Build-Metadaten nach Semantic Versioning: "1.3.315+420b08b2a9". Der
    # Anhang zaehlt fuer den Versionsvergleich nicht und wuerde beim Bauen
    # zu ".420b08b2a9" - dieselbe Regel wie generate.sanitize_version().
    if "+" in text and text[0].isdigit() and " " not in text.split("+", 1)[0]:
        core = text.split("+", 1)[0]
        return core, ("Build-Metadaten entfernt: aus {0!r} wird {1!r}. Der Teil nach "
                      "dem '+' zaehlt fuer den Versionsvergleich nicht.".format(text, core))
    if " " not in text and "\t" not in text and text[0].isdigit():
        return text, ""
    match = VERSION_IN_TEXT.search(text)
    if match:
        return match.group(0), (
            "Die Versionsangabe wurde aus einem laengeren Text herausgeloest: "
            + repr(text.strip())
        )
    return "", ""


# =====================================================================
# Versionsangabe im Namen, unter dem der Hersteller die Datei ausliefert
# =====================================================================
#
# Im Repository heisst die Datei ueber alle Versionen gleich - darauf
# beruht die ganze Werkzeugkette. Der Name beim Hersteller traegt die
# Version dagegen fast immer, und wenn die Datei selbst keine brauchbare
# Angabe hergibt, ist er das Einzige, was noch da ist. Was hier
# herauskommt, ist ein VORSCHLAG und wird nie stillschweigend zur
# Paketversion: bei einem falsch benannten Installer wuerde das Produkt
# einmal installiert und danach fuer immer als "bereits neuer
# installiert" uebersprungen.

# Eine Versionsangabe in einem Dateinamen: Ziffern mit mindestens einem
# Punkt, und davor weder Buchstabe noch Ziffer. Das Letzte ist der Kern -
# ohne diese Bedingung liest sich "windows11.0-kb5121003-x64.msu" als
# Version 11.0, und "7z2603-x64.msi" ist richtigerweise gar keine.
IN_NAMES = re.compile(r"(?<![A-Za-z0-9])(\d{1,4}(?:\.\d{1,5}){1,3})(?![0-9])")

# Ein Pfadsegment zaehlt nur, wenn es NICHTS als eine Version ist. Ein
# gesuchtes Muster darin faende in "v2.55.0.windows.5" die Version
# "55.0"; als Ganzes gelesen faellt das Segment durch.
ONLY_VERSION = re.compile(r"^v?(\d{1,4}(?:\.\d{1,5}){1,3})$")

INSTALLER_EXTENSIONS = (".msi", ".exe", ".msu")


def version_from_file_name(name):
    """
    Die Versionsangabe aus einem Dateinamen, "" wenn keine darin steht.

    "python-3.14.7-amd64.exe" -> "3.14.7"
    "vc_redist.x64.exe"       -> ""
    """
    if not name:
        return ""
    core, extension = os.path.splitext(name)
    # Nur eine bekannte Endung abschneiden. Sonst wuerde aus dem
    # Pfadsegment "26.03" der Rest "26" - splitext sieht darin eine
    # Endung ".03".
    if extension.lower() not in INSTALLER_EXTENSIONS:
        core = name
    match = IN_NAMES.search(core)
    return match.group(1) if match else ""


def version_from_url(url):
    """
    Dasselbe fuer eine Downloadadresse, mit Begruendung.

    Zuerst der Dateiname, denn er gehoert zur Datei. Erst danach die
    Pfadsegmente: bei TortoiseGit liegt die 2.19.1.0 unter /tgit/2.19.0.0/,
    das Verzeichnis ist also nicht massgeblich.

    Rueckgabe: (version, quelle). Die Quelle ist Klartext fuer die
    Anzeige, etwa "Dateiname python-3.14.7-amd64.exe".
    """
    if not url:
        return "", ""
    path = urllib.parse.urlparse(url).path
    name = os.path.basename(path)
    if os.path.splitext(name)[1].lower() in INSTALLER_EXTENSIONS:
        version = version_from_file_name(name)
        if version:
            return version, "Dateiname " + name
    for segment in reversed(path.split("/")[:-1]):
        match = ONLY_VERSION.match(segment)
        if match:
            return match.group(1), "Pfad /" + segment + "/"
    return "", ""


def kept_vendor_filename(old, size):
    """
    Der gemerkte Quellname, sofern er noch zu der Datei gehoert, die
    gerade vorliegt.

    Geprueft wird ueber die Groesse. Legt jemand von Hand eine neue
    Fassung ab, ohne sie zu laden, passt sie nicht mehr - und der Name
    der VORIGEN Fassung darf dann keine Version mehr vorschlagen. Genau
    das waere der gefaehrliche Fall: eine alte Versionsnummer, die
    glaubwuerdig aussieht.
    """
    if old.get("vendor_filename") and old.get("vendor_filename_size") == size:
        return old["vendor_filename"]
    return ""


def version_suggestion(vendor_filename, url):
    """
    (version, quelle) - erst der Name, unter dem die Datei geliefert
    wurde, dann die Adresse aus der product.toml.

    Der Quellname gehoert zu genau dieser Datei; die Adresse sagt nur,
    wo die Datei herkommen soll, und kann veraltet oder verwechselt sein.
    """
    if vendor_filename:
        version = version_from_file_name(vendor_filename)
        if version:
            return version, "Dateiname " + vendor_filename
    return version_from_url(url)


def probe_path(product_id):
    return os.path.join(ROOT, "products", product_id, "probe.json")


def read_probe(product_id):
    """Die bisherige probe.json, oder {} wenn es noch keine gibt."""
    try:
        with open(probe_path(product_id), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_probe(product_id, data):
    with open(probe_path(product_id), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False, sort_keys=True)
        handle.write("\n")
    return probe_path(product_id)


def remember_vendor_filename(product_id, name, size):
    """
    Haelt fest, wie die gerade beschaffte Datei beim Hersteller heisst.

    Aufgerufen von fetch.py und newproduct.py, gleich nachdem die Datei
    liegt. Danach heisst sie im Repository anders, und ohne diesen
    Eintrag waere der Name - und damit die Version darin - verloren.

    Die Groesse steht daneben, damit sich der Eintrag spaeter pruefen
    laesst: legt jemand von Hand eine andere Datei ab, passt sie nicht
    mehr, und der Name der VORIGEN Fassung darf dann keine Version mehr
    vorschlagen.
    """
    if not name:
        return
    data = read_probe(product_id)
    data["vendor_filename"] = name
    data["vendor_filename_size"] = size
    write_probe(product_id, data)


def probe_exe_version(path):
    if sys.platform != "win32":
        raise ProbeError("Der Versionsblock kann nur unter Windows gelesen werden.")
    ver = ctypes.WinDLL("version.dll")
    ver.GetFileVersionInfoSizeW.argtypes = [wt.LPCWSTR, ctypes.POINTER(wt.DWORD)]
    ver.GetFileVersionInfoSizeW.restype = wt.DWORD
    ver.GetFileVersionInfoW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p]
    ver.VerQueryValueW.argtypes = [ctypes.c_void_p, wt.LPCWSTR,
                                   ctypes.POINTER(ctypes.c_void_p),
                                   ctypes.POINTER(ctypes.c_uint)]

    dummy = wt.DWORD(0)
    size = ver.GetFileVersionInfoSizeW(path, ctypes.byref(dummy))
    if not size:
        return {"version": "", "version_source": "", "product_name": ""}

    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(path, 0, size, buf):
        return {"version": "", "version_source": "", "product_name": ""}

    def query(sub):
        ptr = ctypes.c_void_p()
        length = ctypes.c_uint()
        if not ver.VerQueryValueW(buf, sub, ctypes.byref(ptr), ctypes.byref(length)):
            return None
        return ptr, length

    # Sprach-/Codepage-Kennung ermitteln
    langs = []
    got = query("\\VarFileInfo\\Translation")
    if got:
        ptr, length = got
        count = length.value // 4
        raw = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint16 * (count * 2))).contents
        for i in range(count):
            langs.append("{0:04x}{1:04x}".format(raw[i * 2], raw[i * 2 + 1]))
    langs.append("040904b0")  # US-Englisch/Unicode als haeufiger Rueckfall
    langs.append("040904e4")

    def string_value(name):
        for long in langs:
            got = query("\\StringFileInfo\\{0}\\{1}".format(long, name))
            if got:
                ptr, _length = got
                # Die von VerQueryValue gemeldete Laenge ist nicht
                # verlaesslich - manche Dateien geben Bytes statt Zeichen
                # zurueck, dann liest man in die naechste Struktur hinein.
                # Die Werte sind immer nullterminiert, also bis dahin lesen.
                text = ctypes.wstring_at(ptr).strip()
                if text:
                    return text
        return ""

    product_version = string_value("ProductVersion")
    file_version = string_value("FileVersion")
    product_name = string_value("ProductName")
    internal_name = string_value("InternalName")
    original_name = string_value("OriginalFilename")

    # Manche Hersteller schreiben den Produktnamen mit in die
    # Versionsfelder, etwa "Usb Network Gate 11.0.2772". Daraus muss die
    # eigentliche Versionsangabe herausgeloest werden - sonst landet der
    # ganze Satz als Produktversion im opsi-Paket.
    version, source, version_note = "", "", ""
    for candidate, field_name in ((product_version, "ProductVersion"),
                               (file_version, "FileVersion")):
        value, clean_note = clean_version(candidate)
        if value:
            version, source, version_note = value, field_name, clean_note
            break

    # Rueckfall auf die feste Versionsstruktur
    if not version:
        got = query("\\")
        if got:
            ptr, _ = got
            fixed = ctypes.cast(ptr, ctypes.POINTER(wt.DWORD * 13)).contents
            ms, ls = fixed[2], fixed[3]
            version = "{0}.{1}.{2}.{3}".format(
                ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF
            )
            source = "VS_FIXEDFILEINFO"

    # Ist die EXE nur ein selbstentpackender Rahmen um den eigentlichen
    # Installer, gehoert die Versionsangabe dem Rahmen und nicht dem
    # Programm. Beispiel Firefox: InternalName = 7zS.sfx, ProductVersion
    # = 18.05 - das ist die Version des 7-Zip-SFX, nicht die von Firefox.
    # Diese Verwechslung waere besonders heimtueckisch, weil eine falsche
    # Paketversion dazu fuehrt, dass spaetere Updates nie ausgerollt
    # werden. Deshalb wird sie hier erkannt und gemeldet.
    wrapper_hints = (internal_name + " " + original_name).lower()
    trusted = True
    note = version_note
    for marker in ("sfx", "7zs", "self-extract", "setup.stub"):
        if marker in wrapper_hints:
            trusted = False
            note = ("Die Datei ist ein selbstentpackender Rahmen "
                    "(InternalName '{0}'). Die gelesene Version {1} gehoert dem "
                    "Rahmen, nicht dem Programm.".format(
                        internal_name or original_name, version or "?"))
            break
    if not version:
        trusted = False
        note = "Die Datei enthaelt keine lesbare Versionsangabe."

    return {
        "version": version,
        "version_source": source,
        "product_name": product_name,
        "internal_name": internal_name,
        "original_filename": original_name,
        "version_trusted": trusted,
        "version_note": note,
    }


# =====================================================================
# Installertyp anhand von Signaturen im Binary
# =====================================================================

MARKERS = (
    (b"Inno Setup", "inno"),
    (b"JR.Inno.Setup", "inno"),
    (b"Nullsoft Install System", "nsis"),
    (b"NullsoftInst", "nsis"),
    (b"InstallShield", "installshield"),
    # Muss VOR der Auswertung von "installshield" gewinnen: ein
    # PackageForTheWeb-Paket enthaelt beide Zeichenketten, braucht aber
    # andere Schalter (/a statt /v). Siehe die Vorrangliste in
    # detect_type().
    (b"PackageForTheWeb", "installshield-pftw"),
    (b"Advanced Installer", "advancedmsi"),
    # Dell-Firmware. Zwei Familien mit denselben Schaltern und Exitcodes:
    # die aeltere traegt "Dell Update Package" im Binary, die neuere
    # (InternalName DFU.exe) "Dell Firmware Update". Gemessen am
    # System-BIOS fuer Latitude 5401/5501, wo beide Zeichenketten in
    # ASCII und in UTF-16 vorkommen.
    (b"Dell Update Package", "delldup"),
    (b"Dell Firmware Update", "delldup"),
    (b".wixburn", "generic"),
)


def _marker_variants():
    """
    Jeder Marker in beiden Kodierungen, in denen er in einer EXE stehen
    kann: als ASCII und als UTF-16LE.

    Das ist kein Feinschliff, sondern behebt ein stilles Versagen. In
    einer Windows-Binaerdatei liegen Zeichenketten aus Ressourcen und
    Manifesten fast immer in UTF-16 - jedes zweite Byte ist dann ein
    Nullbyte, und eine Suche nach reinem ASCII findet nichts. Gemessen
    am Installer von Brother P-touch Editor 6: "InstallShield" kommt
    dort genau einmal vor, und zwar in UTF-16. Der Typ blieb deshalb
    unerkannt, obwohl er in dieser Liste steht.
    """
    variants = []
    for marker, kind in MARKERS:
        variants.append((marker, kind))
        variants.append((marker.decode("latin1").encode("utf-16-le"), kind))
    return tuple(variants)


MARKER_VARIANTS = _marker_variants()

# Ueberlappung zwischen zwei gelesenen Bloecken, damit ein Marker auf der
# Blockgrenze nicht verlorengeht. Aus der laengsten Variante abgeleitet
# statt fest gesetzt: die UTF-16-Formen sind doppelt so lang wie die
# ASCII-Formen, und ein zu kleiner Wert faellt nur bei bestimmten
# Dateigroessen auf - also so gut wie nie.
MARKER_OVERLAP = max(len(m) for m, _ in MARKER_VARIANTS) - 1


def probe_msu(path):
    """
    Ein Windows-Update-Paket traegt keine Versionsressource wie eine EXE
    und keine Property-Tabelle wie eine MSI. Was sich aus der Datei
    gewinnen laesst, ist die KB-Nummer aus dem Dateinamen - und das ist
    nur eine Kennung, keine Version.

    Deshalb bleibt version leer und version_trusted False: die Version
    muss in product.toml stehen. Beim Typ "msu" ist sie das
    Erscheinungsdatum des Updates, denn das ist die einzige Angabe, die
    sich zwischen zwei Ausgaben verlaesslich vergleichen laesst.
    """
    match = re.search(r"kb(\d{6,8})", os.path.basename(path), re.IGNORECASE)
    kb = ("KB" + match.group(1)) if match else ""
    return {
        "version": "",
        "version_trusted": False,
        "version_note": (
            "Ein Windows-Update-Paket enthaelt keine auslesbare Version. "
            "Erwartet wird das Erscheinungsdatum in [source] version, "
            "z. B. version = \"2026.06.09\"."
        ),
        "product_name": kb or "Windows-Update",
        "kb": kb,
        "product_code": "",
        "features": [],
        "detected_type": "msu",
    }


# =====================================================================
# Treiberpaket: die .inf-Datei
# =====================================================================
#
# Eine INF ist eine INI-Datei mit zwei Eigenheiten: Werte duerfen auf
# %Name% verweisen, das im Abschnitt [Strings] steht, und kodiert ist sie
# entweder als UTF-16 mit BOM oder in der ANSI-Codepage. Gebraucht wird
# hier nur der Abschnitt [Version] - er sagt, was das Paket ist und in
# welcher Fassung.

def _inf_text(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    if raw[:3] == b"\xef\xbb\xbf":
        return raw[3:].decode("utf-8", "replace")
    return raw.decode("cp1252", "replace")


def _inf_sections(text):
    """{abschnitt (klein): [(schluessel, wert) ...]} - Kommentare entfernt."""
    sections = {}
    current = None
    for line in text.splitlines():
        # Ein Semikolon beginnt einen Kommentar, ausser in Anfuehrungszeichen.
        cut, quoted = [], False
        for char in line:
            if char == '"':
                quoted = not quoted
            if char == ";" and not quoted:
                break
            cut.append(char)
        line = "".join(cut).strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1].strip().lower(), [])
            continue
        if current is None:
            continue
        key, separator, value = line.partition("=")
        if separator:
            current.append((key.strip().strip('"'), value.strip()))
        else:
            current.append(("", line))
    return sections


def parse_inf(raw):
    """
    Die Eckdaten eines Treiberpakets aus dem Inhalt seiner .inf-Datei.

    DriverVer=08/29/2011,1.03.00.00 nennt Datum und Version. Die Version
    wird ohne fuehrende Nullen geschrieben ("1.3.0.0"): so meldet Windows
    sie spaeter aus dem Treiberspeicher, und der Vergleich am Client
    stimmt nur, wenn beide Seiten dieselbe Schreibweise haben.

    Ohne Versionsnummer in DriverVer - es gibt INF-Dateien, die nur ein
    Datum nennen - bleibt version leer und nicht vertrauenswuerdig; dann
    gehoert sie nach [source] version.
    """
    sections = _inf_sections(_inf_text(raw))
    strings = {key.lower(): value.strip().strip('"')
               for key, value in sections.get("strings", []) if key}

    def resolve(value):
        value = value.strip().strip('"')
        return re.sub(r"%([^%]+)%",
                      lambda m: strings.get(m.group(1).lower(), m.group(0)), value)

    version_section = {key.lower(): resolve(value)
                       for key, value in sections.get("version", []) if key}
    date, _, number = version_section.get("driverver", "").partition(",")
    date, number = date.strip(), number.strip()

    version = ""
    if re.fullmatch(r"\d+(\.\d+){1,3}", number):
        version = ".".join(str(int(part)) for part in number.split("."))
    day = ""
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", date)
    if match:
        day = "{2}-{0:0>2}-{1:0>2}".format(*match.groups())

    # Fuer welche Geraete das Paket gedacht ist: [Manufacturer] nennt die
    # Abschnitte mit den Modellen, je Architektur einen ("PRINTERS",
    # "PRINTERS.NTamd64"); dort steht je Zeile Beschreibung=Abschnitt,ID,ID.
    hardware_ids, models = [], []
    for _name, value in sections.get("manufacturer", []):
        parts = [part.strip() for part in resolve(value).split(",")]
        for name in [parts[0]] + [parts[0] + "." + suffix for suffix in parts[1:]]:
            for description, entry in sections.get(name.lower(), []):
                if not description:
                    continue
                description = resolve(description)
                if description not in models:
                    models.append(description)
                for hardware_id in entry.split(",")[1:]:
                    hardware_id = resolve(hardware_id)
                    if hardware_id and hardware_id not in hardware_ids:
                        hardware_ids.append(hardware_id)

    name = version_section.get("driverpackagedisplayname", "") or (models[0] if models else "")
    if version:
        note = "Treiberpaket vom {0}, Version {1} aus DriverVer.".format(day or date, number)
    else:
        note = ("Die .inf nennt unter DriverVer keine Versionsnummer"
                + (" (nur das Datum {0})".format(day or date) if date else "")
                + ". Bitte in [source] version eintragen.")
    return {
        "version": version,
        "version_source": "INF DriverVer" if version else "",
        "version_trusted": bool(version),
        "version_note": note,
        "product_name": name,
        "manufacturer": version_section.get("provider", ""),
        "product_code": "",
        "features": [],
        "detected_type": "treiberpaket",
        "driver_class": version_section.get("class", ""),
        "driver_date": day,
        "driver_catalog": version_section.get("catalogfile", ""),
        "driver_models": models[:10],
        "driver_hardware_ids": hardware_ids[:10],
    }


def probe_inf(path):
    """
    Ein Treiberpaket: die .inf samt dem, was um sie herum liegen muss.

    Der Katalog (.cat) ist die Signatur des Pakets. Fehlt er, nimmt Windows
    den Treiber nicht still an - das soll hier auffallen und nicht erst am
    Client als Exitcode von pnputil. Ob die Signatur gilt, prueft Windows
    selbst; hier wird nur nachgesehen, ob die Datei da ist.
    """
    try:
        with open(path, "rb") as handle:
            data = parse_inf(handle.read())
    except OSError as exc:
        raise ProbeError("Die .inf-Datei konnte nicht gelesen werden: " + str(exc))
    folder = os.path.dirname(path)
    catalog = data["driver_catalog"]
    present = {name.lower() for name in os.listdir(folder)}
    data["driver_catalog_present"] = bool(catalog) and catalog.lower() in present
    # Die Groesse des ganzen Ordners - das ist das Paket, nicht die paar
    # Kilobyte der .inf.
    total = 0
    for base, _folders, names in os.walk(folder):
        for name in names:
            total += os.path.getsize(os.path.join(base, name))
    data["package_size"] = total
    return data


# =====================================================================
# Archiv statt Installer
# =====================================================================

def archive_contents(path):
    """
    Was in einer Datei steckt, die in Wahrheit ein ZIP-Archiv ist - auch
    mit vorangestelltem Entpacker. None, wenn sie keines ist.

    Hersteller liefern Treiber gern so aus: eine EXE, die sich als "WinZip
    Self-Extractor" meldet und nur auspackt. Still installieren laesst
    sich das nicht, und als Installertyp ist es nicht zu erkennen - es
    ist ja keiner. Was drinsteckt, entscheidet, wie es weitergeht: eine
    .inf ist ein Treiberpaket, eine .msi ein gewoehnlicher Installer.

    Fuer jede .inf stehen Klasse und Version gleich dabei, gelesen aus dem
    Archiv, ohne es auszupacken.
    """
    import zipfile
    try:
        if not zipfile.is_zipfile(path):
            return None
        with zipfile.ZipFile(path) as archive:
            names = [info.filename for info in archive.infolist()
                     if not info.filename.endswith("/")]
            found = {"entries": len(names), "inf": [], "msi": [], "exe": []}
            for name in names:
                lower = name.lower()
                if lower.endswith(".inf") and len(found["inf"]) < 10:
                    entry = {"path": name, "class": "", "version": ""}
                    try:
                        inner = parse_inf(archive.read(name))
                        entry["class"] = inner["driver_class"]
                        entry["version"] = inner["version"]
                    except Exception:  # noqa: BLE001 - die Liste ist ein Hinweis
                        pass
                    # Nur Treiberpakete: eine INF ohne [Version]-Klasse ist
                    # eine Steuerdatei irgendeines Setups (autorun.inf).
                    if entry["class"]:
                        found["inf"].append(entry)
                elif lower.endswith(".msi") and len(found["msi"]) < 10:
                    found["msi"].append(name)
                elif lower.endswith(".exe") and len(found["exe"]) < 10:
                    found["exe"].append(name)
            return found
    except (OSError, zipfile.BadZipFile):
        return None


def archive_hint(archive):
    """
    Der Befund zu einem Archiv als Zeilen - fuer die Konsole und fuer das
    Bestaetigungsfenster. Leer, wenn es kein Archiv ist.

    Sagt, was drinsteckt, und was damit zu tun ist. Geraten wird nicht:
    bei mehreren Kandidaten stehen alle da.
    """
    if not archive:
        return []
    lines = ["Die Datei ist kein Installer, sondern ein ZIP-Archiv mit Entpacker "
             "({0} Dateien). Still installieren laesst sie sich so nicht.".format(
                 archive["entries"])]
    if archive["inf"]:
        lines.append("Darin steckt ein Treiberpaket:")
        for entry in archive["inf"]:
            lines.append("    {0}  (Klasse {1}{2})".format(
                entry["path"], entry["class"],
                ", Version " + entry["version"] if entry["version"] else ""))
        lines.append("Weiter so: das Archiv auspacken und den Ordner mit der .inf "
                     "samt Inhalt nach files/ legen. Dann [source] installer auf die "
                     ".inf setzen und type = \"treiberpaket\" - das spielt den "
                     "Treiber ueber pnputil ein, ohne das Setup des Herstellers.")
    elif archive["msi"]:
        lines.append("Darin steckt eine MSI: " + ", ".join(archive["msi"]))
        lines.append("Weiter so: auspacken, die .msi nach files/ legen und "
                     "[source] installer darauf setzen. Aus einem blanken "
                     "ZIP-Archiv holt \"Von URL laden\" die .msi von selbst, sobald "
                     "installer auf .msi endet.")
    elif archive["exe"]:
        lines.append("Darin: " + ", ".join(archive["exe"]))
        lines.append("Weiter so: auspacken und das eigentliche Setup analysieren.")
    return lines


def probe_inno(path):
    """
    Komponenten, Aufgaben und Setup-Typen eines Inno-Setups, siehe inno.py.

    Scheitert das Lesen, ist das kein Fehler der Analyse: die Installation
    funktioniert auch ohne diese Angaben, nur laesst sich im Fenster dann
    nichts auswaehlen. Der Grund steht in inno_note.
    """
    try:
        data = inno.read_file(path)
    except (inno.InnoError, OSError) as exc:
        return {"features": [], "tasks": [], "setup_types": [],
                "inno_note": "Komponenten und Aufgaben liessen sich nicht lesen: "
                             + str(exc)}
    data["inno_note"] = ""
    return data


def detect_type(path):
    """
    Liefert den vermuteten Installertyp oder "" wenn nichts passt.
    Nur ein Hinweis - die Wahrheit steht in product.toml. Der Sinn ist,
    einen Wechsel des Installertyps beim Aktualisieren zu bemerken.
    """
    if path.lower().endswith(".msi"):
        return "msi"
    # Windows-Update-Paket. Der Inhalt wird nicht durchsucht: eine .msu
    # ist ein CAB-Archiv und kann mehrere Gigabyte gross sein - das
    # byteweise nach Herstellersignaturen abzusuchen kostete Minuten und
    # brachte nichts, denn die Endung ist hier bereits eindeutig.
    if path.lower().endswith(".msu"):
        return "msu"
    # Treiberpaket: auch hier sagt die Endung alles, und der Inhalt ist
    # Text - Herstellersignaturen stehen darin nicht.
    if path.lower().endswith(".inf"):
        return "treiberpaket"
    hits = {}
    chunk_size = 1 << 20
    tail = b""
    try:
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(chunk_size)
                if not chunk:
                    break
                window = tail + chunk
                for marker, kind in MARKER_VARIANTS:
                    if marker in window:
                        hits[kind] = hits.get(kind, 0) + 1
                tail = chunk[-MARKER_OVERLAP:]
    except OSError as exc:
        raise ProbeError("Die Datei konnte nicht gelesen werden: " + str(exc))
    if not hits:
        return ""
    # Der spezifischere Treffer gewinnt. Zwei Gruende dafuer:
    #   * Ein PackageForTheWeb-Paket enthaelt IMMER auch "InstallShield" -
    #     es umschliesst ja eine. Der Aufruf unterscheidet sich aber,
    #     also muss die Huelle vor dem Inhalt kommen.
    #   * InstallShield-Pakete enthalten haeufig NSIS-Fragmente.
    for kind in ("delldup", "installshield-pftw", "installshield", "advancedmsi",
                 "inno", "nsis"):
        if kind in hits:
            return kind
    return sorted(hits, key=hits.get, reverse=True)[0]


# =====================================================================
# Ablauf je Produkt
# =====================================================================

def probe_product(product_id):
    product_dir = os.path.join(ROOT, "products", product_id)
    toml_path = os.path.join(product_dir, "product.toml")
    if not os.path.isfile(toml_path):
        raise ProbeError("Keine product.toml unter " + product_dir)

    try:
        with open(toml_path, "rb") as handle:
            cfg = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ProbeError(
            "product.toml ist syntaktisch fehlerhaft:" + os.linesep
            + "    " + str(exc) + os.linesep
            + "Haeufigste Ursache: ein einzelner Backslash in einem Pfad. In TOML "
            "muss in einem normalen String jeder Backslash doppelt geschrieben "
            "werden, also %ProgramFiles64Dir%" + "\\" * 2 + "Programm."
        )

    source = cfg.get("source", {})
    errors = review.configuration_errors(cfg)
    if errors:
        raise ProbeError("\n".join(errors))
    rel = source.get("installer")
    if not rel:
        raise ProbeError("In product.toml fehlt [source] installer.")

    path = os.path.join(product_dir, rel.replace("/", os.sep))
    if not os.path.isfile(path):
        raise ProbeError(
            "Die Installerdatei fehlt:\n    {0}\n"
            "Datei herunterladen und dort ablegen (bin\\win\\fetch.py kann das "
            "uebernehmen, wenn [source] url gesetzt ist).".format(path)
        )

    declared = source.get("type", "")
    detected = detect_type(path)

    if path.lower().endswith(".msi"):
        data = probe_msi(path)
    elif path.lower().endswith(".msu"):
        data = probe_msu(path)
    elif path.lower().endswith(".inf"):
        data = probe_inf(path)
    else:
        data = probe_exe_version(path)
        data["product_code"] = ""
        data["features"] = []
        data["detected_type"] = detected
        # Kein Installer, sondern ein Archiv mit Entpacker? Dann steht in
        # der Datei selbst nichts Brauchbares - aber was drinsteckt, sagt,
        # wie es weitergeht. Nur wenn sich kein Typ erkennen liess: ein
        # Inno- oder NSIS-Setup ist kein Archiv in diesem Sinn.
        if not detected:
            archive = archive_contents(path)
            if archive:
                data["archive"] = archive
                # Gleich als Klartext daneben: review.py zeigt ihn im
                # Bestaetigungsfenster, ohne dieses Modul zu kennen.
                data["archive_hint"] = archive_hint(archive)
        # Auch dann, wenn nur product.toml "inno" sagt: die Typerkennung
        # ist ein Hinweis, und die Auswahlmoeglichkeiten muessen bei jedem
        # Inno-Setup gelesen werden - beim Anlegen wie bei jeder neuen
        # Version, die andere oder weitere anbieten kann.
        if detected == "inno" or declared == "inno":
            data.update(probe_inno(path))

    data["detected_type"] = data.get("detected_type") or detected
    data["installer"] = os.path.basename(path)
    data["size"] = os.path.getsize(path)
    data["declared_type"] = declared
    data["version_override"] = source.get("version", "")
    # Was der Hersteller in den Namen seiner Datei geschrieben hat - nur
    # ein Vorschlag, siehe den Abschnitt weiter oben. Der Quellname
    # ueberlebt das Neuschreiben hier, solange die Groesse dazu passt.
    vendor_filename = kept_vendor_filename(read_probe(product_id), data["size"])
    if vendor_filename:
        data["vendor_filename"] = vendor_filename
        data["vendor_filename_size"] = data["size"]
    # Wird die Adresse ermittelt (urlRegex), gilt [source] url nicht mehr:
    # sie nennt dann die Version, mit der die Regel einmal eingerichtet
    # wurde. Als Vorschlag waere das genau der gefaehrliche Fall - eine
    # alte Nummer, die glaubwuerdig aussieht.
    fixed_url = ("" if str(source.get("urlRegex") or "").strip()
                 or "{version}" in str(source.get("url") or "")
                 else source.get("url", ""))
    data["version_from_name"], data["version_from_name_source"] = version_suggestion(
        vendor_filename, fixed_url)
    data["probed_at"] = datetime.datetime.now().replace(microsecond=0).isoformat()

    return data, write_probe(product_id, data)


def version_message(data):
    if data.get("detected_type") == "msu":
        date = data.get("version_override", "")
        if not date:
            return "WARNUNG: MSU-Paketdatum fehlt in [source] version."
        return "Paketdatum: {0}   [source.version; MSU ohne Dateiversion]".format(date)
    return "Version : {0}   [{1}]".format(
        data.get("version") or "NICHT ERMITTELBAR", data.get("version_source", ""))


def main(argv):
    ids = argv[1:]
    if not ids:
        base = os.path.join(ROOT, "products")
        ids = sorted(
            name for name in os.listdir(base)
            if os.path.isfile(os.path.join(base, name, "product.toml"))
        )
        if not ids:
            print("Unter products/ liegt kein Produkt mit product.toml.")
            return 1

    failures = 0
    for product_id in ids:
        print("=" * 67)
        print("Produkt: " + product_id)
        try:
            data, out_path = probe_product(product_id)
        except ProbeError as exc:
            print("  FEHLER: " + str(exc))
            failures += 1
            continue

        print("  Datei          : {0} ({1} Byte)".format(data["installer"], data["size"]))
        print("  " + version_message(data))
        if data.get("version_from_name"):
            print("  Im Dateinamen  : {0}   [{1}]".format(
                data["version_from_name"], data["version_from_name_source"]))
        if data.get("product_code"):
            print("  MSI-ProductCode: " + data["product_code"])
        if data.get("features"):
            names = [f["name"] for f in data["features"]]
            print("  Features       : {0} ({1})".format(len(names), ", ".join(names[:8])))
        if data.get("tasks"):
            names = [t["name"] for t in data["tasks"]]
            print("  Aufgaben       : {0} ({1})".format(len(names), ", ".join(names[:8])))
        if data.get("inno_note"):
            print("  Hinweis        : " + data["inno_note"])
        print("  Typ erkannt    : " + (data.get("detected_type") or "unbekannt"))
        if data.get("driver_class"):
            print("  Treiber        : Klasse {0}, {1}, Katalog {2}".format(
                data["driver_class"], data.get("driver_date") or "ohne Datum",
                (data.get("driver_catalog") or "fehlt")
                + ("" if data.get("driver_catalog_present") else " (NICHT VORHANDEN)")))
        for line in archive_hint(data.get("archive")):
            print("  " + line)
        print("  geschrieben    : " + out_path)

        declared = data.get("declared_type", "")
        detected = data.get("detected_type", "")
        if declared and detected and declared != detected:
            print("")
            print("  WARNUNG: In product.toml steht source.type = '{0}',".format(declared))
            print("           erkannt wurde aber '{0}'.".format(detected))
            print("           Hat der Hersteller den Installertyp gewechselt?")
            print("           Dann source.type anpassen - sonst schlaegt die stille")
            print("           Installation auf dem Client fehl.")
        # Hinweis auch dann zeigen, wenn die Version brauchbar ist -
        # eine herausgeloeste Version sollte man einmal gegenlesen.
        if data.get("version_trusted", True) and data.get("version_note"):
            print("")
            print("  Hinweis: " + data["version_note"])
        if data.get("detected_type") == "msu":
            print("  Hinweis: " + data.get("version_note", "MSU ohne Dateiversion."))
        elif not data.get("version_trusted", True):
            override = data.get("version_override", "")
            print("")
            print("  WARNUNG: " + data.get("version_note", ""))
            if override:
                print("           In product.toml ist source.version = '{0}'".format(override))
                print("           gesetzt - dieser Wert wird benutzt, alles in Ordnung.")
            else:
                print("           Diese Version darf NICHT als Paketversion benutzt werden.")
                print("           Die echte Programmversion in product.toml eintragen:")
                print("               [source]")
                suggestion = data.get("version_from_name", "")
                if suggestion:
                    print('               version = "{0}"'.format(suggestion))
                    print("           Dieser Wert stammt aus dem Namen beim Hersteller")
                    print("           ({0}) und ist zu pruefen.".format(
                        data.get("version_from_name_source", "")))
                else:
                    print('               version = "140.3.0"')
                print("           Ohne das bricht der Build ab - mit einer falschen")
                print("           Paketversion wuerden spaetere Updates nie ausgerollt.")

    print("=" * 67)
    if failures:
        print("{0} Produkt(e) mit Fehler.".format(failures))
        return 1
    print("Alle Produkte erfolgreich analysiert.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
