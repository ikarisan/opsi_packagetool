#!/usr/bin/env python3
"""
transport.py - Uebertragung zwischen Windows-Arbeitsplatz und
opsi-Server, sowie Ausfuehrung von Befehlen auf dem Server.

Zwei Wege, beim Start automatisch erkannt:
  1. rsync ueber WSL  - Delta-Abgleich, deutlich schneller beim
     wiederholten Uebertragen waehrend der Entwicklung
  2. scp/ssh aus %WINDIR%\\System32\\OpenSSH - ohne Zusatzinstallation

Die Anmeldung laeuft immer ueber einen SSH-Public-Key. BatchMode=yes
und PasswordAuthentication=no sind nicht verhandelbar: eine GUI hat
kein TTY, ohne diese Optionen wuerde ssh unsichtbar auf eine
Passworteingabe warten und die Aktion scheinbar haengen.
"""

import hashlib
import ipaddress
import io
import json
import os
import posixpath
import re
import shutil
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Achtung bei der Unterscheidung: "build" und "dist" duerfen NUR auf
# oberster Ebene ausgeschlossen werden. Ein unverankertes --exclude build
# wuerde auch bin/build/ treffen - und damit ausgerechnet das
# Build-Skript nicht auf den Server uebertragen.
#
# "logs" steht aus einem anderen Grund hier: die Protokolle des Panels
# sind rechnerbezogen und gehen den Server nichts an. Ohne den Eintrag
# wanderten sie bei jedem vollstaendigen Hochladen mit.
ROOT_EXCLUDES = ("build", "dist", "logs")
ANY_EXCLUDES = (".git", "__pycache__", ".vscode", ".pytest_cache")
WORK_PREFIXES = (".ofw-edit-", ".ofw-build-", ".ofw-msu-", ".ofw-copy-", ".ofw-fetch-",
                 ".ofw-sync-")
EXCLUDES = ROOT_EXCLUDES + ANY_EXCLUDES

# --- Werkzeuge auf dem Server ----------------------------------------
#
# Was der Server ausfuehrt oder beim Bauen einliest - ohne die Produkte.
# Rund 1 MB in gut 20 Dateien, gegenueber 1,2 GB unter products/.
# Deshalb laesst sich das bei jedem Start abgleichen, waehrend das
# vollstaendige Hochladen ein bewusster Schritt bleibt.
#
# framework.local.toml gehoert dazu, obwohl sie nicht versioniert ist: Sie
# ueberschreibt das Praefix, und gebaut wird auf dem Server. Fehlt sie
# lokal, faellt sie dort beim naechsten Abgleich ebenfalls weg.
TOOL_PATHS = ("bin", "common", "framework.toml", "framework.local.toml",
              "conf/framework.toml", "conf/framework.local.toml")

# Merkzettel im Wurzelverzeichnis auf dem Server: welche Fassung der
# Werkzeuge dort zuletzt abgelegt wurde. Er gehoert dem Server und liegt
# nicht im Repository. Er reist im Archiv bzw. als zweite rsync-Quelle mit.
TOOL_STAMP = ".ofw-tools.json"
ARCHIVE_RECEIVER = ".ofw-archive-receiver.py"
ARCHIVE_PLAN = ".ofw-archive-plan.json"
ARCHIVE_BOOTSTRAP = """
import gzip, json, sys, tarfile
with gzip.GzipFile(fileobj=sys.stdin.buffer, mode="rb") as stream:
    with tarfile.open(fileobj=stream, mode="r|") as archive:
        first = archive.next()
        if first is None or first.name != ".ofw-archive-receiver.py" or not first.isfile() or first.size > 65536:
            raise ValueError("Archivempfaenger fehlt oder ist ungueltig.")
        source = archive.extractfile(first)
        if source is None:
            raise ValueError("Archivempfaenger ist nicht lesbar.")
        namespace = {"__name__": "ofw_archive_receiver"}
        exec(compile(source.read(), first.name, "exec"), namespace)
        result = namespace["receive"](archive, sys.argv[1])
        print("Archivabgleich abgeschlossen: " + json.dumps(result, sort_keys=True))
"""


def _excluded_component(name):
    return name in ANY_EXCLUDES or name.startswith(WORK_PREFIXES)


def _tool_relevant(rel_path):
    """Ob eine Datei zu den Werkzeugen zaehlt."""
    parts = rel_path.replace("\\", "/").split("/")
    if any(_excluded_component(part) for part in parts):
        return False
    if parts[-1].endswith(".pyc"):
        return False
    # Die lokalen Zugangsdaten bleiben lokal - sie gehen den Server
    # nichts an und wuerden den Vergleich bei jeder Aenderung ausloesen.
    if rel_path.replace("\\", "/") == "conf/config.toml" or (
            parts[-1] == "config.toml" and "win" in parts):
        return False
    return True


def tool_manifest(root=None):
    """
    Fingerabdruck der Werkzeuge: {relativer Pfad: sha256}.

    Dient dem Vergleich mit dem, was auf dem Server liegt. Ueber den
    Inhalt statt ueber Zeitstempel, weil ein Auschecken aus git die
    Zeitstempel neu setzt und sonst bei jedem Start etwas uebertragen
    wuerde, obwohl sich nichts geaendert hat.
    """
    base = root or ROOT
    manifest = {}
    for entry in TOOL_PATHS:
        path = os.path.join(base, entry)
        if os.path.isfile(path):
            with open(path, "rb") as handle:
                manifest[entry] = hashlib.sha256(handle.read()).hexdigest()
            continue
        for dirpath, directories, names in os.walk(path):
            directories[:] = [v for v in directories if not _excluded_component(v)]
            for name in names:
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, base).replace(os.sep, "/")
                if not _tool_relevant(rel):
                    continue
                with open(full, "rb") as handle:
                    manifest[rel] = hashlib.sha256(handle.read()).hexdigest()
    return manifest


def manifest_difference(local, removed):
    """
    Rueckgabe: (neu, geaendert, entfallen) - jeweils sortierte Pfadlisten.
    Ein leeres removed-Manifest bedeutet "dort ist noch nichts".
    """
    new = sorted(p for p in local if p not in removed)
    changed = sorted(p for p in local
                       if p in removed and local[p] != removed[p])
    dropped = sorted(p for p in removed if p not in local)
    return new, changed, dropped


SSH_OPTIONS = (
    "-o", "BatchMode=yes",
    "-o", "PasswordAuthentication=no",
    "-o", "StrictHostKeyChecking=accept-new",
    "-o", "ConnectTimeout=15",
)

NO_WINDOW = 0
if sys.platform == "win32":
    NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class TransportError(Exception):
    pass


class KeyProblem(TransportError):
    """
    Der private Schluessel fehlt oder ist so nicht benutzbar. Ein
    Einrichtungsfehler, kein Netzproblem - deshalb eigens unterscheidbar:
    der Werkzeugabgleich beim Start schweigt zu einem nicht erreichbaren
    Server, zu diesem Fehler aber nicht.
    """


# Ergebnis von Server.key_problem(): ob ssh den privaten Schluessel ohne
# Eingabe benutzen kann, und wenn nicht, warum.
KEY_OK = "ok"
KEY_PERMISSIONS = "permissions"
KEY_ENCRYPTED = "encrypted"
KEY_UNREADABLE = "unreadable"

