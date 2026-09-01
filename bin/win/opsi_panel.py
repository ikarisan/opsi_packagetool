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
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fetch as fetch_mod          # noqa: E402
import ofwhttp                     # noqa: E402
import newproduct as newproduct_mod  # noqa: E402
import probe as probe_mod          # noqa: E402
import transport                   # noqa: E402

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
}

# Laengere Erklaerung, erscheint beim Ueberfahren in der Statuszeile.
STEP_HINTS = {
    "fetch": "Lädt die Installerdatei von der in product.toml hinterlegten "
             "Adresse ([source] url) herunter.",
    "probe": "Liest Version, MSI-ProductCode und Features aus der "
             "Installerdatei und schreibt probe.json.",
    "sync": "Überträgt das Repository auf den opsi-Server "
            "(rsync über WSL bzw. scp).",
    "build": "Führt auf dem Server opsi-build.sh aus: erzeugt das "
             "Quellverzeichnis und ruft opsi-makepackage auf.",
    "publish": "Spielt das gebaute Paket mit opsi-package-manager auf dem "
               "Depot ein.",
    "retrieve": "Holt .opsi, .opsi.md5 und .opsi.zsync vom Server nach dist/.",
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
BRAUCHT_LOKAL = ("fetch", "probe", "sync", "build")


class Stopped(Exception):
    """Der Benutzer hat abgebrochen."""


def load_framework():
    """framework.toml aus dem Wurzelverzeichnis - Praefix und Depot-Pfad."""
    path = os.path.join(ROOT, "framework.toml")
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


def format_zeit(zeitstempel):
    """Sekunden seit Epoche als kurzes Datum. 0 bedeutet unbekannt."""
    if not zeitstempel:
        return ""
    try:
        return time.strftime("%d.%m.%Y %H:%M", time.localtime(float(zeitstempel)))
    except (ValueError, OSError):
        return ""


# =====================================================================
# Zustand der Produkte fuer die Uebersicht
# =====================================================================

def list_products():
    base = os.path.join(ROOT, "products")
    if not os.path.isdir(base):
        return []
    return sorted(name for name in os.listdir(base)
                  if os.path.isfile(os.path.join(base, name, "product.toml")))


def product_status(product_id):
    """Alles, was die Uebersicht ueber ein Produkt anzeigt."""
    directory = os.path.join(ROOT, "products", product_id)
    info = {
        "id": product_id, "type": "?", "version": "-", "package": "-",
        "installer": "fehlt", "probe": "fehlt", "dist": "-",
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

    rel = source.get("installer", "")
    path = os.path.join(directory, rel.replace("/", os.sep)) if rel else ""
    size = os.path.getsize(path) if path and os.path.isfile(path) else 0
    if size:
        info["installer"] = "{0:.1f} MB".format(size / 1048576)

    probe_path = os.path.join(directory, "probe.json")
    if os.path.isfile(probe_path):
        import json
        try:
            with open(probe_path, encoding="utf-8") as handle:
                data = json.load(handle)
            info["version"] = source.get("version") or data.get("version") or "-"
            info["probe"] = "aktuell" if data.get("size") == size and size else "veraltet"
        except Exception:  # noqa: BLE001
            info["probe"] = "unlesbar"

    # Die zurueckgeholten Pakete tragen die opsi-ID, also mit Praefix.
    dist_dir = os.path.join(ROOT, "dist")
    if os.path.isdir(dist_dir):
        rumpf = product_prefix() + product_id + "_"
        packages = sorted(name for name in os.listdir(dist_dir)
                          if name.startswith(rumpf) and name.endswith(".opsi"))
        info["dist"] = "ja" if packages else "-"
    return info


# =====================================================================
# Der Kern - wird von CLI und Oberflaeche gleichermassen benutzt
# =====================================================================

class Runner:
    def __init__(self, log=print, bump=False, properties="keep",
                 stop_on_error=False):
        self.log = log
        self.bump = bump
        self.properties = properties
        self.stop_on_error = stop_on_error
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
        self.check_stop()
        self.log("--- " + STEP_LABELS["fetch"] + ": " + product_id)
        fetch_mod.fetch_product(product_id, cfg=self.config, log=self.log)

    def step_probe(self, product_id):
        self.check_stop()
        self.log("--- " + STEP_LABELS["probe"] + ": " + product_id)
        data, out_path = probe_mod.probe_product(product_id)
        self.log("  Version : {0}   [{1}]".format(
            data.get("version") or "NICHT ERMITTELBAR", data.get("version_source", "")))
        if data.get("product_code"):
            self.log("  Code    : " + data["product_code"])
        if data.get("features"):
            self.log("  Features: " + ", ".join(f["name"] for f in data["features"]))
        declared = data.get("declared_type", "")
        detected = data.get("detected_type", "")
        if declared and detected and declared != detected:
            self.log("WARNUNG: source.type ist '{0}', erkannt wurde '{1}'. "
                     "Hat der Hersteller den Installertyp gewechselt?".format(
                         declared, detected))
        if not data.get("version"):
            self.log("WARNUNG: keine lesbare Version in der Datei - "
                     "source.version in product.toml setzen.")
        self.log("  geschrieben: " + out_path)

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

    def step_build(self, product_id):
        self.check_stop()
        server = self.server()
        self.log("--- " + STEP_LABELS["build"] + ": " + product_id)
        args = "--bump " if self.bump else ""
        server.ssh("cd {0} && bash bin/build/opsi-build.sh {1} {2}".format(
            server.remote, product_id, args).strip(), log=self.log)

    def step_publish(self, product_id):
        self.check_stop()
        server = self.server()
        self.log("--- " + STEP_LABELS["publish"] + ": " + product_id)
        depot = " -d " + server.depot if server.depot else ""
        command = (
            'cd {remote} && PKG="$(ls -1t build/{pid}/*.opsi 2>/dev/null | head -n 1)" && '
            'if [ -z "$PKG" ]; then echo "Kein Paket gefunden - erst Build ausfuehren."; '
            'exit 1; fi && opsi-package-manager -i "$PKG" -p {mode}{depot}'
        ).format(remote=server.remote, pid=product_id,
                 mode=self.properties, depot=depot)
        server.ssh(command, log=self.log)

    def step_retrieve(self, product_id):
        self.check_stop()
        server = self.server()
        dist = self.config.get("local", {}).get("dist_dir", "dist")
        dest = dist if os.path.isabs(dist) else os.path.join(ROOT, dist)
        self.log("--- " + STEP_LABELS["retrieve"] + ": " + product_id + " -> " + dest)
        server.fetch_packages(product_id, dest, log=self.log)

    # --- Ablauf ------------------------------------------------------

    def run(self, products, steps):
        """
        Fuehrt steps fuer jedes Produkt aus.
        Rueckgabe: (erfolgreiche, fehlgeschlagene)
        """
        steps = [s for s in ALL_STEPS if s in steps]
        if not products:
            self.log("Kein Produkt ausgewaehlt.")
            return [], []
        if not steps:
            self.log("Kein Schritt ausgewaehlt.")
            return [], []

        self._synced = False
        started = time.time()
        self.log("=" * 67)
        self.log("Schritte: " + ", ".join(STEP_LABELS[s] for s in steps))
        self.log("Produkte: " + ", ".join(products))
        self.log("=" * 67)

        # Sync gilt fuer das ganze Repository und laeuft deshalb einmal
        # vorweg, nicht je Produkt.
        if "sync" in steps:
            try:
                self.step_sync(products)
            except Stopped:
                self.log("Abgebrochen.")
                return [], list(products)
            except Exception as exc:  # noqa: BLE001
                self.log("FEHLER beim Sync: " + str(exc))
                self.log("Ohne Hochladen haben Bauen und Einspielen keinen Sinn - Abbruch.")
                return [], list(products)

        ok, failed = [], []
        for product_id in products:
            self.log("")
            self.log("#" * 67)
            self.log("# " + product_id)
            self.log("#" * 67)
            # Zweite Absicherung neben dem Ausgrauen in der Oberflaeche:
            # ohne lokales Produktverzeichnis sind die meisten Schritte
            # gegenstandslos. Das betrifft auch den kopflosen Betrieb.
            lokal = os.path.isfile(
                os.path.join(ROOT, "products", product_id, "product.toml"))
            if not lokal:
                offen = [s for s in steps if s in BRAUCHT_LOKAL]
                if offen:
                    self.log("Kein lokales Produktverzeichnis products/"
                             + product_id + "/ - folgende Schritte entfallen: "
                             + ", ".join(STEP_LABELS[s] for s in offen))
                steps_hier = [s for s in steps if s not in BRAUCHT_LOKAL]
                if not steps_hier:
                    self.log("Nichts zu tun fuer " + product_id + ".")
                    continue
            else:
                steps_hier = list(steps)

            try:
                for step in steps_hier:
                    if step == "sync":
                        continue
                    getattr(self, "step_" + step)(product_id)
                ok.append(product_id)
            except Stopped:
                self.log("Abgebrochen.")
                failed.append(product_id)
                break
            except Exception as exc:  # noqa: BLE001
                self.log("")
                self.log("FEHLER bei " + product_id + ": " + str(exc))
                failed.append(product_id)
                if self.stop_on_error:
                    self.log("Abbruch, weil 'bei Fehler ganz abbrechen' gesetzt ist.")
                    break
                self.log("Weiter mit dem naechsten Produkt.")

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

    unknown = [s for s in steps if s not in ALL_STEPS]
    if unknown:
        sys.stderr.write("Unbekannte Schritte: " + ", ".join(unknown) + "\n")
        sys.stderr.write("Zulaessig: " + ", ".join(ALL_STEPS) + "\n")
        return 2

    runner = Runner(log=lambda line: print(line, flush=True), bump=bump,
                    properties=properties, stop_on_error=stop_on_error)
    _ok, failed = runner.run(products, steps)
    return 1 if failed else 0


# =====================================================================
# Oberflaeche
# =====================================================================

def run_gui():
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    messages = queue.Queue()
    root = tk.Tk()
    root.title("opsi-Paketbau")
    root.geometry("1080x760")
    root.minsize(900, 600)

    state = {
        "worker": None,
        "runner": None,
        # Serverstand: opsi-Produkt-ID -> Eintrag aus depot-list.py.
        # Wird erst durch "Serverstand abrufen" gefuellt, damit das Panel
        # ohne Serververbindung uneingeschraenkt benutzbar bleibt.
        "server": {},
        "server_abgefragt": False,
        "prefix": product_prefix(),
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

    # --- Produktliste ------------------------------------------------
    middle = ttk.Frame(root, padding=(10, 0))
    middle.pack(fill="both", expand=False)

    columns = ("type", "version", "server", "server_date",
               "installer", "probe", "dist")
    headings = {
        "type": "Typ", "version": "Version lokal", "server": "Version Server",
        "server_date": "Stand Server", "installer": "Installer",
        "probe": "probe.json", "dist": "in dist/",
    }
    widths = {"type": 85, "version": 120, "server": 120, "server_date": 105,
              "installer": 85, "probe": 85, "dist": 80}

    tree = ttk.Treeview(middle, columns=columns, selectmode="extended", height=9)
    tree.heading("#0", text="Produkt")
    tree.column("#0", width=180, anchor="w")
    for name in columns:
        tree.heading(name, text=headings[name])
        tree.column(name, width=widths[name], anchor="w")
    scroll = ttk.Scrollbar(middle, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    tree.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    tree.tag_configure("stale", foreground="#b06000")
    tree.tag_configure("missing", foreground="#a00000")
    tree.tag_configure("nur_server", foreground="#606060")
    tree.tag_configure("abweichend", foreground="#00468c")

    tree.bind("<<TreeviewSelect>>", lambda _e: aktualisiere_schaltflaechen())

    def refresh_tree():
        selected = set(tree.selection())
        tree.delete(*tree.get_children())
        server = state.get("server") or {}
        abgefragt = state.get("server_abgefragt", False)
        gesehen = set()

        for product_id in list_products():
            info = product_status(product_id)
            opsi_id = state["prefix"] + product_id
            eintrag = server.get(opsi_id)
            gesehen.add(opsi_id)

            if eintrag:
                info["server"] = "{0}-{1}".format(eintrag.get("version", "?"),
                                                  eintrag.get("package_version", "?"))
                info["server_date"] = format_zeit(eintrag.get("mtime", 0))
            else:
                info["server"] = "-" if abgefragt else ""
                info["server_date"] = ""

            tag = ""
            if info["installer"] == "fehlt":
                tag = "missing"
            elif info["probe"] != "aktuell":
                tag = "stale"
            elif eintrag and info["version"] not in ("", "-"):
                # Nur die Produktversion vergleichen, nicht die Paketversion:
                # ein reiner Paketwechsel ist kein Grund fuer eine Warnfarbe.
                if eintrag.get("version") != info["version"]:
                    tag = "abweichend"

            tree.insert("", "end", iid=product_id, text=product_id,
                        values=tuple(info[name] for name in columns),
                        tags=(tag,) if tag else ())

        # Produkte, die es nur auf dem Server gibt
        for opsi_id in sorted(set(server) - gesehen):
            eintrag = server[opsi_id]
            werte = {name: "" for name in columns}
            werte["type"] = "nur Server"
            werte["server"] = "{0}-{1}".format(eintrag.get("version", "?"),
                                               eintrag.get("package_version", "?"))
            werte["server_date"] = format_zeit(eintrag.get("mtime", 0))
            tree.insert("", "end", iid=NUR_SERVER + opsi_id, text=opsi_id,
                        values=tuple(werte[name] for name in columns),
                        tags=("nur_server",))

        for iid in selected:
            if tree.exists(iid):
                tree.selection_add(iid)
        aktualisiere_schaltflaechen()

    # --- Optionen ----------------------------------------------------
    options = ttk.LabelFrame(root, text="Optionen", padding=(10, 6))
    options.pack(fill="x", padx=10, pady=(8, 4))

    bump_var = tk.BooleanVar(value=False)
    stop_var = tk.BooleanVar(value=False)
    prop_var = tk.StringVar(value="keep")

    ttk.Checkbutton(options, text="Paketversion erhöhen (--bump)",
                    variable=bump_var).grid(row=0, column=0, sticky="w", padx=(0, 20))
    ttk.Checkbutton(options, text="bei Fehler ganz abbrechen",
                    variable=stop_var).grid(row=0, column=1, sticky="w", padx=(0, 20))
    ttk.Label(options, text="Properties beim Einspielen:").grid(row=0, column=2, sticky="e")
    ttk.Combobox(options, textvariable=prop_var, width=10, state="readonly",
                 values=("keep", "default", "ask")).grid(row=0, column=3, sticky="w")

    # --- Aktionen ----------------------------------------------------
    # Zwei Gruppen, geordnet nach dem Ort: was auf diesem Rechner
    # passiert und was auf dem Server. Dadurch bleiben die
    # Beschriftungen kurz, ohne mehrdeutig zu werden.
    schritte = ttk.LabelFrame(root, text="Einzelschritte", padding=(10, 6))
    schritte.pack(fill="x", padx=10, pady=(4, 4))

    actions = ttk.Frame(root, padding=(10, 4))
    actions.pack(fill="x")

    progress = ttk.Progressbar(root, mode="indeterminate")
    progress.pack(fill="x", padx=10, pady=(0, 4))

    # --- Protokoll ---------------------------------------------------
    log_frame = ttk.LabelFrame(root, text="Protokoll", padding=(6, 4))
    log_frame.pack(fill="both", expand=True, padx=10, pady=(0, 8))
    log_widget = scrolledtext.ScrolledText(log_frame, wrap="none", height=16,
                                           font=("Consolas", 9))
    log_widget.pack(fill="both", expand=True)
    log_widget.tag_configure("warn", foreground="#b06000")
    log_widget.tag_configure("error", foreground="#a00000")
    log_widget.tag_configure("head", foreground="#00468c")

    status_var = tk.StringVar(value="Bereit.")
    ttk.Label(root, textvariable=status_var, relief="sunken",
              anchor="w", padding=(6, 2)).pack(fill="x", side="bottom")

    # Der Text, zu dem die Statuszeile zurueckkehrt, wenn die Maus eine
    # Schaltflaeche wieder verlaesst.
    state["ruhetext"] = "Bereit."

    def mit_hinweis(widget, text):
        """
        Laengere Erklaerung in der Statuszeile, solange die Maus auf der
        Schaltflaeche steht. Damit koennen die Beschriftungen kurz
        bleiben, ohne dass jemand raten muss, was ein Knopf tut.
        """
        widget.bind("<Enter>", lambda _event: status_var.set(text))
        widget.bind("<Leave>",
                    lambda _event: status_var.set(state["ruhetext"]))

    def emit(line):
        messages.put(str(line))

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

    def start(steps, need_selection=True):
        if state["worker"] and state["worker"].is_alive():
            messagebox.showinfo("Läuft bereits",
                                "Es läuft noch eine Aktion. Bitte abwarten "
                                "oder abbrechen.")
            return
        products = selected_products()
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
                        properties=prop_var.get(), stop_on_error=stop_var.get())
        state["runner"] = runner
        busy(True, "Läuft: " + ", ".join(STEP_LABELS[s] for s in steps))

        def work():
            try:
                runner.run(products, list(steps))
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
        ttk.Label(rahmen, foreground="#555555",
                  text="Kleinbuchstaben, Ziffern, Bindestrich. Wird auch der "
                       "Verzeichnisname.\nDas Präfix aus framework.toml kommt "
                       "beim Bauen von selbst dazu.").grid(
            row=1, column=1, columnspan=2, sticky="w")

        quelle_var = tk.StringVar(value="url")
        ttk.Separator(rahmen, orient="horizontal").grid(
            row=2, column=0, columnspan=3, sticky="we", pady=(12, 8))

        ttk.Radiobutton(rahmen, text="Von dieser Adresse laden:",
                        variable=quelle_var, value="url").grid(
            row=3, column=0, columnspan=3, sticky="w")
        url_var = tk.StringVar()
        ttk.Entry(rahmen, textvariable=url_var, width=64).grid(
            row=4, column=0, columnspan=3, sticky="we", padx=(20, 0), pady=(2, 8))

        ttk.Radiobutton(rahmen, text="Diese Datei verwenden:",
                        variable=quelle_var, value="file").grid(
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

        ttk.Button(rahmen, text="Durchsuchen ...", command=waehlen).grid(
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
                except Exception as exc:  # noqa: BLE001
                    emit("FEHLER: " + str(exc))
                messages.put(("done", "Bereit."))

            busy(True, "Neues Paket wird angelegt ...")
            threading.Thread(target=work, daemon=True).start()

        ttk.Button(knopfleiste, text="Anlegen", command=anlegen).pack(
            side="right", padx=3)
        ttk.Button(knopfleiste, text="Abbrechen", command=dialog.destroy).pack(
            side="right", padx=3)

        eingabe.focus_set()
        dialog.bind("<Return>", lambda _e: anlegen())
        dialog.bind("<Escape>", lambda _e: dialog.destroy())

    def do_serverstand():
        """
        Fragt ab, welche Produkte auf dem Depot liegen. Bewusst ein
        eigener Knopf und nicht Teil von "Liste neu lesen": der Abruf
        braucht eine Serververbindung, und das Panel soll auch ohne
        uneingeschraenkt benutzbar bleiben.
        """
        def work():
            emit("")
            emit("--- Serverstand abrufen")
            try:
                server = Runner(log=emit).server()
                prefix = product_prefix()
                pfad = depot_path()
                emit("Depot {0} auf {1}, Filter '{2}'".format(
                    pfad, server.target, prefix or "(keiner)"))
                produkte = server.list_depot_products(pfad, prefix, log=emit)
                state["server"] = {p["id"]: p for p in produkte}
                state["server_abgefragt"] = True
                emit("{0} Produkt(e) auf dem Depot gefunden.".format(len(produkte)))
                for p in produkte:
                    emit("  {0:<32} {1}-{2}   {3}".format(
                        p["id"], p.get("version", "?"), p.get("package_version", "?"),
                        format_zeit(p.get("mtime", 0))))
                if not prefix:
                    emit("Hinweis: in framework.toml ist kein Praefix gesetzt - "
                         "die Liste enthaelt deshalb auch opsis eigene Produkte.")
            except Exception as exc:  # noqa: BLE001
                emit("FEHLER: " + str(exc))
            messages.put(("done", "Bereit."))

        busy(True, "Serverstand wird abgerufen ...")
        threading.Thread(target=work, daemon=True).start()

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

        ttk.Button(window, text="Schlüssel kopieren", command=copy).pack(pady=(0, 8))

    def save_log():
        path = os.path.join(ROOT, "dist", "panel-log.txt")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(log_widget.get("1.0", "end"))
        status_var.set("Protokoll gespeichert: " + path)

    neues_paket = ttk.Button(buttons, text="Neues Paket anlegen",
                             command=do_neues_paket)
    neues_paket.pack(side="left", padx=3)
    mit_hinweis(neues_paket,
                "Legt ein neues Produkt an: Installerdatei von einer Adresse "
                "laden oder eine vorhandene waehlen, analysieren und daraus "
                "eine vorbefuellte product.toml erzeugen.")
    ttk.Button(buttons, text="Verbindung testen", command=do_test).pack(
        side="left", padx=3)
    ttk.Button(buttons, text="Public Key anzeigen", command=do_pubkey).pack(
        side="left", padx=3)
    serverstand = ttk.Button(buttons, text="Serverstand abrufen",
                             command=do_serverstand)
    serverstand.pack(side="left", padx=3)
    mit_hinweis(serverstand,
                "Fragt ueber SSH ab, welche Produkte auf dem Depot liegen, "
                "mit Version und Datum. Setzt ein vorheriges Hochladen voraus.")
    liste_neu = ttk.Button(buttons, text="Liste neu lesen",
                           command=lambda: refresh_tree())
    liste_neu.pack(side="left", padx=3)
    mit_hinweis(liste_neu, "Liest die lokalen Produktverzeichnisse neu ein. "
                           "Ohne Serververbindung.")

    # Einzelschritte, nach Ort gruppiert
    state["step_buttons"] = {}
    for zeile, (gruppe, steps) in enumerate(STEP_GROUPS):
        ttk.Label(schritte, text=gruppe).grid(
            row=zeile, column=0, sticky="w", padx=(0, 10), pady=2)
        leiste = ttk.Frame(schritte)
        leiste.grid(row=zeile, column=1, sticky="w", pady=2)
        for step in steps:
            knopf = ttk.Button(leiste, text=STEP_LABELS[step],
                               command=lambda s=step: start([s]))
            knopf.pack(side="left", padx=3)
            mit_hinweis(knopf, STEP_HINTS[step])
            state["step_buttons"][step] = knopf

    # Ganzer Ablauf
    alles = ttk.Button(actions, text="Alles ausführen",
                       command=lambda: start(list(DEFAULT_STEPS)))
    alles.pack(side="left", padx=3)
    mit_hinweis(alles, "Führt nacheinander aus: " + ", ".join(
        STEP_LABELS[s] for s in DEFAULT_STEPS) + ".")

    alles_publish = ttk.Button(
        actions, text="Alles ausführen und einspielen",
        command=lambda: start(list(DEFAULT_STEPS) + ["publish"]))
    alles_publish.pack(side="left", padx=3)
    mit_hinweis(alles_publish,
                "Wie 'Alles ausführen', zusätzlich wird das Paket auf dem "
                "Depot eingespielt.")
    state["ablauf_buttons"] = [alles, alles_publish]

    protokoll = ttk.Button(actions, text="Protokoll speichern", command=save_log)
    protokoll.pack(side="right", padx=3)
    mit_hinweis(protokoll, "Schreibt den Inhalt des Protokollfensters nach "
                           "dist/panel-log.txt.")

    cancel_button = ttk.Button(actions, text="Abbrechen", command=do_cancel,
                               state="disabled")
    cancel_button.pack(side="right", padx=3)
    mit_hinweis(cancel_button, "Beendet den laufenden Unterprozess und bricht "
                               "die Kette ab.")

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

    refresh_tree()
    probe_environment()
    emit("opsi-Paketbau bereit.")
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
