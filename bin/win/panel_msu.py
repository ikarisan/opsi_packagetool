#!/usr/bin/env python3
"""
panel_msu.py - das Fenster fuer Windows-Update-Produkte.

Legt ein MSU-Produkt an oder bringt ein vorhandenes auf den Stand des
neuen Monats. Die Dateiliste darin beschreibt den ZIELZUSTAND von
products/<id>/files/, nicht nur Zugaenge - wer eine Zeile entfernt,
entfernt die Datei.

Die Arbeit an den Dateien und am Manifest macht msuimport.py; hier steht
das Fenster darum.
"""

import os
import queue
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import msuimport as msuimport_mod    # noqa: E402
import panel_widgets as widgets_mod  # noqa: E402
import panel_status as status        # noqa: E402
import probe as probe_mod            # noqa: E402
import review as review_mod          # noqa: E402


def msu_mode_state(mode, existing, template=""):
    """Startzustand der drei Arbeitsweisen im MSU-Verwaltungsdialog."""
    template = template if template in existing else (existing[0] if existing else "")
    if mode == "bearbeiten":
        return {"template": template, "product": template, "load": bool(template)}
    if mode == "kopieren":
        return {"template": template, "product": "", "load": bool(template)}
    return {"template": "", "product": "", "load": False}


class IdentityReader:
    """
    Liest CBS-Paketidentitaeten im Hintergrund: expand.exe darf bis zu 30
    Sekunden brauchen und steht deshalb nicht im Tk-Faden.

    Anders als DialogTask belegt das die Auftragssperre nicht - es wird nur
    gelesen, und ein Zielwechsel waehrenddessen soll moeglich bleiben.
    """

    def __init__(self, after, alive, read=None):
        """
        @param after Funktion(ms, rueckruf) im Tk-Faden
        @param alive Funktion ohne Argument: gibt es das Fenster noch
        @param read  Funktion(pfad) -> Text oder None; Vorgabe
                     msuimport.read_package_name
        """
        self.after = after
        self.alive = alive
        self.read = read
        self._waiting = {}

    def request(self, path, done):
        """
        Liest die Datei, falls nicht schon geschehen, und ruft danach
        done(pfad, ergebnis) im Tk-Faden - nicht, wenn das Fenster zu ist.
        """
        running = path in self._waiting
        self._waiting[path] = done
        if running:
            return
        completed = queue.Queue()

        def background():
            try:
                completed.put((self.read or msuimport_mod.read_package_name)(path))
            except Exception:  # noqa: BLE001 - zaehlt als nicht gelesen
                completed.put(None)

        def poll():
            if not self.alive():
                return
            try:
                found = completed.get_nowait()
            except queue.Empty:
                self.after(50, poll)
                return
            self._waiting.pop(path)(path, found)

        threading.Thread(target=background, daemon=True).start()
        self.after(50, poll)


