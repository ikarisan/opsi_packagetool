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
  checkRegex  Zieht Gruppe 1 aus dem Ergebnis, etwa "v?([0-9.]+)" fuer
              GitHub-Tags oder "([0-9.]+)" fuer "140.16.0esr".

Woher man die Adresse bekommt, steht in howto.md - kurz: der oeffentliche
Katalog EUCPilots/evergreen-apps hat je Anwendung ein Manifest, und dessen
Feld Get.Update.Uri ist genau diese Adresse. Die Suche darin macht
evergreen_vorschlaege() weiter unten.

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


def werte_aus(text, checkJson="", checkRegex=""):
    """
    Macht aus einer Antwort eine Versionszeichenkette.

    Getrennt vom Abruf, damit sich beides einzeln pruefen laesst - der
    Abruf braucht ein Netz, diese Funktion nicht.
    """
    if checkJson:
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
        roh = treffer.group(1) if treffer.groups() else treffer.group(0)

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
        return "", str(exc)
    try:
        return werte_aus(text,
                         (source.get("checkJson") or "").strip(),
                         (source.get("checkRegex") or "").strip()), ""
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
