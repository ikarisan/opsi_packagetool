#!/usr/bin/env python3
"""
panel_runner.py - was getan wird: die Schritte und ihre Ausfuehrung.

  Von URL laden -> Analysieren -> Hochladen -> Paket bauen ->
  Auf Depot einspielen -> Paket abholen

Der kopflose Kern des Panels, ohne jede Oberflaeche. Runner fuehrt die
Schritte aus und meldet jede Zeile an log(); ob die Zeilen in einem
Protokollfenster oder auf der Konsole landen, weiss er nicht. Deshalb
laesst sich derselbe Ablauf mit --cli automatisieren und im Fenster
anklicken, ohne dass es ihn zweimal gibt.

Was vorliegt - Produkte, Versionen, Projektname -, steht in
panel_status.py; das Fenster baut opsi_panel.py.
"""

import os
import re
import shlex
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fetch as fetch_mod        # noqa: E402
import logfile                   # noqa: E402
import ofwhttp                   # noqa: E402
import panel_status as status    # noqa: E402
import probe as probe_mod        # noqa: E402
import review as review_mod      # noqa: E402
import transport                 # noqa: E402
import versioncheck              # noqa: E402

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None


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
             "Adresse ([source] url) herunter - oder liest die aktuelle Adresse "
             "vorher von der Seite des Herstellers ab ([source] urlRegex). "
             "Danach läuft 'Analysieren' automatisch.\n\n"
             "Ausgegraut, wenn keines der gewählten Produkte eine "
             "Download-Adresse hat (Spalte URL: –).",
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
ONLY_SERVER = "@server:"

# Schritte, die ein lokales Produktverzeichnis brauchen. Fuer eine Zeile,
# die es nur auf dem Server gibt, sind sie sinnlos und werden ausgegraut.
NEEDS_LOCAL = ("fetch", "probe", "edit", "check", "sync", "build")

# Schritte, die auf diesem Rechner laufen. Runner.run fuehrt sie fuer alle
# Produkte aus, BEVOR hochgeladen wird - alles uebrige danach.
LOCAL_STEPS = ("fetch", "probe", "edit", "check")

# Schritte, die den Stand auf dem Server veraendern. Nach ihnen gleicht das
# Panel die Liste von selbst mit dem Server ab.
STEPS_TOUCHING_SERVER = ("sync", "build", "publish", "cleanup")


def server_sync_needed(steps, ok, server_may_have_changed=False):
    """
    Ob nach einem Lauf der Serverstand neu abgerufen wird: wenn einer der
    Schritte den Server moeglicherweise veraendert hat, auch bei Teilfehlern.
    Ohne das zeigten "Version Server" und "Version Depot"
    nach dem Einspielen weiter den alten Stand, und die Zeichen dazwischen
    behaupteten, es stuende noch etwas aus.
    """
    return (bool(ok) or server_may_have_changed) and any(
        step in STEPS_TOUCHING_SERVER for step in steps)


class Stopped(Exception):
    """Der Benutzer hat den ganzen Durchgang abgebrochen."""


class Skipped(Exception):
    """
    Der Benutzer hat nur dieses eine Produkt verworfen.

    Unterschied zu Stopped: dort endet der ganze Durchgang, hier geht es
    mit dem naechsten Produkt weiter. Wer bei einem von fuenf Produkten
    im Bestaetigungsfenster abbricht, meint selten alle fuenf.
    """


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


