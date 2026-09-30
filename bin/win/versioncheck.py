#!/usr/bin/env python3
"""
versioncheck.py - fragt beim Hersteller nach, welche Version aktuell ist.

Beantwortet die eine Frage, die sich bei jedem Blick auf die Produktliste
stellt: Gibt es inzwischen etwas Neueres? Geholt wird nur die Versions-
angabe, nicht die Datei - das bleibt fetch.py.

Konfiguriert wird das je Produkt in product.toml:

    [source]
    checkUrl   = "https://product-details.mozilla.org/1.0/firefox_versions.json"
    checkJson  = "LATEST_FIREFOX_VERSION"
    checkRegex = ""

  checkUrl    Adresse, die eine maschinenlesbare Auskunft liefert. Fehlt
              sie, ist die Pruefung fuer dieses Produkt schlicht aus.
  checkJson   Pfad in der JSON-Antwort, in Punktschreibweise. Eine Zahl
              als Abschnitt greift in eine Liste: "assets.0.name".
              Fehlt der Schluessel, gilt die Antwort als Rohtext.
  checkXml    dasselbe fuer XML, mit Schraegstrichen und ohne
              Namensraeume: "entry/properties/Version", oder mit
              abschliessendem "@name" ein Attribut. Schliesst checkJson
              aus - eine Antwort ist entweder das eine oder das andere.
              YAML hat keinen eigenen Schluessel: dafuer gibt es in der
              Standardbibliothek keinen Leser, und ein verankerter
              checkRegex auf dem Rohtext leistet dasselbe.
  checkRegex  Zieht Gruppe 1 aus dem Ergebnis, etwa "v?([0-9.]+)" fuer
              GitHub-Tags oder "([0-9.]+)" fuer "140.16.0esr".
  checkReplace  Baut den Treffer um, Schreibweise wie bei re.sub: \\1 und
              \\2 stehen fuer die Klammergruppen. Fuer Faelle, in denen
              das Stoerende mitten in der Nummer steht -
              "2.55.0.windows.5" wird mit
              checkRegex = "(\\d+(?:\\.\\d+)*)\\.windows\\.(\\d+)" und
              checkReplace = "\\1.\\2" zu "2.55.0.5".

Dieselbe Technik ermittelt auch die Download-Adresse, wenn sie eine
Versionsnummer enthaelt und deshalb mit jedem Release veraltet:

  urlPage     Wo die Adresse steht. Leer = dieselbe Antwort wie checkUrl,
              dann kostet das keine zusaetzliche Anfrage. {version} steht
              fuer die Herstellerversion aus der Pruefung - fuer
              Verzeichnislisten wie ".../stable/7.4/{version}/".
  urlRegex    Gruppe 1 ist die Adresse. Ist er gesetzt, gilt [source] url
              nicht mehr - siehe resolve_download().
  urlPick     "first" (Vorgabe) oder "highest": unter allen Treffern der
              mit der hoechsten Versionsnummer, fuer Seiten, die mehrere
              Versionen auflisten.

Woher man die Adresse bekommt, steht in howto.md. Drei Fundstellen sind
eingebaut, weil keine davon alles kennt: der Katalog
EUCPilots/evergreen-apps (Feld Get.Update.Uri), die GitHub-Releases-API
(bei einer github.com-Adresse in [source] url ohne jede Anfrage
ableitbar) und die Chocolatey-Gemeinschaftspakete - deren OData-Antwort
ist XML, und deren automatic/<paket>/update.ps1 nennt mitunter die
Auskunft des Herstellers selbst.

Das Ergebnis liegt in products/<id>/check.json, damit es auch auf einem
Rechner ohne Internet sichtbar bleibt: geprueft wird auf dem Staging-
System, angesehen auf beiden.

Aufruf:
    python bin\\win\\versioncheck.py                # alle mit checkUrl
    python bin\\win\\versioncheck.py firefox 7zip   # nur diese
    python bin\\win\\versioncheck.py --suche firefox
    python bin\\win\\versioncheck.py --download notepadplusplus
"""

import datetime
import difflib
import html
import json
import os
import re
import sys
import tomllib
import urllib.parse
from xml.etree import ElementTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CHECK_FILE = "check.json"

# Der Katalog, aus dem "Pruefadresse suchen" seine Vorschlaege zieht.
# Fremdes Projekt, bewusst nur als Nachschlagewerk: faellt es aus, kostet
# das Bequemlichkeit und sonst nichts - eingetragen wird die Adresse dann
# von Hand.
EVERGREEN_INDEX = ("https://api.github.com/repos/EUCPilots/evergreen-apps"
                   "/contents/Manifests")
EVERGREEN_RAW = ("https://raw.githubusercontent.com/EUCPilots/evergreen-apps"
                 "/main/Manifests/{0}.json")

# Zwei weitere Fundstellen, weil Evergreen laengst nicht alles kennt -
# TortoiseGit, FileZilla und Sizer fehlen dort zum Beispiel.
GITHUB_RELEASE = "https://api.github.com/repos/{0}/releases/latest"
GITHUB_SEARCH = ("https://api.github.com/search/repositories"
                "?per_page=8&sort=stars&order=desc&q={0}")
CHOCO_API = ("https://community.chocolatey.org/api/v2/Packages()"
             "?$filter=(tolower(Id)%20eq%20'{0}')%20and%20IsLatestVersion")
CHOCO_AU = ("https://raw.githubusercontent.com/chocolatey-community"
            "/chocolatey-packages/master/automatic/{0}/update.ps1")

# Eine Versionsangabe ist kurz. Alles darueber ist etwas anderes - eine
# Fehlerseite, ein Changelog, eine ganze Antwort ohne passenden Pfad.
MAX_VERSION_LENGTH = 60


class CheckError(Exception):
    """Fehler mit einer Meldung, die dem Benutzer weiterhilft."""


# ---------------------------------------------------------------------
# Produktdaten
# ---------------------------------------------------------------------

def product_directory(product_id):
    return os.path.join(ROOT, "products", product_id)


