#!/usr/bin/env python3
"""
panel_stand.py - was vorliegt: Projekt, Produkte, Versionen.

Bewusst ohne jede Oberflaeche, wie review.py. Hier steht, WAS der Fall
ist: wie das Projekt heisst, welche Produkte es gibt, welche Version wo
liegt und wie zwei Versionen zueinander stehen. Was damit getan wird,
steht in panel_ablauf.py; wie es aussieht, in opsi_panel.py.

Die Vergleichsfunktionen geben ein Paar (Zeichen, Tag) zurueck. Der Tag
ist der Name einer Einfaerbung in der Produktliste - das Einzige, was
dieses Modul ueber die Anzeige weiss. Es steht hier und nicht im Fenster,
weil derselbe Vergleich auch im kopflosen Betrieb gebraucht wird und weil
er sich so pruefen laesst, ohne dass ein Fenster aufgeht.
"""

import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review as review_mod      # noqa: E402
import versioncheck              # noqa: E402

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

# Das Repository, mit dem gearbeitet wird. Die eine Stelle, an der es
# steht - panel_ablauf.py und opsi_panel.py benutzen stand.ROOT. In den
# Pruefungen wird der Wert auf ein Wegwerfverzeichnis umgebogen; mit
# einer zweiten Kopie in einem anderen Modul liefe die Haelfte davon
# stillschweigend weiter gegen das echte Repository.
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# Praefix der iid im Baum fuer Zeilen, die es nur auf dem Server gibt.
# Damit kollidieren sie nicht mit den lokalen Produkt-IDs.
NUR_SERVER = "@server:"


