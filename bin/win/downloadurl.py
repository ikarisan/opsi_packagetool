#!/usr/bin/env python3
"""
downloadurl.py - die Download-Adresse eines Produkts ermitteln.

Eine Adresse mit Versionsnummer veraltet mit jedem Release, und "Von URL
laden" laedt dann still die alte Datei - gemessen an Notepad++: geprueft
8.9.8.1, geladen 8.9.8. Statt die Adresse aus der Version
zusammenzusetzen - das scheitert an umgeformten Versionen wie Pythons
3.13.15150 -, wird sie dort abgelesen, wo der Hersteller sie selbst
nennt: in der Releases-API, auf der Downloadseite, in einer
Verzeichnisliste. Ein regulaerer Ausdruck genuegt dafuer, fuer JSON, XML
und HTML gleichermassen. Seiten, die ihre Links erst per JavaScript
erzeugen, bleiben aussen vor - dort wird von Hand geladen.

Die Regel steht in [source] der product.toml:

    urlPage    die Seite, auf der die Adresse steht. Leer = die Antwort
               der Pruefadresse (checkUrl) - bei GitHub liefert die
               Releases-API Version und Adressen in einer Antwort.
               {version} = die Herstellerversion aus der Pruefung.
    urlRegex   der Ausdruck; Gruppe 1 ist die Adresse. Er schaltet die
               Regel ein: ist er gesetzt, gilt [source] url nicht mehr.
    urlPick    first (Vorgabe) oder highest bei mehreren Treffern.

Der einfachste Fall braucht keine Seite: Steht in [source] url selbst
{version}, ist das eine Adressvorlage ("...EditorV11.x64.msi?version=
{version}"). Die Herstellerversion aus der Pruefung wird eingesetzt, und
ob es unter der Adresse eine Datei gibt, sagt die Kopfprobe (fingerprint()):
eine Version, zu der es keinen Download gibt, ist ein Fehler und kein
Grund, still etwas anderes zu laden.

Aufbau des Moduls, von unten nach oben:

    evaluate()   Ausdruck auf einem Text auswerten - ohne Netz.
    fetch_page() die Seite bestimmen und holen.
    resolve()    der EINE Ablauf von der Regel zur Adresse: beides
                 nacheinander. Alle anderen Stellen rufen ihn auf -
                 fetch.py beim Laden, versioncheck.check() beim Pruefen,
                 die Kommandozeile beim Probieren. Nur der Dialog nimmt
                 die beiden Haelften einzeln, weil er die Seite einmal
                 holt und den Ausdruck danach bei jedem Tastendruck
                 auswertet.
    suggest()    ein Vorschlag fuer Seite und Ausdruck aus der bisherigen
                 festen Adresse.
    report()     was "Von URL laden" taete, als Text.

Scheitert das Ermitteln, ist das ein Fehler und kein Anlass, auf
[source] url auszuweichen: genau dieses stille Ausweichen laedt die alte
Version.

Aufruf:
    python bin\\win\\downloadurl.py <produkt-id>     # pruefen, ohne zu laden
"""

import html
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp       # noqa: E402
import regexworker   # noqa: E402
import versioncheck  # noqa: E402

CheckError = versioncheck.CheckError

PICK_MODES = ("first", "highest")

# Wie viele Treffer eine Auswertung hoechstens mitliefert. Genug, um im
# Dialog zu sehen, was der Ausdruck faengt, ohne eine Verzeichnisliste
# mit 400 Eintraegen abzubilden.
MAX_MATCHES = 25

# So viel wird von einer Seite hoechstens gelesen.
MAX_PAGE_BYTES = 8 * 1024 * 1024

# Woher die Seite kommt - fuer Meldungen, die sagen sollen, welches Feld
# gemeint ist.
FROM_PAGE = "urlPage"
FROM_CHECK = "checkUrl"
FROM_URL = "url"

NO_PAGE = ("Es ist nicht bekannt, auf welcher Seite die Download-Adresse steht: "
           "urlPage ist leer, und eine Pruefadresse (checkUrl), deren Antwort "
           "dann gelesen wuerde, gibt es nicht.")


# ---------------------------------------------------------------------
# Die Regel
# ---------------------------------------------------------------------