def read_source(product_id):
    """Der [source]-Abschnitt aus product.toml, leer wenn es ihn nicht gibt."""
    path = os.path.join(product_directory(product_id), "product.toml")
    if not os.path.isfile(path):
        raise CheckError("Keine product.toml fuer " + product_id)
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise CheckError("product.toml ist fehlerhaft: " + str(exc))
    return data.get("source", {}) or {}


def has_check_url(product_id):
    """True, wenn fuer dieses Produkt eine Pruefung eingerichtet ist."""
    try:
        return bool((read_source(product_id).get("checkUrl") or "").strip())
    except CheckError:
        return False


# ---------------------------------------------------------------------
# Auswertung der Antwort
# ---------------------------------------------------------------------

def json_path(data, path):
    """
    Folgt einem Pfad in Punktschreibweise. Eine Zahl greift in eine Liste.

    Rueckgabe: der gefundene Wert. Fehlt ein Abschnitt, fliegt CheckError
    mit der Aufzaehlung dessen, was an dieser Stelle zur Auswahl stand -
    das ist beim Einrichten die halbe Miete.
    """
    current = data
    gone = []
    # Leere Abschnitte ueberspringen: ".0" und "0" sollen dasselbe
    # bedeuten. Wer einen Pfad aus der Feldauswahl uebernimmt, hat den
    # fuehrenden Punkt sonst mit drin, und die Meldung "der Abschnitt ''
    # passt nicht" sagt niemandem etwas.
    for part in [t for t in path.split(".") if t]:
        part, conditions = _conditions_split_off(part)
        if conditions:
            if part:
                current = json_path(current, part)
                gone.append(part)
            current = _choose_from_list(current, conditions,
                                        ".".join(gone) or "der Antwort")
            continue
        if isinstance(current, list):
            if not part.isdigit() or int(part) >= len(current):
                raise CheckError(
                    "Der Abschnitt '{0}' von checkJson passt nicht: an dieser "
                    "Stelle steht eine Liste mit {1} Eintraegen.".format(
                        part, len(current)))
            current = current[int(part)]
        elif isinstance(current, dict):
            if part not in current:
                existing = ", ".join(sorted(current)[:12]) or "nichts"
                where = ".".join(gone) if gone else "der Antwort"
                raise CheckError(
                    "checkJson: '{0}' gibt es in {1} nicht.\n"
                    "  Zur Auswahl steht: {2}".format(part, where, existing))
            current = current[part]
        else:
            raise CheckError(
                "checkJson: hinter '{0}' geht es nicht weiter, dort steht "
                "bereits ein einzelner Wert.".format(".".join(gone)))
        gone.append(part)
    return current


def _conditions_split_off(part):
    """
    "Releases[Platform=Windows,Architecture=x64]" ->
    ("Releases", [("Platform", "Windows"), ("Architecture", "x64")]).

    Ohne Klammer bleibt es beim Abschnitt und einer leeren Liste.
    """
    if not part.endswith("]") or "[" not in part:
        return part, []
    name, _, rest = part.partition("[")
    conditions = []
    for pair in rest[:-1].split(","):
        key, _, value = pair.partition("=")
        if key.strip():
            conditions.append((key.strip(), value.strip()))
    return name.strip(), conditions


def _choose_from_list(node, conditions, where):
    """
    Der erste Eintrag einer Liste, auf den alle Bedingungen passen.

    Gebraucht, wo eine Liste mehrere Varianten desselben Dings enthaelt:
    Microsoft nennt unter Edge alle Plattformen in einem Topf, und ohne
    Auswahl bekaeme man den ersten Eintrag - und der ist dort Linux.
    Verglichen wird als Text, Gross- und Kleinschreibung egal.
    """
    if not isinstance(node, list):
        raise CheckError(
            "Eine Auswahl in eckigen Klammern gibt es nur bei einer Liste; "
            "in {0} steht keine.".format(where))
    for entry in node:
        if not isinstance(entry, dict):
            continue
        if all(str(entry.get(key, "")).lower() == value.lower()
               for key, value in conditions):
            return entry
    first = conditions[0][0]
    existing = []
    for entry in node:
        if isinstance(entry, dict) and first in entry:
            value = str(entry[first])
            if value not in existing:
                existing.append(value)
    raise CheckError(
        "Kein Eintrag in {0} passt auf {1}.\n  Fuer '{2}' kommt dort vor: "
        "{3}".format(where,
                     ", ".join(k + "=" + v for k, v in conditions),
                     first, ", ".join(existing[:10]) or "nichts"))


def xml_path(text, path):
    """
    Folgt einem Pfad in einer XML-Antwort. Rueckgabe: der Textinhalt.

    Geschrieben wird mit Schraegstrichen, "Version" oder
    "entry/properties/Version"; ein abschliessendes "@name" liest ein
    Attribut statt des Inhalts.

    **Namensraeume werden ignoriert.** Die Chocolatey-Antwort heisst in
    voller Schoenheit
    "{http://schemas.microsoft.com/ado/2007/08/dataservices}Version" -
    das will niemand in eine product.toml schreiben, und der lokale Name
    ist eindeutig genug. Gesucht wird je Abschnitt der erste Nachkomme
    mit diesem Namen, nicht nur das unmittelbare Kind: "Version" allein
    findet die Stelle also auch dann, wenn drei Ebenen darueber liegen.
    """
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise CheckError(
            "Die Antwort ist kein XML, checkXml laesst sich deshalb nicht "
            "anwenden ({0}).\n  Anfang der Antwort: {1}".format(exc, short(text)))

    attribute = ""
    pure = path.strip()
    if "@" in pure:
        pure, _, attribute = pure.partition("@")

    current = root
    gone = []
    for part in [t for t in pure.replace("//", "/").split("/") if t and t != "."]:
        part, conditions = _conditions_split_off(part)
        next_one = None
        for candidate in current.iter():
            if candidate is current or _without_namespace(candidate.tag) != part:
                continue
            # Die Auswahl vergleicht Attribute: bundle[id=Editor.msi]
            # greift unter vielen gleichnamigen Elementen das richtige.
            if conditions and not all(
                    candidate.attrib.get(key, "").lower() == value.lower()
                    for key, value in conditions):
                continue
            next_one = candidate
            break
        if next_one is None and conditions:
            existing = sorted({k.attrib.get(conditions[0][0], "")
                                for k in current.iter()
                                if _without_namespace(k.tag) == part
                                and conditions[0][0] in k.attrib})
            raise CheckError(
                "checkXml: kein <{0}> mit {1}.\n  Fuer '{2}' kommt dort vor: "
                "{3}".format(part,
                             ", ".join(s + "=" + w for s, w in conditions),
                             conditions[0][0],
                             ", ".join(existing[:10]) or "nichts"))
        if next_one is None and _without_namespace(current.tag) == part and not gone:
            next_one = current          # der Pfad nennt die Wurzel selbst
        if next_one is None:
            where = "/".join(gone) if gone else "der Wurzel <{0}>".format(
                _without_namespace(current.tag))
            children = sorted({_without_namespace(k.tag) for k in current})
            raise CheckError(
                "checkXml: unter {0} gibt es kein <{1}>.\n  Dort steht: {2}".format(
                    where, part, ", ".join(children[:12]) or "nichts"))
        current = next_one
        gone.append(part)

    if attribute:
        if attribute not in current.attrib:
            raise CheckError(
                "checkXml: <{0}> hat kein Attribut '{1}'.\n  Vorhanden: {2}".format(
                    _without_namespace(current.tag), attribute,
                    ", ".join(sorted(current.attrib)) or "keines"))
        return current.attrib[attribute]
    return current.text or ""


