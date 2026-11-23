#!/usr/bin/env python3
"""
versionsearch.py - findet die Pruefregel zu einer Seite des Herstellers.

"Lernen am Beispiel": Bekannt ist eine Seite und eine Version, die dort
zu sehen ist - meist die der Datei, die schon im Paket liegt. Gesucht
wird, WO diese Version steht, und daraus entsteht die Regel fuer
versioncheck.py (checkUrl, checkJson, checkXml, checkRegex, checkReplace,
checkPick). Niemand muss dafuer einen Ausdruck schreiben.

Durchsucht wird, was zur Seite gehoert:

  * die Seite selbst - samt eingebettetem JSON (ld+json, __NEXT_DATA__):
    fuer die Pruefung ist das Text in der Seite, ein verankerter Ausdruck
    trifft es wie alles andere;
  * eingebettete Rahmen (iframe) und angemeldete Feeds (RSS, Atom, JSON);
  * die Skripte der Seite - als Bruecke: eine Seite, die ihre Angaben per
    JavaScript nachlaedt, nennt die Adresse dieser Daten fast immer in
    einem Skript;
  * die Datenadressen, die Seite und Skripte nennen (.json, .xml, /api/,
    ...?version=...). Gewoehnlichen Verweisen wird nicht gefolgt.

Ist die Seite selbst schon eine Auskunft (JSON, XML), wird nichts
nachgeladen - eine Auskunft laedt nichts nach.

Drei Grundsaetze:

  * Nichts wird geraten. Jeder Vorschlag laeuft durch
    versioncheck.values_from() - denselben Code, den "Versionen pruefen"
    spaeter benutzt -, und zwar auf genau der Antwort, die auch die
    taegliche Pruefung bekommt (gleicher Abruf, gleiche Groessengrenze).
    Was nicht die bekannte Version liefert oder eine neuere, faellt weg.
  * Nichts haengt am Produkt. Es gibt keine Liste von Herstellern,
    Seitenbauarten oder Dateinamen; was zaehlt, ist allein die Stelle, an
    der die Version steht.
  * Lieber laut scheitern als still das Falsche melden. Ein Anker aus
    blossem Geruest ("<strong>") traefe morgen irgendeine fette Zahl;
    verlangt wird deshalb ein Wort, das etwas bedeutet. Eine Liste wird
    nach einem Merkmal ihres Eintrags gelesen (Platform=Windows) statt
    nach dessen Platz, wo es ein eindeutiges Merkmal gibt.

Grenzen, die sich aus dem Verfahren ergeben:

  * Ausgefuehrt wird kein JavaScript. Baut ein Skript die Adresse seiner
    Daten erst zur Laufzeit zusammen, oder entschluesselt es den Inhalt im
    Browser, bleibt die Suche leer. collect() und analyse() sind deshalb
    getrennt: ein Sammler, der einen Browser fernsteuert, koennte dieselbe
    Auswertung mit den Antworten fuettern, die der Browser geholt hat.
  * Eine Version aus einer einzigen Zahl ("131") laesst sich nicht
    verlaesslich suchen - Zahlen stehen ueberall.
  * Schreibt die Datei ihre Version anders als der Hersteller (Python:
    3.13.17150 in der Datei, 3.13.17 auf der Seite), findet die Suche
    nichts. Dann die Version der Seite als Beispiel nehmen; den Umbau
    leistet checkReplace von Hand.
  * Ist die bekannte Version veraltet und nennt die Seite alte und neue
    nebeneinander, gibt es Vorschlaege fuer beide. Welcher stimmt, sagt
    das Ergebnis, das bei jedem Vorschlag steht.

Aufruf:
    python bin\\win\\versionsearch.py <adresse> <version>
    python bin\\win\\versionsearch.py <produkt-id> [version]
"""

import collections
import html
import html.parser
import ipaddress
import itertools
import json
import os
import re
import socket
import sys
import time
import urllib.parse
from xml.etree import ElementTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp          # noqa: E402
import versioncheck     # noqa: E402

CheckError = versioncheck.CheckError

# Wie eine gefundene Version zur bekannten steht.
SAME = "same"        # dieselbe Version
SHORT = "short"      # dieselbe, der Hersteller nennt eine Stelle weniger
NEWER = "newer"      # neuer - die bekannte ist vermutlich veraltet
MATCH_ORDER = {SAME: 0, SHORT: 1, NEWER: 2}
MATCH_SIGN = {SAME: "=", SHORT: "~", NEWER: ">"}

# Was fuer ein Dokument es ist - fuer die Reihenfolge der Vorschlaege und
# die Anzeige.
PAGE = "Seite"
FRAME = "Rahmen"
DATA = "Daten"
SCRIPT = "Skript"

# Wie die Regel zu ihrer Stelle kommt - fuer die Reihenfolge:
PATH = "path"            # Pfad in JSON oder XML, ohne Platznummer > 0
TEXT = "text"            # Ausdruck mit einem Anker, der etwas bedeutet
LISTING = "listing"      # Liste von Versionen, die hoechste gilt
STRUCTURE = "structure"  # Liste von Versionen, die erste gilt
LIST = "list"            # Pfad mit Platznummer in einer Liste
WHERE_ORDER = {PATH: 0, TEXT: 1, LISTING: 2, STRUCTURE: 3, LIST: 4}

# Obergrenzen. Die Suche laeuft beim Einrichten, nicht bei jeder Pruefung;
# sie darf ein paar Sekunden dauern, aber keine Seite abgrasen.
MAX_REQUESTS = 24               # Abrufe insgesamt, die Seite eingeschlossen
MAX_FIRST_DATA = 8              # davon Rahmen, Feeds und Daten der Seite
MAX_SCRIPTS = 10                # und Skripte
MAX_SECONDS = 90                # danach wird nichts Neues mehr geholt
MAX_PAGE_BYTES = 8 * 1024 * 1024
MAX_SCRIPT_BYTES = 4 * 1024 * 1024
MAX_PER_DOCUMENT = 12           # Vorschlaege je Dokument
MAX_PATHS = 8                   # davon Pfade in JSON oder XML
MAX_NEWER_PER_DOCUMENT = 4      # und fuer neuere Versionen
MAX_OCCURRENCES = 40            # so viele Fundstellen je Dokument ansehen
MAX_CANDIDATES = 60
MAX_BRANCH_VARIANTS = 2         # Zweig-Varianten je Dokument
BRANCH_LIKE = 3                 # so viele Versionen, die mit dem Beispiel beginnen
MAX_LEAVES = 20000              # Werte einer JSON- oder XML-Antwort
MAX_VALUES = 5000               # Treffer eines Ausdrucks

# Die Stufen, in denen der Anker links von der Version waechst.
ANCHOR_STEPS = (6, 10, 16, 24, 36, 52, 72, 96)
# So viele Buchstaben braucht ein Anker ueberhaupt, und so viele davon
# muessen etwas bedeuten - also nicht Name eines HTML-Elements oder
# -Attributs sein. '<strong>' vor einer Zahl ist Geruest; 'versionname">'
# oder 'Download Inkscape ' sagt, was dasteht. Siehe _meaningful().
ANCHOR_LETTERS = 3
ANCHOR_MEANING = 4
# Warnungen, die an einem Vorschlag haengen (analyse()).
WARN_VOLATILE = ("Die Adresse sieht nach einer Datei aus, die bei jeder Auslieferung "
                 "neu benannt wird - die Regel haelt dann nur bis zum naechsten "
                 "Umbau der Seite.")
WARN_POSITION = ("Die Regel liest den Eintrag an einer festen Position der Liste. Sie "
                 "meldet fuer immer die Version dieses einen Eintrags - ein neuer "
                 "Eintrag aendert daran nichts. Nur brauchbar, wenn die Position selbst "
                 "die Aussage ist.")

# Ab so vielen verschiedenen Versionen gilt ein Ausdruck als Liste.
LIST_SIZE = 3
# So weit zurueck wird nach dem Anfang eines HTML-Elements gesucht, und so
# nah muss er liegen, damit der Anker bis dorthin waechst.
TAG_WINDOW = 2000
TAG_NEAR = 80