def is_template(source):
    """
    True, wenn [source] url eine Adressvorlage ist: {version} steht darin,
    und es gibt keinen urlRegex, der eine Seite auswertet.
    """
    return (not (source.get("urlRegex") or "").strip()
            and "{version}" in str(source.get("url") or ""))


def has_rule(source):
    """True, wenn die Download-Adresse ermittelt statt fest hinterlegt wird."""
    return bool((source.get("urlRegex") or "").strip()) or is_template(source)


def effective_page(source):
    """
    Die Seite, auf der die Download-Adresse steht: (adresse, herkunft).

    herkunft ist FROM_PAGE, FROM_CHECK oder "" - leer heisst, es gibt
    keine. {version} ist noch nicht ersetzt. Die einzige Stelle, die
    weiss, dass eine leere urlPage "die Antwort von checkUrl" bedeutet.
    """
    page = (source.get("urlPage") or "").strip()
    if page:
        return page, FROM_PAGE
    page = (source.get("checkUrl") or "").strip()
    return (page, FROM_CHECK) if page else ("", "")


def _numbers(text):
    """Alle Zahlen eines Textes in ihrer Reihenfolge, als Tupel."""
    return tuple(int(t) for t in re.findall(r"\d+", text))


# Vorabfassungen im Dateinamen: "1.4.4rc", "app-2.0-beta", "0.91pre1".
# Gebraucht, wo die Versionszahl gleich ist und nur der Zusatz unterscheidet.
_PRERELEASE = re.compile(
    r"(?i)(?<![a-z])(?:rc|alpha|beta|pre|preview|dev|snapshot|nightly)(?![a-z])"
    r"|\d(?:rc|alpha|beta|pre)(?=\d|[^a-z]|$)")


def version_key(text):
    """
    Der Schluessel, nach dem urlPick = "highest" die Treffer ordnet.

    Gemessen wird am DATEINAMEN, nicht an der ganzen Adresse: in
    "https://10.0.0.1/v1.0/app-12.3.exe" ist 12.3 die Version, weder die
    Adresse des Rechners noch das Verzeichnis davor. Erst wenn der Name
    keine Zahl enthaelt, zaehlt der Pfad davor.

    Zuerst die erste Punktzahl ("python-3.13.15-amd64.exe" -> 3.13.15),
    danach alle Zahlen des Namens. Das Zweite entscheidet, wo es keine
    Punktzahl gibt: "7z2600-x64.exe" und "7z2501-x64.exe" haben beide
    keine, und nach der ersten Zahl allein waeren beide "7" - gewaehlt
    wuerde dann still der erste Treffer statt des hoechsten.

    Bei gleicher Zahl gewinnt die Endfassung: "inkscape-1.4.4rc.msi" und
    "inkscape-1.4.4.msi" haben dieselbe Punktzahl, und ohne diesen Zusatz
    entschiede die Reihenfolge auf der Seite, wer "hoechste" ist.

    @param text ein Treffer von urlRegex: Adresse, Pfad oder Dateiname
    @return ((punktzahl...), endfassung, (alle zahlen...)) - vergleichbar
            mit max(); endfassung ist 0 fuer eine Vorabfassung, sonst 1
    """
    text = str(text)
    path = urllib.parse.urlsplit(text).path if "://" in text else text.split("?", 1)[0]
    name = urllib.parse.unquote(path.rstrip("/").rsplit("/", 1)[-1])
    if not re.search(r"\d", name):
        # Ohne Zahl im Namen ("latest.exe") zaehlt der Pfad davor, bei
        # einem Treffer ohne Adresse der ganze Text.
        name = urllib.parse.unquote(path)
    dotted = re.search(r"\d+(?:\.\d+)+", name)
    return (_numbers(dotted.group(0)) if dotted else (),
            0 if _PRERELEASE.search(name) else 1, _numbers(name))


# Eine JSON-Schreibweise fuer ein einzelnes Zeichen: "\u0026" ist "&".
# PHP und Go schreiben so jedes "&" und "<" in ihren Antworten.
_JSON_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")

# Zeichen, die in einer Adresse stehen bleiben: alles, was dort eine
# Bedeutung hat, und das Prozentzeichen bereits kodierter Stellen.
_URL_SAFE = "%/:?#[]@!$&'()*+,;=-._~"