def _without_namespace(tag):
    """"{http://...}Version" -> "Version"."""
    return str(tag).rpartition("}")[2]


def values_from(text, checkJson="", checkRegex="", checkReplace="", checkXml=""):
    """
    Macht aus einer Antwort eine Versionszeichenkette.

    Drei Stufen, jede einzeln abschaltbar:

      checkJson     greift in eine JSON-Antwort hinein
      checkXml      dasselbe fuer XML - beides zugleich geht nicht
      checkRegex    findet die Stelle
      checkReplace  baut daraus das Format um, das hier gebraucht wird

    Ohne checkJson und checkXml gilt die Antwort als Rohtext. Das ist
    kein Notbehelf, sondern der Weg fuer YAML und fuer Seiten, die
    einfach eine Zeile ausgeben: Fuer YAML gibt es in der
    Standardbibliothek keinen Leser, ein eigener waere fuer die Aufgabe
    "eine Zeile finden" aber weit ueber dem Ziel. Ein verankerter
    Ausdruck wie 'softwareVersion:\\s*"?([0-9.]+)' leistet dasselbe.

    Die dritte Stufe gibt es, weil Finden manchmal nicht genuegt: Git
    for Windows meldet "2.55.0.windows.5", installiert wird aber
    "2.55.0.5". Mit checkRegex allein waere das nicht auszudruecken -
    das Stoerende steht mitten in der Nummer, nicht am Rand.
    Geschrieben wird der Ersatz wie bei re.sub: \\1 und \\2 stehen fuer
    die Klammergruppen des Ausdrucks.

    Getrennt vom Abruf, damit sich beides einzeln pruefen laesst - der
    Abruf braucht ein Netz, diese Funktion nicht.
    """
    if checkJson and checkXml:
        raise CheckError(
            "checkJson und checkXml zugleich geht nicht - eine Antwort ist "
            "entweder das eine oder das andere.")

    if checkXml:
        raw = xml_path(text, checkXml)
    elif checkJson:
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise CheckError(
                "Die Antwort ist kein JSON, checkJson laesst sich deshalb "
                "nicht anwenden ({0}).\n  Anfang der Antwort: {1}".format(
                    exc, short(text)))
        value = json_path(data, checkJson)
        if isinstance(value, (dict, list)):
            raise CheckError(
                "checkJson '{0}' fuehrt nicht auf einen einzelnen Wert, "
                "sondern auf eine Struktur.".format(checkJson))
        raw = str(value)
    else:
        raw = text

    if checkRegex:
        try:
            match = re.search(checkRegex, raw)
        except re.error as exc:
            raise CheckError("checkRegex ist kein gueltiger Ausdruck: " + str(exc))
        if not match:
            raise CheckError(
                "checkRegex '{0}' passt auf nichts.\n  Durchsucht wurde: "
                "{1}".format(checkRegex, short(raw)))
        if checkReplace:
            try:
                raw = match.expand(checkReplace)
            except (re.error, IndexError) as exc:
                raise CheckError(
                    "checkReplace '{0}' laesst sich nicht anwenden ({1}).\n"
                    "  Der Ausdruck hat {2} Klammergruppe(n); \\1 ist die "
                    "erste.".format(checkReplace, exc, len(match.groups())))
            # Eine Gruppe, die nicht mitgespielt hat, setzt re.expand leer
            # ein - "\1.\2" wird dann zu "2.56.0.". Das ist gewollt nutzbar:
            # Git for Windows schreibt "v2.56.0.windows.1" fuer die Datei
            # 2.56.0, haengt die Zahl also erst ab .windows.2 an. Mit einer
            # optionalen Gruppe laesst sich das ausdruecken; die Punkte, die
            # dabei uebrig bleiben, fallen hier weg.
            raw = re.sub(r"\.{2,}", ".", raw.strip()).strip(".")
        else:
            raw = match.group(1) if match.groups() else match.group(0)
    elif checkReplace:
        raise CheckError(
            "checkReplace braucht ein checkRegex - der Ersatz bezieht sich auf "
            "dessen Klammergruppen.")

    version = raw.strip()
    if not version:
        raise CheckError("Die Antwort enthaelt an dieser Stelle nichts.")
    if "\n" in version or len(version) > MAX_VERSION_LENGTH:
        raise CheckError(
            "Das Ergebnis sieht nicht nach einer Version aus:\n  " + short(version) +
            "\n  Meist fehlt checkJson oder checkRegex.")
    return version


def short(text, length=120):
    """Ein Ausschnitt fuer Fehlermeldungen - einzeilig und begrenzt."""
    cleaned = " ".join(str(text).split())
    if len(cleaned) <= length:
        return cleaned
    return cleaned[:length] + " ..."


# ---------------------------------------------------------------------
# Abruf
# ---------------------------------------------------------------------