def _check_product_ids(products):
    invalid = [value for value in products
               if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", value)]
    if invalid:
        raise ValueError("Ungueltige Produkt-ID(s): " + ", ".join(invalid))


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
    _check_product_ids([product_id])

    product_prefix_value = status.product_prefix()
    _check_product_ids([product_prefix_value + product_id])
    build_dir = remote_root + "/build/" + product_id
    dist_prefix = remote_root + "/dist/" + product_prefix_value + product_id + "_"
    return (
        'rm -rf -- {build_dir} && '
        'for path in {dist_prefix}*; do '
        'if [ -e "$path" ]; then rm -rf -- "$path" || exit $?; fi; '
        'done'.format(build_dir=shlex.quote(build_dir), dist_prefix=shlex.quote(dist_prefix))
    )


def cleanup_command(products, remote_root):
    """Das Aufraeumen aller Produkte in EINEM Aufruf - siehe server_cleanup_command()."""
    return " && ".join(server_cleanup_command(p, remote_root) for p in products)


# Letzte Zeile von opsi-build.sh: welche Produkte geklappt haben.
RESULT_MARKER = "OFW-ERGEBNIS"


def server_command(remote_root, products, build, deploy, properties="keep",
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
    arguments = []
    if deploy:
        arguments.append("--publish" if build else "--only-publish")
        arguments += ["--properties", properties or "keep"]
        if depot:
            arguments += ["--depot", depot]
    if stop_on_error:
        arguments.append("--stop-on-error")
    arguments += list(products)
    return "cd {0} && bash bin/build/opsi-build.sh {1}".format(
        shlex.quote(remote_root), " ".join(shlex.quote(a) for a in arguments))


def read_result(output):
    """
    (erfolgreich, fehlgeschlagen) aus der Ergebniszeile von opsi-build.sh.

    None, wenn sie fehlt: dann ist das Skript vorher abgebrochen, oder auf
    dem Server liegt noch eine Fassung ohne diese Zeile.
    """
    for line in reversed((output or "").splitlines()):
        line = line.strip()
        if not line.startswith(RESULT_MARKER + " "):
            continue
        fields = {}
        for part in line.split()[1:]:
            name, _, value = part.partition("=")
            fields[name] = [p for p in value.split(",") if p]
        return fields.get("erfolgreich", []), fields.get("fehlgeschlagen", [])
    return None


# Reservierter Schluessel im Rueckgabewert von show_review(): kein
# Feld der product.toml, sondern die Protokollzeilen des Bildschreibens.
# Dasselbe Muster wie "dependency".
IMAGE_MESSAGES = "__bildmeldungen__"


# Werkzeugabgleich (siehe Runner.ensure_tools): die Server, auf denen die
# Skripte in dieser Sitzung schon stimmen, als "benutzer@host:pfad". Je
# Prozess und nicht je Runner - jeder Knopfdruck legt einen neuen Runner an.
_TOOLS_LOCK = threading.Lock()
_TOOLS_CURRENT = set()


def _tools_key(server):
    """Die Kennung eines Ziels fuer _TOOLS_CURRENT."""
    return "{0}:{1}".format(server.target, server.remote)


class Runner:
    def __init__(self, log=print, bump=False, properties="keep",
                 stop_on_error=False, review_hook=None, require_new_version=False,
                 tool_sync=False):
        """
        @param tool_sync True: vor der ersten Arbeit am Server gleicht der
                          Runner dort die Skripte ab (ensure_tools). Das
                          Panel setzt es; die Kommandozeile und alles, was nur
                          den Schluessel anzeigt oder die Verbindung pruefen
                          soll, laesst es aus.
        """
        self.log = log
        self.tool_sync = tool_sync
        self.bump = bump
        # Fuer "Ausstehendes -> Neue Herstellerversionen uebernehmen": hat
        # die frisch geladene Datei dieselbe Version wie vorher, wird das
        # Produkt uebersprungen - siehe step_probe().
        self.require_new_version = require_new_version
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
        self._newly_begun = set()
        self.stop_flag = threading.Event()
        self._server = None
        self._config = None
        self._synced = False
        self.server_may_have_changed = False
        self.completed_steps = {}
        self.unprocessed = []
        self.skipped = []

    # --- Hilfen ------------------------------------------------------

    def check_stop(self):
        if self.stop_flag.is_set():
            raise Stopped()

    @property
    def config(self):
        if self._config is None:
            self._config = ofwhttp.load_config()
        return self._config

    def server(self, tool_sync=None):
        """
        Der Server dieses Laufs - und, wenn der Runner es soll, mit den
        Skripten auf dem aktuellen Stand.

        Hier laeuft jeder Weg zum Server durch; deshalb sitzt der Werkzeug-
        abgleich hier und nicht beim Start des Panels: Wer nur Versionen
        prueft und Installer laedt, braucht den Server gar nicht - er kann in
        einem anderen Netz liegen. Der Abgleich beginnt mit dem ersten Zugriff
        und nur einmal je Sitzung und Ziel.

        @param tool_sync None: so, wie der Runner angelegt wurde; False:
                          nur das Objekt, ohne Verbindung (Verbindungstest,
                          Anzeige des Schluessels)
        @throws transport.TransportError wenn der Abgleich scheitert
        """
        if self._server is None:
            if not os.path.isfile(ofwhttp.CONFIG_PATH):
                raise transport.TransportError(
                    "Es gibt noch keine bin/win/config.toml.\n"
                    "Vorlage kopieren und ausfuellen:\n"
                    "    copy bin\\win\\config.example.toml bin\\win\\config.toml"
                )
            self._server = transport.Server(self.config)
        if self.tool_sync if tool_sync is None else tool_sync:
            self.ensure_tools(self._server)
        return self._server

    def ensure_tools(self, server):
        """
        Bringt die Skripte auf dem Server auf den Stand dieses Repositorys -
        bin/, common/, framework.toml, aber keine Produkte. Beim ersten
        Zugriff einer Sitzung auf diesen Server, danach nicht mehr.

        Warum ueberhaupt: "Paket bauen" und "Serverstand abrufen" fuehren
        Skripte aus diesem Repository auf dem Server aus. Liegt dort eine
        aeltere Fassung, laeuft sie stillschweigend - kein Fehler, nur ein
        falsches Ergebnis. Die Werkzeuge sind rund 1 MB gegenueber 1,2 GB
        unter products/, der Abgleich kostet also nichts.

        Gemeldet wird nur, wenn etwas uebertragen wurde. Scheitert der Abgleich,
        ist der Server nicht erreichbar oder nur halb beschrieben: dann
        wuerde die Arbeit, die ihn braucht, mit denselben Skripten laufen
        und still ein falsches Ergebnis liefern - deshalb eine Ausnahme statt
        eines stillen Weitermachens. Gemerkt wird nur ein Erfolg: der
        naechste Zugriff versucht es erneut.

        @param server das Objekt aus server()
        @throws transport.KeyProblem  Schluessel fehlt oder ist unbrauchbar
        @throws transport.TransportError sonst bei jedem Fehler des Abgleichs
        """
        key = _tools_key(server)
        with _TOOLS_LOCK:
            if key in _TOOLS_CURRENT:
                return
            self.check_stop()
            previous = logfile.set_action("toolsync")
            try:
                local = transport.tool_manifest()
                removed = server.read_tool_manifest()
                new, changed, dropped = transport.manifest_difference(local, removed)
                if new or changed or dropped:
                    # Erst uebertragen, dann melden. Andernfalls stuende bei
                    # einem Abbruch eine Meldung im Protokoll ueber etwas,
                    # das gar nicht stattgefunden hat.
                    server.sync_tools(log=lambda _line: None, manifest=local)
                    self.log("")
                    with logfile.block():
                        if not removed:
                            self.log("--- Server-Werkzeuge erstmalig uebertragen "
                                     "({0} Dateien)".format(len(local)))
                        else:
                            self.log("--- Server-Werkzeuge aktualisiert")
                            for path in changed:
                                self.log("    geaendert: " + path)
                            for path in new:
                                self.log("    neu      : " + path)
                            for path in dropped:
                                self.log("    entfaellt: " + path)
                    self.log("")
                _TOOLS_CURRENT.add(key)
            except transport.KeyProblem:
                raise
            except Exception as exc:  # noqa: BLE001
                raise transport.TransportError(
                    "Die Werkzeuge auf dem Server liessen sich nicht abgleichen: "
                    + str(exc)) from exc
            finally:
                logfile.set_action(previous)

    # --- Einzelschritte ----------------------------------------------

    def step_fetch(self, product_id):
        """Rueckgabe: Pfad der geladenen Datei, None ohne [source] url."""
        self.check_stop()
        self.log("--- " + STEP_LABELS["fetch"] + ": " + product_id)
        # Eine feste Adresse mit Versionsnummer laedt still die alte Datei,
        # sobald der Hersteller weiter ist. Das soll vorher dastehen, nicht
        # erst beim Vergleich der Versionen danach auffallen.
        warning = status.product_status(product_id).get("url_warning")
        if warning:
            self.log("  " + warning)
        try:
            return fetch_mod.fetch_product(product_id, cfg=self.config, log=self.log,
                                           remember=False,
                                           cancel=self.stop_flag.is_set)
        except ofwhttp.Cancelled:
            # "Stopp" waehrend des Ladens: die halbe Datei ist schon
            # entfernt, die bisherige steht unveraendert da.
            self.log("  Download abgebrochen - die bisherige Datei bleibt.")
            raise Stopped()

    def step_probe(self, product_id):
        self.check_stop()
        self.log("--- " + STEP_LABELS["probe"] + ": " + product_id)
        # Ein reines Dateipaket hat keinen Installer, aus dem sich etwas
        # lesen liesse. Das ist kein Fehler, sondern die Bauart - also
        # nicht analysieren, aber sehr wohl das Bestaetigungsfenster
        # zeigen: gerade dort werden Beschreibung und Abhaengigkeit
        # gepflegt, und ein Dateipaket ist der haeufigste Fall fuer eine
        # Abhaengigkeit ueberhaupt.
        if not review_mod.needs_installer(product_id):
            self.log("  Kein Installer in diesem Pakettyp - nichts auszulesen.")
            self.check_result_before_create(product_id, {}, {})
            return
        # Den bisherigen Stand sichern, bevor probe.json ueberschrieben
        # wird - erst der Vergleich beider Staende zeigt, was sich
        # geaendert hat.
        before = review_mod.load_probe(product_id)
        data, out_path = probe_mod.probe_product(product_id)
        self.log("  " + probe_mod.version_message(data))
        if data.get("version_from_name"):
            self.log("  Im Namen: {0}   [{1}]".format(
                data["version_from_name"], data["version_from_name_source"]))
        if data.get("product_code"):
            self.log("  Code    : " + data["product_code"])
        if data.get("features"):
            self.log("  Features: " + ", ".join(f["name"] for f in data["features"]))
        self.log("  geschrieben: " + out_path)

        self.skip_unchanged_version(product_id, before, data)
        self.check_result_before_create(product_id, data, before)

    def skip_unchanged_version(self, product_id, before, data):
        """
        Mit require_new_version: das Produkt ueberspringen, wenn die geladene
        Datei keine neue Version gebracht hat.

        Der Fall dahinter: Versionspruefung und Download sind sich nicht
        einig. Python 3.13 etwa meldete endoflife.date als 3.13.18, fuer
        Windows gab es aber nur 3.13.17 - jeder Lauf haette dieselbe Datei
        geladen, das Bestaetigungsfenster gezeigt und dasselbe Paket neu
        gebaut. Verglichen wird die Version der Installerdatei (probe.json
        vorher und nachher), nicht die Produktversion: steht eine feste
        [source] version, aendert die sich nie.

        Vor dem Bestaetigungsfenster, damit es gar nicht erst aufgeht.
        Ohne Version vorher oder nachher wird nichts entschieden. Genauer
        Textvergleich: beide Werte stammen aus derselben Auslese, und
        compare_versions() schnitte ein "-2" ab - zwei Herstellerbuilds
        "26.04-1" und "26.04-2" galten dann als gleich.

        @throws Skipped wenn die Version gleich geblieben ist
        """
        if not self.require_new_version:
            return
        old = str((before or {}).get("version") or "").strip()
        new = str((data or {}).get("version") or "").strip()
        if old and new and old == new:
            self.log("  Die geladene Datei hat weiterhin die Version " + new
                     + " - beim Hersteller gibt es keine neuere Datei zum Laden.")
            self.log("  Meldet die Versionspruefung trotzdem eine neuere Version, "
                     "passen Pruefadresse (checkUrl) und Download nicht zusammen: "
                     "Produkt -> Pruefadresse suchen ... bzw. Download-Adresse "
                     "einrichten ...")
            raise Skipped()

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
        data = review_mod.load_probe(product_id)
        if not data and review_mod.needs_installer(product_id):
            self.log("  Noch keine probe.json - die Felder zeigen nur, was in "
                     "product.toml steht. " + STEP_LABELS["probe"]
                     + " fuellt die Vorschlaege aus der Datei.")
        self.check_result_before_create(product_id, data, data, mode="bearbeiten")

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
        result = versioncheck.check(product_id, cfg=self.config)
        if result is None:
            self.log("--- {0}: {1} - keine [source] checkUrl hinterlegt.".format(
                STEP_LABELS["check"], product_id))
            return None
        if not result["url"]:
            # Nur eine Regel fuer die Download-Adresse, keine Pruefadresse.
            self.log("--- {0}: {1} - keine Versionsprüfung eingerichtet "
                     "(checkUrl), nur die Download-Adresse".format(
                         STEP_LABELS["check"], product_id))
        elif result["error"]:
            self.log("--- {0}: {1} - FEHLER".format(STEP_LABELS["check"], product_id))
            for line in result["error"].splitlines():
                self.log("    " + line)
            if result["version"]:
                self.log("    Zuletzt bekannt war: " + result["version"])
        else:
            self.log("--- {0}: {1} - Hersteller: {2}".format(
                STEP_LABELS["check"], product_id, result["version"]))
        # Die Download-Adresse wird mit ermittelt, wo es eine Regel gibt.
        # Ein Fehlschlag gehoert ins Protokoll - sonst stuende er nur als
        # Zeichen in der Spalte URL.
        if result.get("download_error"):
            self.log("    Download-Adresse nicht ermittelt:")
            for line in result["download_error"].splitlines():
                self.log("      " + line)
        elif "download_error" in result:
            self.log("    Download-Adresse: " + result.get("download_url", ""))
        lag = status.product_status(product_id).get("source_lag")
        if lag:
            self.log("    Hinweis: " + lag)
        return result

    def check_result_before_create(self, product_id, data, before, mode="analyse"):
        """
        Abgleich mit product.toml, dann dem Benutzer vorlegen.

        Eigene Methode, weil zwei Wege hierher fuehren: der normale nach
        dem Auslesen einer Installerdatei, und der eines Dateipakets, bei
        dem es nichts auszulesen gibt. Beide sollen dasselbe Fenster
        sehen.
        """
        version_before = review_mod.product_version(
            review_mod.load_toml(product_id), before)
        check_result = review_mod.collect(product_id, data, before)
        check_result["mode"] = mode
        # Eine neue Datei unter einer festgehaltenen Produktversion - siehe
        # status.fixed_version_hint(). Hier und nicht in review.collect():
        # die Herstellerversion und ihr Vergleich gehoeren zum Panel.
        source = status.load_source(product_id)
        installer = os.path.join(status.ROOT, "products", product_id,
                                 str(source.get("installer") or "").replace("/", os.sep))
        hint, suggestion = status.fixed_version_hint(
            source, before, data,
            status.current_check(source, versioncheck.read(product_id)),
            os.path.getmtime(installer) if os.path.isfile(installer) else None)
        if hint:
            check_result["findings"].append({"level": review_mod.WARNING, "text": hint})
            review_mod.version_suggestion_set_value(check_result["fields"], suggestion)
        review_mod.log_report(check_result, self.log)
        if not check_result["findings"]:
            self.log("  Abgleich mit product.toml: nichts zu bemerken.")

        if self.review_hook is None:
            self.package_version_new_begin(product_id, version_before, data)
            return
        changed = self.review_hook(check_result)
        if changed is None:          # verworfen
            raise Skipped()
        for line in changed.pop(IMAGE_MESSAGES, []):
            self.log(line)
        if changed:
            self.log("  in product.toml uebernommen:")
            review_mod.write_changes(product_id, changed, self.log)
        self.package_version_new_begin(product_id, version_before, data,
                                       explicit="package.version" in changed)

    def package_version_new_begin(self, product_id, version_before, probe,
                                  explicit=False):
        """
        Hat sich die Produktversion geaendert - durch eine neue Datei oder
        ein geaendertes [source] version -, beginnt die Paketversion
        wieder bei 1. Eine im Fenster ausdruecklich eingetragene
        Paketversion bleibt stehen.
        """
        version_now = review_mod.product_version(
            review_mod.load_toml(product_id), probe)
        if not version_before or not version_now or version_before == version_now:
            return
        self._newly_begun.add(product_id)
        if explicit:
            return
        path = os.path.join(status.ROOT, "products", product_id, "product.toml")
        with open(path, "rb") as handle:
            previous = tomllib.load(handle).get("package", {}).get("version")
        if previous == 1:
            return
        review_mod.set_value(path, "package", "version", 1, kind="zahl")
        self.log("  Paketversion {0} -> 1: neue Produktversion {1} (bisher {2}).".format(
            previous, version_now, version_before))

    def step_sync(self, products=None):
        """Laeuft je Durchgang nur einmal, das Repository ist gemeinsam."""
        self.check_stop()
        if self._synced:
            self.log("--- " + STEP_LABELS["sync"] + ": in diesem Durchgang bereits erledigt")
            return
        # Ohne eigenen Werkzeugabgleich: ein Hochladen uebertraegt die
        # Werkzeuge ohnehin mit (siehe Server.sync_up) - sie zweimal zu
        # schicken waere nur ein zweiter Verbindungsaufbau.
        server = self.server(tool_sync=False)
        self.log("--- " + STEP_LABELS["sync"] + " nach {0}:{1}  ({2})".format(
            server.target, server.remote, transport.mode_description(server.mode)))
        server.sync_up(log=self.log, products=products)
        self._synced = True
        with _TOOLS_LOCK:
            _TOOLS_CURRENT.add(_tools_key(server))

    # Die Serverschritte arbeiten je Phase fuer ALLE Produkte in einer
    # Verbindung. Frueher waren es bis zu vier Verbindungen je Produkt -
    # bauen, einspielen, auflisten, abholen -, jede mit eigener Anmeldung.

    def step_server(self, products, build, deploy):
        """
        Bauen und/oder Einspielen fuer alle Produkte in EINER Verbindung.
        Rueckgabe: die Produkte, die geklappt haben.
        """
        server = self.server()
        what = [STEP_LABELS[s] for s, at in (("build", build), ("publish", deploy))
               if at]
        self.log("")
        self.log("--- " + " und ".join(what) + ": " + ", ".join(products))
        # Bewusst ohne --bump: die Paketversion ist zu diesem Zeitpunkt
        # schon lokal erhoeht und hochgeladen, siehe stand.bump_package_version().
        command = server_command(server.remote, products, build, deploy,
                               self.properties, server.depot, self.stop_on_error)
        # Einige Versionen von opsi-package-manager initialisieren curses
        # auch im Batch-Betrieb und brauchen dafuer ein TTY.
        code, output = server.ssh(command, log=self.log, check=False, tty=deploy)
        result = read_result(output)
        if result is None:
            raise transport.TransportError(
                "opsi-build.sh hat keine Ergebniszeile geliefert (Rueckgabewert "
                "{0}). Entweder ist es vorher abgebrochen - der Grund steht "
                "darueber -, oder auf dem Server liegt noch die alte Fassung: "
                "einmal '{1}' ausfuehren.".format(code, STEP_LABELS["sync"]))
        successful, failed = result
        open_items = [p for p in products if p not in successful and p not in failed]
        if open_items:
            self.log("Nicht mehr bearbeitet: " + ", ".join(open_items))
            self.unprocessed.extend(p for p in open_items if p not in self.unprocessed)
        return [p for p in products if p in successful]

    def step_retrieve(self, products):
        """Holt die Pakete aller Produkte in EINER Verbindung zurueck."""
        server = self.server()
        dest = status.dist_directory(self.config)
        self.log("")
        self.log("--- " + STEP_LABELS["retrieve"] + ": " + ", ".join(products)
                 + " -> " + dest)
        fetched = server.fetch_packages_many(products, dest, log=self.log)
        complete = [p for p in products
                    if any(name.endswith(".opsi") for name in fetched.get(p, []))]
        missing = [p for p in products if p not in complete]
        if missing:
            self.log("Kein fertiges Paket auf dem Server fuer: " + ", ".join(missing)
                     + " - wurde '" + STEP_LABELS["build"] + "' schon ausgefuehrt?")
        return complete

    def step_cleanup(self, products):
        """Raeumt die Server-Artefakte aller Produkte in EINER Verbindung auf."""
        server = self.server()
        self.log("")
        self.log("--- " + display_step_label("cleanup") + ": " + ", ".join(products))
        server.ssh(cleanup_command(products, server.remote), log=self.log)
        return list(products)

    def _phase(self, products, task, changes_server=False):
        """
        Eine Serverphase fuer alle Produkte.
        Rueckgabe: (erfolgreiche Produkte, ganzen Lauf abbrechen)
        """
        try:
            self.check_stop()
            if changes_server:
                self.server_may_have_changed = True
            successful = task(products)
        except Stopped:
            self.log("Abgebrochen.")
            return [], True
        except Exception as exc:  # noqa: BLE001
            self.log("")
            self.log("FEHLER: " + str(exc))
            successful = []
        if self.stop_flag.is_set():
            self.log("Abgebrochen.")
            return successful, True
        if self.stop_on_error and len(successful) < len(products):
            self.log("Abbruch, weil 'bei Fehler ganz abbrechen' gesetzt ist.")
            return successful, True
        return successful, False

    # --- Ablauf ------------------------------------------------------

    def run(self, products, steps):
        """
        Fuehrt steps fuer jedes Produkt aus.
        Rueckgabe: (erfolgreiche, fehlgeschlagene). Bewusst uebersprungene
        Produkte stehen getrennt in self.skipped und laufen nicht weiter.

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
        _check_product_ids(products)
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
        bump = self.bump and "sync" in steps

        self._synced = False
        self.server_may_have_changed = False
        self.completed_steps = {}
        self.unprocessed = []
        self.skipped = []
        started = time.time()
        with logfile.block():
            self.log("=" * 67)
            self.log("Schritte: " + ", ".join(display_step_label(s) for s in steps))
            self.log("Produkte: " + ", ".join(products))
            self.log("=" * 67)
        if self.bump and not bump:
            self.log("Hinweis: 'Paketversion beim Hochladen erhoehen' wirkt beim "
                     + STEP_LABELS["sync"] + ". Ohne diesen Schritt bleibt die "
                     "Paketversion, wie sie ist - gebaut wird der zuletzt "
                     "hochgeladene Stand.")

        def is_local(product_id):
            return os.path.isfile(
                os.path.join(status.ROOT, "products", product_id, "product.toml"))

        local = [s for s in steps if s in LOCAL_STEPS]
        removed = [s for s in steps if s not in LOCAL_STEPS and s != "sync"]
        ok, failed = [], []
        cancelled = False
        visited = []
        local_successes = []

        # --- 1. auf diesem Rechner -----------------------------------
        for product_id in products:
            visited.append(product_id)
            if not is_local(product_id):
                # Zweite Absicherung neben dem Ausgrauen in der Oberflaeche:
                # ohne lokales Produktverzeichnis sind die meisten Schritte
                # gegenstandslos. Das betrifft auch den kopflosen Betrieb.
                open_items = [s for s in steps if s in NEEDS_LOCAL]
                if open_items:
                    self.log("Kein lokales Produktverzeichnis products/"
                             + product_id + "/ - folgende Schritte entfallen: "
                             + ", ".join(STEP_LABELS[s] for s in open_items))
                continue
            if not local and not bump:
                continue
            with logfile.product(product_id):
                self._header(product_id, "auf diesem Rechner")
                success, cancelled = self._execute(product_id, local, bump)
            if success:
                local_successes.append(product_id)
            if not success and product_id not in self.skipped:
                failed.append(product_id)
            if cancelled:
                break

        remaining = [p for p in products if p not in failed and p not in self.skipped]
        if cancelled:
            self.unprocessed = [p for p in products if p not in visited]
            if not removed and "sync" not in steps:
                ok = local_successes
            return self._finish(started, ok, failed)

        # --- 2. einmal hochladen -------------------------------------
        # Gilt fuer das ganze Repository, deshalb nicht je Produkt.
        if "sync" in steps and any(is_local(p) for p in remaining):
            try:
                with logfile.action("sync"):
                    self.check_stop()
                    self.server_may_have_changed = True
                    self.step_sync([p for p in remaining if is_local(p)])
                    for product_id in remaining:
                        if is_local(product_id):
                            self.completed_steps.setdefault(product_id, []).append("sync")
            except Stopped:
                self.log("Abgebrochen.")
                return self._finish(started, ok, failed + remaining)
            except Exception as exc:  # noqa: BLE001
                self.log("FEHLER beim Sync: " + str(exc))
                self.log("Ohne Hochladen haben Bauen und Einspielen keinen Sinn - Abbruch.")
                return self._finish(started, ok, failed + remaining)

        # --- 3. auf dem Server ---------------------------------------
        # Je Phase EINE Verbindung fuer alle Produkte.
        involved = []
        for product_id in remaining:
            if is_local(product_id) or [s for s in removed if s not in NEEDS_LOCAL]:
                involved.append(product_id)
            else:
                self.log("Nichts zu tun fuer " + product_id + ".")
        success = {p: True for p in involved}

        def still_included():
            return [p for p in involved if success[p]]

        def record(products, successful, completed=()):
            for p in products:
                if p not in successful:
                    success[p] = False
                else:
                    self.completed_steps.setdefault(p, []).extend(completed)

        build, deploy = "build" in removed, "publish" in removed
        if build or deploy:
            target = [p for p in still_included() if is_local(p) or not build]
            without = [p for p in still_included() if p not in target]
            if without:
                self.log("Ohne lokales Produktverzeichnis wird nicht gebaut und "
                         "damit auch nicht eingespielt: " + ", ".join(without))
                record(without, [])
            if target:
                with logfile.action("publish" if deploy else "build"):
                    successful, cancelled = self._phase(
                        target,
                        lambda products: self.step_server(products, build, deploy),
                        changes_server=True)
                record(target, successful,
                       [s for s in ("build", "publish") if s in removed])

        for step, task in (("retrieve", self.step_retrieve),
                              ("cleanup", self.step_cleanup)):
            if step not in removed or not still_included():
                continue
            if cancelled:
                # Wer diese Phase nicht mehr erreicht, hat nicht alles hinter sich.
                record(still_included(), [])
                continue
            target = still_included()
            with logfile.action(step):
                successful, cancelled = self._phase(
                    target, task, changes_server=step == "cleanup")
            record(target, successful, [step])

        ok = [p for p in involved if success[p]]
        failed += [p for p in involved if not success[p] and p not in self.unprocessed]
        return self._finish(started, ok, failed)

    def _header(self, product_id, where):
        self.log("")
        # Der Rahmen ist EINE Meldung - im Protokoll steht er als ein
        # Satz mit Folgezeilen, statt dreimal mit demselben Kopf.
        with logfile.block():
            self.log("#" * 67)
            self.log("# " + product_id + "   (" + where + ")")
            self.log("#" * 67)

    def _execute(self, product_id, steps, bump=False):
        """
        Fuehrt die Schritte fuer ein Produkt aus.
        Rueckgabe: (erfolgreich, ganzer Lauf abbrechen)
        """
        try:
            for step in steps:
                # Der Schrittname ist zugleich die Kennung im Protokoll:
                # dieselben Namen wie bei --steps, keine zweite Liste, die
                # gepflegt werden will.
                with logfile.action(step):
                    result = getattr(self, "step_" + step)(product_id)
                self.completed_steps.setdefault(product_id, []).append(step)
                # Eine frisch geladene Datei ist ohne Analysieren nicht zu
                # bauen - probe.json passte nicht mehr, und der Build bricht
                # ab. Deshalb gleich hinterher, wenn wirklich eine Datei
                # kam (ohne [source] url liefert "Von URL laden" nichts) und
                # "Analysieren" nicht ohnehin schon zu den Schritten gehoert.
                if step == "fetch" and result and "probe" not in steps:
                    with logfile.action("probe"):
                        self.log("  Datei geladen - " + STEP_LABELS["probe"]
                                 + " laeuft automatisch.")
                        self.step_probe(product_id)
                        self.completed_steps.setdefault(product_id, []).append("probe")
            # Erst nach Laden und Analysieren: wer im Bestaetigungsfenster
            # verwirft, bekommt auch keine neue Paketversion.
            if bump and product_id in self._newly_begun:
                self.log("--- Paketversion bleibt bei 1: neue Produktversion, "
                         "'Paketversion beim Hochladen erhoehen' entfaellt.")
            elif bump:
                self.check_stop()
                self.log("--- Paketversion erhoehen: " + product_id)
                status.bump_package_version(product_id, log=self.log)
            return True, False
        except Skipped:
            if product_id not in self.skipped:
                self.skipped.append(product_id)
            self.log("Bewusst uebersprungen - keine weiteren Schritte fuer dieses Produkt.")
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

    def _finish(self, started, ok, failed):
        """Schlusszeile ins Protokoll; Rueckgabe wie run()."""
        seconds = int(time.time() - started)
        self.log("")
        with logfile.block():
            for product_id, steps in self.completed_steps.items():
                if product_id not in ok and steps:
                    self.log("Teilschritte abgeschlossen fuer " + product_id + ": "
                             + ", ".join(display_step_label(s) for s in steps))
            if self.unprocessed:
                self.log("Nicht mehr bearbeitet: " + ", ".join(self.unprocessed))
            self.log("=" * 67)
            self.log("Fertig nach {0} s: {1} erfolgreich{2}, {3} fehlgeschlagen{4}, "
                     "{5} uebersprungen{6}, {7} nicht bearbeitet"
                     .format(
                         seconds, len(ok), " (" + ", ".join(ok) + ")" if ok else "",
                         len(failed),
                         " (" + ", ".join(failed) + ")" if failed else "",
                         len(self.skipped),
                         " (" + ", ".join(self.skipped) + ")" if self.skipped else "",
                         len(self.unprocessed)))
            self.log("=" * 67)
        if failed:
            self.log("FEHLER: Lauf mit fehlgeschlagenen Produkten abgeschlossen.")
        elif self.unprocessed:
            self.log("WARNUNG: Lauf beendet, nicht alle Produkte wurden bearbeitet.")
        elif self.skipped:
            self.log("Hinweis: Lauf mit bewusst uebersprungenen Produkten abgeschlossen.")
        elif ok:
            self.log("OK: Lauf erfolgreich abgeschlossen.")
        return ok, failed


# Werte fuer opsi-package-manager -p beim Einspielen - laut
# "opsi-package-manager --help":
#   keep    = keep depot defaults (default)
#   package = use defaults from package
# Es geht um die Vorgabewerte der Properties auf dem Depot; Werte, die in
# configed einem Client oder einer Gruppe gegeben wurden, bleiben in jedem
# Fall. "ask" oeffnet einen Dialog und taugt ueber SSH ohne Terminal
# nicht - deshalb fehlt es hier. Bis Stand 16fd22c stand hier "default",
# das opsi-package-manager nicht kennt.
PROPERTIES_MODES = ("keep", "package")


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
            if properties not in PROPERTIES_MODES:
                sys.stderr.write("--properties kennt nur: " + ", ".join(PROPERTIES_MODES)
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
        products = status.list_products()
    if not products:
        sys.stderr.write(
            "Kein Produkt angegeben. --products <id[,id]> oder --all verwenden.\n")
        return 2
    try:
        _check_product_ids(products)
    except ValueError as exc:
        sys.stderr.write(str(exc) + "\n")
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

    # Die Ausgabe geht weiter auf die Konsole UND ins Protokoll. Beim
    # Start ueber opsi_panel.pyw liegt stdout auf os.devnull, und eine
    # geplante Aufgabe hat ohnehin niemanden, der zusieht - ohne die
    # Datei bliebe von einem naechtlichen Lauf nichts uebrig.
    def report(line):
        print(line, flush=True)
        logfile.write(line)
        logfile.report_notices(sys.stderr)

    with logfile.action("cli"):
        runner = Runner(log=report, bump=bump,
                        properties=properties, stop_on_error=stop_on_error)
        _ok, failed = runner.run(products, steps)
    logfile.report_notices(sys.stderr)
    return 1 if failed or runner.unprocessed or runner.skipped else 0