def _finish_url(raw, page):
    """
    Aus einem Treffer eine vollstaendige, abrufbare Adresse.

    Aufgeloest werden HTML-Entitaeten (&amp;) und JSON-Schreibweisen
    (\\/ und \\u0026), relative Adressen werden gegen die Seite aufgelegt.
    Leerzeichen und Umlaute werden prozentkodiert: ein
    href="Firefox Setup 1.0.exe" ist im Browser gueltig, urllib lehnt die
    Adresse so aber ab ("URL can't contain control characters").

    @param raw  der Treffer, wie er auf der Seite steht
    @param page Adresse der Seite, fuer relative Verweise
    @return die Adresse
    @throws CheckError wenn es keine http(s)-Adresse ist
    """
    text = html.unescape(str(raw).strip()).replace("\\/", "/")
    text = _JSON_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), text)
    url = urllib.parse.urljoin(page, text)
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise CheckError("Der Treffer ist keine http(s)-Adresse: " + versioncheck.short(text))
    # Den Rechnernamen nicht anfassen: dort gelten eigene Regeln (IDN).
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(parts[:2] + tuple(
        urllib.parse.quote(part, safe=_URL_SAFE) for part in parts[2:]))


def _result():
    return {"page": "", "origin": "", "version": "", "text": None,
            "matches": [], "count": 0, "chosen": "", "url": "", "error": ""}


def evaluate(text, source, page=""):
    """
    Wertet urlRegex und urlPick auf einer Antwort aus. Ohne Netz, damit
    sich ein Ausdruck gegen eine einmal geholte Seite beliebig oft
    probieren laesst - so macht es der Dialog beim Tippen.

    Rueckgabe: {"matches": [...], "count": n, "chosen": "...", "url": "...",
    "error": "..."} (und die uebrigen Felder von resolve(), leer).
    "matches" sind die rohen Treffer (Gruppe 1), hoechstens MAX_MATCHES;
    "count" zaehlt alle.
    """
    result = _result()
    result["page"] = page
    expression = (source.get("urlRegex") or "").strip()
    pick = (source.get("urlPick") or "").strip().lower() or "first"
    if not expression:
        # Auch ohne Ausdruck zeigen, wo in der Antwort eine Datei steht -
        # das ist der Ausgangspunkt fuer den ersten Ausdruck.
        result["error"] = "urlRegex ist leer." + near_download(text)
        return result
    if pick not in PICK_MODES:
        result["error"] = ('urlPick = "{0}" gibt es nicht. Moeglich sind: {1}.'
                           .format(pick, ", ".join(PICK_MODES)))
        return result
    try:
        re.compile(expression)
        found = regexworker.matches(expression, text or "")
    except re.error as exc:
        result["error"] = "urlRegex ist kein gueltiger Ausdruck: " + str(exc)
        return result
    except regexworker.RegexError as exc:
        result["error"] = "urlRegex: " + str(exc)
        return result
    result["count"] = len(found)
    result["matches"] = found[:MAX_MATCHES]
    if not found:
        result["error"] = ("urlRegex passt auf nichts in der Antwort von\n  "
                           + (page or "?") + near_download(text))
        return result

    chosen = max(found, key=version_key) if pick == "highest" else found[0]
    result["chosen"] = chosen
    try:
        result["url"] = _finish_url(chosen, page)
    except CheckError as exc:
        result["error"] = str(exc)
    return result


def near_download(text, width=160):
    """
    Ein Ausschnitt um die erste Stelle, an der ".msi" oder ".exe" steht -
    fuer die Meldung "passt auf nichts". Dort sieht man meist, wie die
    Adresse wirklich geschrieben ist. Leer, wenn es keine solche Stelle gibt.
    """
    match = re.search(r"\.(msi|exe|msu|zip)\b", text or "", re.IGNORECASE)
    if not match:
        return ""
    start = max(0, match.start() - width)
    return ("\n  Die erste Datei-Endung in der Antwort steht hier:\n  ..."
            + " ".join(text[start:match.end() + 20].split()) + "...")


# ---------------------------------------------------------------------
# Der Ablauf
# ---------------------------------------------------------------------

