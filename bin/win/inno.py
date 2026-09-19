"""
inno.py - liest Komponenten, Aufgaben und Setup-Typen aus einem
Inno-Setup-Installer.

Wozu: /COMPONENTS= und /TASKS= brauchen die internen Namen aus dem
[Components]- und [Tasks]-Abschnitt des Setup-Skripts. Der Installer
verraet sie nirgends lesbar - sie stecken LZMA-komprimiert in den
Setup-Daten. Ohne diesen Leser blieb nur, das Setup mit innounp zu
entpacken oder einmal von Hand mit /SAVEINF zu installieren.

Nur Standardbibliothek (lzma, struct, zlib), ohne Windows-Schnittstellen.

Aufbau der Datei, soweit er hier gebraucht wird:

  Offsettabelle   im Loader, erkennbar an MAGIC. Nennt Offset0, den
                  Beginn der Setup-Daten.
  Offset0         64 Byte Kennung "Inno Setup Setup Data (6.1.0) (u)",
                  danach ein Blockkopf (CRC32, gespeicherte Groesse,
                  komprimiert ja/nein) und die Daten in Stuecken zu 4096
                  Byte, jedes mit einer eigenen CRC32 davor.
  entpackt        der Header: laengenpraefixierte Zeichenketten, die
                  Anzahl je Eintragsart, ein fester Teil - danach die
                  Eintraege: Sprachen, Meldungen, Berechtigungen, Typen,
                  Komponenten, Aufgaben, ...

Gemessen an Setups der Versionen 6.1.0 und 6.4.0.1. Unterstuetzt wird,
was sich ueber die Pruefungen unten vollstaendig und widerspruchsfrei
lesen laesst; alles andere liefert eine leere Auswertung mit Begruendung
statt einer geratenen.
"""

import lzma
import re
import struct
import zlib

MAGIC = b"rDlPtS\xcd\xe6\xd7\x7b\x0b\x2a"
TAG = re.compile(r"^Inno Setup Setup Data \((\d+)\.(\d+)\.(\d+)(?:\.\d+)?\)( \(u\))?$")

# Die Reihenfolge der Anzahlen nach den Header-Zeichenketten.
ENTRY_KINDS = ("languages", "messages", "permissions", "types",
                 "components", "tasks", "directories", "files",
                 "file_locations", "icons", "ini", "registry", "installdelete",
                 "uninstalldelete", "run", "uninstallrun")

# Feste Laengen hinter den Zeichenketten eines Eintrags, gemessen an 6.1
# und 6.4 (dort gleich).
LANGUAGE_FIXED = 21        # LanguageID, vier Schriftgroessen, RightToLeft
INSTALLER_TYPE_FIXED = 30  # MinVersion, OnlyBelowVersion, Options, Typ, Size
COMPONENT_FIXED_SIZE = 42  # ExtraDiskSpace, Level, Used, Versionen, Options, Size
TASK_FIXED_SIZE = 26       # Level, Used, Versionen, Options

# Options-Bits
INSTALLER_TYPE_CUSTOM = 0x01
COMPONENT_FIXED = 0x01
COMPONENT_EXCLUSIVE = 0x08
COMPONENT_DONTINHERITCHECK = 0x10
TASK_EXCLUSIVE = 0x01
TASK_UNCHECKED = 0x02
TASK_CHECKEDONCE = 0x08
TASK_DONTINHERITCHECK = 0x10

# Gegen diesen Stand wird "greift unter Windows 11" geprueft.
WINDOWS_11 = (10, 0, 26100)

IDENTIFIER = re.compile(r"^[A-Za-z0-9_]+(\\[A-Za-z0-9_]+)*$")


class InnoError(Exception):
    pass


# =====================================================================
# Datei -> entpackter Header
# =====================================================================

# Die Offsettabelle steht im Loader, also am Anfang der Datei. Gemessen
# lag sie bei rund 800 KB; mehr als dieser Anfang wird nicht durchsucht.
# Ein VS-Code-Setup ist ueber 200 MB gross - die Setup-Daten liegen
# darin an bekannter Stelle und werden gezielt gelesen.
SEARCH_AREA = 8 << 20