# So meldet OpenSSH (sshkey_perm_ok) einen Schluessel mit zu offenen
# Rechten - unter Linux und mit OpenSSH fuer Windows. Alle Varianten,
# weil sich die Wortwahl zwischen den Versionen unterscheidet.
_PERMISSION_MARKERS = ("unprotected private key file", "bad permissions",
                       "are too open")


def classify_key_check(returncode, output):
    """
    Ordnet das Ergebnis von "ssh-keygen -y -P '' -f <schluessel>" ein.

    Zu offene Rechte werden zuerst geprueft: ssh-keygen bricht dann ab,
    bevor es die Passphrase ueberhaupt versucht, und der Rueckgabewert ist
    derselbe wie bei einer falschen Passphrase (255).

    @param returncode Rueckgabewert von ssh-keygen
    @param output     dessen Fehlerausgabe
    @return KEY_OK, KEY_PERMISSIONS, KEY_ENCRYPTED oder KEY_UNREADABLE
    """
    lowered = (output or "").lower()
    if any(marker in lowered for marker in _PERMISSION_MARKERS):
        return KEY_PERMISSIONS
    if returncode == 0:
        return KEY_OK
    if "passphrase" in lowered:
        return KEY_ENCRYPTED
    return KEY_UNREADABLE


# So viele Zeilen der Ausgabe nennt eine Fehlermeldung von run().
ERROR_TAIL_LINES = 8

# Rueckgabewert von ssh, wenn ssh selbst scheitert - Verbindung, Anmeldung,
# Schluessel. Ein Befehl auf dem Server meldet seinen eigenen Wert, und
# "cat" kommt nie auf 255.
SSH_FAILED = 255


# Der gerade laufende Unterprozess, damit die Oberflaeche ihn abbrechen
# kann. Es laeuft immer hoechstens einer.
CURRENT = None


# ANSI-/VT100-Sequenzen (Farben, Cursorbewegung, Bildschirmmodi) aus
# TTY-Ausgaben entfernen, damit Panel-Logs lesbar bleiben.
ANSI_ESCAPE_RE = re.compile(
    r"\x1B(?:"
    r"\[[0-?]*[ -/]*[@-~]|"          # CSI
    r"\][^\x07\x1B]*(?:\x07|\x1B\\)|"  # OSC
    r"[PX^_].*?\x1B\\|"             # DCS/PM/APC/SOS
    r"[\(\)][0-2A-B]|"               # Zeichensatz-Umschaltung, z.B. ESC(B
    r"[@-Z\\-_]"                     # 2-Zeichen-Sequenzen
    r")"
)


def sanitize_terminal_text(text):
    """Entfernt ANSI-Sequenzen und nicht druckbare Steuerzeichen."""
    if not text:
        return ""
    cleaned = ANSI_ESCAPE_RE.sub("", text)
    # Falls Escape-Sequenzen zeilenweise zerlegt wurden, koennen nackte
    # ISO-2022-Reste wie "(B" im Text stehen bleiben.
    for artifact in ("(B", ")B", "(0", ")0"):
        cleaned = cleaned.replace(artifact, "")
    # C0-Steuerzeichen entfernen; Tab behalten, weil es in Textausgaben
    # gelegentlich zur Ausrichtung genutzt wird.
    return "".join(ch for ch in cleaned if ch == "\t" or ord(ch) >= 32)


def cancel_current():
    """Bricht den laufenden Unterprozess ab. Gibt True zurueck, wenn einer lief."""
    proc = CURRENT
    if proc is None or proc.poll() is not None:
        return False
    try:
        proc.terminate()
    except OSError:
        return False
    return True


# ---------------------------------------------------------------------
# Prozessausfuehrung mit laufender Ausgabe
# ---------------------------------------------------------------------

def run(cmd, log=print, cwd=None, check=True, stdin_path=None):
    """
    Fuehrt cmd aus und gibt jede Zeile sofort an log weiter, damit die
    Oberflaeche waehrend eines langen Builds nicht stumm bleibt.

    stdin_path: eine Datei als Standardeingabe. So wandert ein Archiv
    ueber dieselbe SSH-Verbindung, die es auf dem Server auspackt.

    Rueckgabe: (returncode, gesammelte Ausgabe)
    """
    log("$ " + " ".join(str(part) for part in cmd))
    input_field = open(stdin_path, "rb") if stdin_path else None
    try:
        proc = subprocess.Popen(
            cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=input_field if input_field is not None else subprocess.DEVNULL,
            text=True, encoding="utf-8",
            errors="replace", bufsize=1, creationflags=NO_WINDOW,
        )
    except FileNotFoundError:
        if input_field is not None:
            input_field.close()
        raise TransportError("Programm nicht gefunden: " + str(cmd[0]))

    global CURRENT
    CURRENT = proc
    collected = []
    try:
        for line in proc.stdout:
            line = line.rstrip("\n")
            line = sanitize_terminal_text(line)
            collected.append(line)
            log(line)
        proc.wait()
    finally:
        CURRENT = None
        if input_field is not None:
            input_field.close()
    if check and proc.returncode != 0:
        # Die letzten Zeilen mitgeben: Wer log verwirft (etwa der
        # Werkzeugabgleich beim Start), saehe sonst nur den Rueckgabewert
        # und nicht, was ssh dazu gesagt hat.
        tail = [line for line in collected if line.strip()][-ERROR_TAIL_LINES:]
        raise TransportError(
            "Der Befehl endete mit Rueckgabewert {0}: {1}".format(
                proc.returncode, " ".join(str(p) for p in cmd))
            + ("\nLetzte Ausgabe:\n    " + "\n    ".join(tail) if tail else "")
        )
    return proc.returncode, "\n".join(collected)


# ---------------------------------------------------------------------
# Erkennung
# ---------------------------------------------------------------------