def _version_for(source, cfg, version, checked, field):
    """
    Die Herstellerversion fuer ein {version} in field: (version, fehler).

    Ist keine bekannt, wird die Pruefung gefragt - es sei denn, sie ist
    gerade gelaufen (checked) und hat nichts geliefert.
    """
    has_check = bool((source.get("checkUrl") or "").strip())
    if not version and has_check and not checked:
        version, error = versioncheck.fetch_version(source, cfg=cfg)
        if error:
            return "", ("Die Herstellerversion fuer {version} in " + field
                        + " war nicht zu ermitteln:\n" + error)
    if not version:
        # Nicht mit einer frueher bekannten Version weitermachen: das
        # ergaebe genau die alte Adresse.
        return "", (field + " enthaelt {version}, und die Versionspruefung ist "
                    "gescheitert." if has_check else
                    field + " enthaelt {version}. Das ist die Herstellerversion "
                    "aus der Versionspruefung - dafuer muss eine Pruefadresse "
                    "(checkUrl) eingerichtet sein.")
    return version, ""


def resolve_template(source, cfg=None, version="", checked=False):
    """
    Eine Adressvorlage ([source] url mit {version}) mit der Herstellerversion
    ausfuellen. Rueckgabe wie resolve(); eine Seite wird nicht gelesen.
    """
    result = _result()
    result["origin"] = FROM_URL
    version, error = _version_for(source, cfg, version, checked, "url")
    if error:
        result["error"] = error
        return result
    result["version"] = version
    address = str(source.get("url") or "").strip().replace("{version}", version)
    try:
        result["url"] = _finish_url(address, "")
    except CheckError as exc:
        result["error"] = str(exc)
        return result
    result["chosen"] = result["url"]
    result["matches"], result["count"] = [result["url"]], 1
    return result


def fetch_page(source, cfg=None, answer=None, version="", checked=False):
    """
    Bestimmt die Seite, auf der die Adresse steht, und holt sie. Rueckgabe
    wie evaluate(), ausgefuellt sind
      "page"     die gelesene Seite ({version} ersetzt),
      "origin"   FROM_PAGE oder FROM_CHECK,
      "version"  die fuer {version} benutzte Herstellerversion,
      "text"     die Antwort der Seite (None, wenn es nicht so weit kam).
    Ein Fehlschlag steht in "error"; geworfen wird nichts.

    answer und version sind, was eine Versionspruefung schon geholt hat:
    die Antwort von checkUrl und die Version darin. Steht die Adresse in
    derselben Antwort, entfaellt der zweite Abruf.

    checked=True sagt, dass die Versionspruefung gerade gelaufen ist
    (versioncheck.check()): Was sie vergeblich versucht hat, wird dann
    nicht noch einmal angefragt, sondern als Fehler gemeldet.
    """
    result = _result()
    page, origin = effective_page(source)
    result["origin"] = origin
    if not page:
        result["error"] = NO_PAGE
        return result

    if "{version}" in page:
        version, error = _version_for(source, cfg, version, checked, "urlPage")
        if error:
            result["error"] = error
            return result
        page = page.replace("{version}", version)
    result["page"], result["version"] = page, version

    if origin == FROM_CHECK and answer is not None:
        result["text"] = answer
    elif origin == FROM_CHECK and checked:
        result["error"] = ("Die Download-Adresse steht in der Antwort der "
                           "Pruefadresse (checkUrl), und die war nicht abrufbar.")
    else:
        try:
            result["text"] = ofwhttp.get_text(page, cfg=cfg, max_bytes=MAX_PAGE_BYTES,
                                              accept=None)
        except ofwhttp.DownloadError as exc:
            result["error"] = "Die Seite mit der Download-Adresse ist nicht lesbar.\n" + str(exc)
    return result


def resolve(source, cfg=None, answer=None, version="", checked=False):
    """
    Von der Regel zur Adresse: fetch_page(), dann evaluate(). Die Rueckgabe
    traegt die Felder von beiden; ein Fehlschlag steht in "error".
    """
    if not has_rule(source):
        result = _result()
        result["error"] = "Es ist kein urlRegex gesetzt."
        return result
    if is_template(source):
        return resolve_template(source, cfg=cfg, version=version, checked=checked)
    fetched = fetch_page(source, cfg=cfg, answer=answer, version=version, checked=checked)
    if fetched["error"]:
        return fetched
    found = evaluate(fetched["text"], source, fetched["page"])
    found.update(origin=fetched["origin"], version=fetched["version"],
                 text=fetched["text"])
    return found


