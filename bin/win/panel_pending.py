#!/usr/bin/env python3
"""
panel_pending.py - "Ausstehendes": alle Versionsunterschiede einer Art mit
einem Klick aufloesen, ohne die Zeilen einzeln auszuwaehlen.

Die Vergleichsspalten der Liste zeigen schon, was aussteht (siehe
panel_status.V_COLUMNS). Jede Art von Unterschied hat genau einen Ablauf:

    Hersteller neuer als lokal   Von URL laden, Analysieren, Hochladen,
                                 Paket bauen, Paket abholen
    lokal neuer als Server       Hochladen, Paket bauen, Paket abholen
    Server neuer als Depot       Auf Depot einspielen
    Server neuer als dist/       Paket abholen

Ausgefuehrt wird ueber denselben Runner wie "Alles ausfuehren"; neu ist nur,
WELCHE Zeilen es trifft. Das entscheidet plan() - ohne Tk, damit es sich
pruefen laesst. Bewusst NIE erfasst:

  * rote Dreiecke (links aelter als rechts): daraus wuerde ein Downgrade;
  * ein Produkt, das auf dem Depot fehlt: erstmals einspielen macht es fuer
    die Clients sichtbar, das bleibt eine Einzelentscheidung;
  * Einspielen und Abholen eines Stands, der auf dem Server noch nicht
    gebaut ist - eingespielt oder geholt wuerde sonst das alte Paket;
  * der Herstellerabgleich bei einer festen Adresse mit Versionsnummer -
    "Von URL laden" holte wieder die alte Datei.
"""

import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import panel_runner as runner_mod    # noqa: E402
import panel_status as status        # noqa: E402

NEWER = status.V_NEWER[0]
MISSING = status.V_MISSING[0]
BUILD = status.V_BUILD[0]

VENDOR = "vendor"
LOCAL = "local"
PUBLISH = "publish"
DIST = "dist"

# Die Arten in der Reihenfolge der Kette: (schluessel, beschriftung,
# schritte, braucht den Serverstand). Die Schritte sind die Namen aus
# panel_runner.ALL_STEPS; ihre Reihenfolge legt Runner.run ohnehin fest.
ACTIONS = (
    (VENDOR, "Neue Herstellerversionen übernehmen",
     ("fetch", "probe", "sync", "build", "retrieve"), False),
    (LOCAL, "Lokale Änderungen bauen", ("sync", "build", "retrieve"), True),
    (PUBLISH, "Gebaute Pakete einspielen", ("publish",), True),
    (DIST, "Pakete nach dist/ abholen", ("retrieve",), True),
)
LABELS = {key: label for key, label, _steps, _server in ACTIONS}
STEPS = {key: steps for key, _label, steps, _server in ACTIONS}
NEEDS_SERVER = {key: server for key, _label, _steps, server in ACTIONS}

MENU_TIP = ("Wählt alle Produkte mit einem bestimmten Versionsunterschied aus und "
            "führt die passenden Schritte aus - ohne die Zeilen einzeln zu wählen. "
            "Vorher nennt ein Fenster Produkte und Schritte.\n\n"
            "Neue Herstellerversionen übernehmen: Hersteller ⯈ lokal\n"
            "Lokale Änderungen bauen: lokal ⯈, ✗ oder ⛭ Server\n"
            "Gebaute Pakete einspielen: Server ⯈ Depot\n"
            "Pakete nach dist/ abholen: Server ⯈ oder ✗ dist/\n\n"
            "Rote ⯇ werden nie angefasst, und ein Produkt, das auf dem Depot "
            "fehlt, wird nicht erstmals eingespielt. Die Zahl in Klammern nennt, "
            "wie viele Produkte es trifft. Die drei unteren Einträge brauchen den "
            "Serverstand.")

# Gruende, aus denen eine Zeile mit Unterschied trotzdem nicht erfasst wird.
WHY_URL_VERSIONED = ("feste Adresse mit Versionsnummer - „Von URL laden“ holte die "
                     "alte Datei. Abhilfe: Produkt → Download-Adresse einrichten …")
