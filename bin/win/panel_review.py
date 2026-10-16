#!/usr/bin/env python3
"""
panel_review.py - das Fenster nach dem Analysieren.

Zeigt, was review.py gefunden hat, und laesst die Angaben aus
product.toml daneben bearbeiten. Es erscheint vor dem Hochladen, nicht
danach: was hier bestaetigt wird, geht so in das Paket.

Die Auswertung selbst steht in review.py und kennt kein Fenster - im
kopflosen Betrieb landen dieselben Befunde im Protokoll. Hier steht nur,
wie sie aussehen.
"""

import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import panel_runner as runner_mod    # noqa: E402
import panel_widgets as widgets_mod  # noqa: E402
import panel_status as status        # noqa: E402
import review as review_mod          # noqa: E402


def show_review(parent, check_result):
    """
    Zeigt die aus der Datei gelesenen Angaben zur Bestaetigung.

    Rueckgabe:
      dict  - die geaenderten Felder (leer, wenn nur bestaetigt wurde)
      None  - abgebrochen; der laufende Durchgang endet dann

    Laeuft ausschliesslich im Tk-Hauptthread.
    """
    import tkinter as tk
    from tkinter import filedialog, ttk

    window = tk.Toplevel(parent)
    window.title(("Bearbeiten: " if check_result.get("mode") == "bearbeiten"
                   else "Analyse: ") + check_result["product"])
    # Kein transient(): unter Windows verliert ein solches Fenster die
    # Schaltflaechen zum Maximieren und Minimieren. Modal bleibt es ueber
    # grab_set() am Ende.
    #
    # Gross, weil 1920x1080 die kleinste Aufloesung ist, fuer die das Panel
    # gedacht ist: drei Viertel der Breite, fast die ganze Hoehe. Die
    # frueher festen 1100x860 Punkte reichten bei Windows-Skalierung
    # (125 %, 150 %) nicht - die Schrift waechst mit, das Fenster nicht.
    screen_b, screen_h = window.winfo_screenwidth(), window.winfo_screenheight()
    width = min(max(1100, int(screen_b * 0.75)), screen_b - 40)
    height = min(max(860, int(screen_h * 0.9)), screen_h - 80)
    window.geometry("{0}x{1}+{2}+{3}".format(
        width, height, max(0, (screen_b - width) // 2), max(0, (screen_h - height) // 3)))
    window.minsize(760, 520)

    result = {"value": None}
    is_new = check_result["new_created"]

    frame = ttk.Frame(window, padding=12)
    frame.pack(fill="both", expand=True)

    ttk.Label(
        frame,
        text=("Neues Produkt " if is_new else "Vorhandenes Produkt ")
             + check_result["product"],
        font=("TkDefaultFont", 11, "bold"),
    ).pack(anchor="w")
    ttk.Label(
        frame, wraplength=900, foreground="#555",
        text=("Die Angaben stammen aus der Installerdatei. Was hier bestätigt "
              "wird, landet in product.toml." if is_new else
              "Links steht, was bisher in product.toml eingetragen ist, rechts "
              "der Wert, mit dem gebaut wird. Abweichungen sind hervorgehoben."),
    ).pack(anchor="w", pady=(2, 10))

    # --- Die Schaltflaechen -------------------------------------------
    # Bewusst als Erstes gepackt, mit side="bottom": pack vergibt den
    # Platz in der Reihenfolge der Aufrufe, und was zuletzt kommt, faellt
    # bei zu geringer Fensterhoehe heraus. Die Knoepfe sind das Letzte,
    # was fehlen darf - ohne sie laesst sich das Fenster nur noch ueber
    # das Schliesskreuz beantworten.
    # Grund, warum das Fenster beim Uebernehmen offen bleibt. Muss vor
    # apply() stehen, damit die Funktion darauf zugreifen kann.
    objection_var = tk.StringVar()

    def apply():
        changed = {}
        objections = []
        current_installer_type = (inputs["source.type"].get().strip()
                         if "source.type" in inputs else "")
        for field in check_result["fields"]:
            # Ausgeblendete typabhaengige Felder nicht schreiben: wer den
            # Typ waehrend der Bearbeitung wechselt, soll den Rest des
            # vorigen Typs nicht in der product.toml wiederfinden.
            if field.get("only_on_installer_type") and current_installer_type not in field["only_on_installer_type"]:
                continue
            new = inputs[field["key"]].get().strip()
            message = review_mod.check_field_value(field, new)
            if message:
                objections.append(message)
                continue
            if new != str(field["previous"]):
                changed[field["key"]] = new
        # Widersprueche zwischen mehreren Feldern. Ohne diese Runde
        # liesse sich ein Zustand bestaetigen, den erst der Bau ablehnt -
        # lange nachdem das Fenster zu ist.
        objections += review_mod.check_fields(
            {f["key"]: inputs[f["key"]].get().strip()
             for f in check_result["fields"]})
        if objections:
            # Nicht schliessen: sonst waere die Eingabe weg und der
            # Grund mit ihr.
            objection_var.set("\n".join("• " + e for e in objections))
            return
        # Bloecke: nur die geaenderten Arten pruefen und schreiben. Ein
        # schon fehlerhafter, unveraenderter Block soll nicht verhindern,
        # dass sich anderes speichern laesst - den meldet der Bau.
        blocks = {t.name: t.values() for t in block_tables if t.changed()}
        values_now = {f["key"]: inputs[f["key"]].get()
                       for f in check_result["fields"]}
        check_blocks = dict(blocks)
        args_old = next((str(f["previous"]) for f in check_result["fields"]
                         if f["key"] == "install.property_args"), "")
        if "property" in blocks or values_now.get("install.property_args", "").strip() \
                != args_old.strip():
            check_blocks.setdefault("property", next(
                t.values() for t in block_tables if t.name == "property"))
        else:
            values_now.pop("install.property_args", None)
        objections = review_mod.check_blocks(check_blocks, values_now)
        if objections:
            objection_var.set("\n".join("• " + e for e in objections))
            return
        if blocks:
            changed[review_mod.BLOCKS_KEY] = blocks
        if dep_items is not None:
            selected = [dep_items.get(i) for i in dep_items.curselection()]
            if selected != list(check_result["dependency"]):
                changed["dependency"] = selected

        # Das Bild wird HIER geschrieben, im Tk-Faden: das Verkleinern
        # laeuft ueber PhotoImage, und Tk ist nicht threadsicher. Nach
        # draussen geht nur der Protokolltext - genauso wie bei
        # "dependency" ein reservierter Schluessel, kein Feld.
        messages = []
        apply_image(messages.append)
        if messages:
            changed[runner_mod.IMAGE_MESSAGES] = messages

        result["value"] = changed
        window.destroy()

    def cancel():
        result["value"] = None
        window.destroy()

    buttons = ttk.Frame(frame)
    buttons.pack(side="bottom", fill="x", pady=(10, 0))
    # Nicht "Abbrechen": das waere zweideutig, wenn mehrere Produkte
    # ausgewaehlt sind. Verworfen wird genau dieses eine.
    widgets_mod.note(ttk.Button(buttons, text="Dieses Produkt überspringen", command=cancel),
            "Verwirft alle Änderungen in diesem Fenster. Für dieses Produkt "
            "entfallen die weiteren Schritte des laufenden Durchgangs; andere "
            "ausgewählte Produkte laufen weiter. Bereits gespeicherte Produkt- "
            "und Analysedaten bleiben erhalten.").pack(side="right")
    widgets_mod.note(ttk.Button(buttons, text="Übernehmen und weiter", command=apply),
            "Prüft alle Angaben und schreibt die geänderten in product.toml. "
            "Bei einem Widerspruch bleibt das Fenster offen, und der Grund "
            "steht darüber.").pack(side="right", padx=(0, 8))
    if review_mod.has_error(check_result):
        ttk.Label(buttons, foreground="#b00000", wraplength=520,
                  text="Mit diesen Befunden wird der Bau fehlschlagen.").pack(
            side="left")
    ttk.Label(frame, textvariable=objection_var, foreground="#b00000",
              wraplength=880, justify="left").pack(side="bottom", anchor="w")
    ttk.Separator(frame, orient="horizontal").pack(side="bottom", fill="x")

    # --- Die Felder ---------------------------------------------------
    # Registerkarten statt einer langen Liste: sechzehn Felder
    # untereinander sprengen die Fensterhoehe, und ein Rollbalken
    # versteckt genau das, was man vergleichen will. So ist immer eine
    # ganze Karte auf einen Blick da, und das Fenster bleibt so hoch wie
    # seine laengste.
    #
    # Die Karten sind die Sektionen der product.toml - wer ein Feld
    # sucht, findet es dort, wo es auch in der Datei steht.
    notebook = ttk.Notebook(frame)
    notebook.pack(fill="x", pady=(0, 6))

    inputs = {}
    installer_types = review_mod.known_installer_types()
    # Widgets typabhaengiger Felder, um sie beim Wechsel des
    # Installertyps ein- und auszublenden.
    installer_type_dependent = []
    installer_type_variable = {"value": None}

    # Das Bild im Installationsfenster. "quelle" ist der Pfad der
    # gewaehlten Vorlage, solange sie noch ausserhalb des Produkts
    # liegt; "foto" haelt die Referenz auf das angezeigte PhotoImage.
    # Ohne die raeumt Python es ab und das Bild verschwindet wieder -
    # der Klassiker bei tkinter.
    image_state = {"source": "", "image": None, "text": None, "photo": None}
    product_dir = os.path.join(status.ROOT, "products", check_result["product"])
    # Die Vorschau des Installeraufrufs auf der Karte Installation. Nicht
    # "vorschau" - so heisst in der Kartenschleife schon der Rahmen der
    # Bildvorschau, und der ueberschrieb dieses Dictionary.
    call_preview = {"text": None, "message": None}

    def show_image(path):
        """Vorschau auffrischen. Sie zeigt das Ergebnis, nicht die Vorlage."""
        if image_state["image"] is None:
            return
        image_state["image"].configure(image="")
        image_state["photo"] = None
        if not path:
            image_state["text"].configure(text="Kein Bild hinterlegt.")
            return
        if not os.path.isfile(path):
            image_state["text"].configure(
                text="Die Datei fehlt: " + path + "  Der Bau bricht damit ab.")
            return
        photo, message = widgets_mod.image_for_product(tk, path)
        image_state["text"].configure(text=message)
        if photo is not None:
            image_state["image"].configure(image=photo)
            image_state["photo"] = photo

    def choose_image(variable):
        path = filedialog.askopenfilename(
            parent=window, title="Bild fuer das Installationsfenster",
            filetypes=[("PNG-Bilder", "*.png"),
                       ("Alle Dateien", "*.*")])
        if not path:
            return
        image_state["source"] = path
        # Im Feld steht der Zielname, nicht der Quellpfad: geschrieben
        # wird immer PNG, wenn wir das Bild selbst erzeugen, sonst die
        # Endung der Vorlage.
        extension = os.path.splitext(path)[1].lower()
        variable.set("icon" + (".png" if extension == ".png" else extension))
        show_image(path)

    def apply_image(log):
        """
        Legt das gewaehlte Bild im Produktverzeichnis ab. Laeuft erst
        beim Uebernehmen - wer das Fenster verwirft, hinterlaesst nichts.
        """
        source = image_state["source"]
        if not source or not os.path.isfile(source):
            return
        name = inputs["product.icon"].get().strip()
        if not name:
            return
        target = os.path.join(product_dir, name)
        if os.path.abspath(source) == os.path.abspath(target):
            return
        photo, _message = widgets_mod.image_for_product(tk, source)
        edge = review_mod.icon_edge()
        if photo is not None and (photo.width(), photo.height()) == (edge, edge) \
                and review_mod.image_dimensions(source) != (edge, edge):
            photo.write(target, format="png")
            log("  Bild auf {0}x{0} verkleinert: {1}".format(edge, name))
        else:
            shutil.copy2(source, target)
            log("  Bild uebernommen: " + name)

    # Komponenten und Aufgaben eines Inno-Setups. Die Aufgaben-Auswahl
    # braucht die Komponenten-Auswahl, um abhaengige Aufgaben zu markieren.
    inno = check_result.get("inno") or {"types": [], "components": [], "tasks": []}
    inno_widgets = {}

    to_group = {}
    for field in check_result["fields"]:
        to_group.setdefault(field.get("group", "Sonstiges"), []).append(field)
    # Die Array-Tabellen ([[pre.registry]] ...) stehen unter den Feldern
    # ihrer Karte; eine Karte kann auch nur aus ihnen bestehen.
    blocks_to_group = {}
    for _block in review_mod.BLOCKS:
        blocks_to_group.setdefault(_block["group"], []).append(_block["name"])
        to_group.setdefault(_block["group"], [])
    block_tables = []
    order = [g for g in review_mod.GROUPS if g in to_group]
    order += [g for g in to_group if g not in order]

    cards = []
    for group in order:
        sheet = ttk.Frame(notebook, padding=10)
        notebook.add(sheet, text=" " + group + " ")
        sheet.columnconfigure(2, weight=1)
        if not is_new and to_group[group]:
            ttk.Label(sheet, text="bisher", foreground="#777").grid(
                row=0, column=1, sticky="w", padx=(0, 10))
            ttk.Label(sheet, text="wird gebaut mit", foreground="#777").grid(
                row=0, column=2, sticky="w")

        card_fields = []
        for line, field in enumerate(to_group[group], start=1):
            kind = field.get("kind", "text")
            # Mehrzeilige Bedienelemente: Beschriftung oben, nicht mittig.
            top = kind in ("zeilen", "umgebung", "mehrzeilig", "features", "aufgaben")
            label = ttk.Label(sheet, text=field["label"] + ":")
            label.grid(row=line, column=0, sticky="nw" if top else "w",
                              pady=4, padx=(0, 10))
            if not is_new:
                deviation = str(field["previous"]) != str(field["suggestion"])
                previous_label = ttk.Label(
                    sheet, text=field["previous"] or "-", width=28,
                    wraplength=240, justify="left",
                    foreground="#b06000" if deviation else "#777",
                )
                previous_label.grid(row=line, column=1, padx=(0, 10), pady=4,
                                  sticky="nw" if top else "w")
            else:
                previous_label = None
            variable = tk.StringVar(value=field["suggestion"])
            if kind in ("zeilen", "umgebung"):
                variable = widgets_mod.LinesField(sheet, field["suggestion"])
                widget = variable.widget
            elif kind == "mehrzeilig":
                variable = widgets_mod.LinesField(sheet, field["suggestion"],
                                      height=field.get("height", 3), wrap=True)
                widget = variable.widget
            elif kind == "setuptyp" and inno["types"]:
                variable = widgets_mod.SetupInstallerTypeSelection(sheet, inno["types"], field["suggestion"])
                widget = variable.widget
                inno_widgets["installer_type"] = variable
            elif kind == "setuptyp":
                widget = ttk.Entry(sheet, textvariable=variable)
            elif kind == "features" and inno["components"]:
                variable = widgets_mod.InnoSelection(sheet, inno["components"], field["suggestion"],
                                       installer_types=inno["types"])
                widget = variable.widget
                inno_widgets["components"] = variable
                if inno_widgets.get("installer_type"):
                    variable.join_installer_type(inno_widgets["installer_type"])
            elif kind == "aufgaben" and inno["tasks"]:
                variable = widgets_mod.InnoSelection(sheet, inno["tasks"], field["suggestion"],
                                       tasks=True)
                widget = variable.widget
                if inno_widgets.get("components"):
                    variable.join_components(inno_widgets["components"])
            elif kind == "aufgaben":
                widget = ttk.Frame(sheet)
                ttk.Entry(widget, textvariable=variable).pack(fill="x")
                ttk.Label(widget, foreground="#555", wraplength=520, justify="left",
                          text="Die Datei nennt keine Aufgaben. Namen von Hand, mit "
                               "Komma getrennt; leer = ausdrücklich keine, "
                               + review_mod.TASKS_DEFAULT
                               + " = so, wie der Installer es vorsieht.").pack(anchor="w")
            elif kind == "features" and check_result["features"]:
                variable = widgets_mod.FeatureSelection(
                    sheet, check_result["features"],
                    check_result.get("feature_title", {}),
                    review_mod.from_text("features", field["suggestion"]))
                widget = variable.widget
            elif kind == "features":
                # Die Datei nennt keine Features - etwa ein Inno-Setup, das
                # sich nicht lesen liess, oder eines ohne Komponenten.
                widget = ttk.Frame(sheet)
                ttk.Entry(widget, textvariable=variable).pack(fill="x")
                ttk.Label(widget, foreground="#555", wraplength=520,
                          justify="left",
                          text="Die Datei nennt keine Features. Namen von Hand, "
                               "mit Komma getrennt - bei Inno die "
                               "Komponenten.").pack(anchor="w")
            elif kind == "auswahl" and field.get("values") is not None:
                widget = ttk.Combobox(sheet, textvariable=variable,
                                      values=list(field["values"]),
                                      state="readonly")
            elif kind == "auswahl":
                widget = ttk.Combobox(sheet, textvariable=variable,
                                      values=installer_types)
                if field["key"] == "source.type":
                    installer_type_variable["value"] = variable
            elif kind == "ja_nein_leer":
                widget = ttk.Combobox(sheet, textvariable=variable,
                                      values=list(review_mod.YES_NO),
                                      state="readonly")
            elif kind == "datei":
                widget = ttk.Frame(sheet)
                ttk.Entry(widget, textvariable=variable).pack(
                    side="left", fill="x", expand=True)
                ttk.Button(widget, text="Auswählen …",
                           command=lambda v=variable: choose_image(v)).pack(
                    side="left", padx=(6, 0))
            else:
                widget = ttk.Entry(sheet, textvariable=variable)
            widget.grid(row=line, column=2, sticky="ew", pady=4)
            # Felder, deren Beschriftung allein nicht sagt, was hineingehoert
            # - etwa urlRegex -, erklaeren sich beim Darueberfahren.
            if field.get("tip"):
                widgets_mod.note(label, field["tip"])
                widgets_mod.note(widget, field["tip"])
            inputs[field["key"]] = variable
            widgets = [w for w in (label, previous_label, widget) if w]
            card_fields.append((field, widgets))
            if field.get("only_on_installer_type"):
                installer_type_dependent.append((field, widgets))

        # Die Vorschau steht unter dem Raster, nicht daneben: 160 Punkte
        # Hoehe wuerden die Zeilenhoehe der ganzen Karte sprengen.
        if any(f.get("kind") == "datei" for f in to_group[group]):
            preview = ttk.Frame(sheet)
            preview.grid(row=len(to_group[group]) + 1, column=1,
                          columnspan=2, sticky="w", pady=(10, 0))
            image_state["image"] = ttk.Label(preview, relief="solid",
                                            borderwidth=1)
            image_state["image"].pack(side="left")
            image_state["text"] = ttk.Label(preview, foreground="#555",
                                            wraplength=420, justify="left")
            image_state["text"].pack(side="left", padx=(10, 0), anchor="n")

        # Was aus den Feldern dieser Karte am Client wird. Wer Argumente
        # blind eintippt, sieht sonst erst im Log des Clients, dass ein
        # Schalter doppelt dasteht oder ein Anfuehrungszeichen fehlt.
        if any(f["key"] == "install.args" for f in to_group[group]):
            call = ttk.LabelFrame(
                sheet, text="So wird der Installer am Client aufgerufen",
                padding=8)
            call.grid(row=len(to_group[group]) + 1, column=0,
                        columnspan=3, sticky="ew", pady=(10, 0))
            call_preview["text"] = tk.Text(
                call, height=3, width=40, wrap="char", relief="flat",
                font="TkFixedFont",
                background=ttk.Style().lookup("TFrame", "background") or "#f0f0f0")
            call_preview["text"].pack(fill="x")
            call_preview["message"] = ttk.Label(call, wraplength=880,
                                                   justify="left")
            call_preview["message"].pack(anchor="w", pady=(4, 0))

        for number, block_name in enumerate(blocks_to_group.get(group, [])):
            table = widgets_mod.BlockTable(sheet, block_name,
                                   check_result.get("blocks", {}).get(block_name, []), window)
            table.widget.grid(row=len(to_group[group]) + 2 + number, column=0,
                                columnspan=3, sticky="ew", pady=(10, 0))
            block_tables.append(table)

        cards.append((sheet, card_fields))

    def show_type_dependent(*_e):
        """
        Blendet die Felder ein, die nur zu einem bestimmten Installertyp
        gehoeren. Muss auf Aenderungen reagieren: wer den Typ hier erst
        auf 'generic' setzt, braucht das Feld fuer den
        Installationsbefehl sofort und nicht erst beim naechsten
        Analysieren.
        """
        current = installer_type_variable["value"].get().strip() if installer_type_variable["value"] else ""
        for field, widgets in installer_type_dependent:
            visible = current in field["only_on_installer_type"]
            for widget in widgets:
                if visible:
                    widget.grid()
                else:
                    widget.grid_remove()
        # Eine Karte, von der nichts uebrig ist, verschwindet mit. Das
        # betrifft die Karte Installeraufruf bei einem Typ, der keinen
        # Installer aufruft (files) - und jede Karte, die ein spaeter
        # ergaenztes Feld sonst leer hinterliesse. "hidden" statt forget():
        # es behaelt die Position, forget() haenge die Karte beim
        # Zurueckholen ans Ende.
        for sheet, card_fields in cards:
            remaining = any(
                (not field.get("only_on_installer_type")) or current in field["only_on_installer_type"]
                for field, _w in card_fields) or not card_fields
            notebook.tab(sheet, state="normal" if remaining else "hidden")

    if installer_type_variable["value"] is not None:
        installer_type_variable["value"].trace_add("write", show_type_dependent)
    show_type_dependent()

    # Steht schon ein Bild in der product.toml, gleich zeigen. Fehlt die
    # Datei, sagt die Unterschrift das - generate.py bricht in dem Fall
    # ab, und das soll man vorher sehen und nicht erst beim Bauen.
    if "product.icon" in inputs:
        existing = inputs["product.icon"].get().strip()
        show_image(os.path.join(product_dir, existing) if existing else "")

    def refresh_preview():
        if call_preview["text"] is None:
            return
        values = {tag: v.get() for tag, v in inputs.items()}
        line, message = review_mod.preview_call(
            values.get("source.type", "").strip(), check_result.get("installer", ""),
            check_result["product"], values, check_result.get("transform", ""),
            [a["name"] for a in inno["tasks"]])
        field = call_preview["text"]
        field.configure(state="normal")
        field.delete("1.0", "end")
        field.insert("1.0", line or "-")
        field.configure(state="disabled")
        call_preview["message"].configure(
            text=message, foreground="#555" if line else "#b00000")

    for tag in ("source.type", "install.command", "install.msiProperties",
                    "install.setupType", "install.addLocal", "install.tasks",
                    "install.args"):
        if tag in inputs:
            widgets_mod.on_change(inputs[tag], refresh_preview)
    refresh_preview()

    # --- Abhaengigkeiten ----------------------------------------------
    dep_frame = ttk.LabelFrame(frame, text="Setzt voraus", padding=8)
    dep_frame.pack(fill="both", expand=True, pady=(10, 0))
    dep_items = None

    if check_result["dependency_simple"]:
        ttk.Label(dep_frame, foreground="#555", wraplength=880,
                  text="Produkte, die vorher installiert sein müssen. opsi sorgt "
                       "selbst für die Reihenfolge und holt Fehlendes nach. "
                       "Mehrfachauswahl mit Strg oder Umschalt; nichts ausgewählt "
                       "bedeutet: keine Abhängigkeit.").pack(anchor="w",
                                                             pady=(0, 6))
        box = ttk.Frame(dep_frame)
        box.pack(fill="both", expand=True)
        dep_items = tk.Listbox(box, selectmode="extended", height=5,
                               exportselection=False, activestyle="none")
        bar = ttk.Scrollbar(box, orient="vertical",
                               command=dep_items.yview)
        dep_items.configure(yscrollcommand=bar.set)
        dep_items.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        for line, name in enumerate(check_result["dependency_selection"]):
            dep_items.insert("end", name)
            if name in check_result["dependency"]:
                dep_items.selection_set(line)
        # Eine bereits eingetragene Abhaengigkeit auf ein Produkt, das es
        # hier nicht mehr gibt, darf nicht stillschweigend verschwinden.
        orphaned = [z for z in check_result["dependency"]
                    if z not in check_result["dependency_selection"]]
        if orphaned:
            ttk.Label(dep_frame, foreground="#b00000", wraplength=880,
                      text="Eingetragen, aber nicht im Repository: "
                           + ", ".join(orphaned)
                           + ". Beim Übernehmen geht dieser Eintrag verloren.").pack(
                anchor="w", pady=(6, 0))
    else:
        # Abweichende Felder lassen sich mit einer blossen Produktliste
        # nicht abbilden, ohne beim Speichern etwas zu verlieren.
        # Also anzeigen, nicht anfassen.
        dep_items = None
        for line, dep in enumerate(review_mod.load_dependencies(
                check_result["product"])):
            ttk.Label(dep_frame, text="• " + (dep.get("requiredProduct") or "?")
                      + "   (" + ", ".join(
                          k + "=" + str(v) for k, v in sorted(dep.items())
                          if k != "requiredProduct") + ")").grid(
                row=line, column=0, columnspan=2, sticky="w")
        ttk.Label(dep_frame, foreground="#b06000", wraplength=880,
                  text="Diese Abhängigkeiten weichen von der einfachen Form ab "
                       "und werden hier nicht verändert — bitte in product.toml "
                       "bearbeiten.").grid(
            row=99, column=0, columnspan=2, sticky="w", pady=(6, 0))

    # --- Die Befunde --------------------------------------------------
    findings = ttk.LabelFrame(frame, text="Befunde", padding=8)
    findings.pack(fill="both", expand=True, pady=(10, 10))
    text = tk.Text(findings, height=8, wrap="word", relief="flat",
                   background=window.cget("background"))
    text.pack(fill="both", expand=True)
    text.tag_configure(review_mod.ERROR, foreground="#b00000")
    text.tag_configure(review_mod.WARNING, foreground="#b06000")
    text.tag_configure(review_mod.NOTE, foreground="#333333")
    if check_result["findings"]:
        for finding in check_result["findings"]:
            text.insert("end", review_mod.LEVELS_TEXT[finding["level"]] + ": "
                        + finding["text"] + "\n\n", finding["level"])
    else:
        text.insert("end", "Nichts zu bemerken.", review_mod.NOTE)
    text.configure(state="disabled")

    # Das Schliesskreuz zaehlt als Abbruch - sonst haengt der
    # Arbeitsthread, der auf die Antwort wartet.
    window.protocol("WM_DELETE_WINDOW", cancel)
    # Ohne transient() liegt das Fenster nicht von selbst ueber dem Panel.
    window.lift()
    window.focus_force()
    window.grab_set()
    window.wait_window()
    return result["value"]
