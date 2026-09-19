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

Damit liest ein Sammler (rsyslog, syslog-ng, Graylog, Zabbix) die Datei
ohne eigene Regel. Das Fenster bleibt unberuehrt: der Zeitstempel entsteht
erst hier, an der Dateigrenze, nie an der Zeile selbst. Sonst verschoeben
sich die ausgerichteten Spalten der Produktliste, und die Einfaerbung in
drain(), die Kopfzeilen an ihrem Anfang erkennt, liefe ins Leere.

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
import os
import platform
import threading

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
SEVERITY = {"error": 3, "warn": 4, "head": 5, "": 6}

# Schuetzt die Datei UND die Reihenfolge: opsi_panel.emit() haengt das
# Einreihen ins Fenster in denselben Abschnitt. Sonst koennten Datei und
# Fenster verschiedene Reihenfolgen zeigen, sobald zwei Arbeitsfaeden
# gleichzeitig melden - beim Start etwa der Werkzeugabgleich.
LOCK = threading.RLock()

# Die laufende Aktion, je Faden getrennt. Global waere falsch: der
# Werkzeugabgleich laeuft beim Start neben dem uebrigen Betrieb und
# ueberschriebe dessen Kennung.
_current = threading.local()

_session = None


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
    return ""


def severity(tag):
    """Schweregrad zu einer Einstufung aus classify()."""
    return SEVERITY.get(tag, SEVERITY[""])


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
        _current.block_depth = getattr(_current, "block_depth", 0) + 1
        return self

    def __exit__(self, *_error):
        _current.block_depth -= 1
        if _current.block_depth > 0:
            return False
        lines, _current.block = _current.block, None
        if lines and _session is not None:
            _session.write("\n".join(lines), msgid=_current.block_msgid,
                           _flush_block=True)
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


# ---------------------------------------------------------------------
# Die Sitzung
# ---------------------------------------------------------------------

class Session:
    """Eine offene Logdatei. Eine je Lauf des Programms."""

    def __init__(self, path, handle, version=""):
        self.path = path
        self._handle = handle
        # Die einzige Zeile mit strukturierten Daten. "origin" ist ein von
        # der IANA vergebenes SD-ID und braucht deshalb keine eigene
        # Unternehmensnummer; ein selbst erfundenes SD-ID haette eine
        # gebraucht.
        origin = '[origin software="%s"%s]' % (
            APP_NAME, ' swVersion="%s"' % version if version else "")
        self.write("Sitzung begonnen.", msgid="session", structured=origin)

    def write(self, line, msgid=None, structured=NIL, _flush_block=False):
        """
        Eine Meldung schreiben. Threadsicher, und nach jeder Meldung
        geflusht - ein Absturz ist genau der Fall, fuer den das Protokoll
        da ist.

        Ein Aufruf ergibt einen Datensatz, auch bei mehreren Zeilen.
        Steht gerade ein Block offen (siehe block), wird statt dessen
        gesammelt und am Ende des Blocks ein einziger Satz geschrieben.
        """
        if getattr(_current, "block", None) is not None and not _flush_block:
            _current.block.append(str(line))
            return
        if msgid is None:
            msgid = current_action()
        with LOCK:
            try:
                self._handle.write(
                    format_record(line, msgid, structured=structured) + "\n")
                self._handle.flush()
            except (OSError, ValueError):
                # Platte voll, Datei geschlossen: das Panel laeuft weiter.
                pass

    def close(self):
        with LOCK:
            try:
                self._handle.close()
            except OSError:
                pass


def logs_dir(root=None):
    """Der Ordner, in dem die Protokolle liegen."""
    return os.path.join(root or ROOT, "logs")


def _version():
    """Die Version des Frameworks, fuer die erste Zeile. Ohne ist es auch gut."""
    try:
        import tomllib
        with open(os.path.join(ROOT, "framework.toml"), "rb") as handle:
            return str(tomllib.load(handle).get("framework", {}).get("version", ""))
    except Exception:  # noqa: BLE001 - die Version ist Beiwerk
        return ""


def _free_name(directory, prefix, when):
    """
    Der Dateiname der Sitzung. Bei einer Kollision - zwei Starts in
    derselben Sekunde - haengt die Prozess-ID hintendran.
    """
    stamp = when.strftime("%Y-%m-%d_%H%M%S")
    path = os.path.join(directory, "%s-%s.log" % (prefix, stamp))
    if os.path.exists(path):
        path = os.path.join(directory, "%s-%s-%d.log" % (prefix, stamp, os.getpid()))
    return path


def _clean_up(directory, prefix, keep):
    """
    Nur die juengsten keep Dateien des eigenen Musters bleiben liegen.

    Sortiert wird ueber den Namen: der Zeitstempel darin ist so gebaut,
    dass alphabetisch gleich chronologisch ist, und das gilt auch dann
    noch, wenn jemand die Dateien einmal kopiert hat. Ein Loeschen darf
    nie den Start verhindern - unter Windows haelt ein zweites,
    gleichzeitig laufendes Panel seine Datei offen.
    """
    try:
        found = sorted(name for name in os.listdir(directory)
                       if name.startswith(prefix + "-") and name.endswith(".log"))
    except OSError:
        return
    for name in found[:max(0, len(found) - keep)]:
        try:
            os.remove(os.path.join(directory, name))
        except OSError:
            pass


def open_session(directory=None, prefix="panel", keep=KEEP_FILES):
    """
    Legt die Sitzungsdatei an und gibt sie zurueck, None bei einem Fehler.

    Mehrfach aufrufbar: liegt im Prozess schon eine Sitzung, kommt diese
    zurueck. opsi_panel.pyw braucht das, um im Fehlerfall in dieselbe
    Datei nachzutragen.

    Geoeffnet wird zum Anhaengen, nicht zum Ueberschreiben: sollten zwei
    Laeufe trotz allem denselben Namen waehlen, geht dadurch nichts
    verloren.
    """
    global _session
    with LOCK:
        if _session is not None:
            return _session
        try:
            target = directory or logs_dir()
            os.makedirs(target, exist_ok=True)
            path = _free_name(target, prefix, datetime.datetime.now())
            handle = open(path, "a", encoding="utf-8", newline="\n")
            _session = Session(path, handle, _version())
        except OSError:
            # Kein Schreibrecht, Laufwerk voll: ohne Datei weiterarbeiten.
            return None
        _clean_up(target, prefix, keep)
        return _session


def session():
    """Die offene Sitzung, sonst None."""
    return _session


def write(line, msgid=None):
    """Eine Zeile ins Protokoll. Ohne offene Sitzung geschieht nichts."""
    if _session is not None:
        _session.write(line, msgid)


def close():
    """Die Sitzung schliessen. Danach schreibt write() wieder ins Leere."""
    global _session
    with LOCK:
        if _session is not None:
            _session.close()
            _session = None