WHY_URL_BROKEN = ("das Ablesen der Download-Adresse ist gescheitert. Abhilfe: "
                  "Produkt → Download-Adresse einrichten …")
WHY_URL_NONE = "keine Download-Adresse - die Datei wird von Hand abgelegt"
WHY_NO_INSTALLER = "die Installerdatei fehlt"
WHY_PROBE_STALE = "probe.json passt nicht zur Installerdatei - erst „Analysieren“"
WHY_NOT_BUILT = ("auf dem Server hochgeladen, aber noch nicht gebaut - erst "
                 "„" + LABELS[LOCAL] + "“")
WHY_BUILD_UNKNOWN = ("ob der Stand auf dem Server gebaut ist, ist unbekannt - "
                     "„Serverstand abrufen“ und erneut versuchen")
WHY_NEVER_PUBLISHED = ("auf dem Depot noch nicht eingespielt - das erste Einspielen "
                       "bleibt eine Einzelentscheidung")

URL_REASONS = {status.D_VERSIONED[0]: WHY_URL_VERSIONED,
               status.D_STALE[0]: WHY_URL_VERSIONED,
               status.D_BROKEN[0]: WHY_URL_BROKEN}
# Wo "Von URL laden" die aktuelle Datei holt: eine feste Adresse ohne
# Versionsnummer oder eine, die beim Laden abgelesen wird.
URL_CURRENT = (status.D_FIXED[0], status.D_RESOLVED[0])


# ---------------------------------------------------------------------
# Was erfasst wird - ohne Tk
# ---------------------------------------------------------------------

def plan(rows, server_known):
    """
    Welche Produkte jede Art erfasst.

    @param rows         je lokales Produkt ein Dict: "id" und die Zeichen der
                        Spalten vendor_local, local_server, server_depot,
                        server_dist und url; dazu "marker" (lines_marker()) und
                        "built": True, wenn der hochgeladene Stand gebaut ist,
                        False, wenn nicht, None, wenn unbekannt
    @param server_known True, wenn der Serverstand abgerufen ist
    @return {art: {"products": [ids], "skipped": [(id, grund)],
            "available": bool}} fuer jede Art aus ACTIONS
    """
    result = {key: {"products": [], "skipped": [],
                    "available": server_known or not NEEDS_SERVER[key]}
              for key in STEPS}

    def take(key, row, reason=""):
        if not result[key]["available"]:
            return
        if reason:
            result[key]["skipped"].append((row["id"], reason))
        else:
            result[key]["products"].append(row["id"])

    def source_problem(row):
        if row.get("marker") == "missing":
            return WHY_NO_INSTALLER
        if row.get("marker") == "stale":
            return WHY_PROBE_STALE
        return ""

    def built_problem(row):
        if row.get("built") is None:
            return WHY_BUILD_UNKNOWN
        return "" if row["built"] else WHY_NOT_BUILT

    for row in rows:
        if row.get("vendor_local") == NEWER:
            url = row.get("url", "")
            if url in URL_CURRENT:
                take(VENDOR, row)
            else:
                take(VENDOR, row, URL_REASONS.get(url, WHY_URL_NONE))
        if row.get("local_server") in (NEWER, MISSING, BUILD):
            take(LOCAL, row, source_problem(row))
        if row.get("server_depot") == NEWER:
            take(PUBLISH, row, built_problem(row))
        elif row.get("server_depot") == MISSING:
            take(PUBLISH, row, WHY_NEVER_PUBLISHED)
        if row.get("server_dist") in (NEWER, MISSING):
            take(DIST, row, built_problem(row))
    return result


def menu_label(key, entry):
    """Die Beschriftung im Menue: Anzahl oder, warum es nicht geht."""
    if not entry["available"]:
        return LABELS[key] + " (erst Serverstand abrufen)"
    return "{0} ({1})".format(LABELS[key], len(entry["products"]))