def show_msu(env):
    """
    Verwaltet MSU-Update-Dateien in einem Produkt.

    Die Dateiliste im Fenster beschreibt den ZIELZUSTAND von
    products/<id>/files/, nicht nur Zugaenge. Das ist wichtiger, als
    es klingt: eine uebriggebliebene .msu vom Vormonat wuerde DISM
    als Checkpoint-Kandidaten heranziehen. Wer eine Zeile entfernt,
    entfernt die Datei.
    """
    import tkinter as tk
    from tkinter import filedialog, ttk

    dialog = tk.Toplevel(env.root)
    dialog.title("MSU-Update verwalten")
    dialog.transient(env.root)
    dialog.geometry("760x620")
    frame = ttk.Frame(dialog, padding=(14, 12))
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)

    try:
        manifest = msuimport_mod.manifest_index(
            msuimport_mod.manifest_path())
    except Exception as exc:  # noqa: BLE001 - ohne Manifest geht es auch
        manifest = {}
        env.emit("Hinweis: manifest.json nicht lesbar (" + str(exc)
             + "). Die Felder muessen von Hand gefuellt werden.")

    # --- Arbeitsweise --------------------------------------------
    existing = [p for p in status.list_products()
                  if status.load_source_installer_type(p) == "msu"]
    mode_var = tk.StringVar(value="bearbeiten" if existing else "neu")
    template_var = tk.StringVar(value=(existing[0] if existing else ""))
    product_var = tk.StringVar()
    ttk.Label(frame, text="Arbeitsweise:").grid(
        row=0, column=0, sticky="w", pady=4)
    mode_frame = ttk.Frame(frame)
    mode_frame.grid(row=0, column=1, sticky="w", pady=4)
    env.with_note(ttk.Radiobutton(mode_frame, text="Bearbeiten", value="bearbeiten",
                                variable=mode_var),
                "Aktualisiert das als Vorlage gewählte Produkt, zum Beispiel mit "
                "dem Update des neuen Monats.").pack(side="left")
    env.with_note(ttk.Radiobutton(mode_frame, text="Kopieren", value="kopieren",
                                variable=mode_var),
                "Legt ein neues Produkt an und übernimmt dafür die Angaben der "
                "Vorlage. Die Vorlage selbst bleibt unverändert.").pack(
        side="left", padx=(12, 0))
    env.with_note(ttk.Radiobutton(mode_frame, text="Neu anlegen", value="neu",
                                variable=mode_var),
                "Legt ein neues Produkt ohne Vorlage an. Alle Angaben werden aus "
                "den Dateien ermittelt oder von Hand eingetragen.").pack(
        side="left", padx=(12, 0))
    ttk.Label(frame, text="Vorlage:").grid(row=1, column=0, sticky="w", pady=4)
    template_box = ttk.Combobox(frame, textvariable=template_var,
                               values=existing, width=42, state="readonly")
    template_box.grid(row=1, column=1, sticky="we", pady=4)
    env.with_note(template_box, "Das vorhandene MSU-Produkt, das bearbeitet oder "
                             "kopiert wird.")
    ttk.Label(frame, text="Produkt-ID:").grid(row=2, column=0, sticky="w", pady=4)
    product_input = ttk.Entry(frame, textvariable=product_var, width=42)
    product_input.grid(row=2, column=1, sticky="we", pady=4)
    env.with_note(product_input, "Die Produkt-ID des Ergebnisses. Beim Bearbeiten "
                                 "ist es die der Vorlage.")
    ttk.Label(frame, foreground="#555555",
              text="Bearbeiten aktualisiert das gewaehlte Produkt. Kopieren "
                   "uebernimmt es als Vorlage; Neu anlegen beginnt leer.").grid(
                       row=3, column=1, sticky="w")

    # --- Dateien --------------------------------------------------
    ttk.Separator(frame, orient="horizontal").grid(
        row=4, column=0, columnspan=2, sticky="we", pady=(12, 8))
    ttk.Label(frame, text="Dateien in diesem Paket:").grid(
        row=5, column=0, columnspan=2, sticky="w")
    ttk.Label(frame, foreground="#555555",
              text="Genau eine Datei ist das Ziel. Weitere gelten als "
                   "benötigte Checkpoint-Updates. Nur eindeutig neuere Builds "
                   "derselben Reihe werden automatisch Ziel; sonst Ziel markieren.").grid(
        row=6, column=0, columnspan=2, sticky="w", pady=(0, 4))

    items = ttk.Treeview(frame, columns=("ziel", "groesse", "herkunft"),
                         selectmode="browse", height=6)
    items.heading("#0", text="Datei")
    items.heading("ziel", text="Ziel")
    items.heading("groesse", text="Größe")
    items.heading("herkunft", text="Herkunft")
    items.column("#0", width=290, anchor="w")
    items.column("ziel", width=45, anchor="center")
    items.column("groesse", width=90, anchor="e")
    items.column("herkunft", width=190, anchor="w")
    items.grid(row=7, column=0, columnspan=2, sticky="nsew")
    frame.rowconfigure(7, weight=1)

    # Die Metadaten bleiben bei ihrer Datei, die Zielmarkierung steht separat.
    files = {}
    target_name = {"value": ""}
    reader = IdentityReader(env.root.after, lambda: bool(dialog.winfo_exists()))

    def draw_items():
        for iid in items.get_children():
            items.delete(iid)
        for name in sorted(files):
            entry = files[name]
            source = entry["source"]
            try:
                size = os.path.getsize(source) if source else 0
            except OSError:
                size = 0
            items.insert(
                "", "end", iid=name, text=name,
                values=("X" if name == target_name["value"] else "",
                        "{0:.2f} GB".format(size / 1073741824.0)
                        if size else "-",
                        entry["origin"]))
        check_inputs()

    def take_in(paths):
        try:
            incoming = [(path, msuimport_mod.knowledge_about(path, manifest, identity=False))
                        for path in paths]
        except msuimport_mod.MsuError as exc:
            env.emit("FEHLER: MSU-Dateiangaben konnten nicht gelesen werden: " + str(exc))
            return
        newly_added = []
        for path, info in incoming:
            name = os.path.basename(path)
            # Begleitdatei neben der .msu schlaegt das zentrale
            # Manifest - sie beschreibt genau diese Datei.
            files[name] = {
                "source": path,
                "sha256": info.get("sha256", ""),
                "size": info.get("size"),
                "signature": info.get("signature", ""),
                "origin": info.get("origin") or "von Hand gewählt",
                "info": info,
            }
            signature = str(info.get("signature", ""))
            if signature and "valid" not in signature.lower():
                env.emit("WARNUNG: " + name + " - die Begleitdatei nennt als "
                     "Signaturstatus \"" + signature + "\". Auf einem "
                     "Rechner ohne Internet heisst das meist nur, dass die "
                     "Sperrliste nicht abgefragt werden konnte. Wenn Sie "
                     "sicher sein wollen, pruefen Sie die Datei einmal auf "
                     "einem angebundenen Rechner.")
            newly_added.append(name)
        if newly_added:
            target_name["value"] = msuimport_mod.choose_target(
                files, target_name["value"], newly_added)
        apply_suggestion()
        draw_items()
        request_identity()

    def request_identity():
        """
        Liest die Paketidentitaet der Zieldatei - nur ihre, denn nur sie
        landet in der product.toml.
        """
        entry = files.get(target_name["value"])
        if entry and entry.get("source") and entry.get("identity") is None:
            path = entry["source"]
            cached = msuimport_mod.cached_package_name(path)
            if cached is not None:
                identity_read(path, cached)
            else:
                entry["identity"] = "pending"
                reader.request(path, identity_read)
        check_inputs()

    def identity_read(path, found):
        """
        Das Ergebnis gehoert zur Datei, nicht zum gerade gewaehlten Ziel.
        found: Text, "" = keine, None = Lesen gescheitert (naechster Klick
        versucht es erneut).
        """
        for name, entry in files.items():
            if entry.get("source") != path:
                continue
            entry["identity"] = None if found is None else "done"
            if found:
                entry["info"]["package_name"] = found
            if name != target_name["value"]:
                continue
            if found:
                set_value(package_name_var, "package_name", found,
                          entry["info"].get("origin", "datei"))
            else:
                warning = msuimport_mod.identity_warning(path, {
                    "build": build_var.get(),
                    "package_name": entry["info"].get("package_name", "")})
                if warning:
                    env.emit(warning)
        check_inputs()

    def add():
        paths = filedialog.askopenfilenames(
            parent=dialog, title="MSU-Update-Dateien wählen",
            filetypes=[("MSU-Update", "*.msu"), ("Alle Dateien", "*.*")])
        if paths:
            take_in(list(paths))

    def remove():
        selection = items.selection()
        if not selection:
            return
        name = selection[0]
        files.pop(name, None)
        if target_name["value"] == name:
            target_name["value"] = ""
        apply_suggestion()
        draw_items()

    def as_target():
        selection = items.selection()
        if selection:
            target_name["value"] = selection[0]
            apply_suggestion()
            draw_items()
            request_identity()

    file_buttons = ttk.Frame(frame)
    file_buttons.grid(row=8, column=0, columnspan=2, sticky="w", pady=(4, 0))
    env.with_note(ttk.Button(file_buttons, text="Hinzufügen ...", command=add),
                "Nimmt weitere MSU-Dateien in das Paket auf. Kopiert wird erst "
                "beim Übernehmen.").pack(side="left", padx=(0, 4))
    env.with_note(ttk.Button(file_buttons, text="Als Ziel markieren", command=as_target),
                "Macht die markierte Datei zum eigentlichen Update des Produkts. "
                "Alle anderen Dateien gelten als Checkpoint-Updates.").pack(
        side="left", padx=4)
    env.with_note(ttk.Button(file_buttons, text="Entfernen", command=remove),
                "Nimmt die markierte Datei aus dem Paket. Beim Übernehmen wird "
                "sie auch aus dem Produktverzeichnis gelöscht, damit DISM sie "
                "nicht mehr heranzieht.").pack(side="left", padx=4)

    # --- Angaben ---------------------------------------------------
    ttk.Separator(frame, orient="horizontal").grid(
        row=9, column=0, columnspan=2, sticky="we", pady=(12, 8))

    specs = ttk.Frame(frame)
    specs.grid(row=10, column=0, columnspan=2, sticky="we")
    specs.columnconfigure(1, weight=1)

    version_var = tk.StringVar()
    build_var = tk.StringVar()
    kb_var = tk.StringVar()
    package_name_var = tk.StringVar()
    name_var = tk.StringVar()

    ttk.Label(specs, text="Version (Erscheinungsdatum):").grid(
        row=0, column=0, sticky="w", pady=3)
    ttk.Entry(specs, textvariable=version_var, width=20).grid(
        row=0, column=1, sticky="w", pady=3)
    ttk.Label(specs, foreground="#555555",
              text="JJJJ.MM.TT, z. B. 2026.06.09").grid(
        row=0, column=2, sticky="w", padx=(8, 0))

    # Kumulativupdates werden ueber den Build, andere Updates bevorzugt
    # ueber ihre CBS-Paketidentitaet erkannt. Die KB bleibt Rueckfallweg.
    ttk.Label(specs, text="Ziel-Buildnummer:").grid(
        row=1, column=0, sticky="w", pady=3)
    ttk.Entry(specs, textvariable=build_var, width=20).grid(
        row=1, column=1, sticky="w", pady=3)
    ttk.Label(specs, foreground="#555555",
              text="nur beim Kumulativupdate, z. B. 26200.9168 - steht "
                   "im Titel in Klammern").grid(
        row=1, column=2, sticky="w", padx=(8, 0))

    ttk.Label(specs, text="oder KB-Nummer:").grid(
        row=2, column=0, sticky="w", pady=3)
    ttk.Entry(specs, textvariable=kb_var, width=20).grid(
        row=2, column=1, sticky="w", pady=3)
    ttk.Label(specs, foreground="#555555",
              text=".NET-Rollup, Servicing Stack, Defender-Plattform - "
                   "sie aendern den Windows-Build nicht").grid(
        row=2, column=2, sticky="w", padx=(8, 0))

    ttk.Label(specs, text="CBS-Paketidentität:").grid(
        row=3, column=0, sticky="w", pady=3)
    package_name_entry = ttk.Entry(
        specs, textvariable=package_name_var, width=44, state="readonly")
    # Ueber beide Spalten wie "Anzeigename": Spalte 2 traegt die langen
    # Hinweistexte, Spalte 1 allein waere zu schmal fuer den Paketnamen.
    package_name_entry.grid(row=3, column=1, columnspan=2, sticky="we", pady=3)
    identity_status_var = tk.StringVar()
    identity_status = ttk.Label(specs, textvariable=identity_status_var,
                                foreground="#555555")
    identity_status.grid(row=4, column=1, columnspan=2, sticky="w")
    identity_status.grid_remove()
    # Die Zeile gibt es nur, waehrend gelesen wird - sonst bliebe eine Luecke.
    identity_status_var.trace_add(
        "write", lambda *_a: (identity_status.grid() if identity_status_var.get()
                              else identity_status.grid_remove()))
    env.with_note(package_name_entry,
                  "Wird im Hintergrund aus update.xml der Zieldatei gelesen. Es "
                  "wird nur das XML-Metadatenelement extrahiert, nicht das "
                  "Update-CAB. Solange gelesen wird und keine Ziel-Buildnummer "
                  "dasteht, bleibt Uebernehmen gesperrt.")

    ttk.Label(specs, text="Anzeigename:").grid(
        row=5, column=0, sticky="w", pady=3)
    ttk.Entry(specs, textvariable=name_var, width=44).grid(
        row=5, column=1, columnspan=2, sticky="we", pady=3)

    finding_var = tk.StringVar()
    finding = ttk.Label(frame, textvariable=finding_var, foreground="#8a1f1f",
                       wraplength=700, justify="left")
    finding.grid(row=11, column=0, columnspan=2, sticky="w", pady=(8, 0))

    # Woher der Wert im Feld gerade stammt. Gebraucht wird das fuer
    # genau eine Unterscheidung: eine Vorbelegung darf von einer
    # neu hinzugefuegten Datei ueberschrieben werden - schliesslich
    # bringt ein neues Update eine neue Version und Buildnummer mit -,
    # eine Eingabe von Hand dagegen nie.
    field_source = {"version": "", "build": "", "kb": "",
                    "package_name": "", "name": ""}
    silent_substitution = {"active": False}
    side_values = {"description": ""}

    def set_value(var, field, value, source):
        silent_substitution["active"] = True
        try:
            var.set(value)
            field_source[field] = source
        finally:
            silent_substitution["active"] = False

    def may_overwrite(field):
        return field_source.get(field) != "benutzer"

    def apply_suggestion():
        info = files.get(target_name["value"], {}).get("info", {})
        side_values["description"] = info.get("description", "")
        for field, var, value in (
                ("version", version_var, info.get("version", "")),
                ("build", build_var, info.get("build", "")),
                ("kb", kb_var, info.get("kb", "")),
                ("package_name", package_name_var,
                 info.get("package_name", "")),
                ("name", name_var, info.get("name", ""))):
            if may_overwrite(field):
                set_value(var, field, value, info.get("origin", "datei"))
        if not product_var.get().strip() and info.get("product_id"):
            product_var.set(info["product_id"])

    def current_values():
        # beschreibung hat kein Eingabefeld - sie wird nicht
        # bearbeitet, sondern nur weitergereicht. Ohne sie bliebe in
        # der version.json des Produkts ein Feld leer, das die Quelle
        # sehr wohl kennt.
        return {
            "product_id": product_var.get().strip().lower(),
            "version": version_var.get().strip(),
            "build": build_var.get().strip(),
            "kb": kb_var.get().strip().upper(),
            "package_name": package_name_var.get().strip(),
            "name": name_var.get().strip(),
            "description": side_values["description"],
        }

    def check_inputs(*_e):
        paths = [e["source"] or n for n, e in files.items()]
        error = msuimport_mod.check(
            current_values(), paths, target_name["value"],
            target_info=files.get(target_name["value"], {}).get("info", {}))
        for name, entry in files.items():
            if name != target_name["value"]:
                error.extend(msuimport_mod.metadata_errors(name, entry.get("info", {})))
        pending = files.get(target_name["value"], {}).get("identity") == "pending"
        identity_status_var.set("wird gelesen \u2026" if pending else "")
        # Mit Ziel-Build wird die Identitaet nicht gebraucht; ohne ihn
        # schriebe ein schneller Klick still die schwaechere KB-Erkennung.
        if pending and not build_var.get().strip():
            error.append("Die CBS-Paketidentität der Zieldatei wird noch gelesen.")
        finding_var.set("\n".join("• " + f for f in error))
        apply_button.configure(
            state="disabled" if error else "normal")
        return error

    def on_input(field):
        if not silent_substitution["active"] and field:
            field_source[field] = "benutzer"
        check_inputs()

    for field, var in (("version", version_var), ("build", build_var),
                      ("kb", kb_var), ("package_name", package_name_var),
                      ("name", name_var),
                      ("", product_var)):
        var.trace_add("write",
                      lambda *_a, _f=field: on_input(_f))

    # --- Knopfleiste ----------------------------------------------
    buttonbar = ttk.Frame(frame)
    buttonbar.grid(row=12, column=0, columnspan=2, sticky="e", pady=(10, 0))

    def apply():
        errors = check_inputs()
        if errors:
            env.emit("WARNUNG: MSU-Übernahme nicht gestartet: " + "; ".join(errors))
            return
        values = current_values()
        entries = [{"source": e["source"], "name": n,
                      "target": n == target_name["value"],
                      "sha256": e["sha256"], "size": e.get("size"),
                      "signature": e.get("signature", ""),
                      "info": dict(e.get("info", {}))}
                     for n, e in sorted(files.items())]
        product = values["product_id"]
        owner = env.begin("MSU-Update wird verwaltet ...")
        if owner is None:
            return
        dialog.destroy()

        def work():
            env.emit("")
            env.emit("--- MSU-Update verwalten: " + product)
            try:
                msuimport_mod.apply(product, entries, values, env.emit)
                data = probe_mod.probe_product(product)[0]
                env.emit("Analysiert: " + str(data.get("installer", "")))
            except Exception as exc:  # noqa: BLE001
                env.emit("FEHLER: " + str(exc))
            # "done" laesst die Produktliste ohnehin neu einlesen.

        env.start(owner, work)

    apply_button = ttk.Button(buttonbar, text="Übernehmen",
                                   command=apply, state="disabled")
    apply_button.pack(side="right", padx=3)
    env.with_note(apply_button,
                "Schreibt Dateien und Angaben in das Produkt und analysiert es "
                "neu. Die Schaltfläche wird erst aktiv, wenn alle nötigen "
                "Angaben vorhanden sind.")
    env.with_note(ttk.Button(buttonbar, text="Abbrechen", command=dialog.destroy),
                "Schließt das Fenster, ohne etwas zu verändern.").pack(
        side="right", padx=3)

    # Vorhandene Dateien der gewaehlten Vorlage als Ausgangszustand.
    def load_existing():
        """
        Ausgangszustand beim Wechsel des Produkts: seine Dateien und
        das, was es ueber sich weiss.

        Das Vorbelegen ist keine Bequemlichkeit. Ohne es steht beim
        Oeffnen eines vorhandenen Produkts "Es fehlt die Version"
        und "Es fehlt die Ziel-Buildnummer" - obwohl beides in der
        product.toml des Produkts steht.
        """
        product = template_var.get().strip().lower()
        product_dir = os.path.join(status.ROOT, "products", product)
        files_dir = os.path.join(product_dir, "files")
        files.clear()
        target_name["value"] = ""
        known = (msuimport_mod.known_product(product)
                   if product else {"files": {}})
        current = status.load_installer_name(product) if product else ""

        if product and os.path.isdir(files_dir):
            for name in sorted(os.listdir(files_dir)):
                if not name.lower().endswith(".msu"):
                    continue
                # Pruefsumme und Groesse aus der version.json des
                # Produkts, damit sie beim Neuschreiben nicht
                # verlorengehen. Kopiert wird nichts - die Datei
                # liegt ja schon am Platz.
                remembered = known["files"].get(name.lower(), {})
                files[name] = {
                    "source": os.path.join(files_dir, name),
                    "sha256": remembered.get("sha256", ""),
                    # Die gemerkte Groesse NICHT uebernehmen: sie
                    # wuerde gegen die Datei geprueft, die schon am
                    # Platz liegt, und ein Fehler daran waere ohnehin
                    # nicht mehr behebbar. Fehlt sie, traegt sie
                    # msuimport aus der Datei selbst nach.
                    "size": None,
                    "signature": remembered.get("signature", ""),
                    "origin": "liegt bereits im Produkt",
                    "info": msuimport_mod.product_file_info(known, name, current),
                }
                # Eine im Produkt gemerkte Identitaet wird nicht neu gelesen.
                if files[name]["info"].get("package_name"):
                    files[name]["identity"] = "done"
            if current in files:
                target_name["value"] = current
                kb = files[current]["info"].get("kb", "")
                if known.get("kb") and kb and known["kb"] != kb:
                    env.emit("WARNUNG: Gespeicherte KB " + known["kb"]
                             + " passt nicht zur Zieldatei. Im Dialog wird "
                             + kb + " verwendet; gespeichert wird erst beim Übernehmen.")

        for field, var, value in (("version", version_var, known.get("version")),
                                ("build", build_var, known.get("build")),
                                ("kb", kb_var, known.get("kb")),
                                ("package_name", package_name_var,
                                 known.get("package_name")),
                                ("name", name_var, known.get("name"))):
            set_value(var, field, value or "", "produkt" if value else "")
        apply_suggestion()
        draw_items()
        request_identity()

    def clear_form():
        files.clear()
        target_name["value"] = ""
        side_values["description"] = ""
        for field, var in (("version", version_var), ("build", build_var),
                          ("kb", kb_var), ("package_name", package_name_var),
                          ("name", name_var)):
            set_value(var, field, "", "")
        draw_items()

    def switch_mode(*_e):
        state = msu_mode_state(
            mode_var.get(), existing, template_var.get())
        template_var.set(state["template"])
        product_var.set(state["product"])
        if mode_var.get() == "bearbeiten":
            template_box.configure(state="readonly")
            product_input.configure(state="disabled")
        elif mode_var.get() == "kopieren":
            template_box.configure(state="readonly")
            product_input.configure(state="normal")
        else:
            template_box.configure(state="disabled")
            product_input.configure(state="normal")
        if state["load"]:
            load_existing()
        else:
            clear_form()
        if mode_var.get() == "kopieren":
            product_input.focus_set()

    def template_selected(*_e):
        if mode_var.get() == "neu":
            return
        state = msu_mode_state(
            mode_var.get(), existing, template_var.get())
        product_var.set(state["product"])
        load_existing()

    mode_var.trace_add("write", switch_mode)
    template_box.bind("<<ComboboxSelected>>", template_selected)
    switch_mode()
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