def fetch_version(source, cfg=None):
    """
    Die Herstellerversion zu einem [source]-Abschnitt: (version, fehler).

    Die einzige Stelle, die weiss, wie aus einer Quelle eine Versions-
    zeichenkette wird. Kaeme spaeter eine zweite Quelle dazu - etwa eine
    Paketverwaltung statt einer Adresse -, waere das hier eine weitere
    Verzweigung und sonst nirgends eine Aenderung.

    Ohne checkUrl sind beide Rueckgaben leer: nicht eingerichtet ist kein
    Fehler.
    """
    version, error, _text = _version_and_answer(source, cfg)
    return version, error


def _version_and_answer(source, cfg=None):
    """
    Wie fetch_version(), dazu die rohe Antwort: (version, fehler, text).

    Die Antwort braucht resolve_download(), wenn die Download-Adresse in
    derselben Auskunft steht - bei GitHub etwa unter
    assets[].browser_download_url. Ein zweiter Abruf waere dieselbe
    Anfrage noch einmal. text ist None, wenn der Abruf scheiterte.
    """
    url = (source.get("checkUrl") or "").strip()
    if not url:
        return "", "", None
    try:
        text = ofwhttp.get_text(url, cfg=cfg)
    except ofwhttp.DownloadError as exc:
        message = str(exc)
        # Gemessen an TortoiseGit: Die GitHub-Suche findet das
        # Repository, aber dort liegen gar keine Releases - das Projekt
        # veroeffentlicht anderswo. Die 404 sieht sonst aus wie ein
        # Tippfehler in der Adresse.
        if "404" in message and "/releases/latest" in url:
            message += ("\n  Dieses Repository veroeffentlicht keine Releases "
                        "auf GitHub. Manche Projekte\n  spiegeln dort nur den "
                        "Quelltext; dann fuehrt der Weg ueber Chocolatey oder "
                        "die\n  Seite des Herstellers.")
        return "", message, None
    try:
        return values_from(text,
                         (source.get("checkJson") or "").strip(),
                         (source.get("checkRegex") or "").strip(),
                         (source.get("checkReplace") or "").strip(),
                         (source.get("checkXml") or "").strip()), "", text
    except CheckError as exc:
        return "", str(exc), text


# ---------------------------------------------------------------------
# Download-Adresse ermitteln
# ---------------------------------------------------------------------
#
# Eine Adresse mit Versionsnummer veraltet mit jedem Release, und "Von
# URL laden" laedt dann still die alte Datei - gemessen an Notepad++:
# geprueft 8.9.8.1, geladen 8.9.8. Statt die Adresse aus der Version
# zusammenzusetzen - das scheitert an umgeformten Versionen wie Pythons
# 3.13.15150 -, wird sie dort abgelesen, wo der Hersteller sie selbst
# nennt: in der Releases-API, auf der Downloadseite, in einer
# Verzeichnisliste. Ein regulaerer Ausdruck genuegt dafuer, fuer JSON,
# XML und HTML gleichermassen. Seiten, die ihre Links erst per
# JavaScript erzeugen, bleiben aussen vor - dort wird von Hand geladen.

PICK_MODES = ("first", "highest")

# Wie viele Treffer eine Auswertung hoechstens mitliefert. Genug, um im
# Dialog zu sehen, was der Ausdruck faengt, ohne eine Verzeichnisliste
# mit 400 Eintraegen abzubilden.
MAX_MATCHES = 25


def has_download_rule(source):
    """True, wenn die Download-Adresse ermittelt statt fest hinterlegt wird."""
    return bool((source.get("urlRegex") or "").strip())


def download_page(source, version=""):
    """
    Die Adresse, deren Antwort die Download-Adresse enthaelt.

    Leer bei urlPage heisst: dieselbe Antwort wie checkUrl. {version} wird
    durch die Herstellerversion ersetzt; fehlt die, ist das ein Fehler -
    eine Seite mit woertlichem "{version}" gibt es nicht.
    """
    page = (source.get("urlPage") or "").strip()
    if not page:
        page = (source.get("checkUrl") or "").strip()
        if not page:
            raise CheckError(
                "urlRegex ist gesetzt, aber es gibt weder urlPage noch checkUrl - "
                "es ist also nicht bekannt, wo die Adresse stehen soll.")
        return page
    if "{version}" in page:
        if not version:
            raise CheckError(
                "urlPage enthaelt {version}, die Herstellerversion ist aber "
                "unbekannt. Die Versionspruefung (checkUrl) muss dafuer ein "
                "Ergebnis liefern.")
        page = page.replace("{version}", version)
    return page


def version_key(text):
    """
    Die erste Punktzahl in einem Text als Zahlentupel, fuer urlPick =
    "highest". "python-3.13.15-amd64.exe" -> (3, 13, 15). Ohne Zahl ().
    """
    match = re.search(r"\d+(?:\.\d+)+", str(text)) or re.search(r"\d+", str(text))
    return tuple(int(t) for t in match.group(0).split(".")) if match else ()


def _finish_url(raw, page):
    """
    Aus einem Treffer eine vollstaendige Adresse: HTML-Entitaeten (&amp;)
    und JSON-Schreibweisen (\\/) aufloesen, relative Adressen gegen die
    Seite auflegen. Nur http(s) - alles andere ist kein Download.
    """
    text = html.unescape(str(raw).strip()).replace("\\/", "/")
    url = urllib.parse.urljoin(page, text)
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise CheckError("Der Treffer ist keine http(s)-Adresse: " + short(text))
    return url


def evaluate_download(text, source, page=""):
    """
    Wertet urlRegex und urlPick auf einer Antwort aus. Ohne Netz, damit
    sich ein Ausdruck gegen eine einmal geholte Seite beliebig oft
    probieren laesst - so macht es der Dialog beim Tippen.

    Rueckgabe: {"matches": [...], "count": n, "chosen": "...", "url": "...",
    "error": "..."}. "matches" sind die rohen Treffer (Gruppe 1), hoechstens
    MAX_MATCHES; "count" zaehlt alle.
    """
    result = {"matches": [], "count": 0, "chosen": "", "url": "", "error": ""}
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
        pattern = re.compile(expression)
    except re.error as exc:
        result["error"] = "urlRegex ist kein gueltiger Ausdruck: " + str(exc)
        return result

    found = []
    for match in pattern.finditer(text or ""):
        value = match.group(1) if pattern.groups else match.group(0)
        if value and value not in found:
            found.append(value)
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