def oldest_check(checked):
    """
    Der aelteste Zeitpunkt einer Versionspruefung, lesbar - "" ohne einen.

    @param checked Liste der "checked_at"-Werte aus check.json (ISO-Format)
    """
    moments = []
    for value in checked:
        try:
            moments.append(datetime.datetime.fromisoformat(str(value)))
        except ValueError:
            continue
    return min(moments).strftime("%d.%m.%Y %H:%M") if moments else ""


def summary(key, entry, checked_at=""):
    """
    Der Text des Bestaetigungsfensters: was laeuft, fuer wen, und wer warum
    nicht. Ausgenommene Produkte stehen nach Grund zusammengefasst - zehn
    Mal derselbe Satz waere nur laut.
    """
    steps = " → ".join(runner_mod.STEP_LABELS[s] for s in STEPS[key])
    lines = ["Schritte: " + steps, ""]
    if entry["products"]:
        lines.append("{0} Produkt(e):".format(len(entry["products"])))
        lines += ["  " + product for product in entry["products"]]
    else:
        lines.append("Kein Produkt erfüllt die Bedingung.")
    groups = {}
    for product, reason in entry["skipped"]:
        groups.setdefault(reason, []).append(product)
    if groups:
        lines += ["", "Nicht erfasst:"]
        for reason, products in groups.items():
            lines.append("  " + ", ".join(products) + ":")
            lines.append("      " + reason)
    if key == VENDOR:
        lines += ["", "Nach „Von URL laden“ öffnet sich für jedes Produkt das "
                      "Bestätigungsfenster. „Verwerfen“ überspringt nur dieses Produkt.",
                  "Hat die geladene Datei dieselbe Version wie bisher, wird das Produkt "
                  "ohne Fenster übersprungen - dann passen Versionsprüfung und Download "
                  "nicht zusammen (das Protokoll sagt, wo)."]
        if checked_at:
            lines.append("Herstellerversionen zuletzt geprüft: " + checked_at
                         + " (ältester Stand der Liste). Ist das lange her: erst "
                         "„Versionen prüfen“.")
    if key == PUBLISH:
        lines += ["", "Danach steht das Paket den Clients zur Verfügung."]
    return "\n".join(lines)


# ---------------------------------------------------------------------
# Das Bestaetigungsfenster
# ---------------------------------------------------------------------

START = "start"
SELECT = "select"


def confirm(env, key, entry, checked_at=""):
    """
    Zeigt, was laufen wuerde, und fragt nach.

    @return START, SELECT (nur die Zeilen auswaehlen) oder None (Abbruch)
    """
    import tkinter as tk
    from tkinter import ttk

    window = tk.Toplevel(env.root)
    window.title(LABELS[key])
    window.transient(env.root)
    frame = ttk.Frame(window, padding=10)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    text = tk.Text(frame, width=90, height=18, wrap="word", font=("Consolas", 9))
    text.insert("1.0", summary(key, entry, checked_at))
    text.configure(state="disabled")
    text.grid(row=0, column=0, sticky="nsew")
    choice = {"value": None}

    def choose(value):
        choice["value"] = value
        window.destroy()

    buttons = ttk.Frame(frame)
    buttons.grid(row=1, column=0, sticky="ew", pady=(8, 0))
    can_run = bool(entry["products"])
    for label, value, tip, side in (
            ("Starten", START,
             "Wählt die genannten Produkte aus und führt die Schritte aus - wie "
             "„Alles ausführen“, nur für genau diese Produkte. Der Haken "
             "„Paketversion erhöhen“ gilt hier nicht.", "left"),
            ("Nur auswählen", SELECT,
             "Wählt die genannten Produkte in der Liste aus und startet nichts. "
             "Danach lässt sich jeder Schritt darauf anwenden, etwa „Alles "
             "ausführen und einspielen“.", "left"),
            ("Abbrechen", None, "", "right")):
        button = ttk.Button(buttons, text=label, command=lambda v=value: choose(v))
        if value is not None and not can_run:
            button.state(["disabled"])
        button.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
        if tip:
            env.with_note(button, tip)
    window.protocol("WM_DELETE_WINDOW", lambda: choose(None))
    window.bind("<Escape>", lambda _event: choose(None))
    window.grab_set()
    window.wait_window()
    return choice["value"]
