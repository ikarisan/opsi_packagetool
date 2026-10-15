#!/usr/bin/env python3
"""
panel_checkurl.py - das Fenster zum Eintragen einer Pruefadresse.

Sucht, woher sich die Version eines Herstellers abfragen laesst, und
traegt Adresse, Feld, Ausdruck und Ersatz in die product.toml. Drei
Fundstellen, weil keine davon alles kennt - Evergreen, GitHub,
Chocolatey.

Das Abfragen selbst macht versioncheck.py; hier steht nur, wie man zu
den Angaben kommt, die es braucht.
"""

import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp                       # noqa: E402
import panel_status as status        # noqa: E402
import review as review_mod          # noqa: E402
import versioncheck                  # noqa: E402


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
    search_var = tk.StringVar(value=display_name or product_id)

    # Die Vorschlagsliste ist heterogen: je Eintrag (Anzeige, Art,
    # Nutzlast). Was daraus wird, entscheidet erst die Auswahl -
    # ein Evergreen-Manifest etwa wird dann erst geholt.
    entries = []

    ttk.Label(frame, text=(
        "Suchbegriff eingeben und eine Fundstelle wählen. Die Auswahl unten "
        "füllt die Felder;\n„Adresse prüfen“ holt die Antwort und stellt die "
        "passenden Felder zur Wahl.")).pack(anchor="w")

    search_line = ttk.Frame(frame)
    search_line.pack(fill="x", pady=(6, 2))
    ttk.Label(search_line, text="Suchbegriff", width=12).pack(side="left")
    ttk.Entry(search_line, textvariable=search_var).pack(
        side="left", fill="x", expand=True, padx=(0, 6))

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

    def evergreen_search():
        term = search_var.get().strip()
        owner = env.begin("Katalog wird gelesen ...")
        if owner is None:
            return
        env.root.update_idletasks()
        try:
            names = versioncheck.evergreen_items(ofwhttp.load_config())
        except versioncheck.CheckError as exc:
            say(str(exc))
            return
        finally:
            env.finish(owner)
        match = versioncheck.evergreen_search(names, term)
        if not match:
            match = versioncheck.evergreen_suggestions(
                names, product_id, display_name)
        show([("Evergreen: " + name, "evergreen", name) for name in match[:60]])
        say("{0} Manifeste im Katalog, {1} passen zu „{2}“.".format(
            len(names), len(match), term)
            if match else
            "Nichts gefunden. Kürzeren Suchbegriff versuchen - oder GitHub "
            "bzw. Chocolatey, die kennen anderes.")

    def github_search():
        term = search_var.get().strip()
        owner = env.begin("GitHub wird gefragt ...")
        if owner is None:
            return
        env.root.update_idletasks()
        try:
            match = versioncheck.github_search(term, ofwhttp.load_config())
        except versioncheck.CheckError as exc:
            say(str(exc))
            return
        finally:
            env.finish(owner)
        show([("GitHub: {0}  ({1} Sterne) {2}".format(
            full, stars, description[:60]), "github", full)
            for full, stars, description in match])
        say("Nach Sternen sortiert - der gesuchte Hersteller ist fast immer "
             "das bekannteste Repository dieses Namens. Ohne Anmeldung sind "
             "zehn Suchen je Minute erlaubt.")

    def chocolatey_search():
        package = search_var.get().strip().lower().replace(" ", "")
        owner = env.begin("Chocolatey wird gefragt ...")
        if owner is None:
            return
        env.root.update_idletasks()
        try:
            version, error = versioncheck.chocolatey_probe(
                package, ofwhttp.load_config())
            url, explanation = versioncheck.chocolatey_au_url(
                package, ofwhttp.load_config())
        except versioncheck.CheckError as exc:
            version, error, url, explanation = "", str(exc), "", ""
        finally:
            env.finish(owner)

        if error:
            show([])
            say(error)
            return

        new = [("Chocolatey: {0} meldet {1}".format(package, version),
                 "chocolatey", package)]
        if url:
            new.append(("Chocolatey-AU verweist auf: " + url,
                         "adresse", url))
        show(new)
        say("Chocolatey kennt „{0}“ mit der Version {1}.\n\n".format(
            package, version)
            + (explanation or "Das AU-Skript nennt eine Auskunft, die sich "
               "direkt abfragen lässt - meist die bessere Wahl, weil sie "
               "vom Hersteller selbst kommt."))

    button_line = ttk.Frame(search_line)
    button_line.pack(side="left")
    ttk.Button(button_line, text="Evergreen",
               command=evergreen_search).pack(side="left")
    ttk.Button(button_line, text="GitHub",
               command=github_search).pack(side="left", padx=4)
    ttk.Button(button_line, text="Chocolatey",
               command=chocolatey_search).pack(side="left")

    def set_value(values):
        url_var.set(values.get("url", ""))
        json_var.set(values.get("json", ""))
        xml_var.set(values.get("xml", ""))
        if values.get("regex") or not regex_var.get().strip():
            regex_var.set(values.get("regex", ""))
        if values.get("replace") or not replacement_var.get().strip():
            replacement_var.set(values.get("replace", ""))

    def entry_choose(_event=None):
        if not selection.curselection():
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

        owner = env.begin("Manifest wird gelesen ...")
        if owner is None:
            return
        env.root.update_idletasks()
        try:
            data = versioncheck.evergreen_manifest(payload,
                                                    ofwhttp.load_config())
            url, expression, explanation = versioncheck.manifest_suggestion(data)
        except versioncheck.CheckError as exc:
            say(str(exc))
            return
        finally:
            env.finish(owner)
        if not url:
            say(explanation)
            return
        set_value({"url": url, "json": json_var.get().strip(), "xml": "",
               "regex": expression, "replace": replacement_var.get().strip()})
        say("Aus " + payload + ": " + url
             + ("\nAusdruck aus dem Manifest übernommen: " + expression
                if expression else "")
             + "\n\nJetzt „Adresse prüfen“ - daraus ergibt sich das Feld.")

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

    note.pack(fill="both", expand=True, pady=(8, 4))
    say("Eine Fundstelle wählen - oder die Adresse gleich von Hand "
         "eintragen und „Adresse prüfen“ drücken.")

    fields = tk.Listbox(frame, height=8, exportselection=False)

    def current_specs():
        return {"checkUrl": url_var.get().strip(),
                "checkJson": json_var.get().strip(),
                "checkXml": xml_var.get().strip(),
                "checkRegex": regex_var.get().strip(),
                "checkReplace": replacement_var.get().strip()}

    def url_check():
        specs = current_specs()
        if not specs["checkUrl"]:
            say("Erst eine Adresse eintragen oder eine Fundstelle wählen.")
            return
        owner = env.begin("Adresse wird abgerufen ...")
        if owner is None:
            return
        env.root.update_idletasks()
        try:
            response = ofwhttp.get_text(specs["checkUrl"],
                                       cfg=ofwhttp.load_config())
        except ofwhttp.DownloadError as exc:
            say(str(exc))
            return
        finally:
            env.finish(owner)

        candidates = versioncheck.json_selection(response)
        kind = "checkJson"
        if not candidates:
            candidates = versioncheck.xml_selection(response)
            kind = "checkXml"
        fields.delete(0, "end")
        for path, value in candidates:
            fields.insert("end", "{0} = {1}".format(path, value))

        if not candidates:
            # Weder JSON noch XML: YAML, eine Zeile Text, irgendetwas.
            # Dafuer gibt es keinen Pfad - dann macht es der Ausdruck.
            version, error = versioncheck.fetch_version(specs,
                                                        ofwhttp.load_config())
            say("Die Antwort ist weder JSON noch XML - etwa YAML oder eine "
                 "Zeile Text. Dann bleiben checkJson und checkXml leer, und "
                 "checkRegex holt die Version heraus, zum Beispiel "
                 "version:\\s*\"?([0-9.]+)\n\n"
                 "Anfang der Antwort: " + versioncheck.short(response, 200)
                 + "\n\nErgebnis mit den jetzigen Angaben: "
                 + (version or error))
            return
        say("Aus der Antwort ({0}): unten das Feld anklicken, in dem die "
             "Version steht. Steht dort mehr als die Version (etwa "
             "„140.16.0esr“), gehört ein checkRegex wie ([0-9.]+) dazu. "
             "Steckt das Störende mitten in der Nummer "
             "(„2.55.0.windows.5“), fängt der Ausdruck zwei Gruppen ein "
             "und checkReplace setzt sie mit \\1.\\2 wieder zusammen."
             .format(kind))

    def field_choose(_event=None):
        if not fields.curselection():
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
        owner = env.begin("Version wird geprüft ...")
        if owner is None:
            return
        try:
            version, error = versioncheck.fetch_version(current_specs(),
                                                        ofwhttp.load_config())
        finally:
            env.finish(owner)
        say("Ergebnis mit diesen Angaben: " + (version or error))

    fields.bind("<<ListboxSelect>>", field_choose)
    fields.pack(fill="both", expand=True, pady=(0, 6))

    def apply():
        owner = env.begin("Prüfadresse wird übernommen ...")
        if owner is None:
            return
        try:
            apply_settings()
        finally:
            env.finish(owner)

    def apply_settings():
        for key, variable in (("checkUrl", url_var),
                                     ("checkJson", json_var),
                                     ("checkXml", xml_var),
                                     ("checkRegex", regex_var),
                                     ("checkReplace", replacement_var)):
            value = variable.get().strip()
            review_mod.set_value(toml_path, "source", key, value)
            env.emit("  product.toml: [source] {0} = \"{1}\"".format(key, value))
        window.destroy()
        # Gleich einmal ausfuehren: so steht das Ergebnis sofort in der
        # Spalte, und eine unpassende Angabe faellt jetzt auf und nicht
        # erst beim naechsten Sammellauf.
        try:
            result = versioncheck.check(product_id, cfg=ofwhttp.load_config())
        except versioncheck.CheckError as exc:
            env.emit("  " + str(exc))
            result = None
        if result and result["error"]:
            env.emit("  Probelauf fehlgeschlagen: " + versioncheck.short(
                result["error"]))
        elif result:
            env.emit("  Probelauf: Hersteller meldet " + result["version"])
        env.refresh_tree()

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x")
    ttk.Button(buttons, text="Adresse prüfen",
               command=url_check).pack(side="left")
    ttk.Button(buttons, text="Übernehmen",
               command=apply).pack(side="right")
    ttk.Button(buttons, text="Abbrechen",
               command=window.destroy).pack(side="right", padx=6)

    # Erster Vorschlag ohne Zutun: Steht in [source] url eine
    # github.com-Adresse, ist das Repository damit schon bekannt.
    repo = versioncheck.github_from_url(source.get("url", ""))
    if repo:
        show([("GitHub (aus [source] url): " + repo, "github", repo)])
        say("In [source] url steht eine GitHub-Adresse - das Repository "
             + repo + " ist damit bekannt. Eintrag anklicken, dann "
             "„Adresse prüfen“.")
