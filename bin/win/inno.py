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
KENNUNG = re.compile(r"^Inno Setup Setup Data \((\d+)\.(\d+)\.(\d+)(?:\.\d+)?\)( \(u\))?$")

# Die Reihenfolge der Anzahlen nach den Header-Zeichenketten.
EINTRAGSARTEN = ("sprachen", "meldungen", "berechtigungen", "typen",
                 "komponenten", "aufgaben", "verzeichnisse", "dateien",
                 "dateiorte", "symbole", "ini", "registry", "installdelete",
                 "uninstalldelete", "run", "uninstallrun")

# Feste Laengen hinter den Zeichenketten eines Eintrags, gemessen an 6.1
# und 6.4 (dort gleich).
SPRACHE_FEST = 21       # LanguageID, vier Schriftgroessen, RightToLeft
TYP_FEST = 30           # MinVersion, OnlyBelowVersion, Options, Typ, Size
KOMPONENTE_FEST = 42    # ExtraDiskSpace, Level, Used, Versionen, Options, Size
AUFGABE_FEST = 26       # Level, Used, Versionen, Options

# Options-Bits
TYP_CUSTOM = 0x01
KOMPONENTE_FIXED = 0x01
KOMPONENTE_EXCLUSIVE = 0x08
KOMPONENTE_DONTINHERITCHECK = 0x10
AUFGABE_EXCLUSIVE = 0x01
AUFGABE_UNCHECKED = 0x02
AUFGABE_CHECKEDONCE = 0x08
AUFGABE_DONTINHERITCHECK = 0x10

# Gegen diesen Stand wird "greift unter Windows 11" geprueft.
WINDOWS_11 = (10, 0, 26100)

BEZEICHNER = re.compile(r"^[A-Za-z0-9_]+(\\[A-Za-z0-9_]+)*$")


class InnoFehler(Exception):
    pass


# =====================================================================
# Datei -> entpackter Header
# =====================================================================

# Die Offsettabelle steht im Loader, also am Anfang der Datei. Gemessen
# lag sie bei rund 800 KB; mehr als dieser Anfang wird nicht durchsucht.
# Ein VS-Code-Setup ist ueber 200 MB gross - die Setup-Daten liegen
# darin an bekannter Stelle und werden gezielt gelesen.
SUCHBEREICH = 8 << 20