def fingerprint(url, cfg=None):
    """
    Was beim Hersteller unter einer Download-Adresse liegt, ohne die Datei
    zu laden: (abdruck, fehler).

    abdruck ist {"name": dateiname, "size": bytes} - leer, wenn sich nichts
    feststellen liess. Ein Fehler wird nur bei einem sicheren Befund
    gemeldet: die Adresse gibt es nicht (404, 410), oder sie liefert eine
    Webseite statt einer Datei. Alles andere - eine Zeitueberschreitung,
    ein Server, der Kopfanfragen ablehnt - ist kein Befund; sonst stuende
    wegen einer Stoerung im Netz ein Fehler da, den es nicht gibt.

    Das ist der Beleg dafuer, dass eine gemeldete Version auch wirklich
    zu laden ist, und der Fingerabdruck, an dem sich eine neue Datei unter
    einer Adresse ohne Versionsnummer erkennen laesst.
    """
    try:
        details = ofwhttp.probe_details(url, cfg=cfg)
    except ofwhttp.DownloadError as exc:
        text = str(exc)
        return {}, (text if "(404)" in text or "(410)" in text else "")
    if details["type"].startswith("text/html"):
        return {}, ("Die Adresse liefert eine Webseite statt einer Datei "
                    "(text/html):\n  " + url)
    return {"name": details["name"], "size": details["size"]}, ""


def resolve_url(source, cfg=None):
    """Die aktuelle Download-Adresse: (adresse, fehler) - fuer "Von URL laden"."""
    result = resolve(source, cfg=cfg)
    return result["url"], result["error"]


# ---------------------------------------------------------------------
# Vorschlaege aus der bisherigen festen Adresse
# ---------------------------------------------------------------------

def _github_release(url):
    """("owner/repo", tag, dateiname) einer GitHub-Release-Adresse, sonst None."""
    parts = urllib.parse.urlparse(str(url or "").strip())
    if not versioncheck.is_github_host(parts.hostname):
        return None
    pieces = [t for t in parts.path.split("/") if t]
    if len(pieces) < 6 or pieces[2:4] != ["releases", "download"]:
        return None
    return pieces[0] + "/" + pieces[1], pieces[4], urllib.parse.unquote(pieces[-1])


def github_release_api(url):
    """
    Die Adresse der Releases-API zu einer GitHub-Release-Adresse, "" wenn
    es keine ist. Ihre Antwort nennt Version (tag_name) und die Adressen
    aller Dateien des neuesten Releases.
    """
    release = _github_release(url)
    return versioncheck.GITHUB_RELEASE.format(release[0]) if release else ""


def _same_address(left, right):
    return str(left).strip().rstrip("/").lower() == str(right).strip().rstrip("/").lower()


def github_regex(url):
    """
    Ein Vorschlag fuer urlRegex aus einer GitHub-Release-Adresse, "" wenn
    es keine ist.

    Aus ".../releases/download/v8.9.8/npp.8.9.8.Installer.x64.msi" wird
    ein Ausdruck, der in der Antwort der Releases-API das gleichnamige
    Asset der jeweils neuesten Version findet: Punktzahlen im Dateinamen
    werden zu [\\d.]+, die Tag-Nummer ohne Punkte (7-Zip: "26.03" im Tag,
    "2603" im Namen) zu \\d+. Alles andere bleibt woertlich - "x64" bleibt
    "x64", sonst fiele die 32-Bit-Datei mit darunter.
    """
    release = _github_release(url)
    if not release:
        return ""
    _repo, tag, name = release
    number = re.search(r"\d+(?:\.\d+)*", tag)
    compact = number.group(0).replace(".", "") if number else ""
    return '"browser_download_url":\\s*"([^"]*/' + _name_pattern(name, compact) + ')"'