def github_download_regex(url):
    """
    Ein Vorschlag fuer urlRegex aus einer GitHub-Release-Adresse, "" wenn
    es keine ist.

    Aus ".../releases/download/v8.9.8/npp.8.9.8.Installer.x64.msi" wird
    ein Ausdruck, der in der Antwort der Releases-API das gleichnamige
    Asset der jeweils neuesten Version findet: Punktzahlen im Dateinamen
    werden zu [\\d.]+, die Tag-Nummer ohne Punkte (7-Zip: "26.03" im Tag,
    "2603" im Namen) zu \\d+. Alles andere bleibt woertlich - "x64" bleibt
    "x64", sonst fiele die 32-Bit-Datei mit darunter.

    Nur ein Vorschlag: er wird im Dialog angezeigt und erst mit
    "Uebernehmen" eingetragen.
    """
    parts = urllib.parse.urlparse(str(url or "").strip())
    if not parts.netloc.lower().endswith("github.com"):
        return ""
    pieces = [t for t in parts.path.split("/") if t]
    if len(pieces) < 6 or pieces[2:4] != ["releases", "download"]:
        return ""
    tag, name = pieces[4], urllib.parse.unquote(pieces[-1])
    number = re.search(r"\d+(?:\.\d+)*", tag)
    compact = number.group(0).replace(".", "") if number else ""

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
    return '"browser_download_url":\\s*"([^"]*/' + "".join(out) + ')"'


def resolve_download(source, cfg=None, text=None, version=""):
    """
    Die aktuelle Download-Adresse: (adresse, fehler).

    text: die Antwort von checkUrl, falls schon geholt - dann entfaellt der
    Abruf, solange urlPage leer ist. version: die Herstellerversion fuer
    {version}; fehlt sie und wird sie gebraucht, wird sie erfragt.

    Scheitert es, ist das ein Fehler und kein Anlass, auf [source] url
    auszuweichen: genau dieses stille Ausweichen laedt die alte Version.
    """
    if not has_download_rule(source):
        return "", "urlRegex ist nicht gesetzt."
    page_raw = (source.get("urlPage") or "").strip()
    try:
        if "{version}" in page_raw and not version:
            version, error = fetch_version(source, cfg=cfg)
            if error:
                return "", ("Die Herstellerversion fuer {version} in urlPage war "
                            "nicht zu ermitteln:\n" + error)
        page = download_page(source, version)
    except CheckError as exc:
        return "", str(exc)
    if text is None or page_raw:
        try:
            text = ofwhttp.get_text(page, cfg=cfg, max_bytes=8 * 1024 * 1024,
                                    accept=None)
        except ofwhttp.DownloadError as exc:
            return "", "Die Seite mit der Download-Adresse ist nicht lesbar.\n" + str(exc)
    result = evaluate_download(text, source, page)
    return result["url"], result["error"]


def check(product_id, cfg=None):
    """
    Prueft ein Produkt und schreibt products/<id>/check.json.

    Rueckgabe: das geschriebene dict, oder None wenn keine checkUrl
    hinterlegt ist. Scheitert der Abruf, bleibt die zuletzt bekannte
    Version stehen und der Grund landet in "fehler" - eine Stoerung im
    Netz soll den letzten gueltigen Stand nicht loeschen.
    """
    source = read_source(product_id)
    url = (source.get("checkUrl") or "").strip()
    if not url:
        return None

    version, error, text = _version_and_answer(source, cfg=cfg)
    before = read(product_id)
    data = {
        "version": version or before.get("version", ""),
        "checked_at": datetime.datetime.now().replace(microsecond=0).isoformat(),
        "url": url,
        "error": error,
    }
    # Die Download-Adresse gleich mit, wo es sie zu ermitteln gibt: eine
    # kaputte Regel faellt so hier auf, wo es Internet gibt, und die Liste
    # kann es anzeigen. Wie bei der Version bleibt die zuletzt ermittelte
    # Adresse stehen, wenn es diesmal nicht klappt.
    if has_download_rule(source):
        page = (source.get("urlPage") or "").strip()
        if text is None and not page:
            found, problem = "", ("Die Download-Adresse steht in der Antwort von "
                                  "checkUrl, und die war nicht abrufbar.")
        elif "{version}" in page and not version:
            # Nicht mit der zuletzt bekannten Version weitermachen: das
            # ergaebe genau die alte Adresse, und die Spalte zeigte sie
            # als aktuell an.
            found, problem = "", ("urlPage braucht {version}, und die "
                                  "Versionspruefung ist gescheitert.")
        else:
            found, problem = resolve_download(source, cfg=cfg, text=text,
                                              version=version)
        data["download_url"] = found or before.get("download_url", "")
        data["download_error"] = problem
    write(product_id, data)
    return data


def read(product_id):
    """Das gespeicherte Ergebnis, oder {} wenn es keines gibt."""
    path = os.path.join(product_directory(product_id), CHECK_FILE)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write(product_id, data):
    path = os.path.join(product_directory(product_id), CHECK_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False, sort_keys=True)
        handle.write("\n")
    return path


# ---------------------------------------------------------------------
# Pruefadresse suchen (Evergreen)
# ---------------------------------------------------------------------