def setup_data(file):
    """
    Liefert (Kennung, entpackte Setup-Daten). file ist eine binaer
    geoeffnete Datei oder ein io.BytesIO.
    """
    def read(position, length):
        file.seek(position)
        data = file.read(length)
        if len(data) != length:
            raise InnoError("die Datei ist abgeschnitten")
        return data

    file.seek(0)
    beginning = file.read(SEARCH_AREA)
    position = beginning.find(MAGIC)
    if position < 0:
        raise InnoError("keine Inno-Setup-Offsettabelle gefunden")
    table = read(position, 44)
    tables_version = struct.unpack_from("<I", table, 12)[0]
    if tables_version != 1:
        raise InnoError("unbekannte Offsettabelle (Version {0})".format(tables_version))
    offset0 = struct.unpack_from("<I", table, 12 + 4 * 5)[0]

    header = read(offset0, 64 + 9)
    tag = header[:64].rstrip(b"\0").decode("latin1")
    header_crc, saved, compressed = struct.unpack_from("<IIB", header, 64)
    if zlib.crc32(header[68:73]) != header_crc:
        raise InnoError("Pruefsumme des Blockkopfs stimmt nicht")
    if saved > 64 << 20:
        raise InnoError("unplausible Groesse der Setup-Daten")

    data = read(offset0 + 73, saved)
    raw = bytearray()
    position = 0
    while position < len(data):
        chunk = min(4 + 4096, len(data) - position)
        if chunk <= 4:
            raise InnoError("ein Datenblock ist abgeschnitten")
        crc = struct.unpack_from("<I", data, position)[0]
        content = data[position + 4:position + chunk]
        if zlib.crc32(content) != crc:
            raise InnoError("Pruefsumme eines Datenblocks stimmt nicht")
        raw += content
        position += chunk

    if not compressed:
        return tag, bytes(raw)
    if len(raw) < 5:
        raise InnoError("die komprimierten Daten sind zu kurz")
    lzma_props = raw[0]
    filter_ = {"id": lzma.FILTER_LZMA1, "lc": lzma_props % 9, "lp": (lzma_props // 9) % 5,
               "pb": lzma_props // 45, "dict_size": struct.unpack("<I", raw[1:5])[0]}
    try:
        unpacked = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[filter_]).decompress(
            bytes(raw[5:]))
    except lzma.LZMAError as exc:
        raise InnoError("die Setup-Daten lassen sich nicht entpacken: " + str(exc))
    return tag, unpacked


class _Reader:
    def __init__(self, data, position=0):
        self.data = data
        self.position = position

    def bytes_(self):
        if self.position + 4 > len(self.data):
            raise InnoError("unerwartetes Ende der Setup-Daten")
        length = struct.unpack_from("<I", self.data, self.position)[0]
        if length > len(self.data) - self.position - 4:
            raise InnoError("unplausible Laenge {0} an Stelle {1:#x}".format(
                length, self.position))
        value = self.data[self.position + 4:self.position + 4 + length]
        self.position += 4 + length
        return value

    def text(self):
        raw = self.bytes_()
        if len(raw) % 2:
            raise InnoError("ungerade Laenge einer UTF-16-Zeichenkette")
        try:
            return raw.decode("utf-16-le")
        except UnicodeDecodeError:
            raise InnoError("keine gueltige UTF-16-Zeichenkette")

    def fixed(self, count):
        if self.position + count > len(self.data):
            raise InnoError("unerwartetes Ende der Setup-Daten")
        value = self.data[self.position:self.position + count]
        self.position += count
        return value


# =====================================================================
# Header und Eintraege
# =====================================================================

def _header_strings(version):
    """Zahl der UTF-16-Zeichenketten am Anfang des Headers."""
    # Ab 6.3 stehen ArchitecturesAllowed und
    # ArchitecturesInstallIn64BitMode als Ausdruck im Text statt als
    # Bitmenge im festen Teil.
    return 32 if version >= (6, 3, 0) else 30


def _read_header(data, count_texts):
    reader = _Reader(data)
    texts = [reader.text() for _ in range(count_texts)]
    blobs = [reader.bytes_() for _ in range(4)]   # License, InfoBefore, InfoAfter, Code
    counts = struct.unpack_from("<16i", reader.fixed(64))
    if any(a < 0 or a > 1000000 for a in counts):
        raise InnoError("unplausible Eintragsanzahlen")
    return texts, blobs, dict(zip(ENTRY_KINDS, counts)), reader.position


def _read_languages(data, position, count):
    reader = _Reader(data, position)
    languages = []
    for _ in range(count):
        name = reader.text()
        display_name = reader.text()
        for _font in range(4):
            reader.text()
        for _blob in range(4):
            reader.bytes_()
        reader.fixed(LANGUAGE_FIXED)
        if not IDENTIFIER.match(name):
            raise InnoError("unplausibler Sprachname")
        languages.append((name, display_name))
    return languages, reader.position


def _find_entries(data, position, count_languages):
    """
    Der feste Headerteil zwischen den Anzahlen und der ersten Sprache hat
    je Version eine andere Laenge (6.1: 103 Byte, 6.4: 113 Byte). Statt
    fuer jede Zwischenversion eine Zahl zu raten, wird sie bestimmt: die
    richtige Stelle ist die, ab der sich ALLE Sprachen vollstaendig und
    plausibel lesen lassen. Eine falsche Stelle scheitert daran praktisch
    sofort - an einer unmoeglichen Laenge oder einem Namen, der kein
    Bezeichner ist.
    """
    for offset in range(40, 400):
        try:
            languages, next_offset = _read_languages(data, position + offset, count_languages)
        except (InnoError, struct.error):
            continue
        if count_languages:
            return languages, next_offset
    raise InnoError("der Beginn der Eintraege liess sich nicht bestimmen")


def _version(raw):
    """TSetupVersionData: WinVersion, NTVersion, NTServicePack."""
    _win, nt, _sp = struct.unpack("<IIH", raw)
    return (nt >> 24, (nt >> 16) & 0xFF, nt & 0xFFFF)


def _applies(min_version, below_version, windows=WINDOWS_11):
    # MinVersion 0 heisst "nicht unter Windows NT" - in Inno 6 also nie.
    if min_version == (0, 0, 0) or windows < min_version:
        return False
    if below_version != (0, 0, 0) and windows >= below_version:
        return False
    return True


def _messages(reader, count, languages):
    """name -> Text, bevorzugt Englisch, sonst die erste Sprache."""
    english = next((i for i, (name, _a) in enumerate(languages)
                     if name.lower() in ("en", "english")), 0)
    result, rank = {}, {}
    for _ in range(count):
        name = reader.text()
        value = reader.text()
        language = struct.unpack("<i", reader.fixed(4))[0]
        weight = 2 if language == english else (1 if language == -1 else 0)
        if name not in result or weight > rank[name]:
            result[name], rank[name] = value, weight
    return result


def resolve(text, messages, replacement=""):
    """
    {cm:Name,Arg1,...} ueber die Meldungen aufloesen, %1.. ersetzen.
    Bleibt ein {code:...} stehen - der Text entsteht erst zur Laufzeit
    im Setup -, gilt replacement.
    """
    def replace(match):
        parts = match.group(1).split(",")
        value = messages.get(parts[0])
        if value is None:
            return match.group(0)
        for number, argument in enumerate(parts[1:], start=1):
            value = value.replace("%" + str(number), argument)
        return value
    result = re.sub(r"\{cm:([^}]*)\}", replace, text or "")
    result = result.replace("&", "").strip()
    if "{code:" in result or not result:
        return replacement
    return result


def read(file):
    """
    Liest die Auswahlmoeglichkeiten eines Inno-Setups aus einer binaer
    geoeffneten Datei. Wirft InnoError, wenn das nicht vollstaendig
    gelingt.
    """
    tag, unpacked = setup_data(file)
    match = TAG.match(tag)
    if not match:
        raise InnoError("unbekannte Kennung: " + tag)
    version = tuple(int(match.group(i)) for i in (1, 2, 3))
    unicode_ = bool(match.group(4)) or version >= (6, 3, 0)
    if version < (6, 0, 0) or not unicode_:
        raise InnoError("Inno Setup {0} wird nicht unterstuetzt (erst ab 6.0, Unicode)".format(
            ".".join(map(str, version))))

    texts, blobs, count, position = _read_header(unpacked, _header_strings(version))
    languages, position = _find_entries(unpacked, position, count["languages"])
    reader = _Reader(unpacked, position)
    messages = _messages(reader, count["messages"], languages)
    for _ in range(count["permissions"]):
        reader.bytes_()

    installer_types = []
    for _ in range(count["types"]):
        name, description, _languages, _check = (reader.text() for _ in range(4))
        fixed = reader.fixed(INSTALLER_TYPE_FIXED)
        installer_types.append({"name": name, "title": resolve(description, messages, name),
                      "custom": bool(fixed[20] & INSTALLER_TYPE_CUSTOM), "components": []})

    components = []
    for _ in range(count["components"]):
        name, description, installer_type_items, _languages, check = (reader.text() for _ in range(5))
        fixed = reader.fixed(COMPONENT_FIXED_SIZE)
        level = struct.unpack_from("<i", fixed, 8)[0]
        min_v = _version(fixed[13:23])
        below_v = _version(fixed[23:33])
        options = fixed[33]
        components.append({
            "name": name,
            "title": resolve(description, messages, name),
            "level": "",
            "types": [t for t in installer_type_items.split(",") if t],
            "depth": level,
            "fixed": bool(options & COMPONENT_FIXED),
            "exclusive": bool(options & COMPONENT_EXCLUSIVE),
            "check": check,
            "applies_win11": _applies(min_v, below_v),
        })

    tasks = []
    for _ in range(count["tasks"]):
        name, description, group, dependent, _languages, check = (
            reader.text() for _ in range(6))
        fixed = reader.fixed(TASK_FIXED_SIZE)
        level = struct.unpack_from("<i", fixed, 0)[0]
        min_v = _version(fixed[5:15])
        below_v = _version(fixed[15:25])
        options = fixed[25]
        tasks.append({
            "name": name,
            "title": resolve(description, messages, name),
            "group": resolve(group, messages).rstrip(":"),
            "components": dependent,
            "depth": level,
            "unchecked": bool(options & TASK_UNCHECKED),
            "exclusive": bool(options & TASK_EXCLUSIVE),
            "check": check,
            "applies_win11": _applies(min_v, below_v),
        })

    _check_consistency(installer_types, components, tasks)
    for installer_type in installer_types:
        installer_type["components"] = [k["name"] for k in components if installer_type["name"] in k["types"]]

    return {
        "inno_version": ".".join(map(str, version)),
        "app_id": texts[2].replace("{{", "{"),
        "app_version": texts[9],
        # Leer heisst: Inno traegt AppVerName als DisplayName ein.
        "uninstall_display_name": texts[14] or texts[1],
        "app_mutex": texts[16],
        "has_code": bool(blobs[3]),
        "setup_types": installer_types,
        "features": components,
        "tasks": tasks,
    }


def _check_consistency(installer_types, components, tasks):
    names_installer_types = {t["name"].lower() for t in installer_types}
    names_components = {k["name"].lower() for k in components}
    for entry in components + tasks + installer_types:
        if not IDENTIFIER.match(entry["name"]):
            raise InnoError("unplausibler Name: " + repr(entry["name"]))
    for component in components:
        for installer_type in component["types"]:
            if installer_type.lower() not in names_installer_types:
                raise InnoError("Komponente {0} nennt den unbekannten Typ {1}".format(
                    component["name"], installer_type))
        if not 0 <= component["depth"] < 16:
            raise InnoError("unplausible Ebene bei " + component["name"])
    for task in tasks:
        for name in components_in_expression(task["components"]):
            if name.lower() not in names_components:
                raise InnoError("Aufgabe {0} nennt die unbekannte Komponente {1}".format(
                    task["name"], name))


def components_in_expression(expression):
    """'a' oder 'a and not b' -> ['a'] bzw. ['a', 'b']."""
    return [w for w in re.findall(r"[A-Za-z0-9_\\]+", expression or "")
            if w.lower() not in ("and", "or", "not")]


def read_file(path):
    with open(path, "rb") as file:
        return read(file)
