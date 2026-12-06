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
import downloadurl               # noqa: E402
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


class FrameworkError(Exception):
    """framework.toml oder framework.local.toml ist nicht verwendbar."""


def load_framework(root=None):
    """
    conf/framework.toml (oder der alte Pfad), ueberlagert von
    framework.local.toml - nach derselben Regel wie beim Bauen
    (generate.load_framework), damit Panel und Server dasselbe Praefix
    sehen.

    Ist eine der Dateien fehlerhaft, ist das ein FrameworkError. Frueher
    kam dann still {} zurueck: Mit leerem Praefix griffen "Serverstand
    abrufen" und "Auf dem Server loeschen" nach anderen Produkten als
    denen, die gebaut werden.
    """
    generate = review_mod._generate()
    if generate is None:
        raise FrameworkError("Das Bauwerkzeug bin/build/generate.py ist nicht ladbar.")
    try:
        return generate.load_framework(root or ROOT)
    except generate.BuildError as exc:
        raise FrameworkError(str(exc)) from exc


def framework_problem(root=None):
    """Der Fehler in framework.toml/framework.local.toml als Text, "" wenn keiner."""
    try:
        load_framework(root)
    except FrameworkError as exc:
        return str(exc)
    return ""


# Die Datei im Wurzelverzeichnis des Produkte-Repositorys (products/), die
# nennt, ab welcher Version des Frameworks sich die Produkte bauen lassen.
PRODUCTS_META = "products.toml"


