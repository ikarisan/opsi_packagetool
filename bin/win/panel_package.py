#!/usr/bin/env python3
"""
panel_package.py - das Fenster zum Anlegen eines neuen Produkts.

Nimmt eine Installerdatei entgegen - von einer Adresse oder von diesem
Rechner -, laesst sie analysieren und legt daraus ein Produktverzeichnis
mit vorbefuellter product.toml an.

Die Arbeit machen newproduct.py und probe.py; hier steht das Fenster
darum.
"""

import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import newproduct as newproduct_mod  # noqa: E402
import ofwhttp                       # noqa: E402
import panel_runner as runner_mod    # noqa: E402
import panel_status as status        # noqa: E402
import review as review_mod          # noqa: E402


def show_new_package(env):
    """
    Legt ein neues Produkt an: Name eingeben, Quelle waehlen, fertig.
    Die Installerdatei wird heruntergeladen oder kopiert, analysiert
    und daraus eine product.toml erzeugt, die so weit vorbefuellt
    ist, wie es sich aus der Datei verantworten laesst.
    """
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    dialog = tk.Toplevel(env.root)
    dialog.title("Neues Paket anlegen")
    dialog.transient(env.root)
    dialog.resizable(False, False)
    frame = ttk.Frame(dialog, padding=(14, 12))
    frame.pack(fill="both", expand=True)

    ttk.Label(frame, text="Produkt-ID:").grid(row=0, column=0, sticky="w", pady=4)
    id_var = tk.StringVar()
    input_field = ttk.Entry(frame, textvariable=id_var, width=44)
    input_field.grid(row=0, column=1, columnspan=2, sticky="we", pady=4)
    env.with_note(input_field, "Der Name des neuen Produkts. Unter diesem Namen entsteht "
                         "das Verzeichnis products/<id>/.")
    ttk.Label(frame, foreground="#555555",
              text="Kleinbuchstaben, Ziffern, Bindestrich. Wird auch der "
                   "Verzeichnisname.\nDas Präfix aus framework.toml kommt "
                   "beim Bauen von selbst dazu.").grid(
        row=1, column=1, columnspan=2, sticky="w")

    source_var = tk.StringVar(value="url")
    ttk.Separator(frame, orient="horizontal").grid(
        row=2, column=0, columnspan=3, sticky="we", pady=(12, 8))

    env.with_note(ttk.Radiobutton(frame, text="Von dieser Adresse laden:",
                                variable=source_var, value="url"),
                "Lädt die Installerdatei aus dem Internet herunter. Die Adresse "
                "wird als [source] url gespeichert, damit „Von URL laden“ sie "
                "später wiederverwenden kann.\n\n"
                "Liefert die Adresse ein ZIP-Archiv, in dem genau ein Installer "
                "steckt (.msi, .exe, .msu), wird er ausgepackt - jetzt und bei "
                "jedem späteren Laden.").grid(
        row=3, column=0, columnspan=3, sticky="w")
    url_var = tk.StringVar()
    ttk.Entry(frame, textvariable=url_var, width=64).grid(
        row=4, column=0, columnspan=3, sticky="we", padx=(20, 0), pady=(2, 8))

    env.with_note(ttk.Radiobutton(frame, text="Diese Datei verwenden:",
                                variable=source_var, value="file"),
                "Übernimmt eine Installerdatei, die schon auf diesem Rechner "
                "liegt. Sie wird in das Produktverzeichnis kopiert. Aus einem "
                "ZIP-Archiv mit genau einem Installer wird dieser ausgepackt.\n\n"
                "Treiberpaket (.inf-Dateien): die .inf wählen - dann kommt der "
                "ganze Ordner mit, in dem sie liegt, samt Katalog und "
                "Unterordnern. Liefert der Hersteller eine EXE, die nur "
                "auspackt, zuerst auspacken.").grid(
        row=5, column=0, columnspan=3, sticky="w")
    file_var = tk.StringVar()
    ttk.Entry(frame, textvariable=file_var, width=52).grid(
        row=6, column=0, columnspan=2, sticky="we", padx=(20, 0), pady=(2, 8))

    def choose():
        path = filedialog.askopenfilename(
            title="Installerdatei wählen",
            filetypes=[("Installer und Treiberpakete", "*.msi *.exe *.inf *.zip"),
                       ("Alle Dateien", "*.*")])
        if path:
            file_var.set(path)
            source_var.set("file")

    env.with_note(ttk.Button(frame, text="Durchsuchen ...", command=choose),
                "Öffnet die Dateiauswahl für eine MSI- oder EXE-Datei, für ein "
                "ZIP-Archiv, in dem eine solche steckt - oder für die .inf eines "
                "Treiberpakets.").grid(
        row=6, column=2, sticky="e", pady=(2, 8))

    ttk.Label(frame, foreground="#555555", justify="left",
              text="Aus einer MSI lassen sich Name, Version, ProductCode, "
                   "Features und der\nDisplayName ableiten. Bei einer EXE "
                   "bleibt der DisplayName offen — er ist\ndort nicht "
                   "ermittelbar und wird als TODO vermerkt. Bei einem "
                   "Treiberpaket\n(.inf-Dateien) kommt der ganze Ordner der "
                   ".inf mit; Version und Geräte\nstehen in der .inf.").grid(
        row=7, column=0, columnspan=3, sticky="w", pady=(4, 10))

    buttonbar = ttk.Frame(frame)
    buttonbar.grid(row=8, column=0, columnspan=3, sticky="e")

    def create():
        product = id_var.get().strip().lower()
        kind = source_var.get()
        value = (url_var.get() if kind == "url" else file_var.get()).strip()
        if not product:
            messagebox.showinfo("Kein Name",
                                "Bitte eine Produkt-ID eingeben.", parent=dialog)
            return
        if not value:
            messagebox.showinfo(
                "Keine Quelle",
                "Bitte eine Adresse eingeben oder eine Datei auswählen.",
                parent=dialog)
            return
        dialog.destroy()

        def work():
            env.emit("")
            env.emit("--- Neues Paket anlegen: " + product)
            try:
                path = newproduct_mod.create(
                    product, kind, value, cfg=ofwhttp.load_config(), log=env.emit)
                env.emit("Angelegt: " + path)
                open_items = newproduct_mod.open_points(path)
                if open_items:
                    env.emit("")
                    env.emit("Noch auszufuellen in product.toml:")
                    for line in open_items:
                        env.emit("  " + line)
                # Wenn newproduct.py die Datei schon analysiert hat,
                # gleich zur Bestaetigung vorlegen - das ist der
                # Moment, in dem die Angaben zur Hand sind.
                data = review_mod.load_probe(product)
                if data:
                    env.emit("")
                    check_result = review_mod.collect(product, data,
                                                 new_created=True)
                    review_mod.log_report(check_result, env.emit)
                    changed = env.review_request(check_result)
                    for line in (changed or {}).pop(runner_mod.IMAGE_MESSAGES, []):
                        env.emit(line)
                    if changed:
                        env.emit("in product.toml uebernommen:")
                        review_mod.write_changes(product, changed, env.emit)
            except Exception as exc:  # noqa: BLE001
                env.emit("FEHLER: " + str(exc))
            env.messages.put(("done", "Bereit."))

        env.busy(True, "Neues Paket wird angelegt ...")
        threading.Thread(target=work, daemon=True).start()

    env.with_note(ttk.Button(buttonbar, text="Anlegen", command=create),
                "Legt das Produkt an, analysiert die Datei und öffnet danach das "
                "Bestätigungsfenster mit den ermittelten Angaben.").pack(
        side="right", padx=3)
    env.with_note(ttk.Button(buttonbar, text="Abbrechen", command=dialog.destroy),
                "Schließt das Fenster, ohne etwas anzulegen.").pack(
        side="right", padx=3)

    input_field.focus_set()
    dialog.bind("<Return>", lambda _e: create())
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