def setup_daten(datei):
    """
    Liefert (Kennung, entpackte Setup-Daten). datei ist eine binaer
    geoeffnete Datei oder ein io.BytesIO.
    """
    def lesen(stelle, laenge):
        datei.seek(stelle)
        daten = datei.read(laenge)
        if len(daten) != laenge:
            raise InnoFehler("die Datei ist abgeschnitten")
        return daten

    datei.seek(0)
    anfang = datei.read(SUCHBEREICH)
    stelle = anfang.find(MAGIC)
    if stelle < 0:
        raise InnoFehler("keine Inno-Setup-Offsettabelle gefunden")
    tabelle = lesen(stelle, 44)
    tabellen_version = struct.unpack_from("<I", tabelle, 12)[0]
    if tabellen_version != 1:
        raise InnoFehler("unbekannte Offsettabelle (Version {0})".format(tabellen_version))
    offset0 = struct.unpack_from("<I", tabelle, 12 + 4 * 5)[0]

    kopf = lesen(offset0, 64 + 9)
    kennung = kopf[:64].rstrip(b"\0").decode("latin1")
    kopf_crc, gespeichert, komprimiert = struct.unpack_from("<IIB", kopf, 64)
    if zlib.crc32(kopf[68:73]) != kopf_crc:
        raise InnoFehler("Pruefsumme des Blockkopfs stimmt nicht")
    if gespeichert > 64 << 20:
        raise InnoFehler("unplausible Groesse der Setup-Daten")

    daten = lesen(offset0 + 73, gespeichert)
    roh = bytearray()
    stelle = 0
    while stelle < len(daten):
        stueck = min(4 + 4096, len(daten) - stelle)
        if stueck <= 4:
            raise InnoFehler("ein Datenblock ist abgeschnitten")
        crc = struct.unpack_from("<I", daten, stelle)[0]
        inhalt = daten[stelle + 4:stelle + stueck]
        if zlib.crc32(inhalt) != crc:
            raise InnoFehler("Pruefsumme eines Datenblocks stimmt nicht")
        roh += inhalt
        stelle += stueck

    if not komprimiert:
        return kennung, bytes(roh)
    if len(roh) < 5:
        raise InnoFehler("die komprimierten Daten sind zu kurz")
    eig = roh[0]
    filter_ = {"id": lzma.FILTER_LZMA1, "lc": eig % 9, "lp": (eig // 9) % 5,
               "pb": eig // 45, "dict_size": struct.unpack("<I", roh[1:5])[0]}
    try:
        entpackt = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[filter_]).decompress(
            bytes(roh[5:]))
    except lzma.LZMAError as exc:
        raise InnoFehler("die Setup-Daten lassen sich nicht entpacken: " + str(exc))
    return kennung, entpackt


class _Leser:
    def __init__(self, daten, stelle=0):
        self.daten = daten
        self.stelle = stelle

    def bytes_(self):
        if self.stelle + 4 > len(self.daten):
            raise InnoFehler("unerwartetes Ende der Setup-Daten")
        laenge = struct.unpack_from("<I", self.daten, self.stelle)[0]
        if laenge > len(self.daten) - self.stelle - 4:
            raise InnoFehler("unplausible Laenge {0} an Stelle {1:#x}".format(
                laenge, self.stelle))
        wert = self.daten[self.stelle + 4:self.stelle + 4 + laenge]
        self.stelle += 4 + laenge
        return wert

    def text(self):
        roh = self.bytes_()
        if len(roh) % 2:
            raise InnoFehler("ungerade Laenge einer UTF-16-Zeichenkette")
        try:
            return roh.decode("utf-16-le")
        except UnicodeDecodeError:
            raise InnoFehler("keine gueltige UTF-16-Zeichenkette")

    def fest(self, anzahl):
        if self.stelle + anzahl > len(self.daten):
            raise InnoFehler("unerwartetes Ende der Setup-Daten")
        wert = self.daten[self.stelle:self.stelle + anzahl]
        self.stelle += anzahl
        return wert


# =====================================================================
# Header und Eintraege
# =====================================================================

def _header_zeichenketten(version):
    """Zahl der UTF-16-Zeichenketten am Anfang des Headers."""
    # Ab 6.3 stehen ArchitecturesAllowed und
    # ArchitecturesInstallIn64BitMode als Ausdruck im Text statt als
    # Bitmenge im festen Teil.
    return 32 if version >= (6, 3, 0) else 30


def _lies_header(daten, anzahl_texte):
    leser = _Leser(daten)
    texte = [leser.text() for _ in range(anzahl_texte)]
    blobs = [leser.bytes_() for _ in range(4)]   # License, InfoBefore, InfoAfter, Code
    anzahlen = struct.unpack_from("<16i", leser.fest(64))
    if any(a < 0 or a > 1000000 for a in anzahlen):
        raise InnoFehler("unplausible Eintragsanzahlen")
    return texte, blobs, dict(zip(EINTRAGSARTEN, anzahlen)), leser.stelle


def _lies_sprachen(daten, stelle, anzahl):
    leser = _Leser(daten, stelle)
    sprachen = []
    for _ in range(anzahl):
        name = leser.text()
        anzeigename = leser.text()
        for _schrift in range(4):
            leser.text()
        for _blob in range(4):
            leser.bytes_()
        leser.fest(SPRACHE_FEST)
        if not BEZEICHNER.match(name):
            raise InnoFehler("unplausibler Sprachname")
        sprachen.append((name, anzeigename))
    return sprachen, leser.stelle


def _finde_eintraege(daten, stelle, anzahl_sprachen):
    """
    Der feste Headerteil zwischen den Anzahlen und der ersten Sprache hat
    je Version eine andere Laenge (6.1: 103 Byte, 6.4: 113 Byte). Statt
    fuer jede Zwischenversion eine Zahl zu raten, wird sie bestimmt: die
    richtige Stelle ist die, ab der sich ALLE Sprachen vollstaendig und
    plausibel lesen lassen. Eine falsche Stelle scheitert daran praktisch
    sofort - an einer unmoeglichen Laenge oder einem Namen, der kein
    Bezeichner ist.
    """
    for versatz in range(40, 400):
        try:
            sprachen, weiter = _lies_sprachen(daten, stelle + versatz, anzahl_sprachen)
        except (InnoFehler, struct.error):
            continue
        if anzahl_sprachen:
            return sprachen, weiter
    raise InnoFehler("der Beginn der Eintraege liess sich nicht bestimmen")


def _version(roh):
    """TSetupVersionData: WinVersion, NTVersion, NTServicePack."""
    _win, nt, _sp = struct.unpack("<IIH", roh)
    return (nt >> 24, (nt >> 16) & 0xFF, nt & 0xFFFF)


def _greift(min_version, unter_version, windows=WINDOWS_11):
    # MinVersion 0 heisst "nicht unter Windows NT" - in Inno 6 also nie.
    if min_version == (0, 0, 0) or windows < min_version:
        return False
    if unter_version != (0, 0, 0) and windows >= unter_version:
        return False
    return True


def _meldungen(leser, anzahl, sprachen):
    """name -> Text, bevorzugt Englisch, sonst die erste Sprache."""
    englisch = next((i for i, (name, _a) in enumerate(sprachen)
                     if name.lower() in ("en", "english")), 0)
    ergebnis, rang = {}, {}
    for _ in range(anzahl):
        name = leser.text()
        wert = leser.text()
        sprache = struct.unpack("<i", leser.fest(4))[0]
        gewicht = 2 if sprache == englisch else (1 if sprache == -1 else 0)
        if name not in ergebnis or gewicht > rang[name]:
            ergebnis[name], rang[name] = wert, gewicht
    return ergebnis


def aufloesen(text, meldungen, ersatz=""):
    """
    {cm:Name,Arg1,...} ueber die Meldungen aufloesen, %1.. ersetzen.
    Bleibt ein {code:...} stehen - der Text entsteht erst zur Laufzeit
    im Setup -, gilt ersatz.
    """
    def ersetze(treffer):
        teile = treffer.group(1).split(",")
        wert = meldungen.get(teile[0])
        if wert is None:
            return treffer.group(0)
        for nummer, argument in enumerate(teile[1:], start=1):
            wert = wert.replace("%" + str(nummer), argument)
        return wert
    ergebnis = re.sub(r"\{cm:([^}]*)\}", ersetze, text or "")
    ergebnis = ergebnis.replace("&", "").strip()
    if "{code:" in ergebnis or not ergebnis:
        return ersatz
    return ergebnis


def lies(datei):
    """
    Liest die Auswahlmoeglichkeiten eines Inno-Setups aus einer binaer
    geoeffneten Datei. Wirft InnoFehler, wenn das nicht vollstaendig
    gelingt.
    """
    kennung, entpackt = setup_daten(datei)
    treffer = KENNUNG.match(kennung)
    if not treffer:
        raise InnoFehler("unbekannte Kennung: " + kennung)
    version = tuple(int(treffer.group(i)) for i in (1, 2, 3))
    unicode_ = bool(treffer.group(4)) or version >= (6, 3, 0)
    if version < (6, 0, 0) or not unicode_:
        raise InnoFehler("Inno Setup {0} wird nicht unterstuetzt (erst ab 6.0, Unicode)".format(
            ".".join(map(str, version))))

    texte, blobs, anzahl, stelle = _lies_header(entpackt, _header_zeichenketten(version))
    sprachen, stelle = _finde_eintraege(entpackt, stelle, anzahl["sprachen"])
    leser = _Leser(entpackt, stelle)
    meldungen = _meldungen(leser, anzahl["meldungen"], sprachen)
    for _ in range(anzahl["berechtigungen"]):
        leser.bytes_()

    typen = []
    for _ in range(anzahl["typen"]):
        name, beschreibung, _sprachen, _check = (leser.text() for _ in range(4))
        fest = leser.fest(TYP_FEST)
        typen.append({"name": name, "title": aufloesen(beschreibung, meldungen, name),
                      "custom": bool(fest[20] & TYP_CUSTOM), "components": []})

    komponenten = []
    for _ in range(anzahl["komponenten"]):
        name, beschreibung, typ_liste, _sprachen, check = (leser.text() for _ in range(5))
        fest = leser.fest(KOMPONENTE_FEST)
        ebene = struct.unpack_from("<i", fest, 8)[0]
        min_v = _version(fest[13:23])
        unter_v = _version(fest[23:33])
        optionen = fest[33]
        komponenten.append({
            "name": name,
            "title": aufloesen(beschreibung, meldungen, name),
            "level": "",
            "types": [t for t in typ_liste.split(",") if t],
            "depth": ebene,
            "fixed": bool(optionen & KOMPONENTE_FIXED),
            "exclusive": bool(optionen & KOMPONENTE_EXCLUSIVE),
            "check": check,
            "applies_win11": _greift(min_v, unter_v),
        })

    aufgaben = []
    for _ in range(anzahl["aufgaben"]):
        name, beschreibung, gruppe, abhaengig, _sprachen, check = (
            leser.text() for _ in range(6))
        fest = leser.fest(AUFGABE_FEST)
        ebene = struct.unpack_from("<i", fest, 0)[0]
        min_v = _version(fest[5:15])
        unter_v = _version(fest[15:25])
        optionen = fest[25]
        aufgaben.append({
            "name": name,
            "title": aufloesen(beschreibung, meldungen, name),
            "group": aufloesen(gruppe, meldungen).rstrip(":"),
            "components": abhaengig,
            "depth": ebene,
            "unchecked": bool(optionen & AUFGABE_UNCHECKED),
            "exclusive": bool(optionen & AUFGABE_EXCLUSIVE),
            "check": check,
            "applies_win11": _greift(min_v, unter_v),
        })

    _pruefe(typen, komponenten, aufgaben)
    for typ in typen:
        typ["components"] = [k["name"] for k in komponenten if typ["name"] in k["types"]]

    return {
        "inno_version": ".".join(map(str, version)),
        "app_id": texte[2].replace("{{", "{"),
        "app_version": texte[9],
        # Leer heisst: Inno traegt AppVerName als DisplayName ein.
        "uninstall_display_name": texte[14] or texte[1],
        "app_mutex": texte[16],
        "has_code": bool(blobs[3]),
        "setup_types": typen,
        "features": komponenten,
        "tasks": aufgaben,
    }


def _pruefe(typen, komponenten, aufgaben):
    namen_typen = {t["name"].lower() for t in typen}
    namen_komponenten = {k["name"].lower() for k in komponenten}
    for eintrag in komponenten + aufgaben + typen:
        if not BEZEICHNER.match(eintrag["name"]):
            raise InnoFehler("unplausibler Name: " + repr(eintrag["name"]))
    for komponente in komponenten:
        for typ in komponente["types"]:
            if typ.lower() not in namen_typen:
                raise InnoFehler("Komponente {0} nennt den unbekannten Typ {1}".format(
                    komponente["name"], typ))
        if not 0 <= komponente["depth"] < 16:
            raise InnoFehler("unplausible Ebene bei " + komponente["name"])
    for aufgabe in aufgaben:
        for name in komponenten_in_ausdruck(aufgabe["components"]):
            if name.lower() not in namen_komponenten:
                raise InnoFehler("Aufgabe {0} nennt die unbekannte Komponente {1}".format(
                    aufgabe["name"], name))


def komponenten_in_ausdruck(ausdruck):
    """'a' oder 'a and not b' -> ['a'] bzw. ['a', 'b']."""
    return [w for w in re.findall(r"[A-Za-z0-9_\\]+", ausdruck or "")
            if w.lower() not in ("and", "or", "not")]


def lies_datei(pfad):
    with open(pfad, "rb") as datei:
        return lies(datei)