def _normal(text):
    """Nur Buchstaben und Ziffern, kleingeschrieben - fuer den Namensabgleich."""
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def evergreen_items(cfg=None):
    """
    Die Namen aller Manifeste im Katalog, ohne Endung.

    Ueber die GitHub-API, weil sie den Ordnerinhalt als JSON liefert. Die
    Antwort ist einige hundert Kilobyte gross, deshalb die angehobene
    Obergrenze.
    """
    try:
        text = ofwhttp.get_text(EVERGREEN_INDEX, cfg=cfg, max_bytes=8 * 1024 * 1024)
    except ofwhttp.DownloadError as exc:
        raise CheckError(
            "Der Katalog EUCPilots/evergreen-apps ist nicht erreichbar.\n" + str(exc))
    try:
        entries = json.loads(text)
    except ValueError:
        raise CheckError("Der Katalog antwortet nicht mit JSON.")
    if not isinstance(entries, list):
        raise CheckError("Der Katalog hat seine Struktur geaendert.")
    names = []
    for entry in entries:
        name = (entry or {}).get("name", "") if isinstance(entry, dict) else ""
        if name.lower().endswith(".json"):
            names.append(name[:-5])
    if not names:
        raise CheckError("Im Katalog stehen keine Manifeste - Struktur geaendert?")
    return sorted(names)


def evergreen_suggestions(names, product_id, product_name="", count=5):
    """
    Die wahrscheinlichsten Manifeste zu einem Produkt.

    Erst die genaue Entsprechung, dann Namen, die einander enthalten
    ("7zip" in "7zipzs"), dann das, was difflib fuer aehnlich haelt.
    Verglichen wird ohne Sonderzeichen: aus "notepadplusplus" und
    "NotepadPlusPlus" wird dieselbe Zeichenkette.

    Die Aehnlichkeitsschwelle von 0.75 ist gemessen, nicht geschaetzt: Bei
    difflibs Vorgabe 0.6 bekam "P-touch Editor" den Vorschlag
    "ProtonAuthenticator", "Sizer" bekam "MSIXHero" und die Defender-
    Produkte bekamen "MicrosoftEdge". Ein falscher Vorschlag ist
    schaedlicher als gar keiner - er wird angeklickt. Was dabei
    durchfaellt, findet das Suchfeld im Dialog.
    """
    wanted = [_normal(product_id)]
    if product_name:
        wanted.append(_normal(product_name))
    wanted = [value for value in wanted if value]

    table = {}
    for name in names:
        table.setdefault(_normal(name), name)

    match = []

    def remember(name):
        if name and name not in match:
            match.append(name)

    for value in wanted:
        remember(table.get(value))
    for value in wanted:
        for key, name in sorted(table.items()):
            if len(value) >= 3 and (value in key or key in value):
                remember(name)
    for value in wanted:
        for key in difflib.get_close_matches(value, sorted(table), count, 0.75):
            remember(table[key])
    return match[:count]


def evergreen_search(names, text):
    """Alle Manifeste, deren Name den Text enthaelt - fuer das Suchfeld."""
    text = _normal(text)
    if not text:
        return list(names)
    return [name for name in names if text in _normal(name)]


def evergreen_manifest(name, cfg=None):
    """Ein Manifest als dict."""
    url = EVERGREEN_RAW.format(name)
    try:
        text = ofwhttp.get_text(url, cfg=cfg, max_bytes=4 * 1024 * 1024)
    except ofwhttp.DownloadError as exc:
        raise CheckError("Das Manifest " + name + " ist nicht lesbar.\n" + str(exc))
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise CheckError("Das Manifest " + name + " ist kein JSON: " + str(exc))
    if not isinstance(data, dict):
        raise CheckError("Das Manifest " + name + " hat eine unerwartete Struktur.")
    return data


def manifest_suggestion(manifest):
    """
    Was ein Manifest zur Pruefung hergibt: (adresse, ausdruck, hinweis).

    Der Katalog kennt zwei Bauarten, beide gemessen:

      "Get": {"Update": {"Uri": "https://product-details.mozilla.org/..."}}
      "Get": {"Uri": "https://api.github.com/repos/.../releases/latest",
              "MatchVersion": "(\\d+(\\.\\d+){1,4}).*"}

    Die zweite ist der GitHub-Fall, und ihr MatchVersion ist genau das,
    was checkRegex tut - deshalb wird es mitgenommen.

    Steht unter Uri statt einer Adresse eine Struktur (mehrere Kanaele,
    etwa Firefox und Firefox ESR), bleibt die Adresse leer und der
    Hinweis zeigt die Rohform. Geraten wird nicht.
    """
    fetch = manifest.get("Get", {})
    if not isinstance(fetch, dict):
        return "", "", "Das Manifest hat keinen Abschnitt Get."

    bottom = fetch.get("Update") if isinstance(fetch.get("Update"), dict) else {}
    value = bottom.get("Uri", fetch.get("Uri"))
    expression = bottom.get("MatchVersion", fetch.get("MatchVersion", ""))
    if not isinstance(expression, str):
        expression = ""

    if isinstance(value, str) and value.strip():
        return value.strip(), expression.strip(), ""
    if value is None:
        existing = ", ".join(sorted(bottom or fetch)) or "nichts"
        return "", "", ("Das Manifest nennt keine Adresse unter Get.Update.Uri oder "
                        "Get.Uri. Vorhanden ist: " + existing)
    return "", "", ("Die Adresse steht dort mehrfach - hier die Rohform:\n"
                    + json.dumps(value, indent=2, ensure_ascii=False)[:2000])


def github_from_url(url):
    """
    "owner/repo" aus einer github.com-Adresse, sonst "".

    Die billigste Fundstelle ueberhaupt: Bei Produkten wie notepadplusplus
    oder git-scm steht in [source] url ohnehin schon eine
    Release-Adresse von GitHub. Daraus ergibt sich die Pruefadresse ohne
    eine einzige Anfrage und ohne Raten.
    """
    try:
        split = urllib.parse.urlparse(str(url))
    except ValueError:
        return ""
    if not split.netloc.lower().endswith("github.com"):
        return ""
    parts = [t for t in split.path.split("/") if t]
    if len(parts) < 2:
        return ""
    return parts[0] + "/" + parts[1]


