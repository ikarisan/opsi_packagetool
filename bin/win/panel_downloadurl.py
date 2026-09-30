#!/usr/bin/env python3
"""
panel_downloadurl.py - das Fenster zum Einrichten einer Download-Adresse,
die sich selbst aktualisiert.

Eine feste Adresse mit Versionsnummer veraltet mit jedem Release, und
"Von URL laden" laedt dann still die alte Datei. Hier wird statt dessen
ein Ausdruck eingerichtet, der die Adresse bei jedem Laden von einer
Seite des Herstellers abliest - [source] urlPage, urlRegex, urlPick.

Der Kern des Fensters ist das Ausprobieren: die Seite wird EINMAL
geholt, danach wird der Ausdruck bei jedem Tastendruck gegen diesen Text
ausgewertet, ohne neue Anfrage. Treffer, Auswahl und fertige Adresse
stehen sofort da. Die Auswertung selbst macht versioncheck.py.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp                       # noqa: E402
import panel_status as status        # noqa: E402
import review as review_mod          # noqa: E402
import versioncheck                  # noqa: E402

# Die Mouse-Over-Texte der drei Felder. Sie stehen hier und nicht an den
# Feldern, weil das Bestaetigungsfenster (review.FIELDS) dieselben
# Erklaerungen braucht - siehe review.URL_TIPS.
TIPS = review_mod.URL_TIPS

INTRO = ("Enthält die Download-Adresse eine Versionsnummer, veraltet sie mit dem "
         "nächsten Release, und „Von URL laden“ holt still die alte Datei. Hier "
         "wird die Adresse statt dessen bei jedem Laden von einer Seite des "
         "Herstellers abgelesen.\n\n"
         "1. „Seite holen“ lädt die Seite einmal.  2. Den Ausdruck anpassen - "
         "das Ergebnis erscheint sofort unten.  3. „Adresse ermitteln“ prüft die "
         "gefundene Adresse (nur Kopfzeilen, kein Download).  4. „Übernehmen“.")


def show_download_url(env):
    """Richtet urlPage, urlRegex und urlPick fuer das gewaehlte Produkt ein."""
    import tkinter as tk
    from tkinter import messagebox, ttk

    products = env.selected_products()
    if len(products) != 1:
        messagebox.showinfo(
            "Ein Produkt auswählen",
            "Bitte genau ein Produkt in der Liste auswählen. Die Download-Adresse "
            "gehört zu einem bestimmten Hersteller.")
        return
    product_id = products[0]
    toml_path = os.path.join(status.ROOT, "products", product_id, "product.toml")
    try:
        source = versioncheck.read_source(product_id)
    except versioncheck.CheckError as exc:
        messagebox.showerror("product.toml", str(exc))
        return

    window = tk.Toplevel(env.root)
    window.title("Download-Adresse einrichten - " + product_id)
    window.transient(env.root)
    frame = ttk.Frame(window, padding=10)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)

    ttk.Label(frame, text=INTRO, wraplength=760, justify="left").grid(
        row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))

    fixed = (source.get("url") or "").strip()
    ttk.Label(frame, text="Bisher (url):").grid(row=1, column=0, sticky="w")
    fixed_label = ttk.Label(frame, text=fixed or "(keine feste Adresse)",
                            foreground="#555")
    fixed_label.grid(row=1, column=1, columnspan=2, sticky="w", pady=2)
    env.with_note(fixed_label, TIPS["url"])

    page_var = tk.StringVar(value=(source.get("urlPage") or "").strip())
    regex_var = tk.StringVar(value=(source.get("urlRegex") or "").strip())
    pick_var = tk.StringVar(value=(source.get("urlPick") or "").strip() or "first")

    # Ohne eigenen Ausdruck, aber mit einer GitHub-Release-Adresse: der
    # Vorschlag steht gleich im Feld. Eingetragen wird er erst mit
    # "Uebernehmen".
    suggested = ""
    if not regex_var.get():
        suggested = versioncheck.github_download_regex(fixed)
        regex_var.set(suggested)

    rows = (("urlPage", ttk.Entry(frame, textvariable=page_var, width=80)),
            ("urlRegex", ttk.Entry(frame, textvariable=regex_var, width=80,
                                   font=("Consolas", 9))),
            ("urlPick", ttk.Combobox(frame, textvariable=pick_var, width=12,
                                     state="readonly",
                                     values=versioncheck.PICK_MODES)))
    for number, (key, widget) in enumerate(rows, start=2):
        label = ttk.Label(frame, text=key + ":")
        label.grid(row=number, column=0, sticky="w", pady=2)
        widget.grid(row=number, column=1, columnspan=2,
                    sticky="w" if key == "urlPick" else "ew", pady=2)
        env.with_note(label, TIPS[key])
        env.with_note(widget, TIPS[key])

    result = tk.Text(frame, height=14, width=100, wrap="word", font=("Consolas", 9))
    result.grid(row=6, column=0, columnspan=3, sticky="nsew", pady=(8, 4))
    frame.rowconfigure(6, weight=1)

    # Die einmal geholte Seite: (adresse, text). Der Ausdruck wird gegen
    # diesen Text ausgewertet, solange sich die Seite nicht aendert.
    page_state = {"page": "", "text": None}

    def say(text):
        result.delete("1.0", "end")
        result.insert("1.0", text)

    def current_source():
        values = dict(source)
        values["urlPage"] = page_var.get().strip()
        values["urlRegex"] = regex_var.get().strip()
        values["urlPick"] = pick_var.get().strip()
        return values

    def evaluate(*_args):
        """Laeuft bei jeder Aenderung am Ausdruck - ohne Netz."""
        if page_state["text"] is None:
            return
        found = versioncheck.evaluate_download(
            page_state["text"], current_source(), page_state["page"])
        lines = ["Seite  : " + page_state["page"],
                 "Antwort: {0} Zeichen, {1} Treffer".format(
                     len(page_state["text"]), found["count"]), ""]
        for match in found["matches"]:
            lines.append(("* " if match == found["chosen"] else "  ") + match)
        if found["count"] > len(found["matches"]):
            lines.append("  ... und {0} weitere".format(
                found["count"] - len(found["matches"])))
        lines.append("")
        if found["error"]:
            lines.append("FEHLER: " + found["error"])
        else:
            lines.append("Gewählt (*): " + found["chosen"])
            lines.append("Adresse    : " + found["url"])
            lines.append("")
            lines.append("„Adresse ermitteln“ prüft sie, ohne die Datei zu laden.")
        say("\n".join(lines))

    def fetch_page():
        values = current_source()
        version = ""
        env.busy(True, "Seite wird geholt ...")
        env.root.update_idletasks()
        try:
            if "{version}" in values["urlPage"]:
                version, error = versioncheck.fetch_version(values, ofwhttp.load_config())
                if error:
                    say("Für {version} in urlPage wird die Herstellerversion "
                        "gebraucht, die Versionsprüfung scheiterte aber:\n" + error)
                    return
            page = versioncheck.download_page(values, version)
            text = ofwhttp.get_text(page, cfg=ofwhttp.load_config(),
                                    max_bytes=8 * 1024 * 1024, accept=None)
        except (versioncheck.CheckError, ofwhttp.DownloadError) as exc:
            say(str(exc))
            return
        finally:
            env.busy(False, "Bereit.")
        page_state["page"], page_state["text"] = page, text
        evaluate()

    def check_address():
        if page_state["text"] is None:
            say("Erst „Seite holen“.")
            return
        found = versioncheck.evaluate_download(
            page_state["text"], current_source(), page_state["page"])
        if found["error"]:
            evaluate()
            return
        env.busy(True, "Adresse wird geprüft ...")
        env.root.update_idletasks()
        try:
            details = ofwhttp.probe_details(found["url"], cfg=ofwhttp.load_config())
        except ofwhttp.DownloadError as exc:
            say("Adresse: " + found["url"] + "\n\nFEHLER: " + str(exc))
            return
        finally:
            env.busy(False, "Bereit.")
        say("\n".join(["Adresse  : " + found["url"]]
                      + versioncheck.describe_probe(details)))

    def apply():
        values = current_source()
        for key in ("urlPage", "urlRegex", "urlPick"):
            value = values[key]
            if key == "urlPick" and value == "first":
                value = ""
            # Leere Werte nur schreiben, wo der Schluessel schon steht -
            # sonst bekaeme jede product.toml drei leere Zeilen.
            if not value and key not in source:
                continue
            review_mod.set_value(toml_path, "source", key, value)
            env.emit("  product.toml: [source] {0} = \"{1}\"".format(key, value))
        window.destroy()
        # Gleich einmal pruefen: dann steht das Ergebnis sofort in der
        # Spalte URL, und eine unpassende Angabe faellt jetzt auf.
        try:
            checked = versioncheck.check(product_id, cfg=ofwhttp.load_config())
        except versioncheck.CheckError as exc:
            env.emit("  " + str(exc))
            checked = None
        if checked and checked.get("download_error"):
            env.emit("  Probelauf: Adresse nicht ermittelt - " + versioncheck.short(
                checked["download_error"]))
        elif checked and checked.get("download_url"):
            env.emit("  Probelauf: Adresse " + checked["download_url"])
        env.refresh_tree()

    regex_var.trace_add("write", evaluate)
    pick_var.trace_add("write", evaluate)

    buttons = ttk.Frame(frame)
    buttons.grid(row=7, column=0, columnspan=3, sticky="ew")
    for text, command, tip, side in (
            ("Seite holen", fetch_page,
             "Lädt urlPage - bei leerem Feld die Antwort von checkUrl - einmal in "
             "den Speicher. Danach wird der Ausdruck bei jeder Änderung sofort "
             "dagegen ausgewertet, ohne neue Anfrage.", "left"),
            ("Adresse ermitteln", check_address,
             "Fragt die gefundene Adresse an, liest aber nur die Kopfzeilen: "
             "Ziel nach Weiterleitungen, Dateiname beim Hersteller, Typ und "
             "Größe. Heruntergeladen wird nichts.", "left"),
            ("Übernehmen", apply,
             "Schreibt urlPage, urlRegex und urlPick nach product.toml und "
             "prüft einmal. Ab dann gilt [source] url für „Von URL laden“ "
             "nicht mehr.", "right"),
            ("Abbrechen", window.destroy, "", "right")):
        button = ttk.Button(buttons, text=text, command=command)
        button.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
        if tip:
            env.with_note(button, tip)

    if suggested:
        say("Vorschlag aus der GitHub-Adresse in url - die Versionsnummern im "
            "Dateinamen sind durch [\\d.]+ ersetzt. Die Adresse steht dann in "
            "der Antwort von checkUrl, urlPage bleibt leer.\n\n"
            "„Seite holen“ zeigt, was der Ausdruck trifft.")
    elif not regex_var.get():
        say("Noch kein Ausdruck. Über den Feldern stehen Beispiele (Maus darauf "
            "halten). Meist hilft es, erst „Seite holen“ und dann im Ergebnis "
            "nach .msi oder .exe zu suchen.")
    else:
        say("„Seite holen“ zeigt, was der eingetragene Ausdruck trifft.")