# Eine Version im Text: Zahlen mit EINEM Trennzeichen. Gemischt wird
# nicht - in "Git-2.47.0-64-bit" ist 2.47.0 die Version und nicht
# 2.47.0-64.
#
# Das (?<!\d) vorn ist keine Zierde: ohne es versucht der Ausdruck in einer
# langen Ziffernfolge ("1234567890..." - eingebettete Daten) an JEDER Stelle,
# die ganze Rest-Folge zu verbrauchen und wieder abzugeben. Das waechst mit
# dem Quadrat; gemessen: 400 000 Zeichen brauchten ueber 40 Sekunden. Eine
# Version beginnt ohnehin nicht mitten in einer Zahl.
_TOKEN = re.compile(r"(?<!\d)(?:\d+(?:\.\d+)+|\d+(?:_\d+)+|\d+(?:-\d+)+)")

# Was im Ausdruck die Version einfaengt, wenn sie mit Punkten dasteht.
CAPTURE = r"(\d+(?:\.\d+)+)"

# Der Rest einer Version hinter einem anderen Trennzeichen: "+9" in
# "21.0.13+9", ".windows.2" in "2.56.0.windows.2", " build 405".
_GAP = re.compile(r"([^\d<>\"'\r\n]{1,12}?)(\d+)")

_HTML_START = re.compile(r"(?is)^\s*(?:<!doctype\s+html|<html[\s>])")

# Ein HTML-Element, soweit es im Anker steht - auch ohne sein Ende.
_TAG = re.compile(r"</?[A-Za-z][^<>]*>?")
_QUOTED = re.compile(r"\"([^\"]*)\"?|'([^']*)'?")
# Ein Wort, das unmittelbar vor der Version steht: "Client ", "Foo_",
# "version: ", "tag/v". Anfuehrungszeichen und spitze Klammern duerfen
# nicht dazwischen liegen - 'href="' und '<strong>' sind kein solches Wort.
_ADJACENT = re.compile(r"[A-Za-z]{3,}[-_./ :=]{0,3}v?$")

# Adressen in Skripten und Seiten, die nach Daten aussehen: vollstaendig,
# ab der Wurzel oder relativ mit einer Daten-Endung. Vorlagen mit ${...}
# passen absichtlich nicht - was erst zur Laufzeit entsteht, ist hier
# nicht bekannt.
_STRING_URL = re.compile(
    r"""["'`]("""
    r"""(?:https?:)?//[A-Za-z0-9.\-]+(?::\d+)?/[^"'`\s<>\\{}$]{1,300}"""
    r"""|/[A-Za-z0-9_\-./~%]{2,200}(?:\?[^"'`\s<>\\{}$]{0,200})?"""
    r"""|[A-Za-z0-9_\-.~%][A-Za-z0-9_\-./~%]{1,200}\.(?:json|xml|ya?ml|txt|toml|rss|atom)"""
    r"""(?:\?[^"'`\s<>\\{}$]{0,200})?"""
    r""")["'`]""")

DATA_SUFFIXES = (".json", ".xml", ".yml", ".yaml", ".txt", ".toml", ".rss",
                 ".atom", ".plist", ".ini")
# Woerter, die in der Adresse einer Auskunft vorkommen - sie zaehlen nur
# zusammen mit einer Abfrage (?...), siehe data_urls(). Allgemeine Woerter
# des Fachs, keine Namen von Herstellern oder Produkten.
DATA_WORDS = ("version", "release", "update", "latest", "download",
              "changelog", "feed", "manifest", "appcast")
# Was sicher keine Auskunft ist.
NO_DATA_SUFFIXES = (".js", ".mjs", ".css", ".png", ".jpg", ".jpeg", ".gif",
                    ".svg", ".webp", ".ico", ".woff", ".woff2", ".ttf", ".eot",
                    ".map", ".mp4", ".webm", ".pdf", ".msi", ".exe", ".msu",
                    ".zip", ".7z", ".gz", ".dmg", ".pkg", ".deb", ".rpm")
FEED_TYPES = ("application/rss+xml", "application/atom+xml",
              "application/feed+json", "application/json")

# Ein Stueck Adresse, das wie eine Pruefsumme aussieht ("app.3f2a1c9e.js").
# So heissen Dateien, die bei jeder Auslieferung neu benannt werden.
_HASH_PART = re.compile(
    r"(?<![0-9A-Za-z])(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{8,}(?![0-9A-Za-z])")

# Diese Werkzeuge bauen Pakete fuer Windows. Steht dieselbe Version bei
# mehreren Plattformen, kommen die Eintraege fuer Windows zuerst und die
# fuer andere Systeme zuletzt - gewaehlt wird trotzdem vom Benutzer.
OTHER_SYSTEMS = ("linux", "mac", "osx", "darwin", "android", "ios", "debian",
                 "ubuntu", "rpm", "deb", "apk", "dmg")

# Wurzelelemente, die eine Seite oder ein Stueck davon verraten. Eine
# Auskunft in XML beginnt mit einem eigenen Namen (feed, rss, update ...).
HTML_ROOTS = frozenset((
    "html", "head", "body", "div", "p", "span", "table", "thead", "tbody", "tr",
    "td", "th", "ul", "ol", "li", "dl", "dt", "dd", "section", "article", "main",
    "nav", "header", "footer", "aside", "form", "pre", "h1", "h2", "h3", "h4",
    "h5", "h6", "blockquote", "figure", "iframe"))

# Was als Merkmal eines Listeneintrags nicht taugt: Zeichen, die checkJson
# selbst braucht, und lange Zahlen (Kennungen, Zeitstempel).
_NO_FEATURE = re.compile(r"[.,=\[\]]|\d{4,}")


# ---------------------------------------------------------------------
# Versionen vergleichen
# ---------------------------------------------------------------------

def version_numbers(text):
    """
    Die Zahlen einer Version als Tupel - "3.72.0" und "3_72_0" ergeben
    beide (3, 72, 0).

    @param text Version, getrennt mit Punkt, Unterstrich oder Bindestrich
    @return Tupel der Zahlen; leer, wenn text keine Zahl enthaelt
    """
    return tuple(int(part) for part in re.findall(r"\d+", str(text or "")))


def _trimmed(numbers):
    """Ohne abschliessende Nullen: (156, 0, 0) -> (156,)."""
    numbers = tuple(numbers)
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers = numbers[:-1]
    return numbers


def classify(found, example, dotted=True):
    """
    Wie eine gefundene Version zur bekannten steht.

    Dieselben Regeln wie die Spalte zwischen "Version Hersteller" und
    "Version lokal" (panel_status.comparison_vendor): abschliessende
    Nullen zaehlen nicht, und nennt der Hersteller eine Stelle weniger als
    die Datei (7.4.14 zu 7.4.14.2400), gilt das als dieselbe Version.
    Anders als dort braucht die kuerzere Angabe hier mindestens drei
    Stellen: "3.13" zu 3.13.17 ist der Zweig, nicht die Version, und stuende
    auf der Seite an dreissig Stellen.

    "Neuer" ist bewusst eng gefasst: hoechstens eine Hauptversion weiter,
    und so viele Stellen, wie zur bekannten passen - ihre eigene Zahl,
    eine mehr, oder so wenige, wie auch "dieselbe" gelten liesse (ohne
    abschliessende Nullen, bzw. eine weniger ab drei). Auf jeder Seite
    stehen fremde Versionsnummern - von Schriften, Bibliotheken, Normen -,
    und ohne diese Grenze waere jede davon ein Vorschlag.

    @param found   gefundene Version (Text)
    @param example bekannte Version (Text)
    @param dotted  False, wenn found nicht mit Punkten getrennt ist; dann
                   zaehlt nur "dieselbe"
    @return SAME, SHORT, NEWER oder "" (hat mit der bekannten nichts zu tun)
    """
    raw_found, raw_example = version_numbers(found), version_numbers(example)
    if len(raw_found) < 2 or not raw_example:
        return ""
    left, right = _trimmed(raw_found), _trimmed(raw_example)
    if left == right:
        return SAME
    if not dotted:
        return ""
    if len(left) >= 3 and len(left) == len(right) - 1 and right[:len(left)] == left:
        return SHORT
    fewest = max(2, min(len(right), max(3, len(raw_example) - 1)))
    if (fewest <= len(raw_found) <= len(raw_example) + 1 and left > right
            and left[0] - right[0] <= 1):
        return NEWER
    return ""


