#!/usr/bin/env python3
"""
opsi_panel.py - Steuerung der gesamten Werkzeugkette.

  Von URL laden -> Analysieren -> Hochladen -> Paket bauen ->
  Auf Depot einspielen -> Paket abholen

Zwei Betriebsarten:

  Oberflaeche (Vorgabe):
      python bin\\win\\opsi_panel.py

  Kopflos, fuer geplante Aufgaben:
      python bin\\win\\opsi_panel.py --cli --products 7zip --all-steps
      python bin\\win\\opsi_panel.py --cli --all --steps sync,build --bump

Der kopflose Kern ist derselbe Code, den die Oberflaeche benutzt. Die
Oberflaeche ist nur eine Huelle darum - deshalb laesst sich alles auch
ohne Bildschirm automatisieren.
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fetch as fetch_mod          # noqa: E402
import ofwhttp                     # noqa: E402
import msuimport as msuimport_mod  # noqa: E402
import newproduct as newproduct_mod  # noqa: E402
import probe as probe_mod          # noqa: E402
import review as review_mod        # noqa: E402
import transport                   # noqa: E402
import versioncheck                # noqa: E402

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Die Oberflaeche benutzt Umlaute. Damit dieselben Texte im kopflosen
# Betrieb nicht an der Kodierung der Windows-Konsole scheitern, wird die
# Ausgabe auf UTF-8 gestellt; errors="replace" verhindert, dass ein
# einzelnes Zeichen einen ganzen Lauf abbricht.
for _strom in (sys.stdout, sys.stderr):
    try:
        _strom.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

ALL_STEPS = ("fetch", "probe", "sync", "build", "publish", "retrieve")
DEFAULT_STEPS = ("fetch", "probe", "sync", "build", "retrieve")

# Beschriftungen der Schritte. Die Schluessel (fetch, probe, ...) sind
# die Namen fuer --steps auf der Kommandozeile und bleiben unveraendert;
# hier steht nur, was der Benutzer liest.
#
# Die Buttons sind in der Oberflaeche danach gruppiert, WO ein Schritt
# laeuft. Dadurch muss nicht in jeder Beschriftung "Server" stehen -
# das sagt schon die Gruppe.
STEP_LABELS = {
    "fetch": "Von URL laden",
    "probe": "Analysieren",
    "sync": "Hochladen",
    "build": "Paket bauen",
    "publish": "Auf Depot einspielen",
    "retrieve": "Paket abholen",
    # Kein Schritt im Ablaufraster, sondern ein eigener Knopf - siehe
    # step_edit().
    "edit": "Paket bearbeiten",
    # Ebenfalls ein eigener Knopf, und bewusst NICHT in ALL_STEPS: die
    # Pruefung braucht Internet, das es nur auf dem Staging-System gibt.
    # In "Alles ausfuehren" liefe sie am opsi-Server in lauter
    # Zeitueberschreitungen - siehe step_check().
    "check": "Versionen prüfen",
}

# Laengere Erklaerung, erscheint beim Ueberfahren in der Statuszeile.
STEP_HINTS = {
    "fetch": "Lädt die Installerdatei von der in product.toml hinterlegten "
             "Adresse ([source] url) herunter. Danach läuft 'Analysieren' "
             "automatisch.",
    "edit": "Öffnet das Bestätigungsfenster mit allen Angaben aus "
            "product.toml, ohne die Installerdatei neu zu analysieren.",
    "probe": "Liest Version, MSI-ProductCode und Features aus der "
             "Installerdatei und schreibt probe.json.",
    "sync": "Überträgt das Repository auf den opsi-Server "
            "(rsync über WSL bzw. scp).",
    "build": "Führt auf dem Server opsi-build.sh aus: erzeugt das "
             "Quellverzeichnis und ruft opsi-makepackage auf.",
    "publish": "Spielt das gebaute Paket mit opsi-package-manager auf dem "
               "Depot ein.",
    "retrieve": "Holt .opsi, .opsi.md5 und .opsi.zsync vom Server nach dist/.",
    "check": "Fragt bei der in [source] checkUrl hinterlegten Adresse nach, "
             "welche Version der Hersteller anbietet. Braucht Internet.",
}

# Die Schritte, gruppiert danach, WESSEN Dateien betroffen sind.
#
# Nicht danach, wo die Arbeit ablaeuft: "Hochladen" und "Paket abholen"
# betreffen Dateien auf diesem Rechner - das eine verschickt sie, das
# andere holt sie nach dist/. "Paket bauen" und "Auf Depot einspielen"
# fassen lokal dagegen nichts an, die laufen vollstaendig auf dem Server.
STEP_GROUPS = (
    ("Auf diesem Rechner:", ("fetch", "probe", "sync", "retrieve")),
    ("Auf dem Server:", ("build", "publish")),
)


# Praefix der iid im Baum fuer Zeilen, die es nur auf dem Server gibt.
# Damit kollidieren sie nicht mit den lokalen Produkt-IDs.
NUR_SERVER = "@server:"

# Schritte, die ein lokales Produktverzeichnis brauchen. Fuer eine Zeile,
# die es nur auf dem Server gibt, sind sie sinnlos und werden ausgegraut.
BRAUCHT_LOKAL = ("fetch", "probe", "edit", "check", "sync", "build")

# Schritte, die auf diesem Rechner laufen. Runner.run fuehrt sie fuer alle
# Produkte aus, BEVOR hochgeladen wird - alles uebrige danach.
LOKALE_SCHRITTE = ("fetch", "probe", "edit", "check")

# Schritte, die den Stand auf dem Server veraendern. Nach ihnen gleicht das
# Panel die Liste von selbst mit dem Server ab.
SCHRITTE_MIT_SERVERWIRKUNG = ("sync", "build", "publish", "cleanup")


def serverabgleich_noetig(steps, ok):
    """
    Ob nach einem Lauf der Serverstand neu abgerufen wird: wenn einer der
    Schritte den Server veraendert hat und mindestens ein Produkt dabei
    erfolgreich war. Ohne das zeigten "Version Server" und "Version Depot"
    nach dem Einspielen weiter den alten Stand, und die Zeichen dazwischen
    behaupteten, es stuende noch etwas aus.
    """
    return bool(ok) and any(step in SCHRITTE_MIT_SERVERWIRKUNG for step in steps)


class Stopped(Exception):
    """Der Benutzer hat den ganzen Durchgang abgebrochen."""


class Uebersprungen(Exception):
    """
    Der Benutzer hat nur dieses eine Produkt verworfen.

    Unterschied zu Stopped: dort endet der ganze Durchgang, hier geht es
    mit dem naechsten Produkt weiter. Wer bei einem von fuenf Produkten
    im Bestaetigungsfenster abbricht, meint selten alle fuenf.
    """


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


def display_step_label(step):
    """Hilfsfunktion fuer GUI-Labels: cleanup ist ein direkter Button,
    nicht Teil des normalen Workflow-Rasters."""
    if step == "cleanup":
        return "Server-Ordner bereinigen"
    return STEP_LABELS[step]


def display_step_hint(step):
    """Hilfsfunktion fuer GUI-Tooltips: cleanup ist als eigener Button
    bewusst nicht im normalem Schritt-Set vorhanden."""
    if step == "cleanup":
        return (
            "Entfernt nur Build- und Dist-Artefakte auf dem Server, aber "
            "nicht den produktiven Source-Checkout unter products/."
        )
    return STEP_HINTS[step]


def server_cleanup_command(product_id, remote_root):
    """
    Entfernt nur Server-Artefakte, nie den Source-Checkout in products/.

    Sicheres Verhalten:
      - build/<pid> wird geloescht
      - Paketdateien in dist/ mit dem Produktpraefix werden geloescht
      - products/<pid> bleibt vollstaendig intakt
    """
    remote_root = (remote_root or "").strip().rstrip("/")
    if not remote_root:
        raise ValueError("remote_root darf nicht leer sein")

    product_prefix_value = product_prefix()
    build_dir = remote_root + "/build/" + product_id
    dist_prefix = remote_root + "/dist/" + product_prefix_value + product_id + "_"
    escaped_build = build_dir.replace('"', '\\"')
    escaped_prefix = dist_prefix.replace('"', '\\"')
    return (
        'rm -rf -- "{build_dir}"; '
        'for path in "{dist_prefix}"*; do '
        'if [ -e "$path" ]; then rm -rf -- "$path"; fi; '
        'done; true'.format(build_dir=escaped_build, dist_prefix=escaped_prefix)
    )


def aufraeum_befehl(produkte, remote_root):
    """Das Aufraeumen aller Produkte in EINEM Aufruf - siehe server_cleanup_command()."""
    return "; ".join(server_cleanup_command(p, remote_root) for p in produkte)


# Letzte Zeile von opsi-build.sh: welche Produkte geklappt haben.
ERGEBNIS_MARKE = "OFW-ERGEBNIS"


def server_befehl(remote_root, produkte, bauen, einspielen, properties="keep",
                  depot="", stop_on_error=False):
    """
    Der EINE Aufruf von opsi-build.sh fuer alle Produkte einer Serverphase.

    Frueher gab es je Produkt eine SSH-Verbindung fuers Bauen und eine
    fuers Einspielen. opsi-build.sh nimmt aber ohnehin mehrere Produkte
    und --publish; das Panel nutzte das nur nicht.

    Jeder uebernommene Wert geht durch shlex.quote: Produkt-IDs, der Pfad
    auf dem Server, Properties-Modus und Depot stammen aus Dateien, die
    jemand von Hand pflegt.
    """
    argumente = []
    if einspielen:
        argumente.append("--publish" if bauen else "--only-publish")
        argumente += ["--properties", properties or "keep"]
        if depot:
            argumente += ["--depot", depot]
    if stop_on_error:
        argumente.append("--stop-on-error")
    argumente += list(produkte)
    return "cd {0} && bash bin/build/opsi-build.sh {1}".format(
        shlex.quote(remote_root), " ".join(shlex.quote(a) for a in argumente))


def lies_ergebnis(ausgabe):
    """
    (erfolgreich, fehlgeschlagen) aus der Ergebniszeile von opsi-build.sh.

    None, wenn sie fehlt: dann ist das Skript vorher abgebrochen, oder auf
    dem Server liegt noch eine Fassung ohne diese Zeile.
    """
    for zeile in reversed((ausgabe or "").splitlines()):
        zeile = zeile.strip()
        if not zeile.startswith(ERGEBNIS_MARKE + " "):
            continue
        felder = {}
        for teil in zeile.split()[1:]:
            name, _, wert = teil.partition("=")
            felder[name] = [p for p in wert.split(",") if p]
        return felder.get("erfolgreich", []), felder.get("fehlgeschlagen", [])
    return None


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


# Die Ueberschrift der schmalen Vergleichsspalten. Als Zeichen (U+21D4)
# waere der Pfeil nur so gross wie die Ueberschriftenschrift, und die gilt
# in ttk fuer alle Spalten gemeinsam. Deshalb ein Bild: Tk 9 liest SVG
# selbst, Text kennt dessen Renderer nicht - der Pfeil ist als Pfad
# gezeichnet. Ohne SVG-Unterstuetzung bleibt es beim Zeichen.
#
# Zwei Eigenheiten von ttk: Ein Bild in der Spaltenueberschrift steht
# immer am rechten Rand (Layout "side right") - dafuer der eigene Stil in
# mittiges_ueberschriften_layout(). Und Bild und Text teilen sich dann
# denselben Platz; der Sortierpfeil ist deshalb Teil des Bildes.
PFEIL_ZEICHEN = "\u21d4"
PFEIL_PFAD = ('<path d="M7 2 L2 7 L7 12 M17 2 L22 7 L17 12 M4 5 H20 M4 9 H20" '
              'fill="none" stroke="#202020" stroke-width="1.8" '
              'stroke-linecap="round" stroke-linejoin="round"/>')
# Wie das Zeichen hinter den anderen Ueberschriften: ▲ aufsteigend, ▼ absteigend.
SORTIER_PFAD = {None: "",
                "auf": '<path d="M29 10 L32.5 4 L36 10 Z" fill="#202020"/>',
                "ab": '<path d="M29 4 L36 4 L32.5 10 Z" fill="#202020"/>'}
VERGLEICH_STIL = "Vergleich.Treeview"


def pfeil_bilder(widget):
    """
    Die Doppelpfeile als Bilder in Bildschirmgroesse, je Sortierrichtung
    (None, "auf", "ab") eines - oder None ohne SVG-Unterstuetzung.
    """
    import tkinter
    faktor = widget.winfo_fpixels("1i") / 96.0
    bilder = {}
    try:
        for richtung, sortierung in SORTIER_PFAD.items():
            breite = 24 if richtung is None else 38
            bilder[richtung] = tkinter.PhotoImage(
                master=widget, format="svg",
                data=('<svg xmlns="http://www.w3.org/2000/svg" width="{0}" height="{1}" '
                      'viewBox="0 0 {2} 14">{3}{4}</svg>').format(
                          round(breite * 0.85 * faktor), round(12 * faktor), breite,
                          PFEIL_PFAD, sortierung))
    except tkinter.TclError:
        return None
    return bilder


def mittiges_ueberschriften_layout(style):
    """
    Der Stil VERGLEICH_STIL: wie Treeview, nur steht ein Bild in der
    Spaltenueberschrift mittig statt am rechten Rand. Ueberschriften mit
    Text sehen unveraendert aus - das Bild-Element ist bei ihnen leer.
    """
    style.layout(VERGLEICH_STIL + ".Heading", [
        ("Treeheading.cell", {"sticky": "nswe"}),
        ("Treeheading.border", {"sticky": "nswe", "children": [
            ("Treeheading.padding", {"sticky": "nswe", "children": [
                ("Treeheading.image", {"sticky": ""}),
                ("Treeheading.text", {"sticky": "we"}),
            ]}),
        ]}),
    ])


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


def msu_modus_zustand(modus, vorhandene, vorlage=""):
    """Startzustand der drei Arbeitsweisen im MSU-Verwaltungsdialog."""
    vorlage = vorlage if vorlage in vorhandene else (vorhandene[0] if vorhandene else "")
    if modus == "bearbeiten":
        return {"vorlage": vorlage, "produkt": vorlage, "laden": bool(vorlage)}
    if modus == "kopieren":
        return {"vorlage": vorlage, "produkt": "", "laden": bool(vorlage)}
    return {"vorlage": "", "produkt": "", "laden": False}


# =====================================================================
# Zustand der Produkte fuer die Uebersicht
# =====================================================================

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


# =====================================================================
# Der Kern - wird von CLI und Oberflaeche gleichermassen benutzt
# =====================================================================

class Runner:
    def __init__(self, log=print, bump=False, properties="keep",
                 stop_on_error=False, review_hook=None):
        self.log = log
        self.bump = bump
        self.properties = properties
        self.stop_on_error = stop_on_error
        # Setzt die grafische Oberflaeche: bekommt das Ergebnis der
        # Analyse und liefert die bestaetigten Werte zurueck. Im
        # kopflosen Betrieb bleibt der Haken leer - dort darf nichts
        # auf eine Eingabe warten, deshalb werden die Befunde nur
        # protokolliert.
        self.review_hook = review_hook
        # Produkte, deren Paketversion in diesem Lauf wegen einer neuen
        # Produktversion auf 1 gesetzt wurde - dort wird beim Hochladen
        # nicht zusaetzlich erhoeht.
        self._neu_begonnen = set()
        self.stop_flag = threading.Event()
        self._server = None
        self._config = None
        self._synced = False

    # --- Hilfen ------------------------------------------------------

    def check_stop(self):
        if self.stop_flag.is_set():
            raise Stopped()

    @property
    def config(self):
        if self._config is None:
            self._config = ofwhttp.load_config()
        return self._config

    def server(self):
        if self._server is None:
            if not os.path.isfile(ofwhttp.CONFIG_PATH):
                raise transport.TransportError(
                    "Es gibt noch keine bin/win/config.toml.\n"
                    "Vorlage kopieren und ausfuellen:\n"
                    "    copy bin\\win\\config.example.toml bin\\win\\config.toml"
                )
            self._server = transport.Server(self.config)
        return self._server

    # --- Einzelschritte ----------------------------------------------

    def step_fetch(self, product_id):
        """Rueckgabe: Pfad der geladenen Datei, None ohne [source] url."""
        self.check_stop()
        self.log("--- " + STEP_LABELS["fetch"] + ": " + product_id)
        return fetch_mod.fetch_product(product_id, cfg=self.config, log=self.log,
                                       erinnern=False)

    def step_probe(self, product_id):
        self.check_stop()
        self.log("--- " + STEP_LABELS["probe"] + ": " + product_id)
        # Ein reines Dateipaket hat keinen Installer, aus dem sich etwas
        # lesen liesse. Das ist kein Fehler, sondern die Bauart - also
        # nicht analysieren, aber sehr wohl das Bestaetigungsfenster
        # zeigen: gerade dort werden Beschreibung und Abhaengigkeit
        # gepflegt, und ein Dateipaket ist der haeufigste Fall fuer eine
        # Abhaengigkeit ueberhaupt.
        if not review_mod.braucht_installer(product_id):
            self.log("  Kein Installer in diesem Pakettyp - nichts auszulesen.")
            self.pruefung_vorlegen(product_id, {}, {})
            return
        # Den bisherigen Stand sichern, bevor probe.json ueberschrieben
        # wird - erst der Vergleich beider Staende zeigt, was sich
        # geaendert hat.
        vorher = review_mod.lade_probe(product_id)
        data, out_path = probe_mod.probe_product(product_id)
        self.log("  Version : {0}   [{1}]".format(
            data.get("version") or "NICHT ERMITTELBAR", data.get("version_source", "")))
        if data.get("product_code"):
            self.log("  Code    : " + data["product_code"])
        if data.get("features"):
            self.log("  Features: " + ", ".join(f["name"] for f in data["features"]))
        self.log("  geschrieben: " + out_path)

        self.pruefung_vorlegen(product_id, data, vorher)

    def step_edit(self, product_id):
        """
        Dasselbe Fenster wie nach dem Analysieren, aber mit der
        vorhandenen probe.json: zum Aendern von product.toml, ohne die
        Installerdatei erneut zu lesen. Alter und neuer Stand sind
        dieselbe Datei - Befunde ueber Aenderungen am Installer entfallen
        deshalb, alle uebrigen Pruefungen bleiben.
        """
        self.check_stop()
        self.log("--- " + STEP_LABELS["edit"] + ": " + product_id)
        stand = review_mod.lade_probe(product_id)
        if not stand and review_mod.braucht_installer(product_id):
            self.log("  Noch keine probe.json - die Felder zeigen nur, was in "
                     "product.toml steht. " + STEP_LABELS["probe"]
                     + " fuellt die Vorschlaege aus der Datei.")
        self.pruefung_vorlegen(product_id, stand, stand, modus="bearbeiten")

    def step_check(self, product_id):
        """
        Fragt beim Hersteller nach und schreibt products/<id>/check.json.

        Laeuft nur auf Anforderung, nie als Teil von "Alles ausfuehren":
        Auf dem Rechner am opsi-Server gibt es kein Internet, und jeder
        Lauf endete dort in einer Zeitueberschreitung je Produkt.

        Ein Fehlschlag ist hier kein Grund, das Produkt als gescheitert zu
        fuehren - er sagt etwas ueber die Adresse, nicht ueber das Paket.
        Deshalb steht er im Protokoll, ohne eine Ausnahme auszuloesen.
        """
        self.check_stop()
        ergebnis = versioncheck.pruefe(product_id, cfg=self.config)
        if ergebnis is None:
            self.log("--- {0}: {1} - keine [source] checkUrl hinterlegt.".format(
                STEP_LABELS["check"], product_id))
            return None
        if ergebnis["fehler"]:
            self.log("--- {0}: {1} - FEHLER".format(STEP_LABELS["check"], product_id))
            for zeile in ergebnis["fehler"].splitlines():
                self.log("    " + zeile)
            if ergebnis["version"]:
                self.log("    Zuletzt bekannt war: " + ergebnis["version"])
        else:
            self.log("--- {0}: {1} - Hersteller: {2}".format(
                STEP_LABELS["check"], product_id, ergebnis["version"]))
        return ergebnis

    def pruefung_vorlegen(self, product_id, data, vorher, modus="analyse"):
        """
        Abgleich mit product.toml, dann dem Benutzer vorlegen.

        Eigene Methode, weil zwei Wege hierher fuehren: der normale nach
        dem Auslesen einer Installerdatei, und der eines Dateipakets, bei
        dem es nichts auszulesen gibt. Beide sollen dasselbe Fenster
        sehen.
        """
        version_vorher = review_mod.produktversion(
            review_mod.lade_toml(product_id), vorher)
        pruefung = review_mod.sammle(product_id, data, vorher)
        pruefung["modus"] = modus
        review_mod.protokolliere(pruefung, self.log)
        if not pruefung["befunde"]:
            self.log("  Abgleich mit product.toml: nichts zu bemerken.")

        if self.review_hook is None:
            self.paketversion_neu_beginnen(product_id, version_vorher, data)
            return
        geaendert = self.review_hook(pruefung)
        if geaendert is None:          # verworfen
            raise Uebersprungen()
        for zeile in geaendert.pop(BILD_MELDUNGEN, []):
            self.log(zeile)
        if geaendert:
            self.log("  in product.toml uebernommen:")
            review_mod.schreibe_aenderungen(product_id, geaendert, self.log)
        self.paketversion_neu_beginnen(product_id, version_vorher, data,
                                       ausdruecklich="package.version" in geaendert)

    def paketversion_neu_beginnen(self, product_id, version_vorher, probe,
                                  ausdruecklich=False):
        """
        Hat sich die Produktversion geaendert - durch eine neue Datei oder
        ein geaendertes [source] version -, beginnt die Paketversion
        wieder bei 1. Eine im Fenster ausdruecklich eingetragene
        Paketversion bleibt stehen.
        """
        version_jetzt = review_mod.produktversion(
            review_mod.lade_toml(product_id), probe)
        if not version_vorher or not version_jetzt or version_vorher == version_jetzt:
            return
        self._neu_begonnen.add(product_id)
        if ausdruecklich:
            return
        pfad = os.path.join(ROOT, "products", product_id, "product.toml")
        with open(pfad, "rb") as handle:
            bisher = tomllib.load(handle).get("package", {}).get("version")
        if bisher == 1:
            return
        review_mod.setze_wert(pfad, "package", "version", 1, art="zahl")
        self.log("  Paketversion {0} -> 1: neue Produktversion {1} (bisher {2}).".format(
            bisher, version_jetzt, version_vorher))

    def step_sync(self, products=None):
        """Laeuft je Durchgang nur einmal, das Repository ist gemeinsam."""
        self.check_stop()
        if self._synced:
            self.log("--- " + STEP_LABELS["sync"] + ": in diesem Durchgang bereits erledigt")
            return
        server = self.server()
        self.log("--- " + STEP_LABELS["sync"] + " nach {0}:{1}  ({2})".format(
            server.target, server.remote, transport.mode_description(server.mode)))
        server.sync_up(log=self.log, products=products)
        self._synced = True

    # Die Serverschritte arbeiten je Phase fuer ALLE Produkte in einer
    # Verbindung. Frueher waren es bis zu vier Verbindungen je Produkt -
    # bauen, einspielen, auflisten, abholen -, jede mit eigener Anmeldung.

    def step_server(self, produkte, bauen, einspielen):
        """
        Bauen und/oder Einspielen fuer alle Produkte in EINER Verbindung.
        Rueckgabe: die Produkte, die geklappt haben.
        """
        server = self.server()
        was = [STEP_LABELS[s] for s, an in (("build", bauen), ("publish", einspielen))
               if an]
        self.log("")
        self.log("--- " + " und ".join(was) + ": " + ", ".join(produkte))
        # Bewusst ohne --bump: die Paketversion ist zu diesem Zeitpunkt
        # schon lokal erhoeht und hochgeladen, siehe erhoehe_paketversion().
        befehl = server_befehl(server.remote, produkte, bauen, einspielen,
                               self.properties, server.depot, self.stop_on_error)
        # Einige Versionen von opsi-package-manager initialisieren curses
        # auch im Batch-Betrieb und brauchen dafuer ein TTY.
        code, ausgabe = server.ssh(befehl, log=self.log, check=False, tty=einspielen)
        ergebnis = lies_ergebnis(ausgabe)
        if ergebnis is None:
            raise transport.TransportError(
                "opsi-build.sh hat keine Ergebniszeile geliefert (Rueckgabewert "
                "{0}). Entweder ist es vorher abgebrochen - der Grund steht "
                "darueber -, oder auf dem Server liegt noch die alte Fassung: "
                "einmal '{1}' ausfuehren.".format(code, STEP_LABELS["sync"]))
        erfolgreich, fehlgeschlagen = ergebnis
        offen = [p for p in produkte if p not in erfolgreich and p not in fehlgeschlagen]
        if offen:
            self.log("Nicht mehr bearbeitet: " + ", ".join(offen))
        return [p for p in produkte if p in erfolgreich]

    def step_abholen(self, produkte):
        """Holt die Pakete aller Produkte in EINER Verbindung zurueck."""
        server = self.server()
        dest = dist_verzeichnis(self.config)
        self.log("")
        self.log("--- " + STEP_LABELS["retrieve"] + ": " + ", ".join(produkte)
                 + " -> " + dest)
        geholt = server.fetch_packages_many(produkte, dest, log=self.log)
        fehlen = [p for p in produkte if not geholt.get(p)]
        if fehlen:
            self.log("Kein fertiges Paket auf dem Server fuer: " + ", ".join(fehlen)
                     + " - wurde '" + STEP_LABELS["build"] + "' schon ausgefuehrt?")
        return [p for p in produkte if geholt.get(p)]

    def step_aufraeumen(self, produkte):
        """Raeumt die Server-Artefakte aller Produkte in EINER Verbindung auf."""
        server = self.server()
        self.log("")
        self.log("--- " + display_step_label("cleanup") + ": " + ", ".join(produkte))
        server.ssh(aufraeum_befehl(produkte, server.remote), log=self.log)
        return list(produkte)

    def _phase(self, produkte, aufgabe):
        """
        Eine Serverphase fuer alle Produkte.
        Rueckgabe: (erfolgreiche Produkte, ganzen Lauf abbrechen)
        """
        try:
            self.check_stop()
            erfolgreich = aufgabe(produkte)
        except Stopped:
            self.log("Abgebrochen.")
            return [], True
        except Exception as exc:  # noqa: BLE001
            self.log("")
            self.log("FEHLER: " + str(exc))
            erfolgreich = []
        if self.stop_flag.is_set():
            self.log("Abgebrochen.")
            return erfolgreich, True
        if self.stop_on_error and len(erfolgreich) < len(produkte):
            self.log("Abbruch, weil 'bei Fehler ganz abbrechen' gesetzt ist.")
            return erfolgreich, True
        return erfolgreich, False

    # --- Ablauf ------------------------------------------------------

    def run(self, products, steps):
        """
        Fuehrt steps fuer jedes Produkt aus.
        Rueckgabe: (erfolgreiche, fehlgeschlagene)

        Die Reihenfolge ist fest, egal wie steps sortiert ist:

          1. auf diesem Rechner, fuer alle Produkte: Von URL laden,
             Analysieren, Paketversion erhoehen (nur wenn hochgeladen wird)
          2. einmal hochladen
          3. auf dem Server, je Phase EIN Aufruf fuer alle Produkte:
             bauen und einspielen, dann abholen, dann aufraeumen

        Frueher lief das Hochladen vorweg. Eine in diesem Durchgang frisch
        geladene Datei, ihre probe.json und alles im Bestaetigungsfenster
        Uebernommene erreichten den Server damit erst beim naechsten Mal -
        gebaut wurde bis dahin still der alte Stand.
        """
        steps = [s for s in steps if s in ALL_STEPS or s in ("cleanup", "edit", "check")]
        if not products:
            self.log("Kein Produkt ausgewaehlt.")
            return [], []
        if not steps:
            self.log("Kein Schritt ausgewaehlt.")
            return [], []

        # Die Paketversion wird beim HOCHLADEN erhoeht - lokal, unmittelbar
        # davor. Nicht beim Bauen: das erhoehte zuerst nur, wenn im selben
        # Lauf gebaut wurde, und ein reines "Hochladen" mit gesetztem Haken
        # liess die Paketversion stehen. Und wer erst hochlaedt und dann
        # mit stehendem Haken baut, bekaeme sonst zwei Nummern auf einmal.
        erhoehen = self.bump and "sync" in steps

        self._synced = False
        started = time.time()
        self.log("=" * 67)
        self.log("Schritte: " + ", ".join(display_step_label(s) for s in steps))
        self.log("Produkte: " + ", ".join(products))
        self.log("=" * 67)
        if self.bump and not erhoehen:
            self.log("Hinweis: 'Paketversion beim Hochladen erhoehen' wirkt beim "
                     + STEP_LABELS["sync"] + ". Ohne diesen Schritt bleibt die "
                     "Paketversion, wie sie ist - gebaut wird der zuletzt "
                     "hochgeladene Stand.")

        def ist_lokal(product_id):
            return os.path.isfile(
                os.path.join(ROOT, "products", product_id, "product.toml"))

        lokale = [s for s in steps if s in LOKALE_SCHRITTE]
        entfernte = [s for s in steps if s not in LOKALE_SCHRITTE and s != "sync"]
        ok, failed = [], []
        abgebrochen = False

        # --- 1. auf diesem Rechner -----------------------------------
        for product_id in products:
            if not ist_lokal(product_id):
                # Zweite Absicherung neben dem Ausgrauen in der Oberflaeche:
                # ohne lokales Produktverzeichnis sind die meisten Schritte
                # gegenstandslos. Das betrifft auch den kopflosen Betrieb.
                offen = [s for s in steps if s in BRAUCHT_LOKAL]
                if offen:
                    self.log("Kein lokales Produktverzeichnis products/"
                             + product_id + "/ - folgende Schritte entfallen: "
                             + ", ".join(STEP_LABELS[s] for s in offen))
                continue
            if not lokale and not erhoehen:
                continue
            self._kopf(product_id, "auf diesem Rechner")
            erfolg, abgebrochen = self._ausfuehren(product_id, lokale, erhoehen)
            if not erfolg:
                failed.append(product_id)
            if abgebrochen:
                break

        verbleibend = [p for p in products if p not in failed]
        if abgebrochen:
            return self._abschluss(started, ok, failed)

        # --- 2. einmal hochladen -------------------------------------
        # Gilt fuer das ganze Repository, deshalb nicht je Produkt.
        if "sync" in steps and any(ist_lokal(p) for p in verbleibend):
            try:
                self.step_sync([p for p in verbleibend if ist_lokal(p)])
            except Stopped:
                self.log("Abgebrochen.")
                return self._abschluss(started, ok, failed + verbleibend)
            except Exception as exc:  # noqa: BLE001
                self.log("FEHLER beim Sync: " + str(exc))
                self.log("Ohne Hochladen haben Bauen und Einspielen keinen Sinn - Abbruch.")
                return self._abschluss(started, ok, failed + verbleibend)

        # --- 3. auf dem Server ---------------------------------------
        # Je Phase EINE Verbindung fuer alle Produkte.
        beteiligt = []
        for product_id in verbleibend:
            if ist_lokal(product_id) or [s for s in entfernte if s not in BRAUCHT_LOKAL]:
                beteiligt.append(product_id)
            else:
                self.log("Nichts zu tun fuer " + product_id + ".")
        erfolg = {p: True for p in beteiligt}

        def noch_dabei():
            return [p for p in beteiligt if erfolg[p]]

        def eintragen(produkte, erfolgreich):
            for p in produkte:
                if p not in erfolgreich:
                    erfolg[p] = False

        bauen, einspielen = "build" in entfernte, "publish" in entfernte
        if bauen or einspielen:
            ziel = [p for p in noch_dabei() if ist_lokal(p) or not bauen]
            ohne = [p for p in noch_dabei() if p not in ziel]
            if ohne:
                self.log("Ohne lokales Produktverzeichnis wird nicht gebaut und "
                         "damit auch nicht eingespielt: " + ", ".join(ohne))
                eintragen(ohne, [])
            if ziel:
                erfolgreich, abgebrochen = self._phase(
                    ziel, lambda produkte: self.step_server(produkte, bauen, einspielen))
                eintragen(ziel, erfolgreich)

        for step, aufgabe in (("retrieve", self.step_abholen),
                              ("cleanup", self.step_aufraeumen)):
            if step not in entfernte or not noch_dabei():
                continue
            if abgebrochen:
                # Wer diese Phase nicht mehr erreicht, hat nicht alles hinter sich.
                eintragen(noch_dabei(), [])
                continue
            ziel = noch_dabei()
            erfolgreich, abgebrochen = self._phase(ziel, aufgabe)
            eintragen(ziel, erfolgreich)

        ok = [p for p in beteiligt if erfolg[p]]
        failed += [p for p in beteiligt if not erfolg[p]]
        return self._abschluss(started, ok, failed)

    def _kopf(self, product_id, wo):
        self.log("")
        self.log("#" * 67)
        self.log("# " + product_id + "   (" + wo + ")")
        self.log("#" * 67)

    def _ausfuehren(self, product_id, schritte, erhoehen=False):
        """
        Fuehrt die Schritte fuer ein Produkt aus.
        Rueckgabe: (erfolgreich, ganzer Lauf abbrechen)
        """
        try:
            for step in schritte:
                ergebnis = getattr(self, "step_" + step)(product_id)
                # Eine frisch geladene Datei ist ohne Analysieren nicht zu
                # bauen - probe.json passte nicht mehr, und der Build bricht
                # ab. Deshalb gleich hinterher, wenn wirklich eine Datei
                # kam (ohne [source] url liefert "Von URL laden" nichts) und
                # "Analysieren" nicht ohnehin schon zu den Schritten gehoert.
                if step == "fetch" and ergebnis and "probe" not in schritte:
                    self.log("  Datei geladen - " + STEP_LABELS["probe"]
                             + " laeuft automatisch.")
                    self.step_probe(product_id)
            # Erst nach Laden und Analysieren: wer im Bestaetigungsfenster
            # verwirft, bekommt auch keine neue Paketversion.
            if erhoehen and product_id in self._neu_begonnen:
                self.log("--- Paketversion bleibt bei 1: neue Produktversion, "
                         "'Paketversion beim Hochladen erhoehen' entfaellt.")
            elif erhoehen:
                self.check_stop()
                self.log("--- Paketversion erhoehen: " + product_id)
                erhoehe_paketversion(product_id, log=self.log)
            return True, False
        except Uebersprungen:
            self.log("Verworfen - weiter mit dem naechsten Produkt.")
            return False, False
        except Stopped:
            self.log("Abgebrochen.")
            return False, True
        except Exception as exc:  # noqa: BLE001
            self.log("")
            self.log("FEHLER bei " + product_id + ": " + str(exc))
            if self.stop_on_error:
                self.log("Abbruch, weil 'bei Fehler ganz abbrechen' gesetzt ist.")
                return False, True
            self.log("Weiter mit dem naechsten Produkt.")
            return False, False

    def _abschluss(self, started, ok, failed):
        """Schlusszeile ins Protokoll; Rueckgabe wie run()."""
        seconds = int(time.time() - started)
        self.log("")
        self.log("=" * 67)
        self.log("Fertig nach {0} s: {1} erfolgreich{2}, {3} fehlgeschlagen{4}".format(
            seconds, len(ok), " (" + ", ".join(ok) + ")" if ok else "",
            len(failed), " (" + ", ".join(failed) + ")" if failed else ""))
        self.log("=" * 67)
        return ok, failed


# =====================================================================
# Kopfloser Betrieb
# =====================================================================

# Werte fuer opsi-package-manager -p beim Einspielen - laut
# "opsi-package-manager --help":
#   keep    = keep depot defaults (default)
#   package = use defaults from package
# Es geht um die Vorgabewerte der Properties auf dem Depot; Werte, die in
# configed einem Client oder einer Gruppe gegeben wurden, bleiben in jedem
# Fall. "ask" oeffnet einen Dialog und taugt ueber SSH ohne Terminal
# nicht - deshalb fehlt es hier. Bis Stand 16fd22c stand hier "default",
# das opsi-package-manager nicht kennt.
PROPERTIES_MODI = ("keep", "package")


def run_cli(args):
    products = []
    steps = []
    bump = False
    publish = False
    properties = "keep"
    stop_on_error = False
    use_all = False

    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--products":
            index += 1
            products.extend(part for part in args[index].split(",") if part)
        elif arg == "--all":
            use_all = True
        elif arg == "--steps":
            index += 1
            steps.extend(part for part in args[index].split(",") if part)
        elif arg == "--all-steps":
            steps.extend(DEFAULT_STEPS)
        elif arg == "--publish":
            publish = True
        elif arg == "--bump":
            bump = True
        elif arg == "--properties":
            index += 1
            properties = args[index]
            if properties not in PROPERTIES_MODI:
                sys.stderr.write("--properties kennt nur: " + ", ".join(PROPERTIES_MODI)
                                 + "\n")
                return 2
        elif arg == "--stop-on-error":
            stop_on_error = True
        elif arg == "--cli":
            pass
        else:
            sys.stderr.write("Unbekannte Option: " + arg + "\n")
            return 2
        index += 1

    if use_all:
        products = list_products()
    if not products:
        sys.stderr.write(
            "Kein Produkt angegeben. --products <id[,id]> oder --all verwenden.\n")
        return 2
    if not steps:
        steps = list(DEFAULT_STEPS)
    if publish and "publish" not in steps:
        steps.append("publish")

    # cleanup ist bewusst kein Default-Schritt: es entfernt nur temporaere
    # Server-Artefakte und bleibt damit eine explizite, sichere Option.
    allowed = set(ALL_STEPS) | {"cleanup", "edit", "check"}
    unknown = [s for s in steps if s not in allowed]
    if unknown:
        sys.stderr.write("Unbekannte Schritte: " + ", ".join(unknown) + "\n")
        sys.stderr.write("Zulaessig: " + ", ".join(sorted(allowed)) + "\n")
        return 2

    runner = Runner(log=lambda line: print(line, flush=True), bump=bump,
                    properties=properties, stop_on_error=stop_on_error)
    _ok, failed = runner.run(products, steps)
    return 1 if failed else 0


# =====================================================================
# Das Fenster nach dem Analysieren
# =====================================================================

def menschliche_groesse(byte):
    """Bytes als kurze Zahl. Fuer die Auflistung im Loeschfenster."""
    zahl = float(byte or 0)
    for einheit in ("B", "KB", "MB", "GB"):
        if zahl < 1024 or einheit == "GB":
            if einheit == "B":
                return "%d B" % int(zahl)
            return "%.1f %s" % (zahl, einheit)
        zahl /= 1024
    return ""


ARTBESCHRIFTUNG = {
    "quelle": "Quelle auf dem Server",
    "build": "Bauverzeichnis",
    "paket": "Paketdatei",
    "depot": "auf dem Depot",
}


def zeige_loeschen(parent, befunde):
    """
    Fragt nach, bevor auf dem Server etwas verschwindet.

    Zeigt Posten fuer Posten, was betroffen ist - das ist die eigentliche
    Sicherung. Ein blosses "Wirklich loeschen?" beantwortet man nach dem
    dritten Mal ungelesen; eine Liste mit Pfaden und Groessen nicht.

    Rueckgabe: {"teile": [...], "force": bool} oder None bei Abbruch.
    """
    import tkinter as tk
    from tkinter import ttk

    fenster = tk.Toplevel(parent)
    fenster.title("Produkt auf dem Server löschen")
    fenster.transient(parent)
    fenster.grab_set()
    fenster.geometry("820x560")
    rahmen = ttk.Frame(fenster, padding=(14, 12))
    rahmen.pack(fill="both", expand=True)

    ergebnis = {"wert": None}
    betroffen = [b for b in befunde if b.get("clients") or b.get("client_problem")]

    ttk.Label(rahmen, font=("Segoe UI", 11, "bold"),
              text="Das wird auf dem Server entfernt").pack(anchor="w")
    ttk.Label(rahmen, foreground="#555", wraplength=780, justify="left",
              text="Auf diesem Rechner bleibt alles unberührt. Was hier "
                   "verschwindet, lässt sich nur durch erneutes Hochladen "
                   "und Bauen wiederherstellen — der Depot-Eintrag nicht "
                   "einmal dadurch.").pack(anchor="w", pady=(2, 10))

    # --- Auflistung ----------------------------------------------------
    liste = ttk.Treeview(rahmen, columns=("art", "groesse"), height=11)
    liste.heading("#0", text="Produkt / Pfad")
    liste.heading("art", text="Was")
    liste.heading("groesse", text="Größe")
    liste.column("#0", width=520, anchor="w")
    liste.column("art", width=150, anchor="w")
    liste.column("groesse", width=90, anchor="e")
    liste.pack(fill="both", expand=True)

    gesamt = 0
    for befund in befunde:
        knoten = liste.insert("", "end", text=befund["produkt"],
                              values=("", ""), open=True)
        if not befund["eintraege"]:
            liste.insert(knoten, "end", text="(nichts gefunden)",
                         values=("", ""))
        for teil in befund["eintraege"]:
            gesamt += teil.get("groesse") or 0
            liste.insert(knoten, "end", text=teil["pfad"],
                         values=(ARTBESCHRIFTUNG.get(teil["art"], teil["art"]),
                                 menschliche_groesse(teil.get("groesse"))))

    ttk.Label(rahmen, foreground="#555",
              text="Zusammen " + menschliche_groesse(gesamt)).pack(
        anchor="e", pady=(4, 0))

    # --- Umfang --------------------------------------------------------
    umfang = ttk.LabelFrame(rahmen, text="Umfang", padding=8)
    umfang.pack(fill="x", pady=(10, 0))
    depot_var = tk.BooleanVar(value=True)
    dateien_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(umfang, variable=depot_var,
                    text="Vom opsi-Depot entfernen "
                         "(opsi-package-manager -r)").pack(anchor="w")
    ttk.Checkbutton(umfang, variable=dateien_var,
                    text="Dateien im Serververzeichnis entfernen "
                         "(products/, build/, dist/)").pack(anchor="w")

    # --- Clients -------------------------------------------------------
    force_var = tk.BooleanVar(value=False)
    if betroffen:
        warnung = ttk.LabelFrame(rahmen, text="Achtung", padding=8)
        warnung.pack(fill="x", pady=(10, 0))
        zeilen = []
        for befund in betroffen:
            if befund.get("client_problem"):
                zeilen.append(befund["produkt"] + ": Zahl der Clients nicht "
                              "ermittelbar (" + befund["client_problem"] + ")")
            else:
                namen = ", ".join(befund.get("client_namen") or [])
                mehr = ""
                if befund["clients"] > len(befund.get("client_namen") or []):
                    mehr = " und weitere"
                zeilen.append(
                    "%s: %d Client(s) haben es installiert%s"
                    % (befund["produkt"], befund["clients"],
                       (" - " + namen + mehr) if namen else ""))
        ttk.Label(warnung, foreground="#8a1f1f", wraplength=760,
                  justify="left", text="\n".join(zeilen)).pack(anchor="w")
        ttk.Label(warnung, wraplength=760, justify="left", foreground="#555",
                  text="Wird das Produkt jetzt vom Depot genommen, bleiben "
                       "diese Rechner darauf sitzen: die Datensätze bleiben "
                       "stehen, das Produkt ist weg, und damit lässt sich "
                       "dort kein 'uninstall' mehr setzen. Der saubere Weg "
                       "ist, es erst überall zu deinstallieren.").pack(
            anchor="w", pady=(4, 4))
        ttk.Checkbutton(
            warnung, variable=force_var,
            text="Das ist mir bewusst — trotzdem vom Depot entfernen").pack(
            anchor="w")

    # --- Knoepfe -------------------------------------------------------
    knoepfe = ttk.Frame(rahmen)
    knoepfe.pack(fill="x", pady=(12, 0))

    def loeschen():
        teile = []
        if depot_var.get():
            teile.append("depot")
        if dateien_var.get():
            teile.append("files")
        ergebnis["wert"] = {"teile": teile, "force": bool(force_var.get())}
        fenster.destroy()

    def abbrechen():
        ergebnis["wert"] = None
        fenster.destroy()

    loeschknopf = ttk.Button(knoepfe, text="Löschen", command=loeschen)
    loeschknopf.pack(side="right")
    ttk.Button(knoepfe, text="Abbrechen", command=abbrechen).pack(
        side="right", padx=(0, 8))

    def pruefe(*_e):
        """Nichts ausgewaehlt oder Clients betroffen und nicht bestaetigt."""
        etwas = depot_var.get() or dateien_var.get()
        gesperrt = bool(betroffen) and depot_var.get() and not force_var.get()
        loeschknopf.configure(
            state="normal" if (etwas and not gesperrt) else "disabled")

    for var in (depot_var, dateien_var, force_var):
        var.trace_add("write", pruefe)
    pruefe()

    fenster.bind("<Escape>", lambda _e: abbrechen())
    fenster.protocol("WM_DELETE_WINDOW", abbrechen)
    parent.wait_window(fenster)
    return ergebnis["wert"]


def bei_aenderung(variable, rueckruf):
    """Ruft rueckruf() bei jeder Aenderung - an einer StringVar wie an
    den Feldern unten, die nur so tun, als waeren sie eine."""
    if hasattr(variable, "beobachte"):
        variable.beobachte(rueckruf)
    else:
        variable.trace_add("write", lambda *_a: rueckruf())


class ZeilenFeld:
    """
    Ein mehrzeiliges Eingabefeld mit der Schnittstelle einer StringVar:
    get(), set() und beobachte(). Das Bestaetigungsfenster behandelt
    damit alle Felder gleich, egal welches Bedienelement dahintersteht.

    Fuer msiProperties: ein Eintrag je Zeile. Als Komma-Liste wie bei den
    Prozessen zerfiele INSTALLDIR="C:\\A,B" in zwei Teile.
    """

    def __init__(self, eltern, wert, hoehe=2, umbrechen=False):
        import tkinter as tk
        self._rueckrufe = []
        # Zwei Zeilen reichen fuer den Alltag (ALLUSERS, REBOOT); mehr
        # rollt. Hoeher hiesse: das ganze Fenster waechst mit.
        self.widget = tk.Text(eltern, height=hoehe, width=40,
                              wrap="word" if umbrechen else "none",
                              undo=True, font="TkDefaultFont")
        self.set(wert)
        self.widget.bind("<<Modified>>", self._geaendert)

    def get(self):
        return self.widget.get("1.0", "end-1c")

    def set(self, wert):
        self.widget.delete("1.0", "end")
        self.widget.insert("1.0", wert or "")
        self.widget.edit_modified(False)

    def beobachte(self, rueckruf):
        self._rueckrufe.append(rueckruf)

    def _geaendert(self, _ereignis=None):
        # <<Modified>> kommt nur, wenn der Merker umschlaegt. Ohne das
        # Zuruecksetzen gaebe es genau ein Ereignis und danach keines mehr.
        if not self.widget.edit_modified():
            return
        self.widget.edit_modified(False)
        for rueckruf in self._rueckrufe:
            rueckruf()


class Blasenhilfe:
    """
    Ein Hinweis als kleines Fenster neben dem Mauszeiger ("Tooltip").

    tkinter bringt so etwas nicht mit; idlelib.tooltip gehoert zur IDLE und
    fehlt in manchen Python-Installationen. Das Fenster erscheint nach
    einer kurzen Verzoegerung, bricht lange Texte um, bleibt auf dem
    Bildschirm und verschwindet beim Verlassen, Klicken oder Tippen.

    "status" ist optional ein Paar (setzen(text), zuruecksetzen()) - dann
    steht der Text zusaetzlich in der Statuszeile des Hauptfensters.
    """

    VERZOEGERUNG_MS = 500
    BREITE = 420            # Umbruchbreite bei 96 dpi, wird skaliert
    HINTERGRUND = "#ffffe1"

    def __init__(self, widget, text="", status=None, binden=True):
        self.widget = widget
        self.text = text
        self.status = status
        self.fenster = None
        self.plan = None
        if binden:
            widget.bind("<Enter>", lambda _e: self.zeige_spaeter(), add="+")
            for ereignis in ("<Leave>", "<ButtonPress>", "<KeyPress>"):
                widget.bind(ereignis, lambda _e: self.verstecke(), add="+")
            widget.bind("<Destroy>", lambda _e: self.verstecke(), add="+")

    def zeige_spaeter(self, text=None):
        if text is not None:
            self.text = text
        self.verstecke()
        if not self.text:
            return
        if self.status:
            self.status[0](self.text)
        self.plan = self.widget.after(self.VERZOEGERUNG_MS, self._zeige)

    def verstecke(self):
        if self.plan is not None:
            try:
                self.widget.after_cancel(self.plan)
            except Exception:  # noqa: BLE001 - Widget schon weg
                pass
            self.plan = None
        if self.fenster is not None:
            try:
                self.fenster.destroy()
            except Exception:  # noqa: BLE001
                pass
            self.fenster = None
            if self.status:
                self.status[1]()
        elif self.status and self.text:
            self.status[1]()

    def _zeige(self):
        import tkinter as tk
        self.plan = None
        try:
            if not self.widget.winfo_viewable():
                return
            faktor = self.widget.winfo_fpixels("1i") / 96.0
            fenster = tk.Toplevel(self.widget)
        except tk.TclError:
            return
        fenster.wm_overrideredirect(True)
        try:
            fenster.attributes("-topmost", True)
        except tk.TclError:
            pass
        tk.Label(fenster, text=self.text, justify="left", background=self.HINTERGRUND,
                 foreground="#000000", relief="solid", borderwidth=1,
                 wraplength=int(self.BREITE * faktor), padx=6, pady=4).pack()
        fenster.update_idletasks()
        breite, hoehe = fenster.winfo_reqwidth(), fenster.winfo_reqheight()
        x = self.widget.winfo_pointerx() + int(12 * faktor)
        y = self.widget.winfo_pointery() + int(20 * faktor)
        schirm_b, schirm_h = fenster.winfo_screenwidth(), fenster.winfo_screenheight()
        if x + breite > schirm_b - 4:
            x = max(4, schirm_b - breite - 4)
        if y + hoehe > schirm_h - 4:
            y = max(4, self.widget.winfo_pointery() - hoehe - int(8 * faktor))
        fenster.wm_geometry("+{0}+{1}".format(x, y))
        self.fenster = fenster


def hinweis(widget, text, status=None):
    """Haengt einen Hinweis an ein Bedienelement - siehe Blasenhilfe."""
    Blasenhilfe(widget, text, status)
    return widget


class UeberschriftHinweise:
    """
    Hinweise fuer die Spaltenueberschriften eines Treeview und, wo
    angegeben, fuer einzelne Zellen. Weder eine Ueberschrift noch eine
    Zelle ist ein eigenes Widget - was gemeint ist, sagt erst die
    Mausposition.

    "zellen" ordnet einer Spalte {Zellinhalt: Text} zu. Gebraucht fuer
    die Vergleichsspalten: das Zeichen allein erklaert sich nicht.
    """

    def __init__(self, tree, texte, status=None, zellen=None):
        self.tree = tree
        self.texte = texte
        self.zellen = zellen or {}
        self.aktuell = None
        self.blase = Blasenhilfe(tree, status=status, binden=False)
        tree.bind("<Motion>", self._bewegt, add="+")
        for ereignis in ("<Leave>", "<ButtonPress>"):
            tree.bind(ereignis, lambda _e: self._weg(), add="+")

    def _spalte(self, x, y, bereich="heading"):
        if self.tree.identify_region(x, y) != bereich:
            return None
        kennung = self.tree.identify_column(x)
        if kennung == "#0":
            return "#0"
        anzeige = self.tree.cget("displaycolumns")
        if not anzeige or anzeige in ("#all", ("#all",)):
            anzeige = self.tree.cget("columns")
        try:
            return anzeige[int(kennung[1:]) - 1]
        except (ValueError, IndexError):
            return None

    def _bewegt(self, ereignis):
        spalte = self._spalte(ereignis.x, ereignis.y)
        text = self.texte.get(spalte) if spalte else None
        stelle = ("kopf", spalte)
        if spalte is None and self.zellen:
            spalte = self._spalte(ereignis.x, ereignis.y, "cell")
            zeile = self.tree.identify_row(ereignis.y)
            if spalte in self.zellen and zeile:
                inhalt = str(self.tree.set(zeile, spalte)).strip()
                text = self.zellen[spalte].get(inhalt)
                stelle = ("zelle", spalte, zeile, inhalt)
        if stelle == self.aktuell:
            return
        self._weg()
        self.aktuell = stelle
        if text:
            self.blase.zeige_spaeter(text)

    def _weg(self):
        self.aktuell = None
        self.blase.verstecke()


class Gitternetz:
    """
    Duenne Linien zwischen den Zeilen und Spalten eines ttk.Treeview.

    ttk kennt keine Gitterlinien. Deshalb liegen 1 Punkt schmale Rahmen
    ueber der Tabelle, neu gesetzt, sobald sich etwas verschiebt: Groesse,
    Spaltenbreite, Rollen, neuer Inhalt. Gezeichnet wird gesammelt im
    naechsten Leerlauf, nicht bei jedem Ereignis einzeln.
    """

    FARBE = "#dcdcdc"

    def __init__(self, tree):
        self.tree = tree
        self.linien = []
        self.geplant = False
        for ereignis in ("<Configure>", "<B1-Motion>", "<ButtonRelease-1>", "<MouseWheel>",
                         "<KeyRelease>", "<<TreeviewSelect>>"):
            tree.bind(ereignis, self.planen, add="+")

    def planen(self, *_argumente):
        if not self.geplant:
            self.geplant = True
            self.tree.after_idle(self.zeichne)

    def _linie(self, nummer):
        import tkinter as tk
        while nummer >= len(self.linien):
            linie = tk.Frame(self.tree, background=self.FARBE, borderwidth=0,
                             highlightthickness=0)
            # Ein Klick genau auf die Linie geht an die Tabelle weiter,
            # samt Strg/Umschalt fuer die Mehrfachauswahl.
            for ereignis in ("<ButtonPress-1>", "<ButtonRelease-1>"):
                linie.bind(ereignis, lambda e, art=ereignis: self.tree.event_generate(
                    art, x=e.x_root - self.tree.winfo_rootx(),
                    y=e.y_root - self.tree.winfo_rooty(), state=e.state))
            self.linien.append(linie)
        return self.linien[nummer]

    def zeichne(self):
        self.geplant = False
        tree = self.tree
        sichtbar = []
        for iid in tree.get_children(""):
            kasten = tree.bbox(iid)
            if kasten:
                sichtbar.append(kasten)
        nummer = 0
        if sichtbar:
            oben = sichtbar[0][1]
            breite = tree.winfo_width()
            hoehe = tree.winfo_height() - oben
            x = 0
            spalten = ["#0"] if "tree" in str(tree.cget("show")) else []
            spalten += list(tree.cget("displaycolumns") if tree.cget("displaycolumns")
                            not in ("#all", ("#all",)) else tree.cget("columns"))
            for spalte in spalten[:-1]:
                x += int(tree.column(spalte, "width"))
                self._linie(nummer).place(x=x - 1, y=oben, width=1, height=hoehe)
                nummer += 1
            for _x, y, _b, h in sichtbar:
                self._linie(nummer).place(x=0, y=y + h - 1, width=breite, height=1)
                nummer += 1
        for linie in self.linien[nummer:]:
            linie.place_forget()


class BlockTabelle:
    """
    Die Bloecke einer Art ([[pre.registry]] ...) als Tabelle mit
    Hinzufuegen, Bearbeiten, Entfernen und Verschieben. Was eine Angabe
    ist und wie sie geprueft wird, steht in review.BLOECKE - hier ist nur
    die Oberflaeche.

    Jeder Block traegt review.HERKUNFT, seinen Platz in der Datei. Daran
    erkennt setze_bloecke(), was unveraendert stehen bleiben kann.
    """

    def __init__(self, eltern, name, eintraege, fenster):
        from tkinter import ttk
        self.name = name
        self.fenster = fenster
        self.definition = review_mod.block_def(name)
        self.original = [dict(e) for e in eintraege]
        self.eintraege = [dict(e, **{review_mod.HERKUNFT: i})
                          for i, e in enumerate(eintraege)]
        self.widget = ttk.LabelFrame(eltern, text=self.definition["titel"], padding=6)
        spalten = self.definition["spalten"]
        titel = {a["schluessel"]: a["beschriftung"] for a in self.definition["angaben"]}
        kasten = ttk.Frame(self.widget)
        kasten.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(kasten, columns=spalten, show="headings", height=5,
                                 selectmode="browse")
        for spalte in spalten:
            self.tree.heading(spalte, text=titel[spalte], anchor="w")
            self.tree.column(spalte, width=140 if spalte != spalten[-1] else 320,
                             anchor="w")
        leiste = ttk.Scrollbar(kasten, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=leiste.set)
        self.tree.pack(side="left", fill="both", expand=True)
        leiste.pack(side="right", fill="y")
        knoepfe = ttk.Frame(self.widget)
        knoepfe.pack(fill="x", pady=(4, 0))
        for text, befehl, erklaerung in (
                ("Hinzufügen …", self.hinzufuegen,
                 "Legt einen neuen Block an. Er wird in einem eigenen Fenster "
                 "ausgefüllt und beim Bestätigen sofort geprüft."),
                ("Bearbeiten …", self.bearbeiten,
                 "Öffnet den markierten Block zum Bearbeiten. Ein Doppelklick auf "
                 "die Zeile tut dasselbe."),
                ("Entfernen", self.entfernen,
                 "Entfernt den markierten Block. In product.toml geschrieben wird "
                 "erst mit „Übernehmen und weiter“."),
                ("Nach oben", lambda: self.verschieben(-1),
                 "Schiebt den markierten Block eine Zeile nach oben. Die Reihenfolge "
                 "ist die, in der das Paket die Blöcke abarbeitet."),
                ("Nach unten", lambda: self.verschieben(1),
                 "Schiebt den markierten Block eine Zeile nach unten. Die Reihenfolge "
                 "ist die, in der das Paket die Blöcke abarbeitet.")):
            hinweis(ttk.Button(knoepfe, text=text, command=befehl), erklaerung).pack(
                side="left", padx=(0, 4))
        self.tree.bind("<Double-1>", lambda _e: self.bearbeiten())
        self.fuelle()

    def fuelle(self, auswahl=None):
        self.tree.delete(*self.tree.get_children())
        for index, eintrag in enumerate(self.eintraege):
            self.tree.insert("", "end", iid=str(index),
                             values=review_mod.block_zeile(self.name, eintrag))
        if auswahl is not None and 0 <= auswahl < len(self.eintraege):
            self.tree.selection_set(str(auswahl))
            self.tree.see(str(auswahl))

    def gewaehlt(self):
        auswahl = self.tree.selection()
        return int(auswahl[0]) if auswahl else None

    def werte(self):
        return [dict(e) for e in self.eintraege]

    def geaendert(self):
        sauber = [{k: v for k, v in e.items() if k != review_mod.HERKUNFT}
                  for e in self.eintraege]
        return sauber != self.original

    def pruefe_mit(self, index, eintrag):
        """Die Meldung fuer die ganze Liste, wenn eintrag an index stuende."""
        liste = self.werte()
        if index is None:
            liste.append(eintrag)
        else:
            liste[index] = eintrag
        return review_mod.pruefe_block(self.name, liste)

    def hinzufuegen(self):
        eintrag = block_dialog(self.fenster, self.name, None,
                               lambda e: self.pruefe_mit(None, e))
        if eintrag is not None:
            self.eintraege.append(eintrag)
            self.fuelle(len(self.eintraege) - 1)

    def bearbeiten(self):
        index = self.gewaehlt()
        if index is None:
            return
        alt = self.eintraege[index]
        eintrag = block_dialog(self.fenster, self.name, alt,
                               lambda e: self.pruefe_mit(index, e))
        if eintrag is not None:
            if review_mod.HERKUNFT in alt:
                eintrag[review_mod.HERKUNFT] = alt[review_mod.HERKUNFT]
            self.eintraege[index] = eintrag
            self.fuelle(index)

    def entfernen(self):
        index = self.gewaehlt()
        if index is None:
            return
        del self.eintraege[index]
        self.fuelle(min(index, len(self.eintraege) - 1))

    def verschieben(self, richtung):
        index = self.gewaehlt()
        if index is None or not 0 <= index + richtung < len(self.eintraege):
            return
        liste = self.eintraege
        liste[index], liste[index + richtung] = liste[index + richtung], liste[index]
        self.fuelle(index + richtung)


def block_dialog(fenster, name, eintrag, pruefen):
    """
    Bearbeitet einen Block in einem eigenen Fenster. Rueckgabe: der
    Block oder None bei Abbruch. "pruefen(block)" liefert eine
    Klartextmeldung oder "" - bei einer Meldung bleibt das Fenster offen.
    """
    import tkinter as tk
    from tkinter import ttk

    definition = review_mod.block_def(name)
    texte = review_mod.block_texte(name, eintrag or {})
    dialog = tk.Toplevel(fenster)
    dialog.title(("Bearbeiten: " if eintrag else "Neu: ") + "[[" + name + "]]")
    rahmen = ttk.Frame(dialog, padding=12)
    rahmen.pack(fill="both", expand=True)
    rahmen.columnconfigure(1, weight=1)
    felder = {}
    for zeile, angabe in enumerate(definition["angaben"]):
        art = angabe["art"]
        oben = art in ("code", "zeilen", "wert")
        ttk.Label(rahmen, text=angabe["beschriftung"] + ":").grid(
            row=zeile * 2, column=0, sticky="nw" if oben else "w", padx=(0, 10), pady=(6, 0))
        wert = texte.get(angabe["schluessel"], "")
        if art in ("code", "zeilen", "wert"):
            variable = ZeilenFeld(rahmen, wert, hoehe=angabe.get("hoehe", 3 if art == "zeilen" else 2))
            widget = variable.widget
            if art == "code" and angabe.get("zeilenende"):
                widget.configure(font="TkFixedFont", width=80)
        elif art in ("auswahl", "ja_nein"):
            variable = tk.StringVar(value=wert)
            werte = angabe["werte"] if art == "auswahl" else review_mod.JA_NEIN_LEER
            widget = ttk.Combobox(rahmen, textvariable=variable, values=list(werte),
                                  state="readonly", width=20)
        else:
            variable = tk.StringVar(value=wert)
            widget = ttk.Entry(rahmen, textvariable=variable, width=60)
        widget.grid(row=zeile * 2, column=1, sticky="ew" if art not in ("auswahl", "ja_nein")
                    else "w", pady=(6, 0))
        if angabe.get("hinweis"):
            ttk.Label(rahmen, text=angabe["hinweis"], foreground="#555").grid(
                row=zeile * 2 + 1, column=1, sticky="w")
        felder[angabe["schluessel"]] = variable

    meldung = tk.StringVar()
    ttk.Label(rahmen, textvariable=meldung, foreground="#b00000", wraplength=700,
              justify="left").grid(row=98, column=0, columnspan=2, sticky="w", pady=(10, 0))
    ergebnis = {"wert": None}

    def ok():
        neu = review_mod.block_aus_texten(
            name, {k: v.get() for k, v in felder.items()},
            {k: v for k, v in (eintrag or {}).items() if k != review_mod.HERKUNFT})
        fehler = pruefen(neu)
        if fehler:
            meldung.set(fehler)
            return
        ergebnis["wert"] = neu
        dialog.destroy()

    knoepfe = ttk.Frame(rahmen)
    knoepfe.grid(row=99, column=0, columnspan=2, sticky="e", pady=(10, 0))
    hinweis(ttk.Button(knoepfe, text="OK", command=ok),
            "Prüft den Block mit denselben Regeln wie beim Bauen und übernimmt ihn "
            "in die Tabelle. Bei einem Fehler bleibt das Fenster offen und nennt "
            "den Grund.").pack(side="left", padx=(0, 6))
    hinweis(ttk.Button(knoepfe, text="Abbrechen", command=dialog.destroy),
            "Schließt das Fenster, ohne den Block zu ändern.").pack(side="left")
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
    dialog.lift()
    dialog.focus_force()
    dialog.grab_set()
    dialog.wait_window()
    # Das Bestaetigungsfenster ist selbst modal - den Griff zurueckgeben.
    try:
        fenster.grab_set()
    except tk.TclError:
        pass
    return ergebnis["wert"]


class FeatureAuswahl:
    """
    Die Features aus probe.json als Mehrfachauswahl, ebenfalls mit der
    Schnittstelle einer StringVar - get() liefert "A, B" wie ein
    Listenfeld.

    Eine Liste mit Suchfeld und keine Haekchen: LibreOffice bringt 1680
    Features mit. Die Auswahl lebt deshalb unabhaengig davon, was die
    Liste gerade zeigt; sonst verloere jedes Filtern die Auswahl der
    ausgeblendeten Eintraege.

    Ein eingetragenes Feature, das die Datei nicht mehr kennt, bleibt
    ausgewaehlt und steht rot da. Stillschweigend verschwinden darf es
    nicht - abwaehlen ist eine Entscheidung.
    """

    def __init__(self, eltern, namen, titel, vorwahl):
        import tkinter as tk
        from tkinter import ttk
        self._rueckrufe = []
        self._titel = titel or {}
        self._unbekannt = [n for n in vorwahl if n not in namen]
        self._namen = list(namen) + self._unbekannt
        # Das Eingetragene in seiner Reihenfolge. Sortiert nach der
        # Datei saehe jedes Oeffnen nach einer Aenderung aus.
        self._gewaehlt = list(vorwahl)
        self._sichtbar = []

        self.widget = ttk.Frame(eltern)
        kopf = ttk.Frame(self.widget)
        kopf.pack(fill="x")
        ttk.Label(kopf, text="Suchen:").pack(side="left")
        self._suche = tk.StringVar()
        ttk.Entry(kopf, textvariable=self._suche, width=24).pack(
            side="left", padx=(4, 8))
        ttk.Button(kopf, text="Auswahl leeren",
                   command=self._leeren).pack(side="left")
        self._zaehler = ttk.Label(kopf, foreground="#555")
        self._zaehler.pack(side="left", padx=(10, 0))

        kasten = ttk.Frame(self.widget)
        kasten.pack(fill="both", expand=True, pady=(4, 0))
        self._liste = tk.Listbox(kasten, selectmode="multiple", height=4,
                                 exportselection=False, activestyle="none")
        leiste = ttk.Scrollbar(kasten, orient="vertical",
                               command=self._liste.yview)
        self._liste.configure(yscrollcommand=leiste.set)
        self._liste.pack(side="left", fill="both", expand=True)
        leiste.pack(side="right", fill="y")

        self._liste.bind("<<ListboxSelect>>", self._auswahl_geaendert)
        self._suche.trace_add("write", lambda *_a: self._fuelle())
        self._fuelle()

    def get(self):
        return ", ".join(self._gewaehlt)

    def beobachte(self, rueckruf):
        self._rueckrufe.append(rueckruf)

    def _anzeige(self, name):
        titel = self._titel.get(name, "")
        text = name if not titel or titel == name else name + "  –  " + titel
        if name in self._unbekannt:
            text += "   (nicht in dieser Datei)"
        return text

    def _fuelle(self):
        muster = self._suche.get().strip().lower()
        self._sichtbar = [n for n in self._namen
                          if not muster or muster in self._anzeige(n).lower()]
        self._liste.delete(0, "end")
        for index, name in enumerate(self._sichtbar):
            self._liste.insert("end", self._anzeige(name))
            if name in self._unbekannt:
                self._liste.itemconfigure(index, foreground="#b00000")
            if name in self._gewaehlt:
                self._liste.selection_set(index)
        self._zaehle()

    def _auswahl_geaendert(self, _ereignis=None):
        markiert = set(self._liste.curselection())
        for index, name in enumerate(self._sichtbar):
            if index in markiert and name not in self._gewaehlt:
                self._gewaehlt.append(name)
            elif index not in markiert and name in self._gewaehlt:
                self._gewaehlt.remove(name)
        self._melde()

    def _leeren(self):
        self._gewaehlt = []
        self._liste.selection_clear(0, "end")
        self._melde()

    def _melde(self):
        self._zaehle()
        for rueckruf in self._rueckrufe:
            rueckruf()

    def _zaehle(self):
        anzahl = len(self._gewaehlt)
        text = "{0} von {1} ausgewählt".format(anzahl, len(self._namen))
        if not anzahl:
            text += " – der Installer nimmt seinen Standardumfang"
        self._zaehler.configure(text=text)


class SetupTypAuswahl:
    """
    Der Setup-Typ eines Inno-Setups als Auswahlliste, mit der
    Schnittstelle einer StringVar. Angezeigt wird "name – Titel", get()
    liefert nur den Namen - oder AUFGABEN_VORGABE.
    """

    TRENNER = "  –  "

    def __init__(self, eltern, typen, vorwahl):
        import tkinter as tk
        from tkinter import ttk
        self._rueckrufe = []
        self._namen = [t["name"] for t in typen]
        werte = [review_mod.AUFGABEN_VORGABE] + [
            t["name"] + (self.TRENNER + t["title"] if t.get("title")
                         and t["title"] != t["name"] else "")
            for t in typen]
        self._var = tk.StringVar()
        self.widget = ttk.Combobox(eltern, textvariable=self._var, values=werte,
                                   state="readonly")
        name = review_mod.aus_text("setuptyp", vorwahl)
        if name and name not in self._namen:
            werte.append(name + self.TRENNER + "(nicht in dieser Datei)")
            self.widget.configure(values=werte)
        self._var.set(next((w for w in werte if name and w.split(self.TRENNER)[0] == name),
                           review_mod.AUFGABEN_VORGABE))
        self._var.trace_add("write", lambda *_a: self._melde())

    def get(self):
        text = self._var.get()
        if text == review_mod.AUFGABEN_VORGABE:
            return text
        return text.split(self.TRENNER)[0]

    def set(self, wert):
        self._var.set(wert)

    def beobachte(self, rueckruf):
        self._rueckrufe.append(rueckruf)

    def _melde(self):
        for rueckruf in self._rueckrufe:
            rueckruf()


class InnoAuswahl:
    """
    Komponenten oder Aufgaben eines Inno-Setups als Haekchen, mit der
    Schnittstelle einer StringVar wie FeatureAuswahl.

    Haekchen statt Liste mit Suche: ein Inno-Setup hat eine Handvoll
    Eintraege, und die Einschraenkungen
    - fest, nicht unter Windows 11, gehoert zu einer Komponente - lassen
    sich an einem Haekchen zeigen.

    Daneben der Schalter "Wie der Setup-Typ" bzw. "Vorgabe des
    Installers". Er ist der Unterschied zwischen "nichts eingetragen" und
    "ausdruecklich diese Auswahl":
      Komponenten  an -> get() == ""; die Haekchen zeigen, was der im Feld
                        Setup-Typ gewaehlte Typ installiert
      Aufgaben     an -> get() == AUFGABEN_VORGABE; aus und nichts
                        angehakt -> "" = ausdruecklich keine
    Beim Ausschalten wird mit dem vorbelegt, was der Installer selbst
    anhaken wuerde - wer nur ein Haekchen aendern will, soll nicht erst
    alle anderen nachbauen muessen.
    """

    # Sechs Zeilen, mehr rollt. Das Fenster richtet sich nach seinem
    # Inhalt und laesst sich maximieren - siehe zeige_review().
    SICHTBARE_ZEILEN = 6

    def __init__(self, eltern, eintraege, vorwahl_text, aufgaben=False, typen=()):
        import tkinter as tk
        from tkinter import ttk
        self._tk = tk
        self._rueckrufe = []
        self._aufgaben = aufgaben
        self._eintraege = list(eintraege)
        self._typen = list(typen)
        self._komponenten_quelle = None

        if aufgaben:
            gewaehlt = review_mod.aus_text("aufgaben", vorwahl_text)
            vorgabe = gewaehlt is None
        else:
            gewaehlt = review_mod.aus_text("features", vorwahl_text)
            vorgabe = not gewaehlt
        gewaehlt = gewaehlt or []
        bekannt = {e["name"].lower() for e in self._eintraege}
        for name in gewaehlt:
            if name.lower() not in bekannt:
                self._eintraege.append({"name": name, "title": "", "unbekannt": True})

        # Schalter und Typauswahl rechts NEBEN der Liste, nicht darueber:
        # zwei Kopfzeilen hoben die Karte Installeraufruf ueber die
        # Fensterhoehe, und das Fenster ist so hoch wie seine hoechste Karte.
        self.widget = ttk.Frame(eltern)
        seite = ttk.Frame(self.widget)
        seite.pack(side="right", fill="y", padx=(10, 0))
        self._vorgabe = tk.BooleanVar(value=vorgabe)
        ttk.Checkbutton(seite, text=("Vorgabe des Installers" if aufgaben
                                     else "Wie der Setup-Typ"),
                        variable=self._vorgabe,
                        command=self._vorgabe_umgeschaltet).pack(anchor="w")
        self._typ_quelle = None

        hintergrund = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
        kasten = ttk.Frame(self.widget)
        kasten.pack(side="left", fill="both", expand=True)
        # Die Hoehe wird unten an den tatsaechlichen Zeilen gemessen. Eine
        # feste Pixelzahl je Zeile stimmte nur bei 100 % Skalierung; bei
        # 150 % waren von drei Zeilen noch anderthalb zu sehen.
        self._leinwand = tk.Canvas(kasten, height=1, highlightthickness=0,
                                   background=hintergrund)
        leiste = ttk.Scrollbar(kasten, orient="vertical", command=self._leinwand.yview)
        self._leinwand.configure(yscrollcommand=leiste.set)
        self._leinwand.pack(side="left", fill="both", expand=True)
        if self._zeilenzahl() > self.SICHTBARE_ZEILEN:
            leiste.pack(side="right", fill="y")
        innen = tk.Frame(self._leinwand, background=hintergrund)
        self._leinwand.create_window((0, 0), window=innen, anchor="nw")
        innen.bind("<Configure>", lambda _e: self._leinwand.configure(
            scrollregion=self._leinwand.bbox("all")))

        self._haken = {}
        self._knoepfe = {}
        gruppe = None
        klein = ("TkDefaultFont", 8)
        for eintrag in self._eintraege:
            if self._mit_gruppen() and eintrag.get("group", "") != gruppe \
                    and eintrag.get("group"):
                gruppe = eintrag["group"]
                tk.Label(innen, text=gruppe, background=hintergrund, foreground="#555",
                         font=klein).pack(anchor="w", pady=(2, 0))
            name = eintrag["name"]
            var = tk.BooleanVar(value=name.lower() in {g.lower() for g in gewaehlt}
                                or bool(eintrag.get("fixed")))
            knopf = tk.Checkbutton(innen, variable=var, anchor="w",
                                   background=hintergrund, activebackground=hintergrund,
                                   command=self._melde)
            knopf.pack(anchor="w", padx=(4 + 16 * int(eintrag.get("depth", 0) or 0), 0))
            self._haken[name] = var
            self._knoepfe[name] = knopf
        self._beschrifte()
        self._sperre()

        # Hoehe und Breite aus den gezeichneten Zeilen. Das Mausrad an
        # jedem Element einzeln: ein <Enter>/<Leave> am Rahmen schaltete
        # es ab, sobald der Zeiger auf ein Haekchen kam.
        innen.update_idletasks()
        zeilen = innen.pack_slaves()
        sichtbar = zeilen[:self.SICHTBARE_ZEILEN]
        hoehe = sum(z.winfo_reqheight() + 2 for z in sichtbar) if sichtbar else 20
        self._leinwand.configure(height=hoehe, width=innen.winfo_reqwidth())
        for widget in [self._leinwand, innen] + zeilen:
            widget.bind("<MouseWheel>", self._rad)

    def _mit_gruppen(self):
        """Gruppenueberschriften nur, wenn es mehr als eine Gruppe gibt -
        eine einzige ("Zusaetzliche Symbole") kostet nur eine Zeile."""
        return self._aufgaben and len(
            {e.get("group") for e in self._eintraege if e.get("group")}) > 1

    def _zeilenzahl(self):
        gruppen = {e.get("group") for e in self._eintraege if e.get("group")} \
            if self._mit_gruppen() else set()
        return len(self._eintraege) + len(gruppen)

    def _rad(self, ereignis):
        if self._zeilenzahl() > self.SICHTBARE_ZEILEN:
            self._leinwand.yview_scroll(int(-ereignis.delta / 120), "units")
        return "break"

    def verbinde_komponenten(self, quelle):
        """Aufgaben: zeigen, wenn ihre Komponente abgewaehlt ist."""
        self._komponenten_quelle = quelle
        quelle.beobachte(self._beschrifte)
        self._beschrifte()

    def _beschrifte(self):
        komponenten = None
        if self._komponenten_quelle is not None:
            text = self._komponenten_quelle.get()
            komponenten = {n.strip().lower() for n in text.split(",") if n.strip()} \
                if text.strip() else None
        for eintrag in self._eintraege:
            name = eintrag["name"]
            titel = eintrag.get("title", "")
            text = name if not titel or titel == name else name + "  –  " + titel
            farbe = "#000000"
            if eintrag.get("unbekannt"):
                text += "   (nicht in dieser Datei)"
                farbe = "#b00000"
            elif eintrag.get("fixed"):
                text += "   (fest)"
            if not eintrag.get("unbekannt") and not eintrag.get("applies_win11", True):
                text += "   (nicht unter Windows 11)"
                farbe = "#888888"
            noetig = review_mod.inno_komponenten_im_ausdruck(eintrag.get("components", ""))
            if noetig and komponenten is not None and not any(
                    n.lower() in komponenten for n in noetig):
                text += "   ⚠ braucht " + " / ".join(noetig)
                farbe = "#b06000"
            self._knoepfe[name].configure(text=text, foreground=farbe)

    def _sperre(self):
        vorgabe = self._vorgabe.get()
        for eintrag in self._eintraege:
            gesperrt = vorgabe or bool(eintrag.get("fixed"))
            self._knoepfe[eintrag["name"]].configure(
                state="disabled" if gesperrt else "normal")

    def _vorbelegung(self):
        if self._aufgaben:
            return {e["name"] for e in self._eintraege
                    if not e.get("unchecked") and e.get("applies_win11", True)
                    and not e.get("unbekannt")}
        return set(self._aktueller_typ().get("components", []))

    def _aktueller_typ(self):
        """Der im Feld Setup-Typ gewaehlte Typ; bei der Vorgabe der erste -
        so macht es auch Inno."""
        name = self._typ_quelle.get() if self._typ_quelle is not None else ""
        for typ in self._typen:
            if typ["name"] == name:
                return typ
        return self._typen[0] if self._typen else {"components": []}

    def verbinde_typ(self, quelle):
        """Komponenten: bei 'Wie der Setup-Typ' zeigen, was der Typ installiert."""
        self._typ_quelle = quelle
        quelle.beobachte(self._typ_geaendert)
        self._typ_geaendert()

    def _typ_geaendert(self):
        if self._vorgabe.get():
            enthalten = {n.lower() for n in self._aktueller_typ().get("components", [])}
            for eintrag in self._eintraege:
                self._haken[eintrag["name"]].set(
                    eintrag["name"].lower() in enthalten or bool(eintrag.get("fixed")))

    def _vorgabe_umgeschaltet(self):
        if not self._vorgabe.get():
            vorbelegt = self._vorbelegung()
            for eintrag in self._eintraege:
                self._haken[eintrag["name"]].set(
                    eintrag["name"] in vorbelegt or bool(eintrag.get("fixed")))
        elif not self._aufgaben:
            self._typ_geaendert()
        self._sperre()
        self._melde()

    def get(self):
        if self._vorgabe.get():
            return review_mod.AUFGABEN_VORGABE if self._aufgaben else ""
        return ", ".join(e["name"] for e in self._eintraege
                         if self._haken[e["name"]].get())

    def beobachte(self, rueckruf):
        self._rueckrufe.append(rueckruf)

    def _melde(self):
        for rueckruf in self._rueckrufe:
            rueckruf()


# Reservierter Schluessel im Rueckgabewert von zeige_review(): kein
# Feld der product.toml, sondern die Protokollzeilen des Bildschreibens.
# Dasselbe Muster wie "dependency".
BILD_MELDUNGEN = "__bildmeldungen__"


def bild_verkleinern(tk, foto, faktor):
    """
    Verkleinert ein PhotoImage exakt auf das Verhaeltnis "faktor".

    In ZWEI Schritten, und das ist keine Umstaendlichkeit: Tk wendet in
    einem einzigen copy-Aufruf zuerst das Unterabtasten an. Aus einem
    512er Bild wuerden damit erst 32 Punkte und daraus wieder 160 - ein
    Ergebnis, das nur noch aus Kloetzen besteht. Gemessen an einem
    Streifenmuster kam dabei eine einfarbige Flaeche heraus.

    Erst zoomen, dann unterabtasten, liefert die uebliche
    Punktabtastung: das Muster bleibt erhalten, wenn auch ohne
    Glaettung. Mehr ist ohne Fremdbibliothek nicht zu haben, und fuer
    ein flaechiges Symbol reicht es.
    """
    mittel = tk.PhotoImage()
    mittel.tk.call(mittel, "copy", foto,
                   "-zoom", faktor.numerator, faktor.numerator)
    klein = tk.PhotoImage()
    klein.tk.call(klein, "copy", mittel,
                  "-subsample", faktor.denominator, faktor.denominator)
    return klein


def bild_fuer_produkt(tk, pfad):
    """
    Laedt das Bild und bringt es auf die Groesse, die opsi verlangt.

    Rueckgabe: (foto, meldung). foto ist None, wenn sich nichts anzeigen
    laesst - dann sagt die Meldung, warum. Die Meldung ist auch bei
    Erfolg gefuellt: sie nennt die Masse und, falls verkleinert wurde,
    dass verkleinert wurde.
    """
    ziel = review_mod.icon_kante()
    breite, hoehe = review_mod.bildmasse(pfad)
    masse = "{0}x{1}".format(breite, hoehe) if breite else ""

    if not pfad.lower().endswith(".png"):
        # Tk laedt nur PNG (und GIF/PPM). BMP und JPG bleiben erlaubt,
        # wandern aber unveraendert ins Produkt.
        teile = [t for t in (masse, "Vorschau nur fuer PNG.") if t]
        if breite and (breite, hoehe) != (ziel, ziel):
            teile.append("opsi verlangt {0}x{0}.".format(ziel))
        return None, "  ".join(teile)

    try:
        foto = tk.PhotoImage(file=pfad)
    except tk.TclError as fehler:
        return None, "Das Bild laesst sich nicht anzeigen: " + str(fehler)

    breite, hoehe = foto.width(), foto.height()
    if (breite, hoehe) == (ziel, ziel):
        return foto, "{0}x{0} - genau richtig.".format(ziel)

    if breite != hoehe:
        return foto, ("{0}x{1} und nicht quadratisch. opsi verlangt {2}x{2}; "
                      "was zu tun ist, entscheidest besser du - das Bild "
                      "wandert unveraendert ins Produkt."
                      .format(breite, hoehe, ziel))

    faktor = review_mod.skalierungsfaktor(breite)
    if faktor is None:
        if breite < ziel:
            return foto, ("{0}x{0} - kleiner als die von opsi verlangten "
                          "{1}x{1}. Es wandert unveraendert ins Produkt."
                          .format(breite, ziel))
        return foto, ("{0}x{0} - laesst sich nicht sauber auf {1}x{1} "
                      "bringen. Bitte vorher anpassen; unveraendert wuerde "
                      "es am Client nicht passen.".format(breite, ziel))

    klein = bild_verkleinern(tk, foto, faktor)
    return klein, ("{0}x{0} - wird beim Uebernehmen auf {1}x{1} verkleinert. "
                   "Punktabtastung, keine Glaettung: bei feinen Details "
                   "sieht ein Bildbearbeitungsprogramm besser aus."
                   .format(breite, ziel))


def zeige_review(parent, pruefung):
    """
    Zeigt die aus der Datei gelesenen Angaben zur Bestaetigung.

    Rueckgabe:
      dict  - die geaenderten Felder (leer, wenn nur bestaetigt wurde)
      None  - abgebrochen; der laufende Durchgang endet dann

    Laeuft ausschliesslich im Tk-Hauptthread.
    """
    import tkinter as tk
    from tkinter import filedialog, ttk

    fenster = tk.Toplevel(parent)
    fenster.title(("Bearbeiten: " if pruefung.get("modus") == "bearbeiten"
                   else "Analyse: ") + pruefung["produkt"])
    # Kein transient(): unter Windows verliert ein solches Fenster die
    # Schaltflaechen zum Maximieren und Minimieren. Modal bleibt es ueber
    # grab_set() am Ende.
    #
    # Gross, weil 1920x1080 die kleinste Aufloesung ist, fuer die das Panel
    # gedacht ist: drei Viertel der Breite, fast die ganze Hoehe. Die
    # frueher festen 1100x860 Punkte reichten bei Windows-Skalierung
    # (125 %, 150 %) nicht - die Schrift waechst mit, das Fenster nicht.
    schirm_b, schirm_h = fenster.winfo_screenwidth(), fenster.winfo_screenheight()
    breite = min(max(1100, int(schirm_b * 0.75)), schirm_b - 40)
    hoehe = min(max(860, int(schirm_h * 0.9)), schirm_h - 80)
    fenster.geometry("{0}x{1}+{2}+{3}".format(
        breite, hoehe, max(0, (schirm_b - breite) // 2), max(0, (schirm_h - hoehe) // 3)))
    fenster.minsize(760, 520)

    ergebnis = {"wert": None}
    ist_neu = pruefung["neu_angelegt"]

    rahmen = ttk.Frame(fenster, padding=12)
    rahmen.pack(fill="both", expand=True)

    ttk.Label(
        rahmen,
        text=("Neues Produkt " if ist_neu else "Vorhandenes Produkt ")
             + pruefung["produkt"],
        font=("TkDefaultFont", 11, "bold"),
    ).pack(anchor="w")
    ttk.Label(
        rahmen, wraplength=900, foreground="#555",
        text=("Die Angaben stammen aus der Installerdatei. Was hier bestätigt "
              "wird, landet in product.toml." if ist_neu else
              "Links steht, was bisher in product.toml eingetragen ist, rechts "
              "der Wert, mit dem gebaut wird. Abweichungen sind hervorgehoben."),
    ).pack(anchor="w", pady=(2, 10))

    # --- Die Schaltflaechen -------------------------------------------
    # Bewusst als Erstes gepackt, mit side="bottom": pack vergibt den
    # Platz in der Reihenfolge der Aufrufe, und was zuletzt kommt, faellt
    # bei zu geringer Fensterhoehe heraus. Die Knoepfe sind das Letzte,
    # was fehlen darf - ohne sie laesst sich das Fenster nur noch ueber
    # das Schliesskreuz beantworten.
    # Grund, warum das Fenster beim Uebernehmen offen bleibt. Muss vor
    # uebernehmen() stehen, damit die Funktion darauf zugreifen kann.
    einwand_var = tk.StringVar()

    def uebernehmen():
        geaendert = {}
        einwaende = []
        aktueller_typ = (eingaben["source.type"].get().strip()
                         if "source.type" in eingaben else "")
        for feld in pruefung["felder"]:
            # Ausgeblendete typabhaengige Felder nicht schreiben: wer den
            # Typ waehrend der Bearbeitung wechselt, soll den Rest des
            # vorigen Typs nicht in der product.toml wiederfinden.
            if feld.get("nur_bei_typ") and aktueller_typ not in feld["nur_bei_typ"]:
                continue
            neu = eingaben[feld["schluessel"]].get().strip()
            meldung = review_mod.pruefe_feldwert(feld, neu)
            if meldung:
                einwaende.append(meldung)
                continue
            if neu != str(feld["bisher"]):
                geaendert[feld["schluessel"]] = neu
        # Widersprueche zwischen mehreren Feldern. Ohne diese Runde
        # liesse sich ein Zustand bestaetigen, den erst der Bau ablehnt -
        # lange nachdem das Fenster zu ist.
        einwaende += review_mod.pruefe_felder(
            {f["schluessel"]: eingaben[f["schluessel"]].get().strip()
             for f in pruefung["felder"]})
        if einwaende:
            # Nicht schliessen: sonst waere die Eingabe weg und der
            # Grund mit ihr.
            einwand_var.set("\n".join("• " + e for e in einwaende))
            return
        # Bloecke: nur die geaenderten Arten pruefen und schreiben. Ein
        # schon fehlerhafter, unveraenderter Block soll nicht verhindern,
        # dass sich anderes speichern laesst - den meldet der Bau.
        bloecke = {t.name: t.werte() for t in block_tabellen if t.geaendert()}
        werte_jetzt = {f["schluessel"]: eingaben[f["schluessel"]].get()
                       for f in pruefung["felder"]}
        pruef_bloecke = dict(bloecke)
        args_alt = next((str(f["bisher"]) for f in pruefung["felder"]
                         if f["schluessel"] == "install.property_args"), "")
        if "property" in bloecke or werte_jetzt.get("install.property_args", "").strip() \
                != args_alt.strip():
            pruef_bloecke.setdefault("property", next(
                t.werte() for t in block_tabellen if t.name == "property"))
        else:
            werte_jetzt.pop("install.property_args", None)
        einwaende = review_mod.pruefe_bloecke(pruef_bloecke, werte_jetzt)
        if einwaende:
            einwand_var.set("\n".join("• " + e for e in einwaende))
            return
        if bloecke:
            geaendert[review_mod.BLOECKE_SCHLUESSEL] = bloecke
        if dep_liste is not None:
            gewaehlt = [dep_liste.get(i) for i in dep_liste.curselection()]
            if gewaehlt != list(pruefung["dependency"]):
                geaendert["dependency"] = gewaehlt

        # Das Bild wird HIER geschrieben, im Tk-Faden: das Verkleinern
        # laeuft ueber PhotoImage, und Tk ist nicht threadsicher. Nach
        # draussen geht nur der Protokolltext - genauso wie bei
        # "dependency" ein reservierter Schluessel, kein Feld.
        meldungen = []
        uebernimm_bild(meldungen.append)
        if meldungen:
            geaendert[BILD_MELDUNGEN] = meldungen

        ergebnis["wert"] = geaendert
        fenster.destroy()

    def abbrechen():
        ergebnis["wert"] = None
        fenster.destroy()

    knoepfe = ttk.Frame(rahmen)
    knoepfe.pack(side="bottom", fill="x", pady=(10, 0))
    # Nicht "Abbrechen": das waere zweideutig, wenn mehrere Produkte
    # ausgewaehlt sind. Verworfen wird genau dieses eine.
    hinweis(ttk.Button(knoepfe, text="Dieses Produkt überspringen", command=abbrechen),
            "Verwirft alle Änderungen in diesem Fenster. Für dieses Produkt "
            "entfallen die weiteren Schritte des laufenden Durchgangs; andere "
            "ausgewählte Produkte laufen weiter.").pack(side="right")
    hinweis(ttk.Button(knoepfe, text="Übernehmen und weiter", command=uebernehmen),
            "Prüft alle Angaben und schreibt die geänderten in product.toml. "
            "Bei einem Widerspruch bleibt das Fenster offen, und der Grund "
            "steht darüber.").pack(side="right", padx=(0, 8))
    if review_mod.hat_fehler(pruefung):
        ttk.Label(knoepfe, foreground="#b00000", wraplength=520,
                  text="Mit diesen Befunden wird der Bau fehlschlagen.").pack(
            side="left")
    ttk.Label(rahmen, textvariable=einwand_var, foreground="#b00000",
              wraplength=880, justify="left").pack(side="bottom", anchor="w")
    ttk.Separator(rahmen, orient="horizontal").pack(side="bottom", fill="x")

    # --- Die Felder ---------------------------------------------------
    # Registerkarten statt einer langen Liste: sechzehn Felder
    # untereinander sprengen die Fensterhoehe, und ein Rollbalken
    # versteckt genau das, was man vergleichen will. So ist immer eine
    # ganze Karte auf einen Blick da, und das Fenster bleibt so hoch wie
    # seine laengste.
    #
    # Die Karten sind die Sektionen der product.toml - wer ein Feld
    # sucht, findet es dort, wo es auch in der Datei steht.
    buch = ttk.Notebook(rahmen)
    buch.pack(fill="x", pady=(0, 6))

    eingaben = {}
    typen = review_mod.bekannte_typen()
    # Widgets typabhaengiger Felder, um sie beim Wechsel des
    # Installertyps ein- und auszublenden.
    typ_abhaengig = []
    typ_variable = {"wert": None}

    # Das Bild im Installationsfenster. "quelle" ist der Pfad der
    # gewaehlten Vorlage, solange sie noch ausserhalb des Produkts
    # liegt; "foto" haelt die Referenz auf das angezeigte PhotoImage.
    # Ohne die raeumt Python es ab und das Bild verschwindet wieder -
    # der Klassiker bei tkinter.
    bildzustand = {"quelle": "", "bild": None, "text": None, "foto": None}
    produkt_dir = os.path.join(ROOT, "products", pruefung["produkt"])
    # Die Vorschau des Installeraufrufs auf der Karte Installation. Nicht
    # "vorschau" - so heisst in der Kartenschleife schon der Rahmen der
    # Bildvorschau, und der ueberschrieb dieses Dictionary.
    aufruf_vorschau = {"text": None, "meldung": None}

    def zeige_bild(pfad):
        """Vorschau auffrischen. Sie zeigt das Ergebnis, nicht die Vorlage."""
        if bildzustand["bild"] is None:
            return
        bildzustand["bild"].configure(image="")
        bildzustand["foto"] = None
        if not pfad:
            bildzustand["text"].configure(text="Kein Bild hinterlegt.")
            return
        if not os.path.isfile(pfad):
            bildzustand["text"].configure(
                text="Die Datei fehlt: " + pfad + "  Der Bau bricht damit ab.")
            return
        foto, meldung = bild_fuer_produkt(tk, pfad)
        bildzustand["text"].configure(text=meldung)
        if foto is not None:
            bildzustand["bild"].configure(image=foto)
            bildzustand["foto"] = foto

    def waehle_bild(variable):
        pfad = filedialog.askopenfilename(
            parent=fenster, title="Bild fuer das Installationsfenster",
            filetypes=[("PNG-Bilder", "*.png"),
                       ("Alle Dateien", "*.*")])
        if not pfad:
            return
        bildzustand["quelle"] = pfad
        # Im Feld steht der Zielname, nicht der Quellpfad: geschrieben
        # wird immer PNG, wenn wir das Bild selbst erzeugen, sonst die
        # Endung der Vorlage.
        endung = os.path.splitext(pfad)[1].lower()
        variable.set("icon" + (".png" if endung == ".png" else endung))
        zeige_bild(pfad)

    def uebernimm_bild(log):
        """
        Legt das gewaehlte Bild im Produktverzeichnis ab. Laeuft erst
        beim Uebernehmen - wer das Fenster verwirft, hinterlaesst nichts.
        """
        quelle = bildzustand["quelle"]
        if not quelle or not os.path.isfile(quelle):
            return
        name = eingaben["product.icon"].get().strip()
        if not name:
            return
        ziel = os.path.join(produkt_dir, name)
        if os.path.abspath(quelle) == os.path.abspath(ziel):
            return
        foto, _meldung = bild_fuer_produkt(tk, quelle)
        kante = review_mod.icon_kante()
        if foto is not None and (foto.width(), foto.height()) == (kante, kante) \
                and review_mod.bildmasse(quelle) != (kante, kante):
            foto.write(ziel, format="png")
            log("  Bild auf {0}x{0} verkleinert: {1}".format(kante, name))
        else:
            shutil.copy2(quelle, ziel)
            log("  Bild uebernommen: " + name)

    # Komponenten und Aufgaben eines Inno-Setups. Die Aufgaben-Auswahl
    # braucht die Komponenten-Auswahl, um abhaengige Aufgaben zu markieren.
    inno = pruefung.get("inno") or {"typen": [], "komponenten": [], "aufgaben": []}
    inno_widgets = {}

    nach_gruppe = {}
    for feld in pruefung["felder"]:
        nach_gruppe.setdefault(feld.get("gruppe", "Sonstiges"), []).append(feld)
    # Die Array-Tabellen ([[pre.registry]] ...) stehen unter den Feldern
    # ihrer Karte; eine Karte kann auch nur aus ihnen bestehen.
    bloecke_nach_gruppe = {}
    for _block in review_mod.BLOECKE:
        bloecke_nach_gruppe.setdefault(_block["gruppe"], []).append(_block["name"])
        nach_gruppe.setdefault(_block["gruppe"], [])
    block_tabellen = []
    reihenfolge = [g for g in review_mod.GRUPPEN if g in nach_gruppe]
    reihenfolge += [g for g in nach_gruppe if g not in reihenfolge]

    karten = []
    for gruppe in reihenfolge:
        blatt = ttk.Frame(buch, padding=10)
        buch.add(blatt, text=" " + gruppe + " ")
        blatt.columnconfigure(2, weight=1)
        if not ist_neu and nach_gruppe[gruppe]:
            ttk.Label(blatt, text="bisher", foreground="#777").grid(
                row=0, column=1, sticky="w", padx=(0, 10))
            ttk.Label(blatt, text="wird gebaut mit", foreground="#777").grid(
                row=0, column=2, sticky="w")

        karten_felder = []
        for zeile, feld in enumerate(nach_gruppe[gruppe], start=1):
            art = feld.get("art", "text")
            # Mehrzeilige Bedienelemente: Beschriftung oben, nicht mittig.
            oben = art in ("zeilen", "umgebung", "mehrzeilig", "features", "aufgaben")
            beschriftung = ttk.Label(blatt, text=feld["beschriftung"] + ":")
            beschriftung.grid(row=zeile, column=0, sticky="nw" if oben else "w",
                              pady=4, padx=(0, 10))
            if not ist_neu:
                abweichung = str(feld["bisher"]) != str(feld["vorschlag"])
                bisher_label = ttk.Label(
                    blatt, text=feld["bisher"] or "-", width=28,
                    wraplength=240, justify="left",
                    foreground="#b06000" if abweichung else "#777",
                )
                bisher_label.grid(row=zeile, column=1, padx=(0, 10), pady=4,
                                  sticky="nw" if oben else "w")
            else:
                bisher_label = None
            variable = tk.StringVar(value=feld["vorschlag"])
            if art in ("zeilen", "umgebung"):
                variable = ZeilenFeld(blatt, feld["vorschlag"])
                widget = variable.widget
            elif art == "mehrzeilig":
                variable = ZeilenFeld(blatt, feld["vorschlag"],
                                      hoehe=feld.get("hoehe", 3), umbrechen=True)
                widget = variable.widget
            elif art == "setuptyp" and inno["typen"]:
                variable = SetupTypAuswahl(blatt, inno["typen"], feld["vorschlag"])
                widget = variable.widget
                inno_widgets["typ"] = variable
            elif art == "setuptyp":
                widget = ttk.Entry(blatt, textvariable=variable)
            elif art == "features" and inno["komponenten"]:
                variable = InnoAuswahl(blatt, inno["komponenten"], feld["vorschlag"],
                                       typen=inno["typen"])
                widget = variable.widget
                inno_widgets["komponenten"] = variable
                if inno_widgets.get("typ"):
                    variable.verbinde_typ(inno_widgets["typ"])
            elif art == "aufgaben" and inno["aufgaben"]:
                variable = InnoAuswahl(blatt, inno["aufgaben"], feld["vorschlag"],
                                       aufgaben=True)
                widget = variable.widget
                if inno_widgets.get("komponenten"):
                    variable.verbinde_komponenten(inno_widgets["komponenten"])
            elif art == "aufgaben":
                widget = ttk.Frame(blatt)
                ttk.Entry(widget, textvariable=variable).pack(fill="x")
                ttk.Label(widget, foreground="#555", wraplength=520, justify="left",
                          text="Die Datei nennt keine Aufgaben. Namen von Hand, mit "
                               "Komma getrennt; leer = ausdrücklich keine, "
                               + review_mod.AUFGABEN_VORGABE
                               + " = so, wie der Installer es vorsieht.").pack(anchor="w")
            elif art == "features" and pruefung["features"]:
                variable = FeatureAuswahl(
                    blatt, pruefung["features"],
                    pruefung.get("feature_titel", {}),
                    review_mod.aus_text("features", feld["vorschlag"]))
                widget = variable.widget
            elif art == "features":
                # Die Datei nennt keine Features - etwa ein Inno-Setup, das
                # sich nicht lesen liess, oder eines ohne Komponenten.
                widget = ttk.Frame(blatt)
                ttk.Entry(widget, textvariable=variable).pack(fill="x")
                ttk.Label(widget, foreground="#555", wraplength=520,
                          justify="left",
                          text="Die Datei nennt keine Features. Namen von Hand, "
                               "mit Komma getrennt - bei Inno die "
                               "Komponenten.").pack(anchor="w")
            elif art == "auswahl" and feld.get("werte") is not None:
                widget = ttk.Combobox(blatt, textvariable=variable,
                                      values=list(feld["werte"]),
                                      state="readonly")
            elif art == "auswahl":
                widget = ttk.Combobox(blatt, textvariable=variable,
                                      values=typen)
                if feld["schluessel"] == "source.type":
                    typ_variable["wert"] = variable
            elif art == "ja_nein_leer":
                widget = ttk.Combobox(blatt, textvariable=variable,
                                      values=list(review_mod.JA_NEIN),
                                      state="readonly")
            elif art == "datei":
                widget = ttk.Frame(blatt)
                ttk.Entry(widget, textvariable=variable).pack(
                    side="left", fill="x", expand=True)
                ttk.Button(widget, text="Auswählen …",
                           command=lambda v=variable: waehle_bild(v)).pack(
                    side="left", padx=(6, 0))
            else:
                widget = ttk.Entry(blatt, textvariable=variable)
            widget.grid(row=zeile, column=2, sticky="ew", pady=4)
            eingaben[feld["schluessel"]] = variable
            widgets = [w for w in (beschriftung, bisher_label, widget) if w]
            karten_felder.append((feld, widgets))
            if feld.get("nur_bei_typ"):
                typ_abhaengig.append((feld, widgets))

        # Die Vorschau steht unter dem Raster, nicht daneben: 160 Punkte
        # Hoehe wuerden die Zeilenhoehe der ganzen Karte sprengen.
        if any(f.get("art") == "datei" for f in nach_gruppe[gruppe]):
            vorschau = ttk.Frame(blatt)
            vorschau.grid(row=len(nach_gruppe[gruppe]) + 1, column=1,
                          columnspan=2, sticky="w", pady=(10, 0))
            bildzustand["bild"] = ttk.Label(vorschau, relief="solid",
                                            borderwidth=1)
            bildzustand["bild"].pack(side="left")
            bildzustand["text"] = ttk.Label(vorschau, foreground="#555",
                                            wraplength=420, justify="left")
            bildzustand["text"].pack(side="left", padx=(10, 0), anchor="n")

        # Was aus den Feldern dieser Karte am Client wird. Wer Argumente
        # blind eintippt, sieht sonst erst im Log des Clients, dass ein
        # Schalter doppelt dasteht oder ein Anfuehrungszeichen fehlt.
        if any(f["schluessel"] == "install.args" for f in nach_gruppe[gruppe]):
            aufruf = ttk.LabelFrame(
                blatt, text="So wird der Installer am Client aufgerufen",
                padding=8)
            aufruf.grid(row=len(nach_gruppe[gruppe]) + 1, column=0,
                        columnspan=3, sticky="ew", pady=(10, 0))
            aufruf_vorschau["text"] = tk.Text(
                aufruf, height=3, width=40, wrap="char", relief="flat",
                font="TkFixedFont",
                background=ttk.Style().lookup("TFrame", "background") or "#f0f0f0")
            aufruf_vorschau["text"].pack(fill="x")
            aufruf_vorschau["meldung"] = ttk.Label(aufruf, wraplength=880,
                                                   justify="left")
            aufruf_vorschau["meldung"].pack(anchor="w", pady=(4, 0))

        for nummer, block_name in enumerate(bloecke_nach_gruppe.get(gruppe, [])):
            tabelle = BlockTabelle(blatt, block_name,
                                   pruefung.get("bloecke", {}).get(block_name, []), fenster)
            tabelle.widget.grid(row=len(nach_gruppe[gruppe]) + 2 + nummer, column=0,
                                columnspan=3, sticky="ew", pady=(10, 0))
            block_tabellen.append(tabelle)

        karten.append((blatt, karten_felder))

    def zeige_typabhaengige(*_e):
        """
        Blendet die Felder ein, die nur zu einem bestimmten Installertyp
        gehoeren. Muss auf Aenderungen reagieren: wer den Typ hier erst
        auf 'generic' setzt, braucht das Feld fuer den
        Installationsbefehl sofort und nicht erst beim naechsten
        Analysieren.
        """
        aktuell = typ_variable["wert"].get().strip() if typ_variable["wert"] else ""
        for feld, widgets in typ_abhaengig:
            sichtbar = aktuell in feld["nur_bei_typ"]
            for widget in widgets:
                if sichtbar:
                    widget.grid()
                else:
                    widget.grid_remove()
        # Eine Karte, von der nichts uebrig ist, verschwindet mit. Das
        # betrifft die Karte Installeraufruf bei einem Typ, der keinen
        # Installer aufruft (files) - und jede Karte, die ein spaeter
        # ergaenztes Feld sonst leer hinterliesse. "hidden" statt forget():
        # es behaelt die Position, forget() haenge die Karte beim
        # Zurueckholen ans Ende.
        for blatt, karten_felder in karten:
            uebrig = any(
                (not feld.get("nur_bei_typ")) or aktuell in feld["nur_bei_typ"]
                for feld, _w in karten_felder) or not karten_felder
            buch.tab(blatt, state="normal" if uebrig else "hidden")

    if typ_variable["wert"] is not None:
        typ_variable["wert"].trace_add("write", zeige_typabhaengige)
    zeige_typabhaengige()

    # Steht schon ein Bild in der product.toml, gleich zeigen. Fehlt die
    # Datei, sagt die Unterschrift das - generate.py bricht in dem Fall
    # ab, und das soll man vorher sehen und nicht erst beim Bauen.
    if "product.icon" in eingaben:
        vorhanden = eingaben["product.icon"].get().strip()
        zeige_bild(os.path.join(produkt_dir, vorhanden) if vorhanden else "")

    def aktualisiere_vorschau():
        if aufruf_vorschau["text"] is None:
            return
        werte = {kennung: v.get() for kennung, v in eingaben.items()}
        zeile, meldung = review_mod.vorschau_aufruf(
            werte.get("source.type", "").strip(), pruefung.get("installer", ""),
            pruefung["produkt"], werte, pruefung.get("transform", ""),
            [a["name"] for a in inno["aufgaben"]])
        feld = aufruf_vorschau["text"]
        feld.configure(state="normal")
        feld.delete("1.0", "end")
        feld.insert("1.0", zeile or "-")
        feld.configure(state="disabled")
        aufruf_vorschau["meldung"].configure(
            text=meldung, foreground="#555" if zeile else "#b00000")

    for kennung in ("source.type", "install.command", "install.msiProperties",
                    "install.setupType", "install.addLocal", "install.tasks",
                    "install.args"):
        if kennung in eingaben:
            bei_aenderung(eingaben[kennung], aktualisiere_vorschau)
    aktualisiere_vorschau()

    # --- Abhaengigkeiten ----------------------------------------------
    abh = ttk.LabelFrame(rahmen, text="Setzt voraus", padding=8)
    abh.pack(fill="both", expand=True, pady=(10, 0))
    dep_liste = None

    if pruefung["dependency_einfach"]:
        ttk.Label(abh, foreground="#555", wraplength=880,
                  text="Produkte, die vorher installiert sein müssen. opsi sorgt "
                       "selbst für die Reihenfolge und holt Fehlendes nach. "
                       "Mehrfachauswahl mit Strg oder Umschalt; nichts ausgewählt "
                       "bedeutet: keine Abhängigkeit.").pack(anchor="w",
                                                             pady=(0, 6))
        kasten = ttk.Frame(abh)
        kasten.pack(fill="both", expand=True)
        dep_liste = tk.Listbox(kasten, selectmode="extended", height=5,
                               exportselection=False, activestyle="none")
        leiste = ttk.Scrollbar(kasten, orient="vertical",
                               command=dep_liste.yview)
        dep_liste.configure(yscrollcommand=leiste.set)
        dep_liste.pack(side="left", fill="both", expand=True)
        leiste.pack(side="right", fill="y")
        for zeile, name in enumerate(pruefung["dependency_auswahl"]):
            dep_liste.insert("end", name)
            if name in pruefung["dependency"]:
                dep_liste.selection_set(zeile)
        # Eine bereits eingetragene Abhaengigkeit auf ein Produkt, das es
        # hier nicht mehr gibt, darf nicht stillschweigend verschwinden.
        verwaist = [z for z in pruefung["dependency"]
                    if z not in pruefung["dependency_auswahl"]]
        if verwaist:
            ttk.Label(abh, foreground="#b00000", wraplength=880,
                      text="Eingetragen, aber nicht im Repository: "
                           + ", ".join(verwaist)
                           + ". Beim Übernehmen geht dieser Eintrag verloren.").pack(
                anchor="w", pady=(6, 0))
    else:
        # Abweichende Felder lassen sich mit einer blossen Produktliste
        # nicht abbilden, ohne beim Speichern etwas zu verlieren.
        # Also anzeigen, nicht anfassen.
        dep_liste = None
        for zeile, dep in enumerate(review_mod.lade_dependencies(
                pruefung["produkt"])):
            ttk.Label(abh, text="• " + (dep.get("requiredProduct") or "?")
                      + "   (" + ", ".join(
                          k + "=" + str(v) for k, v in sorted(dep.items())
                          if k != "requiredProduct") + ")").grid(
                row=zeile, column=0, columnspan=2, sticky="w")
        ttk.Label(abh, foreground="#b06000", wraplength=880,
                  text="Diese Abhängigkeiten weichen von der einfachen Form ab "
                       "und werden hier nicht verändert — bitte in product.toml "
                       "bearbeiten.").grid(
            row=99, column=0, columnspan=2, sticky="w", pady=(6, 0))

    # --- Die Befunde --------------------------------------------------
    befunde = ttk.LabelFrame(rahmen, text="Befunde", padding=8)
    befunde.pack(fill="both", expand=True, pady=(10, 10))
    text = tk.Text(befunde, height=8, wrap="word", relief="flat",
                   background=fenster.cget("background"))
    text.pack(fill="both", expand=True)
    text.tag_configure(review_mod.FEHLER, foreground="#b00000")
    text.tag_configure(review_mod.WARNUNG, foreground="#b06000")
    text.tag_configure(review_mod.HINWEIS, foreground="#333333")
    if pruefung["befunde"]:
        for befund in pruefung["befunde"]:
            text.insert("end", review_mod.STUFEN_TEXT[befund["stufe"]] + ": "
                        + befund["text"] + "\n\n", befund["stufe"])
    else:
        text.insert("end", "Nichts zu bemerken.", review_mod.HINWEIS)
    text.configure(state="disabled")

    # Das Schliesskreuz zaehlt als Abbruch - sonst haengt der
    # Arbeitsthread, der auf die Antwort wartet.
    fenster.protocol("WM_DELETE_WINDOW", abbrechen)
    # Ohne transient() liegt das Fenster nicht von selbst ueber dem Panel.
    fenster.lift()
    fenster.focus_force()
    fenster.grab_set()
    fenster.wait_window()
    return ergebnis["wert"]


# =====================================================================
# Oberflaeche
# =====================================================================

def run_gui():
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    messages = queue.Queue()
    root = tk.Tk()
    root.title(projekt_name())
    root.geometry("1280x800")
    root.minsize(1280, 800)

    state = {
        "worker": None,
        "runner": None,
        # Serverstand: opsi-Produkt-ID -> Eintrag aus depot-list.py.
        # Wird erst durch "Serverstand abrufen" gefuellt, damit das Panel
        # ohne Serververbindung uneingeschraenkt benutzbar bleibt.
        "server": {},
        # Was per Hochladen im Repository auf dem Server liegt - ebenfalls
        # erst nach "Serverstand abrufen" bekannt.
        "home": {},
        "server_abgefragt": False,
        "prefix": product_prefix(),
        # Sortierung der Produktliste: (Spalte, absteigend). "#0" ist die
        # Namensspalte des Baums.
        "sortierung": ("#0", False),
    }

    # --- Kopfbereich -------------------------------------------------
    top = ttk.Frame(root, padding=(10, 8))
    top.pack(fill="x")

    server_var = tk.StringVar(value="Server: -")
    mode_var = tk.StringVar(value="Transport: wird ermittelt ...")
    proxy_var = tk.StringVar(value="Proxy: wird ermittelt ...")

    ttk.Label(top, textvariable=server_var, font=("Segoe UI", 10, "bold")).grid(
        row=0, column=0, sticky="w")
    ttk.Label(top, textvariable=mode_var).grid(row=1, column=0, sticky="w")
    ttk.Label(top, textvariable=proxy_var).grid(row=2, column=0, sticky="w")
    top.columnconfigure(1, weight=1)

    buttons = ttk.Frame(top)
    buttons.grid(row=0, column=2, rowspan=3, sticky="e")

    # --- Oben die Produktliste, unten das Protokoll ------------------
    # Getrennt durch einen verschiebbaren Balken. Beim Vergroessern des
    # Fensters waechst die Produktliste (stretch="always"), das Protokoll
    # behaelt seine Hoehe - die Liste ist das, wovon man mehr sehen will.
    # tk.PanedWindow, weil ttk keines hat; die Hintergrundfarbe kommt aus
    # dem ttk-Thema, sonst stuende der Balken grau im Fenster.
    hintergrund = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
    teilung = tk.PanedWindow(root, orient="vertical", sashwidth=8, sashrelief="flat",
                             showhandle=False, background=hintergrund,
                             borderwidth=0)
    teilung.pack(fill="both", expand=True)
    oben = ttk.Frame(teilung)
    unten = ttk.Frame(teilung)
    teilung.add(oben, stretch="always", minsize=220)
    teilung.add(unten, stretch="never", minsize=120)

    # --- Produktliste ------------------------------------------------
    middle = ttk.Frame(oben, padding=(10, 0))
    middle.pack(fill="both", expand=True)

    # Drei Staende nebeneinander, in der Reihenfolge, in der eine Version
    # sie durchlaeuft: lokal, im Repository auf dem Server (Hochladen), im
    # Depot (Einspielen). Dazwischen je eine schmale Spalte mit einem
    # farbigen Zeichen, wie die beiden Nachbarn zueinander stehen.
    #
    # "Version dist/" steht daneben und vergleicht sich mit "Version
    # Server", nicht mit dem Depot: das Paket in dist/ entsteht wie das im
    # Depot aus dem Stand auf dem Server. Das Zeichen steht deshalb in der
    # Zelle selbst, vor der Version - eine Vergleichsspalte zwischen Depot
    # und dist/ laese sich als Vergleich dieser beiden.
    columns = ("type", "hersteller", "hersteller_lokal", "version",
               "lokal_server", "server", "server_depot",
               "depot", "server_dist", "dist", "installer", "probe")
    # Die schmalen Vergleichsspalten zeigen in der Ueberschrift einen
    # Doppelpfeil wie U+21D4 - siehe PFEIL_SVG. server_dist vergleicht dabei
    # Server gegen dist/, nicht Depot gegen dist/ - siehe V_SPALTEN.
    headings = {
        "type": "Typ", "hersteller": "Version Hersteller", "hersteller_lokal": "",
        "version": "Version lokal", "lokal_server": "",
        "server": "Version Server", "server_depot": "", "depot": "Version Depot",
        "server_dist": "",
        "dist": "Version dist/", "installer": "Installer", "probe": "probe.json",
    }
    widths = {"type": 85, "hersteller": 120, "hersteller_lokal": 34,
              "version": 120, "lokal_server": 34, "server": 120,
              "server_depot": 34, "depot": 120, "server_dist": 34, "dist": 120,
              "installer": 85,
              "probe": 85}

    state["pfeile"] = pfeil_bilder(root)
    if state["pfeile"] is not None:
        mittiges_ueberschriften_layout(ttk.Style())
    tree = ttk.Treeview(middle, columns=columns, selectmode="extended", height=9,
                        style=VERGLEICH_STIL if state["pfeile"] else "Treeview")
    tree.heading("#0", text="Produkt")
    tree.column("#0", width=180, anchor="w")
    for name in columns:
        tree.heading(name, text=headings[name])
        tree.column(name, width=widths[name], anchor="w")
    scroll = ttk.Scrollbar(middle, orient="vertical", command=tree.yview)
    gitter = Gitternetz(tree)
    tree.configure(yscrollcommand=lambda *a: (scroll.set(*a), gitter.planen()))
    tree.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    tree.tag_configure("stale", foreground="#b06000")
    tree.tag_configure("missing", foreground="#a00000")
    tree.tag_configure("nur_server", foreground="#606060")
    for _spalte in V_SPALTEN:
        tree.column(_spalte, anchor="center")
    for _spalte in V_SPALTEN:
        if state["pfeile"] is not None:
            tree.heading(_spalte, image=state["pfeile"][None])
        else:
            headings[_spalte] = PFEIL_ZEICHEN
            tree.heading(_spalte, text=PFEIL_ZEICHEN)
    for _tag, _farbe in (("v_gleich", "#1a7f37"), ("v_neuer", "#d97706"),
                         ("v_bauen", "#d97706"),
                         ("v_aelter", "#c62828"), ("v_fehlt", "#c62828")):
        tree.tag_configure(_tag, foreground=_farbe, font=("Segoe UI", 11, "bold"))

    def zelle_faerben(iid, spalte, tag):
        """
        Faerbt eine einzelne Zelle - das Zeichen in einer Vergleichsspalte.
        Einzelne Zellen kann erst Tk 9 gestalten ("tag cell", TIP 552); mit
        aelterem Tk bleibt das Zeichen ungefaerbt.
        """
        import tkinter
        try:
            tree.tk.call(tree, "tag", "cell", "add", tag, [(iid, spalte)])
        except tkinter.TclError:
            pass

    tree.bind("<<TreeviewSelect>>", lambda _e: aktualisiere_schaltflaechen())

    def waehle_alle_zeilen(_event=None):
        """Markiert alle sichtbaren Zeilen im Paketbaum (Strg+A)."""
        alle = tree.get_children("")
        if alle:
            tree.selection_set(alle)
        aktualisiere_schaltflaechen()
        return "break"

    tree.bind("<Control-a>", waehle_alle_zeilen)
    tree.bind("<Control-A>", waehle_alle_zeilen)

    def refresh_tree():
        selected = set(tree.selection())
        tree.delete(*tree.get_children())
        server = state.get("server") or {}
        home = state.get("home") or {}
        abgefragt = state.get("server_abgefragt", False)
        gesehen = set()
        try:
            dist_dir = dist_verzeichnis(ofwhttp.load_config())
        except Exception:  # noqa: BLE001 - ohne config.toml gilt dist/
            dist_dir = dist_verzeichnis()

        for product_id in list_products():
            info = product_status(product_id, dist_dir)
            opsi_id = state["prefix"] + product_id
            eintrag = server.get(opsi_id)
            hochgeladen = home.get(opsi_id)
            gesehen.add(opsi_id)

            # Produkt- und Paketversion, in derselben Form in allen
            # Versionsspalten. Ist die lokale Produktversion unbekannt,
            # bleibt es beim "-": ein "?-3" saehe nach mehr Wissen aus, als
            # da ist, und warum, sagt die Spalte probe.json.
            werte = dict(info)
            if info["version"] not in ("", "-"):
                werte["version"] = versionsanzeige(
                    info["version"],
                    "" if info["package"] == "-" else info["package"])

            if hochgeladen:
                werte["server"] = versionsanzeige(
                    hochgeladen.get("version"),
                    hochgeladen.get("package_version")) or "?"
            else:
                werte["server"] = "-" if abgefragt else ""
            if eintrag:
                # "?" heisst: im Depot vorhanden, die Version aber nicht
                # lesbar. Der Grund steht im Protokoll von "Serverstand
                # abrufen".
                werte["depot"] = versionsanzeige(
                    eintrag.get("version"), eintrag.get("package_version")) or "?"
            else:
                werte["depot"] = "-" if abgefragt else ""
            zellen = {}
            for spalte, links, rechts in (("server_depot", "server", "depot"),
                                          ("server_dist", "server", "dist")):
                werte[spalte], zellen[spalte] = vergleich(werte[links], werte[rechts])
            werte["lokal_server"], zellen["lokal_server"] = vergleich_lokal_server(
                werte["version"], werte["server"],
                hochgeladen.get("gebaut") if hochgeladen else None)
            werte["hersteller_lokal"], zellen["hersteller_lokal"] = (
                vergleich_hersteller(werte["hersteller"], werte["version"]))
            tag = zeilen_markierung(info)

            tree.insert("", "end", iid=product_id, text=product_id,
                        values=tuple(werte[name] for name in columns),
                        tags=(tag,) if tag else ())
            for spalte, zelltag in zellen.items():
                if zelltag:
                    zelle_faerben(product_id, spalte, zelltag)

        # Produkte, die es nur auf dem Server gibt - auf dem Depot oder im
        # Repository dort.
        for opsi_id in sorted((set(server) | set(home)) - gesehen):
            eintrag = server.get(opsi_id)
            hochgeladen = home.get(opsi_id)
            werte = {name: "" for name in columns}
            werte["type"] = "nur Server"
            werte["server"] = (versionsanzeige(
                hochgeladen.get("version"), hochgeladen.get("package_version"))
                or "?") if hochgeladen else "-"
            werte["depot"] = (versionsanzeige(
                eintrag.get("version"), eintrag.get("package_version"))
                or "?") if eintrag else "-"
            # Ohne lokales Produkt bleibt der Vergleich lokal/Server leer.
            werte["server_depot"], zelltag = vergleich(werte["server"], werte["depot"])
            tree.insert("", "end", iid=NUR_SERVER + opsi_id, text=opsi_id,
                        values=tuple(werte[name] for name in columns),
                        tags=("nur_server",))
            if zelltag:
                zelle_faerben(NUR_SERVER + opsi_id, "server_depot", zelltag)

        for iid in selected:
            if tree.exists(iid):
                tree.selection_add(iid)
        # Der Baum wird bei jeder Aktualisierung neu aufgebaut, deshalb
        # muss die gewaehlte Sortierung danach erneut angewandt werden.
        wende_sortierung_an()
        aktualisiere_schaltflaechen()

    # --- Sortieren per Klick auf die Spaltenueberschrift --------------

    def wende_sortierung_an():
        spalte, absteigend = state["sortierung"]
        zeilen = list(tree.get_children(""))

        def schluessel(iid):
            wert = tree.item(iid, "text") if spalte == "#0" else tree.set(iid, spalte)
            return sortier_schluessel(spalte, wert)

        zeilen.sort(key=schluessel, reverse=absteigend)
        for platz, iid in enumerate(zeilen):
            tree.move(iid, "", platz)

        # Die Richtung an der Ueberschrift zeigen - sonst raet man, wie
        # der naechste Klick wirkt.
        for name in ("#0",) + columns:
            if name in V_SPALTEN and state["pfeile"] is not None:
                richtung = None if name != spalte else ("ab" if absteigend else "auf")
                tree.heading(name, image=state["pfeile"][richtung])
                continue
            text = "Produkt" if name == "#0" else headings[name]
            if name == spalte:
                text += "  ▼" if absteigend else "  ▲"
            tree.heading(name, text=text)

    def sortiere(spalte):
        """Erneuter Klick auf dieselbe Spalte dreht die Richtung um."""
        aktuell, absteigend = state["sortierung"]
        state["sortierung"] = (spalte,
                               not absteigend if spalte == aktuell else False)
        wende_sortierung_an()

    tree.heading("#0", command=lambda: sortiere("#0"))
    for _name in columns:
        tree.heading(_name, command=lambda s=_name: sortiere(s))

    # --- Optionen ----------------------------------------------------
    options = ttk.LabelFrame(oben, text="Optionen", padding=(10, 6))
    options.pack(fill="x", padx=10, pady=(8, 4))

    bump_var = tk.BooleanVar(value=False)
    stop_var = tk.BooleanVar(value=False)
    prop_var = tk.StringVar(value="keep")

    bump_knopf = ttk.Checkbutton(options, text="Paketversion beim Hochladen erhöhen",
                                 variable=bump_var)
    bump_knopf.grid(row=0, column=0, sticky="w", padx=(0, 20))
    stop_knopf = ttk.Checkbutton(options, text="bei Fehler ganz abbrechen",
                                 variable=stop_var)
    stop_knopf.grid(row=0, column=1, sticky="w", padx=(0, 20))
    ttk.Label(options, text="Properties beim Einspielen:").grid(row=0, column=2, sticky="e")
    prop_auswahl = ttk.Combobox(options, textvariable=prop_var, width=10, state="readonly",
                                values=PROPERTIES_MODI)
    prop_auswahl.grid(row=0, column=3, sticky="w")

    # --- Aktionen ----------------------------------------------------
    # Zwei Gruppen, geordnet nach dem Ort: was auf diesem Rechner
    # passiert und was auf dem Server. Dadurch bleiben die
    # Beschriftungen kurz, ohne mehrdeutig zu werden.
    schritte = ttk.LabelFrame(oben, text="Einzelschritte", padding=(10, 6))
    schritte.pack(fill="x", padx=10, pady=(4, 4))

    actions = ttk.Frame(oben, padding=(10, 4))
    actions.pack(fill="x")

    progress = ttk.Progressbar(oben, mode="indeterminate")
    progress.pack(fill="x", padx=10, pady=(0, 4))

    # --- Protokoll ---------------------------------------------------
    log_frame = ttk.LabelFrame(unten, text="Protokoll", padding=(6, 4))
    log_frame.pack(fill="both", expand=True, padx=10, pady=(0, 8))
    log_box = ttk.Frame(log_frame)
    log_box.pack(fill="both", expand=True)

    log_y = ttk.Scrollbar(log_box, orient="vertical")
    log_x = ttk.Scrollbar(log_box, orient="horizontal")
    log_widget = tk.Text(log_box, wrap="none", height=16,
                         font=("Consolas", 9),
                         yscrollcommand=log_y.set,
                         xscrollcommand=log_x.set)
    log_y.configure(command=log_widget.yview)
    log_x.configure(command=log_widget.xview)

    log_y.pack(side="right", fill="y")
    log_x.pack(side="bottom", fill="x")
    log_widget.pack(side="left", fill="both", expand=True)

    umbruch_var = tk.BooleanVar(value=False)

    def setze_log_umbruch():
        if umbruch_var.get():
            log_widget.configure(wrap="word")
            if log_x.winfo_manager():
                log_x.pack_forget()
        else:
            log_widget.configure(wrap="none")
            if not log_x.winfo_manager():
                log_x.pack(side="bottom", fill="x")

    umbruch = ttk.Checkbutton(
        log_frame,
        text="Zeilen umbrechen",
        variable=umbruch_var,
        command=setze_log_umbruch,
    )
    umbruch.pack(anchor="e", pady=(4, 0))

    log_widget.tag_configure("warn", foreground="#b06000")
    log_widget.tag_configure("error", foreground="#a00000")
    log_widget.tag_configure("head", foreground="#00468c")

    status_var = tk.StringVar(value="Bereit.")
    ttk.Label(root, textvariable=status_var, relief="sunken",
              anchor="w", padding=(6, 2)).pack(fill="x", side="bottom")

    # Der Text, zu dem die Statuszeile zurueckkehrt, wenn die Maus eine
    # Schaltflaeche wieder verlaesst.
    state["ruhetext"] = "Bereit."

    # Hinweise stehen in der Statuszeile UND als kleines Fenster am
    # Mauszeiger - die Statuszeile ist einzeilig und schneidet lange
    # Erklaerungen ab.
    status_paar = (status_var.set, lambda: status_var.set(state["ruhetext"]))

    def mit_hinweis(widget, text):
        """
        Laengere Erklaerung, solange die Maus auf dem Bedienelement steht.
        Damit koennen die Beschriftungen kurz bleiben, ohne dass jemand
        raten muss, was ein Knopf tut.
        """
        Blasenhilfe(widget, text, status_paar)
        return widget

    mit_hinweis(umbruch,
                "Bricht lange Zeilen im Protokoll am Fensterrand um. Ohne Haken "
                "bleibt jede Meldung in einer Zeile und lässt sich waagerecht rollen.")
    UeberschriftHinweise(tree, {
        "#0": "Die Produkt-ID, so wie das Verzeichnis unter products/ heißt. Das "
              "Präfix aus framework.toml kommt erst beim Bauen dazu. Ein Klick auf "
              "eine Überschrift sortiert die Liste, ein zweiter kehrt die Reihenfolge um.",
        "type": "Der Installertyp aus product.toml, zum Beispiel msi, inno oder msu. "
                "„nur Server“ steht bei Produkten, die es nur auf dem Server gibt.",
        "hersteller": "Die Version, die beim Hersteller aktuell ist - zuletzt "
                      "abgefragt von „Versionen prüfen“. Die Spalte bleibt leer, "
                      "solange in product.toml keine [source] checkUrl steht.",
        "hersteller_lokal": "Vergleicht „Version Hersteller“ mit „Version lokal“. "
                            "⯈ heißt: Der Hersteller ist weiter, ein Update steht an. "
                            "✓ heißt: aktuell. Verglichen wird nur die Produktversion, "
                            "denn eine Paketversion kennt der Hersteller nicht.",
        "version": "Produkt- und Paketversion, mit der lokal gebaut würde. Die "
                   "Produktversion stammt aus der Analyse der Installerdatei oder "
                   "aus [source] version, die Paketversion aus [package] version.",
        "lokal_server": "Vergleicht „Version lokal“ mit „Version Server“. ✓ heißt "
                        "gleich und auf dem Server gebaut, \u26ed gleich, aber noch "
                        "nicht gebaut (Paket bauen steht aus), ⯈ lokal neuer "
                        "(Hochladen steht aus), ⯇ lokal älter und ✗ auf dem Server "
                        "nicht vorhanden.",
        "server": "Der Stand, der per Hochladen im Repository auf dem opsi-Server "
                  "liegt. Die Spalte füllt sich erst nach „Serverstand abrufen“.",
        "server_depot": "Vergleicht „Version Server“ mit „Version Depot“. ⯈ heißt: "
                        "hochgeladen, aber noch nicht gebaut und eingespielt.",
        "depot": "Der Stand, der auf dem Depot eingespielt ist - also das, was die "
                 "Clients bekommen. Die Spalte füllt sich erst nach „Serverstand abrufen“.",
        "server_dist": "Vergleicht „Version Server“ mit dem neuesten Paket in dist/, "
                       "nicht das Depot. ⯈ heißt: Paket bauen und Paket abholen stehen aus.",
        "dist": "Das neueste fertige Paket im lokalen Ordner dist/ bzw. im Ordner aus "
                "[local] dist_dir.",
        "installer": "Die Größe der Installerdatei unter files/. „fehlt“ heißt, dass "
                     "keine Datei da ist; so lässt sich das Produkt nicht bauen.",
        "probe": "Ob probe.json zur Installerdatei passt. „veraltet“ heißt, dass sich "
                 "die Datei seit dem letzten Analysieren geändert hat.",
    }, status_paar, zellen={
        "hersteller_lokal": {
            V_GLEICH[0]: "Das Paket ist auf dem Stand des Herstellers.",
            V_NEUER[0]: "Beim Hersteller gibt es eine neuere Version. „Von URL "
                        "laden“ und „Analysieren“ stehen an.",
            V_AELTER[0]: "Lokal liegt eine neuere Version als beim Hersteller - "
                         "etwa eine Vorabfassung oder eine zurückgezogene Version.",
            "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                 "nicht lesbar ist.",
        },
        "lokal_server": {
            V_GLEICH[0]: "Stimmt mit dem OPSI-Paket auf dem Server überein.",
            V_BAUEN[0]: "Dateien übertragen, aber „Paket bauen“ muss noch ausgeführt "
                        "werden.",
            V_FEHLT[0]: "Paket ist auf dem Server nicht vorhanden.",
            V_NEUER[0]: "Lokal liegt eine neuere Version als auf dem Server. "
                        "„Hochladen“ muss noch ausgeführt werden.",
            V_AELTER[0]: "Auf dem Server liegt eine neuere Version als lokal, etwa "
                         "von einem anderen Rechner hochgeladen.",
            "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                 "nicht lesbar ist.",
        },
        "server_depot": {
            V_GLEICH[0]: "Das Depot hat denselben Stand wie der Server.",
            V_FEHLT[0]: "Das Produkt ist auf dem Depot nicht eingespielt.",
            V_NEUER[0]: "Auf dem Server liegt eine neuere Version als auf dem Depot. "
                        "„Paket bauen“ und „Auf Depot einspielen“ stehen noch aus.",
            V_AELTER[0]: "Auf dem Depot ist eine neuere Version eingespielt, als auf "
                         "dem Server liegt.",
            "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                 "nicht lesbar ist.",
        },
        "server_dist": {
            V_GLEICH[0]: "Das neueste Paket in dist/ entspricht dem Stand auf dem Server.",
            V_FEHLT[0]: "In dist/ liegt kein Paket dieses Produkts.",
            V_NEUER[0]: "Auf dem Server liegt eine neuere Version als in dist/. "
                        "„Paket bauen“ und „Paket abholen“ stehen noch aus.",
            V_AELTER[0]: "In dist/ liegt eine neuere Version, als auf dem Server liegt.",
            "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                 "nicht lesbar ist.",
        },
    })

    def emit(line):
        messages.put(str(line))

    def loesch_anfrage(befunde):
        """Wie review_anfrage, nur fuer das Loeschfenster."""
        ereignis = threading.Event()
        kasten = {"wert": None}
        messages.put(("loeschen", befunde, ereignis, kasten))
        ereignis.wait()
        return kasten["wert"]

    def review_anfrage(pruefung):
        """
        Wird im Arbeitsthread aufgerufen und blockiert dort, bis der
        Benutzer das Fenster geschlossen hat. Das Fenster selbst baut
        drain() im Hauptthread - Tk ist nicht threadsicher.
        """
        ereignis = threading.Event()
        kasten = {"wert": None}
        messages.put(("review", pruefung, ereignis, kasten))
        ereignis.wait()
        return kasten["wert"]

    def drain():
        """
        Laeuft ausschliesslich im Tk-Hauptthread. Arbeitsthreads schieben
        nur Nachrichten in die Queue und fassen kein Widget an - Tk ist
        nicht threadsicher.
        """
        while True:
            try:
                line = messages.get_nowait()
            except queue.Empty:
                break
            if isinstance(line, tuple):
                if line[0] == "done":
                    busy(False, line[1])
                    refresh_tree()
                elif line[0] == "loeschen":
                    _kennung, befunde, ereignis, kasten = line
                    try:
                        kasten["wert"] = zeige_loeschen(root, befunde)
                    finally:
                        ereignis.set()
                elif line[0] == "review":
                    # Der Arbeitsthread wartet auf das Ereignis. Das
                    # Fenster darf nur hier entstehen, deshalb der Umweg
                    # ueber die Queue.
                    _kennung, pruefung, ereignis, kasten = line
                    try:
                        kasten["wert"] = zeige_review(root, pruefung)
                    finally:
                        ereignis.set()
                continue
            lowered = line.lower()
            tag = ""
            if lowered.startswith("fehler") or "FEHLER" in line or "Traceback" in line:
                tag = "error"
            elif lowered.startswith("warnung") or "WARNUNG" in line:
                tag = "warn"
            elif line.startswith("---") or line.startswith("#") or line.startswith("="):
                tag = "head"
            log_widget.insert("end", line + "\n", tag)
            log_widget.see("end")
        root.after(120, drain)

    def alle_schaltflaechen(container):
        """Alle Buttons unterhalb eines Containers, beliebig tief."""
        gefunden = []
        for child in container.winfo_children():
            if isinstance(child, ttk.Button):
                gefunden.append(child)
            gefunden.extend(alle_schaltflaechen(child))
        return gefunden

    def busy(flag, text=None):
        # Die Schritt-Schaltflaechen liegen in verschachtelten Rahmen,
        # deshalb rekursiv suchen. Separatoren und Beschriftungen kennen
        # kein -state und werden ausgelassen.
        for knopf in (alle_schaltflaechen(schritte)
                      + alle_schaltflaechen(actions)
                      + alle_schaltflaechen(buttons)):
            if knopf is cancel_button:
                continue
            knopf.configure(state="disabled" if flag else "normal")
        for menue, eintrag in state.get("menue_eintraege", []):
            menue.entryconfigure(eintrag, state="disabled" if flag else "normal")
        cancel_button.configure(state="normal" if flag else "disabled")
        if flag:
            progress.start(12)
        else:
            progress.stop()
        if text:
            state["ruhetext"] = text
            status_var.set(text)

    def selected_products():
        """Nur die lokal vorhandenen Produkte der Auswahl."""
        return [iid for iid in tree.selection() if not iid.startswith(NUR_SERVER)]

    def selection_nur_server():
        """True, wenn ausgewaehlt wurde, aber ausschliesslich Server-Zeilen."""
        auswahl = tree.selection()
        return bool(auswahl) and all(iid.startswith(NUR_SERVER) for iid in auswahl)

    def aktualisiere_schaltflaechen(*_event):
        """
        Graut die Schritte aus, die ein lokales Produktverzeichnis
        brauchen, sobald ausschliesslich Server-Zeilen ausgewaehlt sind.
        Bei gemischter Auswahl bleiben sie bedienbar - die Server-Zeilen
        werden dann uebersprungen, statt die anderen Produkte zu blockieren.
        """
        if state["worker"] and state["worker"].is_alive():
            return
        sperren = selection_nur_server()
        for step in BRAUCHT_LOKAL:
            knopf = state["step_buttons"].get(step)
            if knopf is not None:
                knopf.configure(state="disabled" if sperren else "normal")
        for knopf in state.get("ablauf_buttons", []):
            knopf.configure(state="disabled" if sperren else "normal")

    def start(steps, need_selection=True, produkte=None, nachher=None):
        """
        produkte: ausdrueckliche Liste statt der Auswahl im Baum - fuer
        Aktionen, die ohne Auswahl sinnvoll ueber alles laufen.
        nachher: laeuft im Arbeitsfaden nach dem Durchgang, fuer eine
        abschliessende Zeile im Protokoll.
        """
        if state["worker"] and state["worker"].is_alive():
            messagebox.showinfo("Läuft bereits",
                                "Es läuft noch eine Aktion. Bitte abwarten "
                                "oder abbrechen.")
            return
        products = list(produkte) if produkte is not None else selected_products()
        if need_selection and not products:
            if selection_nur_server():
                # Ausgewaehlt wurde etwas, nur eben ausschliesslich
                # Produkte ohne lokales Verzeichnis. "Keine Auswahl"
                # waere hier schlicht falsch.
                messagebox.showinfo(
                    "Nur auf dem Server vorhanden",
                    "Die Auswahl enthält ausschließlich Produkte, die es auf "
                    "dem Depot gibt, aber nicht in diesem Repository.\n\n"
                    "Für sie fehlen die Quellen - product.toml, Installerdatei "
                    "und probe.json. Dieser Schritt kann darauf nicht arbeiten.")
            else:
                messagebox.showinfo("Keine Auswahl",
                                    "Bitte oben mindestens ein Produkt auswählen.\n"
                                    "Mehrfachauswahl mit Strg oder Umschalt.")
            return

        runner = Runner(log=emit, bump=bump_var.get(),
                        properties=prop_var.get(), stop_on_error=stop_var.get(),
                        review_hook=review_anfrage)
        state["runner"] = runner
        busy(True, "Läuft: " + ", ".join(display_step_label(s) for s in steps))

        def work():
            try:
                ok, _failed = runner.run(products, list(steps))
                # Im selben Arbeitsfaden und vor "done": das anschliessende
                # Auffrischen der Liste zeigt dann schon den neuen Stand.
                if serverabgleich_noetig(steps, ok) and not runner.stop_flag.is_set():
                    hole_serverstand("nach " + ", ".join(
                        display_step_label(s) for s in steps
                        if s in SCHRITTE_MIT_SERVERWIRKUNG))
                if nachher is not None and not runner.stop_flag.is_set():
                    nachher(products)
            except Exception:  # noqa: BLE001 - nie stumm scheitern
                emit("FEHLER: unerwarteter Abbruch")
                for line in traceback.format_exc().splitlines():
                    emit("  " + line)
            finally:
                messages.put(("done", "Bereit."))

        state["worker"] = threading.Thread(target=work, daemon=True)
        state["worker"].start()

    def do_cancel():
        runner = state.get("runner")
        if runner:
            runner.stop_flag.set()
        killed = transport.cancel_current()
        emit("")
        emit("WARNUNG: Abbruch angefordert" +
             (" - der laufende Unterprozess wurde beendet." if killed else
              " - er wird nach dem aktuellen Schritt wirksam."))
        status_var.set("Abbruch angefordert ...")

    def do_test():
        def work():
            emit("")
            emit("--- Verbindungstest")
            try:
                server = Runner(log=emit).server()
                emit("[1/2] SSH nach " + server.target)
                server.test(log=emit)
                emit("      SSH: in Ordnung")
            except Exception as exc:  # noqa: BLE001
                emit("      SSH FEHLER: " + str(exc))
            try:
                proxy = ofwhttp.resolve_proxy(ofwhttp.load_config())
                emit("[2/2] Internetzugang ueber: " + str(proxy))
                ofwhttp.resolve_final_url("https://www.7-zip.org/",
                                          ofwhttp.load_config())
                emit("      Internet: in Ordnung")
            except Exception as exc:  # noqa: BLE001
                emit("      Internet FEHLER: " + str(exc))
            messages.put(("done", "Bereit."))

        busy(True, "Verbindungstest läuft ...")
        threading.Thread(target=work, daemon=True).start()

    def do_neues_paket():
        """
        Legt ein neues Produkt an: Name eingeben, Quelle waehlen, fertig.
        Die Installerdatei wird heruntergeladen oder kopiert, analysiert
        und daraus eine product.toml erzeugt, die so weit vorbefuellt
        ist, wie es sich aus der Datei verantworten laesst.
        """
        dialog = tk.Toplevel(root)
        dialog.title("Neues Paket anlegen")
        dialog.transient(root)
        dialog.resizable(False, False)
        rahmen = ttk.Frame(dialog, padding=(14, 12))
        rahmen.pack(fill="both", expand=True)

        ttk.Label(rahmen, text="Produkt-ID:").grid(row=0, column=0, sticky="w", pady=4)
        id_var = tk.StringVar()
        eingabe = ttk.Entry(rahmen, textvariable=id_var, width=44)
        eingabe.grid(row=0, column=1, columnspan=2, sticky="we", pady=4)
        mit_hinweis(eingabe, "Der Name des neuen Produkts. Unter diesem Namen entsteht "
                             "das Verzeichnis products/<id>/.")
        ttk.Label(rahmen, foreground="#555555",
                  text="Kleinbuchstaben, Ziffern, Bindestrich. Wird auch der "
                       "Verzeichnisname.\nDas Präfix aus framework.toml kommt "
                       "beim Bauen von selbst dazu.").grid(
            row=1, column=1, columnspan=2, sticky="w")

        quelle_var = tk.StringVar(value="url")
        ttk.Separator(rahmen, orient="horizontal").grid(
            row=2, column=0, columnspan=3, sticky="we", pady=(12, 8))

        mit_hinweis(ttk.Radiobutton(rahmen, text="Von dieser Adresse laden:",
                                    variable=quelle_var, value="url"),
                    "Lädt die Installerdatei aus dem Internet herunter. Die Adresse "
                    "wird als [source] url gespeichert, damit „Von URL laden“ sie "
                    "später wiederverwenden kann.").grid(
            row=3, column=0, columnspan=3, sticky="w")
        url_var = tk.StringVar()
        ttk.Entry(rahmen, textvariable=url_var, width=64).grid(
            row=4, column=0, columnspan=3, sticky="we", padx=(20, 0), pady=(2, 8))

        mit_hinweis(ttk.Radiobutton(rahmen, text="Diese Datei verwenden:",
                                    variable=quelle_var, value="file"),
                    "Übernimmt eine Installerdatei, die schon auf diesem Rechner "
                    "liegt. Sie wird in das Produktverzeichnis kopiert.").grid(
            row=5, column=0, columnspan=3, sticky="w")
        datei_var = tk.StringVar()
        ttk.Entry(rahmen, textvariable=datei_var, width=52).grid(
            row=6, column=0, columnspan=2, sticky="we", padx=(20, 0), pady=(2, 8))

        def waehlen():
            pfad = filedialog.askopenfilename(
                title="Installerdatei wählen",
                filetypes=[("Installer", "*.msi *.exe"), ("Alle Dateien", "*.*")])
            if pfad:
                datei_var.set(pfad)
                quelle_var.set("file")

        mit_hinweis(ttk.Button(rahmen, text="Durchsuchen ...", command=waehlen),
                    "Öffnet die Dateiauswahl für eine MSI- oder EXE-Datei.").grid(
            row=6, column=2, sticky="e", pady=(2, 8))

        ttk.Label(rahmen, foreground="#555555", justify="left",
                  text="Aus einer MSI lassen sich Name, Version, ProductCode, "
                       "Features und der\nDisplayName ableiten. Bei einer EXE "
                       "bleibt der DisplayName offen — er ist\ndort nicht "
                       "ermittelbar und wird als TODO vermerkt.").grid(
            row=7, column=0, columnspan=3, sticky="w", pady=(4, 10))

        knopfleiste = ttk.Frame(rahmen)
        knopfleiste.grid(row=8, column=0, columnspan=3, sticky="e")

        def anlegen():
            produkt = id_var.get().strip().lower()
            art = quelle_var.get()
            wert = (url_var.get() if art == "url" else datei_var.get()).strip()
            if not produkt:
                messagebox.showinfo("Kein Name",
                                    "Bitte eine Produkt-ID eingeben.", parent=dialog)
                return
            if not wert:
                messagebox.showinfo(
                    "Keine Quelle",
                    "Bitte eine Adresse eingeben oder eine Datei auswählen.",
                    parent=dialog)
                return
            dialog.destroy()

            def work():
                emit("")
                emit("--- Neues Paket anlegen: " + produkt)
                try:
                    pfad = newproduct_mod.create(
                        produkt, art, wert, cfg=ofwhttp.load_config(), log=emit)
                    emit("Angelegt: " + pfad)
                    offen = newproduct_mod.offene_punkte(pfad)
                    if offen:
                        emit("")
                        emit("Noch auszufuellen in product.toml:")
                        for zeile in offen:
                            emit("  " + zeile)
                    # Wenn newproduct.py die Datei schon analysiert hat,
                    # gleich zur Bestaetigung vorlegen - das ist der
                    # Moment, in dem die Angaben zur Hand sind.
                    daten = review_mod.lade_probe(produkt)
                    if daten:
                        emit("")
                        pruefung = review_mod.sammle(produkt, daten,
                                                     neu_angelegt=True)
                        review_mod.protokolliere(pruefung, emit)
                        geaendert = review_anfrage(pruefung)
                        for zeile in (geaendert or {}).pop(BILD_MELDUNGEN, []):
                            emit(zeile)
                        if geaendert:
                            emit("in product.toml uebernommen:")
                            review_mod.schreibe_aenderungen(produkt, geaendert, emit)
                except Exception as exc:  # noqa: BLE001
                    emit("FEHLER: " + str(exc))
                messages.put(("done", "Bereit."))

            busy(True, "Neues Paket wird angelegt ...")
            threading.Thread(target=work, daemon=True).start()

        mit_hinweis(ttk.Button(knopfleiste, text="Anlegen", command=anlegen),
                    "Legt das Produkt an, analysiert die Datei und öffnet danach das "
                    "Bestätigungsfenster mit den ermittelten Angaben.").pack(
            side="right", padx=3)
        mit_hinweis(ttk.Button(knopfleiste, text="Abbrechen", command=dialog.destroy),
                    "Schließt das Fenster, ohne etwas anzulegen.").pack(
            side="right", padx=3)

        eingabe.focus_set()
        dialog.bind("<Return>", lambda _e: anlegen())
        dialog.bind("<Escape>", lambda _e: dialog.destroy())

    def do_windows_update():
        """
        Verwaltet MSU-Update-Dateien in einem Produkt.

        Die Dateiliste im Fenster beschreibt den ZIELZUSTAND von
        products/<id>/files/, nicht nur Zugaenge. Das ist wichtiger, als
        es klingt: eine uebriggebliebene .msu vom Vormonat wuerde DISM
        als Checkpoint-Kandidaten heranziehen. Wer eine Zeile entfernt,
        entfernt die Datei.
        """
        dialog = tk.Toplevel(root)
        dialog.title("MSU-Update verwalten")
        dialog.transient(root)
        dialog.geometry("760x620")
        rahmen = ttk.Frame(dialog, padding=(14, 12))
        rahmen.pack(fill="both", expand=True)
        rahmen.columnconfigure(1, weight=1)

        try:
            manifest = msuimport_mod.manifest_index(
                msuimport_mod.manifest_pfad())
        except Exception as exc:  # noqa: BLE001 - ohne Manifest geht es auch
            manifest = {}
            emit("Hinweis: manifest.json nicht lesbar (" + str(exc)
                 + "). Die Felder muessen von Hand gefuellt werden.")

        # --- Arbeitsweise --------------------------------------------
        vorhandene = [p for p in list_products()
                      if lade_source_typ(p) == "msu"]
        modus_var = tk.StringVar(value="bearbeiten" if vorhandene else "neu")
        vorlage_var = tk.StringVar(value=(vorhandene[0] if vorhandene else ""))
        produkt_var = tk.StringVar()
        ttk.Label(rahmen, text="Arbeitsweise:").grid(
            row=0, column=0, sticky="w", pady=4)
        modus_rahmen = ttk.Frame(rahmen)
        modus_rahmen.grid(row=0, column=1, sticky="w", pady=4)
        mit_hinweis(ttk.Radiobutton(modus_rahmen, text="Bearbeiten", value="bearbeiten",
                                    variable=modus_var),
                    "Aktualisiert das als Vorlage gewählte Produkt, zum Beispiel mit "
                    "dem Update des neuen Monats.").pack(side="left")
        mit_hinweis(ttk.Radiobutton(modus_rahmen, text="Kopieren", value="kopieren",
                                    variable=modus_var),
                    "Legt ein neues Produkt an und übernimmt dafür die Angaben der "
                    "Vorlage. Die Vorlage selbst bleibt unverändert.").pack(
            side="left", padx=(12, 0))
        mit_hinweis(ttk.Radiobutton(modus_rahmen, text="Neu anlegen", value="neu",
                                    variable=modus_var),
                    "Legt ein neues Produkt ohne Vorlage an. Alle Angaben werden aus "
                    "den Dateien ermittelt oder von Hand eingetragen.").pack(
            side="left", padx=(12, 0))
        ttk.Label(rahmen, text="Vorlage:").grid(row=1, column=0, sticky="w", pady=4)
        vorlage_box = ttk.Combobox(rahmen, textvariable=vorlage_var,
                                   values=vorhandene, width=42, state="readonly")
        vorlage_box.grid(row=1, column=1, sticky="we", pady=4)
        mit_hinweis(vorlage_box, "Das vorhandene MSU-Produkt, das bearbeitet oder "
                                 "kopiert wird.")
        ttk.Label(rahmen, text="Produkt-ID:").grid(row=2, column=0, sticky="w", pady=4)
        produkt_eingabe = ttk.Entry(rahmen, textvariable=produkt_var, width=42)
        produkt_eingabe.grid(row=2, column=1, sticky="we", pady=4)
        mit_hinweis(produkt_eingabe, "Die Produkt-ID des Ergebnisses. Beim Bearbeiten "
                                     "ist es die der Vorlage.")
        ttk.Label(rahmen, foreground="#555555",
                  text="Bearbeiten aktualisiert das gewaehlte Produkt. Kopieren "
                       "uebernimmt es als Vorlage; Neu anlegen beginnt leer.").grid(
                           row=3, column=1, sticky="w")

        # --- Dateien --------------------------------------------------
        ttk.Separator(rahmen, orient="horizontal").grid(
            row=4, column=0, columnspan=2, sticky="we", pady=(12, 8))
        ttk.Label(rahmen, text="Dateien in diesem Paket:").grid(
            row=5, column=0, columnspan=2, sticky="w")
        ttk.Label(rahmen, foreground="#555555",
                  text="Genau eine Datei ist das Ziel. Weitere gelten als "
                       "Checkpoint-Updates; DISM sucht sich daraus aus, was "
                       "der Client noch braucht.").grid(
            row=6, column=0, columnspan=2, sticky="w", pady=(0, 4))

        liste = ttk.Treeview(rahmen, columns=("ziel", "groesse", "herkunft"),
                             selectmode="browse", height=6)
        liste.heading("#0", text="Datei")
        liste.heading("ziel", text="Ziel")
        liste.heading("groesse", text="Größe")
        liste.heading("herkunft", text="Herkunft")
        liste.column("#0", width=290, anchor="w")
        liste.column("ziel", width=45, anchor="center")
        liste.column("groesse", width=90, anchor="e")
        liste.column("herkunft", width=190, anchor="w")
        liste.grid(row=7, column=0, columnspan=2, sticky="nsew")
        rahmen.rowconfigure(7, weight=1)

        # name -> {"quelle", "sha256"}; "ziel" steht separat, weil es
        # immer genau einen gibt.
        dateien = {}
        ziel_name = {"wert": ""}

        def zeichne_liste():
            for iid in liste.get_children():
                liste.delete(iid)
            for name in sorted(dateien):
                eintrag = dateien[name]
                quelle = eintrag["quelle"]
                try:
                    groesse = os.path.getsize(quelle) if quelle else 0
                except OSError:
                    groesse = 0
                liste.insert(
                    "", "end", iid=name, text=name,
                    values=("X" if name == ziel_name["wert"] else "",
                            "{0:.2f} GB".format(groesse / 1073741824.0)
                            if groesse else "-",
                            eintrag["herkunft"]))
            pruefe_eingaben()

        def aufnehmen(pfade):
            neu_dazu = []
            for pfad in pfade:
                name = os.path.basename(pfad)
                # Begleitdatei neben der .msu schlaegt das zentrale
                # Manifest - sie beschreibt genau diese Datei.
                info = msuimport_mod.wissen_ueber(pfad, manifest)
                dateien[name] = {
                    "quelle": pfad,
                    "sha256": info.get("sha256", ""),
                    "groesse": info.get("groesse"),
                    "signatur": info.get("signatur", ""),
                    "herkunft": info.get("herkunft") or "von Hand gewählt",
                }
                signatur = str(info.get("signatur", ""))
                if signatur and "valid" not in signatur.lower():
                    emit("WARNUNG: " + name + " - die Begleitdatei nennt als "
                         "Signaturstatus \"" + signatur + "\". Auf einem "
                         "Rechner ohne Internet heisst das meist nur, dass die "
                         "Sperrliste nicht abgefragt werden konnte. Wenn Sie "
                         "sicher sein wollen, pruefen Sie die Datei einmal auf "
                         "einem angebundenen Rechner.")
                dateien[name]["build"] = info.get("build", "")
                neu_dazu.append(name)
            if neu_dazu:
                # Eine gerade hinzugefuegte Datei ist das, was ausgerollt
                # werden soll - auch dann, wenn im Produkt schon eine
                # aeltere als Ziel stand. Sonst beschrieben Version und
                # Buildnummer das neue Update, das Ziel zeigte aber noch
                # auf das alte.
                #
                # Unter mehreren neuen gewinnt die hoechste Buildnummer;
                # ist keine bekannt, die groesste Datei. Checkpoints sind
                # aelter und kleiner als ihr Ziel.
                ziel_name["wert"] = max(neu_dazu, key=rang_als_ziel)
            uebernehme_vorschlag()
            zeichne_liste()

        def rang_als_ziel(name):
            eintrag = dateien[name]
            teile = [int(t) for t in re.findall(r"\d+", eintrag.get("build", ""))]
            try:
                groesse = os.path.getsize(eintrag["quelle"]) if eintrag["quelle"] else 0
            except OSError:
                groesse = 0
            return (teile, groesse)

        def hinzufuegen():
            pfade = filedialog.askopenfilenames(
                parent=dialog, title="MSU-Update-Dateien wählen",
                filetypes=[("MSU-Update", "*.msu"), ("Alle Dateien", "*.*")])
            if pfade:
                aufnehmen(list(pfade))

        def entfernen():
            auswahl = liste.selection()
            if not auswahl:
                return
            name = auswahl[0]
            dateien.pop(name, None)
            if ziel_name["wert"] == name:
                ziel_name["wert"] = ""
            zeichne_liste()

        def als_ziel():
            auswahl = liste.selection()
            if auswahl:
                ziel_name["wert"] = auswahl[0]
                uebernehme_vorschlag()
                zeichne_liste()

        dateiknoepfe = ttk.Frame(rahmen)
        dateiknoepfe.grid(row=8, column=0, columnspan=2, sticky="w", pady=(4, 0))
        mit_hinweis(ttk.Button(dateiknoepfe, text="Hinzufügen ...", command=hinzufuegen),
                    "Nimmt weitere MSU-Dateien in das Paket auf. Kopiert wird erst "
                    "beim Übernehmen.").pack(side="left", padx=(0, 4))
        mit_hinweis(ttk.Button(dateiknoepfe, text="Als Ziel markieren", command=als_ziel),
                    "Macht die markierte Datei zum eigentlichen Update des Produkts. "
                    "Alle anderen Dateien gelten als Checkpoint-Updates.").pack(
            side="left", padx=4)
        mit_hinweis(ttk.Button(dateiknoepfe, text="Entfernen", command=entfernen),
                    "Nimmt die markierte Datei aus dem Paket. Beim Übernehmen wird "
                    "sie auch aus dem Produktverzeichnis gelöscht, damit DISM sie "
                    "nicht mehr heranzieht.").pack(side="left", padx=4)

        # --- Angaben ---------------------------------------------------
        ttk.Separator(rahmen, orient="horizontal").grid(
            row=9, column=0, columnspan=2, sticky="we", pady=(12, 8))

        angaben = ttk.Frame(rahmen)
        angaben.grid(row=10, column=0, columnspan=2, sticky="we")
        angaben.columnconfigure(1, weight=1)

        version_var = tk.StringVar()
        build_var = tk.StringVar()
        kb_var = tk.StringVar()
        name_var = tk.StringVar()

        ttk.Label(angaben, text="Version (Erscheinungsdatum):").grid(
            row=0, column=0, sticky="w", pady=3)
        ttk.Entry(angaben, textvariable=version_var, width=20).grid(
            row=0, column=1, sticky="w", pady=3)
        ttk.Label(angaben, foreground="#555555",
                  text="JJJJ.MM.TT, z. B. 2026.06.09").grid(
            row=0, column=2, sticky="w", padx=(8, 0))

        # Zwei Wege, dasselbe zu erkennen, und ein Produkt braucht genau
        # einen davon. Nur ein Kumulativupdate hinterlaesst eine neue
        # Windows-Buildnummer; ein .NET-Rollup oder ein
        # Servicing-Stack-Update aendert sie nicht. Fuer die wird
        # gefragt, ob DISM das Paket als installiert fuehrt.
        ttk.Label(angaben, text="Ziel-Buildnummer:").grid(
            row=1, column=0, sticky="w", pady=3)
        ttk.Entry(angaben, textvariable=build_var, width=20).grid(
            row=1, column=1, sticky="w", pady=3)
        ttk.Label(angaben, foreground="#555555",
                  text="nur beim Kumulativupdate, z. B. 26200.9168 - steht "
                       "im Titel in Klammern").grid(
            row=1, column=2, sticky="w", padx=(8, 0))

        ttk.Label(angaben, text="oder KB-Nummer:").grid(
            row=2, column=0, sticky="w", pady=3)
        ttk.Entry(angaben, textvariable=kb_var, width=20).grid(
            row=2, column=1, sticky="w", pady=3)
        ttk.Label(angaben, foreground="#555555",
                  text=".NET-Rollup, Servicing Stack, Defender-Plattform - "
                       "sie aendern den Windows-Build nicht").grid(
            row=2, column=2, sticky="w", padx=(8, 0))

        ttk.Label(angaben, text="Anzeigename:").grid(
            row=3, column=0, sticky="w", pady=3)
        ttk.Entry(angaben, textvariable=name_var, width=44).grid(
            row=3, column=1, columnspan=2, sticky="we", pady=3)

        befund_var = tk.StringVar()
        befund = ttk.Label(rahmen, textvariable=befund_var, foreground="#8a1f1f",
                           wraplength=700, justify="left")
        befund.grid(row=11, column=0, columnspan=2, sticky="w", pady=(8, 0))

        # Woher der Wert im Feld gerade stammt. Gebraucht wird das fuer
        # genau eine Unterscheidung: eine Vorbelegung darf von einer
        # neu hinzugefuegten Datei ueberschrieben werden - schliesslich
        # bringt ein neues Update eine neue Version und Buildnummer mit -,
        # eine Eingabe von Hand dagegen nie.
        feld_quelle = {"version": "", "build": "", "kb": "", "name": ""}
        stille_setzung = {"aktiv": False}
        nebenwerte = {"beschreibung": ""}

        def setze(var, feld, wert, quelle):
            stille_setzung["aktiv"] = True
            try:
                var.set(wert)
                feld_quelle[feld] = quelle
            finally:
                stille_setzung["aktiv"] = False

        def darf_ueberschreiben(feld):
            return feld_quelle.get(feld) in ("", "produkt")

        def uebernehme_vorschlag():
            """
            Aus den Begleitdateien ausfuellen. Leere Felder immer, aus dem
            Produkt vorbelegte auch - nur von Hand Eingetipptes bleibt.
            """
            pfade = [e["quelle"] for e in dateien.values() if e["quelle"]]
            vorgabe = msuimport_mod.vorschlag(pfade, manifest)
            kb_vorschlag = ""
            for pfad in pfade:
                info = msuimport_mod.wissen_ueber(pfad, manifest)
                if not nebenwerte["beschreibung"] and info.get("beschreibung"):
                    nebenwerte["beschreibung"] = info["beschreibung"]
                if not kb_vorschlag and info.get("kb"):
                    kb_vorschlag = info["kb"]
            for feld, var, wert in (
                    ("version", version_var, vorgabe["version"]),
                    ("build", build_var, vorgabe["build"]),
                    ("kb", kb_var, kb_vorschlag),
                    ("name", name_var, vorgabe["name"])):
                if not wert:
                    continue
                if not var.get().strip() or darf_ueberschreiben(feld):
                    setze(var, feld, wert, vorgabe["quellen"].get(feld, "datei"))
            if not produkt_var.get().strip() and vorgabe["produkt_id"]:
                produkt_var.set(vorgabe["produkt_id"])

        def aktuelle_werte():
            # beschreibung hat kein Eingabefeld - sie wird nicht
            # bearbeitet, sondern nur weitergereicht. Ohne sie bliebe in
            # der version.json des Produkts ein Feld leer, das die Quelle
            # sehr wohl kennt.
            return {
                "produkt_id": produkt_var.get().strip().lower(),
                "version": version_var.get().strip(),
                "build": build_var.get().strip(),
                "kb": kb_var.get().strip().upper(),
                "name": name_var.get().strip(),
                "beschreibung": nebenwerte["beschreibung"],
            }

        def pruefe_eingaben(*_e):
            pfade = [e["quelle"] or n for n, e in dateien.items()]
            fehler = msuimport_mod.pruefe(
                aktuelle_werte(), pfade, ziel_name["wert"],
                dateien.get(ziel_name["wert"], {}).get("build", ""))
            befund_var.set("\n".join("• " + f for f in fehler))
            uebernehmen_knopf.configure(
                state="disabled" if fehler else "normal")

        def bei_eingabe(feld):
            if not stille_setzung["aktiv"] and feld:
                feld_quelle[feld] = "benutzer"
            pruefe_eingaben()

        for feld, var in (("version", version_var), ("build", build_var),
                          ("kb", kb_var), ("name", name_var),
                          ("", produkt_var)):
            var.trace_add("write",
                          lambda *_a, _f=feld: bei_eingabe(_f))

        # --- Knopfleiste ----------------------------------------------
        knopfleiste = ttk.Frame(rahmen)
        knopfleiste.grid(row=12, column=0, columnspan=2, sticky="e", pady=(10, 0))

        def uebernehmen():
            werte = aktuelle_werte()
            eintraege = [{"quelle": e["quelle"], "name": n,
                          "ziel": n == ziel_name["wert"],
                          "sha256": e["sha256"], "groesse": e.get("groesse"),
                          "signatur": e.get("signatur", "")}
                         for n, e in sorted(dateien.items())]
            produkt = werte["produkt_id"]
            dialog.destroy()

            def work():
                emit("")
                emit("--- MSU-Update verwalten: " + produkt)
                try:
                    msuimport_mod.uebernehmen(produkt, eintraege, werte, emit)
                    daten = probe_mod.probe_product(produkt)[0]
                    emit("Analysiert: " + str(daten.get("installer", "")))
                except Exception as exc:  # noqa: BLE001
                    emit("FEHLER: " + str(exc))
                # "done" laesst die Produktliste ohnehin neu einlesen.
                messages.put(("done", "Bereit."))

            busy(True, "MSU-Update wird verwaltet ...")
            threading.Thread(target=work, daemon=True).start()

        uebernehmen_knopf = ttk.Button(knopfleiste, text="Übernehmen",
                                       command=uebernehmen, state="disabled")
        uebernehmen_knopf.pack(side="right", padx=3)
        mit_hinweis(uebernehmen_knopf,
                    "Schreibt Dateien und Angaben in das Produkt und analysiert es "
                    "neu. Die Schaltfläche wird erst aktiv, wenn alle nötigen "
                    "Angaben vorhanden sind.")
        mit_hinweis(ttk.Button(knopfleiste, text="Abbrechen", command=dialog.destroy),
                    "Schließt das Fenster, ohne etwas zu verändern.").pack(
            side="right", padx=3)

        # Vorhandene Dateien der gewaehlten Vorlage als Ausgangszustand.
        def lade_vorhandene():
            """
            Ausgangszustand beim Wechsel des Produkts: seine Dateien und
            das, was es ueber sich weiss.

            Das Vorbelegen ist keine Bequemlichkeit. Ohne es steht beim
            Oeffnen eines vorhandenen Produkts "Es fehlt die Version"
            und "Es fehlt die Ziel-Buildnummer" - obwohl beides in der
            product.toml des Produkts steht.
            """
            produkt = vorlage_var.get().strip().lower()
            produkt_dir = os.path.join(ROOT, "products", produkt)
            files_dir = os.path.join(produkt_dir, "files")
            dateien.clear()
            ziel_name["wert"] = ""
            bekannt = (msuimport_mod.bekanntes_produkt(produkt)
                       if produkt else {"dateien": {}})

            if produkt and os.path.isdir(files_dir):
                for name in sorted(os.listdir(files_dir)):
                    if not name.lower().endswith(".msu"):
                        continue
                    # Pruefsumme und Groesse aus der version.json des
                    # Produkts, damit sie beim Neuschreiben nicht
                    # verlorengehen. Kopiert wird nichts - die Datei
                    # liegt ja schon am Platz.
                    gemerkt = bekannt["dateien"].get(name.lower(), {})
                    dateien[name] = {
                        "quelle": os.path.join(files_dir, name),
                        "sha256": gemerkt.get("sha256", ""),
                        # Die gemerkte Groesse NICHT uebernehmen: sie
                        # wuerde gegen die Datei geprueft, die schon am
                        # Platz liegt, und ein Fehler daran waere ohnehin
                        # nicht mehr behebbar. Fehlt sie, traegt sie
                        # msuimport aus der Datei selbst nach.
                        "groesse": None,
                        "signatur": gemerkt.get("signature", ""),
                        "herkunft": "liegt bereits im Produkt",
                    }
                aktueller = lade_installer_name(produkt)
                if aktueller in dateien:
                    ziel_name["wert"] = aktueller

            nebenwerte["beschreibung"] = bekannt.get("beschreibung", "") or ""

            for feld, var, wert in (("version", version_var, bekannt.get("version")),
                                    ("build", build_var, bekannt.get("build")),
                                    ("kb", kb_var, bekannt.get("kb")),
                                    ("name", name_var, bekannt.get("name"))):
                setze(var, feld, wert or "", "produkt" if wert else "")
            zeichne_liste()

        def leere_form():
            dateien.clear()
            ziel_name["wert"] = ""
            nebenwerte["beschreibung"] = ""
            for feld, var in (("version", version_var), ("build", build_var),
                              ("kb", kb_var), ("name", name_var)):
                setze(var, feld, "", "")
            zeichne_liste()

        def wechsle_modus(*_e):
            zustand = msu_modus_zustand(
                modus_var.get(), vorhandene, vorlage_var.get())
            vorlage_var.set(zustand["vorlage"])
            produkt_var.set(zustand["produkt"])
            if modus_var.get() == "bearbeiten":
                vorlage_box.configure(state="readonly")
                produkt_eingabe.configure(state="disabled")
            elif modus_var.get() == "kopieren":
                vorlage_box.configure(state="readonly")
                produkt_eingabe.configure(state="normal")
            else:
                vorlage_box.configure(state="disabled")
                produkt_eingabe.configure(state="normal")
            if zustand["laden"]:
                lade_vorhandene()
            else:
                leere_form()
            if modus_var.get() == "kopieren":
                produkt_eingabe.focus_set()

        def vorlage_gewaehlt(*_e):
            if modus_var.get() == "neu":
                return
            zustand = msu_modus_zustand(
                modus_var.get(), vorhandene, vorlage_var.get())
            produkt_var.set(zustand["produkt"])
            lade_vorhandene()

        modus_var.trace_add("write", wechsle_modus)
        vorlage_box.bind("<<ComboboxSelected>>", vorlage_gewaehlt)
        wechsle_modus()
        dialog.bind("<Escape>", lambda _e: dialog.destroy())

    def do_loeschen():
        """
        Entfernt die ausgewaehlten Produkte vom Server.

        Zwei Gaenge: erst nachsehen, was da ist und wie viele Clients
        betroffen sind, dann vorlegen, dann loeschen. Das Nachsehen
        braucht den Server, das Fenster den Hauptthread - deshalb der
        Umweg ueber loesch_anfrage().
        """
        auswahl = [iid.replace(NUR_SERVER, "") for iid in tree.selection()]
        if not auswahl:
            messagebox.showinfo(
                "Nichts ausgewählt",
                "Bitte in der Liste die Produkte auswählen, die auf dem "
                "Server verschwinden sollen.")
            return

        def work():
            emit("")
            emit("--- Auf dem Server löschen: " + ", ".join(auswahl))
            try:
                server = Runner(log=emit).server()
                emit("Sehe nach, was auf dem Server liegt ...")
                befunde = server.product_inventory(
                    depot_path(), product_prefix(), auswahl, log=emit)
                for befund in befunde:
                    emit("  %s: %d Eintrag/Eintraege, %d Client(s)%s" % (
                        befund["produkt"], len(befund["eintraege"]),
                        befund.get("clients", 0),
                        ", im Depot" if befund.get("im_depot") else ""))

                antwort = loesch_anfrage(befunde)
                if antwort is None:
                    emit("Abgebrochen - es wurde nichts entfernt.")
                    messages.put(("done", "Bereit."))
                    return

                server.product_remove(
                    depot_path(), product_prefix(), auswahl,
                    antwort["teile"], force=antwort["force"], log=emit)
                emit("Fertig.")
            except Exception as exc:  # noqa: BLE001
                emit("FEHLER: " + str(exc))
            messages.put(("done", "Bereit."))

        busy(True, "Serverbestand wird ermittelt ...")
        threading.Thread(target=work, daemon=True).start()

    def hole_serverstand(anlass=""):
        """
        Fragt Depot und Repository auf dem Server ab und legt beides in
        state ab. Laeuft im Arbeitsfaden; die Liste frischt das
        anschliessende "done" auf.

        Fehler landen im Protokoll und nicht als Ausnahme beim Aufrufer:
        ein gescheiterter Abgleich nach dem Einspielen soll den gelungenen
        Lauf davor nicht nachtraeglich wie einen Fehlschlag aussehen lassen.
        """
        emit("")
        emit("--- Serverstand abrufen" + (" (" + anlass + ")" if anlass else ""))
        try:
            server = Runner(log=emit).server()
            prefix = product_prefix()
            pfad = depot_path()
            emit("Depot {0} auf {1}, Filter '{2}'".format(
                pfad, server.target, prefix or "(keiner)"))
            produkte, hochgeladen = server.serverstand(pfad, prefix, log=emit)
            state["server"] = {p["id"]: p for p in produkte}
            state["home"] = {h["id"]: h for h in hochgeladen}
            state["server_abgefragt"] = True
            emit("{0} Produkt(e) auf dem Depot gefunden, {1} im Repository "
                 "auf dem Server.".format(len(produkte), len(hochgeladen)))
            for h in hochgeladen:
                if h.get("problem"):
                    emit("  Repository auf dem Server, " + h["id"] + ": "
                         + h["problem"])
            ohne_version = 0
            for p in produkte:
                version = p.get("version") or ""
                paket = p.get("package_version") or ""
                stand = versionsanzeige(version, paket) or "?"
                emit("  {0:<32} {1:<16} {2}".format(
                    p["id"], stand, format_zeit(p.get("mtime", 0))))
                if p.get("problem"):
                    ohne_version += 1
                    emit("      ^ " + p["problem"])
            if ohne_version:
                emit("")
                emit("WARNUNG: Bei {0} Produkt(en) konnte die Version auf dem "
                     "Depot nicht gelesen werden - in 'Version Depot' steht "
                     "deshalb '?'. Der Grund steht jeweils darunter."
                     .format(ohne_version))
                emit("Bei 'Zugriff verweigert': das Depot gehoert opsiconfd "
                     "bzw. pcpatch. Der SSH-Benutzer darf das Verzeichnis "
                     "meist auflisten, die control.toml darin aber nicht "
                     "lesen. Abhilfe ueber Gruppenmitgliedschaft oder eine "
                     "Leseberechtigung auf OPSI/.")
            if not prefix:
                emit("Hinweis: in framework.toml ist kein Praefix gesetzt - "
                     "die Liste enthaelt deshalb auch opsis eigene Produkte.")
        except Exception as exc:  # noqa: BLE001
            emit("FEHLER: " + str(exc))

    def do_serverstand():
        """
        Fragt ab, was auf dem Server liegt. Bewusst ein eigener Knopf und
        nicht Teil von "Liste neu lesen": der Abruf braucht eine
        Serververbindung, und das Panel soll auch ohne uneingeschraenkt
        benutzbar bleiben. Nach Hochladen, Bauen und Einspielen ruft
        start() dasselbe von selbst auf.
        """
        def work():
            hole_serverstand()
            messages.put(("done", "Bereit."))

        busy(True, "Serverstand wird abgerufen ...")
        threading.Thread(target=work, daemon=True).start()

    def do_versionen_pruefen():
        """
        Fragt bei den Herstellern nach. Ohne Auswahl laeuft es ueber alle
        Produkte, fuer die eine [source] checkUrl hinterlegt ist - genau
        das ist der uebliche Fall: einmal am Tag wissen wollen, was
        ansteht.
        """
        produkte = [p for p in selected_products()
                    if versioncheck.hat_pruefadresse(p)]
        ohne_adresse = [p for p in selected_products() if p not in produkte]
        if not selected_products():
            produkte = [p for p in list_products() if versioncheck.hat_pruefadresse(p)]
            ohne_adresse = []
        if not produkte:
            messagebox.showinfo(
                "Keine Prüfadresse",
                "Für die Auswahl ist keine Prüfung eingerichtet.\n\n"
                "Dazu gehört in product.toml unter [source] eine checkUrl. "
                "Der Menüpunkt „Produkt → Prüfadresse suchen …“ hilft beim "
                "Eintragen.")
            return
        if ohne_adresse:
            emit("Ohne [source] checkUrl, deshalb übersprungen: "
                 + ", ".join(ohne_adresse))

        def zusammenfassung(geprueft):
            veraltet = []
            for product_id in geprueft:
                stand = product_status(product_id)
                zeichen, _tag = vergleich_hersteller(stand.get("hersteller", ""),
                                                     stand.get("version", ""))
                if zeichen == V_NEUER[0]:
                    veraltet.append("{0} ({1} -> {2})".format(
                        product_id, stand.get("version", "?"),
                        stand.get("hersteller", "?")))
            emit("")
            if veraltet:
                emit("{0} Produkt(e) veraltet:".format(len(veraltet)))
                for zeile in veraltet:
                    emit("  " + zeile)
            else:
                emit("Alle geprüften Produkte sind auf dem Stand des Herstellers.")

        start(["check"], produkte=produkte, nachher=zusammenfassung)

    def do_pruefadresse():
        """
        Sucht die Pruefadresse eines Produkts und traegt sie samt Feld,
        Ausdruck und Ersatz in die product.toml.

        Drei Fundstellen, weil keine davon alles kennt:

          * der Katalog EUCPilots/evergreen-apps - gut gepflegt, aber
            ohne TortoiseGit, FileZilla oder Sizer;
          * GitHub - fuer alles, was dort seine Releases veroeffentlicht.
            Steht in [source] url schon eine github.com-Adresse, ergibt
            sich das Repository daraus ohne jede Anfrage;
          * Chocolatey - deckt praktisch den ganzen Windows-Bestand ab,
            nennt aber die Version des Chocolatey-Pakets.

        Alle drei sind fremde Projekte und bleiben Nachschlagewerk:
        Faellt eines aus, wird von Hand eingetragen. Geraten wird nichts -
        was nicht eindeutig dasteht, waehlt der Benutzer aus.
        """
        produkte = selected_products()
        if len(produkte) != 1:
            messagebox.showinfo(
                "Ein Produkt auswählen",
                "Bitte genau ein Produkt in der Liste auswählen. Die Prüfadresse "
                "gehört zu einem bestimmten Hersteller und lässt sich nicht für "
                "mehrere Produkte auf einmal eintragen.")
            return
        product_id = produkte[0]
        toml_pfad = os.path.join(ROOT, "products", product_id, "product.toml")
        try:
            source = versioncheck.lies_source(product_id)
        except versioncheck.CheckError as exc:
            messagebox.showerror("product.toml", str(exc))
            return
        anzeigename = (review_mod.lade_toml(product_id).get("product", {})
                       or {}).get("name", "")

        fenster = tk.Toplevel(root)
        fenster.title("Prüfadresse suchen - " + product_id)
        fenster.transient(root)
        rahmen = ttk.Frame(fenster, padding=10)
        rahmen.pack(fill="both", expand=True)

        url_var = tk.StringVar(value=(source.get("checkUrl") or "").strip())
        json_var = tk.StringVar(value=(source.get("checkJson") or "").strip())
        xml_var = tk.StringVar(value=(source.get("checkXml") or "").strip())
        regex_var = tk.StringVar(value=(source.get("checkRegex") or "").strip())
        ersatz_var = tk.StringVar(value=(source.get("checkReplace") or "").strip())
        suche_var = tk.StringVar(value=anzeigename or product_id)

        # Die Vorschlagsliste ist heterogen: je Eintrag (Anzeige, Art,
        # Nutzlast). Was daraus wird, entscheidet erst die Auswahl -
        # ein Evergreen-Manifest etwa wird dann erst geholt.
        eintraege = []

        ttk.Label(rahmen, text=(
            "Suchbegriff eingeben und eine Fundstelle wählen. Die Auswahl unten "
            "füllt die Felder;\n„Adresse prüfen“ holt die Antwort und stellt die "
            "passenden Felder zur Wahl.")).pack(anchor="w")

        suchzeile = ttk.Frame(rahmen)
        suchzeile.pack(fill="x", pady=(6, 2))
        ttk.Label(suchzeile, text="Suchbegriff", width=12).pack(side="left")
        ttk.Entry(suchzeile, textvariable=suche_var).pack(
            side="left", fill="x", expand=True, padx=(0, 6))

        auswahl = tk.Listbox(rahmen, height=8, exportselection=False)
        auswahl.pack(fill="both", expand=True, pady=(2, 8))

        hinweis = tk.Text(rahmen, height=6, wrap="word")

        def sage(text):
            hinweis.delete("1.0", "end")
            hinweis.insert("1.0", text)

        def zeige(neue):
            eintraege[:] = neue
            auswahl.delete(0, "end")
            for anzeige, _art, _nutzlast in eintraege:
                auswahl.insert("end", anzeige)

        def evergreen_suchen():
            begriff = suche_var.get().strip()
            busy(True, "Katalog wird gelesen ...")
            root.update_idletasks()
            try:
                namen = versioncheck.evergreen_liste(ofwhttp.load_config())
            except versioncheck.CheckError as exc:
                sage(str(exc))
                return
            finally:
                busy(False, "Bereit.")
            treffer = versioncheck.evergreen_suche(namen, begriff)
            if not treffer:
                treffer = versioncheck.evergreen_vorschlaege(
                    namen, product_id, anzeigename)
            zeige([("Evergreen: " + name, "evergreen", name) for name in treffer[:60]])
            sage("{0} Manifeste im Katalog, {1} passen zu „{2}“.".format(
                len(namen), len(treffer), begriff)
                if treffer else
                "Nichts gefunden. Kürzeren Suchbegriff versuchen - oder GitHub "
                "bzw. Chocolatey, die kennen anderes.")

        def github_suchen():
            begriff = suche_var.get().strip()
            busy(True, "GitHub wird gefragt ...")
            root.update_idletasks()
            try:
                treffer = versioncheck.github_suche(begriff, ofwhttp.load_config())
            except versioncheck.CheckError as exc:
                sage(str(exc))
                return
            finally:
                busy(False, "Bereit.")
            zeige([("GitHub: {0}  ({1} Sterne) {2}".format(
                voll, sterne, beschreibung[:60]), "github", voll)
                for voll, sterne, beschreibung in treffer])
            sage("Nach Sternen sortiert - der gesuchte Hersteller ist fast immer "
                 "das bekannteste Repository dieses Namens. Ohne Anmeldung sind "
                 "zehn Suchen je Minute erlaubt.")

        def chocolatey_suchen():
            paket = suche_var.get().strip().lower().replace(" ", "")
            busy(True, "Chocolatey wird gefragt ...")
            root.update_idletasks()
            try:
                version, fehler = versioncheck.chocolatey_probe(
                    paket, ofwhttp.load_config())
                adresse, erklaerung = versioncheck.chocolatey_au_adresse(
                    paket, ofwhttp.load_config())
            except versioncheck.CheckError as exc:
                version, fehler, adresse, erklaerung = "", str(exc), "", ""
            finally:
                busy(False, "Bereit.")

            if fehler:
                zeige([])
                sage(fehler)
                return

            neue = [("Chocolatey: {0} meldet {1}".format(paket, version),
                     "chocolatey", paket)]
            if adresse:
                neue.append(("Chocolatey-AU verweist auf: " + adresse,
                             "adresse", adresse))
            zeige(neue)
            sage("Chocolatey kennt „{0}“ mit der Version {1}.\n\n".format(
                paket, version)
                + (erklaerung or "Das AU-Skript nennt eine Auskunft, die sich "
                   "direkt abfragen lässt - meist die bessere Wahl, weil sie "
                   "vom Hersteller selbst kommt."))

        knopfzeile = ttk.Frame(suchzeile)
        knopfzeile.pack(side="left")
        ttk.Button(knopfzeile, text="Evergreen",
                   command=evergreen_suchen).pack(side="left")
        ttk.Button(knopfzeile, text="GitHub",
                   command=github_suchen).pack(side="left", padx=4)
        ttk.Button(knopfzeile, text="Chocolatey",
                   command=chocolatey_suchen).pack(side="left")

        def setze(werte):
            url_var.set(werte.get("url", ""))
            json_var.set(werte.get("json", ""))
            xml_var.set(werte.get("xml", ""))
            if werte.get("regex") or not regex_var.get().strip():
                regex_var.set(werte.get("regex", ""))
            if werte.get("replace") or not ersatz_var.get().strip():
                ersatz_var.set(werte.get("replace", ""))

        def eintrag_waehlen(_event=None):
            if not auswahl.curselection():
                return
            _anzeige, art, nutzlast = eintraege[auswahl.curselection()[0]]
            if art == "github":
                werte = versioncheck.github_einstellungen(nutzlast)
                setze(werte)
                sage(werte["hinweis"])
                return
            if art == "chocolatey":
                werte = versioncheck.chocolatey_einstellungen(nutzlast)
                setze(werte)
                sage(werte["hinweis"])
                return
            if art == "adresse":
                url_var.set(nutzlast)
                sage("Adresse übernommen. Jetzt „Adresse prüfen“.")
                return

            busy(True, "Manifest wird gelesen ...")
            root.update_idletasks()
            try:
                daten = versioncheck.evergreen_manifest(nutzlast,
                                                        ofwhttp.load_config())
                adresse, ausdruck, erklaerung = versioncheck.manifest_vorschlag(daten)
            except versioncheck.CheckError as exc:
                sage(str(exc))
                return
            finally:
                busy(False, "Bereit.")
            if not adresse:
                sage(erklaerung)
                return
            setze({"url": adresse, "json": json_var.get().strip(), "xml": "",
                   "regex": ausdruck, "replace": ersatz_var.get().strip()})
            sage("Aus " + nutzlast + ": " + adresse
                 + ("\nAusdruck aus dem Manifest übernommen: " + ausdruck
                    if ausdruck else "")
                 + "\n\nJetzt „Adresse prüfen“ - daraus ergibt sich das Feld.")

        auswahl.bind("<<ListboxSelect>>", eintrag_waehlen)

        for beschriftung, variable in (("checkUrl", url_var),
                                       ("checkJson", json_var),
                                       ("checkXml", xml_var),
                                       ("checkRegex", regex_var),
                                       ("checkReplace", ersatz_var)):
            zeile = ttk.Frame(rahmen)
            zeile.pack(fill="x", pady=2)
            ttk.Label(zeile, text=beschriftung, width=12).pack(side="left")
            ttk.Entry(zeile, textvariable=variable, width=70).pack(
                side="left", fill="x", expand=True)

        hinweis.pack(fill="both", expand=True, pady=(8, 4))
        sage("Eine Fundstelle wählen - oder die Adresse gleich von Hand "
             "eintragen und „Adresse prüfen“ drücken.")

        felder = tk.Listbox(rahmen, height=8, exportselection=False)

        def aktuelle_angaben():
            return {"checkUrl": url_var.get().strip(),
                    "checkJson": json_var.get().strip(),
                    "checkXml": xml_var.get().strip(),
                    "checkRegex": regex_var.get().strip(),
                    "checkReplace": ersatz_var.get().strip()}

        def adresse_pruefen():
            angaben = aktuelle_angaben()
            if not angaben["checkUrl"]:
                sage("Erst eine Adresse eintragen oder eine Fundstelle wählen.")
                return
            busy(True, "Adresse wird abgerufen ...")
            root.update_idletasks()
            try:
                antwort = ofwhttp.get_text(angaben["checkUrl"],
                                           cfg=ofwhttp.load_config())
            except ofwhttp.DownloadError as exc:
                sage(str(exc))
                return
            finally:
                busy(False, "Bereit.")

            kandidaten = versioncheck.json_auswahl(antwort)
            art = "checkJson"
            if not kandidaten:
                kandidaten = versioncheck.xml_auswahl(antwort)
                art = "checkXml"
            felder.delete(0, "end")
            for pfad, wert in kandidaten:
                felder.insert("end", "{0} = {1}".format(pfad, wert))

            if not kandidaten:
                # Weder JSON noch XML: YAML, eine Zeile Text, irgendetwas.
                # Dafuer gibt es keinen Pfad - dann macht es der Ausdruck.
                version, fehler = versioncheck.hole_version(angaben,
                                                            ofwhttp.load_config())
                sage("Die Antwort ist weder JSON noch XML - etwa YAML oder eine "
                     "Zeile Text. Dann bleiben checkJson und checkXml leer, und "
                     "checkRegex holt die Version heraus, zum Beispiel "
                     "version:\\s*\"?([0-9.]+)\n\n"
                     "Anfang der Antwort: " + versioncheck.kurz(antwort, 200)
                     + "\n\nErgebnis mit den jetzigen Angaben: "
                     + (version or fehler))
                return
            sage("Aus der Antwort ({0}): unten das Feld anklicken, in dem die "
                 "Version steht. Steht dort mehr als die Version (etwa "
                 "„140.16.0esr“), gehört ein checkRegex wie ([0-9.]+) dazu. "
                 "Steckt das Störende mitten in der Nummer "
                 "(„2.55.0.windows.5“), fängt der Ausdruck zwei Gruppen ein "
                 "und checkReplace setzt sie mit \\1.\\2 wieder zusammen."
                 .format(art))

        def feld_waehlen(_event=None):
            if not felder.curselection():
                return
            pfad = felder.get(felder.curselection()[0]).split(" = ")[0]
            # Welches der beiden Felder gemeint ist, entscheidet die Form
            # des Pfades: XML-Pfade haben Schraegstriche oder ein @.
            if "/" in pfad or "@" in pfad:
                xml_var.set(pfad)
                json_var.set("")
            else:
                json_var.set(pfad)
                xml_var.set("")
            version, fehler = versioncheck.hole_version(aktuelle_angaben(),
                                                        ofwhttp.load_config())
            sage("Ergebnis mit diesen Angaben: " + (version or fehler))

        felder.bind("<<ListboxSelect>>", feld_waehlen)
        felder.pack(fill="both", expand=True, pady=(0, 6))

        def uebernehmen():
            for schluessel, variable in (("checkUrl", url_var),
                                         ("checkJson", json_var),
                                         ("checkXml", xml_var),
                                         ("checkRegex", regex_var),
                                         ("checkReplace", ersatz_var)):
                wert = variable.get().strip()
                review_mod.setze_wert(toml_pfad, "source", schluessel, wert)
                emit("  product.toml: [source] {0} = \"{1}\"".format(schluessel, wert))
            fenster.destroy()
            # Gleich einmal ausfuehren: so steht das Ergebnis sofort in der
            # Spalte, und eine unpassende Angabe faellt jetzt auf und nicht
            # erst beim naechsten Sammellauf.
            try:
                ergebnis = versioncheck.pruefe(product_id, cfg=ofwhttp.load_config())
            except versioncheck.CheckError as exc:
                emit("  " + str(exc))
                ergebnis = None
            if ergebnis and ergebnis["fehler"]:
                emit("  Probelauf fehlgeschlagen: " + versioncheck.kurz(
                    ergebnis["fehler"]))
            elif ergebnis:
                emit("  Probelauf: Hersteller meldet " + ergebnis["version"])
            refresh_tree()

        knoepfe = ttk.Frame(rahmen)
        knoepfe.pack(fill="x")
        ttk.Button(knoepfe, text="Adresse prüfen",
                   command=adresse_pruefen).pack(side="left")
        ttk.Button(knoepfe, text="Übernehmen",
                   command=uebernehmen).pack(side="right")
        ttk.Button(knoepfe, text="Abbrechen",
                   command=fenster.destroy).pack(side="right", padx=6)

        # Erster Vorschlag ohne Zutun: Steht in [source] url eine
        # github.com-Adresse, ist das Repository damit schon bekannt.
        repo = versioncheck.github_aus_adresse(source.get("url", ""))
        if repo:
            zeige([("GitHub (aus [source] url): " + repo, "github", repo)])
            sage("In [source] url steht eine GitHub-Adresse - das Repository "
                 + repo + " ist damit bekannt. Eintrag anklicken, dann "
                 "„Adresse prüfen“.")

    def do_pubkey():
        try:
            text = Runner(log=emit).server().public_key_text()
        except Exception as exc:  # noqa: BLE001
            text = str(exc)
        window = tk.Toplevel(root)
        window.title("SSH Public Key")
        window.geometry("760x360")
        box = scrolledtext.ScrolledText(window, wrap="word", font=("Consolas", 9))
        box.pack(fill="both", expand=True, padx=8, pady=8)
        box.insert("1.0", text)

        def copy():
            root.clipboard_clear()
            root.clipboard_append(text.split("\n\n")[1] if "\n\n" in text else text)
            status_var.set("Public Key in die Zwischenablage kopiert.")

        mit_hinweis(ttk.Button(window, text="Schlüssel kopieren", command=copy),
                    "Kopiert den öffentlichen SSH-Schlüssel in die Zwischenablage, "
                    "damit er auf dem Server in authorized_keys eingetragen werden "
                    "kann.").pack(pady=(0, 8))

    def save_log():
        path = os.path.join(ROOT, "dist", "panel-log.txt")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(log_widget.get("1.0", "end"))
        status_var.set("Protokoll gespeichert: " + path)

    neues_paket = ttk.Button(buttons, text="Neues Paket anlegen",
                             command=do_neues_paket)
    neues_paket.pack(side="left", padx=3)
    bearbeiten = ttk.Button(buttons, text=STEP_LABELS["edit"],
                            command=lambda: start(["edit"]))
    bearbeiten.pack(side="left", padx=3)
    mit_hinweis(bearbeiten, display_step_hint("edit"))
    mit_hinweis(neues_paket,
                "Legt ein neues Produkt an. Die Installerdatei wird von einer "
                "Adresse geladen oder von diesem Rechner übernommen, analysiert, "
                "und daraus entsteht eine vorbefüllte product.toml.")
    windows_update = ttk.Button(buttons, text="MSU-Update verwalten",
                                command=do_windows_update)
    windows_update.pack(side="left", padx=3)
    mit_hinweis(windows_update,
                "Verwaltet die MSU-Dateien eines Windows-Update-Produkts. Du wählst "
                "ein vorhandenes Produkt oder legst ein neues an und bestätigst "
                "Dateien, Erscheinungsdatum und Ziel-Buildnummer. Mehrere Dateien "
                "sind der Normalfall, weil DISM sich die nötigen "
                "Checkpoint-Updates selbst heraussucht.")
    versionen = ttk.Button(buttons, text=STEP_LABELS["check"],
                           command=do_versionen_pruefen)
    versionen.pack(side="left", padx=3)
    mit_hinweis(versionen,
                "Fragt bei den Herstellern nach der aktuellen Version und füllt "
                "die Spalte „Version Hersteller“. Ohne Auswahl laufen alle "
                "Produkte mit hinterlegter [source] checkUrl. Braucht Internet; "
                "das Ergebnis bleibt in check.json und ist danach auch ohne "
                "Verbindung sichtbar.")
    serverstand = ttk.Button(buttons, text="Serverstand abrufen",
                             command=do_serverstand)
    serverstand.pack(side="left", padx=3)
    mit_hinweis(serverstand,
                "Fragt über SSH ab, welche Produkte im Repository auf dem Server "
                "und welche auf dem Depot liegen, jeweils mit Version. Danach "
                "füllen sich die Spalten „Version Server“ und „Version Depot“. "
                "Am Server wird dabei nichts verändert.")
    liste_neu = ttk.Button(buttons, text="Liste neu lesen",
                           command=lambda: refresh_tree())
    liste_neu.pack(side="left", padx=3)
    mit_hinweis(liste_neu, "Liest die lokalen Produktverzeichnisse unter products/ "
                           "neu ein. Dafür wird keine Verbindung zum Server aufgebaut.")

    # Einzelschritte im festen Workflow-Raster:
    # sechs Spalten von links nach rechts (fetch -> ... -> retrieve),
    # zwei Zeilen nach Ort (Rechner/Server). Dadurch bleibt die
    # Reihenfolge lesbar, ohne dass zwei Schritte untereinander liegen.
    state["step_buttons"] = {"edit": bearbeiten}
    gruppen_zeile = {gruppe: index for index, (gruppe, _s) in enumerate(STEP_GROUPS)}
    schritt_zeile = {}
    for gruppe, steps in STEP_GROUPS:
        for step in steps:
            schritt_zeile[step] = gruppen_zeile[gruppe]

    for zeile, (gruppe, _steps) in enumerate(STEP_GROUPS):
        ttk.Label(schritte, text=gruppe).grid(
            row=zeile, column=0, sticky="w", padx=(0, 10), pady=2)

    # Die Gruppenbeschriftung bekommt eine feste Breite, damit die
    # sechs Workflow-Spalten in beiden Zeilen sauber deckungsgleich
    # beginnen.
    schritte.columnconfigure(0, minsize=160)

    for spalte in range(1, len(ALL_STEPS) + 1):
        # Gleiche Breite ueber alle Schrittspalten, auch wenn einzelne
        # Zellen absichtlich leer bleiben.
        schritte.columnconfigure(spalte, weight=1, uniform="ablauf", minsize=145)

    for spalte, step in enumerate(ALL_STEPS, start=1):
        zeile = schritt_zeile.get(step)
        if zeile is None:
            continue
        knopf = ttk.Button(
            schritte,
            text=STEP_LABELS[step],
            command=lambda s=step: start([s]),
            width=18,
        )
        knopf.grid(row=zeile, column=spalte, sticky="ew", padx=4, pady=3)
        mit_hinweis(knopf, display_step_hint(step))
        state["step_buttons"][step] = knopf

    # Ganzer Ablauf
    alles = ttk.Button(actions, text="Alles ausführen",
                       command=lambda: start(list(DEFAULT_STEPS)))
    alles.pack(side="left", padx=3)
    mit_hinweis(alles, "Führt für alle ausgewählten Produkte nacheinander aus: "
                + ", ".join(STEP_LABELS[s] for s in DEFAULT_STEPS)
                + ". Auf dem Depot eingespielt wird dabei nichts.")

    alles_publish = ttk.Button(
        actions, text="Alles ausführen und einspielen",
        command=lambda: start(list(DEFAULT_STEPS) + ["publish"]))
    alles_publish.pack(side="left", padx=3)
    mit_hinweis(alles_publish,
                "Wie „Alles ausführen“, zusätzlich wird das fertige Paket auf dem "
                "Depot eingespielt. Danach steht es den Clients zur Verfügung.")
    state["ablauf_buttons"] = [alles, alles_publish]
    mit_hinweis(prop_auswahl,
                "Legt fest, welche Vorgabewerte der Properties beim Einspielen auf "
                "dem Depot gelten. Mit keep bleiben die bisherigen Vorgaben des "
                "Depots, nur neue Properties bekommen die aus dem Paket. Mit package "
                "gelten die Vorgaben aus dem Paket, also auch geänderte Vorgaben aus "
                "product.toml. Werte, die einzelnen Clients oder Gruppen gegeben "
                "wurden, bleiben in beiden Fällen erhalten.")
    mit_hinweis(bump_knopf,
                "Erhöht [package] version in der lokalen product.toml jedes "
                "ausgewählten Produkts um 1, unmittelbar bevor hochgeladen wird. "
                "„Paket bauen“ allein erhöht nichts. Hat sich die Produktversion "
                "geändert, beginnt die Paketversion stattdessen wieder bei 1.")
    mit_hinweis(stop_knopf,
                "Bricht den ganzen Lauf nach dem ersten Produkt ab, bei dem ein "
                "Schritt fehlschlägt. Ohne Haken werden die übrigen ausgewählten "
                "Produkte trotzdem bearbeitet.")

    cancel_button = ttk.Button(actions, text="Abbrechen", command=do_cancel,
                               state="disabled")
    cancel_button.pack(side="right", padx=3)
    mit_hinweis(cancel_button, "Beendet den laufenden Schritt und bricht den restlichen "
                               "Ablauf ab. Bereits erledigte Schritte werden nicht "
                               "rückgängig gemacht.")

    # --- Menuezeile ---------------------------------------------------
    # Was hier steht, steht NICHT zusaetzlich als Schaltflaeche: zwei Orte
    # fuer dieselbe Sache waeren schlechter als einer. In der Leiste
    # bleiben die Aktionen des Alltags, ins Menue wandert, was man nach
    # dem Einrichten kaum noch braucht.
    menubar = tk.Menu(root)

    menue_datei = tk.Menu(menubar, tearoff=0)
    menue_datei.add_command(label="Protokoll speichern", command=save_log)
    menue_datei.add_separator()
    menue_datei.add_command(label="Beenden", command=root.destroy)
    menubar.add_cascade(label="Datei", menu=menue_datei)

    menue_produkt = tk.Menu(menubar, tearoff=0)
    menue_produkt.add_command(label="Neues Paket anlegen ...",
                              command=do_neues_paket)
    menue_produkt.add_command(label="MSU-Update verwalten ...",
                              command=do_windows_update)
    menue_produkt.add_separator()
    menue_produkt.add_command(label=STEP_LABELS["check"],
                              command=do_versionen_pruefen)
    menue_produkt.add_command(label="Prüfadresse suchen ...",
                              command=do_pruefadresse)
    menue_produkt.add_separator()
    menue_produkt.add_command(label="Liste neu lesen",
                              command=lambda: refresh_tree())
    menubar.add_cascade(label="Produkt", menu=menue_produkt)

    menue_server = tk.Menu(menubar, tearoff=0)
    menue_server.add_command(label="Verbindung testen", command=do_test)
    menue_server.add_command(label="Public Key anzeigen", command=do_pubkey)
    menue_server.add_command(label="Serverstand abrufen", command=do_serverstand)
    menue_server.add_separator()
    menue_server.add_command(label="Server-Ordner bereinigen",
                             command=lambda: start(["cleanup"]))
    # Bewusst ins Menue und nicht in die Knopfleiste: das Einzige im
    # Panel, das etwas unwiederbringlich entfernt. Ein Knopf neben
    # "Liste neu lesen" waere zu leicht zu treffen.
    menue_server.add_command(label="Produkt auf dem Server löschen ...",
                             command=do_loeschen)
    menubar.add_cascade(label="Server", menu=menue_server)

    menue_info = tk.Menu(menubar, tearoff=0)
    menue_info.add_command(
        label="Version anzeigen",
        command=lambda: messagebox.showinfo("Info", projekt_versionsinfo(),
                                            parent=root))
    menubar.add_cascade(label="Info", menu=menue_info)

    root.config(menu=menubar)

    # busy() sperrt Schaltflaechen ueber die Widget-Hierarchie; Menues
    # haengen nicht darin und muessen einzeln genannt werden. Ohne das
    # liesse sich waehrend eines laufenden Vorgangs ein zweiter starten.
    # "Beenden" und "Protokoll speichern" bleiben bedienbar.
    state["menue_eintraege"] = [
        (menue_produkt, "Neues Paket anlegen ..."),
        (menue_produkt, "MSU-Update verwalten ..."),
        (menue_produkt, "Liste neu lesen"),
        (menue_server, "Verbindung testen"),
        (menue_server, "Public Key anzeigen"),
        (menue_server, "Serverstand abrufen"),
        (menue_server, "Server-Ordner bereinigen"),
        (menue_server, "Produkt auf dem Server löschen ..."),
    ]

    # --- Startzustand ------------------------------------------------
    def probe_environment():
        try:
            cfg = ofwhttp.load_config()
        except Exception:  # noqa: BLE001
            cfg = {}
        if not os.path.isfile(ofwhttp.CONFIG_PATH):
            server_var.set("Server: keine config.toml - "
                           "bin/win/config.example.toml kopieren")
        else:
            section = cfg.get("server", {})
            server_var.set("Server: {0}@{1}:{2}".format(
                section.get("user", "?"), section.get("host", "?"),
                section.get("remote_path", "?")))
        mode = transport.detect_mode()
        mode_var.set("Transport: " + transport.mode_description(mode))
        try:
            proxy_var.set("Proxy: " + str(ofwhttp.resolve_proxy(cfg)))
        except Exception as exc:  # noqa: BLE001
            proxy_var.set("Proxy: nicht ermittelbar (" + str(exc) + ")")

    def gleiche_werkzeuge_ab():
        """
        Bringt die Skripte auf dem Server beim Start auf den aktuellen
        Stand - bin/, common/, framework.toml, aber keine Produkte.

        Warum ueberhaupt: "Paket bauen" und "Serverstand abrufen" fuehren
        Skripte aus diesem Repository auf dem Server aus. Liegt dort eine
        aeltere Fassung, laeuft sie stillschweigend - kein Fehler, nur
        ein falsches Ergebnis. Die Werkzeuge sind rund 1 MB gegenueber
        1,2 GB unter products/, der Abgleich kostet also nichts.

        Gemeldet wird nur, wenn tatsaechlich etwas uebertragen wurde.
        Ohne Serververbindung bleibt es still: das Panel soll auch ohne
        Server uneingeschraenkt benutzbar sein, und der Verbindungstest
        ist ein eigener Knopf.
        """
        def work():
            try:
                runner = Runner(log=lambda _zeile: None)
                server = runner.server()
                lokal = transport.tool_manifest()
                entfernt = server.read_tool_manifest()
                neu, geaendert, entfallen = transport.manifest_unterschied(
                    lokal, entfernt)
                if not (neu or geaendert or entfallen):
                    return

                # Erst uebertragen, dann melden. Andernfalls stuende bei
                # einem Abbruch eine Meldung im Protokoll ueber etwas,
                # das gar nicht stattgefunden hat.
                server.sync_tools(log=lambda _zeile: None, manifest=lokal)

                emit("")
                if not entfernt:
                    emit("--- Server-Werkzeuge erstmalig uebertragen "
                         "({0} Dateien)".format(len(lokal)))
                else:
                    emit("--- Server-Werkzeuge aktualisiert")
                    for pfad in geaendert:
                        emit("    geaendert: " + pfad)
                    for pfad in neu:
                        emit("    neu      : " + pfad)
                    for pfad in entfallen:
                        emit("    entfaellt: " + pfad)
                emit("")
            except Exception:  # noqa: BLE001 - ohne Server bleibt es still
                return

        threading.Thread(target=work, daemon=True).start()

    def stelle_startgeometrie_sicher():
        """
        Stellt sicher, dass beim ersten Anzeigen genug Hoehe fuer die
        Statuszeile vorhanden ist. Auf manchen Systemen liegt die
        tatsaechliche Mindesthoehe nach DPI-/Font-Skalierung minimal
        ueber der festen Startgeometrie.
        """
        root.update_idletasks()
        req_breite = root.winfo_reqwidth()
        req_hoehe = root.winfo_reqheight()
        breite = max(root.winfo_width(), req_breite, 900)
        hoehe = max(root.winfo_height(), req_hoehe, 600)
        root.geometry("{0}x{1}".format(breite, hoehe))
        root.minsize(max(1024, req_breite), max(800, req_hoehe))

    stelle_startgeometrie_sicher()
    refresh_tree()
    probe_environment()
    gleiche_werkzeuge_ab()
    emit(projekt_name() + " bereit.")
    emit("Produkte oben auswählen (Mehrfachauswahl mit Strg), dann einen "
         "Schritt oder 'Alles ausführen'.")
    emit("")
    drain()
    root.mainloop()
    return 0


def main(argv):
    if "--cli" in argv or "--help" in argv or "-h" in argv:
        if "--help" in argv or "-h" in argv:
            print(__doc__)
            print("Schritte: " + ", ".join(ALL_STEPS))
            return 0
        return run_cli(argv[1:])
    return run_gui()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