def github_search(text, cfg=None, count=8):
    """
    Repositories zu einem Namen: [(full_name, sterne, beschreibung)].

    Sortiert nach Sternen, weil der gesuchte Hersteller praktisch immer
    das bekannteste Repository des Namens ist - "TortoiseGit" findet so
    TortoiseGit/TortoiseGit. Die Suche der GitHub-API ist ohne Anmeldung
    auf zehn Anfragen je Minute begrenzt; fuer das Einrichten eines
    Produkts reicht das, fuer einen Sammellauf nicht.
    """
    url = GITHUB_SEARCH.format(urllib.parse.quote(str(text).strip()))
    try:
        response = ofwhttp.get_text(url, cfg=cfg, max_bytes=4 * 1024 * 1024)
    except ofwhttp.DownloadError as exc:
        raise CheckError("Die GitHub-Suche ist nicht erreichbar.\n" + str(exc))
    try:
        data = json.loads(response)
    except ValueError:
        raise CheckError("Die GitHub-Suche antwortet nicht mit JSON.")
    match = []
    for entry in (data.get("items") or [])[:count]:
        if not isinstance(entry, dict):
            continue
        match.append((entry.get("full_name", ""),
                        entry.get("stargazers_count", 0),
                        (entry.get("description") or "")))
    return [t for t in match if t[0]]


def github_settings(full_name):
    """Die vier Schluessel fuer ein GitHub-Repository."""
    return {
        "url": GITHUB_RELEASE.format(full_name),
        "json": "tag_name",
        "xml": "",
        "regex": "v?([0-9.]+)",
        "replace": "",
        "note": ("Der Tag ist bei jedem Projekt anders geschrieben. Nach "
                    "„Adresse pruefen“ steht das Ergebnis da - passt es nicht, "
                    "hilft ein eigener Ausdruck, bei Bedarf mit checkReplace."),
    }


def chocolatey_settings(package):
    """
    Die vier Schluessel fuer ein Chocolatey-Paket.

    Die Antwort ist ein Atom-Feed, deshalb checkXml statt checkJson.
    """
    return {
        "url": CHOCO_API.format(urllib.parse.quote(str(package).strip().lower())),
        "json": "",
        "xml": "entry/properties/Version",
        "regex": "",
        "replace": "",
        "note": ("Das ist die Version des Chocolatey-PAKETS, nicht die des "
                    "Herstellers. Meist dieselbe, gelegentlich einen Tag "
                    "hinterher oder mit angehaengter Paketierungsnummer."),
    }


def chocolatey_probe(package, cfg=None):
    """
    Was Chocolatey fuer dieses Paket meldet: (version, fehler).

    Gleich beim Auswaehlen abgefragt, damit der Paketname sofort
    bestaetigt ist. Das lohnt sich, weil die Schnittstelle einen
    unbekannten Namen nicht mit einem leeren Ergebnis beantwortet,
    sondern mit HTTP 406 - ohne diese Uebersetzung stuende da ein
    Serverfehler statt "den Namen gibt es dort nicht".
    """
    values = chocolatey_settings(package)
    version, error = fetch_version(
        {"checkUrl": values["url"], "checkXml": values["xml"]}, cfg=cfg)
    if error and "406" in error:
        error = ("Unter dem Namen '" + str(package) + "' kennt Chocolatey kein "
                  "Paket.\nDer richtige Name steht in der Adresse auf "
                  "community.chocolatey.org/packages/<name>.")
    return version, error


def chocolatey_au_url(package, cfg=None):
    """
    Die Adresse, an der das AU-Skript eines Chocolatey-Pakets nachsieht.

    Die Gemeinschaftspakete pflegen unter automatic/<package>/update.ps1
    genau die Logik, die hier gesucht wird. Brauchbar ist sie aber nur,
    wenn dort eine maschinenlesbare Adresse steht - bei KeePassXC etwa
    die GitHub-API. Oft ist es eine Downloadseite in HTML, und dann
    liefert diese Funktion nichts: raten wird hier nichts.
    """
    url = CHOCO_AU.format(urllib.parse.quote(str(package).strip().lower()))
    try:
        text = ofwhttp.get_text(url, cfg=cfg, max_bytes=512 * 1024)
    except ofwhttp.DownloadError:
        return "", ("Fuer '" + str(package) + "' gibt es unter automatic/ kein "
                    "update.ps1 - nicht jedes Paket wird automatisch gepflegt.")
    found = []
    for match in re.findall(r"https?://[^\s'\"`]+", text):
        match_url = match.rstrip(".,);")
        if match_url not in found:
            found.append(match_url)
    if not found:
        return "", "Im update.ps1 steht keine Adresse."
    api = [a for a in found if "api." in a or a.endswith((".json", ".xml"))]
    if api:
        return api[0], ""
    return "", ("Das update.ps1 nennt nur Seiten, keine maschinenlesbare "
                "Auskunft:\n  " + "\n  ".join(found[:5]))


def json_selection(text, boundary=40):
    """
    Kandidaten fuer checkJson: (pfad, wert) aus einer JSON-Antwort.

    Nur die obersten Ebenen und nur einfache Werte - genau das, was als
    Versionsangabe in Frage kommt. Damit laesst sich checkJson auswaehlen,
    statt es zu erraten.
    """
    try:
        data = json.loads(text)
    except ValueError:
        return []

    candidates = []

    def collect(node, path, depth):
        # Drei Ebenen reichen: "tag_name" liegt auf der ersten,
        # "assets.0.name" auf der dritten. Tiefer wird es unuebersichtlich,
        # und eine Versionsangabe steckt dort ohnehin nicht.
        if len(candidates) >= boundary or depth > 3:
            return
        if isinstance(node, dict):
            for key in node:
                collect(node[key],
                        path + "." + key if path else key, depth + 1)
        elif isinstance(node, list):
            for number, entry in enumerate(node[:3]):
                # Ohne das "if pfad" entstuende bei einer Liste ganz oben
                # der Pfad ".0" - mit fuehrendem Punkt, und der ist kein
                # Abschnitt.
                collect(entry,
                        "{0}.{1}".format(path, number) if path else str(number),
                        depth + 1)
        elif path and not isinstance(node, bool):
            value = str(node).strip()
            if value and len(value) <= MAX_VERSION_LENGTH:
                candidates.append((path, value))

    collect(data, "", 0)
    return candidates[:boundary]