def _name_pattern(name, compact=""):
    """
    Ein Dateiname als Ausdruck, der auch die naechste Version trifft:
    Punktzahlen werden zu [\\d.]+, die Zahl "compact" (eine Versionsnummer
    ohne Punkte) zu \\d+. Einzelne Zahlen bleiben woertlich - "x64" und
    "win64" sind keine Versionen.
    """
    out = []
    position = 0
    for match in re.finditer(r"\d+(?:\.\d+)+|\d+", name):
        value = match.group(0)
        if "." in value:
            replacement = r"[\d.]+"
        elif compact and len(compact) >= 3 and value == compact:
            replacement = r"\d+"
        else:
            continue
        out.append(re.escape(name[position:match.start()]) + replacement)
        position = match.end()
    out.append(re.escape(name[position:]))
    return "".join(out)


def page_regex(url, text):
    """
    Ein Vorschlag fuer urlRegex aus einer geholten Seite, "" wenn sich
    keiner findet.

    Gesucht wird der Dateiname der festen Adresse - mit beliebiger
    Versionsnummer - dort, wo auf der Seite eine Adresse steht: in einem
    href (mit oder ohne Anfuehrungszeichen, verdichtetes HTML laesst sie
    weg) oder als vollstaendige http(s)-Adresse in Anfuehrungszeichen. Der
    blosse Dateiname in Anfuehrungszeichen genuegt nicht; in JSON steht er
    auch als "name", und das ist keine Adresse.
    """
    name = urllib.parse.unquote(
        urllib.parse.urlparse(str(url or "").strip()).path.rsplit("/", 1)[-1])
    if not name or not text:
        return ""
    pattern = _name_pattern(name)
    for expression in ("href=\"((?:[^\"/]*/)*" + pattern + ")\"",
                       "href='((?:[^'/]*/)*" + pattern + ")'",
                       "href=((?:[^\"'\\s>/]*/)*" + pattern + ")",
                       "\"(https?:(?:[^\"\\s/]*/)*" + pattern + ")\""):
        try:
            if regexworker.matches(expression, text):
                return expression
        except regexworker.RegexError:
            continue
    return ""


def suggest_regex(url, text=""):
    """
    Der Vorschlag fuer urlRegex aus der festen Adresse.

    Ohne text (Seite noch nicht geholt) gibt es nur den Vorschlag fuer
    GitHub-Releases, der die Seite nicht braucht. Mit text zaehlt, was auf
    dieser Seite wirklich etwas trifft; trifft nichts, ist das Ergebnis "".
    """
    github = github_regex(url)
    if not text:
        return github
    if github:
        try:
            if regexworker.matches(github, text):
                return github
        except regexworker.RegexError:
            pass
    return page_regex(url, text)


# ---------------------------------------------------------------------
# Die Dateien einer Seite - zum Auswaehlen im Dialog
# ---------------------------------------------------------------------

# Wo auf einer Seite eine Adresse steht: in der Releases-API von GitHub,
# in einem href (mit oder ohne Anfuehrungszeichen) oder als vollstaendige
# Adresse in Anfuehrungszeichen. Feste, lineare Ausdruecke - deshalb ohne
# regexworker, der die Ausdruecke der Benutzer abschirmt.
_LINK_PATTERNS = tuple(re.compile(expression) for expression in (
    r'"browser_download_url"\s*:\s*"([^"]+)"',
    r'href\s*=\s*"([^"]+)"',
    r"href\s*=\s*'([^']+)'",
    r'href\s*=\s*([^"\'\s>]+)',
    r'"(https?:[^"\s]+)"',
))

# Eine Datei ist, was im letzten Stueck des Pfads eine Endung hat. Die
# Endung braucht einen Buchstaben: ".../tag/2.8.0" ist keine Datei, ".7z"
# schon.
_FILE_NAME = re.compile(r"\.(?=[A-Za-z0-9]{0,11}[A-Za-z])[A-Za-z0-9]{1,12}$")

# Endungen, mit denen das Framework etwas anfangen kann - fuer den Filter
# "nur verwendbare Installer" im Dialog: .msi und .exe fuer die
# Installer-Typen in generate.INSTALLER_TYPES, .msu fuer Windows-Updates,
# .zip, weil "Von URL laden" es auspackt (archive.py). Nicht dabei: .7z
# (zipfile kennt es nicht, und Abhaengigkeiten soll es keine geben) und
# .msix/.appx/.cab (dafuer gibt es keinen Installer-Typ).
INSTALLER_SUFFIXES = (".msi", ".exe", ".msu", ".zip")

# So viele Dateien nennt candidates() hoechstens.
MAX_CANDIDATES = 500