def _quiet(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=25,
                              stdin=subprocess.DEVNULL,
                              creationflags=NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def detect_mode():
    """Liefert 'rsync', 'scp' oder ''."""
    if shutil.which("wsl") and _quiet(["wsl", "-e", "rsync", "--version"]):
        return "rsync"
    if shutil.which("ssh") and shutil.which("scp"):
        return "scp"
    return ""


def mode_description(mode):
    if mode == "rsync":
        return "rsync ueber WSL (Delta-Abgleich)"
    if mode == "scp":
        return "scp/ssh (vollstaendige Uebertragung)"
    return ("kein Uebertragungsweg gefunden - entweder WSL mit rsync "
            "installieren oder den OpenSSH-Client von Windows aktivieren")


def to_wsl_path(win_path):
    out = subprocess.run(["wsl", "wslpath", "-a", win_path.replace("\\", "/")],
                         capture_output=True, text=True, timeout=25,
                         stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if out.returncode != 0:
        raise TransportError("wslpath konnte den Pfad nicht umsetzen: " + win_path)
    return out.stdout.strip()


# ---------------------------------------------------------------------
# Archive fuer das Uebertragen in einer Verbindung
# ---------------------------------------------------------------------

# Was beim Abholen zurueckkommt.
PACKAGE_EXTENSIONS = (".opsi", ".opsi.md5", ".opsi.zsync")


def _repo_filter(wanted):
    def skip(info):
        parts = info.name.split("/")
        # ANY_EXCLUDES gelten ueberall, ROOT_EXCLUDES nur ganz oben -
        # sonst faellt bin/build/ mit heraus.
        if any(_excluded_component(part) for part in parts):
            return None
        if parts[0] in ROOT_EXCLUDES:
            return None
        if info.name == "conf/config.toml" or (
                parts[-1] == "config.toml" and "win" in parts):
            return None  # lokale Zugangsdaten bleiben lokal
        if parts[0] in ("bin", "common") and parts[-1].endswith(".pyc"):
            return None
        if len(parts) > 1 and parts[0] == "products" and parts[1] not in wanted:
            return None
        return info
    return skip


def _add_json(tar, name, data):
    content = json.dumps(data, sort_keys=True).encode("utf-8")
    info = tarfile.TarInfo(name)
    info.size = len(content)
    info.mtime = time.time()
    tar.addfile(info, io.BytesIO(content))


def _archive_header(tar, scope, products=(), full=False):
    receiver = os.path.join(os.path.dirname(__file__), "..", "build", "archive_sync.py")
    tar.add(receiver, arcname=ARCHIVE_RECEIVER, recursive=False)
    _add_json(tar, ARCHIVE_PLAN, {
        "version": 1, "scope": scope, "products": sorted(products), "full": full,
    })


def _append_staging(tar, manifest):
    """Merkzettel zuletzt; der Empfaenger prueft ihn vor dem Bestandscommit."""
    _add_json(tar, TOOL_STAMP, manifest)


def pack_repository(archive, wanted=None, manifest=None, root=None):
    """Das Repository als tar.gz fuer das Hochladen per scp, Merkzettel zuletzt."""
    root = root or ROOT
    selected = set(wanted or [])
    full = not selected
    if full:
        products = os.path.join(root, "products")
        if os.path.isdir(products):
            selected = {entry.name for entry in os.scandir(products)
                        if entry.is_dir() and not _excluded_component(entry.name)}
    for product in selected:
        path = os.path.join(root, "products", product)
        if (not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", product)
                or os.path.islink(path) or not os.path.isdir(path)):
            raise TransportError("Ungueltige oder fehlende Produktquelle fuer Archivabgleich: " + product)
    filter_ = _repo_filter(selected)
    manifest = manifest if manifest is not None else tool_manifest(root)
    # Nur schwach komprimieren: Installer sind bereits gepackt, hoehere
    # Stufen kosten viel Zeit und bringen nichts.
    with tarfile.open(archive, "w:gz", compresslevel=1) as tar:
        _archive_header(tar, "repository", selected, full)
        for entry in sorted(os.listdir(root)):
            if (entry in ROOT_EXCLUDES or entry in ANY_EXCLUDES
                    or entry in (TOOL_STAMP, ARCHIVE_RECEIVER, ARCHIVE_PLAN)):
                continue
            tar.add(os.path.join(root, entry), arcname=entry, filter=filter_)
        _append_staging(tar, manifest)


def pack_tools(archive, manifest, root=None):
    """Nur die Werkzeuge (TOOL_PATHS), Merkzettel zuletzt."""
    root = root or ROOT
    with tarfile.open(archive, "w:gz", compresslevel=1) as tar:
        _archive_header(tar, "tools")
        for entry in TOOL_PATHS:
            path = os.path.join(root, entry)
            if os.path.exists(path):
                tar.add(path, arcname=entry,
                        filter=lambda info: info if _tool_relevant(info.name) else None)
        _append_staging(tar, manifest)


def rsync_command(source, staging_source, target, remote, ssh_remote):
    """
    Das Hochladen per rsync samt Merkzettel - in EINER Verbindung.

    Der Merkzettel liegt in einem eigenen, zweiten Quellverzeichnis; rsync
    legt beide Quellen im Ziel zusammen. --delay-updates stellt die
    geaenderten Dateien erst am Ende an ihren Platz, alle auf einmal: bricht
    die Uebertragung ab, bleibt der alte Merkzettel liegen. Er behauptet so
    nie, etwas sei angekommen, was fehlt.

    Weil der Merkzettel jetzt Teil der Quelle ist, entfaellt die fruehere
    Ausnahme, mit der --delete ihn verschonen musste.
    """
    sources = [q if q.endswith("/") else q + "/" for q in (source, staging_source)]
    cmd = ["wsl", "-e", "rsync", "-az", "--delete", "--delay-updates"]
    for name in ROOT_EXCLUDES:
        # fuehrender Schraegstrich verankert das Muster an der Wurzel
        cmd.extend(["--exclude", "/" + name + "/"])
    for name in ANY_EXCLUDES:
        cmd.extend(["--exclude", name])
    for prefix in WORK_PREFIXES:
        cmd.extend(["--exclude", prefix + "*"])
    cmd.extend(["--exclude", "/bin/win/config.toml"])
    cmd.extend(["--exclude", "/conf/config.toml"])
    cmd.extend(["-e", ssh_remote])
    cmd.extend(sources)
    cmd.append("{0}:{1}/".format(target, remote))
    return cmd


def unpack_packages(stream, dest_dir):
    """
    Liest ein tar-Archiv aus einem Datenstrom und legt die Paketdateien
    flach in dest_dir ab.

    Erwartet werden Namen der Form build/<produkt>/<datei>. Alles andere
    wird uebergangen, auch ein Name mit "..": geschrieben wird nur unter
    dem eigenen Dateinamen, nie an einem Pfad aus dem Archiv.

    Rueckgabe: {produkt: [dateinamen]}.
    """
    fetched = {}
    try:
        tar = tarfile.open(fileobj=stream, mode="r|")
    except tarfile.ReadError as exc:
        # Ein ganz leerer Strom ist kein Fehler: dann gab es nichts zu holen.
        if "empty" in str(exc).lower():
            return fetched
        raise
    with tar:
        for entry in tar:
            parts = entry.name.split("/")
            if (not entry.isfile() or len(parts) != 3 or parts[0] != "build"
                    or parts[1] in ("", ".", "..")
                    or "\\" in parts[2] or ":" in parts[2]
                    or not parts[2].endswith(PACKAGE_EXTENSIONS)):
                continue
            source = tar.extractfile(entry)
            with open(os.path.join(dest_dir, parts[2]), "wb") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
            fetched.setdefault(parts[1], []).append(parts[2])
    return fetched


# ---------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------

class Server:
    def __init__(self, cfg, mode=None):
        section = cfg.get("server", {}) or {}
        self.host = (section.get("host") or "").strip()
        self.user = (section.get("user") or "").strip()
        self.remote = (section.get("remote_path") or "").strip()
        self.depot = (section.get("depot") or "").strip()
        # Bewusst NICHT ~/.ssh/id_ecdsa als Vorgabe: das ist der
        # Standardname, unter dem viele bereits einen persoenlichen
        # Schluessel liegen haben. Ein eigener Dateiname fuer den
        # Paketbau verhindert, dass beim Erzeugen versehentlich ein
        # vorhandener Schluessel ueberschrieben wird.
        identity = (section.get("identity_file") or "~/.ssh/opsi_paketbau").strip()
        self.identity = os.path.expanduser(identity)
        self.wsl_key_copy = bool(section.get("wsl_key_copy", True))
        # Hat require_usable_key() den Schluessel schon fuer gut befunden?
        # Nur der Erfolg wird gemerkt: nach einem Fehler soll der naechste
        # Versuch erneut pruefen, denn bis dahin kann er behoben sein.
        self._key_usable = False

        # [server] address_family = auto | ipv4 | ipv6
        # Loest der Servername auf eine IPv6-Adresse auf, die nicht
        # erreichbar ist, wartet ssh erst den ConnectTimeout ab, bevor es
        # IPv4 versucht - jeder einzelne Aufruf dauert dann viele
        # Sekunden und das Werkzeug wirkt haengend. "ipv4" erzwingt den
        # kurzen Weg.
        family = (section.get("address_family") or "auto").strip().lower()
        if family not in ("auto", "ipv4", "ipv6"):
            raise TransportError(
                "Unbekannter Wert fuer [server] address_family: '{0}'. "
                "Zulaessig sind auto, ipv4 und ipv6.".format(family)
            )
        self.family_flag = {"ipv4": "-4", "ipv6": "-6"}.get(family, "")

        source_ip = section.get("wsl_source_ip", "")
        if not isinstance(source_ip, str):
            raise TransportError("[server] wsl_source_ip muss eine IP-Adresse als Text sein.")
        self.wsl_source_ip = source_ip.strip()
        if self.wsl_source_ip:
            try:
                address = ipaddress.ip_address(self.wsl_source_ip)
            except ValueError as exc:
                raise TransportError(
                    "Ungueltige IP-Adresse fuer [server] wsl_source_ip: " + self.wsl_source_ip
                ) from exc
            if family != "auto" and family != "ipv" + str(address.version):
                raise TransportError(
                    "[server] wsl_source_ip widerspricht address_family = " + family)
            self.wsl_source_ip = str(address)

        # [server] transport = auto | rsync | scp
        # "auto" ist die Vorgabe. Festlegen ist nuetzlich, wenn WSL zwar
        # vorhanden, das rsync darin aber unbrauchbar ist.
        wanted = (section.get("transport") or "auto").strip().lower()
        if mode:
            self.mode = mode
        elif wanted in ("rsync", "scp"):
            self.mode = wanted
        elif wanted == "auto":
            self.mode = detect_mode()
        else:
            raise TransportError(
                "Unbekannter Wert fuer [server] transport: '{0}'. "
                "Zulaessig sind auto, rsync und scp.".format(wanted)
            )

        missing = [name for name, value in
                   (("host", self.host), ("user", self.user),
                    ("remote_path", self.remote)) if not value]
        if missing:
            raise TransportError(
                "In conf/config.toml fehlen unter [server]: " + ", ".join(missing)
                + "\nVorlage: conf/config.example.toml"
            )

    # --- Adressen ----------------------------------------------------

    @property
    def target(self):
        return "{0}@{1}".format(self.user, self.host)

    def remote_join(self, *parts):
        return posixpath.join(self.remote, *parts)

    # --- SSH ---------------------------------------------------------

    def ssh_base(self, tty=False):
        cmd = ["ssh"]
        if tty:
            # Einige Werkzeuge (u.a. opsi-package-manager in bestimmten
            # Versionen) initialisieren curses auch im Batch-Betrieb und
            # brauchen dafuer zwingend ein TTY.
            cmd.append("-tt")
        if self.family_flag:
            cmd.append(self.family_flag)
        cmd.extend(SSH_OPTIONS)
        self.require_usable_key()
        cmd.extend(["-i", self.identity])
        cmd.append(self.target)
        return cmd

    def scp_base(self):
        cmd = ["scp"]
        if self.family_flag:
            cmd.append(self.family_flag)
        cmd.extend(SSH_OPTIONS)
        self.require_usable_key()
        cmd.extend(["-i", self.identity])
        return cmd

    def missing_key_hint(self):
        """Die Meldung fuer eine Schluesseldatei, die es nicht gibt."""
        return (
            "Die Schluesseldatei gibt es nicht:\n    " + self.identity + "\n\n"
            "Den Pfad in conf/config.toml unter [server] identity_file\n"
            "pruefen - oder den Schluessel erzeugen. Der Dateiname ist\n"
            "wichtig, sonst wird ein vorhandener persoenlicher Schluessel\n"
            "ueberschrieben:\n\n    " + self.keygen_hint()
        )

    def require_usable_key(self):
        """
        Bricht mit einer verstaendlichen Meldung ab, wenn ssh den privaten
        Schluessel nicht ohne Eingabe benutzen kann: Datei fehlt, zu
        offene Rechte, Passphrase, nicht lesbar.

        ssh_base() und scp_base() rufen das auf, damit jede Aktion -
        Hochladen, Bauen, Abholen, Entfernen - dieselbe Vorpruefung hat
        wie der Verbindungstest. Ohne sie endet ssh dort nur mit
        Rueckgabewert 255 und "Permission denied (publickey)".

        Eine fehlende Datei ist ein Fehler und kein Anlass, -i wegzulassen:
        ssh probierte dann still die Standardschluessel (~/.ssh/id_*) und
        scheiterte am Server, ohne dass der falsche Pfad je auffiele.

        Geprueft wird einmal je Server-Objekt; ssh-keygen -y kostet nur
        Millisekunden, aber ein Bau setzt Dutzende Verbindungen ab.

        @throws KeyProblem mit Ursache und Abhilfe
        """
        if self._key_usable:
            return
        if not os.path.isfile(self.identity):
            raise KeyProblem(self.missing_key_hint())
        problem = self.key_problem_hint()
        if problem:
            raise KeyProblem(problem)
        self._key_usable = True

    def ssh(self, remote_command, log=print, check=True, tty=False):
        return run(self.ssh_base(tty=tty) + [remote_command], log=log, check=check)

    def keygen_hint(self, path=None, indent="    "):
        """
        Der Befehl zum Erzeugen des Schluessels - immer mit -f auf einen
        ausdruecklichen Dateinamen. Ohne -f legt ssh-keygen den Schluessel
        unter .ssh\\id_ecdsa an und ueberschreibt dabei nach nur einer
        Rueckfrage einen bereits vorhandenen persoenlichen Schluessel.

        ECDSA mit 521 Bit, weil der SSH-Server nur diesen Typ zulaesst.
        -b 521 ist Pflicht: ohne erzeugt ssh-keygen ECDSA mit 256 Bit.

        Die leere Passphrase ist in der Schreibweise fuer Windows
        PowerShell 5.1 angegeben, der PowerShell, die Windows mitbringt.
        Gemessen mit OpenSSH fuer Windows 9.5:
          -N '""'  PowerShell 5.1: keine Passphrase
                   PowerShell 7:   still die Passphrase "" - deshalb der
                                   Hinweis in der zweiten Zeile
          -N ""    PowerShell 5.1: Abbruch, es wird nichts angelegt
                   PowerShell 7 und cmd: keine Passphrase

        @param path   Schluesseldatei; Vorgabe ist identity_file
        @param indent Einrueckung der Hinweiszeile, passend zur Zeile,
                      vor der der Aufrufer den Befehl einrueckt
        @return Befehl und Hinweiszeile, durch einen Zeilenumbruch getrennt
        """
        return ('ssh-keygen -t ecdsa -a 1000 -b 521 -f "{0}" -C "opsi-paketbau {1}" -N \'""\'\n'
                "{2}(Windows PowerShell 5.1. In PowerShell 7 und cmd -N \"\" schreiben.)"
                .format(path or self.identity, self.host, indent))

    def suggested_new_key_path(self):
        """
        Ein Dateiname fuer einen NEU anzulegenden Schluessel, der
        garantiert nichts Vorhandenes ueberschreibt.
        """
        folder = os.path.dirname(self.identity) or os.path.expanduser("~/.ssh")
        base = os.path.join(folder, "opsi_paketbau")
        candidate = base
        counter = 2
        while os.path.exists(candidate) or candidate == self.identity:
            candidate = "{0}_{1}".format(base, counter)
            counter += 1
        return candidate

    def key_problem(self):
        """
        Prueft, ob ssh den privaten Schluessel ohne Eingabe benutzen kann.

        Alle Aufrufe laufen mit BatchMode=yes. Ein Schluessel mit
        Passphrase kann dort nicht entsperrt werden, und einen Schluessel
        mit zu offenen Rechten ignoriert ssh. Beides endet in einem
        irrefuehrenden "Permission denied (publickey)".

        ssh-keygen -y endet in beiden Faellen mit 255; unterscheiden
        lassen sie sich nur an der Fehlerausgabe. OpenSSH uebersetzt
        seine Meldungen nicht, sie sind auch unter einem deutschen
        Windows englisch.

        @return (art, ausgabe). art ist KEY_OK, KEY_PERMISSIONS,
                KEY_ENCRYPTED, KEY_UNREADABLE oder None, wenn es sich
                nicht feststellen liess. ausgabe ist die Fehlerausgabe
                von ssh-keygen.
        """
        if not os.path.isfile(self.identity):
            return None, ""
        try:
            result = subprocess.run(
                ["ssh-keygen", "-y", "-P", "", "-f", self.identity],
                capture_output=True, timeout=20, stdin=subprocess.DEVNULL,
                creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            return None, ""
        output = result.stderr.decode("utf-8", "replace").strip()
        return classify_key_check(result.returncode, output), output

    def permissions_hint(self, output=""):
        """
        Die Meldung fuer einen Schluessel, den ssh wegen zu offener Rechte
        ignoriert, samt den Befehlen, die die Rechte richtigstellen.

        @param output Fehlerausgabe von ssh-keygen. OpenSSH fuer Windows
                      nennt darin das Konto, das zu viel darf ("Try
                      removing permissions for user: ...").
        """
        culprit = [line.strip() for line in output.splitlines()
                   if "Try removing permissions" in line]
        text = (
            "Der private Schluessel hat zu offene Rechte:\n"
            "    " + self.identity + "\n\n"
            "Ausser dir koennen ihn weitere Benutzer lesen. ssh ignoriert\n"
            "einen solchen Schluessel ('UNPROTECTED PRIVATE KEY FILE'), die\n"
            "Anmeldung scheitert dann mit 'Permission denied (publickey)'.\n"
            "Eine Passphrase hat er deshalb nicht unbedingt.\n"
        )
        if culprit:
            text += "\nMeldung von ssh:\n    " + "\n    ".join(culprit) + "\n"
        if sys.platform == "win32":
            account = os.environ.get("USERNAME", "")
            domain = os.environ.get("USERDOMAIN", "")
            if account and domain:
                account = domain + "\\" + account
            text += (
                "\nRechte auf dich allein beschraenken (Eingabeaufforderung oder\n"
                "PowerShell):\n\n"
                '    icacls "' + self.identity + '" /reset\n'
                '    icacls "' + self.identity + '" /inheritance:r /grant:r "'
                + (account or "<dein Benutzername>") + ':F"\n\n'
                "Der erste Befehl entfernt ausdruecklich gesetzte Rechte, der\n"
                "zweite die geerbten und gibt nur noch dir Vollzugriff.\n"
            )
        else:
            text += '\nRechte auf dich allein beschraenken:\n\n    chmod 600 "' \
                + self.identity + '"\n'
        return text

    def unreadable_hint(self, output=""):
        """Die Meldung fuer einen Schluessel, den ssh-keygen nicht lesen kann."""
        return (
            "Der private Schluessel ist nicht lesbar:\n"
            "    " + self.identity + "\n\n"
            "Meldung von ssh-keygen:\n    "
            + ("\n    ".join(output.splitlines()) or "(keine)") + "\n"
        )

    def key_problem_hint(self):
        """
        Die Meldung zum Zustand des Schluessels, "" wenn ssh ihn ohne
        Eingabe benutzen kann oder es sich nicht feststellen liess.
        """
        kind, output = self.key_problem()
        if kind == KEY_PERMISSIONS:
            return self.permissions_hint(output)
        if kind == KEY_ENCRYPTED:
            return self.passphrase_hint()
        if kind == KEY_UNREADABLE:
            return self.unreadable_hint(output)
        return ""

    def passphrase_hint(self):
        new = self.suggested_new_key_path()
        return (
            "Der private Schluessel ist mit einer Passphrase geschuetzt:\n"
            "    " + self.identity + "\n\n"
            "Alle Aufrufe laufen mit BatchMode=yes und koennen ihn deshalb\n"
            "nicht entsperren. Ohne diese Option wuerde ssh unsichtbar auf\n"
            "eine Eingabe warten und das Panel schiene zu haengen.\n\n"
            "Zwei Wege:\n\n"
            "  a) Den Schluessel in den ssh-agent laden - dann funktioniert es\n"
            "     auch mit Passphrase:\n"
            '         ssh-add "' + self.identity + '"\n'
            "     Der Dienst 'OpenSSH Authentication Agent' muss dafuer laufen.\n\n"
            "  b) Einen eigenen Schluessel ohne Passphrase nur fuer den\n"
            "     Paketbau anlegen. Der Dateiname ist bewusst ein anderer,\n"
            "     damit nichts Vorhandenes ueberschrieben wird:\n"
            "         " + self.keygen_hint(new, indent="         ") + "\n\n"
            "     Danach in conf/config.toml eintragen:\n"
            '         identity_file = "' + new.replace("\\", "\\\\") + '"\n'
        )

    def public_key_text(self):
        pub = self.identity + ".pub"
        if not os.path.isfile(pub):
            return (
                "Es wurde kein oeffentlicher Schluessel gefunden unter:\n"
                "    " + pub + "\n\n"
                "Erzeugen - der Dateiname ist wichtig, sonst wird ein\n"
                "vorhandener persoenlicher Schluessel ueberschrieben:\n\n"
                "    " + self.keygen_hint() + "\n\n"
                "Danach dieses Fenster erneut oeffnen.\n"
            )
        with open(pub, encoding="utf-8") as handle:
            key = handle.read().strip()
        text = (
            "Oeffentlicher Schluessel (" + pub + "):\n\n" + key + "\n\n"
            "Auf dem opsi-Server in die Datei ~/.ssh/authorized_keys des\n"
            "Benutzers " + self.user + " eintragen, zum Beispiel so:\n\n"
            "    ssh-copy-id -i " + self.identity + ".pub " + self.target + "\n\n"
            "Das Panel traegt den Schluessel bewusst nicht selbst ein - dafuer\n"
            "waere eine Passwortanmeldung noetig, die es hier nicht gibt.\n"
        )
        problem = self.key_problem_hint()
        if problem:
            text += "\n" + ("-" * 60) + "\n\nACHTUNG\n\n" + problem
        return text

    def test(self, log=print):
        """Prueft die SSH-Verbindung und die Werkzeuge auf dem Server."""
        if not self.mode:
            raise TransportError(mode_description(""))
        self.require_usable_key()
        started = time.time()
        code, _ = self.ssh("echo verbunden; command -v opsi-makepackage "
                           "opsi-package-manager || true", log=log, check=False)
        seconds = time.time() - started

        # Ein Verbindungsaufbau, der Sekunden braucht, ist fast immer eine
        # nicht erreichbare IPv6-Adresse: ssh wartet erst den
        # ConnectTimeout ab und faellt dann auf IPv4 zurueck. Das Panel
        # setzt viele einzelne Verbindungen ab, dadurch wirkt es haengend.
        if code == 0 and seconds > 3 and not self.family_flag:
            log("")
            log("WARNUNG: der Verbindungsaufbau hat {0:.0f} Sekunden gedauert.".format(seconds))
            log("         Das ist fast immer eine IPv6-Adresse, die nicht erreichbar")
            log("         ist - ssh wartet den ConnectTimeout ab und nimmt dann IPv4.")
            log("         Abhilfe in conf/config.toml:")
            log("             [server]")
            log('             address_family = "ipv4"')
        elif code == 0:
            log("      Verbindungsaufbau: {0:.1f} s".format(seconds))

        if code != 0:
            raise TransportError(
                "Die SSH-Verbindung zu " + self.target + " ist fehlgeschlagen.\n"
                "Da BatchMode gesetzt ist, wird nicht nach einem Passwort gefragt.\n"
                "Meist ist der oeffentliche Schluessel auf dem Server noch nicht\n"
                "hinterlegt - Schaltflaeche 'Public Key anzeigen'.\n"
                "Verwendeter Schluessel: " + self.identity
            )
        return True

    # --- Uebertragung hoch -------------------------------------------

    def sync_up(self, log=print, products=None):
        """
        products: Liste der Produkte, die gebaut werden sollen. Nur der
        scp-Weg wertet sie aus - er laesst dann die uebrigen Produktquellen
        einschliesslich ihrer Metadaten unangetastet. rsync gleicht ohnehin nur
        Unterschiede ab und bekommt deshalb das ganze Repository.
        """
        # Ein vollstaendiges Hochladen erneuert auch die Werkzeuge. Der
        # Merkzettel reist in derselben Verbindung mit - ohne ihn wuerde der
        # naechste Start die Werkzeuge ein zweites Mal uebertragen.
        manifest = tool_manifest()
        if self.mode == "rsync":
            self._sync_up_rsync(log, manifest)
        else:
            self._sync_up_scp(log, products, manifest)
        return True

    # --- Werkzeugabgleich --------------------------------------------

    def read_tool_manifest(self, log=None):
        """
        Liest den Merkzettel vom Server. Ein leeres Ergebnis heisst "dort
        ist noch nichts oder nichts Lesbares" - dann wird uebertragen.
        """
        quiet = log or (lambda _line: None)
        code, output = self.ssh(
            "cat {0} 2>/dev/null".format(shlex.quote(self.remote + "/" + TOOL_STAMP)),
            log=quiet, check=False)
        if code == SSH_FAILED:
            # ssh selbst ist gescheitert (kein Weg zum Server, Anmeldung
            # abgelehnt). Als "kein Merkzettel" gelesen, folgte darauf eine
            # zweite Verbindung - bei einem nicht erreichbaren Server noch
            # einmal der ConnectTimeout, bis dieselbe Fehlermeldung kommt.
            tail = [line for line in output.splitlines() if line.strip()][-ERROR_TAIL_LINES:]
            raise TransportError(
                "Keine SSH-Verbindung zu " + self.target
                + ("\nLetzte Ausgabe:\n    " + "\n    ".join(tail) if tail else ""))
        if code != 0:
            return {}
        # Eine Anmeldemeldung des Servers (motd) wuerde sonst stoeren -
        # deshalb gezielt die JSON-Zeile suchen.
        for line in reversed(output.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if isinstance(data, dict):
                    return data
        return {}

    def _unpack_from_stdin(self):
        """Startet den mitgelieferten Empfaenger, unabhaengig vom alten Servercode."""
        return self.ssh_base() + [
            shlex.join(["python3", "-B", "-c", ARCHIVE_BOOTSTRAP, self.remote])]

    def sync_tools(self, log=print, manifest=None):
        """
        Uebertraegt nur die Werkzeuge - bin/, common/, framework.toml und,
        wenn vorhanden, framework.local.toml.

        Bewusst immer als tar-Archiv, auch wenn rsync verfuegbar waere: bei
        rund 1 MB bringt der Delta-Abgleich nichts, und ein einziger Weg
        ist einer weniger, der schiefgehen kann.

        In EINER Verbindung: der mitgelieferte Empfaenger bereitet zuerst
        alles vor und prueft den Merkzettel. Erst danach werden Dateien
        uebernommen und nachweislich eigene entfallene Werkzeuge entfernt.
        """
        manifest = manifest if manifest is not None else tool_manifest()
        temp_dir = tempfile.mkdtemp(prefix="opsi-tools-")
        archive = os.path.join(temp_dir, "tools.tar.gz")
        try:
            pack_tools(archive, manifest)
            run(self._unpack_from_stdin(), log=log, stdin_path=archive)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
        return True

    def _wsl_identity(self, log, *, prepare=True):
        """
        Der private Schluessel liegt im Windows-Benutzerverzeichnis. Ueber
        /mnt/c sieht WSL ihn als 0777, und OpenSSH verweigert grundsaetzlich
        jeden Schluessel, auf den andere zugreifen koennten ("bad
        permissions"). rsync gibt dann nur ein nichtssagendes
        "connection unexpectedly closed" mit Code 255 zurueck.

        Deshalb wird der Schluessel bei jedem Sync in das Dateisystem der
        WSL-Instanz kopiert, wo sich 0600 setzen laesst. Der Inhalt geht
        ueber die Standardeingabe, damit er nicht in der Prozessliste
        auftaucht.         Abschaltbar ueber [server] wsl_key_copy = false. Der Verbindungstest
        nutzt mit prepare=False nur einen bereits vorbereiteten Schluessel.
        """
        if not os.path.isfile(self.identity):
            return None
        if not self.wsl_key_copy:
            return to_wsl_path(self.identity)

        home = subprocess.run(["wsl", "-e", "sh", "-c", "printf %s \"$HOME\""],
                              capture_output=True, text=True, timeout=25,
                              stdin=subprocess.DEVNULL,
                              creationflags=NO_WINDOW).stdout.strip()
        if not home:
            raise TransportError("Das WSL-Benutzerverzeichnis war nicht ermittelbar.")
        target = home + "/.ssh/opsi-framework-" + os.path.basename(self.identity)

        if not prepare:
            result = subprocess.run(
                ["wsl", "-e", "test", "-r", target], capture_output=True,
                timeout=25, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
            if result.returncode != 0:
                raise TransportError(
                    "Der vorbereitete WSL-Schluessel fehlt oder ist nicht lesbar:\n  "
                    + target + "\nDer Verbindungstest kopiert keine Schluessel. "
                    "Vorhandenen WSL-Schluessel bereitstellen oder transport = \"scp\" verwenden.")
            return target

        with open(self.identity, "rb") as handle:
            key_bytes = handle.read()

        result = subprocess.run(
            ["wsl", "-e", "sh", "-c",
             'umask 077; mkdir -p "$(dirname "$1")"; cat > "$1"; chmod 600 "$1"',
             "sh", target],
            input=key_bytes, capture_output=True, timeout=60,
            creationflags=NO_WINDOW)
        if result.returncode != 0:
            raise TransportError(
                "Der SSH-Schluessel liess sich nicht nach WSL kopieren:\n  "
                + result.stderr.decode("utf-8", "replace").strip()
            )
        log("SSH-Schluessel nach WSL gespiegelt (0600): " + target)
        return target

    def _check_wsl_source_ip(self):
        if not self.wsl_source_ip:
            return
        try:
            result = subprocess.run(
                ["wsl", "-e", "ip", "-j", "address", "show"],
                capture_output=True, text=True, timeout=25,
                stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise TransportError("WSL-IP-Adressen konnten nicht abgefragt werden: " + str(exc)) from exc
        if result.returncode != 0:
            raise TransportError(
                "WSL-IP-Adressen konnten nicht abgefragt werden:\n  " + result.stderr.strip())
        try:
            interfaces = json.loads(result.stdout)
            if not isinstance(interfaces, list):
                raise ValueError("keine Schnittstellenliste")
            addresses = set()
            for interface in interfaces:
                if not isinstance(interface, dict) or not isinstance(interface.get("addr_info"), list):
                    raise ValueError("ungueltige Schnittstellenangaben")
                for info in interface["addr_info"]:
                    if not isinstance(info, dict) or not isinstance(info.get("local"), str):
                        raise ValueError("ungueltige Adressangaben")
                    addresses.add(str(ipaddress.ip_address(info["local"])))
        except (ValueError, TypeError) as exc:
            raise TransportError("Ungueltige Antwort der WSL-IP-Abfrage: " + str(exc)) from exc
        if self.wsl_source_ip not in addresses:
            raise TransportError(
                "[server] wsl_source_ip ist in WSL nicht vorhanden: " + self.wsl_source_ip)

    def _wsl_ssh_base(self, log, *, prepare_identity=True):
        self._check_wsl_source_ip()
        cmd = ["ssh"]
        if self.family_flag:
            cmd.append(self.family_flag)
        cmd.extend(SSH_OPTIONS)
        if self.wsl_source_ip:
            cmd.extend(["-b", self.wsl_source_ip])
            log("WSL-Quelladresse: " + self.wsl_source_ip)
        identity = self._wsl_identity(log, prepare=prepare_identity)
        if identity:
            cmd.extend(["-i", identity])
        return cmd

    def test_wsl(self, log=print):
        """Prueft WSL-SSH und das entfernte rsync, ohne Schluesselkopie oder Sync."""
        run(["wsl", "-e", "rsync", "--version"], log=log)
        cmd = self._wsl_ssh_base(log, prepare_identity=False)
        run(["wsl", "-e", *cmd, self.target,
             "printf 'WSL-SSH verbunden\\n'; command -v rsync"], log=log)
        return True

    def _sync_up_rsync(self, log, manifest):
        source = to_wsl_path(ROOT)
        ssh_remote = shlex.join(self._wsl_ssh_base(log))
        staging = tempfile.mkdtemp(prefix="opsi-merkzettel-")
        try:
            with open(os.path.join(staging, TOOL_STAMP), "w",
                      encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(manifest, sort_keys=True))
            run(rsync_command(source, to_wsl_path(staging), self.target,
                             self.remote, ssh_remote), log=log)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return True

    def _sync_up_scp(self, log, products=None, manifest=None):
        """
        Ohne rsync wird das Repository in ein tar-Archiv gepackt und in
        EINER Verbindung uebertragen und ausgepackt: das Archiv geht ueber
        die Standardeingabe. Frueher waren es drei - mkdir, scp, tar - und
        eine vierte fuer den Merkzettel, der jetzt im Archiv steckt.
        """
        wanted = set(products or [])
        if wanted:
            log("Packe das Repository (Produktquellen nur fuer: "
                + ", ".join(sorted(wanted)) + ") ...")
        else:
            log("Packe das Repository ...")
        temp_dir = tempfile.mkdtemp(prefix="opsi-sync-")
        archive = os.path.join(temp_dir, "repo.tar.gz")
        try:
            pack_repository(archive, wanted, manifest)
            size = os.path.getsize(archive) / 1048576
            log("Archiv: {0:.1f} MB".format(size))
            run(self._unpack_from_stdin(), log=log, stdin_path=archive)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
        return True

    # --- Serverstand --------------------------------------------------

    def list_depot_products(self, depot_path, prefix, log=print):
        """Nur die Produkte auf dem Depot - siehe server_status()."""
        return self.server_status(depot_path, prefix, log=log)[0]

    def server_status(self, depot_path, prefix, log=print):
        """
        Fragt ab, welche Produkte auf dem Depot liegen und was per
        Hochladen im Repository auf dem Server liegt.

        Die Auswertung macht bin/build/depot-list.py auf dem Server; hier
        wird nur das JSON eingesammelt. Voraussetzung ist deshalb ein
        vorheriges Hochladen - andernfalls liegt das Skript dort nicht.

        Rueckgabe: (depot, repository)
          depot       Liste von Dictionaries mit id, version,
                      package_version, name, description und mtime
          repository  Liste mit id, version, package_version und problem.
                      Leer, wenn das Skript auf dem Server noch die alte
                      Fassung ist.
        """
        command = "cd {0} && python3 bin/build/depot-list.py {1} {2}".format(
            shlex.quote(self.remote), shlex.quote(depot_path), shlex.quote(prefix))
        code, output = self.ssh(command, log=lambda _line: None, check=False)

        if code != 0:
            if "No such file or directory" in output or "can't open file" in output:
                raise TransportError(
                    "Auf dem Server gibt es bin/build/depot-list.py noch nicht.\n"
                    "Einmal 'Hochladen' ausfuehren, dann erneut versuchen."
                )
            raise TransportError(
                "Die Abfrage des Serverstands ist fehlgeschlagen:\n" + output.strip()
            )

        # Aus der Ausgabe nur die JSON-Zeile herausziehen: eine
        # Anmeldemeldung des Servers (motd) wuerde sonst stoeren.
        for line in reversed(output.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if data.get("error"):
                    raise TransportError(data["error"])
                for warning in data.get("warnings", []):
                    log("WARNUNG: " + warning)
                return data.get("products", []), data.get("home", [])

        raise TransportError(
            "Die Antwort des Servers war nicht lesbar:\n" + output.strip()[:500]
        )

    # --- Produkte entfernen -------------------------------------------

    def _product_remove_call(self, mode, depot_path, prefix, products,
                                  parts=(), force=False):
        flag = " ".join(shlex.quote(product_id) for product_id in products)
        for part in parts:
            flag += " --" + part
        if force:
            flag += " --force"
        return ('cd {remote} && python3 bin/build/product-remove.py {mode} '
                '{remote} {depot} {prefix} {flag}').format(
            remote=shlex.quote(self.remote), mode=mode,
            depot=shlex.quote(depot_path), prefix=shlex.quote(prefix),
            flag=flag)

    def _remove_response(self, output, code):
        """Die JSON-Zeile aus der Serverantwort - motd-fest wie sonst auch."""
        for line in reversed(output.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(data, dict):
                    continue
                if code != 0 and not data.get("error"):
                    raise TransportError(
                        "Serveraktion fehlgeschlagen (Rueckgabewert {0}):\n{1}".format(
                            code, output.strip()[:500]))
                return data
        if code != 0 and ("No such file" in output or "can't open file" in output):
            raise TransportError(
                "Auf dem Server gibt es bin/build/product-remove.py noch "
                "nicht.\nEinmal 'Hochladen' ausfuehren, dann erneut "
                "versuchen."
            )
        raise TransportError(
            "Die Antwort des Servers war nicht lesbar:\n" + output.strip()[:500]
        )

    def product_inventory(self, depot_path, prefix, products, log=print):
        """
        Was auf dem Server zu diesen Produkten liegt, samt Zahl der
        Clients, die sie installiert haben. Aendert nichts.
        """
        command = self._product_remove_call(
            "--inventory", depot_path, prefix, products)
        code, output = self.ssh(command, log=lambda _z: None, check=False)
        data = self._remove_response(output, code)
        if data.get("error"):
            raise TransportError(data["error"])
        return data.get("products", [])

    def product_remove(self, depot_path, prefix, products, parts,
                       force=False, log=print):
        """
        Entfernt die Produkte. "parts" waehlt aus: "depot", "files".

        Ohne force verweigert der Server den Dienst, solange Clients das
        Produkt installiert haben - das ist dort begruendet, nicht hier.
        """
        command = self._product_remove_call(
            "--remove", depot_path, prefix, products, parts, force)
        code, output = self.ssh(command, log=lambda _z: None, check=False)
        data = self._remove_response(output, code)
        for line in data.get("log", []):
            log("  " + line)
        if data.get("error"):
            raise TransportError(data["error"])
        return data

    # --- Uebertragung zurueck ----------------------------------------

    def fetch_packages_many(self, product_ids, dest_dir, log=print):
        os.makedirs(dest_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".ofw-fetch-", dir=dest_dir) as folder:
            fetched = self._fetch_packages_many(product_ids, folder, log)
            complete = {product: names for product, names in fetched.items()
                        if any(name.endswith(".opsi") for name in names)}
            backup = folder + ".previous"
            os.makedirs(backup)
            saved, published = [], []
            try:
                for names in complete.values():
                    for name in names:
                        target = os.path.join(dest_dir, name)
                        if os.path.exists(target):
                            os.replace(target, os.path.join(backup, name))
                            saved.append(name)
                        os.replace(os.path.join(folder, name), target)
                        published.append(name)
            except OSError:
                try:
                    for name in reversed(published):
                        os.remove(os.path.join(dest_dir, name))
                    for name in reversed(saved):
                        os.replace(os.path.join(backup, name), os.path.join(dest_dir, name))
                except OSError as exc:
                    raise TransportError(
                        "Pakete konnten nicht wiederhergestellt werden. "
                        "Bisherige Dateien bleiben erhalten unter: " + backup) from exc
                shutil.rmtree(backup)
                raise
            shutil.rmtree(backup)
        return complete

    def _fetch_packages_many(self, product_ids, dest_dir, log):
        """
        Holt .opsi, .opsi.md5 und .opsi.zsync aller Produkte zurueck. Alle
        drei, weil sie zusammengehoeren: ein .opsi ohne die beiden anderen
        taugt als Archiv, aber nicht zum Einspielen auf einem zweiten Depot.

        In EINER Verbindung: der Server packt die Dateien in ein tar-Archiv,
        das ueber die Standardausgabe kommt. Frueher waren es zwei
        Verbindungen je Produkt, ein ls und ein scp.

        Rueckgabe: {produkt: [dateinamen]} - ein Produkt ohne Paket fehlt.
        """
        os.makedirs(dest_dir, exist_ok=True)
        directories = " ".join(shlex.quote("build/" + p) for p in product_ids)
        command = self.ssh_base() + [
            'cd {0} && for d in {1}; do for f in "$d"/*.opsi "$d"/*.opsi.md5 '
            '"$d"/*.opsi.zsync; do [ -f "$f" ] && printf "%s\\n" "$f"; done; done '
            '| tar -cf - -T -'.format(shlex.quote(self.remote), directories)]
        log("$ " + " ".join(command))
        error_output = tempfile.TemporaryFile()
        try:
            try:
                proc = subprocess.Popen(command, stdout=subprocess.PIPE,
                                        stderr=error_output,
                                        stdin=subprocess.DEVNULL,
                                        creationflags=NO_WINDOW)
            except FileNotFoundError:
                raise TransportError("Programm nicht gefunden: ssh")
            global CURRENT
            CURRENT = proc
            try:
                try:
                    fetched = unpack_packages(proc.stdout, dest_dir)
                except tarfile.TarError as exc:
                    proc.kill()
                    proc.wait()
                    raise TransportError(
                        "Die Antwort des Servers war unvollstaendig oder kein "
                        "tar-Archiv ({0}). Verbindung und Anmeldeausgabe pruefen.".format(exc))
                except OSError as exc:
                    proc.kill()
                    proc.wait()
                    raise TransportError("Paket konnte nicht geschrieben werden: " + str(exc)) from exc
                proc.wait()
            finally:
                CURRENT = None
                proc.stdout.close()
            error_output.seek(0)
            error_text = error_output.read().decode("utf-8", "replace").strip()
        finally:
            error_output.close()
        if proc.returncode != 0:
            raise TransportError(
                "Das Abholen ist fehlgeschlagen (Rueckgabewert {0}):\n{1}".format(
                    proc.returncode, error_text))

        for product_id in product_ids:
            got = fetched.get(product_id, [])
            if not got:
                continue
            log("Zurueckgeholt: " + ", ".join(got))
            missing = [suffix for suffix in PACKAGE_EXTENSIONS
                       if not any(n.endswith(suffix) for n in got)]
            if missing:
                log("WARNUNG: bei " + product_id + " fehlen " + ", ".join(missing)
                    + " - wurde opsi-makepackage mit --no-zsync aufgerufen?")
        return fetched


def main(argv):
    """Selbsttest: erkannten Uebertragungsweg anzeigen."""
    mode = detect_mode()
    print("Erkannter Uebertragungsweg: " + (mode or "keiner"))
    print("  " + mode_description(mode))
    if mode == "rsync":
        try:
            print("  Repository in WSL: " + to_wsl_path(ROOT))
        except TransportError as exc:
            print("  " + str(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