def xml_selection(text, boundary=40):
    """
    Dasselbe fuer XML: Kandidaten fuer checkXml als (pfad, wert).

    Genommen wird, was einen Textinhalt hat, dazu die Attribute. Der Pfad
    steht in derselben Schreibweise, die xml_path() liest - ohne
    Namensraeume.
    """
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return []

    candidates = []

    def collect(node, path, depth):
        if len(candidates) >= boundary or depth > 5:
            return
        for name, value in sorted(node.attrib.items()):
            value = str(value).strip()
            if path and value and len(value) <= MAX_VERSION_LENGTH:
                candidates.append((path + "@" + name, value))
        content = (node.text or "").strip()
        if path and content and len(content) <= MAX_VERSION_LENGTH:
            candidates.append((path, content))
        seen = {}
        for kind in node:
            name = _without_namespace(kind.tag)
            # Nur der erste gleichnamige Nachbar: ein Feed mit 40 Eintraegen
            # ergaebe sonst 40-mal denselben Pfad.
            if seen.get(name):
                continue
            seen[name] = True
            collect(kind, path + "/" + name if path else name, depth + 1)

    collect(root, "", 0)
    return candidates[:boundary]


# ---------------------------------------------------------------------
# Kommandozeile
# ---------------------------------------------------------------------

def all_products():
    base = os.path.join(ROOT, "products")
    if not os.path.isdir(base):
        return []
    return sorted(name for name in os.listdir(base)
                  if os.path.isfile(os.path.join(base, name, "product.toml")))


def download_report(product_id, cfg=None):
    """
    Was "Von URL laden" fuer dieses Produkt taete - ohne zu laden und ohne
    etwas zu schreiben. Fuer --download auf der Kommandozeile, zum Pruefen
    eines urlRegex. Rueckgabe: (zeilen, alles_in_ordnung).
    """
    try:
        source = read_source(product_id)
    except CheckError as exc:
        return ["FEHLER: " + str(exc)], False
    if not has_download_rule(source):
        url = (source.get("url") or "").strip()
        return ["Kein urlRegex - geladen wird die feste Adresse: " + (url or "(keine)")], True

    lines = []
    version = ""
    if "{version}" in (source.get("urlPage") or ""):
        version, error = fetch_version(source, cfg=cfg)
        lines.append("Herstellerversion fuer {version}: " + (version or "FEHLER " + error))
        if not version:
            return lines, False
    try:
        page = download_page(source, version)
        lines.append("Seite    : " + page)
        text = ofwhttp.get_text(page, cfg=cfg, max_bytes=8 * 1024 * 1024, accept=None)
    except (CheckError, ofwhttp.DownloadError) as exc:
        return lines + ["FEHLER: " + str(exc)], False
    result = evaluate_download(text, source, page)
    lines.append("Antwort  : {0} Zeichen, {1} Treffer".format(len(text), result["count"]))
    for match in result["matches"]:
        lines.append("  " + ("* " if match == result["chosen"] else "  ") + match)
    if result["error"]:
        return lines + ["FEHLER: " + result["error"]], False
    lines.append("Gewaehlt : " + result["chosen"])
    lines.append("Adresse  : " + result["url"])
    try:
        details = ofwhttp.probe_details(result["url"], cfg=cfg)
    except ofwhttp.DownloadError as exc:
        return lines + ["FEHLER beim Nachsehen (nur Kopfzeilen): " + str(exc)], False
    lines.extend(describe_probe(details))
    return lines, not details["type"].startswith("text/html")


def describe_probe(details):
    """Die Kopfprobe einer Download-Adresse als Zeilen - fuer Dialog und --download."""
    # Ohne Abfrageteil: GitHub leitet auf eine signierte Adresse mit
    # mehreren hundert Zeichen Schluesselmaterial weiter, das niemandem
    # etwas sagt. Den Namen der Datei nennt die Zeile darunter.
    target = urllib.parse.urlsplit(details["url"])
    lines = ["Ziel     : " + urllib.parse.urlunsplit(target[:3] + ("", ""))
             + (" (?…)" if target.query else ""),
             "Dateiname: " + (details["name"] or "(nennt der Server nicht)"),
             "Typ      : " + (details["type"] or "?")
             + ("   Groesse: {0:.1f} MB".format(details["size"] / 1048576)
                if details["size"] else "")]
    if details["type"].startswith("text/html"):
        lines.append("WARNUNG: Die Adresse liefert eine Webseite, keine Datei. "
                     "Der Ausdruck trifft vermutlich einen Link auf eine "
                     "Zwischenseite.")
    return lines


def main(argv):
    arguments = argv[1:]

    if arguments and arguments[0] == "--suche":
        if len(arguments) < 2:
            print("Aufruf: versioncheck.py --suche <produkt-id>")
            return 2
        product_id = arguments[1]
        cfg = ofwhttp.load_config()
        try:
            names = evergreen_items(cfg)
            for name in evergreen_suggestions(names, product_id):
                url, expression, note = manifest_suggestion(
                    evergreen_manifest(name, cfg))
                print("{0:30s} {1}".format(name, url or note.splitlines()[0]))
                if expression:
                    print("{0:30s}   checkRegex: {1}".format("", expression))
        except CheckError as exc:
            print("FEHLER: " + str(exc))
            return 1
        return 0

    if arguments and arguments[0] == "--download":
        if len(arguments) < 2:
            print("Aufruf: versioncheck.py --download <produkt-id>")
            return 2
        cfg = ofwhttp.load_config()
        lines, ok = download_report(arguments[1], cfg)
        for line in lines:
            print(line)
        return 0 if ok else 1

    ids = arguments or all_products()
    cfg = ofwhttp.load_config()
    faulty = 0
    checked = 0
    for product_id in ids:
        try:
            result = check(product_id, cfg=cfg)
        except CheckError as exc:
            print("{0:30s} FEHLER: {1}".format(product_id, exc))
            faulty += 1
            continue
        if result is None:
            if arguments:
                print("{0:30s} keine checkUrl hinterlegt".format(product_id))
            continue
        checked += 1
        if result["error"]:
            print("{0:30s} FEHLER: {1}".format(product_id,
                                               short(result["error"])))
            faulty += 1
        else:
            print("{0:30s} {1}".format(product_id, result["version"]))
    print("{0} geprueft, {1} mit Fehler.".format(checked, faulty))
    return 1 if faulty else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
