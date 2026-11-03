#!/usr/bin/env python3
"""
panel_downloadurl.py - das Fenster zum Einrichten einer Download-Adresse,
die sich selbst aktualisiert.

Eine feste Adresse mit Versionsnummer veraltet mit jedem Release, und
"Von URL laden" laedt dann still die alte Datei. Hier wird statt dessen
eine Regel eingerichtet, die die Adresse bei jedem Laden von einer Seite
des Herstellers abliest - [source] urlPage, urlRegex, urlPick. Dazu
urlUnpack fuer Hersteller, die den Installer in ein ZIP-Archiv packen:
welche Datei daraus genommen wird.

Der Kern des Fensters ist das Ausprobieren: die Seite wird EINMAL
geholt, danach wird der Ausdruck bei jedem Tastendruck gegen diesen Text
ausgewertet, ohne neue Anfrage. Treffer, Auswahl und fertige Adresse
stehen sofort da. Ermitteln und Auswerten macht downloadurl.py.

Was das Fenster entscheidet, steht als Funktion ohne Tk vor dem Fenster:
prefill() (womit die Felder anfangen), page_hint() (welche Seite gilt)
und plan() (was "Uebernehmen" schreibt). So laesst es sich pruefen, ohne
ein Fenster zu oeffnen.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import downloadurl                   # noqa: E402
import ofwhttp                       # noqa: E402
import panel_status as status        # noqa: E402
import panel_widgets                 # noqa: E402
import review as review_mod          # noqa: E402
import versioncheck                  # noqa: E402

# Die Mouse-Over-Texte der Felder. Sie stehen hier und nicht an den
# Feldern, weil das Bestaetigungsfenster (review.FIELDS) dieselben
# Erklaerungen braucht - siehe review.URL_TIPS.
TIPS = review_mod.URL_TIPS

KEYS = ("urlPage", "urlRegex", "urlPick", "urlUnpack")

INTRO = ("Enthält die Download-Adresse eine Versionsnummer, veraltet sie mit dem "
         "nächsten Release, und „Von URL laden“ holt still die alte Datei. Hier "
         "wird die Adresse statt dessen bei jedem Laden von einer Seite des "
         "Herstellers abgelesen.\n\n"
         "Am schnellsten: „Vorschlag einsetzen“ bildet Seite und Ausdruck aus der "
         "bisherigen Adresse und zeigt sofort, was sie treffen. Sonst: "
         "1. „Seite holen“ lädt die Seite einmal.  2. Den Ausdruck anpassen - das "
         "Ergebnis erscheint beim Tippen - oder in der Liste „Dateien auf der "
         "Seite“ die richtige Datei doppelt anklicken.  3. „Adresse ermitteln“ "
         "prüft die gefundene Adresse (nur Kopfzeilen, kein Download).  "
         "4. „Übernehmen“.")

FILES_TIP = ("Alle Dateien, auf die die geholte Seite verweist, in der Reihenfolge der "
             "Seite. Grün markiert ist die Datei, die der Ausdruck gerade wählt.\n\n"
             "Doppelklick (oder „Ausdruck aus Auswahl“) bildet aus der Datei den "
             "Ausdruck: Versionsnummern im Dateinamen werden zu [\\d.]+, alles andere "
             "bleibt wörtlich. Gespeichert wird also nicht die Position in der Liste - "
             "die verschiebt sich, sobald der Hersteller eine Datei hinzufügt -, "
             "sondern ein Ausdruck, der auch die nächste Version findet.")
FILTER_LABEL = "nur verwendbare Installer"
FILTER_TIP = ("Zeigt nur Dateien, die das Framework verarbeiten kann: "
              + ", ".join(downloadurl.INSTALLER_SUFFIXES) + ". Ein .zip packt "
              "„Von URL laden“ aus (urlUnpack wählt die Datei darin).\n\n"
              "Ohne Haken stehen alle Dateien der Seite in der Liste: Prüfsummen, "
              "Signaturen, Pakete für andere Systeme (.sig, .DIGEST, .dmg, "
              ".AppImage ...) und Formate, für die es hier keinen Installer-Typ "
              "gibt (.7z, .msix, .appx, .cab).")
FROM_SELECTION_TIP = ("Bildet aus der in der Liste gewählten Datei den Ausdruck und "
                      "trägt ihn ins Feld urlRegex ein - wie ein Doppelklick auf die "
                      "Datei. Danach steht darunter, ob er genau diese Datei trifft.\n\n"
                      "Geschrieben wird erst mit „Übernehmen“.")

CHECK_LABEL = "Diese Seite auch als Versionsprüfung eintragen (checkUrl)"
CHECK_TIP = ("Für dieses Produkt ist noch keine Versionsprüfung eingerichtet. Die "
             "Releases-API von GitHub nennt in derselben Antwort auch die Version "
             "(tag_name).\n\n"
             "Mit Haken trägt „Übernehmen“ die Seite als checkUrl ein, dazu "
             "checkJson = tag_name und einen Ausdruck für die Versionsnummer. "
             "urlPage bleibt dann leer - gelesen wird die Antwort der Prüfadresse, "
             "eine Anfrage für beides. Danach füllt „Versionen prüfen“ die Spalte "
             "„Version Hersteller“.\n\n"
             "Passt die abgelesene Version nicht (jedes Projekt schreibt seinen Tag "
             "anders): Produkt → Prüfadresse suchen …\n\n"
             "Ausgegraut, wenn es schon eine Prüfadresse gibt oder die Seite keine "
             "Releases-API von GitHub ist.")


# ---------------------------------------------------------------------
# Was das Fenster entscheidet - ohne Tk
# ---------------------------------------------------------------------

def prefill(source):
    """
    Womit die Felder anfangen: (werte, vorgeschlagen).

    Was in product.toml steht, bleibt. Wo nichts steht und [source] url
    eine GitHub-Release-Adresse ist, steht gleich der Vorschlag im Feld -
    der Ausdruck und die Seite dazu. "vorgeschlagen" nennt die Schluessel,
    die so gefuellt wurden; geschrieben wird erst mit "Uebernehmen".
    """
    values = {key: str(source.get(key) or "").strip() for key in KEYS}
    values["urlPick"] = values["urlPick"] or "first"
    suggested = []
    if not values["urlRegex"]:
        values["urlRegex"] = downloadurl.github_regex(source.get("url"))
        if values["urlRegex"]:
            suggested.append("urlRegex")
    if not values["urlPage"]:
        # Die Seite dazu, wenn der Ausdruck gerade vorgeschlagen wurde (er
        # passt nur auf die Releases-API) oder wenn es sonst gar keine gaebe.
        page = downloadurl.suggest_page(dict(source, **values))
        if page and ("urlRegex" in suggested
                     or not downloadurl.effective_page(source)[0]):
            values["urlPage"] = page
            suggested.append("urlPage")
    return values, suggested


def page_hint(values):
    """
    Der Satz unter dem Feld urlPage - welche Seite gelesen wird:
    (text, fehlt). values ist [source] mit dem Stand der Felder.
    """
    page, origin = downloadurl.effective_page(values)
    if origin == downloadurl.FROM_PAGE:
        if "{version}" in page and not str(values.get("checkUrl") or "").strip():
            return ("{version} ist die Herstellerversion und braucht eine "
                    "Versionsprüfung (checkUrl) - die gibt es noch nicht."), True
        return ("{version} wird durch die Herstellerversion aus der "
                "Versionsprüfung ersetzt." if "{version}" in page else ""), False
    if origin == downloadurl.FROM_CHECK:
        return "Leer - gelesen wird die Antwort der Prüfadresse (checkUrl): " + page, False
    return ("Leer, und eine Prüfadresse gibt es nicht - hier gehört die Seite hin, "
            "auf der die Download-Adresse steht. „Vorschlag einsetzen“ hilft."), True


def can_add_check(source, values):
    """True, wenn die Seite auch die Versionspruefung des Produkts werden kann."""
    return (not str(source.get("checkUrl") or "").strip()
            and downloadurl.is_github_release_api(values.get("urlPage")))


def candidate_note(url, expression, found):
    """
    Was zu einem Ausdruck zu sagen ist, der aus einer Datei der Liste
    gebildet wurde: trifft er genau diese Datei, und bleibt er bei der
    naechsten Version gueltig?

    @param url        die in der Liste gewaehlte Adresse
    @param expression der daraus gebildete Ausdruck
    @param found      downloadurl.evaluate() mit diesem Ausdruck
    @return Zeilen fuer das Ergebnisfeld
    """
    name = downloadurl.file_name(url)
    if found["error"]:
        lines = ["ACHTUNG: Der aus " + name + " gebildete Ausdruck wählt keine Adresse:",
                 "  " + found["error"].splitlines()[0]]
    elif found["url"] != url:
        lines = ["ACHTUNG: Der aus " + name + " gebildete Ausdruck trifft "
                 "{0} Dateien, gewählt wird aber eine andere:".format(found["count"]),
                 "  " + found["url"],
                 "urlPick = highest nimmt die höchste Versionsnummer; sonst den "
                 "Ausdruck von Hand enger fassen."]
    elif found["count"] > 1:
        lines = ["Der Ausdruck trifft {0} Dateien; gewählt wird {1} (urlPick). Steht "
                 "die gewünschte Datei beim nächsten Release nicht mehr an dieser "
                 "Stelle, wäre es eine andere - besser den Ausdruck enger fassen."
                 .format(found["count"], name)]
    else:
        lines = ["Der Ausdruck trifft genau " + name + "."]
    if not downloadurl.has_version_pattern(expression):
        lines.append("HINWEIS: Im Dateinamen steht keine Versionsnummer mit Punkten - "
                     "der Ausdruck trifft nur genau diesen Namen. Ändert sich der "
                     "Name mit jeder Version, die Zahl darin von Hand durch \\d+ "
                     "ersetzen.")
    elif not found["error"] and found["url"] == url:
        lines.append("Die Versionsnummer ist offen ([\\d.]+): Er findet auch die "
                     "nächste Version, solange der Hersteller das Namensschema behält.")
    return lines


def plan(source, values, with_check=False):
    """
    Was "Uebernehmen" nach product.toml schreibt: ([(schluessel, wert)], fehler).

    Mit Fehler wird nichts geschrieben. with_check traegt die Seite
    zusaetzlich als Versionspruefung ein (siehe CHECK_TIP) - nur wo
    can_add_check() das zulaesst.
    """
    values = {key: str(values.get(key) or "").strip() for key in KEYS}
    for key in ("urlRegex", "urlUnpack"):
        problem = review_mod.check_field_value(
            {"key": "source." + key, "kind": "text", "label": key}, values[key])
        if problem:
            return [], problem

    writes = []
    if with_check and can_add_check(source, values):
        writes = [(key, value) for key, value in
                  downloadurl.github_check_settings(values["urlPage"]).items()
                  if value or key in source]
        # Dieselbe Antwort fuer beides: urlPage bleibt leer.
        values["urlPage"] = ""
    after = dict(source, **dict(writes))
    after.update(values)
    page, _origin = downloadurl.effective_page(after)
    if (values["urlRegex"] and "{version}" in page
            and not str(after.get("checkUrl") or "").strip()):
        return [], ("urlPage enthält {version}. Das ist die Herstellerversion aus "
                    "der Versionsprüfung - dafür muss erst eine Prüfadresse "
                    "(checkUrl) eingerichtet sein: Produkt → Prüfadresse suchen …")
    if values["urlRegex"] and not downloadurl.effective_page(after)[0]:
        return [], ("Es fehlt die Seite, auf der die Download-Adresse steht "
                    "(urlPage). Ohne sie könnte „Von URL laden“ nichts ermitteln. "
                    "„Vorschlag einsetzen“ trägt sie ein, wo sie sich aus der "
                    "bisherigen Adresse ergibt.")
    for key in KEYS:
        value = values[key]
        if key == "urlPick" and value == "first":
            value = ""
        # Leere Werte nur schreiben, wo der Schluessel schon steht - sonst
        # bekaeme jede product.toml leere Zeilen.
        if not value and key not in source:
            continue
        writes.append((key, value))
    return writes, ""


# ---------------------------------------------------------------------
# Das Fenster
# ---------------------------------------------------------------------

def show_download_url(env):
    """Richtet urlPage, urlRegex, urlPick und urlUnpack fuer das gewaehlte Produkt ein."""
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

    start, suggested = prefill(source)
    page_var = tk.StringVar(value=start["urlPage"])
    regex_var = tk.StringVar(value=start["urlRegex"])
    pick_var = tk.StringVar(value=start["urlPick"])
    unpack_var = tk.StringVar(value=start["urlUnpack"])
    check_var = tk.BooleanVar(value=True)

    def field(row, key, widget, sticky="ew"):
        label = ttk.Label(frame, text=key + ":")
        label.grid(row=row, column=0, sticky="w", pady=2)
        widget.grid(row=row, column=1, columnspan=2, sticky=sticky, pady=2)
        env.with_note(label, TIPS[key])
        env.with_note(widget, TIPS[key])

    field(2, "urlPage", ttk.Entry(frame, textvariable=page_var, width=80))
    # Welche Seite gilt, steht unter dem Feld: dass eine leere urlPage "die
    # Antwort der Pruefadresse" heisst, sieht man dem leeren Feld nicht an.
    hint_label = ttk.Label(frame, text="", foreground="#555", wraplength=640,
                           justify="left")
    hint_label.grid(row=3, column=1, columnspan=2, sticky="w")
    env.with_note(hint_label,
                  "Welche Seite „Seite holen“ und „Von URL laden“ lesen. Ist "
                  "urlPage leer, ist es die Antwort der Prüfadresse (checkUrl) - "
                  "bei GitHub nennt die Releases-API Version und Adressen in "
                  "einer Antwort. Gibt es keine Prüfadresse, muss die Seite hier "
                  "stehen.")
    field(4, "urlRegex", ttk.Entry(frame, textvariable=regex_var, width=80,
                                   font=("Consolas", 9)))
    field(5, "urlPick", ttk.Combobox(frame, textvariable=pick_var, width=12,
                                     state="readonly", values=downloadurl.PICK_MODES),
          sticky="w")
    field(6, "urlUnpack", ttk.Entry(frame, textvariable=unpack_var, width=80,
                                    font=("Consolas", 9)))
    check_box = ttk.Checkbutton(frame, text=CHECK_LABEL, variable=check_var)
    check_box.grid(row=7, column=1, columnspan=2, sticky="w", pady=(2, 0))
    env.with_note(check_box, CHECK_TIP)

    # Die Dateien der geholten Seite. Steht die richtige nicht vorn, wird
    # der Ausdruck aus ihr gebildet statt von Hand geschrieben.
    files_box = ttk.Frame(frame)
    files_box.grid(row=8, column=0, columnspan=3, sticky="nsew", pady=(8, 0))
    files_box.columnconfigure(0, weight=1)
    files_box.rowconfigure(1, weight=1)
    files_head = ttk.Frame(files_box)
    files_head.grid(row=0, column=0, columnspan=2, sticky="ew")
    files_label = ttk.Label(files_head, text="Dateien auf der Seite: (erst „Seite holen“)")
    files_label.pack(side="left")
    env.with_note(files_label, FILES_TIP)
    filter_var = tk.BooleanVar(value=True)
    filter_box = ttk.Checkbutton(files_head, text=FILTER_LABEL, variable=filter_var)
    filter_box.pack(side="left", padx=(12, 0))
    env.with_note(filter_box, FILTER_TIP)
    from_selection = ttk.Button(files_head, text="Ausdruck aus Auswahl")
    from_selection.pack(side="right")
    env.with_note(from_selection, FROM_SELECTION_TIP)
    files = ttk.Treeview(files_box, columns=("adresse",), selectmode="browse", height=7)
    files.heading("#0", text="Datei")
    files.heading("adresse", text="Adresse")
    files.column("#0", width=260, anchor="w")
    files.column("adresse", width=480, anchor="w")
    files.tag_configure("chosen", background="#d8f0d8")
    files.grid(row=1, column=0, sticky="nsew")
    files_scroll = ttk.Scrollbar(files_box, orient="vertical", command=files.yview)
    files_scroll.grid(row=1, column=1, sticky="ns")
    files.configure(yscrollcommand=files_scroll.set)
    env.with_note(files, FILES_TIP)
    frame.rowconfigure(8, weight=1)

    result = tk.Text(frame, height=10, width=100, wrap="word", font=("Consolas", 9))
    result.grid(row=9, column=0, columnspan=3, sticky="nsew", pady=(8, 4))
    frame.rowconfigure(9, weight=1)

    # Die einmal geholte Seite. Der Ausdruck wird gegen diesen Text
    # ausgewertet, solange sich die Seite nicht aendert.
    page_state = {"page": "", "origin": "", "version": "", "text": None}
    task_state = {"timer": None, "pending": False}
    # files_state: die Dateien der Seite, welche Zeile welche Adresse ist,
    # und welche Adresse der Ausdruck gerade waehlt.
    files_state = {"all": [], "rows": {}, "chosen": ""}
    # Was zu einem aus der Liste gebildeten Ausdruck zu sagen ist - es
    # bleibt stehen, solange genau dieser Ausdruck im Feld steht.
    note_state = {"regex": "", "lines": []}
    action_buttons = [from_selection]

    def say(text):
        result.delete("1.0", "end")
        result.insert("1.0", text)

    def current_source():
        values = dict(source)
        values["urlPage"] = page_var.get().strip()
        values["urlRegex"] = regex_var.get().strip()
        values["urlPick"] = pick_var.get().strip()
        values["urlUnpack"] = unpack_var.get().strip()
        return values

    def resume_evaluation():
        if task_state["pending"]:
            task_state["pending"] = False
            evaluate()

    task = panel_widgets.DialogTask(env, say, action_buttons, idle=resume_evaluation,
                                    log_action="downloadurl", product_id=product_id)
    run = task.run

    def close():
        if task.closed:
            return
        task.closed = True
        if task_state["timer"] is not None:
            env.root.after_cancel(task_state["timer"])
        window.destroy()

    window.protocol("WM_DELETE_WINDOW", close)
    window.bind("<Destroy>", lambda event: close() if event.widget == window else None)

    def fill_files():
        """Die Liste neu fuellen - nach dem Holen und beim Umschalten des Filters."""
        files.delete(*files.get_children())
        files_state["rows"] = {}
        shown = [entry for entry in files_state["all"]
                 if not filter_var.get() or downloadurl.is_installer(entry["name"])]
        for entry in shown:
            tags = ("chosen",) if entry["url"] == files_state["chosen"] else ()
            row = files.insert("", "end", text=entry["name"], values=(entry["url"],),
                               tags=tags)
            files_state["rows"][row] = entry["url"]
        if page_state["text"] is None:
            files_label.configure(text="Dateien auf der Seite: (erst „Seite holen“)")
        elif not files_state["all"]:
            files_label.configure(text="Dateien auf der Seite: keine Verweise auf Dateien gefunden")
        else:
            files_label.configure(text="Dateien auf der Seite: {0} von {1}".format(
                len(shown), len(files_state["all"])))

    def mark_chosen(url):
        """Gruen markieren, welche Datei der Ausdruck gerade waehlt."""
        files_state["chosen"] = url
        for row, row_url in files_state["rows"].items():
            files.item(row, tags=("chosen",) if row_url == url else ())
            if row_url == url:
                files.see(row)

    def display_evaluation(values):
        found, proposal = values
        mark_chosen("" if found["error"] else found["url"])
        lines = downloadurl.describe(found)
        if note_state["regex"] and note_state["regex"] == regex_var.get().strip():
            lines += [""] + note_state["lines"]
        elif found["error"] and proposal and proposal != regex_var.get().strip():
            # Trifft der eingetragene Ausdruck nichts, der Vorschlag aus
            # der festen Adresse aber schon, steht er gleich dabei.
            lines += ["", "VORSCHLAG aus der bisherigen Adresse (url) - trifft auf "
                          "dieser Seite:", "  " + proposal,
                      "„Vorschlag einsetzen“ trägt ihn ins Feld urlRegex ein."]
        elif not found["error"]:
            lines += ["", "„Adresse ermitteln“ prüft sie, ohne die Datei zu laden."]
        say("\n".join(lines))

    def evaluate(*_args):
        if task.closed or page_state["text"] is None:
            return
        if task_state["timer"] is not None:
            env.root.after_cancel(task_state["timer"])

        def start_evaluation():
            task_state["timer"] = None
            if task.running:
                task_state["pending"] = True
                return
            if page_state["text"] is None:
                return
            snapshot = current_source()
            cached = dict(page_state)

            def work():
                found = downloadurl.evaluate(cached["text"], snapshot, cached["page"])
                found.update(origin=cached["origin"], version=cached["version"], text=cached["text"])
                proposal = downloadurl.suggest_regex(fixed, cached["text"]) if found["error"] else ""
                return found, proposal

            run(work, display_evaluation, "Ausdruck wird ausgewertet ...",
                lambda: snapshot == current_source() and cached == page_state)

        task_state["timer"] = env.root.after(150, start_evaluation)

    def page_changed(*_args):
        """Die Seite im Feld ist nicht mehr die geholte: nichts Altes auswerten."""
        text, missing = page_hint(current_source())
        hint_label.configure(text=text, foreground="#b00020" if missing else "#555")
        possible = can_add_check(source, current_source())
        check_box.state(["!disabled"] if possible else ["disabled"])
        if page_state["text"] is not None or task.running:
            say("Die Seite hat sich geändert. „Seite holen“ lädt sie neu.")
        page_state.update(page="", origin="", version="", text=None)
        files_state.update(all=[], chosen="")
        fill_files()

    def fetch_page(then=None):
        if task.running or task.closed:
            return
        page_state.update(page="", origin="", version="", text=None)
        files_state.update(all=[], chosen="")
        fill_files()
        snapshot = current_source()

        def work():
            found = downloadurl.fetch_page(snapshot, cfg=ofwhttp.load_config())
            found["candidates"] = (downloadurl.candidates(found["text"], found["page"])
                                   if found["text"] is not None else [])
            return found

        def finished(found):
            if found["text"] is None:
                lines = downloadurl.describe(found)
                # Fehlt nur die Seite, und ergibt sie sich aus der
                # bisherigen Adresse: sagen, wo sie ist und wie sie ins
                # Feld kommt - sonst steht da nur, was fehlt.
                page = downloadurl.suggest_page(current_source())
                if page and not page_var.get().strip():
                    lines += ["", "Für die bisherige Adresse (url) stehen die Dateien auf",
                              "  " + page,
                              "„Vorschlag einsetzen“ trägt diese Seite ein."]
                say("\n".join(lines))
                return
            page_state.update(page=found["page"], origin=found["origin"],
                              version=found["version"], text=found["text"])
            files_state["all"] = found["candidates"]
            fill_files()
            if then:
                env.root.after(0, then)
            else:
                evaluate()

        run(work, finished, "Seite wird geholt ...",
            lambda: downloadurl.effective_page(snapshot) == downloadurl.effective_page(current_source()))

    def insert_suggestion():
        if task.running or task.closed:
            return
        if not fixed:
            say("Kein Vorschlag möglich: Das Produkt hat keine feste Adresse "
                "([source] url), aus deren Dateiname sich ein Ausdruck bilden "
                "ließe. Über dem Feld urlRegex stehen Beispiele (Maus darauf halten).")
            return
        # Erst die Seite: ohne sie laesst sich nichts holen, und der Ausdruck
        # fuer GitHub passt nur auf die Releases-API.
        page = downloadurl.suggest_page(current_source())
        if page and not page_var.get().strip():
            page_var.set(page)
        if page_state["text"] is None:
            fetch_page(insert_suggestion)
            return
        cached = dict(page_state)

        def finished(proposal):
            if not proposal:
                say("Kein Vorschlag: Der Dateiname der bisherigen Adresse\n  " + fixed
                    + "\nsteht auf dieser Seite nicht in einer Adresse, auch nicht mit "
                    "anderer Versionsnummer. Steht die Datei auf einer anderen Seite, "
                    "gehört deren Adresse nach urlPage."
                    + downloadurl.near_download(cached["text"]))
            elif proposal != regex_var.get().strip():
                regex_var.set(proposal)
            else:
                evaluate()

        run(lambda: downloadurl.suggest_regex(fixed, cached["text"]), finished,
            "Vorschlag wird ermittelt ...", lambda: cached == page_state)

    def use_candidate(_event=None):
        """Den Ausdruck aus der in der Liste gewaehlten Datei bilden."""
        if task.running or task.closed:
            return
        selection = files.selection()
        if page_state["text"] is None or not selection:
            say("Erst „Seite holen“ und dann in der Liste „Dateien auf der Seite“ "
                "die gewünschte Datei auswählen.")
            return
        url = files_state["rows"].get(selection[0], "")
        snapshot = current_source()
        cached = dict(page_state)

        def work():
            expression, problem = downloadurl.regex_for_candidate(url, cached["text"])
            if problem:
                return "", problem, None
            found = downloadurl.evaluate(cached["text"], dict(snapshot, urlRegex=expression),
                                         cached["page"])
            return expression, "", found

        def finished(outcome):
            expression, problem, found = outcome
            if problem:
                say(problem)
                return
            note_state.update(regex=expression, lines=candidate_note(url, expression, found))
            # Die Auswahl verdeckte sonst die gruene Markierung, und die
            # zeigt, was der Ausdruck wirklich waehlt.
            files.selection_remove(*files.selection())
            if expression != regex_var.get().strip():
                regex_var.set(expression)
            else:
                evaluate()

        run(work, finished, "Ausdruck wird gebildet ...",
            lambda: snapshot == current_source() and cached == page_state)

    def check_address():
        if task.running or task.closed:
            return
        if page_state["text"] is None:
            fetch_page(check_address)
            return
        snapshot = current_source()
        cached = dict(page_state)

        def work():
            found = downloadurl.evaluate(cached["text"], snapshot, cached["page"])
            if found["error"]:
                return downloadurl.describe(found)
            details = ofwhttp.probe_details(found["url"], cfg=ofwhttp.load_config())
            return ["Adresse  : " + found["url"]] + downloadurl.describe_probe(details)

        run(work, lambda lines: say("\n".join(lines)), "Adresse wird geprüft ...",
            lambda: snapshot == current_source() and cached == page_state)

    def apply():
        if task.running or task.closed:
            return
        with_check = bool(check_var.get()) and can_add_check(source, current_source())
        writes, problem = plan(source, current_source(), with_check)
        if problem:
            say(problem)
            return
        owner = env.begin("Einstellungen werden geprüft ...")
        if owner is None:
            return
        try:
            for key, value in writes:
                review_mod.set_value(toml_path, "source", key, value)
                task.emit("  product.toml: [source] {0} = {1}".format(key, value or "(leer)"))
        except (OSError, review_mod.ReviewError) as exc:
            env.finish(owner)
            say("FEHLER: " + str(exc))
            return

        # product.toml ist geschrieben. Was jetzt noch kommt, ist der
        # Probelauf - sein Ergebnis gehoert ins Protokoll und in die Liste,
        # ob er gelingt oder nicht und ob das Fenster noch offen ist oder
        # nicht.
        def work():
            try:
                return versioncheck.check(product_id, cfg=ofwhttp.load_config()), ""
            except versioncheck.CheckError as exc:
                return None, str(exc)

        def report(outcome, error=None):
            checked, problem = outcome if error is None else (None, str(error))
            if problem:
                env.emit("  Probelauf: " + problem)
            for line in check_lines(checked):
                env.emit("  Probelauf: " + line)
            env.refresh_tree()

        def finished(outcome):
            report(outcome)
            close()

        run(work, finished, "Einstellungen werden geprüft ...", after_close=report, owner=owner)

    regex_var.trace_add("write", evaluate)
    pick_var.trace_add("write", evaluate)
    page_var.trace_add("write", page_changed)
    filter_var.trace_add("write", lambda *_args: fill_files())
    from_selection.configure(command=use_candidate)
    files.bind("<Double-1>", use_candidate)
    files.bind("<Return>", use_candidate)

    buttons = ttk.Frame(frame)
    buttons.grid(row=10, column=0, columnspan=3, sticky="ew")
    for text, command, tip, side in (
            ("Vorschlag einsetzen", insert_suggestion,
             "Bildet die Regel aus der bisherigen Adresse (url) und zeigt, was sie "
             "trifft.\n\n"
             "Seite: bei einer GitHub-Adresse die Releases-API des Projekts - "
             "eingetragen nur, wenn urlPage leer ist.\n"
             "Ausdruck: der Dateiname der bisherigen Adresse, Versionsnummern "
             "werden zu [\\d.]+, alles andere bleibt wörtlich.\n\n"
             "Dafür wird die Seite einmal geholt. Geschrieben wird erst mit "
             "„Übernehmen“.", "left"),
            ("Seite holen", fetch_page,
             "Lädt die Seite - urlPage, bei leerem Feld die Antwort der "
             "Prüfadresse - einmal in den Speicher. Danach wird der Ausdruck bei "
             "jeder Änderung sofort dagegen ausgewertet, ohne neue Anfrage.",
             "left"),
            ("Adresse ermitteln", check_address,
             "Fragt die gefundene Adresse an, liest aber nur die Kopfzeilen: "
             "Ziel nach Weiterleitungen, Dateiname beim Hersteller, Typ und "
             "Größe. Heruntergeladen wird nichts.", "left"),
            ("Übernehmen", apply,
             "Schreibt urlPage, urlRegex, urlPick und urlUnpack nach product.toml - "
             "mit dem Haken darüber auch die Versionsprüfung - und prüft einmal. "
             "Ab dann gilt [source] url für „Von URL laden“ nicht mehr.", "right"),
            ("Abbrechen", close, "", "right")):
        button = ttk.Button(buttons, text=text, command=command)
        button.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
        if command != close:
            action_buttons.append(button)
        if tip:
            env.with_note(button, tip)

    page_changed()
    if suggested:
        say("Vorschlag aus der GitHub-Adresse in url: "
            + ("Seite (urlPage) und Ausdruck (urlRegex) stehen"
               if len(suggested) == 2 else
               "die Seite (urlPage) steht" if suggested == ["urlPage"] else
               "der Ausdruck (urlRegex) steht")
            + " schon im Feld. Im Ausdruck sind die Versionsnummern des "
            "Dateinamens durch [\\d.]+ ersetzt.\n\n"
            "„Seite holen“ zeigt, was er trifft.")
    elif not regex_var.get():
        say("Noch kein Ausdruck. „Vorschlag einsetzen“ versucht, ihn aus der "
            "bisherigen Adresse zu bilden. Sonst: „Seite holen“ und im Ergebnis "
            "nach .msi oder .exe suchen; über den Feldern stehen Beispiele (Maus "
            "darauf halten).")
    else:
        say("„Seite holen“ zeigt, was der eingetragene Ausdruck trifft.")


def check_lines(checked):
    """Das Ergebnis von versioncheck.check() nach dem Uebernehmen, als Zeilen."""
    if not checked:
        return []
    lines = []
    if checked.get("url"):
        lines.append("Versionsprüfung gescheitert - " + versioncheck.short(checked["error"])
                     if checked.get("error") else
                     "Version beim Hersteller " + (checked.get("version") or "?"))
    if checked.get("download_error"):
        lines.append("Adresse nicht ermittelt - "
                     + versioncheck.short(checked["download_error"]))
    elif checked.get("download_url"):
        lines.append("Adresse " + checked["download_url"])
    return lines