# ---------------------------------------------------------------------
# Sammeln: die Seite und was zu ihr gehoert
# ---------------------------------------------------------------------

class _PageParser(html.parser.HTMLParser):
    """Liest aus einer Seite, was sich nachladen laesst."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts = []       # src der Skripte
        self.frames = []        # src der Rahmen
        self.feeds = []         # angemeldete Feeds und vorgeladene Daten
        self.inline = []        # Inhalt der Skripte in der Seite
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        values = {key: (value or "") for key, value in attrs}
        if tag == "script":
            if values.get("src"):
                self.scripts.append(values["src"])
            else:
                self._in_script = True
        elif tag in ("iframe", "frame") and values.get("src"):
            self.frames.append(values["src"])
        elif tag == "link" and values.get("href"):
            relation = values.get("rel", "").lower().split()
            kind = values.get("type", "").lower().strip()
            if "alternate" in relation and kind in FEED_TYPES:
                self.feeds.append(values["href"])
            elif "preload" in relation and values.get("as", "").lower() == "fetch":
                self.feeds.append(values["href"])

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_script = False

    def handle_data(self, data):
        if self._in_script and data.strip():
            self.inline.append(data)


def _resolve(host):
    """
    Alle Adressen, auf die ein Rechnername zeigt.

    @param host Rechnername
    @return sortierte Liste von Adressen als Text; leer, wenn sich der Name
            hier nicht aufloesen laesst (etwa weil nur ein Proxy ihn kennt)
    """
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return []
    return sorted({str(info[4][0]) for info in infos})


def _names_public_only(host, resolve):
    """
    Ob ein Rechnername nur auf oeffentliche Adressen zeigt.

    Eine einzige private Adresse unter mehreren genuegt, um ihn abzulehnen:
    welche davon der Abruf spaeter nimmt, steht hier nicht fest. Laesst sich
    der Name nicht aufloesen, gilt er als in Ordnung - ein Proxy loest ihn
    selbst auf, und ohne Proxy scheitert der Abruf ohnehin.

    @param host    Rechnername (keine Adresse)
    @param resolve Funktion host -> Liste von Adressen
    @return False, wenn mindestens eine Adresse nicht oeffentlich ist
    """
    for found in resolve(host):
        try:
            if not ipaddress.ip_address(found).is_global:
                return False
        except ValueError:
            return False
    return True


def _allowed(url, start_host, resolve=None):
    """
    Ob eine Adresse abgerufen werden darf, die auf einer Seite stand.

    Nur http(s). Eine nackte Adresse aus einem privaten Netz oder
    "localhost" nur, wenn die Seite selbst dort liegt: eine fremde Seite
    soll diesen Rechner nicht dazu bringen, im eigenen Netz anzuklopfen.
    Das gilt auch fuer einen Namen, der auf eine solche Adresse zeigt
    (intern.fremd.example -> 192.168.0.5): ein Name sagt nichts darueber,
    wohin er fuehrt.

    @param url        vollstaendige Adresse
    @param start_host Rechnername der Seite, von der die Suche ausgeht
    @param resolve    Funktion host -> Liste von Adressen; None = _resolve
    @return True, wenn der Abruf in Ordnung ist
    """
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    if host == start_host:
        return True
    if host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return _names_public_only(host, resolve or _resolve)
    return address.is_global


def _join(base, raw):
    """Eine Adresse von der Seite, aufgeloest gegen die Seite; "" wenn es keine ist."""
    text = html.unescape(str(raw or "").strip()).replace("\\/", "/")
    if not text or text.startswith(("#", "data:", "javascript:", "mailto:", "blob:")):
        return ""
    try:
        url = urllib.parse.urljoin(base, text)
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https"):
        return ""
    return urllib.parse.urlunsplit(parts[:4] + ("",))


def data_urls(text, base, likely=True):
    """
    Die Adressen in einem Skript oder einer Seite, die nach einer Auskunft
    aussehen - jede einmal, in der Reihenfolge, in der sie dastehen.

    Sicher eine Auskunft ist, was eine Daten-Endung hat (.json, .xml ...);
    diese stehen vorn. Wahrscheinlich eine ist, was "api" als Stueck des
    Pfades oder des Rechnernamens fuehrt, oder eine Abfrage (?...) samt
    einem Wort wie "version" oder "latest". Ein blosses "/download/" genuegt
    nicht: gemessen an jetbrains.com und zoom.us sind das die Seiten der
    Navigation in zwanzig Sprachen, und das Kontingent war verbraucht,
    bevor ein Skript gelesen war. Bilder, Schriften, Skripte und Installer
    fallen weg.

    @param text   Inhalt des Skripts oder der Seite
    @param base   Adresse der Seite - gegen sie loest ein Browser auf, was
                  ein Skript nachlaedt, auch wenn das Skript woanders liegt
    @param likely False nimmt nur die sicheren - fuer den Text einer Seite,
                  in dem jede Adresse auch ein gewoehnlicher Verweis sein
                  kann
    @return Liste vollstaendiger Adressen
    """
    certain, probable, seen = [], [], set()
    for match in _STRING_URL.finditer(str(text or "").replace("\\/", "/")):
        url = _join(base, match.group(1))
        if not url or url in seen:
            continue
        seen.add(url)
        parts = urllib.parse.urlsplit(url)
        path = parts.path.lower()
        if path.endswith(NO_DATA_SUFFIXES):
            continue
        if path.endswith(DATA_SUFFIXES):
            certain.append(url)
            continue
        if not likely:
            continue
        labels = (parts.hostname or "").lower().split(".")
        pieces = [piece for piece in path.split("/") if piece]
        words = re.split(r"[^a-z0-9]+", path + " " + parts.query.lower())
        if ("api" in labels or any(re.match(r"api(?![a-z])", piece) for piece in pieces)
                or (parts.query and any(
                    word.startswith(DATA_WORDS) for word in words if word))):
            probable.append(url)
    return certain + probable


def _bytes(text):
    """So viele Bytes hat der Text ungefaehr auf der Leitung."""
    return len(str(text).encode("utf-8", "replace"))


def _document(url, text, role, via=""):
    """
    Ein Dokument fuer analyse().

    @param url  Adresse, unter der der Text stand
    @param text die Antwort
    @param role PAGE, FRAME, DATA oder SCRIPT
    @param via  Adresse der Seite oder des Skripts, in der diese stand
    @return dict mit url, text, role, via, bytes, note
    """
    return {"url": url, "text": text, "role": role, "via": via,
            "bytes": _bytes(text), "note": ""}


def collect(start_url, cfg=None, fetch=None, cancel=None, progress=None):
    """
    Holt die Seite und was zu ihr gehoert.

    Reihenfolge und Anteil am Kontingent: die Seite; ihre Rahmen, Feeds und
    die Datenadressen, die sie selbst nennt; ihre Skripte (die vom selben
    Rechner zuerst); zuletzt die Datenadressen aus den Skripten. Einem
    gewoehnlichen Verweis (<a href>) wird nur gefolgt, wenn er auf eine
    Datei mit Daten-Endung zeigt - gesucht wird auf der Seite, auf der die
    Version zu sehen ist, nicht auf der ganzen Website.

    Ist die Seite selbst JSON oder XML, bleibt es bei ihr.

    @param start_url Adresse der Seite
    @param cfg       Konfiguration fuer ofwhttp (Proxy); None = laden
    @param fetch     Abruf als fetch(url, max_bytes) -> Text, wirft
                     ofwhttp.DownloadError; None = ofwhttp.get_text. Fuer
                     Tests und fuer einen anderen Sammler.
    @param cancel    Funktion ohne Argument; liefert sie True, hoert das
                     Sammeln auf
    @param progress  Funktion(text) fuer Fortschrittsmeldungen
    @return (dokumente, hinweise): Liste von dicts mit url, text, role,
            via, bytes, note - und Liste von Texten zu dem, was nicht ging
    @throws CheckError wenn schon die Seite nicht zu holen ist
    """
    if fetch is None:
        cfg = cfg if cfg is not None else ofwhttp.load_config()

        def fetch(url, max_bytes):
            return ofwhttp.get_text(url, cfg=cfg, max_bytes=max_bytes)

    start_url = str(start_url or "").strip()
    try:
        start_host = (urllib.parse.urlsplit(start_url).hostname or "").lower()
    except ValueError:
        start_host = ""
    if not start_host:
        raise CheckError("Das ist keine vollstaendige Adresse: " + start_url)

    documents, notes, seen = [], [], {start_url}
    started = time.monotonic()
    requests = 1
    skipped = 0

    def get(url, role, via, max_bytes):
        """Ein Abruf im Kontingent; None, wenn er ausfaellt."""
        nonlocal requests, skipped
        if cancel is not None and cancel():
            return None
        if requests >= MAX_REQUESTS or time.monotonic() - started > MAX_SECONDS:
            skipped += 1
            return None
        requests += 1
        if progress is not None:
            progress("{0}/{1}: {2}".format(requests, MAX_REQUESTS, url))
        try:
            text = fetch(url, max_bytes)
        except ofwhttp.DownloadError as exc:
            notes.append("{0} nicht lesbar: {1}".format(
                role, versioncheck.short(str(exc), 160)))
            return None
        document = _document(url, text, role, via)
        documents.append(document)
        return document

    resolved = {}

    def resolve(host):
        """Je Rechnername nur eine Abfrage; sie kann Sekunden dauern."""
        if host not in resolved:
            resolved[host] = _resolve(host)
        return resolved[host]

    def fresh(urls):
        result = []
        for url in urls:
            if url and url not in seen and _allowed(url, start_host, resolve):
                seen.add(url)
                result.append(url)
        return result

    try:
        page_text = fetch(start_url, MAX_PAGE_BYTES)
    except ofwhttp.DownloadError as exc:
        raise CheckError("Die Seite ist nicht lesbar.\n" + str(exc))
    documents.append(_document(start_url, page_text, PAGE))
    if _parsed(page_text)[0] != "text":
        return documents, notes

    parser = _PageParser()
    try:
        parser.feed(page_text)
        parser.close()
    except (ValueError, AssertionError) as exc:
        notes.append("Die Seite liess sich nicht ganz lesen: " + str(exc))

    first = fresh([_join(start_url, raw) for raw in parser.frames])
    frames = set(first)
    first += fresh([_join(start_url, raw) for raw in parser.feeds])
    first += fresh(data_urls(page_text, start_url, likely=False))
    first += fresh(data_urls("\n".join(parser.inline), start_url))
    for url in first[:MAX_FIRST_DATA]:
        get(url, FRAME if url in frames else DATA, start_url, MAX_PAGE_BYTES)
    skipped += len(first) - min(len(first), MAX_FIRST_DATA)

    scripts = fresh([_join(start_url, raw) for raw in parser.scripts])
    scripts.sort(key=lambda url: (urllib.parse.urlsplit(url).hostname or "").lower()
                 != start_host)
    later = []
    for url in scripts[:MAX_SCRIPTS]:
        document = get(url, SCRIPT, start_url, MAX_SCRIPT_BYTES)
        if document is not None:
            later += [(found, url) for found in fresh(data_urls(document["text"], start_url))]
    skipped += len(scripts) - min(len(scripts), MAX_SCRIPTS)

    for url, via in later:
        get(url, DATA, via, MAX_PAGE_BYTES)
    if skipped:
        notes.append("{0} weitere Adresse(n) nicht mehr geholt - das Kontingent von "
                     "{1} Abrufen ist begrenzt.".format(skipped, MAX_REQUESTS))
    return documents, notes


# ---------------------------------------------------------------------
# Auswerten: wo steht die Version, und welche Regel fuehrt dorthin
# ---------------------------------------------------------------------

def _generalise(context, keep_start=False):
    """
    Macht aus einem Stueck Seite den Anker eines Ausdrucks.

    Buchstaeblich, mit zwei Lockerungen: Leerraum wird \\s+, und Zahlen
    werden \\d+ - im Anker stehen sonst das Datum von heute oder die
    Version selbst, und beides waere morgen falsch. Eine kurze Zahl direkt
    hinter einem Buchstaben bleibt stehen ("win64", "h1", "sha256"): das
    ist ein Name und keine Angabe, die sich aendert.

    @param context    Text links von der Version
    @param keep_start True laesst Leerraum am Anfang stehen (fuer das
                      Stueck zwischen zwei Zahlen)
    @return Ausdruck, "" wenn nichts uebrig bleibt
    """
    parts = []
    for match in re.finditer(r"\d+|\s+|[^\d\s]+", context):
        run = match.group(0)
        if run[0].isspace():
            parts.append(r"\s+")
        elif re.fullmatch(r"\d+", run):
            before = context[match.start() - 1] if match.start() else ""
            after = context[match.end():match.end() + 2]
            name = (before.isascii() and before.isalpha() and len(run) <= 3
                    and not re.match(r"\.\d", after))
            parts.append(re.escape(run) if name else r"\d+")
        else:
            parts.append(re.escape(run))
    while not keep_start and parts and parts[0] == r"\s+":
        parts.pop(0)
    return "".join(parts)


def _token_capture(token, gaps=()):
    """
    Was im Ausdruck die Version einfaengt: (ausdruck, ersatz).

    Mit Punkten die uebliche Gruppe. Steht die Version mit Unterstrich
    oder Bindestrich da ("3_72_0"), faengt der Ausdruck jede Zahl einzeln,
    und checkReplace setzt sie mit Punkten zusammen - dafuer gibt es
    checkReplace. Dasselbe, wenn der Rest der Version hinter einem anderen
    Trennzeichen folgt ("21.0.13+9"): jede weitere Zahl ist eine Gruppe.

    @param token die Version, wie sie dasteht
    @param gaps  die Stuecke zwischen der Version und ihren weiteren Zahlen
    @return (ausdruck, ersatz); ersatz ist "" wenn keiner noetig ist
    """
    if "." in token:
        if not gaps:
            return CAPTURE, ""
        expression = CAPTURE + "".join(
            _generalise(gap, keep_start=True) + r"(\d+)" for gap in gaps)
        count = 1 + len(gaps)
    else:
        separator = "_" if "_" in token else "-"
        count = len(token.split(separator))
        expression = re.escape(separator).join([r"(\d+)"] * count)
    return expression, ".".join("\\" + str(number) for number in range(1, count + 1))


def _meaningful(context, inside=False):
    """
    Ob ein Anker etwas bedeutet. Zwei Wege:

      * unmittelbar vor der Version steht ein Wort ("Client ", "Foo_",
        "version: ") - der Name der Datei oder die Beschriftung;
      * oder er enthaelt genug Buchstaben, die nicht Name eines
        HTML-Elements oder -Attributs sind. Was in Anfuehrungszeichen
        steht, zaehlt: 'class="versionname"' sagt etwas, '<strong>' nicht.

    @param context der Text links von der Version
    @param inside  True, wenn context mitten in einem HTML-Element beginnt
    @return True oder False
    """
    def values(match):
        return " ".join(first or second for first, second in _QUOTED.findall(match.group(0)))
    if _ADJACENT.search(context):
        return True
    plain = _TAG.sub(values, "<x " + context if inside else context)
    return sum(1 for char in plain if char.isalpha()) >= ANCHOR_MEANING


def _anchors(text, start, letters):
    """
    Die Anker links von einer Fundstelle, vom kuerzesten zum laengsten.

    Jede Stufe wird bis zur naechsten Wortgrenze verlaengert, damit der
    Anker nicht mitten in einem Wort beginnt, und bis zum Anfang des
    HTML-Elements, in dem sie beginnt - sonst liesse sich Geruest nicht
    von Inhalt unterscheiden.

    @param text    das Dokument
    @param start   Position der Version
    @param letters so viele Buchstaben braucht ein Anker; 0 laesst auch
                   den leeren Anker zu (fuer einen einzelnen Wert)
    @return Liste von (ausdruck, bedeutet_etwas) ohne Dubletten
    """
    result = [("", True)] if not letters else []
    seen = set()
    for step in ANCHOR_STEPS:
        begin = max(0, start - step)
        while (begin > 0 and (text[begin - 1].isalnum() or text[begin - 1] == "_")
               and start - begin < step + 24):
            begin -= 1
        # Beginnt die Stufe mitten in einem Element ('href="' von
        # '<a class=... href="'), ist das, was vor dem Anfuehrungszeichen
        # steht, ein Attributname. Liegt der Anfang des Elements nah, waechst
        # der Anker bis dorthin; sonst zaehlt _meaningful() so, als staende
        # er da.
        window = max(0, begin - TAG_WINDOW)
        opened = text.rfind("<", window, begin)
        inside = opened >= 0 and opened > text.rfind(">", window, begin)
        if inside and begin - opened <= TAG_NEAR:
            begin, inside = opened, False
        context = text[begin:start]
        if sum(1 for char in context if char.isalpha()) < max(letters, 1):
            continue
        anchor = _generalise(context)
        if anchor and anchor not in seen:
            seen.add(anchor)
            result.append((anchor, not letters or _meaningful(context, inside)))
        if begin == 0:
            break
    return result


def _values(expression, replacement, text, cache):
    """
    Alle Ergebnisse eines Ausdrucks in einem Text, in ihrer Reihenfolge -
    so, wie versioncheck sie bildet (Gruppe 1 oder checkReplace).

    @return Liste von Texten; leer auch bei einem ungueltigen Ausdruck
    """
    key = (expression, replacement)
    if key in cache:
        return cache[key]
    values = []
    try:
        pattern = re.compile(expression)
        for match in pattern.finditer(text):
            values.append(match.expand(replacement) if replacement
                          else (match.group(1) if match.groups() else match.group(0)))
            if len(values) >= MAX_VALUES:
                break
    except (re.error, IndexError):
        values = []
    cache[key] = values
    return values


def induce(text, hit, example, letters=ANCHOR_LETTERS, cache=None):
    """
    Die Ausdruecke, die zu einer Fundstelle fuehren.

    Der Anker waechst, bis eine dieser Lagen eintritt:

      * Der ERSTE Treffer liefert die Version der Fundstelle, und der
        Anker bedeutet etwas (TEXT). Kuerzer ist besser, weil weniger
        Seite stimmen muss - aber nicht kuerzer als ein Wort mit Inhalt.
      * Der erste Treffer liefert sie, der Anker ist blosses Geruest, der
        Ausdruck zaehlt aber eine ganze Liste von Versionen auf
        (STRUCTURE): dann steht die Fundstelle oben in einer Liste, und
        "der oberste Eintrag" ist eine tragfaehige Aussage. Der Anker
        waechst trotzdem weiter, bis er etwas bedeutet.
      * Die Fundstelle ist nicht der erste Treffer (LISTING): ein
        Verzeichnis, ein Aenderungsprotokoll. Dann gilt der hoechste
        Treffer (checkPick = "highest"), und der Anker wird nicht weiter
        verlaengert - ein Ausdruck, der genau die Zeile der bekannten
        Version trifft, meldete fuer immer diese eine.

    Steht unter dem ersten Treffer Hoeheres, gibt es zusaetzlich die Lesart
    "hoechster Treffer" zur Wahl.

    @param text    das Dokument (oder ein einzelner Wert daraus)
    @param hit     Fundstelle aus _hits(): (start, ende, art, luecken, ziel)
    @param example bekannte Version
    @param letters Mindestzahl Buchstaben im Anker, 0 = auch ohne Anker
    @param cache   Zwischenspeicher fuer _values(), je Dokument
    @return Liste von (ausdruck, ersatz, pick, wo)
    """
    cache = cache if cache is not None else {}
    start, end, _kind, gaps, target = hit
    capture, replacement = _token_capture(text[start:end], gaps)
    found = []

    def add(expression, values, where):
        found.append((expression, replacement, "", where))
        highest = max(values, key=versioncheck._number_key)
        if (_trimmed(version_numbers(highest)) > target
                and classify(highest, example) in (SAME, SHORT, NEWER)):
            found.append((expression, replacement, "highest", LISTING))

    for anchor, meaningful in _anchors(text, start, letters):
        expression = anchor + capture
        values = _values(expression, replacement, text, cache)
        if not values:
            continue
        numbers = [_trimmed(version_numbers(value)) for value in values]
        if numbers[0] == target:
            if meaningful:
                add(expression, values, TEXT)
                return found
            if not found and len(set(numbers)) >= LIST_SIZE:
                add(expression, values, STRUCTURE)
        elif target in numbers:
            if not found:
                found.append((expression, replacement, "highest", LISTING))
            return found
    return found


def _tail(text, end, remaining):
    """
    Ob hinter einer Fundstelle der Rest der bekannten Version folgt, durch
    andere Zeichen getrennt: "21.0.13" + "+9", "2.56.0" + ".windows.2".

    @param text      das Dokument
    @param end       Ende der Fundstelle
    @param remaining die Zahlen, die noch fehlen
    @return Liste der Stuecke zwischen den Zahlen, None wenn es nicht passt
    """
    gaps = []
    position = end
    for number in remaining:
        match = _GAP.match(text, position)
        if not match or int(match.group(2)) != number:
            return None
        gaps.append(match.group(1))
        position = match.end()
    return gaps


def _hits(text, example):
    """
    Die Fundstellen in einem Text: (zur bekannten Version, zu neueren) -
    je eine Liste von (start, ende, art, luecken, ziel) in der Reihenfolge
    des Textes, begrenzt. ziel sind die Zahlen, die die Regel liefern
    soll; luecken siehe _tail().
    """
    wanted = version_numbers(example)
    same, newer = [], []
    for match in _TOKEN.finditer(text):
        token = match.group(0)
        numbers = version_numbers(token)
        gaps = None
        if "." in token and 2 <= len(numbers) < len(wanted) and wanted[:len(numbers)] == numbers:
            gaps = _tail(text, match.end(), wanted[len(numbers):])
        if gaps:
            kind, target = SAME, _trimmed(wanted)
        else:
            gaps = []
            kind, target = classify(token, example, dotted="." in token), _trimmed(numbers)
        hit = (match.start(), match.end(), kind, tuple(gaps), target)
        if kind in (SAME, SHORT) and len(same) < MAX_OCCURRENCES:
            same.append(hit)
        elif kind == NEWER and len(newer) < MAX_OCCURRENCES:
            newer.append(hit)
        if len(same) >= MAX_OCCURRENCES and len(newer) >= MAX_OCCURRENCES:
            break
    return same, newer


def _context(text, start, end, width=60):
    """Die Umgebung einer Fundstelle, einzeilig - fuer die Anzeige."""
    return versioncheck.short(text[max(0, start - width):end + width // 2], width * 2)


def _check(document, specs, example):
    """
    Prueft einen Vorschlag mit dem Code der taeglichen Pruefung.

    @return (ergebnis, art) - art ist "" wenn der Vorschlag nicht traegt
    """
    try:
        result = versioncheck.values_from(
            document["text"], specs["json"], specs["regex"], specs["replace"],
            specs["xml"], specs["pick"])
    except CheckError:
        return "", ""
    return result, classify(result, example)


def _leaf_rule(value, example):
    """
    Die Regel fuer einen einzelnen Wert aus JSON oder XML:
    (art, ausdruck, ersatz, pick) - oder None, wenn die Version darin
    nicht steht. Ist der Wert schon die blanke Version, braucht es keinen
    Ausdruck.
    """
    value = str(value)
    same, newer = _hits(value, example)
    for hit in same + newer:
        start, end, kind, gaps, _target = hit
        if not gaps and "." in value[start:end] and value.strip() == value[start:end]:
            return kind, "", "", ""
        found = induce(value, hit, example, letters=0)
        if found:
            return (kind,) + found[0][:3]
    return None


def _platform_order(text):
    """
    0 fuer Windows, 2 fuer ein anderes System, sonst 1 - gemessen an den
    Woertern eines Pfades (Schluessel und Merkmale, nicht der Wert).
    """
    words = [word for word in re.split(r"[^a-z0-9]+", str(text).lower()) if word]
    if any(word.startswith("win") for word in words):
        return 0
    if any(word.startswith(OTHER_SYSTEMS[:5]) or word in OTHER_SYSTEMS for word in words):
        return 2
    return 1


def _feature(value):
    """True, wenn ein Wert als Merkmal eines Listeneintrags taugt."""
    return (isinstance(value, str) and 0 < len(value) <= 40 and value == value.strip()
            and not _NO_FEATURE.search(value) and not _TOKEN.search(value))


def _key_ok(key):
    """True, wenn sich ein Schluessel in checkJson schreiben laesst."""
    return (isinstance(key, str) and bool(key) and key == key.strip()
            and not any(char in key for char in ".[],="))


def identities(items):
    """
    Woran sich die Eintraege einer Liste erkennen lassen: je Eintrag die
    Auswahl in der Schreibweise von checkJson ("[Platform=Windows]",
    "[Platform=Windows,Architecture=x64]") oder "".

    checkJson nimmt den ERSTEN Eintrag, auf den die Auswahl passt. Ein
    Merkmal taugt deshalb, wenn der Eintrag der erste mit diesem Merkmal
    ist und nicht alle es tragen. So wenige Merkmale wie noetig, und die
    vorderen Schluessel zuerst: was einen Eintrag ausmacht (Platform,
    Architecture), steht in aller Regel vor dem, was ihm gerade anhaftet
    (Datum, Zustand). Ein Paar nur, wo kein einzelnes Merkmal reicht.
    Verglichen wird wie in versioncheck ohne Gross- und Kleinschreibung.

    Ob Merkmal oder Platz gemeint ist, weiss nur der Benutzer: "der
    Eintrag fuer Windows x64" ist ein Merkmal, "die neueste
    Veroeffentlichung" ist ein Platz. Deshalb gibt es beide Lesarten zur
    Wahl (_json_leaves).

    @param items Liste aus einer JSON-Antwort
    @return Liste gleicher Laenge mit der Auswahl oder ""
    """
    rows = [item if isinstance(item, dict) else {} for item in items]
    if len(rows) < 2:
        return [""] * len(rows)

    def tally(keys):
        """Je Wertkombination: [anzahl, erster platz]."""
        seen = {}
        for number, row in enumerate(rows):
            if all(_feature(row.get(key)) for key in keys):
                entry = seen.setdefault(tuple(row[key].lower() for key in keys), [0, number])
                entry[0] += 1
        return seen

    tallies = {}
    result = []
    for number, row in enumerate(rows):
        own = [key for key in row if _key_ok(key) and _feature(row[key])][:6]
        chosen = ""
        for keys in itertools.chain(itertools.combinations(own, 1),
                                    itertools.combinations(own, 2)):
            if keys not in tallies:
                tallies[keys] = tally(keys)
            count, first = tallies[keys][tuple(row[key].lower() for key in keys)]
            if first == number and count < len(rows):
                chosen = "[" + ",".join(
                    "{0}={1}".format(key, row[key]) for key in keys) + "]"
                break
        result.append(chosen)
    return result


def _json_leaves(data):
    """
    Alle einfachen Werte einer JSON-Antwort als
    (pfade, wert, tiefe). pfade ist eine Liste von (pfad, hoechste
    platznummer): der Pfad nach Platz, und davor - wo sich ein
    Listeneintrag an einem Merkmal erkennen laesst (identities()) - der
    Pfad nach Merkmal. Schluessel, die sich in checkJson nicht schreiben
    lassen, werden uebergangen.
    """
    leaves = []
    # Je Knoten: der Pfad nach Platz, der nach Merkmal ("" solange beide
    # gleich sind) und die hoechste Platznummer in jedem der beiden.
    stack = [(data, "", "", 0, 0, 0)]
    while stack and len(leaves) < MAX_LEAVES:
        node, path, named, index, named_index, depth = stack.pop()
        if isinstance(node, dict):
            for key in reversed(list(node)):
                if _key_ok(key):
                    stack.append((node[key], path + "." + key if path else key,
                                  named + "." + key if named else "",
                                  index, named_index, depth + 1))
        elif isinstance(node, list):
            chosen = identities(node)
            for number in range(len(node) - 1, -1, -1):
                plain = "{0}.{1}".format(path, number) if path else str(number)
                base = named or path
                base_index = named_index if named else index
                if chosen[number]:
                    other = base + ("." if base.endswith("]") else "") + chosen[number]
                    other_index = base_index
                else:
                    other = "{0}.{1}".format(named, number) if named else ""
                    other_index = max(base_index, number)
                stack.append((node[number], plain, other, max(index, number),
                              other_index, depth + 1))
        elif path and node is not None and not isinstance(node, bool):
            paths = [(named, named_index)] if named else []
            leaves.append((paths + [(path, index)], str(node), depth))
    return leaves


def _xml_leaves(root):
    """
    Alle Texte und Attribute einer XML-Antwort als (pfade, wert, tiefe)
    wie bei _json_leaves() - der Pfad in der Schreibweise von
    versioncheck.xml_path(), ohne Namensraeume.
    """
    leaves = []
    # Die Wurzel traegt ihren eigenen Namen als Pfad ("update@version"),
    # ihre Kinder beginnen ohne ihn - so liest es xml_path().
    stack = [(root, versioncheck._without_namespace(root.tag), 0)]
    while stack and len(leaves) < MAX_LEAVES:
        node, path, depth = stack.pop()
        for name, value in sorted(node.attrib.items()):
            leaves.append(([(path + "@" + versioncheck._without_namespace(name), 0)],
                           value, depth + 1))
        if (node.text or "").strip():
            leaves.append(([(path, 0)], node.text, depth))
        for child in reversed(list(node)):
            name = versioncheck._without_namespace(child.tag)
            stack.append((child, name if not depth else path + "/" + name, depth + 1))
    return leaves


def _parsed(text):
    """
    Was fuer eine Antwort das ist: ("json", daten), ("xml", wurzel) oder
    ("text", None). Eine HTML-Seite ist Text - auch ein wohlgeformtes
    Stueck davon ("<table>...</table>", XHTML): ein Pfad durch das Geruest
    einer Seite hielte keinen Umbau aus, und ein Ausdruck mit Anker leistet
    dort mehr.

    @param text die Antwort
    @return (art, daten); daten ist None bei "text"
    """
    head = text.lstrip()[:1]
    if head in ("{", "["):
        try:
            return "json", json.loads(text)
        except ValueError:
            return "text", None
    if head == "<" and not _HTML_START.match(text):
        try:
            root = ElementTree.fromstring(text)
        except ElementTree.ParseError:
            return "text", None
        if versioncheck._without_namespace(root.tag).lower() not in HTML_ROOTS:
            return "xml", root
    return "text", None


def is_volatile(url):
    """
    True, wenn eine Adresse nach einer Datei aussieht, die bei jeder
    Auslieferung neu benannt wird ("app.3f2a1c9e.js").

    @param url vollstaendige Adresse
    """
    try:
        return bool(_HASH_PART.search(urllib.parse.urlsplit(str(url)).path))
    except ValueError:
        return False


def _url_has_version(url, example):
    """True, wenn in der Adresse die bekannte Version oder eine neuere steht."""
    try:
        path = urllib.parse.unquote(urllib.parse.urlsplit(str(url)).path)
    except ValueError:
        return False
    return any(classify(match.group(0), example, dotted="." in match.group(0))
               for match in _TOKEN.finditer(path))


def _document_candidates(document, example):
    """
    Die Vorschlaege aus einem Dokument, gepruefte und nur solche.

    Erst die Pfade (JSON, XML) - sie haengen nicht am Aussehen der
    Antwort -, und nur wo kein Pfad zur bekannten Version fuehrt, die
    Ausdruecke auf dem Rohtext.
    """
    text = document["text"]
    found, seen = [], set()

    def add(specs, where, context):
        key = (specs["json"], specs["xml"], specs["regex"], specs["replace"], specs["pick"])
        if key in seen:
            return False
        result, kind = _check(document, specs, example)
        if not kind:
            return False
        seen.add(key)
        candidate = dict(specs)
        candidate.update({"url": document["url"], "result": result, "match": kind,
                          "role": document["role"], "via": document["via"],
                          "where": where, "context": context, "warning": "",
                          "branch": ""})
        found.append(candidate)
        return True

    kind, data = _parsed(text)
    if kind != "text":
        field = "json" if kind == "json" else "xml"
        rules = []
        for paths, value, depth in (_json_leaves(data) if kind == "json"
                                    else _xml_leaves(data)):
            if len(value) > 400 or not _TOKEN.search(value):
                continue
            rule = _leaf_rule(value, example)
            if rule:
                rules.append((MATCH_ORDER[rule[0]],
                              _platform_order(paths[0][0]),
                              bool(rule[1]), len(value), depth,
                              len(rules), paths, value, rule))
        # Die sichersten zuerst: die bekannte Version vor einer neueren,
        # Windows vor anderen Systemen, der blanke Wert vor dem mit Ausdruck,
        # der kurze vor dem langen, weiter oben vor tiefer unten.
        for (_order, _system, _regex, _length, _depth, _number,
             paths, value, rule) in sorted(rules):
            if len(found) >= MAX_PATHS:
                break
            for path, index in paths:
                specs = {"json": "", "xml": "", "regex": rule[1], "replace": rule[2],
                         "pick": rule[3]}
                specs[field] = path
                add(specs, LIST if index else PATH, versioncheck.short(value, 100))
        if any(candidate["where"] == PATH and candidate["match"] != NEWER
               for candidate in found):
            return found

    cache = {}
    same, newer = _hits(text, example)
    newer_count = 0
    for hit in same + newer:
        if len(found) >= MAX_PER_DOCUMENT:
            break
        if hit[2] == NEWER and newer_count >= MAX_NEWER_PER_DOCUMENT:
            break
        added = False
        for expression, replacement, pick, where in induce(text, hit, example, cache=cache):
            added = add({"json": "", "xml": "", "regex": expression,
                         "replace": replacement, "pick": pick},
                        where, _context(text, hit[0], hit[1])) or added
        if hit[2] == NEWER and added:
            newer_count += 1
    return _branch_variants(document, found, example)


def _branch_variants(document, found, example):
    """
    Zu jedem "hoechste Version"-Vorschlag, der aus dem Zweig des Beispiels
    herausfuehrt, eine Variante, die beim Zweig bleibt.

    Wer 3.13.17 hat und dem Zweig 3.13 folgen will, bekommt von "highest"
    ueber die ganze Seite die 3.16 - richtig ist "die hoechste 3.13.x". Die
    Variante setzt dafuer die ersten Zahlen des Beispiels fest
    ("(3\\.13(?:\\.\\d+)+)" statt der freien Gruppe). Das ist ein
    Ausdruck wie jeder andere und wird wie jeder geprueft; sie steht VOR
    ihrer Vorlage.

    Nur wo das Beispiel mindestens drei Zahlen hat - bei zweien waere der
    "Zweig" die Hauptversion allein -, nur fuer reine Ausdruecke (kein
    Pfad, kein Ersatz) und nur, wenn die Variante nicht weniger als das
    Beispiel liefert.

    @param document das Dokument, auf dem der Vorschlag entstand
    @param found    dessen Vorschlaege
    @param example  die bekannte Version
    @return die Vorschlaege, die Varianten eingefuegt
    """
    wanted = _trimmed(version_numbers(example))
    if len(wanted) < 3:
        return found
    prefix = wanted[:-1]
    capture = "(" + r"\.".join(str(number) for number in prefix) + r"(?:\.\d+)+)"
    result, made = [], 0
    for candidate in found:
        if (made < MAX_BRANCH_VARIANTS and candidate["pick"] == "highest"
                and not candidate["json"] and not candidate["xml"]
                and not candidate["replace"] and candidate["regex"].count(CAPTURE) == 1
                and _trimmed(version_numbers(candidate["result"]))[:len(prefix)] != prefix):
            specs = {"json": "", "xml": "", "replace": "", "pick": "highest",
                     "regex": candidate["regex"].replace(CAPTURE, capture)}
            value, kind = _check(document, specs, example)
            if kind and _trimmed(version_numbers(value))[:len(prefix)] == prefix:
                variant = dict(candidate)
                variant.update(specs)
                variant.update({"result": value, "match": kind,
                                "branch": ".".join(str(number) for number in prefix)})
                result.append(variant)
                made += 1
        result.append(candidate)
    return result


_ROLE_ORDER = {PAGE: 1, FRAME: 2, DATA: 3, SCRIPT: 4}


def _rank(candidate):
    """
    Sortierschluessel: zuerst alles, was nicht an einer Listenposition
    haengt, dann Gewissheit, Haltbarkeit der Adresse, Art der Regel.
    Ein Positionsvorschlag sieht mit "=" sicher aus und meldet doch fuer
    immer den einen Eintrag - er gehoert nicht nach oben.
    """
    return (1 if candidate["where"] == LIST else 0,
            MATCH_ORDER[candidate["match"]],
            1 if candidate["warning"] else 0,
            0 if candidate["where"] == PATH else _ROLE_ORDER.get(candidate["role"], 5),
            WHERE_ORDER[candidate["where"]])


def label(candidate):
    """
    Die Zeile eines Vorschlags fuer eine Liste: Vergleichszeichen (=, ~,
    >), Ergebnis, woher, und die Regel.

    @param candidate ein Eintrag aus analyse()
    @return einzeiliger Text, nur ASCII
    """
    rule = []
    if candidate["json"]:
        rule.append("checkJson " + candidate["json"])
    if candidate["xml"]:
        rule.append("checkXml " + candidate["xml"])
    if candidate["regex"]:
        rule.append("checkRegex " + candidate["regex"])
    if candidate["pick"]:
        rule.append("checkPick " + candidate["pick"])
    text = ", ".join(rule) or "die ganze Antwort"
    if candidate.get("branch"):
        text = "[Zweig {0}] {1}".format(candidate["branch"], text)
    return "{0} {1}  {2}{3}  {4}".format(
        MATCH_SIGN[candidate["match"]], candidate["result"], candidate["role"],
        " (!)" if candidate["warning"] else "", text)


def require_searchable(example):
    """
    Die bekannte Version, bereinigt - oder ein Fehler, wenn sich mit ihr
    nicht suchen laesst.

    @param example bekannte Version
    @return die Version ohne Leerraum am Rand
    @throws CheckError bei weniger als zwei Zahlen
    """
    example = str(example or "").strip()
    if len(version_numbers(example)) < 2:
        raise CheckError(
            "Mit '{0}' laesst sich nicht suchen: gebraucht wird eine Version aus "
            "mindestens zwei Zahlen (3.72.0). Eine einzelne Zahl steht auf jeder "
            "Seite an hundert Stellen.".format(example))
    return example


def analyse(documents, example):
    """
    Sucht in den Dokumenten nach der bekannten Version und bildet die
    Regeln, die zu ihr fuehren.

    @param documents Ergebnis von collect() - oder eines anderen Sammlers,
                     der dicts mit url, text, role, via, bytes liefert
    @param example   bekannte Version, z. B. aus probe.json
    @return (vorschlaege, hinweise). Jeder Vorschlag ist ein dict mit
            url, json, xml, regex, replace, pick (die Felder der Regel),
            result (was die Regel heute liefert), match (SAME, SHORT,
            NEWER), role, via, where, context, warning. Sortiert: sichere
            zuerst.
    @throws CheckError wenn die Version nicht suchbar ist
    """
    example = require_searchable(example)
    limit = ofwhttp.MAX_TEXT_BYTES
    candidates, notes = [], []
    known = False
    for document in documents:
        if document["bytes"] > limit:
            document["note"] = "zu gross fuer die Pruefung"
            if any(_hits(document["text"], example)):
                notes.append(
                    "Die Version steht auch in {0}, die Antwort ist aber groesser als "
                    "{1} KB - so viel liest \"Versionen pruefen\" nicht.".format(
                        document["url"], limit // 1024))
            continue
        if document["role"] != PAGE and _url_has_version(document["url"], example):
            document["note"] = "Version in der Adresse"
            continue
        known = known or bool(_hits(document["text"], example)[0])
        found = _document_candidates(document, example)
        for candidate in found:
            warnings = []
            if candidate["role"] != PAGE and is_volatile(candidate["url"]):
                warnings.append(WARN_VOLATILE)
            if candidate["where"] == LIST:
                warnings.append(WARN_POSITION)
            candidate["warning"] = " ".join(warnings)
        document["note"] = "{0} Vorschlag/Vorschlaege".format(len(found)) if found else ""
        candidates += found
    candidates.sort(key=_rank)
    candidates = candidates[:MAX_CANDIDATES]
    extensions = _extensions(documents, example, limit)

    kinds = {candidate["match"] for candidate in candidates}
    if NEWER in kinds and kinds & {SAME, SHORT}:
        notes.insert(0, (
            "Gefunden wurde die bekannte Version {0} UND eine neuere. Ist {0} "
            "veraltet, steht sie auf der Seite nur noch als fruehere Fassung - dann "
            "einen Vorschlag mit \">\" waehlen, sonst meldet die Regel fuer immer "
            "die alte.".format(example)))
    elif kinds == {NEWER} and known:
        notes.insert(0, (
            "Die bekannte Version {0} steht auf der Seite, aber neben neueren (eine "
            "Liste oder ein Archiv). Ein Ausdruck, der nur ihre Zeile trifft, meldete "
            "fuer immer diese; die Vorschlaege lesen deshalb die neueste. Am Ergebnis "
            "jedes Vorschlags pruefen, ob das die Version ist, die die Seite im "
            "Browser zeigt.".format(example)))
    elif kinds == {NEWER}:
        notes.insert(0, (
            "Die bekannte Version {0} steht nirgends, wohl aber eine neuere - "
            "vermutlich ist ein Update faellig. Am Ergebnis jedes Vorschlags "
            "pruefen, ob das die Version ist, die die Seite im Browser zeigt."
            .format(example)))
    elif not candidates:
        notes.insert(0, (
            "Die Version {0} steht weder auf der Seite noch in dem, was sie "
            "nachlaedt ({1} Dokument(e) gelesen). Moeglich: die Seite zeigt eine "
            "andere Version oder schreibt sie anders als die Datei (dann die "
            "Schreibweise der Seite als Beispiel eintragen), sie setzt die Adresse "
            "ihrer Daten erst im Browser zusammen, oder sie verschluesselt ihren "
            "Inhalt.".format(example, len(documents))))
    if len(extensions) >= BRANCH_LIKE:
        notes.insert(0, (
            "'{0}' ist vermutlich ein Zweig und keine Version: auf der Seite stehen {1} "
            "verschiedene Versionen, die so beginnen (zum Beispiel {2}). Mit einem solchen "
            "Beispiel passen alte Eintraege als \"=\" - eine vollstaendige Version "
            "eintragen, etwa {3}.".format(example, len(extensions), ", ".join(extensions[:3]),
                                          extensions[-1])))
    return candidates, notes


def _extensions(documents, example, limit):
    """
    Die verschiedenen Versionen in den Dokumenten, die mit den Zahlen des
    Beispiels beginnen und laenger sind - bei einem Beispiel, das nur ein
    Zweig ist ("3.13"), sind das alle Versionen dieses Zweigs.

    @param documents die Dokumente aus collect()
    @param example   die bekannte Version
    @param limit     Dokumente ueber dieser Groesse werden uebergangen
    @return Liste der Versionen, nach Zahlen sortiert, hoechstens 200
    """
    wanted = _trimmed(version_numbers(example))
    found = {}
    for document in documents:
        if document["bytes"] > limit:
            continue
        for match in itertools.islice(_TOKEN.finditer(document["text"]), 20000):
            token = match.group(0)
            numbers = version_numbers(token)
            if ("." in token and len(numbers) > len(wanted)
                    and numbers[:len(wanted)] == wanted):
                found[numbers] = token
                if len(found) >= 200:
                    break
    return [found[numbers] for numbers in sorted(found)]


def search(start_url, example, cfg=None, fetch=None, cancel=None, progress=None):
    """
    Sammeln und auswerten in einem: die Vorschlaege zu einer Seite.

    @param start_url Adresse der Seite, auf der die Version zu sehen ist
    @param example   bekannte Version
    @param cfg       Konfiguration fuer ofwhttp; None = laden
    @param fetch     siehe collect()
    @param cancel    siehe collect()
    @param progress  siehe collect()
    @return dict mit candidates, notes und documents (url, role, bytes,
            note, via - ohne den Text)
    @throws CheckError wenn die Seite nicht lesbar oder die Version nicht
            suchbar ist
    """
    example = require_searchable(example)
    documents, notes = collect(start_url, cfg=cfg, fetch=fetch, cancel=cancel,
                               progress=progress)
    candidates, more = analyse(documents, example)
    return {"candidates": candidates, "notes": more + notes,
            "documents": [{key: document[key]
                           for key in ("url", "role", "bytes", "note", "via")}
                          for document in documents]}


# ---------------------------------------------------------------------
# Kommandozeile
# ---------------------------------------------------------------------

def main(argv):
    """
    Kommandozeile: die Vorschlaege zu einer Adresse oder einem Produkt.

    @param argv Argumente wie sys.argv: <adresse> <version> oder
                <produkt-id> [version]
    @return 0 mit Vorschlaegen, 1 ohne oder bei einem Fehler, 2 bei falschem Aufruf
    """
    arguments = argv[1:]
    if not arguments:
        print("Aufruf: versionsearch.py <adresse> <version>\n"
              "        versionsearch.py <produkt-id> [version]")
        return 2
    target = arguments[0]
    example = arguments[1] if len(arguments) > 1 else ""
    try:
        if "://" not in target:
            import probe
            source = versioncheck.read_source(target)
            example = example or str(probe.read_probe(target).get("version") or "")
            target = (source.get("checkUrl") or "").strip()
            if not target:
                print("FEHLER: Fuer dieses Produkt ist keine checkUrl eingetragen.")
                return 1
        result = search(target, example)
    except CheckError as exc:
        print("FEHLER: " + str(exc))
        return 1
    print("Seite: {0}\nBeispiel: {1}\n".format(target, example))
    for document in result["documents"]:
        print("  {0:7s} {1:>8d}  {2}  {3}".format(
            document["role"], document["bytes"], document["url"], document["note"]))
    print()
    for candidate in result["candidates"]:
        print(label(candidate))
        print("      checkUrl " + candidate["url"])
        if candidate["replace"]:
            print("      checkReplace " + candidate["replace"])
        if candidate["warning"]:
            print("      (!) " + candidate["warning"])
    for note in result["notes"]:
        print("\nHinweis: " + note)
    return 0 if result["candidates"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
