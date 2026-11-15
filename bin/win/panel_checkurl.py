#!/usr/bin/env python3
"""
panel_checkurl.py - das Fenster zum Eintragen einer Pruefadresse.

Sucht, woher sich die Version eines Herstellers abfragen laesst, und
traegt Adresse, Feld, Ausdruck und Ersatz in die product.toml. Drei
Fundstellen, weil keine davon alles kennt - Evergreen, GitHub,
Chocolatey. Dazu die Seite des Herstellers selbst: "Seite durchsuchen"
sucht dort eine bekannte Version und bildet die Regel daraus
(versionsearch.py).

Das Abfragen selbst macht versioncheck.py; hier steht nur, wie man zu
den Angaben kommt, die es braucht.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp                       # noqa: E402
import panel_status as status        # noqa: E402
import panel_widgets                 # noqa: E402
import probe                         # noqa: E402
import review as review_mod          # noqa: E402
import versioncheck                  # noqa: E402
import versionsearch                 # noqa: E402

EXAMPLE_TIP = ("Eine Version, die auf der Seite des Herstellers zu sehen ist.\n\n"
               "Vorbelegt mit der Version der Datei im Paket (probe.json). Zeigt die "
               "Seite inzwischen eine neuere, diese hier eintragen - dann wird genau "
               "die Stelle gefunden, an der die aktuelle Version steht.\n\n"
               "Gebraucht werden mindestens zwei Zahlen (3.72.0). Abschließende "
               "Nullen zählen nicht: 11.1.2.0 findet auch 11.1.2.")
PAGE_TIP = ("Holt die Seite, die bei checkUrl eingetragen ist, und sucht darin die "
            "Version aus „Beispiel“ - auch in den Daten, die die Seite per JavaScript "
            "nachlädt (ihre Skripte nennen deren Adresse).\n\n"
            "Aus jeder Fundstelle wird eine Regel gebildet und sofort geprüft: mit "
            "demselben Code, den „Versionen prüfen“ benutzt. In der Liste steht nur, "
            "was dabei die Version geliefert hat.\n\n"
            "Höchstens {0} Abrufe; JavaScript wird nicht ausgeführt.").format(
                versionsearch.MAX_REQUESTS)
SIGNS = ("=  dieselbe Version wie das Beispiel\n"
         "~  dieselbe, der Hersteller nennt eine Stelle weniger\n"
         ">  neuer als das Beispiel\n"
         "(!) die Adresse wechselt vermutlich mit jeder Auslieferung")


# Bei einer langen Liste zeigt die Feldauswahl nur Anfang und Ende.
LONG_LIST_PATH = re.compile(r"(?:^|\.)(?:[3-9]|\d{2,})(?:\.|$)")
LONG_LIST_NOTE = ("\n\nDie Antwort enthält eine lange Liste; unten stehen nur ihr "
                  "Anfang und ihr Ende. Steht die gesuchte Version in der Mitte, "
                  "oder ist die Liste nach Datum sortiert: „Seite durchsuchen“ "
                  "findet sie über das Beispiel und baut den Ausdruck selbst.")


def page_to_keep(source, new_check_url):
    """
    Die Seite, die als urlPage festzuhalten ist, wenn checkUrl wechselt - oder "".

    Ist urlPage leer, liest urlRegex die Antwort von checkUrl (so spart GitHub
    eine zweite Anfrage). Wechselt checkUrl auf eine andere Auskunft, etwa
    eine Liste im JSON, steht urlRegex vor einer Seite, fuer die er nie
    geschrieben war: "urlRegex passt auf nichts". Gemessen an python.org:
    die Pruefadresse wechselte auf die API, die Download-Regel suchte dort
    weiter nach href="...exe".

    @param source        [source] aus product.toml, vor der Aenderung
    @param new_check_url die neue Pruefadresse
    @return die alte Pruefadresse, wenn sie festzuhalten ist, sonst ""
    """
    old = str(source.get("checkUrl") or "").strip()
    if (old and str(source.get("urlRegex") or "").strip()
            and not str(source.get("urlPage") or "").strip()
            and str(new_check_url or "").strip() != old):
        return old
    return ""


def probe_warnings(result, local_probe):
    """
    Was dem Probelauf nach "Uebernehmen" auffaellt - die Zeilen fuer das
    Protokoll. Die Regel hat bis hierhin nur eine Version geliefert; ob sie
    stimmt, zeigt der Vergleich mit dem, was schon da ist.

    @param result      Ergebnis von versioncheck.check()
    @param local_probe Inhalt der probe.json des Produkts ({} wenn keine)
    @return Liste von Zeilen, leer wenn nichts auffaellt
    """
    lines = []
    if result.get("download_error"):
        lines.append("ACHTUNG Download-Adresse: " + versioncheck.short(
            result["download_error"], 200))
    local = str(local_probe.get("version") or "").strip()
    reported = str(result.get("version") or "").strip()
    if local and reported and status.comparison_vendor(reported, local)[0] == status.V_OLDER[0]:
        lines.append("ACHTUNG: Lokal liegt {0}, die Regel meldet nur {1} - sie liest "
                     "vermutlich nicht die neueste Version (falsche Stelle oder "
                     "anderer Zweig).".format(local, reported))
    return lines


def page_summary(result, example):
    """
    Der Text unter der Liste nach "Seite durchsuchen".

    @param result  Ergebnis von versionsearch.search()
    @param example die gesuchte Version
    @return mehrzeiliger Text
    """
    found = result["candidates"]
    lines = []
    if found:
        lines.append("{0} geprüfte Regel(n) zu {1}, die sichersten oben. Eine "
                     "anklicken füllt die Felder.".format(len(found), example))
        lines.append(SIGNS)
    lines += result["notes"]
    lines.append("Gelesen: " + ", ".join(
        "{0} {1}".format(count, role) for role, count in sorted(
            {role: sum(1 for d in result["documents"] if d["role"] == role)
             for role in {d["role"] for d in result["documents"]}}.items())))
    return "\n\n".join(lines)


def rule_note(candidate):
    """
    Der Text zu einer gewaehlten Regel aus "Seite durchsuchen".

    @param candidate ein Vorschlag aus versionsearch.search()
    @return mehrzeiliger Text
    """
    meaning = {versionsearch.SAME: "dieselbe Version wie das Beispiel",
               versionsearch.SHORT: "dieselbe Version, eine Stelle kürzer",
               versionsearch.NEWER: "NEUER als das Beispiel"}[candidate["match"]]
    lines = ["Diese Regel liefert jetzt: {0} ({1}).".format(candidate["result"], meaning),
             "Fundstelle: " + candidate["context"]]
    if candidate["via"]:
        lines.append("Die Adresse stand in: " + candidate["via"])
    if candidate["pick"]:
        lines.append("Der Ausdruck trifft mehrere Versionen; es gilt die höchste "
                     "(checkPick = highest).")
    if candidate["warning"]:
        lines.append("ACHTUNG: " + candidate["warning"])
    if candidate.get("branch"):
        lines.append("Gelesen wird nur der Zweig {0}. Eine Liste kann Versionen nennen, "
                     "zu denen es (noch) keinen Installer gibt; nach „Übernehmen“ "
                     "meldet die Spalte URL (≠), wenn Version und Download "
                     "auseinanderlaufen.".format(candidate["branch"]))
    lines.append("Passt das Ergebnis zu dem, was die Seite im Browser zeigt: "
                 "„Übernehmen“.")
    return "\n".join(lines)


def show_check_url(env):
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
    import tkinter as tk
    from tkinter import messagebox, ttk

    products = env.selected_products()
    if len(products) != 1:
        messagebox.showinfo(
            "Ein Produkt auswählen",
            "Bitte genau ein Produkt in der Liste auswählen. Die Prüfadresse "
            "gehört zu einem bestimmten Hersteller und lässt sich nicht für "
            "mehrere Produkte auf einmal eintragen.")
        return
    product_id = products[0]
    toml_path = os.path.join(status.ROOT, "products", product_id, "product.toml")
    try:
        source = versioncheck.read_source(product_id)
    except versioncheck.CheckError as exc:
        messagebox.showerror("product.toml", str(exc))
        return
    display_name = (review_mod.load_toml(product_id).get("product", {})
                   or {}).get("name", "")

    window = tk.Toplevel(env.root)
    window.title("Prüfadresse suchen - " + product_id)
    window.transient(env.root)
    frame = ttk.Frame(window, padding=10)
    frame.pack(fill="both", expand=True)

    url_var = tk.StringVar(value=(source.get("checkUrl") or "").strip())
    json_var = tk.StringVar(value=(source.get("checkJson") or "").strip())
    xml_var = tk.StringVar(value=(source.get("checkXml") or "").strip())
    regex_var = tk.StringVar(value=(source.get("checkRegex") or "").strip())
    replacement_var = tk.StringVar(value=(source.get("checkReplace") or "").strip())
    pick_var = tk.StringVar(value=str(source.get("checkPick") or "").strip())
    search_var = tk.StringVar(value=display_name or product_id)
    # Das Beispiel fuer "Seite durchsuchen": die Version der Datei im Paket,
    # ersatzweise die zuletzt gemeldete des Herstellers.
    example_var = tk.StringVar(value=str(
        probe.read_probe(product_id).get("version")
        or versioncheck.read(product_id).get("version") or "").strip())

    # Die Vorschlagsliste ist heterogen: je Eintrag (Anzeige, Art,
    # Nutzlast). Was daraus wird, entscheidet erst die Auswahl -
    # ein Evergreen-Manifest etwa wird dann erst geholt.
    entries = []

    ttk.Label(frame, text=(
        "Suchbegriff eingeben und eine Fundstelle wählen. Die Auswahl unten "
        "füllt die Felder;\n„Adresse prüfen“ holt die Antwort und stellt die "
        "passenden Felder zur Wahl.\nOder die Seite des Herstellers bei checkUrl "
        "eintragen: „Seite durchsuchen“ findet dort die Version aus „Beispiel“ "
        "und bildet die Regel.")).pack(anchor="w")

    search_line = ttk.Frame(frame)
    search_line.pack(fill="x", pady=(6, 2))
    ttk.Label(search_line, text="Suchbegriff", width=12).pack(side="left")
    ttk.Entry(search_line, textvariable=search_var).pack(
        side="left", fill="x", expand=True, padx=(0, 6))

    page_line = ttk.Frame(frame)
    page_line.pack(fill="x", pady=(0, 2))
    ttk.Label(page_line, text="Beispiel", width=12).pack(side="left")
    example_entry = ttk.Entry(page_line, textvariable=example_var, width=18)
    example_entry.pack(side="left", padx=(0, 6))
    env.with_note(example_entry, EXAMPLE_TIP)

    selection = tk.Listbox(frame, height=8, exportselection=False)
    selection.pack(fill="both", expand=True, pady=(2, 8))

    note = tk.Text(frame, height=6, wrap="word")

    def say(text):
        note.delete("1.0", "end")
        note.insert("1.0", text)

    def show(new):
        entries[:] = new
        selection.delete(0, "end")
        for display, _kind, _payload in entries:
            selection.insert("end", display)

    action_buttons = []
    task = panel_widgets.DialogTask(env, say, action_buttons,
                                    log_action="checkurl", product_id=product_id)
    revision = 0

    def changed(*_args):
        nonlocal revision
        revision += 1

    for variable in (search_var, example_var, url_var, json_var, xml_var, regex_var,
                     replacement_var):
        variable.trace_add("write", changed)

    def run(work, finished, label, valid=lambda: True):
        snapshot = revision
        return task.run(work, finished, label,
                        valid=lambda: revision == snapshot and valid())

    def close():
        if task.closed:
            return
        task.closed = True
        window.destroy()

    window.protocol("WM_DELETE_WINDOW", close)
    window.bind("<Destroy>", lambda event: close() if event.widget == window else None)

    def evergreen_search():
        term = search_var.get().strip()

        def work():
            names = versioncheck.evergreen_items(ofwhttp.load_config())
            match = versioncheck.evergreen_search(names, term)
            if not match:
                match = versioncheck.evergreen_suggestions(names, product_id, display_name)
            return names, match

        def finished(result):
            names, match = result
            show([("Evergreen: " + name, "evergreen", name) for name in match[:60]])
            say("{0} Manifeste im Katalog, {1} passen zu „{2}“.".format(
                len(names), len(match), term)
                if match else
                "Nichts gefunden. Kürzeren Suchbegriff versuchen - oder GitHub "
                "bzw. Chocolatey, die kennen anderes.")

        run(work, finished, "Katalog wird gelesen ...")

    def github_search():
        term = search_var.get().strip()

        def finished(match):
            show([("GitHub: {0}  ({1} Sterne) {2}".format(
                full, stars, description[:60]), "github", full)
                for full, stars, description in match])
            say("Nach Sternen sortiert - der gesuchte Hersteller ist fast immer "
                "das bekannteste Repository dieses Namens. Ohne Anmeldung sind "
                "zehn Suchen je Minute erlaubt.")

        run(lambda: versioncheck.github_search(term, ofwhttp.load_config()),
            finished, "GitHub wird gefragt ...")

    def chocolatey_search():
        package = search_var.get().strip().lower().replace(" ", "")
        def work():
            cfg = ofwhttp.load_config()
            version, error = versioncheck.chocolatey_probe(
                package, cfg)
            url, explanation = versioncheck.chocolatey_au_url(
                package, cfg)
            return version, error, url, explanation

        def finished(result):
            version, error, url, explanation = result
            if error:
                show([])
                say(error)
                return
            new = [("Chocolatey: {0} meldet {1}".format(package, version),
                    "chocolatey", package)]
            if url:
                new.append(("Chocolatey-AU verweist auf: " + url, "adresse", url))
            show(new)
            say("Chocolatey kennt „{0}“ mit der Version {1}.\n\n".format(package, version)
                + (explanation or "Das AU-Skript nennt eine Auskunft, die sich "
                   "direkt abfragen lässt - meist die bessere Wahl, weil sie "
                   "vom Hersteller selbst kommt."))

        run(work, finished, "Chocolatey wird gefragt ...")

    def page_search():
        url = url_var.get().strip()
        example = example_var.get().strip()
        if not url:
            say("Erst bei checkUrl die Adresse der Seite eintragen, auf der die "
                "Version zu sehen ist - die Downloadseite des Herstellers etwa. "
                "Dann „Seite durchsuchen“.")
            return

        def work():
            return versionsearch.search(url, example, cfg=ofwhttp.load_config(),
                                        cancel=lambda: task.closed)

        def finished(result):
            show([("Seite: " + versionsearch.label(candidate), "regel", candidate)
                  for candidate in result["candidates"]])
            say(page_summary(result, example))

        run(work, finished, "Seite wird durchsucht ...")

    page_button = ttk.Button(page_line, text="Seite durchsuchen", command=page_search)
    page_button.pack(side="left")
    env.with_note(page_button, PAGE_TIP)
    action_buttons.append(page_button)

    button_line = ttk.Frame(search_line)
    button_line.pack(side="left")
    for text, command in (("Evergreen", evergreen_search), ("GitHub", github_search),
                          ("Chocolatey", chocolatey_search)):
        button = ttk.Button(button_line, text=text, command=command)
        button.pack(side="left", padx=4 if text == "GitHub" else 0)
        action_buttons.append(button)

    def set_value(values):
        url_var.set(values.get("url", ""))
        json_var.set(values.get("json", ""))
        xml_var.set(values.get("xml", ""))
        if values.get("regex") or not regex_var.get().strip():
            regex_var.set(values.get("regex", ""))
        if values.get("replace") or not replacement_var.get().strip():
            replacement_var.set(values.get("replace", ""))
        # Eine Fundstelle liefert eine einzelne Auskunft, keine Liste.
        pick_var.set(values.get("pick", ""))

    def entry_choose(_event=None):
        if task.running or task.closed or not selection.curselection():
            return
        _display, kind, payload = entries[selection.curselection()[0]]
        if kind == "github":
            values = versioncheck.github_settings(payload)
            set_value(values)
            say(values["note"])
            return
        if kind == "chocolatey":
            values = versioncheck.chocolatey_settings(payload)
            set_value(values)
            say(values["note"])
            return
        if kind == "adresse":
            url_var.set(payload)
            say("Adresse übernommen. Jetzt „Adresse prüfen“.")
            return
        if kind == "regel":
            # Eine gepruefte Regel ist vollstaendig: jedes Feld wird gesetzt,
            # auch das leere - sonst bliebe ein alter Ausdruck stehen.
            url_var.set(payload["url"])
            json_var.set(payload["json"])
            xml_var.set(payload["xml"])
            regex_var.set(payload["regex"])
            replacement_var.set(payload["replace"])
            pick_var.set(payload["pick"])
            say(rule_note(payload))
            return

        specs = current_specs()
        selected = selection.curselection()

        def work():
            data = versioncheck.evergreen_manifest(payload, ofwhttp.load_config())
            return versioncheck.manifest_suggestion(data)

        def finished(result):
            url, expression, explanation = result
            if not url:
                say(explanation)
                return
            set_value({"url": url, "json": specs["checkJson"], "xml": "",
                       "regex": expression, "replace": specs["checkReplace"]})
            say("Aus " + payload + ": " + url
                + ("\nAusdruck aus dem Manifest übernommen: " + expression
                   if expression else "")
                + "\n\nJetzt „Adresse prüfen“ - daraus ergibt sich das Feld.")

        run(work, finished, "Manifest wird gelesen ...",
            valid=lambda: selection.curselection() == selected)

    selection.bind("<<ListboxSelect>>", entry_choose)

    for label, variable in (("checkUrl", url_var),
                                   ("checkJson", json_var),
                                   ("checkXml", xml_var),
                                   ("checkRegex", regex_var),
                                   ("checkReplace", replacement_var)):
        line = ttk.Frame(frame)
        line.pack(fill="x", pady=2)
        ttk.Label(line, text=label, width=12).pack(side="left")
        ttk.Entry(line, textvariable=variable, width=70).pack(
            side="left", fill="x", expand=True)

    pick_line = ttk.Frame(frame)
    pick_line.pack(fill="x", pady=2)
    ttk.Label(pick_line, text="checkPick", width=12).pack(side="left")
    pick_box = ttk.Combobox(pick_line, textvariable=pick_var, state="readonly",
                            values=("", "first", "highest"), width=12)
    pick_box.pack(side="left")
    env.with_note(pick_box, review_mod.URL_TIPS["checkPick"])

    note.pack(fill="both", expand=True, pady=(8, 4))
    say("Eine Fundstelle wählen - oder die Adresse gleich von Hand "
         "eintragen und „Adresse prüfen“ drücken.")

    fields = tk.Listbox(frame, height=8, exportselection=False)

    def current_specs():
        return {"checkUrl": url_var.get().strip(),
                "checkJson": json_var.get().strip(),
                "checkXml": xml_var.get().strip(),
                "checkRegex": regex_var.get().strip(),
                "checkReplace": replacement_var.get().strip(),
                "checkPick": pick_var.get().strip()}

    def url_check():
        specs = current_specs()
        if not specs["checkUrl"]:
            say("Erst eine Adresse eintragen oder eine Fundstelle wählen.")
            return

        def work():
            cfg = ofwhttp.load_config()
            response = ofwhttp.get_text(specs["checkUrl"], cfg=cfg)
            candidates = versioncheck.json_selection(response)
            kind = "checkJson"
            if not candidates:
                candidates = versioncheck.xml_selection(response)
                kind = "checkXml"
            version, error = ("", "") if candidates else versioncheck.fetch_version(specs, cfg=cfg)
            return response, candidates, kind, version or error

        def finished(result):
            response, candidates, kind, outcome = result
            fields.delete(0, "end")
            for path, value in candidates:
                fields.insert("end", "{0} = {1}".format(path, value))
            if not candidates:
                say("Die Antwort ist weder JSON noch XML - etwa YAML oder eine "
                    "Zeile Text. Dann bleiben checkJson und checkXml leer, und "
                    "checkRegex holt die Version heraus, zum Beispiel "
                    "version:\\s*\"?([0-9.]+)\n\n"
                    "Anfang der Antwort: " + versioncheck.short(response, 200)
                    + "\n\nErgebnis mit den jetzigen Angaben: " + outcome)
                return
            say("Aus der Antwort ({0}): unten das Feld anklicken, in dem die "
                "Version steht. Steht dort mehr als die Version (etwa "
                "„140.16.0esr“), gehört ein checkRegex wie ([0-9.]+) dazu. "
                "Steckt das Störende mitten in der Nummer "
                "(„2.55.0.windows.5“), fängt der Ausdruck zwei Gruppen ein "
                "und checkReplace setzt sie mit \\1.\\2 wieder zusammen."
                .format(kind)
                + (LONG_LIST_NOTE if any(LONG_LIST_PATH.search(path)
                                         for path, _value in candidates) else ""))

        run(work, finished, "Adresse wird abgerufen ...")

    def field_choose(_event=None):
        if task.running or task.closed or not fields.curselection():
            return
        path = fields.get(fields.curselection()[0]).split(" = ")[0]
        # Welches der beiden Felder gemeint ist, entscheidet die Form
        # des Pfades: XML-Pfade haben Schraegstriche oder ein @.
        if "/" in path or "@" in path:
            xml_var.set(path)
            json_var.set("")
        else:
            json_var.set(path)
            xml_var.set("")
        specs = current_specs()
        run(lambda: versioncheck.fetch_version(specs, ofwhttp.load_config()),
            lambda result: say("Ergebnis mit diesen Angaben: " + (result[0] or result[1])),
            "Version wird geprüft ...")

    fields.bind("<<ListboxSelect>>", field_choose)
    fields.pack(fill="both", expand=True, pady=(0, 6))

    def apply():
        if task.running or task.closed:
            return
        owner = env.begin("Prüfadresse wird übernommen ...")
        if owner is None:
            return
        try:
            kept = page_to_keep(source, current_specs()["checkUrl"])
            if kept:
                # Die Download-Regel las bisher die Antwort der alten
                # Pruefadresse (urlPage leer). Ohne diese Zeile griffe sie
                # nach dem Wechsel auf eine andere Antwort ins Leere.
                review_mod.set_value(toml_path, "source", "urlPage", kept)
                task.emit("  product.toml: [source] urlPage = \"{0}\" (die Seite, "
                          "die urlRegex bisher las)".format(kept))
            for key, value in current_specs().items():
                # Den neuen Schluessel nicht leer in jede product.toml
                # schreiben, die ihn nie hatte.
                if key == "checkPick" and not value and "checkPick" not in source:
                    continue
                review_mod.set_value(toml_path, "source", key, value)
                task.emit("  product.toml: [source] {0} = \"{1}\"".format(key, value))
        except (OSError, review_mod.ReviewError) as exc:
            say("FEHLER: " + str(exc))
            task.emit("FEHLER beim Uebernehmen der Pruefadresse: " + str(exc))
            env.finish(owner)
            return

        def report(result, error=None):
            if error is not None:
                env.emit("  Probelauf fehlgeschlagen: " + str(error))
            elif result and result["error"]:
                env.emit("  Probelauf fehlgeschlagen: " + versioncheck.short(result["error"]))
            elif result:
                env.emit("  Probelauf: Hersteller meldet " + result["version"])
                for line in probe_warnings(result, probe.read_probe(product_id)):
                    env.emit("  " + line)
            env.refresh_tree()

        task.run(lambda: versioncheck.check(product_id, cfg=ofwhttp.load_config()),
                 report, "Prüfadresse wird übernommen ...", after_close=report, owner=owner)
        close()

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x")
    for text, command, side in (("Adresse prüfen", url_check, "left"),
                                 ("Übernehmen", apply, "right")):
        button = ttk.Button(buttons, text=text, command=command)
        button.pack(side=side)
        action_buttons.append(button)
    ttk.Button(buttons, text="Abbrechen",
               command=close).pack(side="right", padx=6)

    # Erster Vorschlag ohne Zutun: Steht in [source] url eine
    # github.com-Adresse, ist das Repository damit schon bekannt.
    repo = versioncheck.github_from_url(source.get("url", ""))
    if repo:
        show([("GitHub (aus [source] url): " + repo, "github", repo)])
        say("In [source] url steht eine GitHub-Adresse - das Repository "
             + repo + " ist damit bekannt. Eintrag anklicken, dann "
             "„Adresse prüfen“.")
