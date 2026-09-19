#!/usr/bin/env python3
"""
panel_paket.py - das Fenster zum Anlegen eines neuen Produkts.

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
import panel_runner as ablauf        # noqa: E402
import panel_status as stand          # noqa: E402
import review as review_mod          # noqa: E402


def zeige_neues_paket(umgebung):
    """
    Legt ein neues Produkt an: Name eingeben, Quelle waehlen, fertig.
    Die Installerdatei wird heruntergeladen oder kopiert, analysiert
    und daraus eine product.toml erzeugt, die so weit vorbefuellt
    ist, wie es sich aus der Datei verantworten laesst.
    """
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    dialog = tk.Toplevel(umgebung.root)
    dialog.title("Neues Paket anlegen")
    dialog.transient(umgebung.root)
    dialog.resizable(False, False)
    rahmen = ttk.Frame(dialog, padding=(14, 12))
    rahmen.pack(fill="both", expand=True)

    ttk.Label(rahmen, text="Produkt-ID:").grid(row=0, column=0, sticky="w", pady=4)
    id_var = tk.StringVar()
    eingabe = ttk.Entry(rahmen, textvariable=id_var, width=44)
    eingabe.grid(row=0, column=1, columnspan=2, sticky="we", pady=4)
    umgebung.mit_hinweis(eingabe, "Der Name des neuen Produkts. Unter diesem Namen entsteht "
                         "das Verzeichnis products/<id>/.")
    ttk.Label(rahmen, foreground="#555555",
              text="Kleinbuchstaben, Ziffern, Bindestrich. Wird auch der "
                   "Verzeichnisname.\nDas Präfix aus framework.toml kommt "
                   "beim Bauen von selbst dazu.").grid(
        row=1, column=1, columnspan=2, sticky="w")

    quelle_var = tk.StringVar(value="url")
    ttk.Separator(rahmen, orient="horizontal").grid(
        row=2, column=0, columnspan=3, sticky="we", pady=(12, 8))

    umgebung.mit_hinweis(ttk.Radiobutton(rahmen, text="Von dieser Adresse laden:",
                                variable=quelle_var, value="url"),
                "Lädt die Installerdatei aus dem Internet herunter. Die Adresse "
                "wird als [source] url gespeichert, damit „Von URL laden“ sie "
                "später wiederverwenden kann.").grid(
        row=3, column=0, columnspan=3, sticky="w")
    url_var = tk.StringVar()
    ttk.Entry(rahmen, textvariable=url_var, width=64).grid(
        row=4, column=0, columnspan=3, sticky="we", padx=(20, 0), pady=(2, 8))

    umgebung.mit_hinweis(ttk.Radiobutton(rahmen, text="Diese Datei verwenden:",
                                variable=quelle_var, value="file"),
                "Übernimmt eine Installerdatei, die schon auf diesem Rechner "
                "liegt. Sie wird in das Produktverzeichnis kopiert.").grid(
        row=5, column=0, columnspan=3, sticky="w")
    datei_var = tk.StringVar()
    ttk.Entry(rahmen, textvariable=datei_var, width=52).grid(
        row=6, column=0, columnspan=2, sticky="we", padx=(20, 0), pady=(2, 8))

    def waehlen():
        pfad = filedialog.askopenfilename(
            title="Installerdatei wählen",
            filetypes=[("Installer", "*.msi *.exe"), ("Alle Dateien", "*.*")])
        if pfad:
            datei_var.set(pfad)
            quelle_var.set("file")

    umgebung.mit_hinweis(ttk.Button(rahmen, text="Durchsuchen ...", command=waehlen),
                "Öffnet die Dateiauswahl für eine MSI- oder EXE-Datei.").grid(
        row=6, column=2, sticky="e", pady=(2, 8))

    ttk.Label(rahmen, foreground="#555555", justify="left",
              text="Aus einer MSI lassen sich Name, Version, ProductCode, "
                   "Features und der\nDisplayName ableiten. Bei einer EXE "
                   "bleibt der DisplayName offen — er ist\ndort nicht "
                   "ermittelbar und wird als TODO vermerkt.").grid(
        row=7, column=0, columnspan=3, sticky="w", pady=(4, 10))

    knopfleiste = ttk.Frame(rahmen)
    knopfleiste.grid(row=8, column=0, columnspan=3, sticky="e")

    def anlegen():
        produkt = id_var.get().strip().lower()
        art = quelle_var.get()
        wert = (url_var.get() if art == "url" else datei_var.get()).strip()
        if not produkt:
            messagebox.showinfo("Kein Name",
                                "Bitte eine Produkt-ID eingeben.", parent=dialog)
            return
        if not wert:
            messagebox.showinfo(
                "Keine Quelle",
                "Bitte eine Adresse eingeben oder eine Datei auswählen.",
                parent=dialog)
            return
        dialog.destroy()

        def work():
            umgebung.emit("")
            umgebung.emit("--- Neues Paket anlegen: " + produkt)
            try:
                pfad = newproduct_mod.create(
                    produkt, art, wert, cfg=ofwhttp.load_config(), log=umgebung.emit)
                umgebung.emit("Angelegt: " + pfad)
                offen = newproduct_mod.offene_punkte(pfad)
                if offen:
                    umgebung.emit("")
                    umgebung.emit("Noch auszufuellen in product.toml:")
                    for zeile in offen:
                        umgebung.emit("  " + zeile)
                # Wenn newproduct.py die Datei schon analysiert hat,
                # gleich zur Bestaetigung vorlegen - das ist der
                # Moment, in dem die Angaben zur Hand sind.
                daten = review_mod.lade_probe(produkt)
                if daten:
                    umgebung.emit("")
                    pruefung = review_mod.sammle(produkt, daten,
                                                 neu_angelegt=True)
                    review_mod.protokolliere(pruefung, umgebung.emit)
                    geaendert = umgebung.review_anfrage(pruefung)
                    for zeile in (geaendert or {}).pop(ablauf.BILD_MELDUNGEN, []):
                        umgebung.emit(zeile)
                    if geaendert:
                        umgebung.emit("in product.toml uebernommen:")
                        review_mod.schreibe_aenderungen(produkt, geaendert, umgebung.emit)
            except Exception as exc:  # noqa: BLE001
                umgebung.emit("FEHLER: " + str(exc))
            umgebung.messages.put(("done", "Bereit."))

        umgebung.busy(True, "Neues Paket wird angelegt ...")
        threading.Thread(target=work, daemon=True).start()

    umgebung.mit_hinweis(ttk.Button(knopfleiste, text="Anlegen", command=anlegen),
                "Legt das Produkt an, analysiert die Datei und öffnet danach das "
                "Bestätigungsfenster mit den ermittelten Angaben.").pack(
        side="right", padx=3)
    umgebung.mit_hinweis(ttk.Button(knopfleiste, text="Abbrechen", command=dialog.destroy),
                "Schließt das Fenster, ohne etwas anzulegen.").pack(
        side="right", padx=3)

    eingabe.focus_set()
    dialog.bind("<Return>", lambda _e: anlegen())
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
