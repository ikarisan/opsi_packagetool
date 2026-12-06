#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
logfile.py - das Protokoll laufend in eine Datei schreiben, nach RFC 5424.

Im Fenster steht das Protokoll schon immer. Es war nur fluechtig: erst auf
Knopfdruck wurde der Textpuffer als Klartext gesichert, ohne Zeitstempel,
und ein kopfloser Lauf schrieb ueberhaupt nur nach stdout - das beim Start
ueber opsi_panel.pyw auf os.devnull liegt. Hier landet jede Zeile in dem
Moment, in dem sie entsteht, in logs/.

Das Format ist Syslog nach RFC 5424:

  <134>1 2026-09-19T21:47:00.123+02:00 WS-SHINJI opsi-panel 4712 build - Fertig

  <134>  Prioritaet: FACILITY * 8 + Schweregrad (local0, hier "info")
  1      Version des Formats
  ...    Zeitstempel, Rechnername, Anwendung, Prozess-ID
  build  MSGID - die laufende Aktion. Das ist der Hinweis darauf, WAS
         gerade getan wurde; die Schrittnamen sind dieselben wie bei --steps.
  -      keine strukturierten Daten (ausser in der ersten Zeile der Datei)

Das Dateiformat bleibt fuer bestehende Sammler erhalten. Die Oberflaeche
zeigt denselben Erfassungszeitpunkt, Stufe und bekannten Kontext als
Klartext. Eingestuft wird immer die rohe Meldung, nicht ihre Darstellung;
Folgezeilen behalten ihre Einrueckung.

Zwei Dinge, die dieses Modul bewusst NICHT tut:

  * Es importiert panel_status nicht, obwohl dort schon ein ROOT steht.
    opsi_panel.pyw muss den Absturzbericht auch dann noch wegschreiben
    koennen, wenn gerade "import opsi_panel" fehlgeschlagen ist.
  * Es legt beim Import nichts an. Die Pruefdateien importieren jedes
    Modul einmal in einem Unterprozess; eine Sitzung im Modulrumpf
    erzeugte bei jedem Testlauf eine Logdatei. Erst open_session() legt
    Verzeichnis und Datei an.