def _numeric_version(text):
    """
    Eine Versionsnummer als Zahlentupel ohne abschliessende Nullen, None wenn
    sie nicht nur aus Zahlen und Punkten besteht. Die Nullen fallen weg, damit
    (1, 3) und (1, 3, 0) gleich sind.
    """
    text = str(text or "").strip()
    if not re.fullmatch(r"\d+(?:\.\d+)*", text):
        return None
    numbers = [int(part) for part in text.split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def products_notes(root=None):
    """
    Was dem Start zum Ordner products/ auffaellt - Zeilen fuers Protokoll.

    products/ ist ein eigener Klon des Benutzers (siehe docs/pakete-erstellen.md, "Eigene
    Produkte") und fehlt in einem frischen Klon des Frameworks. Zwei Dinge:

      * Gibt es kein Produkt, sagt eine Zeile, wo man welche herbekommt.
      * Nennt products/products.toml eine hoehere Framework-Version, als hier
        laeuft, gibt es eine Warnung: neuere Schluessel in product.toml
        (zuletzt packageName) kennt dieses Framework dann nicht. Die Datei ist
        freiwillig; fehlt sie, bleibt es still.

    Nichts davon bricht etwas ab - es sind Hinweise.

    @param root Wurzelverzeichnis, None = ROOT
    @return Liste von Zeilen, leer wenn nichts auffaellt
    """
    folder = os.path.join(root or ROOT, "products")
    notes = []
    try:
        found = [name for name in os.listdir(folder)
                 if os.path.isfile(os.path.join(folder, name, "product.toml"))]
    except OSError:
        found = []
    if not found:
        notes.append(
            "Keine Produkte gefunden. Das Verzeichnis products/ gehört dir: ein "
            "eigenes Produkte-Repository dorthin klonen (git clone <Adresse> "
            "products), ein Beispiel aus examples/ hineinkopieren oder "
            "„Neues Paket anlegen“ wählen.")

    path = os.path.join(folder, PRODUCTS_META)
    if not os.path.isfile(path) or tomllib is None:
        return notes
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except (OSError, ValueError) as exc:
        notes.append("WARNUNG: products/{0} ist nicht lesbar ({1}); die geforderte "
                     "Framework-Version bleibt ungeprüft.".format(PRODUCTS_META, exc))
        return notes
    section = data.get("products")
    required = section.get("requires_framework") if isinstance(section, dict) else None
    if required in (None, ""):
        return notes
    wanted = _numeric_version(required)
    if wanted is None:
        notes.append("WARNUNG: products/{0}: requires_framework = {1!r} ist keine "
                     "Versionsnummer (erwartet etwa \"1.3.0\").".format(PRODUCTS_META, required))
        return notes
    try:
        running_text = load_framework(root).get("framework", {}).get("version", "")
    except FrameworkError:
        return notes          # den Fehler meldet framework_problem()
    running = _numeric_version(running_text)
    if running is not None and wanted > running:
        notes.append(
            "WARNUNG: Die Produkte in products/ verlangen Framework {0}, hier läuft "
            "{1}. Neuere Angaben in product.toml (etwa packageName) kennt diese "
            "Fassung womöglich nicht - Framework aktualisieren.".format(required, running_text))
    return notes


def product_prefix():
    """Das Praefix der opsi-Produkt-IDs. FrameworkError, wenn es sich nicht sicher bestimmen laesst."""
    return (load_framework().get("products", {}).get("prefix") or "").strip()


def depot_path():
    return (load_framework().get("depot", {}).get("path")
            or "/var/lib/opsi/depot").strip()


def project_name(root=None):
    """Anzeigename des Projekts mit Rueckfall fuer aeltere Einstellungen."""
    try:
        framework = load_framework(root).get("framework", {})
    except FrameworkError:
        framework = {}
    return str(framework.get("name", "opsi-Paketbau")).strip() or "opsi-Paketbau"


# Ohne diesen Schalter oeffnet Windows fuer jedes Konsolenprogramm, das
# ein Programm ohne eigene Konsole startet, ein eigenes Fenster - beim
# Panel ueber opsi_panel.pyw flackerten bei "Info -> Version anzeigen" so
# die beiden git-Aufrufe auf. transport.py setzt denselben Schalter.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


# Die Datei, die git beim "git archive" mit dem Stand des Commits fuellt.
# Im Repository steht darin woertlich "$Format:%H %cs$"; das Attribut
# export-subst in .gitattributes laesst git den Platzhalter beim Packen
# durch Hash und Datum ersetzen - ohne Hook, fuer jeden Klon gleich, und
# auch beim "Download ZIP" von GitHub oder GitLab.
ARCHIVE_STAMP = "git-stand.txt"

# So lang wie "git rev-parse --short=9" - in jeder Stufe dieselbe Form.
SHORT_HASH = 9


def _archive_stamp(project_root):
    """
    (hash, datum) aus git-stand.txt, wenn das Projekt aus einem
    "git archive" stammt - sonst None. Im Arbeitsbaum steht dort der
    unersetzte Platzhalter, dann ist es kein Archiv.
    """
    try:
        with open(os.path.join(project_root, ARCHIVE_STAMP), encoding="utf-8") as handle:
            text = handle.read().strip()
    except OSError:
        return None
    match = re.fullmatch(r"([0-9a-f]{7,64})\s+(\d{4})-(\d{2})-(\d{2})", text)
    if not match:
        return None
    year, month, day = match.group(2, 3, 4)
    return match.group(1)[:SHORT_HASH], "{0}.{1}.{2}".format(day, month, year)


def _git_dir(project_root):
    """
    Der .git-Ordner, auch wenn .git eine Datei ist ("gitdir: ...") - so
    sieht es in einem Worktree aus. None ohne .git.
    """
    path = os.path.join(project_root, ".git")
    if os.path.isdir(path):
        return path
    try:
        with open(path, encoding="utf-8") as handle:
            line = handle.read().strip()
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    target = line[len("gitdir:"):].strip()
    return os.path.normpath(os.path.join(project_root, target))


def _read_head(project_root):
    """
    Der Hash von HEAD, gelesen aus den Dateien unter .git - fuer einen
    Rechner, auf dem das Projekt geklont, git selbst aber nicht
    installiert ist. None, wenn es sich so nicht bestimmen laesst.

    Drei Orte, in dieser Reihenfolge: HEAD selbst (losgeloest, dann steht
    der Hash direkt darin), die Datei des Zweigs unter refs/, und
    packed-refs, wohin "git gc" die Zweige verschiebt. In einem Worktree
    liegen die Zweige im gemeinsamen Verzeichnis (commondir).
    """
    git_dir = _git_dir(project_root)
    if not git_dir:
        return None

    def read(path):
        try:
            with open(path, encoding="utf-8") as handle:
                return handle.read().strip()
        except OSError:
            return ""

    head = read(os.path.join(git_dir, "HEAD"))
    if re.fullmatch(r"[0-9a-f]{40,64}", head):
        return head[:SHORT_HASH]
    if not head.startswith("ref:"):
        return None
    ref = head[len("ref:"):].strip()
    common = read(os.path.join(git_dir, "commondir"))
    places = [git_dir]
    if common:
        places.append(os.path.normpath(os.path.join(git_dir, common)))
    for place in places:
        value = read(os.path.join(place, *ref.split("/")))
        if re.fullmatch(r"[0-9a-f]{40,64}", value):
            return value[:SHORT_HASH]
        for line in read(os.path.join(place, "packed-refs")).splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == ref and re.fullmatch(r"[0-9a-f]{40,64}", parts[0]):
                return parts[0][:SHORT_HASH]
    return None


def project_version_info(root=None, execute=subprocess.run):
    """
    Offizielle Framework-Version mit dem Git-Stand der Arbeitskopie.

    Der Stand kommt aus der ersten Quelle, die etwas hergibt:

      1. git-stand.txt, von "git archive" gefuellt - ein entpacktes
         Archiv hat kein .git. Zuerst, weil ein Archiv, das innerhalb
         eines anderen Repositorys entpackt wurde, sonst dessen Stand
         bekaeme.
      2. git selbst - als einzige Quelle auch mit dem Hinweis auf lokale
         Aenderungen.
      3. die Dateien unter .git, wenn git nicht installiert ist.
      4. nichts davon: nur die Version aus framework.toml.

    Ein fehlendes git ist kein Fehler: Python meldet dann
    FileNotFoundError, und es geht mit der naechsten Quelle weiter.
    """
    project_root = root or ROOT
    try:
        framework = load_framework(project_root).get("framework", {})
    except FrameworkError:
        framework = {}
    name = project_name(project_root)
    version = str(framework.get(
        "version", "unbekannt")).strip() or "unbekannt"
    head = "{0} v{1}".format(name, version)

    stamp = _archive_stamp(project_root)
    if stamp:
        return "{0}-{1}\nStand aus einem git-Archiv vom {2}.".format(head, *stamp)

    quiet = {"capture_output": True, "text": True, "check": False,
             "stdin": subprocess.DEVNULL, "creationflags": NO_WINDOW}
    git_missing = False
    try:
        revision = execute(
            ["git", "-C", project_root, "rev-parse", "--short=" + str(SHORT_HASH), "HEAD"],
            **quiet).stdout.strip()
        dirty = execute(
            ["git", "-C", project_root, "status", "--porcelain"],
            **quiet).stdout.strip() if revision else ""
    except FileNotFoundError:
        revision, dirty, git_missing = "", "", True
    except (OSError, subprocess.SubprocessError):
        revision, dirty = "", ""
    if revision:
        return "{0}-{1}".format(head, revision) + (
            "\nArbeitsbaum enthaelt lokale Aenderungen." if dirty else "")

    revision = _read_head(project_root)
    if revision:
        # Zwei Gruende, beide mit derselben Folge: ohne git selbst ist
        # nicht festzustellen, ob etwas geaendert wurde. Genannt wird der
        # wirkliche - "nicht installiert" waere bei einem Netzlaufwerk,
        # dem git wegen des Eigentuemers misstraut, schlicht falsch.
        reason = ("git ist nicht installiert" if git_missing
                  else "git lieferte keinen Stand")
        return ("{0}-{1}\n{2} - ob der Arbeitsbaum lokale Aenderungen enthaelt, "
                "laesst sich nicht sagen.".format(head, revision, reason))
    return head + "\nGit-Stand nicht verfuegbar."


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

    if column == "url":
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


# Die Spalte "URL": woran man bei der Adresse eines Produkts ist.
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
# Die Adresse geht, aber Pruefquelle und Datei beim Hersteller passen nicht
# zusammen - siehe source_lag().
D_LAG = ("≠", "v_neuer")
D_ORDER = {"‼": 0, "✗": 1, "≠": 2, "!": 3, "–": 4, "↻": 5, "✓": 6, "": 7}

# Wo ein Download zu holen ist - fuer das Ausgrauen von "Von URL laden".
D_LOADABLE = (D_FIXED[0], D_RESOLVED[0], D_VERSIONED[0], D_STALE[0], D_BROKEN[0],
              D_LAG[0])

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
    found = url_versions(url)
    return found[0] if found else ""


def url_versions(url):
    """Alle Punktzahlen in Pfad und Abfrage einer Adresse, in der Reihenfolge dort."""
    import urllib.parse
    parts = urllib.parse.urlparse(str(url or "").strip())
    return re.findall(r"\d+(?:\.\d+)+", parts.path + "?" + parts.query)


def url_behind(url, vendor):
    """
    Ob der Hersteller weiter ist als die Version in einer festen Adresse:
    (veraltet, versionsnummer). Die Versionsnummer ist die, an der man es
    sieht - fuer die Meldung; "" wenn in der Adresse keine steht.

    Gemessen wird an der Adresse und nicht an der lokalen Datei: Wer die
    neue Datei von Hand abgelegt hat, hat lokal die aktuelle Version, und
    "Von URL laden" holte trotzdem die alte zurueck. Umgekehrt ist eine
    schon angepasste Adresse nicht veraltet, nur weil lokal noch die alte
    Datei liegt.

    In einer Adresse stehen oft mehrere Punktzahlen, und die erste ist
    nicht immer die Version: ".../stable/7.4/7.4.15/zabbix_agent2-7.4.15-..."
    beginnt mit dem Zweig, "v2.56.0.windows.2/Git-2.56.0.2-64-bit.exe" mit
    einer abgeschnittenen Nummer. Veraltet ist die Adresse deshalb nur,
    wenn der Hersteller weiter ist als JEDE davon - im Zweifel bleibt es
    beim "!", das nichts Falsches behauptet. Genannt wird die mit den
    meisten Stellen.
    """
    found = url_versions(url)
    if not found:
        return False, ""
    shown = max(found, key=lambda number: number.count("."))
    vendor = str(vendor or "").strip()
    behind = bool(vendor) and all(
        comparison_vendor(vendor, number)[0] == V_NEWER[0] for number in found)
    return behind, shown


def _lag_note(lag):
    """Der Mouse-Over-Text zu D_LAG."""
    return ("≠  Prüfquelle und Datei beim Hersteller passen nicht zusammen\n\n"
            + lag + "\n\nDie Adresse selbst ist in Ordnung: „Von URL laden“ holt "
            "die Datei, die dort jetzt liegt. Maßgeblich ist danach, was „Analysieren“ "
            "in der Datei findet - nicht die Prüfquelle.")


def _megabytes(size):
    return "{0:.1f} MB".format(size / 1048576)


# So viele Zahlen muss eine Version mindestens haben, damit ihr Auftauchen im
# Dateinamen etwas beweist. "3.13" steht auch in python-3.13.17-amd64.exe.
RELEASE_NUMBERS = 3


def carries_version(name, version):
    """
    Ob ein Dateiname die Zahlen einer Version nennt - hintereinander und in
    dieser Reihenfolge.

    OpenJDK21U-jre_x64_windows_hotspot_21.0.13.1_2.msi nennt 21.0.13.1.2,
    obwohl zwischen der 1 und der 2 ein Unterstrich steht und davor "21" und
    "64" anderes bedeuten. python-3.13.17-amd64.exe nennt dagegen nicht
    3.13.9: dort liest die Pruefregel die falsche Stelle.

    @param name    Dateiname beim Hersteller
    @param version die gemeldete Version
    @return True, wenn mindestens RELEASE_NUMBERS Zahlen darin stehen
    """
    wanted = tuple(int(number) for number in re.findall(r"\d+", str(version or "")))
    have = tuple(int(number) for number in re.findall(r"\d+", str(name or "")))
    if len(wanted) < RELEASE_NUMBERS:
        return False
    return any(have[start:start + len(wanted)] == wanted
               for start in range(len(have) - len(wanted) + 1))


def vendor_file_is_local(check, local):
    """
    Ob die Datei, die der Hersteller jetzt unter der Adresse ausliefert,
    genau die lokale ist: derselbe Name und, wo bekannt, dieselbe Groesse.

    Das gilt nur, wo sich die lokale Datei sicher einer Herstellerdatei
    zuordnen laesst (siehe source_lag) und nie fuer Archive.

    @param check Inhalt von check.json
    @param local wie bei source_lag()
    @return True oder False
    """
    probe = check.get("download_probe")
    if check.get("download_error") or not isinstance(probe, dict) or not probe:
        return False
    name = str(probe.get("name") or "").strip()
    known = str(local.get("name") or "").strip()
    kept = int(local.get("size") or 0)
    if (not name or name.lower().endswith(".zip") or not known or not kept
            or kept != int(local.get("installer_size") or 0)):
        return False
    size = int(probe.get("size") or 0)
    return name == known and (not size or size == kept)


def vendor_notation_only(check, local, vendor):
    """
    Ob sich "Version Hersteller" und "Version lokal" nur in der Schreibweise
    unterscheiden: dieselbe Datei, und ihr Name nennt die gemeldete Version.

    Die Pruefregel liest dann den richtigen Release; die MSI fuehrt ihn bloss
    anders. Gemessen an Eclipse Temurin: der Release 21.0.13.1+2 steht in der
    MSI als 21.0.13.10002, der 21.0.12.1+1 als 21.0.12.101 - die Fuellbreite
    wechselt, und keine Regel kann das nachbilden. Ein Zeichen "Hersteller
    aelter" oder "Hersteller neuer" waere hier falsch.

    @param check  Inhalt von check.json
    @param local  wie bei source_lag()
    @param vendor die gemeldete Version
    @return True, wenn nur die Schreibweise abweicht
    """
    if not vendor or not vendor_file_is_local(check, local):
        return False
    return carries_version(str(check["download_probe"].get("name") or ""), vendor)


def source_lag(source, check, local):
    """
    Ob die Prüfquelle der Datei beim Hersteller hinterherhinkt - ein Text,
    sonst "".

    Vier Zeichen dafuer, alle aus der Kopfprobe (check.json,
    "download_probe"), ohne die Datei zu laden:

      * Der Dateiname trägt eine höhere Version, als die Quelle meldet.
        Chocolatey nannte FileZilla 3.71.1, als der Hersteller schon 3.72.0
        auslieferte.
      * Die Datei beim Hersteller ist eine andere als die lokale (Name
        oder Größe), die Quelle meldet aber keine neuere Version - oder
        gar keine, wie bei einer Adresse ohne Versionsnummer.

      * Die Quelle meldet WENIGER, als lokal liegt (die Spalte Version zeigt
        dann den roten Pfeil): Sie hinkt hinterher oder liest die falsche
        Stelle - etwa einen anderen Zweig. Gemessen an Python 3.13: eine Liste
        mit allen Veroeffentlichungen, deren hoechster Treffer 3.13.9 war,
        waehrend 3.13.17 laengst lokal lag.
      * Die Quelle meldet MEHR als lokal, die Adresse liefert aber weiter
        dieselbe Datei wie lokal. Zu der gemeldeten Version gibt es dort
        (noch) keinen Installer - 3.13.18 erschien nur als Quelltext -, und
        "Von URL laden" holte immer wieder den alten Stand.

    Ein Vergleich mit der lokalen Datei gilt nur, wo sich die lokale
    Datei sicher einer Herstellerdatei zuordnen lässt: wurde sie von Hand
    ausgetauscht, passt vendor_filename_size nicht mehr zu ihrer Größe.
    Archive (ZIP) werden nicht verglichen, denn lokal liegt, was darin
    steckt.

    @param source [source] aus product.toml
    @param check  Inhalt von check.json (nach current_check())
    @param local  {"name", "size", "installer_size", "version"}: der
                  Name, den die lokale Datei beim Hersteller trug, die
                  Größe zu diesem Namen, die Größe der Datei jetzt und die
                  lokale Produktversion
    @return die Meldung oder ""
    """
    probe = check.get("download_probe")
    if check.get("download_error") or not isinstance(probe, dict) or not probe:
        return ""
    name = str(probe.get("name") or "").strip()
    vendor = "" if check.get("error") else str(check.get("version") or "").strip()

    numbers = downloadurl.version_key(name)[0] if name else ()
    if numbers and vendor:
        in_name = ".".join(str(number) for number in numbers)
        if comparison_vendor(vendor, in_name)[0] == V_OLDER[0]:
            return ("Die Datei unter der Adresse heißt {0} und trägt damit "
                    "die Version {1}, die Prüfquelle meldet aber nur {2}. "
                    "Die Quelle hinkt hinterher."
                    .format(name, in_name, vendor))

    if not name or name.lower().endswith(".zip"):
        return ""
    known = str(local.get("name") or "").strip()
    kept = int(local.get("size") or 0)
    if not known or not kept or kept != int(local.get("installer_size") or 0):
        return ""
    local_version = str(local.get("version") or "").strip()
    relation = (comparison_vendor(vendor, local_version)[0]
                if vendor and local_version else "")
    # Nennt der Name der Datei die gemeldete Version, liest die Regel den
    # richtigen Release - dann ist "weniger" nur eine andere Schreibweise.
    if relation == V_OLDER[0] and not carries_version(name, vendor):
        return ("Die Prüfquelle meldet nur {0}, die lokale Datei ({1}) trägt aber {2}. "
                "Die Quelle liefert vermutlich nicht die neueste Version: sie hinkt "
                "hinterher, oder die Regel liest die falsche Stelle (etwa einen "
                "anderen Zweig).".format(vendor, known, local_version))
    size = int(probe.get("size") or 0)
    if name == known and (not size or size == kept):
        if relation == V_NEWER[0]:
            return ("Die Prüfquelle meldet {0} (lokal: {1}), die Adresse liefert aber "
                    "weiter dieselbe Datei wie lokal ({2}). Entweder gibt es zu dieser "
                    "Version dort noch keinen Installer, oder die Regel für die Adresse "
                    "liest daneben - \"Von URL laden\" holt sonst wieder nur den alten "
                    "Stand.".format(vendor, local_version, name))
        return ""
    now = "{0} ({1})".format(name, _megabytes(size)) if size else name
    then = "{0} ({1})".format(known, _megabytes(kept))
    if not vendor:
        return ("Beim Hersteller liegt eine andere Datei als lokal: {0}, "
                "lokal {1}. Eine Prüfquelle nennt keine Version dazu."
                .format(now, then))
    shown = local_version or "?"
    if relation == V_NEWER[0]:
        return ""          # Ein Update, das die Spalte Version schon zeigt.
    return ("Beim Hersteller liegt eine andere Datei als lokal: {0}, lokal {1}. "
            "Die Prüfquelle meldet aber weiter {2} (lokal: {3}) - sie hinkt "
            "hinterher, oder die Datei wurde unter derselben Version neu "
            "gebaut.".format(now, then, vendor, shown))


def download_state(source, check, vendor_char, needs_installer=True, lag=""):
    """
    Die Spalte "URL": (zeichen, tag, erklaerung).

    source ist [source] aus product.toml, check der Inhalt von check.json.
    Die Erklaerung ist der Mouse-Over-Text der Zelle und sagt, was zu tun
    ist - das Zeichen allein erklaert sich nicht.

    vendor_char (Hersteller gegen lokal) entscheidet nichts mehr und bleibt
    nur fuer die Aufrufer stehen: ob eine feste Adresse veraltet ist, misst
    url_behind() an der Adresse selbst.

    lag ist die Meldung von source_lag(); eine sonst einwandfreie Adresse
    (✓ oder ↻) zeigt dann D_LAG statt des Hakens.
    """
    if not needs_installer:
        return "", "", ""
    url = str(source.get("url") or "").strip()
    if downloadurl.has_rule(source):
        problem = str(check.get("download_error") or "").strip()
        found = str(check.get("download_url") or "").strip()
        if problem:
            return D_BROKEN + (
                "✗  Adresse ließ sich nicht ablesen\n\n"
                "Die Download-Adresse wird ermittelt (urlRegex), das ist beim "
                "letzten „Versionen prüfen“ aber gescheitert:\n" + problem
                + "\n\nPrüfen ohne zu laden: Produkt → Download-Adresse "
                "einrichten … → „Seite holen“.",)
        if lag:
            return D_LAG + (_lag_note(lag),)
        return D_RESOLVED + (
            "↻  Adresse wird bei jedem Laden abgelesen - alles in Ordnung\n\n"
            "Die Download-Adresse wird bei jedem „Von URL laden“ neu von der "
            "Seite des Herstellers abgelesen (urlRegex) und veraltet deshalb "
            "nicht.\n\n"
            + ("Zuletzt ermittelt: " + found if found else
               "Noch nicht ermittelt - „Versionen prüfen“ zeigt sie hier an."),)
    if not url:
        return D_NONE + (
            "–  Keine Download-Adresse\n\n"
            "Die Installerdatei wird von Hand unter files/ abgelegt; „Von URL "
            "laden“ überspringt dieses Produkt.\n\n"
            "Gibt es beim Hersteller eine feste Adresse ohne Versionsnummer, "
            "gehört sie nach [source] url. Enthält sie eine Versionsnummer, "
            "besser Produkt → Download-Adresse einrichten … - dort wird sie "
            "von einer Seite des Herstellers abgelesen.",)
    problem = str(check.get("download_error") or "").strip()
    if problem:
        return D_BROKEN + (
            "✗  Adresse nicht abrufbar\n\n"
            "Die feste Download-Adresse (url) ließ sich beim letzten „Versionen "
            "prüfen“ nicht abrufen:\n" + problem + "\n\n" + url,)
    behind, in_url = url_behind(url, check.get("version"))
    if not in_url:
        if lag:
            return D_LAG + (_lag_note(lag),)
        return D_FIXED + (
            "✓  Feste Adresse ohne Versionsnummer - alles in Ordnung\n\n"
            "Feste Download-Adresse ohne Versionsnummer - der Hersteller "
            "liefert dort immer die aktuelle Datei.\n\n" + url,)
    if check.get("error") or not check.get("version"):
        return D_VERSIONED + (
            "!  Adresse enthält eine Versionsnummer - Aktualität unbekannt\n\n"
            "Die Adresse enthält die feste Versionsnummer " + in_url + ". "
            "Ohne erfolgreiche Herstellerprüfung ist nicht bekannt, ob sie "
            "die neueste Fassung liefert. „Versionen prüfen“ erneut ausführen.\n\n"
            + HOW_TO_RESOLVE,)
    if behind:
        return D_STALE + (
            "‼  Adresse ist veraltet - es würde die alte Version geladen\n\n"
            "Die Adresse enthält die feste Versionsnummer " + in_url + ", beim "
            "Hersteller gibt es aber schon eine neuere Version ("
            + str(check.get("version") or "?") + "). „Von URL laden“ lädt "
            "deshalb wieder die alte Datei.\n\n" + HOW_TO_RESOLVE
            + " Oder [source] url von Hand anpassen.",)
    return D_VERSIONED + (
        "!  Adresse enthält eine Versionsnummer - noch aktuell, "
        "veraltet aber beim nächsten Release\n\n"
        "Die Adresse enthält die feste Versionsnummer " + in_url + " und "
        "veraltet mit dem nächsten Release des Herstellers.\n\n" + HOW_TO_RESOLVE,)


def fixed_version_hint(source, before, after, check, file_mtime=None):
    """
    (text, vorschlag), wenn eine neue Datei unter einer von Hand
    festgehaltenen Produktversion haengen bliebe - sonst ("", "").

    Der Fall: [source] version steht fest, weil die Datei ihre
    Produktversion nicht verraet (WebView2 meldet 1.3.271.7, die Version
    seines Installers). "Von URL laden" holt eine neue Datei - von einer
    versionslosen Adresse also die jeweils aktuelle -, die Produktversion
    bleibt aber stehen. Das Paket traegt dann 153, installiert 154, und
    beim naechsten Update haelt der Client seine 154 fuer neuer als das
    Paket und ueberspringt es.

    Vorgeschlagen wird die Herstellerversion aus check.json, wenn der
    Hersteller weiter ist als der feste Wert und die Datei ihn
    wahrscheinlich enthaelt. Das ist der Fall, wenn
      * sie in diesem Lauf neu gekommen ist, oder
      * sie NACH der letzten Versionspruefung von einer Adresse geladen
        wurde, die immer die neueste Fassung liefert - versionslos (✓)
        oder ermittelt (↻).
    Nur das erste reichte nicht: wer die Datei schon geladen und
    analysiert hatte, bekam beim naechsten "Analysieren" keinen Hinweis
    mehr, weil sich die Datei da ja nicht mehr aenderte.

    file_mtime ist der Zeitstempel der Installerdatei (Sekunden). Vorschlag
    heisst: das Feld im Bestaetigungsfenster ist vorbelegt, geschrieben
    wird erst mit "Uebernehmen".
    """
    import datetime
    fixed = str(source.get("version") or "").strip()
    vendor = str((check or {}).get("version") or "").strip()
    if not fixed or not vendor or not after:
        return "", ""
    if comparison_vendor(vendor, fixed)[0] != V_NEWER[0]:
        return "", ""
    changed = bool(before) and (
        (before.get("size"), before.get("vendor_filename"))
        != (after.get("size"), after.get("vendor_filename")))
    url = str(source.get("url") or "").strip()
    # Eine feste Adresse mit Versionsnummer liefert genau diese Version -
    # auch wenn die Datei sich aendert (neu signiert). Ist der Hersteller
    # weiter als die Adresse, waere seine Version als Vorschlag falsch.
    # Zeigt die Adresse dagegen schon auf seine Version (von Hand
    # angepasst), ist die neue Datei eben diese, und der Hinweis gehoert hin.
    if url and not downloadurl.has_rule(source) and url_behind(url, vendor)[0]:
        return "", ""
    from_latest = downloadurl.has_rule(source) or (url and not url_version(url))
    fresh = False
    try:
        checked = datetime.datetime.fromisoformat(str(check.get("checked_at") or ""))
        fresh = bool(file_mtime) and file_mtime >= checked.timestamp()
    except ValueError:
        pass
    if not (changed or (from_latest and fresh)):
        return "", ""
    return ("Die Datei ist neuer als die Produktversion: die steht fest in [source] "
            "version ({0}) und bewegt sich nicht mit - die Datei selbst meldet "
            "nur {1}. Beim Hersteller ist {2} aktuell; vermutlich ist das die "
            "Version in der neuen Datei. Das Feld Version ist damit vorbelegt - "
            "bitte pruefen. Bliebe es bei {0}, hielte der Client die installierte "
            "Version spaeter fuer neuer als das Paket und uebersprunge Updates."
            .format(fixed, after.get("version") or "nichts", vendor), vendor)


def stale_url_warning(source, check, vendor_char, local):
    """
    Die Warnung vor "Von URL laden", wenn eine feste Adresse mit
    Versionsnummer auf eine Version zeigt, die der Hersteller schon
    ueberholt hat. "" sonst. Geladen wird trotzdem - die Datei koennte neu
    signiert sein -, aber niemand soll sich ueber die alte Version wundern.

    Gemessen wird wie in der Spalte URL an der Adresse (url_behind());
    vendor_char entscheidet nichts mehr.
    """
    if downloadurl.has_rule(source):
        return ""
    behind, in_url = url_behind(source.get("url"), check.get("version"))
    if not behind:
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
    try:
        body = product_prefix() + product_id + "_"
    except FrameworkError:
        # Nur eine Anzeige; den Fehler meldet das Panel beim Start.
        return ""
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


def vendor_summary(products):
    stale, current, unknown = [], [], []
    for product_id in products:
        info = product_status(product_id)
        char, _tag = comparison_vendor(info.get("vendor", ""), info.get("version", ""))
        if info.get("vendor_error") or char in ("", "?"):
            unknown.append(product_id)
        elif char == V_NEWER[0]:
            stale.append("{0} ({1} -> {2})".format(
                product_id, info["version"], info["vendor"]))
        else:
            current.append(product_id)
    return stale, current, unknown


def current_check(source, check):
    """
    Das Ergebnis der letzten Versionspruefung, soweit es noch zur
    product.toml passt.

    check.json haelt fest, welche Pruefadresse gefragt wurde ("url"). Steht
    in product.toml inzwischen eine andere - oder keine mehr -, gehoeren
    Version und Fehler darin zu einer Auskunft, die niemand mehr einholt:
    die Liste zeigte sonst dauerhaft einen Fehler oder eine Version, die
    "Versionen pruefen" nie wieder anfasst. Dann zaehlt beides nicht mehr,
    bis neu geprueft ist. Die Angaben zur Download-Adresse bleiben; sie
    haengen an urlRegex, nicht an checkUrl.

    Eine check.json ohne "url" (aeltere Fassung) gilt weiter.

    @param source [source] aus product.toml
    @param check  Inhalt von check.json
    @return check oder eine Kopie ohne version/error/checked_at
    """
    if "url" not in check:
        return check
    current = str(source.get("checkUrl") or "").strip()
    if str(check.get("url") or "").strip() == current:
        return check
    return {key: value for key, value in check.items()
            if key not in ("version", "error", "checked_at")}


def product_status(product_id, dist_dir=None):
    """Alles, was die Uebersicht ueber ein Produkt anzeigt."""
    directory = os.path.join(ROOT, "products", product_id)
    info = {
        "id": product_id, "type": "?", "version": "-", "package": "-",
        "installer": "fehlt", "probe": "fehlt", "dist": "-",
        "needs_installer": True,
        "download": "", "download_tag": "", "download_note": "",
        "can_fetch": False, "url_warning": "", "source_lag": "",
        "vendor_notation": False,
        "problem": "",
        "vendor": "", "vendor_checked": "", "vendor_error": "",
    }

    try:
        with open(os.path.join(directory, "product.toml"), "rb") as handle:
            cfg = tomllib.load(handle)
    except Exception:  # noqa: BLE001 - defekte TOML soll die Liste nicht sprengen
        info["type"] = "product.toml fehlerhaft"
        return info

    source = cfg.get("source", {})
    errors = review_mod.configuration_errors(cfg)
    if errors:
        info["type"] = "product.toml fehlerhaft"
        info["problem"] = "; ".join(errors)
        return info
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

    probe_data = {}
    probe_path = os.path.join(directory, "probe.json")
    if info["needs_installer"] and os.path.isfile(probe_path):
        import json
        try:
            with open(probe_path, encoding="utf-8") as handle:
                data = json.load(handle)
            info["version"] = review_mod.product_version(cfg, data) or "-"
            probe_data = data
            matching = data.get("installer") == os.path.basename(path)
            info["probe"] = ("aktuell" if matching and data.get("size") == size and size
                             else "veraltet")
            # Ein Treiberpaket ist der ganze Ordner; die .inf allein hat ein
            # paar Kilobyte, und "0.0 MB" saehe aus wie eine leere Datei.
            if info["probe"] == "aktuell" and data.get("package_size"):
                info["installer"] = "{0:.1f} MB".format(data["package_size"] / 1048576)
        except Exception:  # noqa: BLE001
            info["probe"] = "unlesbar"

    # Die zurueckgeholten Pakete tragen die opsi-ID, also mit Praefix.
    info["dist"] = dist_version(product_id, dist_dir or dist_directory()) or "-"

    # Was beim Hersteller steht, kommt aus check.json - geschrieben von
    # "Versionen pruefen" dort, wo es Internet gibt, gelesen ueberall.
    check_result = current_check(source, versioncheck.read(product_id))
    info["vendor"] = check_result.get("version", "")
    info["vendor_checked"] = check_result.get("checked_at", "")
    info["vendor_error"] = check_result.get("error", "")
    if info["vendor_error"]:
        info["vendor"] = (info["vendor"] + " ?" if info["vendor"] else "?")

    # Die Download-Adresse: woran man bei ihr ist, und ob "Von URL laden"
    # fuer dieses Produkt ueberhaupt etwas zu tun hat.
    vendor_char = comparison_vendor(info["vendor"], info["version"])[0]
    if info["needs_installer"]:
        local_file = {
            "name": probe_data.get("vendor_filename", ""),
            "size": probe_data.get("vendor_filename_size", 0),
            "installer_size": size, "version": info["version"]}
        info["source_lag"] = source_lag(source, check_result, local_file)
        if not info["vendor_error"]:
            info["vendor_notation"] = vendor_notation_only(
                check_result, local_file, info["vendor"])
    (info["download"], info["download_tag"],
     info["download_note"]) = download_state(
        source, check_result, vendor_char, info["needs_installer"],
        lag=info["source_lag"])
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
    return review_mod.bump_package_version(path, log)
