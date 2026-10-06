#!/usr/bin/env python3
"""
regexworker.py - einen regulaeren Ausdruck mit Zeitgrenze auswerten.

urlRegex und urlUnpack schreibt der Benutzer, und sie laufen ueber fremden
Text - eine Seite des Herstellers, bis zu 8 MB. Ein ungluecklich gebauter
Ausdruck ("(a+)+$") kann dabei praktisch endlos rechnen (katastrophales
Ruecksetzen), und das Modul re kennt keine Zeitgrenze. Ein Faden hilft
nicht, er laesst sich nicht abbrechen. Deshalb laeuft die Auswertung in
einem eigenen Prozess, der nach TIMEOUT Sekunden beendet wird - nur
Standardbibliothek, dieselbe Datei ist Aufrufer und Arbeiter.

Der Preis ist ein Prozessstart je Auswertung (gemessen: 0,06 s fuer eine
kleine Antwort, 0,2 s fuer 8 MB). Die Zeitgrenze schliesst diesen Start
ein und ist deshalb grosszuegig: Auf einem Rechner unter Last - oder mit
einem Virenscanner, der jeden Start prueft - darf ein harmloser Ausdruck
nicht als "zu aufwendig" scheitern, sonst braeche "Von URL laden" grundlos
ab.

    matches(ausdruck, text)   -> die Treffer (Gruppe 1, sonst der ganze),
                                 ohne Dubletten, in der Reihenfolge im Text
    select(ausdruck, namen)   -> die Namen, auf die der Ausdruck passt
"""

import json
import os
import re
import subprocess
import sys

TIMEOUT = 10
MAX_RESULTS = 10000
MAX_PATTERN = 4096


class RegexError(Exception):
    pass


def _interpreter():
    """
    Der Interpreter fuer den Arbeiter. Aus pythonw.exe wird python.exe -
    ein Fenster geht dabei nicht auf (CREATE_NO_WINDOW). Gibt es die
    python.exe daneben nicht, tut es auch pythonw: Ein- und Ausgabe sind
    Rohre, eine Konsole braucht der Arbeiter nicht.
    """
    executable = sys.executable
    if os.path.basename(executable).lower() == "pythonw.exe":
        console = os.path.join(os.path.dirname(executable), "python.exe")
        if os.path.isfile(console):
            return console
    return executable


def _run(operation, expression, value, flags=0):
    if len(expression) > MAX_PATTERN:
        raise RegexError("Der Ausdruck ist zu lang (maximal {0} Zeichen).".format(MAX_PATTERN))
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    # Reines ASCII ueber das Rohr (ensure_ascii): Ein einzelnes Surrogat im
    # Text liesse sich nicht als UTF-8 schreiben. Der Schreibfaden von
    # subprocess stuerbe daran still, und der Arbeiter wartete bis zur
    # Zeitgrenze auf Eingabe - gemeldet wuerde dann "Ausdruck zu aufwendig".
    payload = json.dumps([operation, expression, value, flags])
    try:
        result = subprocess.run(
            [_interpreter(), "-I", "-B", os.path.abspath(__file__)],
            input=payload, capture_output=True, encoding="ascii",
            errors="replace", timeout=TIMEOUT, **options)
    except subprocess.TimeoutExpired as exc:
        raise RegexError(
            "Auswertung nach {0} Sekunden abgebrochen - der Ausdruck ist vermutlich "
            "zu aufwendig (verschachtelte Wiederholungen wie (a+)+).".format(TIMEOUT)) from exc
    except OSError as exc:
        raise RegexError("Regex-Auswertung konnte nicht gestartet werden: " + str(exc)) from exc
    try:
        data = json.loads(result.stdout)
    except ValueError as exc:
        raise RegexError("Regex-Auswertung ist fehlgeschlagen.") from exc
    if result.returncode or not isinstance(data, dict) or data.get("error"):
        raise RegexError((isinstance(data, dict) and data.get("error"))
                         or "Regex-Auswertung ist fehlgeschlagen.")
    return data["values"]


def matches(expression, text, flags=0):
    return _run("matches", expression, text, flags)


def select(expression, values, flags=0):
    return _run("select", expression, values, flags)


def main():
    try:
        operation, expression, value, flags = json.load(sys.stdin)
        pattern = re.compile(expression, flags)
        found = []
        seen = set()
        if operation == "select":
            for name in value:
                if pattern.search(name):
                    found.append(name)
                    if len(found) > MAX_RESULTS:
                        raise RegexError("Zu viele Treffer.")
        elif operation == "matches":
            for match in pattern.finditer(value):
                item = match.group(1) if pattern.groups else match.group(0)
                if item and item not in seen:
                    seen.add(item)
                    found.append(item)
                    if len(found) > MAX_RESULTS:
                        raise RegexError("Zu viele Treffer.")
        else:
            raise RegexError("Unbekannte Regex-Auswertung.")
        print(json.dumps({"values": found}))
    except (ValueError, re.error, RegexError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