"""

import datetime
import contextlib
from dataclasses import dataclass
import errno
import os
import platform
import re
import stat
import threading
import time
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# local0 - die Facility, die fuer eigene Anwendungen vorgesehen ist.
FACILITY = 16

# Beide Betriebsarten melden sich als dieselbe Anwendung; unterschieden
# wird ueber MSGID ("cli") und den Dateinamen.
APP_NAME = "opsi-panel"

# RFC 5424 schreibt fuer ein fehlendes Feld genau dieses Zeichen vor.
NIL = "-"

# So viele Sitzungsdateien bleiben liegen, die aeltesten fallen weg.
KEEP_FILES = 30

# Die Einstufung aus classify() in den Schweregrad von RFC 5424.
SEVERITY = {"error": 3, "warn": 4, "head": 5, "ok": 6, "": 6}

# Schuetzt die Datei UND die Reihenfolge: opsi_panel.emit() haengt das
# Einreihen ins Fenster in denselben Abschnitt. Sonst koennten Datei und
# Fenster verschiedene Reihenfolgen zeigen, sobald zwei Arbeitsfaeden
# gleichzeitig melden.
LOCK = threading.RLock()

# Die laufende Aktion, je Faden getrennt. Global waere falsch: Arbeits-
# faeden laufen nebeneinander und ueberschrieben einander die Kennung.
_current = threading.local()

_session = None
_attempted = False
_failure = None
_notices = []
_warned = set()


# ---------------------------------------------------------------------
# Einstufung
# ---------------------------------------------------------------------

def classify(line):
    """
    Die Art einer Zeile: "error", "warn", "head" oder "".

    Diese eine Regel bedient zwei Verbraucher - die Farbe im Fenster
    (drain() in opsi_panel.py) und den Schweregrad in der Datei. Getrennt
    gefuehrt waeren sie nach der naechsten Aenderung verschieden.

    Geprueft wird die rohe Zeile. Eine eingerueckte "---"-Zeile ist damit
    KEINE Kopfzeile, und das ist beabsichtigt.
    """
    lowered = line.lower()
    if lowered.startswith("fehler") or "FEHLER" in line or "Traceback" in line:
        return "error"
    if lowered.startswith("warnung") or "WARNUNG" in line:
        return "warn"
    if line.startswith("---") or line.startswith("#") or line.startswith("="):
        return "head"
    if lowered.startswith(("ok:", "erfolg:")):
        return "ok"
    return ""


def severity(tag):
    """Schweregrad zu einer Einstufung aus classify()."""
    return SEVERITY.get(tag, SEVERITY[""])


@dataclass(frozen=True)
class Entry:
    text: str
    when: datetime.datetime
    action: str
    product: str

    @property
    def tag(self):
        return min((classify(part) for part in self.text.splitlines()),
                   key=severity, default="")


def entry(line):
    return Entry(str(line), datetime.datetime.now().astimezone(),
                 current_action(), current_product())


def display(record):
    """Klartext fuer Anzeige und Export; Folgezeilen behalten ihre Ausrichtung."""
    text = record.text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    if not text:
        return "\n"
    level = {"error": "FEHLER", "warn": "WARNUNG", "head": "ABSCHNITT",
             "ok": "OK", "": "INFO"}[record.tag]
    context = " | ".join(value for value in (record.product, record.action)
                         if value and value != NIL)
    context = _one_line(context.replace("\n", " ").replace("\r", " "))
    prefix = "{0}  {1:<9} {2}".format(record.when.strftime("%H:%M:%S"), level,
                                     "[" + context + "]  " if context else "")
    lines = [_one_line(part) for part in text.split("\n")]
    return prefix + ("\n" + " " * len(prefix)).join(lines) + "\n"


@dataclass(frozen=True)
class Notice:
    path: str
    operation: str
    reason: str
    when: datetime.datetime
    fatal: bool

    def describe(self):
        heading = "Dateiprotokoll ausgefallen" if self.fatal else "Protokollpflege eingeschraenkt"
        return ("WARNUNG: {0} seit {1}. Ziel: {2}. {3}: {4}. "
                "Schreibrechte, freien Platz und Datentraeger pruefen. "
                "Der Auftrag laeuft weiter.").format(
                    heading, self.when.isoformat(timespec="seconds"),
                    self.path, self.operation, self.reason)


def _notice(path, operation, error, fatal=True):
    global _failure
    with LOCK:
        if fatal and _failure is not None:
            return
        key = (path, operation)
        if not fatal and key in _warned:
            return
        notice = Notice(path, operation, str(error),
                        datetime.datetime.now().astimezone(), fatal)
        _notices.append(notice)
        if fatal:
            _failure = notice
        else:
            _warned.add(key)


def failure():
    with LOCK:
        return _failure


def take_notices():
    with LOCK:
        notices = list(_notices)
        _notices.clear()
        return notices


def report_notices(stream):
    """CLI-Meldungen bewusst nicht erneut in den Dateischreiber schicken."""
    for notice in take_notices():
        stream.write(notice.describe() + "\n")
        stream.flush()


# ---------------------------------------------------------------------
# Ein Datensatz
# ---------------------------------------------------------------------

def _field(text, limit):
    """
    Ein Kopffeld nach RFC 5424: druckbares ASCII, begrenzte Laenge.

    Leer wird zu "-", damit die Grammatik erhalten bleibt - ein leeres
    Feld gaebe es dort nicht, die Felder trennt ja das Leerzeichen.
    """
    clean = "".join(ch for ch in str(text) if 33 <= ord(ch) <= 126)
    return clean[:limit] or NIL


def _one_line(text):
    """Steuerzeichen raus, Tabulator bleibt. Umbrueche sind hier schon weg."""
    return "".join(ch for ch in text if ch == "\t" or ord(ch) >= 32)


def format_record(line, msgid=NIL, when=None, hostname=None, pid=None,
                  structured=NIL):
    """
    Eine Meldung als Syslog-Datensatz. Rein - Zeit, Rechner und PID
    lassen sich vorgeben, damit die Pruefdateien ein festes Ergebnis
    erwarten koennen.

    Ein Aufruf ergibt EINEN Satz, auch wenn die Meldung aus mehreren
    Zeilen besteht. Vier Festlegungen, die der Standard offenlaesst:

    Mehrzeiliges. Die Grammatik erlaubt es: MSG-ANY = *OCTET, und ein
    Zeilenumbruch ist ein Oktett wie jedes andere. Abschnitt 6.4 raet
    von Steuerzeichen zwar ab, und wer ueber TCP mit dem aelteren
    non-transparent-framing weiterreicht (RFC 6587, Abschnitt 3.4.2),
    bekommt daraus mehrere Nachrichten - fuer eine DATEI gibt es
    dagegen gar keine genormte Abgrenzung, und ein zusammenhaengender
    Block am Stueck ist dort mehr wert als 26 Wiederholungen desselben
    Kopfes. Wer die Datei einliest, erkennt einen neuen Satz an
    ^<[0-9]{1,3}>1 - alles andere ist Fortsetzung. Damit das gilt,
    bekommt eine Folgezeile, die mit "<" beginnt, ein Leerzeichen davor.

    Schweregrad. Bei mehreren Zeilen gilt der schwerste - ein Block, in
    dem ein FEHLER steht, IST ein Fehler und soll nicht als beilaeufige
    Meldung durchgehen.

    Leerzeile. emit("") trennt im Fenster Absaetze. MSG ist nach der
    Grammatik optional, der Satz endet dann nach den strukturierten Daten
    - ohne das Leerzeichen davor. Die Gliederung bleibt erhalten, ohne
    dass leere Zeilen in der Datei stehen.

    Umlaute. Der Standard empfiehlt ein BOM vor einem UTF-8-MSG. Es wird
    genau dann vorangestellt, wenn die Meldung wirklich ein Zeichen ueber
    ASCII enthaelt. Reine ASCII-Meldungen bleiben damit unverfaelscht
    lesbar, "Bestaetigung" ist korrekt ausgezeichnet. Das BOM steht am
    Anfang von MSG, gilt also fuer den ganzen Block.

    Laenge. MSG wird NICHT gekuerzt. Fuer MSG nennt RFC 5424 keine
    Grenze; die bekannten 2048 Oktett stammen aus der Abbildung auf UDP,
    die hier niemand benutzt. Eine abgeschnittene Traceback-Zeile waere
    schlimmer als eine lange.
    """
    text = str(line).replace("\r\n", "\n").replace("\r", "\n")
    lines = [_one_line(part) for part in text.rstrip("\n").split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)

    when = when or datetime.datetime.now().astimezone()
    priority = FACILITY * 8 + min(
        [severity(classify(part)) for part in lines] or [severity("")])
    head = "<%d>1 %s %s %s %s %s %s" % (
        priority,
        when.isoformat(timespec="milliseconds"),
        _field(hostname if hostname is not None else platform.node(), 255),
        _field(APP_NAME, 48),
        _field(pid if pid is not None else os.getpid(), 128),
        _field(msgid, 32),
        structured,
    )
    if not lines:
        return head

    # Eine Folgezeile darf nicht aussehen wie der Anfang eines Satzes.
    message = "\n".join([lines[0]] + [" " + part if part.startswith("<") else part
                                      for part in lines[1:]])
    if not message:
        return head
    if any(ord(ch) > 127 for ch in message):
        message = "﻿" + message
    return head + " " + message


# ---------------------------------------------------------------------
# Die laufende Aktion
# ---------------------------------------------------------------------

def current_action():
    """Die Kennung dieses Fadens, sonst "-"."""
    return getattr(_current, "msgid", NIL)


def current_product():
    return getattr(_current, "product", "")


def set_action(msgid):
    """
    Die Kennung dieses Fadens setzen, der vorige Wert kommt zurueck.

    Fuer einen Arbeitsfaden, der genau eine Aktion ausfuehrt und danach
    endet: dort waere ein Block, der den alten Wert zurueckstellt, nur
    eine zusaetzliche Einrueckung ohne Gewinn.
    """
    previous = current_action()
    _current.msgid = msgid or NIL
    return previous


class block:
    """
    Fasst zusammen, was zusammengehoert:

        with logfile.block():
            log("26 Produkt(e) auf dem Depot gefunden.")
            for p in products:
                log("  " + ...)

    Im Fenster bleibt alles, wie es war - dort sind es weiter einzelne
    Zeilen. In der Datei wird daraus EIN Satz mit Folgezeilen, statt 27
    Wiederholungen desselben Kopfes.

    Gesammelt wird je Faden. Nur um Bloecke legen, die in einem Zug
    entstehen: solange der Block offen ist, steht nichts davon in der
    Datei, und ein Absturz mittendrin nimmt das Gesammelte mit. Um die
    laufende Ausgabe eines Unterprozesses gehoert er deshalb nicht.
    """

    def __enter__(self):
        if getattr(_current, "block", None) is None:
            _current.block = []
            _current.block_msgid = current_action()
            _current.block_when = None
        _current.block_depth = getattr(_current, "block_depth", 0) + 1
        return self

    def __exit__(self, *_error):
        _current.block_depth -= 1
        if _current.block_depth > 0:
            return False
        lines, _current.block = _current.block, None
        if lines and _session is not None:
            _session.write("\n".join(lines), msgid=_current.block_msgid,
                           _flush_block=True, when=_current.block_when)
        return False


class action:
    """
    Setzt die Kennung fuer die Dauer eines Blocks:

        with logfile.action("serverstatus"):
            ...

    Der vorige Wert wird zurueckgestellt, Schachteln ist also in Ordnung.
    Gesetzt wird an den wenigen Einsprungstellen, nicht an den rund 150
    Stellen, die eine Zeile schreiben.
    """

    def __init__(self, msgid):
        self.msgid = msgid or NIL
        self.previous = NIL

    def __enter__(self):
        self.previous = current_action()
        _current.msgid = self.msgid
        return self

    def __exit__(self, *_error):
        _current.msgid = self.previous
        return False


class product:
    def __init__(self, product_id):
        self.product_id = product_id

    def __enter__(self):
        self.previous = current_product()
        _current.product = self.product_id
        return self

    def __exit__(self, *_error):
        _current.product = self.previous
        return False


# ---------------------------------------------------------------------
# Die Sitzung
# ---------------------------------------------------------------------

class Session:
    """Eine offene Logdatei. Eine je Lauf des Programms."""

    def __init__(self, path, handle, version=""):
        self.path = path
        self._handle = handle
        self.state = "active"
        # Die einzige Zeile mit strukturierten Daten. "origin" ist ein von
        # der IANA vergebenes SD-ID und braucht deshalb keine eigene
        # Unternehmensnummer; ein selbst erfundenes SD-ID haette eine
        # gebraucht.
        origin = '[origin software="%s"%s]' % (
            APP_NAME, ' swVersion="%s"' % version if version else "")
        self.write("Sitzung begonnen.", msgid="session", structured=origin, _flush_block=True)

    def write(self, line, msgid=None, structured=NIL, _flush_block=False, when=None):
        """
        Eine Meldung schreiben. Threadsicher, und nach jeder Meldung
        geflusht - ein Absturz ist genau der Fall, fuer den das Protokoll
        da ist.

        Ein Aufruf ergibt einen Datensatz, auch bei mehreren Zeilen.
        Steht gerade ein Block offen (siehe block), wird statt dessen
        gesammelt und am Ende des Blocks ein einziger Satz geschrieben.
        """
        if self.state != "active":
            return False
        if getattr(_current, "block", None) is not None and not _flush_block:
            _current.block.append(str(line))
            if _current.block_when is None:
                _current.block_when = when or datetime.datetime.now().astimezone()
            return True
        if msgid is None:
            msgid = current_action()
        with LOCK:
            if self.state != "active":
                return False
            try:
                self._handle.write(
                    format_record(line, msgid, structured=structured, when=when) + "\n")
            except (OSError, ValueError) as exc:
                self.state = "failed"
                _notice(self.path, "Schreiben", exc)
                return False
            try:
                self._handle.flush()
            except (OSError, ValueError) as exc:
                self.state = "failed"
                _notice(self.path, "Flush", exc)
                return False
            return True

    def close(self):
        with LOCK:
            try:
                self._handle.close()
            except (OSError, ValueError) as exc:
                self.state = "failed"
                _notice(self.path, "Schliessen", exc)
                return False
            if self.state != "failed":
                self.state = "closed"
            return True


def logs_dir(root=None):
    """Der Ordner, in dem die Protokolle liegen."""
    return os.path.join(root or ROOT, "logs")


def _version():
    """Die Version des Frameworks, fuer die erste Zeile. Ohne ist es auch gut."""
    try:
        import tomllib
        path = os.path.join(ROOT, "conf", "framework.toml")
        if not os.path.isfile(path):
            path = os.path.join(ROOT, "framework.toml")
        with open(path, "rb") as handle:
            return str(tomllib.load(handle).get("framework", {}).get("version", ""))
    except Exception:  # noqa: BLE001 - die Version ist Beiwerk
        return ""


def _free_name(directory, prefix, when):
    stamp = when.strftime("%Y-%m-%d_%H%M%S_%f")
    return os.path.join(directory, "%s-%s-%d-%s.log" %
                        (prefix, stamp, os.getpid(), uuid.uuid4().hex[:8]))


def export_name():
    return os.path.splitext(_free_name("", "panel-export", datetime.datetime.now()))[0] + ".txt"


def _lock(handle):
    if os.name == "nt":
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextlib.contextmanager
def _registry(directory):
    """Reservierung und Rotation teilen dieselbe prozessuebergreifende Sperre."""
    with open(os.path.join(directory, ".ofw-log.lock"), "a+b") as handle:
        deadline = time.monotonic() + 2
        while True:
            try:
                _lock(handle)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise OSError("Protokollsperre nach 2 Sekunden noch belegt") from exc
                time.sleep(0.02)
        yield


def _inactive(path):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                           wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        create.restype = wintypes.HANDLE
        close_handle = kernel.CloseHandle
        close_handle.argtypes = (wintypes.HANDLE,)
        close_handle.restype = wintypes.BOOL
        # DELETE-Zugriff prueft delete-sharing, ohne die Datei umzubenennen
        # oder zu entfernen. Aktive Python-Sitzungen geben ihn nicht frei.
        handle = create(path, 0x00010000, 0x00000007, None, 3, 0x80, None)
        if handle == wintypes.HANDLE(-1).value:
            error = ctypes.get_last_error()
            if error in (32, 33):
                return False
            raise ctypes.WinError(error)
        if not close_handle(handle):
            raise ctypes.WinError(ctypes.get_last_error())
        return True
    with open(path, "r+b") as handle:
        try:
            _lock(handle)
        except BlockingIOError:
            return False
    return True


def _clean_up(directory, prefix, keep):
    """
    Nur die juengsten keep abgeschlossenen Sitzungen bleiben liegen.

    Sortiert wird ueber den Namen: der Zeitstempel darin ist so gebaut,
    dass alphabetisch gleich chronologisch ist, und das gilt auch dann
    noch, wenn jemand die Dateien einmal kopiert hat. Aufrufer halten die
    Registersperre. Aktive Dateien zaehlen nicht zum Limit und werden
    weder geloescht noch umbenannt; Pflegefehler verhindern keinen Auftrag.
    """
    pattern = (re.escape(prefix) + r"-\d{4}-\d{2}-\d{2}_\d{6}"
               r"(?:_\d{6})?(?:-\d+)?(?:-[0-9a-f]{8})?\.log")
    try:
        found = sorted(name for name in os.listdir(directory)
                       if re.fullmatch(pattern, name))
    except OSError as exc:
        _notice(directory, "Rotation lesen", exc, fatal=False)
        return
    completed = 0
    for name in reversed(found):
        path = os.path.join(directory, name)
        try:
            if not stat.S_ISREG(os.lstat(path).st_mode):
                continue
            if _session is not None and path == _session.path and not _session._handle.closed:
                continue
            if not _inactive(path):
                continue
            completed += 1
            if completed <= keep:
                continue
            os.remove(path)
        except FileNotFoundError:
            continue
        except OSError as exc:
            if os.name == "nt" and getattr(exc, "winerror", None) in (32, 33):
                continue
            _notice(path, "Rotation entfernen", exc, fatal=False)


def open_session(directory=None, prefix="panel", keep=KEEP_FILES):
    """
    Legt die Sitzungsdatei an und gibt sie zurueck, None bei einem Fehler.

    Mehrfach aufrufbar: liegt im Prozess schon eine Sitzung, kommt diese
    zurueck. opsi_panel.pyw braucht das, um im Fehlerfall in dieselbe
    Datei nachzutragen.

    Exklusive Anlage mit Kollisionswiederholung; kein Anhaengen an eine
    fremde Sitzung. Erstes Schreiben und Flush gehoeren zum Oeffnen.
    Nach einem Ausfall kein stiller Neuversuch oder Ersatzdatei.
    """
    global _session, _attempted, _failure
    with LOCK:
        if _attempted:
            return _session if _session is not None and _session.state == "active" else None
        _attempted = True
        _failure = None
        _warned.clear()
        target = directory or logs_dir()
        path = target
        try:
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", prefix) or keep < 0:
                raise ValueError("Ungueltiges Logpraefix oder negatives Aufbewahrungslimit")
            os.makedirs(target, exist_ok=True)
            with _registry(target):
                for _attempt in range(100):
                    path = _free_name(target, prefix, datetime.datetime.now())
                    try:
                        handle = open(path, "x", encoding="utf-8", newline="\n")
                        break
                    except FileExistsError:
                        continue
                else:
                    raise OSError("Kein exklusiver Sitzungsname nach 100 Versuchen")
                try:
                    if os.name != "nt":
                        _lock(handle)
                    _session = Session(path, handle, _version())
                except BaseException:
                    handle.close()
                    raise
                _session.directory, _session.prefix, _session.keep = target, prefix, keep
                if _session.state == "failed":
                    _session.close()
                    return None
                _clean_up(target, prefix, keep)
        except (OSError, ValueError) as exc:
            _notice(path, "Oeffnen", exc)
            return None
        return _session


def session():
    """Die offene Sitzung, sonst None."""
    return _session


def write(line, msgid=None):
    """Eine Zeile ins Protokoll. Ohne offene Sitzung geschieht nichts."""
    if _session is not None:
        if isinstance(line, Entry):
            return _session.write(line.text, msgid=line.action, when=line.when)
        return _session.write(line, msgid)
    return False


def close():
    """Die Sitzung schliessen. Danach schreibt write() wieder ins Leere."""
    global _session, _attempted
    with LOCK:
        if _session is not None:
            _session.close()
            if hasattr(_session, "directory"):
                try:
                    with _registry(_session.directory):
                        _clean_up(_session.directory, _session.prefix, _session.keep)
                except OSError as exc:
                    _notice(_session.directory, "Rotation sperren", exc, fatal=False)
            _session = None
        _attempted = False
