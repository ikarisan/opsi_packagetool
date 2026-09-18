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
"""

import datetime
import difflib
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

CHECK_DATEI = "check.json"

# Der Katalog, aus dem "Pruefadresse suchen" seine Vorschlaege zieht.
# Fremdes Projekt, bewusst nur als Nachschlagewerk: faellt es aus, kostet
# das Bequemlichkeit und sonst nichts - eingetragen wird die Adresse dann
# von Hand.
EVERGREEN_INDEX = ("https://api.github.com/repos/EUCPilots/evergreen-apps"
                   "/contents/Manifests")
EVERGREEN_ROH = ("https://raw.githubusercontent.com/EUCPilots/evergreen-apps"
                 "/main/Manifests/{0}.json")

# Zwei weitere Fundstellen, weil Evergreen laengst nicht alles kennt -
# TortoiseGit, FileZilla und Sizer fehlen dort zum Beispiel.
GITHUB_RELEASE = "https://api.github.com/repos/{0}/releases/latest"
GITHUB_SUCHE = ("https://api.github.com/search/repositories"
                "?per_page=8&sort=stars&order=desc&q={0}")
CHOCO_API = ("https://community.chocolatey.org/api/v2/Packages()"
             "?$filter=(tolower(Id)%20eq%20'{0}')%20and%20IsLatestVersion")
CHOCO_AU = ("https://raw.githubusercontent.com/chocolatey-community"
            "/chocolatey-packages/master/automatic/{0}/update.ps1")

# Eine Versionsangabe ist kurz. Alles darueber ist etwas anderes - eine
# Fehlerseite, ein Changelog, eine ganze Antwort ohne passenden Pfad.
MAX_VERSION_LAENGE = 60


class CheckError(Exception):
    """Fehler mit einer Meldung, die dem Benutzer weiterhilft."""


# ---------------------------------------------------------------------
# Produktdaten
# ---------------------------------------------------------------------

def produkt_verzeichnis(product_id):
    return os.path.join(ROOT, "products", product_id)


def lies_source(product_id):
    """Der [source]-Abschnitt aus product.toml, leer wenn es ihn nicht gibt."""
    pfad = os.path.join(produkt_verzeichnis(product_id), "product.toml")
    if not os.path.isfile(pfad):
        raise CheckError("Keine product.toml fuer " + product_id)
    try:
        with open(pfad, "rb") as handle:
            daten = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise CheckError("product.toml ist fehlerhaft: " + str(exc))
    return daten.get("source", {}) or {}


def hat_pruefadresse(product_id):
    """True, wenn fuer dieses Produkt eine Pruefung eingerichtet ist."""
    try:
        return bool((lies_source(product_id).get("checkUrl") or "").strip())
    except CheckError:
        return False


# ---------------------------------------------------------------------
# Auswertung der Antwort
# ---------------------------------------------------------------------

def json_pfad(daten, pfad):
    """
    Folgt einem Pfad in Punktschreibweise. Eine Zahl greift in eine Liste.

    Rueckgabe: der gefundene Wert. Fehlt ein Abschnitt, fliegt CheckError
    mit der Aufzaehlung dessen, was an dieser Stelle zur Auswahl stand -
    das ist beim Einrichten die halbe Miete.
    """
    aktuell = daten
    gegangen = []
    # Leere Abschnitte ueberspringen: ".0" und "0" sollen dasselbe
    # bedeuten. Wer einen Pfad aus der Feldauswahl uebernimmt, hat den
    # fuehrenden Punkt sonst mit drin, und die Meldung "der Abschnitt ''
    # passt nicht" sagt niemandem etwas.
    for teil in [t for t in pfad.split(".") if t]:
        teil, bedingungen = _bedingungen_abtrennen(teil)
        if bedingungen:
            if teil:
                aktuell = json_pfad(aktuell, teil)
                gegangen.append(teil)
            aktuell = _liste_auswaehlen(aktuell, bedingungen,
                                        ".".join(gegangen) or "der Antwort")
            continue
        if isinstance(aktuell, list):
            if not teil.isdigit() or int(teil) >= len(aktuell):
                raise CheckError(
                    "Der Abschnitt '{0}' von checkJson passt nicht: an dieser "
                    "Stelle steht eine Liste mit {1} Eintraegen.".format(
                        teil, len(aktuell)))
            aktuell = aktuell[int(teil)]
        elif isinstance(aktuell, dict):
            if teil not in aktuell:
                vorhanden = ", ".join(sorted(aktuell)[:12]) or "nichts"
                wo = ".".join(gegangen) if gegangen else "der Antwort"
                raise CheckError(
                    "checkJson: '{0}' gibt es in {1} nicht.\n"
                    "  Zur Auswahl steht: {2}".format(teil, wo, vorhanden))
            aktuell = aktuell[teil]
        else:
            raise CheckError(
                "checkJson: hinter '{0}' geht es nicht weiter, dort steht "
                "bereits ein einzelner Wert.".format(".".join(gegangen)))
        gegangen.append(teil)
    return aktuell


def _bedingungen_abtrennen(teil):
    """
    "Releases[Platform=Windows,Architecture=x64]" ->
    ("Releases", [("Platform", "Windows"), ("Architecture", "x64")]).

    Ohne Klammer bleibt es beim Abschnitt und einer leeren Liste.
    """
    if not teil.endswith("]") or "[" not in teil:
        return teil, []
    name, _, rest = teil.partition("[")
    bedingungen = []
    for paar in rest[:-1].split(","):
        schluessel, _, wert = paar.partition("=")
        if schluessel.strip():
            bedingungen.append((schluessel.strip(), wert.strip()))
    return name.strip(), bedingungen


def _liste_auswaehlen(knoten, bedingungen, wo):
    """
    Der erste Eintrag einer Liste, auf den alle Bedingungen passen.

    Gebraucht, wo eine Liste mehrere Varianten desselben Dings enthaelt:
    Microsoft nennt unter Edge alle Plattformen in einem Topf, und ohne
    Auswahl bekaeme man den ersten Eintrag - und der ist dort Linux.
    Verglichen wird als Text, Gross- und Kleinschreibung egal.
    """
    if not isinstance(knoten, list):
        raise CheckError(
            "Eine Auswahl in eckigen Klammern gibt es nur bei einer Liste; "
            "in {0} steht keine.".format(wo))
    for eintrag in knoten:
        if not isinstance(eintrag, dict):
            continue
        if all(str(eintrag.get(schluessel, "")).lower() == wert.lower()
               for schluessel, wert in bedingungen):
            return eintrag
    erster = bedingungen[0][0]
    vorhanden = []
    for eintrag in knoten:
        if isinstance(eintrag, dict) and erster in eintrag:
            wert = str(eintrag[erster])
            if wert not in vorhanden:
                vorhanden.append(wert)
    raise CheckError(
        "Kein Eintrag in {0} passt auf {1}.\n  Fuer '{2}' kommt dort vor: "
        "{3}".format(wo,
                     ", ".join(k + "=" + v for k, v in bedingungen),
                     erster, ", ".join(vorhanden[:10]) or "nichts"))


def xml_pfad(text, pfad):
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
        wurzel = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise CheckError(
            "Die Antwort ist kein XML, checkXml laesst sich deshalb nicht "
            "anwenden ({0}).\n  Anfang der Antwort: {1}".format(exc, kurz(text)))

    attribut = ""
    rein = pfad.strip()
    if "@" in rein:
        rein, _, attribut = rein.partition("@")

    aktuell = wurzel
    gegangen = []
    for teil in [t for t in rein.replace("//", "/").split("/") if t and t != "."]:
        teil, bedingungen = _bedingungen_abtrennen(teil)
        naechster = None
        for kandidat in aktuell.iter():
            if kandidat is aktuell or _ohne_namensraum(kandidat.tag) != teil:
                continue
            # Die Auswahl vergleicht Attribute: bundle[id=Editor.msi]
            # greift unter vielen gleichnamigen Elementen das richtige.
            if bedingungen and not all(
                    kandidat.attrib.get(schluessel, "").lower() == wert.lower()
                    for schluessel, wert in bedingungen):
                continue
            naechster = kandidat
            break
        if naechster is None and bedingungen:
            vorhanden = sorted({k.attrib.get(bedingungen[0][0], "")
                                for k in aktuell.iter()
                                if _ohne_namensraum(k.tag) == teil
                                and bedingungen[0][0] in k.attrib})
            raise CheckError(
                "checkXml: kein <{0}> mit {1}.\n  Fuer '{2}' kommt dort vor: "
                "{3}".format(teil,
                             ", ".join(s + "=" + w for s, w in bedingungen),
                             bedingungen[0][0],
                             ", ".join(vorhanden[:10]) or "nichts"))
        if naechster is None and _ohne_namensraum(aktuell.tag) == teil and not gegangen:
            naechster = aktuell          # der Pfad nennt die Wurzel selbst
        if naechster is None:
            wo = "/".join(gegangen) if gegangen else "der Wurzel <{0}>".format(
                _ohne_namensraum(aktuell.tag))
            kinder = sorted({_ohne_namensraum(k.tag) for k in aktuell})
            raise CheckError(
                "checkXml: unter {0} gibt es kein <{1}>.\n  Dort steht: {2}".format(
                    wo, teil, ", ".join(kinder[:12]) or "nichts"))
        aktuell = naechster
        gegangen.append(teil)

    if attribut:
        if attribut not in aktuell.attrib:
            raise CheckError(
                "checkXml: <{0}> hat kein Attribut '{1}'.\n  Vorhanden: {2}".format(
                    _ohne_namensraum(aktuell.tag), attribut,
                    ", ".join(sorted(aktuell.attrib)) or "keines"))
        return aktuell.attrib[attribut]
    return aktuell.text or ""


def _ohne_namensraum(tag):
    """"{http://...}Version" -> "Version"."""
    return str(tag).rpartition("}")[2]


def werte_aus(text, checkJson="", checkRegex="", checkReplace="", checkXml=""):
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
        roh = xml_pfad(text, checkXml)
    elif checkJson:
        try:
            daten = json.loads(text)
        except ValueError as exc:
            raise CheckError(
                "Die Antwort ist kein JSON, checkJson laesst sich deshalb "
                "nicht anwenden ({0}).\n  Anfang der Antwort: {1}".format(
                    exc, kurz(text)))
        wert = json_pfad(daten, checkJson)
        if isinstance(wert, (dict, list)):
            raise CheckError(
                "checkJson '{0}' fuehrt nicht auf einen einzelnen Wert, "
                "sondern auf eine Struktur.".format(checkJson))
        roh = str(wert)
    else:
        roh = text

    if checkRegex:
        try:
            treffer = re.search(checkRegex, roh)
        except re.error as exc:
            raise CheckError("checkRegex ist kein gueltiger Ausdruck: " + str(exc))
        if not treffer:
            raise CheckError(
                "checkRegex '{0}' passt auf nichts.\n  Durchsucht wurde: "
                "{1}".format(checkRegex, kurz(roh)))
        if checkReplace:
            try:
                roh = treffer.expand(checkReplace)
            except (re.error, IndexError) as exc:
                raise CheckError(
                    "checkReplace '{0}' laesst sich nicht anwenden ({1}).\n"
                    "  Der Ausdruck hat {2} Klammergruppe(n); \\1 ist die "
                    "erste.".format(checkReplace, exc, len(treffer.groups())))
        else:
            roh = treffer.group(1) if treffer.groups() else treffer.group(0)
    elif checkReplace:
        raise CheckError(
            "checkReplace braucht ein checkRegex - der Ersatz bezieht sich auf "
            "dessen Klammergruppen.")

    version = roh.strip()
    if not version:
        raise CheckError("Die Antwort enthaelt an dieser Stelle nichts.")
    if "\n" in version or len(version) > MAX_VERSION_LAENGE:
        raise CheckError(
            "Das Ergebnis sieht nicht nach einer Version aus:\n  " + kurz(version) +
            "\n  Meist fehlt checkJson oder checkRegex.")
    return version


def kurz(text, laenge=120):
    """Ein Ausschnitt fuer Fehlermeldungen - einzeilig und begrenzt."""
    gesaeubert = " ".join(str(text).split())
    if len(gesaeubert) <= laenge:
        return gesaeubert
    return gesaeubert[:laenge] + " ..."


# ---------------------------------------------------------------------
# Abruf
# ---------------------------------------------------------------------

def hole_version(source, cfg=None):
    """
    Die Herstellerversion zu einem [source]-Abschnitt: (version, fehler).

    Die einzige Stelle, die weiss, wie aus einer Quelle eine Versions-
    zeichenkette wird. Kaeme spaeter eine zweite Quelle dazu - etwa eine
    Paketverwaltung statt einer Adresse -, waere das hier eine weitere
    Verzweigung und sonst nirgends eine Aenderung.

    Ohne checkUrl sind beide Rueckgaben leer: nicht eingerichtet ist kein
    Fehler.
    """
    url = (source.get("checkUrl") or "").strip()
    if not url:
        return "", ""
    try:
        text = ofwhttp.get_text(url, cfg=cfg)
    except ofwhttp.DownloadError as exc:
        meldung = str(exc)
        # Gemessen an TortoiseGit: Die GitHub-Suche findet das
        # Repository, aber dort liegen gar keine Releases - das Projekt
        # veroeffentlicht anderswo. Die 404 sieht sonst aus wie ein
        # Tippfehler in der Adresse.
        if "404" in meldung and "/releases/latest" in url:
            meldung += ("\n  Dieses Repository veroeffentlicht keine Releases "
                        "auf GitHub. Manche Projekte\n  spiegeln dort nur den "
                        "Quelltext; dann fuehrt der Weg ueber Chocolatey oder "
                        "die\n  Seite des Herstellers.")
        return "", meldung
    try:
        return werte_aus(text,
                         (source.get("checkJson") or "").strip(),
                         (source.get("checkRegex") or "").strip(),
                         (source.get("checkReplace") or "").strip(),
                         (source.get("checkXml") or "").strip()), ""
    except CheckError as exc:
        return "", str(exc)


def pruefe(product_id, cfg=None):
    """
    Prueft ein Produkt und schreibt products/<id>/check.json.

    Rueckgabe: das geschriebene dict, oder None wenn keine checkUrl
    hinterlegt ist. Scheitert der Abruf, bleibt die zuletzt bekannte
    Version stehen und der Grund landet in "fehler" - eine Stoerung im
    Netz soll den letzten gueltigen Stand nicht loeschen.
    """
    source = lies_source(product_id)
    url = (source.get("checkUrl") or "").strip()
    if not url:
        return None

    version, fehler = hole_version(source, cfg=cfg)
    vorher = lies(product_id)
    daten = {
        "version": version or vorher.get("version", ""),
        "geprueft_am": datetime.datetime.now().replace(microsecond=0).isoformat(),
        "url": url,
        "fehler": fehler,
    }
    schreibe(product_id, daten)
    return daten


def lies(product_id):
    """Das gespeicherte Ergebnis, oder {} wenn es keines gibt."""
    pfad = os.path.join(produkt_verzeichnis(product_id), CHECK_DATEI)
    try:
        with open(pfad, "r", encoding="utf-8") as handle:
            daten = json.load(handle)
    except (OSError, ValueError):
        return {}
    return daten if isinstance(daten, dict) else {}


def schreibe(product_id, daten):
    pfad = os.path.join(produkt_verzeichnis(product_id), CHECK_DATEI)
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(daten, handle, indent=2, ensure_ascii=False, sort_keys=True)
        handle.write("\n")
    return pfad


# ---------------------------------------------------------------------
# Pruefadresse suchen (Evergreen)
# ---------------------------------------------------------------------

def _normal(text):
    """Nur Buchstaben und Ziffern, kleingeschrieben - fuer den Namensabgleich."""
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def evergreen_liste(cfg=None):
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
        eintraege = json.loads(text)
    except ValueError:
        raise CheckError("Der Katalog antwortet nicht mit JSON.")
    if not isinstance(eintraege, list):
        raise CheckError("Der Katalog hat seine Struktur geaendert.")
    namen = []
    for eintrag in eintraege:
        name = (eintrag or {}).get("name", "") if isinstance(eintrag, dict) else ""
        if name.lower().endswith(".json"):
            namen.append(name[:-5])
    if not namen:
        raise CheckError("Im Katalog stehen keine Manifeste - Struktur geaendert?")
    return sorted(namen)


def evergreen_vorschlaege(namen, product_id, product_name="", anzahl=5):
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
    gesucht = [_normal(product_id)]
    if product_name:
        gesucht.append(_normal(product_name))
    gesucht = [wert for wert in gesucht if wert]

    tabelle = {}
    for name in namen:
        tabelle.setdefault(_normal(name), name)

    treffer = []

    def merken(name):
        if name and name not in treffer:
            treffer.append(name)

    for wert in gesucht:
        merken(tabelle.get(wert))
    for wert in gesucht:
        for schluessel, name in sorted(tabelle.items()):
            if len(wert) >= 3 and (wert in schluessel or schluessel in wert):
                merken(name)
    for wert in gesucht:
        for schluessel in difflib.get_close_matches(wert, sorted(tabelle), anzahl, 0.75):
            merken(tabelle[schluessel])
    return treffer[:anzahl]


def evergreen_suche(namen, text):
    """Alle Manifeste, deren Name den Text enthaelt - fuer das Suchfeld."""
    text = _normal(text)
    if not text:
        return list(namen)
    return [name for name in namen if text in _normal(name)]


def evergreen_manifest(name, cfg=None):
    """Ein Manifest als dict."""
    url = EVERGREEN_ROH.format(name)
    try:
        text = ofwhttp.get_text(url, cfg=cfg, max_bytes=4 * 1024 * 1024)
    except ofwhttp.DownloadError as exc:
        raise CheckError("Das Manifest " + name + " ist nicht lesbar.\n" + str(exc))
    try:
        daten = json.loads(text)
    except ValueError as exc:
        raise CheckError("Das Manifest " + name + " ist kein JSON: " + str(exc))
    if not isinstance(daten, dict):
        raise CheckError("Das Manifest " + name + " hat eine unerwartete Struktur.")
    return daten


def manifest_vorschlag(manifest):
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
    hole = manifest.get("Get", {})
    if not isinstance(hole, dict):
        return "", "", "Das Manifest hat keinen Abschnitt Get."

    unten = hole.get("Update") if isinstance(hole.get("Update"), dict) else {}
    wert = unten.get("Uri", hole.get("Uri"))
    ausdruck = unten.get("MatchVersion", hole.get("MatchVersion", ""))
    if not isinstance(ausdruck, str):
        ausdruck = ""

    if isinstance(wert, str) and wert.strip():
        return wert.strip(), ausdruck.strip(), ""
    if wert is None:
        vorhanden = ", ".join(sorted(unten or hole)) or "nichts"
        return "", "", ("Das Manifest nennt keine Adresse unter Get.Update.Uri oder "
                        "Get.Uri. Vorhanden ist: " + vorhanden)
    return "", "", ("Die Adresse steht dort mehrfach - hier die Rohform:\n"
                    + json.dumps(wert, indent=2, ensure_ascii=False)[:2000])


def github_aus_adresse(url):
    """
    "owner/repo" aus einer github.com-Adresse, sonst "".

    Die billigste Fundstelle ueberhaupt: Bei Produkten wie notepadplusplus
    oder git-scm steht in [source] url ohnehin schon eine
    Release-Adresse von GitHub. Daraus ergibt sich die Pruefadresse ohne
    eine einzige Anfrage und ohne Raten.
    """
    try:
        zerlegt = urllib.parse.urlparse(str(url))
    except ValueError:
        return ""
    if not zerlegt.netloc.lower().endswith("github.com"):
        return ""
    teile = [t for t in zerlegt.path.split("/") if t]
    if len(teile) < 2:
        return ""
    return teile[0] + "/" + teile[1]


def github_suche(text, cfg=None, anzahl=8):
    """
    Repositories zu einem Namen: [(voll_name, sterne, beschreibung)].

    Sortiert nach Sternen, weil der gesuchte Hersteller praktisch immer
    das bekannteste Repository des Namens ist - "TortoiseGit" findet so
    TortoiseGit/TortoiseGit. Die Suche der GitHub-API ist ohne Anmeldung
    auf zehn Anfragen je Minute begrenzt; fuer das Einrichten eines
    Produkts reicht das, fuer einen Sammellauf nicht.
    """
    url = GITHUB_SUCHE.format(urllib.parse.quote(str(text).strip()))
    try:
        antwort = ofwhttp.get_text(url, cfg=cfg, max_bytes=4 * 1024 * 1024)
    except ofwhttp.DownloadError as exc:
        raise CheckError("Die GitHub-Suche ist nicht erreichbar.\n" + str(exc))
    try:
        daten = json.loads(antwort)
    except ValueError:
        raise CheckError("Die GitHub-Suche antwortet nicht mit JSON.")
    treffer = []
    for eintrag in (daten.get("items") or [])[:anzahl]:
        if not isinstance(eintrag, dict):
            continue
        treffer.append((eintrag.get("full_name", ""),
                        eintrag.get("stargazers_count", 0),
                        (eintrag.get("description") or "")))
    return [t for t in treffer if t[0]]


def github_einstellungen(voll_name):
    """Die vier Schluessel fuer ein GitHub-Repository."""
    return {
        "url": GITHUB_RELEASE.format(voll_name),
        "json": "tag_name",
        "xml": "",
        "regex": "v?([0-9.]+)",
        "replace": "",
        "hinweis": ("Der Tag ist bei jedem Projekt anders geschrieben. Nach "
                    "„Adresse pruefen“ steht das Ergebnis da - passt es nicht, "
                    "hilft ein eigener Ausdruck, bei Bedarf mit checkReplace."),
    }


def chocolatey_einstellungen(paket):
    """
    Die vier Schluessel fuer ein Chocolatey-Paket.

    Die Antwort ist ein Atom-Feed, deshalb checkXml statt checkJson.
    """
    return {
        "url": CHOCO_API.format(urllib.parse.quote(str(paket).strip().lower())),
        "json": "",
        "xml": "entry/properties/Version",
        "regex": "",
        "replace": "",
        "hinweis": ("Das ist die Version des Chocolatey-PAKETS, nicht die des "
                    "Herstellers. Meist dieselbe, gelegentlich einen Tag "
                    "hinterher oder mit angehaengter Paketierungsnummer."),
    }


def chocolatey_probe(paket, cfg=None):
    """
    Was Chocolatey fuer dieses Paket meldet: (version, fehler).

    Gleich beim Auswaehlen abgefragt, damit der Paketname sofort
    bestaetigt ist. Das lohnt sich, weil die Schnittstelle einen
    unbekannten Namen nicht mit einem leeren Ergebnis beantwortet,
    sondern mit HTTP 406 - ohne diese Uebersetzung stuende da ein
    Serverfehler statt "den Namen gibt es dort nicht".
    """
    werte = chocolatey_einstellungen(paket)
    version, fehler = hole_version(
        {"checkUrl": werte["url"], "checkXml": werte["xml"]}, cfg=cfg)
    if fehler and "406" in fehler:
        fehler = ("Unter dem Namen '" + str(paket) + "' kennt Chocolatey kein "
                  "Paket.\nDer richtige Name steht in der Adresse auf "
                  "community.chocolatey.org/packages/<name>.")
    return version, fehler


def chocolatey_au_adresse(paket, cfg=None):
    """
    Die Adresse, an der das AU-Skript eines Chocolatey-Pakets nachsieht.

    Die Gemeinschaftspakete pflegen unter automatic/<paket>/update.ps1
    genau die Logik, die hier gesucht wird. Brauchbar ist sie aber nur,
    wenn dort eine maschinenlesbare Adresse steht - bei KeePassXC etwa
    die GitHub-API. Oft ist es eine Downloadseite in HTML, und dann
    liefert diese Funktion nichts: raten wird hier nichts.
    """
    url = CHOCO_AU.format(urllib.parse.quote(str(paket).strip().lower()))
    try:
        text = ofwhttp.get_text(url, cfg=cfg, max_bytes=512 * 1024)
    except ofwhttp.DownloadError:
        return "", ("Fuer '" + str(paket) + "' gibt es unter automatic/ kein "
                    "update.ps1 - nicht jedes Paket wird automatisch gepflegt.")
    gefunden = []
    for treffer in re.findall(r"https?://[^\s'\"`]+", text):
        adresse = treffer.rstrip(".,);")
        if adresse not in gefunden:
            gefunden.append(adresse)
    if not gefunden:
        return "", "Im update.ps1 steht keine Adresse."
    api = [a for a in gefunden if "api." in a or a.endswith((".json", ".xml"))]
    if api:
        return api[0], ""
    return "", ("Das update.ps1 nennt nur Seiten, keine maschinenlesbare "
                "Auskunft:\n  " + "\n  ".join(gefunden[:5]))


def json_auswahl(text, grenze=40):
    """
    Kandidaten fuer checkJson: (pfad, wert) aus einer JSON-Antwort.

    Nur die obersten Ebenen und nur einfache Werte - genau das, was als
    Versionsangabe in Frage kommt. Damit laesst sich checkJson auswaehlen,
    statt es zu erraten.
    """
    try:
        daten = json.loads(text)
    except ValueError:
        return []

    kandidaten = []

    def sammeln(knoten, pfad, tiefe):
        # Drei Ebenen reichen: "tag_name" liegt auf der ersten,
        # "assets.0.name" auf der dritten. Tiefer wird es unuebersichtlich,
        # und eine Versionsangabe steckt dort ohnehin nicht.
        if len(kandidaten) >= grenze or tiefe > 3:
            return
        if isinstance(knoten, dict):
            for schluessel in knoten:
                sammeln(knoten[schluessel],
                        pfad + "." + schluessel if pfad else schluessel, tiefe + 1)
        elif isinstance(knoten, list):
            for nummer, eintrag in enumerate(knoten[:3]):
                # Ohne das "if pfad" entstuende bei einer Liste ganz oben
                # der Pfad ".0" - mit fuehrendem Punkt, und der ist kein
                # Abschnitt.
                sammeln(eintrag,
                        "{0}.{1}".format(pfad, nummer) if pfad else str(nummer),
                        tiefe + 1)
        elif pfad and not isinstance(knoten, bool):
            wert = str(knoten).strip()
            if wert and len(wert) <= MAX_VERSION_LAENGE:
                kandidaten.append((pfad, wert))

    sammeln(daten, "", 0)
    return kandidaten[:grenze]


def xml_auswahl(text, grenze=40):
    """
    Dasselbe fuer XML: Kandidaten fuer checkXml als (pfad, wert).

    Genommen wird, was einen Textinhalt hat, dazu die Attribute. Der Pfad
    steht in derselben Schreibweise, die xml_pfad() liest - ohne
    Namensraeume.
    """
    try:
        wurzel = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return []

    kandidaten = []

    def sammeln(knoten, pfad, tiefe):
        if len(kandidaten) >= grenze or tiefe > 5:
            return
        for name, wert in sorted(knoten.attrib.items()):
            wert = str(wert).strip()
            if pfad and wert and len(wert) <= MAX_VERSION_LAENGE:
                kandidaten.append((pfad + "@" + name, wert))
        inhalt = (knoten.text or "").strip()
        if pfad and inhalt and len(inhalt) <= MAX_VERSION_LAENGE:
            kandidaten.append((pfad, inhalt))
        gesehen = {}
        for kind in knoten:
            name = _ohne_namensraum(kind.tag)
            # Nur der erste gleichnamige Nachbar: ein Feed mit 40 Eintraegen
            # ergaebe sonst 40-mal denselben Pfad.
            if gesehen.get(name):
                continue
            gesehen[name] = True
            sammeln(kind, pfad + "/" + name if pfad else name, tiefe + 1)

    sammeln(wurzel, "", 0)
    return kandidaten[:grenze]


# ---------------------------------------------------------------------
# Kommandozeile
# ---------------------------------------------------------------------

def alle_produkte():
    basis = os.path.join(ROOT, "products")
    if not os.path.isdir(basis):
        return []
    return sorted(name for name in os.listdir(basis)
                  if os.path.isfile(os.path.join(basis, name, "product.toml")))


def main(argv):
    argumente = argv[1:]

    if argumente and argumente[0] == "--suche":
        if len(argumente) < 2:
            print("Aufruf: versioncheck.py --suche <produkt-id>")
            return 2
        product_id = argumente[1]
        cfg = ofwhttp.load_config()
        try:
            namen = evergreen_liste(cfg)
            for name in evergreen_vorschlaege(namen, product_id):
                adresse, ausdruck, hinweis = manifest_vorschlag(
                    evergreen_manifest(name, cfg))
                print("{0:30s} {1}".format(name, adresse or hinweis.splitlines()[0]))
                if ausdruck:
                    print("{0:30s}   checkRegex: {1}".format("", ausdruck))
        except CheckError as exc:
            print("FEHLER: " + str(exc))
            return 1
        return 0

    ids = argumente or alle_produkte()
    cfg = ofwhttp.load_config()
    fehlerhaft = 0
    geprueft = 0
    for product_id in ids:
        try:
            ergebnis = pruefe(product_id, cfg=cfg)
        except CheckError as exc:
            print("{0:30s} FEHLER: {1}".format(product_id, exc))
            fehlerhaft += 1
            continue
        if ergebnis is None:
            if argumente:
                print("{0:30s} keine checkUrl hinterlegt".format(product_id))
            continue
        geprueft += 1
        if ergebnis["fehler"]:
            print("{0:30s} FEHLER: {1}".format(product_id,
                                               kurz(ergebnis["fehler"])))
            fehlerhaft += 1
        else:
            print("{0:30s} {1}".format(product_id, ergebnis["version"]))
    print("{0} geprueft, {1} mit Fehler.".format(geprueft, fehlerhaft))
    return 1 if fehlerhaft else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