def file_name(url):
    """Der Dateiname einer Adresse: das letzte Stueck des Pfads, dekodiert."""
    path = urllib.parse.urlsplit(str(url or "")).path
    return urllib.parse.unquote(path.rsplit("/", 1)[-1])


def is_installer(name):
    """True, wenn der Dateiname eine Endung aus INSTALLER_SUFFIXES hat."""
    return str(name or "").lower().endswith(INSTALLER_SUFFIXES)


def candidates(text, page=""):
    """
    Alle Dateien, auf die eine Seite verweist - fuer die Liste im Dialog,
    aus der sich ein Ausdruck bilden laesst, wenn die richtige Datei nicht
    die erste ist.

    Die Reihenfolge ist die der Seite, jede Adresse steht einmal darin.
    Relative Adressen werden gegen page aufgeloest; was danach keine
    http(s)-Adresse ist (mailto:, #anker), faellt weg.

    @param text Antwort der Seite
    @param page Adresse der Seite, fuer relative Verweise
    @return [{"url": adresse, "name": dateiname}], hoechstens MAX_CANDIDATES
    """
    found = []
    for pattern in _LINK_PATTERNS:
        for match in pattern.finditer(text or ""):
            found.append((match.start(1), match.group(1)))
    found.sort(key=lambda item: item[0])
    result, seen = [], set()
    for _position, raw in found:
        try:
            url = _finish_url(raw, page)
        except CheckError:
            continue
        name = file_name(url)
        if url in seen or not _FILE_NAME.search(name):
            continue
        seen.add(url)
        result.append({"url": url, "name": name})
        if len(result) >= MAX_CANDIDATES:
            break
    return result


def regex_for_candidate(url, text):
    """
    Der Ausdruck fuer eine in der Liste gewaehlte Datei: derselbe Weg wie
    "Vorschlag einsetzen", nur mit dieser Datei statt der festen Adresse.
    Gespeichert wird so ein Ausdruck und nicht die Position in der Liste -
    die verschiebt sich, sobald der Hersteller eine Datei hinzufuegt.

    @param url  die gewaehlte Adresse (aus candidates())
    @param text Antwort der Seite
    @return (ausdruck, fehler); genau eines von beiden ist leer
    """
    expression = suggest_regex(url, text)
    if expression:
        return expression, ""
    return "", ("Aus dieser Datei laesst sich kein Ausdruck bilden:\n  " + url
                + "\nIhr Name steht auf der Seite nicht so, wie es die "
                "Vorschlaege erkennen (href, \"https://...\" oder die "
                "Releases-API von GitHub) - etwa weil hinter dem Dateinamen "
                "noch ein ?... folgt. Dann den Ausdruck von Hand schreiben.")


def has_version_pattern(expression):
    """True, wenn ein Ausdruck eine Versionsnummer offen laesst ([\\d.]+ oder \\d+)."""
    return "[\\d.]+" in str(expression) or "\\d+" in str(expression)


def suggest_page(source):
    """
    Der Vorschlag fuer urlPage, "" wenn es keinen braucht oder keinen gibt.

    Ist [source] url eine GitHub-Release-Adresse, stehen die Adressen in
    der Releases-API dieses Repositorys. Liest die Regel schon genau diese
    Antwort - als urlPage oder weil checkUrl darauf zeigt -, gibt es
    nichts vorzuschlagen.
    """
    api = github_release_api(source.get("url"))
    if not api or _same_address(effective_page(source)[0], api):
        return ""
    return api


def is_github_release_api(page):
    """True fuer eine Adresse der Form api.github.com/repos/<o>/<r>/releases/latest."""
    return bool(re.fullmatch(
        r"https://api\.github\.com/repos/[^/\s]+/[^/\s]+/releases/latest/?",
        str(page or "").strip(), re.IGNORECASE))


def github_check_settings(page):
    """
    Die Schluessel der Versionspruefung fuer eine Releases-API-Adresse:
    {"checkUrl": ..., "checkJson": ..., "checkRegex": ..., "checkXml": "",
    "checkReplace": ""}, {} fuer jede
    andere Seite. Dieselben Werte, die "Pruefadresse suchen" eintraegt.
    """
    if not is_github_release_api(page):
        return {}
    repo = "/".join(str(page).strip().rstrip("/").split("/")[-4:-2])
    settings = versioncheck.github_settings(repo)
    return {"checkUrl": settings["url"], "checkJson": settings["json"],
            "checkRegex": settings["regex"], "checkXml": settings["xml"],
            "checkReplace": settings["replace"]}


