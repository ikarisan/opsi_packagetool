#!/usr/bin/env python3
"""
panel_status.py - was vorliegt: Projekt, Produkte, Versionen.

Bewusst ohne jede Oberflaeche, wie review.py. Hier steht, WAS der Fall
ist: wie das Projekt heisst, welche Produkte es gibt, welche Version wo
liegt und wie zwei Versionen zueinander stehen. Was damit getan wird,
steht in panel_runner.py; wie es aussieht, in opsi_panel.py.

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
# steht - panel_runner.py und opsi_panel.py benutzen stand.ROOT. In den
# Pruefungen wird der Wert auf ein Wegwerfverzeichnis umgebogen; mit
# einer zweiten Kopie in einem anderen Modul liefe die Haelfte davon
# stillschweigend weiter gegen das echte Repository.
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# Praefix der iid im Baum fuer Zeilen, die es nur auf dem Server gibt.
# Damit kollidieren sie nicht mit den lokalen Produkt-IDs.
ONLY_SERVER = "@server:"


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


def project_name(root=None):
    """Anzeigename des Projekts mit Rueckfall fuer aeltere Einstellungen."""
    return str(load_framework(root).get("framework", {}).get(
        "name", "opsi-Paketbau")).strip() or "opsi-Paketbau"


def project_version_info(root=None, execute=subprocess.run):
    """Offizielle Framework-Version mit dem Git-Stand der Arbeitskopie."""
    project_root = root or ROOT
    framework = load_framework(project_root).get("framework", {})
    name = project_name(project_root)
    version = str(framework.get(
        "version", "unbekannt")).strip() or "unbekannt"
    try:
        revision = execute(
            ["git", "-C", project_root, "rev-parse", "--short=9", "HEAD"],
            capture_output=True, text=True, check=False).stdout.strip()
        if not revision:
            return name + " v" + version + "\nGit-Stand nicht verfuegbar."
        dirty = execute(
            ["git", "-C", project_root, "status", "--porcelain"],
            capture_output=True, text=True, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return name + " v" + version + "\nGit-Stand nicht verfuegbar."
    text = "{0} v{1}-{2}".format(name, version, revision)
    return text + ("\nArbeitsbaum enthaelt lokale Aenderungen." if dirty else "")


def format_time(timestamp):
    """Sekunden seit Epoche als kurzes Datum. 0 bedeutet unbekannt."""
    if not timestamp:
        return ""
    try:
        return time.strftime("%d.%m.%Y %H:%M", time.localtime(float(timestamp)))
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


def version_display(version, package):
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
    package = str(package or "").strip()
    if not version and not package:
        return ""
    return "{0}-{1}".format(version or "?", package or "?")


# Die schmalen Vergleichsspalten zwischen zwei Versionsspalten: Zeichen
# und Tag, der die Zelle einfaerbt. Die Staende folgen aufeinander -
# lokal, dann Server, dann Depot -, links soll also nie aelter sein als
# rechts.
V_SAME = ("✓", "v_gleich")    # gleich                         gruen
# Ausgefuellte Dreiecke statt ▶/◀: die sind in Segoe UI nur halb so gross
# wie der Haken und gingen in der Liste unter.
V_NEWER = ("⯈", "v_neuer")      # links neuer, rechts steht aus   orange
V_OLDER = ("⯇", "v_aelter")     # links aelter als rechts          rot
V_MISSING = ("✗", "v_fehlt")    # rechts gar nicht vorhanden       rot
# Nur zwischen "Version lokal" und "Version Server": hochgeladen, aber auf
# dem Server noch nicht gebaut - siehe comparison_local_server().
# U+26ED statt U+2699: das bekannte Zahnrad holt sich Windows fuer
# "Segoe UI" aus Segoe UI Emoji, und bei 11 Punkt sieht es dort aus wie
# eine Blume. U+26ED gibt es nur in Segoe UI Symbol (in Windows
# enthalten) und ist damit immer dasselbe Zahnrad.
V_BUILD = ("\u26ed", "v_bauen")  # gleich, aber nicht gebaut        orange
V_ORDER = {"✗": 0, "⯇": 1, "⯈": 2, "\u26ed": 3, "?": 4, "✓": 5, "": 6}
# server_dist steht zwischen "Version Depot" und "Version dist/", vergleicht
# aber Server gegen dist/ - dist/ haengt nicht in der Kette, sondern wie das
# Depot am Server. Frueher stand das Zeichen in der dist/-Zelle selbst; dort
# konnte es nur so gross sein wie die Versionsnummer daneben, weil Tk eine
# Zelle nur als Ganzes gestaltet, und sah neben den anderen Spalten winzig
# aus.
# hersteller_lokal steht ganz links: der Hersteller ist der Anfang der
# Kette, alles Weitere folgt ihm nach.
V_COLUMNS = ("vendor_local", "local_server", "server_depot", "server_dist")


def _version_and_package(display):
    """ "8.9.8-2" -> ("8.9.8", 2); ohne Paketversion 0."""
    match = re.match(r"^(.*)-(\d+)$", display)
    if match:
        return match.group(1), int(match.group(2))
    return display, 0


def comparison(left, right):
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
    left, right = (left or "").strip(), (right or "").strip()
    if not right or left in ("", "-"):
        return ("", "")
    if right == "-":
        return V_MISSING
    if "?" in left or "?" in right:
        return ("?", "")
    left_version, left_package = _version_and_package(left)
    right_version, right_package = _version_and_package(right)
    result = compare_versions(left_version, right_version)
    if result == 0:
        # Gleiche Produktversion: dann entscheidet die Paketversion, als
        # Zahl - sonst kaeme -10 vor -9.
        result = (left_package > right_package) - (left_package < right_package)
    if result > 0:
        return V_NEWER
    if result < 0:
        return V_OLDER
    return V_SAME


def lines_marker(info):
    """
    Die Farbe einer Produktzeile - nur noch fuer Probleme mit den lokalen
    Quellen: ohne Installerdatei oder mit veralteter probe.json laesst
    sich ohnehin nicht bauen.

    Wie die Versionen zueinander stehen, zeigen die farbigen Zeichen in
    den Vergleichsspalten, Zelle fuer Zelle. Eine eingefaerbte ganze Zeile
    haette nur einen der beiden Vergleiche zeigen koennen.
    """
    if info.get("needs_installer") and info.get("installer") == "fehlt":
        return "missing"
    if info.get("needs_installer") and info.get("probe") != "aktuell":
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


def sort_key(column, value):
    """
    Wonach eine Spalte sortiert wird.

    Textvergleich taugt hier fuer die wenigsten Spalten: "26.10.0" kaeme
    vor "26.8.0". Deshalb je Spalte ein eigener Schluessel.

    Wichtig: je Spalte muss immer derselbe Typ herauskommen, sonst
    scheitert der Vergleich zwischen zwei Zeilen.
    """
    value = (value or "").strip()

    if column == "installer":
        try:
            return float(value.split()[0].replace(",", "."))
        except (ValueError, IndexError):
            return -1.0

    if column in V_COLUMNS:
        # Nach Zustand: zuerst, was fehlt, zuletzt, was stimmt.
        return V_ORDER.get(value, len(V_ORDER))

    if column == "download":
        # Dasselbe fuer die Adresse: zuerst, was jetzt schon Arbeit macht.
        return D_ORDER.get(value, len(D_ORDER))

    if column in ("version", "server", "depot", "dist", "vendor"):
        # (Produktversion, Paketversion): bei gleicher Produktversion
        # entscheidet die Paketversion, und zwar als Zahl - sonst kaeme
        # "-10" vor "-2". Getrennt und nicht aneinandergehaengt, sonst
        # stuende 8.9.8-2 hinter 8.9.8.1-1.
        norm = normalize_product_version(value)
        package = re.search(r"-(\d+)$", value)
        return (tuple(int(t) for t in re.findall(r"\d+", norm)),
                int(package.group(1)) if package else 0)

    return value.lower()


def list_products():
    base = os.path.join(ROOT, "products")
    if not os.path.isdir(base):
        return []
    return sorted(name for name in os.listdir(base)
                  if os.path.isfile(os.path.join(base, name, "product.toml")))


def load_source(product_id):
    """
    Der [source]-Abschnitt eines Produkts, oder ein leerer.
    Eine kaputte product.toml ist hier kein Abbruchgrund - der Aufrufer
    will nur wissen, um was fuer ein Produkt es sich handelt.
    """
    path = os.path.join(ROOT, "products", product_id, "product.toml")
    try:
        with open(path, "rb") as handle:
            return tomllib.load(handle).get("source", {}) or {}
    except Exception:  # noqa: BLE001
        return {}


def load_source_installer_type(product_id):
    return str(load_source(product_id).get("type", ""))


def load_installer_name(product_id):
    """Dateiname aus [source] installer, ohne Verzeichnis."""
    return os.path.basename(str(load_source(product_id).get("installer", "")))


def dist_directory(cfg=None):
    """Das lokale Ziel von "Paket abholen" - [local] dist_dir aus config.toml."""
    dist = str(((cfg or {}).get("local", {}) or {}).get("dist_dir") or "dist")
    return dist if os.path.isabs(dist) else os.path.join(ROOT, dist)


def comparison_local_server(local, server, built=None):
    """
    Die Spalte zwischen "Version lokal" und "Version Server". Wie
    comparison(), mit einer Ausnahme: der Haken steht nur, wenn der
    hochgeladene Stand auf dem Server auch gebaut ist. Sonst ⛭ - es fehlt
    "Paket bauen".

    "built" ist die Version des Pakets unter build/ auf dem Server
    ("<version>-<paket>", "" wenn keines). None heisst: der Server hat
    dazu nichts gesagt (alte Fassung von depot-list.py) - dann bleibt es
    beim blossen Vergleich.
    """
    result = comparison(local, server)
    if result == V_SAME and built is not None and built != (server or "").strip():
        return V_BUILD
    return result


def without_trailing_zeros(version):
    """
    "156.0.0.0" -> "156": abschliessende Nullgruppen zaehlen nicht.

    Die Installerdatei nennt vier Stellen, der Hersteller zwei. Ohne
    diese Kuerzung stuende bei jedem aktuellen Produkt ein rotes ⯇ -
    gemessen an Firefox 156.0 gegen die 156.0.0.0 aus der MSI.
    """
    parts = version.split(".")
    while len(parts) > 1 and parts[-1].isdigit() and int(parts[-1]) == 0:
        parts.pop()
    return ".".join(parts)


def comparison_vendor(vendor, local):
    """
    Die Spalte zwischen "Version Hersteller" und "Version lokal".

    Wie comparison(), mit zwei Unterschieden - beide daher, dass hier
    zwei Zaehlweisen aufeinandertreffen:

      * ohne die Paketversion, denn der Hersteller kennt keine. Sonst
        bekaeme "156.0" gegen "156.0-5" ein rotes ⯇, weil die fehlende
        Paketversion als 0 zaehlt;
      * ohne abschliessende Nullgruppen, siehe without_trailing_zeros().

    Leer, solange nichts geprueft ist oder die lokale Version unbekannt
    ist. Dass sie fehlt, sagt bereits die Spalte probe.json; ein rotes
    Zeichen zusaetzlich waere nur Laerm.
    """
    vendor, local = (vendor or "").strip(), (local or "").strip()
    if not vendor or vendor == "-" or local in ("", "-"):
        return ("", "")
    if "?" in vendor or "?" in local:
        return ("?", "")

    left = without_trailing_zeros(vendor)
    right = without_trailing_zeros(_version_and_package(local)[0])

    # Nur so genau vergleichen, wie der Hersteller es sagt. Der Zabbix-Agent
    # steht lokal als 7.4.14.2400 in der MSI, waehrend Zabbix schlicht
    # 7.4.14 veroeffentlicht; LibreOffice meldet 26.8.0 zu einer MSI
    # 26.8.0.3. Ohne diese Kuerzung stuende dort dauerhaft ein rotes ⯇ -
    # "der Hersteller ist hinter uns" -, nur weil die Datei eine Stelle
    # mehr fuehrt. Was der Hersteller nicht veroeffentlicht, laesst sich
    # eben auch nicht vergleichen.
    positions = len(left.split("."))
    parts = right.split(".")
    if len(parts) > positions:
        right = ".".join(parts[:positions])

    result = compare_versions(left, right)
    if result > 0:
        return V_NEWER
    if result < 0:
        return V_OLDER
    return V_SAME


# Die Spalte "Download": woran man bei der Adresse eines Produkts ist.
# Dieselben Farben wie in den Vergleichsspalten - gruen heisst "laeuft",
# orange "wird Arbeit machen", rot "macht jetzt schon Arbeit".
D_FIXED = ("✓", "v_gleich")       # feste Adresse ohne Versionsnummer
D_RESOLVED = ("↻", "v_gleich")    # wird beim Laden ermittelt (urlRegex)
D_VERSIONED = ("!", "v_neuer")    # feste Adresse mit Versionsnummer
# Zwei Ausrufezeichen statt nur einer anderen Farbe: einzelne Zellen
# faerbt erst Tk 9, mit aelterem Tk waeren die beiden sonst gleich.
D_STALE = ("‼", "v_fehlt")        # ... und der Hersteller ist schon weiter
D_BROKEN = ("✗", "v_fehlt")       # urlRegex gesetzt, Ermitteln gescheitert
D_NONE = ("–", "")                # keine Adresse, von Hand
D_ORDER = {"‼": 0, "✗": 1, "!": 2, "–": 3, "↻": 4, "✓": 5, "": 6}

# Wo ein Download zu holen ist - fuer das Ausgrauen von "Von URL laden".
D_LOADABLE = (D_FIXED[0], D_RESOLVED[0], D_VERSIONED[0], D_STALE[0], D_BROKEN[0])

HOW_TO_RESOLVE = ("Abhilfe: Produkt → Download-Adresse einrichten … - dort lässt "
                  "sich die Adresse aus einer Seite des Herstellers ablesen, "
                  "statt sie fest einzutragen.")


def url_version(url):
    """
    Die Versionsnummer in einer Download-Adresse, "" wenn keine drinsteht.

    Gesucht wird eine Punktzahl in Pfad oder Abfrage, nicht im Rechnernamen.
    Am Bestand gemessen trifft das genau die elf Adressen, die mit dem
    naechsten Release veralten ("/v8.9.8/npp.8.9.8.Installer.x64.msi"),
    und keine der zehn versionslosen ("aka.ms/vc14/...", "?linkid=2124701").
    """
    import urllib.parse
    parts = urllib.parse.urlparse(str(url or "").strip())
    match = re.search(r"\d+(?:\.\d+)+", parts.path + "?" + parts.query)
    return match.group(0) if match else ""


def download_state(source, check, vendor_char, needs_installer=True):
    """
    Die Spalte "Download": (zeichen, tag, erklaerung).

    source ist [source] aus product.toml, check der Inhalt von check.json,
    vendor_char das Zeichen aus comparison_vendor(). Die Erklaerung ist der
    Mouse-Over-Text der Zelle und sagt, was zu tun ist - das Zeichen allein
    erklaert sich nicht.
    """
    if not needs_installer:
        return "", "", ""
    url = str(source.get("url") or "").strip()
    if versioncheck.has_download_rule(source):
        problem = str(check.get("download_error") or "").strip()
        found = str(check.get("download_url") or "").strip()
        if problem:
            return D_BROKEN + (
                "Die Download-Adresse wird ermittelt (urlRegex), das ist beim "
                "letzten „Versionen prüfen“ aber gescheitert:\n" + problem
                + "\n\nPrüfen ohne zu laden: Produkt → Download-Adresse "
                "einrichten … → „Seite holen“.",)
        return D_RESOLVED + (
            "Die Download-Adresse wird bei jedem „Von URL laden“ neu von der "
            "Seite des Herstellers abgelesen (urlRegex) und veraltet deshalb "
            "nicht.\n\n"
            + ("Zuletzt ermittelt: " + found if found else
               "Noch nicht ermittelt - „Versionen prüfen“ zeigt sie hier an."),)
    if not url:
        return D_NONE + (
            "Keine Download-Adresse. Die Installerdatei wird von Hand unter "
            "files/ abgelegt, „Von URL laden“ überspringt dieses Produkt.\n\n"
            "Gibt es beim Hersteller eine feste Adresse, gehört sie nach "
            "[source] url; enthält sie eine Versionsnummer: " + HOW_TO_RESOLVE,)
    in_url = url_version(url)
    if not in_url:
        return D_FIXED + (
            "Feste Download-Adresse ohne Versionsnummer - der Hersteller "
            "liefert dort immer die aktuelle Datei.\n\n" + url,)
    if vendor_char == V_NEWER[0]:
        return D_STALE + (
            "Die Adresse enthält die feste Versionsnummer " + in_url + ", beim "
            "Hersteller gibt es aber schon eine neuere Version ("
            + str(check.get("version") or "?") + "). „Von URL laden“ lädt "
            "deshalb wieder die alte Datei.\n\n" + HOW_TO_RESOLVE
            + " Oder [source] url von Hand anpassen.",)
    return D_VERSIONED + (
        "Die Adresse enthält die feste Versionsnummer " + in_url + " und "
        "veraltet mit dem nächsten Release des Herstellers.\n\n" + HOW_TO_RESOLVE,)


def stale_url_warning(source, check, vendor_char, local):
    """
    Die Warnung vor "Von URL laden", wenn eine feste Adresse mit
    Versionsnummer auf eine Version zeigt, die der Hersteller schon
    ueberholt hat. "" sonst. Geladen wird trotzdem - die Datei koennte neu
    signiert sein -, aber niemand soll sich ueber die alte Version wundern.
    """
    if versioncheck.has_download_rule(source) or vendor_char != V_NEWER[0]:
        return ""
    in_url = url_version(source.get("url"))
    if not in_url:
        return ""
    return ("WARNUNG: Beim Hersteller gibt es {0}, lokal liegt {1}. Die "
            "Download-Adresse enthaelt die feste Versionsnummer {2} - geladen "
            "wird vermutlich wieder die alte Datei. Abhilfe: Produkt -> "
            "Download-Adresse einrichten ... oder [source] url anpassen."
            .format(check.get("version") or "?", local or "?", in_url))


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
    body = product_prefix() + product_id + "_"
    found = []
    for name in os.listdir(dist_dir):
        if not (name.startswith(body) and name.endswith(".opsi")):
            continue
        core = name[len(body):-len(".opsi")]
        version, package = _version_and_package(core)
        # Ein Produkt "foo" darf nicht die Pakete von "foo_bar" sehen: dort
        # bliebe "bar_1.0" - ein Unterstrich kommt in einer opsi-Version
        # nicht vor.
        if not package or not version or "_" in version:
            continue
        found.append((version, package))
    if not found:
        return ""
    import functools
    newest = max(found, key=functools.cmp_to_key(
        lambda a, b: compare_versions(a[0], b[0]) or (a[1] > b[1]) - (a[1] < b[1])))
    return version_display(*newest)


def product_status(product_id, dist_dir=None):
    """Alles, was die Uebersicht ueber ein Produkt anzeigt."""
    directory = os.path.join(ROOT, "products", product_id)
    info = {
        "id": product_id, "type": "?", "version": "-", "package": "-",
        "installer": "fehlt", "probe": "fehlt", "dist": "-",
        "needs_installer": True,
        "download": "", "download_tag": "", "download_note": "",
        "can_fetch": False, "url_warning": "",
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
    info["needs_installer"] = review_mod.needs_installer(product_id)

    if not info["needs_installer"]:
        # Typen wie "files" arbeiten ohne Installerdatei und ohne
        # probe.json. Diese Felder sind dort nicht fehlerhaft, sondern
        # schlicht nicht anwendbar.
        info["installer"] = "-"
        info["probe"] = "-"
        info["version"] = review_mod.package_version(source.get("version") or "-")

    rel = source.get("installer", "")
    path = os.path.join(directory, rel.replace("/", os.sep)) if rel else ""
    size = os.path.getsize(path) if path and os.path.isfile(path) else 0
    if info["needs_installer"] and size:
        info["installer"] = "{0:.1f} MB".format(size / 1048576)

    probe_path = os.path.join(directory, "probe.json")
    if info["needs_installer"] and os.path.isfile(probe_path):
        import json
        try:
            with open(probe_path, encoding="utf-8") as handle:
                data = json.load(handle)
            info["version"] = review_mod.package_version(
                source.get("version") or data.get("version") or "-")
            info["probe"] = "aktuell" if data.get("size") == size and size else "veraltet"
        except Exception:  # noqa: BLE001
            info["probe"] = "unlesbar"

    # Die zurueckgeholten Pakete tragen die opsi-ID, also mit Praefix.
    info["dist"] = dist_version(product_id, dist_dir or dist_directory()) or "-"

    # Was beim Hersteller steht, kommt aus check.json - geschrieben von
    # "Versionen pruefen" dort, wo es Internet gibt, gelesen ueberall.
    check_result = versioncheck.read(product_id)
    info["vendor"] = check_result.get("version", "")
    info["vendor_checked"] = check_result.get("checked_at", "")
    info["vendor_error"] = check_result.get("error", "")

    # Die Download-Adresse: woran man bei ihr ist, und ob "Von URL laden"
    # fuer dieses Produkt ueberhaupt etwas zu tun hat.
    vendor_char = comparison_vendor(info["vendor"], info["version"])[0]
    (info["download"], info["download_tag"],
     info["download_note"]) = download_state(
        source, check_result, vendor_char, info["needs_installer"])
    info["can_fetch"] = info["download"] in D_LOADABLE
    info["url_warning"] = stale_url_warning(
        source, check_result, vendor_char, info["version"])
    return info


def bump_package_version(product_id, log=print):
    """
    Erhoeht [package] version in der LOKALEN product.toml um 1.

    Lokal und vor dem Hochladen. Frueher erhoehte opsi-build.sh --bump die
    Kopie auf dem Server: die kam nie zurueck, und das naechste Hochladen
    ueberschrieb sie wieder mit dem alten Wert. Der Haken fuehrte so immer
    nur zu "lokal + 1", und ein Bau ohne Haken erzeugte danach ein Paket
    mit NIEDRIGERER Paketversion als das bereits eingespielte.

    Geschrieben wird ueber review.set_value() - nur die eine Zeile, samt
    Kommentar und Ausrichtung.

    Rueckgabe: die neue Paketversion, oder None, wenn in product.toml
    keine ganzzahlige [package] version steht. Die Datei bleibt dann
    unveraendert.
    """
    path = os.path.join(ROOT, "products", product_id, "product.toml")
    with open(path, "rb") as handle:
        previous = tomllib.load(handle).get("package", {}).get("version")
    if isinstance(previous, str) and previous.strip().isdigit():
        previous = int(previous)
    if isinstance(previous, bool) or not isinstance(previous, int):
        log("  WARNUNG: in product.toml steht keine ganzzahlige [package] "
            "version ({0!r}) - nicht erhoeht.".format(previous))
        return None
    new = previous + 1
    review_mod.set_value(path, "package", "version", new, kind="zahl")
    log("  Paketversion {0} -> {1} (lokal in product.toml)".format(previous, new))
    return new