def load_framework(root=None):
    """framework.toml aus dem Wurzelverzeichnis - Praefix und Depot-Pfad."""
    path = os.path.join(root or ROOT, "framework.toml")
    if not os.path.isfile(path) or tomllib is None:
        return {}
    try:
        with open(path, "rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def product_prefix():
    return (load_framework().get("products", {}).get("prefix") or "").strip()


def depot_path():
    return (load_framework().get("depot", {}).get("path")
            or "/var/lib/opsi/depot").strip()


def projekt_name(root=None):
    """Anzeigename des Projekts mit Rueckfall fuer aeltere Einstellungen."""
    return str(load_framework(root).get("framework", {}).get(
        "name", "opsi-Paketbau")).strip() or "opsi-Paketbau"


def projekt_versionsinfo(root=None, ausfuehren=subprocess.run):
    """Offizielle Framework-Version mit dem Git-Stand der Arbeitskopie."""
    wurzel = root or ROOT
    framework = load_framework(wurzel).get("framework", {})
    name = projekt_name(wurzel)
    version = str(framework.get(
        "version", "unbekannt")).strip() or "unbekannt"
    try:
        revision = ausfuehren(
            ["git", "-C", wurzel, "rev-parse", "--short=9", "HEAD"],
            capture_output=True, text=True, check=False).stdout.strip()
        if not revision:
            return name + " v" + version + "\nGit-Stand nicht verfuegbar."
        dirty = ausfuehren(
            ["git", "-C", wurzel, "status", "--porcelain"],
            capture_output=True, text=True, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return name + " v" + version + "\nGit-Stand nicht verfuegbar."
    text = "{0} v{1}-{2}".format(name, version, revision)
    return text + ("\nArbeitsbaum enthaelt lokale Aenderungen." if dirty else "")


def format_zeit(zeitstempel):
    """Sekunden seit Epoche als kurzes Datum. 0 bedeutet unbekannt."""
    if not zeitstempel:
        return ""
    try:
        return time.strftime("%d.%m.%Y %H:%M", time.localtime(float(zeitstempel)))
    except (ValueError, OSError):
        return ""


def normalize_product_version(version):
    """Entfernt Paket-Revisionssuffixe wie '-1' oder '-3' aus einer
    Produktversion, damit '8.9.8-1' und '8.9.8' als dieselbe Version
    gelten."""
    text = str(version or "").strip()
    if not text:
        return ""
    return re.sub(r"-\d+$", "", text)


def versionsanzeige(version, paket):
    """
    Produkt- und Paketversion so, wie opsi sie schreibt: "8.9.8-2".

    Dieselbe Form in "Version lokal" und "Version Server". Frueher stand
    links nur die Produktversion - ein mit --bump neu gebautes, aber noch
    nicht eingespieltes Paket unterschied sich vom Server aber gerade in
    der Paketversion, und die war links nicht zu sehen.

    Leer, wenn keine der beiden bekannt ist; die Aufrufer setzen dann ihr
    eigenes Zeichen. Fehlt nur eine, steht an ihrer Stelle "?".
    """
    version = str(version or "").strip()
    paket = str(paket or "").strip()
    if not version and not paket:
        return ""
    return "{0}-{1}".format(version or "?", paket or "?")


# Die schmalen Vergleichsspalten zwischen zwei Versionsspalten: Zeichen
# und Tag, der die Zelle einfaerbt. Die Staende folgen aufeinander -
# lokal, dann Server, dann Depot -, links soll also nie aelter sein als
# rechts.
V_GLEICH = ("✓", "v_gleich")    # gleich                         gruen
# Ausgefuellte Dreiecke statt ▶/◀: die sind in Segoe UI nur halb so gross
# wie der Haken und gingen in der Liste unter.
V_NEUER = ("⯈", "v_neuer")      # links neuer, rechts steht aus   orange
V_AELTER = ("⯇", "v_aelter")    # links aelter als rechts          rot
V_FEHLT = ("✗", "v_fehlt")      # rechts gar nicht vorhanden       rot
# Nur zwischen "Version lokal" und "Version Server": hochgeladen, aber auf
# dem Server noch nicht gebaut - siehe vergleich_lokal_server().
# U+26ED statt U+2699: das bekannte Zahnrad holt sich Windows fuer
# "Segoe UI" aus Segoe UI Emoji, und bei 11 Punkt sieht es dort aus wie
# eine Blume. U+26ED gibt es nur in Segoe UI Symbol (in Windows
# enthalten) und ist damit immer dasselbe Zahnrad.
V_BAUEN = ("\u26ed", "v_bauen")  # gleich, aber nicht gebaut        orange
V_REIHENFOLGE = {"✗": 0, "⯇": 1, "⯈": 2, "\u26ed": 3, "?": 4, "✓": 5, "": 6}
# server_dist steht zwischen "Version Depot" und "Version dist/", vergleicht
# aber Server gegen dist/ - dist/ haengt nicht in der Kette, sondern wie das
# Depot am Server. Frueher stand das Zeichen in der dist/-Zelle selbst; dort
# konnte es nur so gross sein wie die Versionsnummer daneben, weil Tk eine
# Zelle nur als Ganzes gestaltet, und sah neben den anderen Spalten winzig
# aus.
# hersteller_lokal steht ganz links: der Hersteller ist der Anfang der
# Kette, alles Weitere folgt ihm nach.
V_SPALTEN = ("hersteller_lokal", "lokal_server", "server_depot", "server_dist")


def _version_und_paket(anzeige):
    """ "8.9.8-2" -> ("8.9.8", 2); ohne Paketversion 0."""
    treffer = re.match(r"^(.*)-(\d+)$", anzeige)
    if treffer:
        return treffer.group(1), int(treffer.group(2))
    return anzeige, 0


def vergleich(links, rechts):
    """
    Das Zeichen zwischen zwei Versionsspalten, etwa "Version lokal" und
    "Version Server". Verglichen wird, was in den Spalten steht - Produkt-
    und Paketversion ("8.9.8-2").

      ✓  gleich                                  gruen
      ⯈  links neuer, rechts steht noch aus       orange
      ⯇  links aelter als rechts                  rot
      ✗  rechts gar nicht vorhanden ("-")         rot
      ?  nicht vergleichbar, Version unlesbar

    Leer, solange rechts nichts abgefragt ist ("") oder links nichts
    vorhanden ist. Rueckgabe (zeichen, tag).
    """
    links, rechts = (links or "").strip(), (rechts or "").strip()
    if not rechts or links in ("", "-"):
        return ("", "")
    if rechts == "-":
        return V_FEHLT
    if "?" in links or "?" in rechts:
        return ("?", "")
    links_version, links_paket = _version_und_paket(links)
    rechts_version, rechts_paket = _version_und_paket(rechts)
    ergebnis = compare_versions(links_version, rechts_version)
    if ergebnis == 0:
        # Gleiche Produktversion: dann entscheidet die Paketversion, als
        # Zahl - sonst kaeme -10 vor -9.
        ergebnis = (links_paket > rechts_paket) - (links_paket < rechts_paket)
    if ergebnis > 0:
        return V_NEUER
    if ergebnis < 0:
        return V_AELTER
    return V_GLEICH


def zeilen_markierung(info):
    """
    Die Farbe einer Produktzeile - nur noch fuer Probleme mit den lokalen
    Quellen: ohne Installerdatei oder mit veralteter probe.json laesst
    sich ohnehin nicht bauen.

    Wie die Versionen zueinander stehen, zeigen die farbigen Zeichen in
    den Vergleichsspalten, Zelle fuer Zelle. Eine eingefaerbte ganze Zeile
    haette nur einen der beiden Vergleiche zeigen koennen.
    """
    if info.get("braucht_installer") and info.get("installer") == "fehlt":
        return "missing"
    if info.get("braucht_installer") and info.get("probe") != "aktuell":
        return "stale"
    return ""


def compare_versions(left, right):
    """Vergleicht Produktversionen ohne Paketrevisionssuffixe.

    Rueckgabe: -1, 0, 1 analog zu Python-Comparison.
    """
    left_text = normalize_product_version(left)
    right_text = normalize_product_version(right)
    if not left_text and not right_text:
        return 0
    if not left_text:
        return -1
    if not right_text:
        return 1
    if left_text == right_text:
        return 0

    def key(text):
        parts = []
        for part in re.split(r"[._-]", str(text)):
            if not part:
                continue
            if part.isdigit():
                parts.append((0, int(part)))
            else:
                parts.append((1, part.lower()))
        return tuple(parts)

    left_key = key(left_text)
    right_key = key(right_text)
    if left_key < right_key:
        return -1
    if left_key > right_key:
        return 1
    return 0


def sortier_schluessel(spalte, wert):
    """
    Wonach eine Spalte sortiert wird.

    Textvergleich taugt hier fuer die wenigsten Spalten: "26.10.0" kaeme
    vor "26.8.0". Deshalb je Spalte ein eigener Schluessel.

    Wichtig: je Spalte muss immer derselbe Typ herauskommen, sonst
    scheitert der Vergleich zwischen zwei Zeilen.
    """
    wert = (wert or "").strip()

    if spalte == "installer":
        try:
            return float(wert.split()[0].replace(",", "."))
        except (ValueError, IndexError):
            return -1.0

    if spalte in V_SPALTEN:
        # Nach Zustand: zuerst, was fehlt, zuletzt, was stimmt.
        return V_REIHENFOLGE.get(wert, len(V_REIHENFOLGE))

    if spalte in ("version", "server", "depot", "dist", "hersteller"):
        # (Produktversion, Paketversion): bei gleicher Produktversion
        # entscheidet die Paketversion, und zwar als Zahl - sonst kaeme
        # "-10" vor "-2". Getrennt und nicht aneinandergehaengt, sonst
        # stuende 8.9.8-2 hinter 8.9.8.1-1.
        norm = normalize_product_version(wert)
        paket = re.search(r"-(\d+)$", wert)
        return (tuple(int(t) for t in re.findall(r"\d+", norm)),
                int(paket.group(1)) if paket else 0)

    return wert.lower()


def list_products():
    base = os.path.join(ROOT, "products")
    if not os.path.isdir(base):
        return []
    return sorted(name for name in os.listdir(base)
                  if os.path.isfile(os.path.join(base, name, "product.toml")))


def lade_source(product_id):
    """
    Der [source]-Abschnitt eines Produkts, oder ein leerer.
    Eine kaputte product.toml ist hier kein Abbruchgrund - der Aufrufer
    will nur wissen, um was fuer ein Produkt es sich handelt.
    """
    pfad = os.path.join(ROOT, "products", product_id, "product.toml")
    try:
        with open(pfad, "rb") as handle:
            return tomllib.load(handle).get("source", {}) or {}
    except Exception:  # noqa: BLE001
        return {}


def lade_source_typ(product_id):
    return str(lade_source(product_id).get("type", ""))


def lade_installer_name(product_id):
    """Dateiname aus [source] installer, ohne Verzeichnis."""
    return os.path.basename(str(lade_source(product_id).get("installer", "")))


def dist_verzeichnis(cfg=None):
    """Das lokale Ziel von "Paket abholen" - [local] dist_dir aus config.toml."""
    dist = str(((cfg or {}).get("local", {}) or {}).get("dist_dir") or "dist")
    return dist if os.path.isabs(dist) else os.path.join(ROOT, dist)


def vergleich_lokal_server(lokal, server, gebaut=None):
    """
    Die Spalte zwischen "Version lokal" und "Version Server". Wie
    vergleich(), mit einer Ausnahme: der Haken steht nur, wenn der
    hochgeladene Stand auf dem Server auch gebaut ist. Sonst ⛭ - es fehlt
    "Paket bauen".

    "gebaut" ist die Version des Pakets unter build/ auf dem Server
    ("<version>-<paket>", "" wenn keines). None heisst: der Server hat
    dazu nichts gesagt (alte Fassung von depot-list.py) - dann bleibt es
    beim blossen Vergleich.
    """
    ergebnis = vergleich(lokal, server)
    if ergebnis == V_GLEICH and gebaut is not None and gebaut != (server or "").strip():
        return V_BAUEN
    return ergebnis


def ohne_nachnullen(version):
    """
    "156.0.0.0" -> "156": abschliessende Nullgruppen zaehlen nicht.

    Die Installerdatei nennt vier Stellen, der Hersteller zwei. Ohne
    diese Kuerzung stuende bei jedem aktuellen Produkt ein rotes ⯇ -
    gemessen an Firefox 156.0 gegen die 156.0.0.0 aus der MSI.
    """
    teile = version.split(".")
    while len(teile) > 1 and teile[-1].isdigit() and int(teile[-1]) == 0:
        teile.pop()
    return ".".join(teile)


def vergleich_hersteller(hersteller, lokal):
    """
    Die Spalte zwischen "Version Hersteller" und "Version lokal".

    Wie vergleich(), mit zwei Unterschieden - beide daher, dass hier
    zwei Zaehlweisen aufeinandertreffen:

      * ohne die Paketversion, denn der Hersteller kennt keine. Sonst
        bekaeme "156.0" gegen "156.0-5" ein rotes ⯇, weil die fehlende
        Paketversion als 0 zaehlt;
      * ohne abschliessende Nullgruppen, siehe ohne_nachnullen().

    Leer, solange nichts geprueft ist oder die lokale Version unbekannt
    ist. Dass sie fehlt, sagt bereits die Spalte probe.json; ein rotes
    Zeichen zusaetzlich waere nur Laerm.
    """
    hersteller, lokal = (hersteller or "").strip(), (lokal or "").strip()
    if not hersteller or hersteller == "-" or lokal in ("", "-"):
        return ("", "")
    if "?" in hersteller or "?" in lokal:
        return ("?", "")

    links = ohne_nachnullen(hersteller)
    rechts = ohne_nachnullen(_version_und_paket(lokal)[0])

    # Nur so genau vergleichen, wie der Hersteller es sagt. Der Zabbix-Agent
    # steht lokal als 7.4.14.2400 in der MSI, waehrend Zabbix schlicht
    # 7.4.14 veroeffentlicht; LibreOffice meldet 26.8.0 zu einer MSI
    # 26.8.0.3. Ohne diese Kuerzung stuende dort dauerhaft ein rotes ⯇ -
    # "der Hersteller ist hinter uns" -, nur weil die Datei eine Stelle
    # mehr fuehrt. Was der Hersteller nicht veroeffentlicht, laesst sich
    # eben auch nicht vergleichen.
    stellen = len(links.split("."))
    teile = rechts.split(".")
    if len(teile) > stellen:
        rechts = ".".join(teile[:stellen])

    ergebnis = compare_versions(links, rechts)
    if ergebnis > 0:
        return V_NEUER
    if ergebnis < 0:
        return V_AELTER
    return V_GLEICH


def dist_version(product_id, dist_dir):
    """
    Produkt- und Paketversion des neuesten Pakets dieses Produkts in dist/,
    als "8.9.8-2" - oder "", wenn keines da ist.

    Aus dem Dateinamen, so wie opsi ihn vergibt: <opsi-id>_<version>-<paket>.opsi.
    Bleiben aeltere Pakete liegen, zaehlt das neueste; frueher stand hier
    nur "ja", sobald irgendeines da war.
    """
    if not dist_dir or not os.path.isdir(dist_dir):
        return ""
    rumpf = product_prefix() + product_id + "_"
    gefunden = []
    for name in os.listdir(dist_dir):
        if not (name.startswith(rumpf) and name.endswith(".opsi")):
            continue
        kern = name[len(rumpf):-len(".opsi")]
        version, paket = _version_und_paket(kern)
        # Ein Produkt "foo" darf nicht die Pakete von "foo_bar" sehen: dort
        # bliebe "bar_1.0" - ein Unterstrich kommt in einer opsi-Version
        # nicht vor.
        if not paket or not version or "_" in version:
            continue
        gefunden.append((version, paket))
    if not gefunden:
        return ""
    import functools
    neuestes = max(gefunden, key=functools.cmp_to_key(
        lambda a, b: compare_versions(a[0], b[0]) or (a[1] > b[1]) - (a[1] < b[1])))
    return versionsanzeige(*neuestes)


def product_status(product_id, dist_dir=None):
    """Alles, was die Uebersicht ueber ein Produkt anzeigt."""
    directory = os.path.join(ROOT, "products", product_id)
    info = {
        "id": product_id, "type": "?", "version": "-", "package": "-",
        "installer": "fehlt", "probe": "fehlt", "dist": "-",
        "braucht_installer": True,
    }

    try:
        with open(os.path.join(directory, "product.toml"), "rb") as handle:
            cfg = tomllib.load(handle)
    except Exception:  # noqa: BLE001 - defekte TOML soll die Liste nicht sprengen
        info["type"] = "product.toml fehlerhaft"
        return info

    source = cfg.get("source", {})
    info["type"] = source.get("type", "?")
    info["package"] = str(cfg.get("package", {}).get("version", "-"))
    info["braucht_installer"] = review_mod.braucht_installer(product_id)

    if not info["braucht_installer"]:
        # Typen wie "files" arbeiten ohne Installerdatei und ohne
        # probe.json. Diese Felder sind dort nicht fehlerhaft, sondern
        # schlicht nicht anwendbar.
        info["installer"] = "-"
        info["probe"] = "-"
        info["version"] = review_mod.paketversion(source.get("version") or "-")

    rel = source.get("installer", "")
    path = os.path.join(directory, rel.replace("/", os.sep)) if rel else ""
    size = os.path.getsize(path) if path and os.path.isfile(path) else 0
    if info["braucht_installer"] and size:
        info["installer"] = "{0:.1f} MB".format(size / 1048576)

    probe_path = os.path.join(directory, "probe.json")
    if info["braucht_installer"] and os.path.isfile(probe_path):
        import json
        try:
            with open(probe_path, encoding="utf-8") as handle:
                data = json.load(handle)
            info["version"] = review_mod.paketversion(
                source.get("version") or data.get("version") or "-")
            info["probe"] = "aktuell" if data.get("size") == size and size else "veraltet"
        except Exception:  # noqa: BLE001
            info["probe"] = "unlesbar"

    # Die zurueckgeholten Pakete tragen die opsi-ID, also mit Praefix.
    info["dist"] = dist_version(product_id, dist_dir or dist_verzeichnis()) or "-"

    # Was beim Hersteller steht, kommt aus check.json - geschrieben von
    # "Versionen pruefen" dort, wo es Internet gibt, gelesen ueberall.
    pruefung = versioncheck.lies(product_id)
    info["hersteller"] = pruefung.get("version", "")
    info["hersteller_geprueft"] = pruefung.get("geprueft_am", "")
    info["hersteller_fehler"] = pruefung.get("fehler", "")
    return info


def erhoehe_paketversion(product_id, log=print):
    """
    Erhoeht [package] version in der LOKALEN product.toml um 1.

    Lokal und vor dem Hochladen. Frueher erhoehte opsi-build.sh --bump die
    Kopie auf dem Server: die kam nie zurueck, und das naechste Hochladen
    ueberschrieb sie wieder mit dem alten Wert. Der Haken fuehrte so immer
    nur zu "lokal + 1", und ein Bau ohne Haken erzeugte danach ein Paket
    mit NIEDRIGERER Paketversion als das bereits eingespielte.

    Geschrieben wird ueber review.setze_wert() - nur die eine Zeile, samt
    Kommentar und Ausrichtung.

    Rueckgabe: die neue Paketversion, oder None, wenn in product.toml
    keine ganzzahlige [package] version steht. Die Datei bleibt dann
    unveraendert.
    """
    pfad = os.path.join(ROOT, "products", product_id, "product.toml")
    with open(pfad, "rb") as handle:
        bisher = tomllib.load(handle).get("package", {}).get("version")
    if isinstance(bisher, str) and bisher.strip().isdigit():
        bisher = int(bisher)
    if isinstance(bisher, bool) or not isinstance(bisher, int):
        log("  WARNUNG: in product.toml steht keine ganzzahlige [package] "
            "version ({0!r}) - nicht erhoeht.".format(bisher))
        return None
    neu = bisher + 1
    review_mod.setze_wert(pfad, "package", "version", neu, art="zahl")
    log("  Paketversion {0} -> {1} (lokal in product.toml)".format(bisher, neu))
    return neu