# ---------------------------------------------------------------------
# Auskunft ohne zu laden
# ---------------------------------------------------------------------

def describe(result):
    """Das Ergebnis von resolve() oder evaluate() als Zeilen."""
    lines = []
    if result["version"]:
        lines.append("Herstellerversion fuer {version}: " + result["version"])
    if result["page"]:
        lines.append("Seite    : " + result["page"] + (
            "   (Antwort der Pruefadresse, urlPage ist leer)"
            if result["origin"] == FROM_CHECK else ""))
    if result["text"] is not None:
        lines.append("Antwort  : {0} Zeichen, {1} Treffer".format(
            len(result["text"]), result["count"]))
    for match in result["matches"]:
        lines.append("  " + ("* " if match == result["chosen"] else "  ") + match)
    if result["count"] > len(result["matches"]):
        lines.append("    ... und {0} weitere".format(
            result["count"] - len(result["matches"])))
    if result["error"]:
        lines.append("FEHLER: " + result["error"])
    else:
        lines.append("Gewaehlt : " + result["chosen"])
        lines.append("Adresse  : " + result["url"])
    return lines


def describe_probe(details):
    """Die Kopfprobe einer Download-Adresse als Zeilen - fuer Dialog und Kommandozeile."""
    # Ohne Abfrageteil: GitHub leitet auf eine signierte Adresse mit
    # mehreren hundert Zeichen Schluesselmaterial weiter, das niemandem
    # etwas sagt. Den Namen der Datei nennt die Zeile darunter.
    target = urllib.parse.urlsplit(details["url"])
    lines = ["Ziel     : " + urllib.parse.urlunsplit(target[:3] + ("", ""))
             + (" (?...)" if target.query else ""),
             "Dateiname: " + (details["name"] or "(nennt der Server nicht)"),
             "Typ      : " + (details["type"] or "?")
             + ("   Groesse: {0:.1f} MB".format(details["size"] / 1048576)
                if details["size"] else "")]
    if details["type"].startswith("text/html"):
        lines.append("WARNUNG: Die Adresse liefert eine Webseite, keine Datei. "
                     "Der Ausdruck trifft vermutlich einen Link auf eine "
                     "Zwischenseite.")
    if (details["name"] or target.path).lower().endswith(".zip"):
        lines.append("HINWEIS: Die Adresse liefert ein ZIP-Archiv. \"Von URL laden\" "
                     "packt daraus die einzige Datei mit der Endung des Installers "
                     "aus; liegen mehrere darin, waehlt [source] urlUnpack. Was im "
                     "Archiv steckt, zeigt erst das Laden.")
    return lines


def report(product_id, cfg=None):
    """
    Was "Von URL laden" fuer dieses Produkt taete - ohne zu laden und ohne
    etwas zu schreiben. Rueckgabe: (zeilen, alles_in_ordnung).
    """
    try:
        source = versioncheck.read_source(product_id)
    except CheckError as exc:
        return ["FEHLER: " + str(exc)], False
    if not has_rule(source):
        url = (source.get("url") or "").strip()
        return ["Kein urlRegex - geladen wird die feste Adresse: " + (url or "(keine)")], True

    result = resolve(source, cfg=cfg)
    lines = describe(result)
    if result["error"]:
        page = suggest_page(source)
        if page:
            lines.append("Fuer die feste Adresse (url) stehen die Dateien auf: " + page)
        return lines, False
    try:
        details = ofwhttp.probe_details(result["url"], cfg=cfg)
    except ofwhttp.DownloadError as exc:
        return lines + ["FEHLER beim Nachsehen (nur Kopfzeilen): " + str(exc)], False
    lines.extend(describe_probe(details))
    return lines, not details["type"].startswith("text/html")


def main(argv):
    if len(argv) != 2 or argv[1].startswith("-"):
        print("Aufruf: downloadurl.py <produkt-id>")
        return 2
    lines, ok = report(argv[1], ofwhttp.load_config())
    for line in lines:
        print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
