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
import re
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import msuimport as msuimport_mod    # noqa: E402
import panel_bausteine as bausteine  # noqa: E402
import panel_stand as stand          # noqa: E402
import probe as probe_mod            # noqa: E402
import review as review_mod          # noqa: E402


def msu_modus_zustand(modus, vorhandene, vorlage=""):
    """Startzustand der drei Arbeitsweisen im MSU-Verwaltungsdialog."""
    vorlage = vorlage if vorlage in vorhandene else (vorhandene[0] if vorhandene else "")
    if modus == "bearbeiten":
        return {"vorlage": vorlage, "produkt": vorlage, "laden": bool(vorlage)}
    if modus == "kopieren":
        return {"vorlage": vorlage, "produkt": "", "laden": bool(vorlage)}
    return {"vorlage": "", "produkt": "", "laden": False}


def zeige_msu(umgebung):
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

    dialog = tk.Toplevel(umgebung.root)
    dialog.title("MSU-Update verwalten")
    dialog.transient(umgebung.root)
    dialog.geometry("760x620")
    rahmen = ttk.Frame(dialog, padding=(14, 12))
    rahmen.pack(fill="both", expand=True)
    rahmen.columnconfigure(1, weight=1)

    try:
        manifest = msuimport_mod.manifest_index(
            msuimport_mod.manifest_pfad())
    except Exception as exc:  # noqa: BLE001 - ohne Manifest geht es auch
        manifest = {}
        umgebung.emit("Hinweis: manifest.json nicht lesbar (" + str(exc)
             + "). Die Felder muessen von Hand gefuellt werden.")

    # --- Arbeitsweise --------------------------------------------
    vorhandene = [p for p in stand.list_products()
                  if stand.lade_source_typ(p) == "msu"]
    modus_var = tk.StringVar(value="bearbeiten" if vorhandene else "neu")
    vorlage_var = tk.StringVar(value=(vorhandene[0] if vorhandene else ""))
    produkt_var = tk.StringVar()
    ttk.Label(rahmen, text="Arbeitsweise:").grid(
        row=0, column=0, sticky="w", pady=4)
    modus_rahmen = ttk.Frame(rahmen)
    modus_rahmen.grid(row=0, column=1, sticky="w", pady=4)
    umgebung.mit_hinweis(ttk.Radiobutton(modus_rahmen, text="Bearbeiten", value="bearbeiten",
                                variable=modus_var),
                "Aktualisiert das als Vorlage gewählte Produkt, zum Beispiel mit "
                "dem Update des neuen Monats.").pack(side="left")
    umgebung.mit_hinweis(ttk.Radiobutton(modus_rahmen, text="Kopieren", value="kopieren",
                                variable=modus_var),
                "Legt ein neues Produkt an und übernimmt dafür die Angaben der "
                "Vorlage. Die Vorlage selbst bleibt unverändert.").pack(
        side="left", padx=(12, 0))
    umgebung.mit_hinweis(ttk.Radiobutton(modus_rahmen, text="Neu anlegen", value="neu",
                                variable=modus_var),
                "Legt ein neues Produkt ohne Vorlage an. Alle Angaben werden aus "
                "den Dateien ermittelt oder von Hand eingetragen.").pack(
        side="left", padx=(12, 0))
    ttk.Label(rahmen, text="Vorlage:").grid(row=1, column=0, sticky="w", pady=4)
    vorlage_box = ttk.Combobox(rahmen, textvariable=vorlage_var,
                               values=vorhandene, width=42, state="readonly")
    vorlage_box.grid(row=1, column=1, sticky="we", pady=4)
    umgebung.mit_hinweis(vorlage_box, "Das vorhandene MSU-Produkt, das bearbeitet oder "
                             "kopiert wird.")
    ttk.Label(rahmen, text="Produkt-ID:").grid(row=2, column=0, sticky="w", pady=4)
    produkt_eingabe = ttk.Entry(rahmen, textvariable=produkt_var, width=42)
    produkt_eingabe.grid(row=2, column=1, sticky="we", pady=4)
    umgebung.mit_hinweis(produkt_eingabe, "Die Produkt-ID des Ergebnisses. Beim Bearbeiten "
                                 "ist es die der Vorlage.")
    ttk.Label(rahmen, foreground="#555555",
              text="Bearbeiten aktualisiert das gewaehlte Produkt. Kopieren "
                   "uebernimmt es als Vorlage; Neu anlegen beginnt leer.").grid(
                       row=3, column=1, sticky="w")

    # --- Dateien --------------------------------------------------
    ttk.Separator(rahmen, orient="horizontal").grid(
        row=4, column=0, columnspan=2, sticky="we", pady=(12, 8))
    ttk.Label(rahmen, text="Dateien in diesem Paket:").grid(
        row=5, column=0, columnspan=2, sticky="w")
    ttk.Label(rahmen, foreground="#555555",
              text="Genau eine Datei ist das Ziel. Weitere gelten als "
                   "Checkpoint-Updates; DISM sucht sich daraus aus, was "
                   "der Client noch braucht.").grid(
        row=6, column=0, columnspan=2, sticky="w", pady=(0, 4))

    liste = ttk.Treeview(rahmen, columns=("ziel", "groesse", "herkunft"),
                         selectmode="browse", height=6)
    liste.heading("#0", text="Datei")
    liste.heading("ziel", text="Ziel")
    liste.heading("groesse", text="Größe")
    liste.heading("herkunft", text="Herkunft")
    liste.column("#0", width=290, anchor="w")
    liste.column("ziel", width=45, anchor="center")
    liste.column("groesse", width=90, anchor="e")
    liste.column("herkunft", width=190, anchor="w")
    liste.grid(row=7, column=0, columnspan=2, sticky="nsew")
    rahmen.rowconfigure(7, weight=1)

    # name -> {"quelle", "sha256"}; "ziel" steht separat, weil es
    # immer genau einen gibt.
    dateien = {}
    ziel_name = {"wert": ""}

    def zeichne_liste():
        for iid in liste.get_children():
            liste.delete(iid)
        for name in sorted(dateien):
            eintrag = dateien[name]
            quelle = eintrag["quelle"]
            try:
                groesse = os.path.getsize(quelle) if quelle else 0
            except OSError:
                groesse = 0
            liste.insert(
                "", "end", iid=name, text=name,
                values=("X" if name == ziel_name["wert"] else "",
                        "{0:.2f} GB".format(groesse / 1073741824.0)
                        if groesse else "-",
                        eintrag["herkunft"]))
        pruefe_eingaben()

    def aufnehmen(pfade):
        neu_dazu = []
        for pfad in pfade:
            name = os.path.basename(pfad)
            # Begleitdatei neben der .msu schlaegt das zentrale
            # Manifest - sie beschreibt genau diese Datei.
            info = msuimport_mod.wissen_ueber(pfad, manifest)
            dateien[name] = {
                "quelle": pfad,
                "sha256": info.get("sha256", ""),
                "groesse": info.get("groesse"),
                "signatur": info.get("signatur", ""),
                "herkunft": info.get("herkunft") or "von Hand gewählt",
            }
            signatur = str(info.get("signatur", ""))
            if signatur and "valid" not in signatur.lower():
                umgebung.emit("WARNUNG: " + name + " - die Begleitdatei nennt als "
                     "Signaturstatus \"" + signatur + "\". Auf einem "
                     "Rechner ohne Internet heisst das meist nur, dass die "
                     "Sperrliste nicht abgefragt werden konnte. Wenn Sie "
                     "sicher sein wollen, pruefen Sie die Datei einmal auf "
                     "einem angebundenen Rechner.")
            dateien[name]["build"] = info.get("build", "")
            neu_dazu.append(name)
        if neu_dazu:
            # Eine gerade hinzugefuegte Datei ist das, was ausgerollt
            # werden soll - auch dann, wenn im Produkt schon eine
            # aeltere als Ziel stand. Sonst beschrieben Version und
            # Buildnummer das neue Update, das Ziel zeigte aber noch
            # auf das alte.
            #
            # Unter mehreren neuen gewinnt die hoechste Buildnummer;
            # ist keine bekannt, die groesste Datei. Checkpoints sind
            # aelter und kleiner als ihr Ziel.
            ziel_name["wert"] = max(neu_dazu, key=rang_als_ziel)
        uebernehme_vorschlag()
        zeichne_liste()

    def rang_als_ziel(name):
        eintrag = dateien[name]
        teile = [int(t) for t in re.findall(r"\d+", eintrag.get("build", ""))]
        try:
            groesse = os.path.getsize(eintrag["quelle"]) if eintrag["quelle"] else 0
        except OSError:
            groesse = 0
        return (teile, groesse)

    def hinzufuegen():
        pfade = filedialog.askopenfilenames(
            parent=dialog, title="MSU-Update-Dateien wählen",
            filetypes=[("MSU-Update", "*.msu"), ("Alle Dateien", "*.*")])
        if pfade:
            aufnehmen(list(pfade))

    def entfernen():
        auswahl = liste.selection()
        if not auswahl:
            return
        name = auswahl[0]
        dateien.pop(name, None)
        if ziel_name["wert"] == name:
            ziel_name["wert"] = ""
        zeichne_liste()

    def als_ziel():
        auswahl = liste.selection()
        if auswahl:
            ziel_name["wert"] = auswahl[0]
            uebernehme_vorschlag()
            zeichne_liste()

    dateiknoepfe = ttk.Frame(rahmen)
    dateiknoepfe.grid(row=8, column=0, columnspan=2, sticky="w", pady=(4, 0))
    umgebung.mit_hinweis(ttk.Button(dateiknoepfe, text="Hinzufügen ...", command=hinzufuegen),
                "Nimmt weitere MSU-Dateien in das Paket auf. Kopiert wird erst "
                "beim Übernehmen.").pack(side="left", padx=(0, 4))
    umgebung.mit_hinweis(ttk.Button(dateiknoepfe, text="Als Ziel markieren", command=als_ziel),
                "Macht die markierte Datei zum eigentlichen Update des Produkts. "
                "Alle anderen Dateien gelten als Checkpoint-Updates.").pack(
        side="left", padx=4)
    umgebung.mit_hinweis(ttk.Button(dateiknoepfe, text="Entfernen", command=entfernen),
                "Nimmt die markierte Datei aus dem Paket. Beim Übernehmen wird "
                "sie auch aus dem Produktverzeichnis gelöscht, damit DISM sie "
                "nicht mehr heranzieht.").pack(side="left", padx=4)

    # --- Angaben ---------------------------------------------------
    ttk.Separator(rahmen, orient="horizontal").grid(
        row=9, column=0, columnspan=2, sticky="we", pady=(12, 8))

    angaben = ttk.Frame(rahmen)
    angaben.grid(row=10, column=0, columnspan=2, sticky="we")
    angaben.columnconfigure(1, weight=1)

    version_var = tk.StringVar()
    build_var = tk.StringVar()
    kb_var = tk.StringVar()
    name_var = tk.StringVar()

    ttk.Label(angaben, text="Version (Erscheinungsdatum):").grid(
        row=0, column=0, sticky="w", pady=3)
    ttk.Entry(angaben, textvariable=version_var, width=20).grid(
        row=0, column=1, sticky="w", pady=3)
    ttk.Label(angaben, foreground="#555555",
              text="JJJJ.MM.TT, z. B. 2026.06.09").grid(
        row=0, column=2, sticky="w", padx=(8, 0))

    # Zwei Wege, dasselbe zu erkennen, und ein Produkt braucht genau
    # einen davon. Nur ein Kumulativupdate hinterlaesst eine neue
    # Windows-Buildnummer; ein .NET-Rollup oder ein
    # Servicing-Stack-Update aendert sie nicht. Fuer die wird
    # gefragt, ob DISM das Paket als installiert fuehrt.
    ttk.Label(angaben, text="Ziel-Buildnummer:").grid(
        row=1, column=0, sticky="w", pady=3)
    ttk.Entry(angaben, textvariable=build_var, width=20).grid(
        row=1, column=1, sticky="w", pady=3)
    ttk.Label(angaben, foreground="#555555",
              text="nur beim Kumulativupdate, z. B. 26200.9168 - steht "
                   "im Titel in Klammern").grid(
        row=1, column=2, sticky="w", padx=(8, 0))

    ttk.Label(angaben, text="oder KB-Nummer:").grid(
        row=2, column=0, sticky="w", pady=3)
    ttk.Entry(angaben, textvariable=kb_var, width=20).grid(
        row=2, column=1, sticky="w", pady=3)
    ttk.Label(angaben, foreground="#555555",
              text=".NET-Rollup, Servicing Stack, Defender-Plattform - "
                   "sie aendern den Windows-Build nicht").grid(
        row=2, column=2, sticky="w", padx=(8, 0))

    ttk.Label(angaben, text="Anzeigename:").grid(
        row=3, column=0, sticky="w", pady=3)
    ttk.Entry(angaben, textvariable=name_var, width=44).grid(
        row=3, column=1, columnspan=2, sticky="we", pady=3)

    befund_var = tk.StringVar()
    befund = ttk.Label(rahmen, textvariable=befund_var, foreground="#8a1f1f",
                       wraplength=700, justify="left")
    befund.grid(row=11, column=0, columnspan=2, sticky="w", pady=(8, 0))

    # Woher der Wert im Feld gerade stammt. Gebraucht wird das fuer
    # genau eine Unterscheidung: eine Vorbelegung darf von einer
    # neu hinzugefuegten Datei ueberschrieben werden - schliesslich
    # bringt ein neues Update eine neue Version und Buildnummer mit -,
    # eine Eingabe von Hand dagegen nie.
    feld_quelle = {"version": "", "build": "", "kb": "", "name": ""}
    stille_setzung = {"aktiv": False}
    nebenwerte = {"beschreibung": ""}

    def setze(var, feld, wert, quelle):
        stille_setzung["aktiv"] = True
        try:
            var.set(wert)
            feld_quelle[feld] = quelle
        finally:
            stille_setzung["aktiv"] = False

    def darf_ueberschreiben(feld):
        return feld_quelle.get(feld) in ("", "produkt")

    def uebernehme_vorschlag():
        """
        Aus den Begleitdateien ausfuellen. Leere Felder immer, aus dem
        Produkt vorbelegte auch - nur von Hand Eingetipptes bleibt.
        """
        pfade = [e["quelle"] for e in dateien.values() if e["quelle"]]
        vorgabe = msuimport_mod.vorschlag(pfade, manifest)
        kb_vorschlag = ""
        for pfad in pfade:
            info = msuimport_mod.wissen_ueber(pfad, manifest)
            if not nebenwerte["beschreibung"] and info.get("beschreibung"):
                nebenwerte["beschreibung"] = info["beschreibung"]
            if not kb_vorschlag and info.get("kb"):
                kb_vorschlag = info["kb"]
        for feld, var, wert in (
                ("version", version_var, vorgabe["version"]),
                ("build", build_var, vorgabe["build"]),
                ("kb", kb_var, kb_vorschlag),
                ("name", name_var, vorgabe["name"])):
            if not wert:
                continue
            if not var.get().strip() or darf_ueberschreiben(feld):
                setze(var, feld, wert, vorgabe["quellen"].get(feld, "datei"))
        if not produkt_var.get().strip() and vorgabe["produkt_id"]:
            produkt_var.set(vorgabe["produkt_id"])

    def aktuelle_werte():
        # beschreibung hat kein Eingabefeld - sie wird nicht
        # bearbeitet, sondern nur weitergereicht. Ohne sie bliebe in
        # der version.json des Produkts ein Feld leer, das die Quelle
        # sehr wohl kennt.
        return {
            "produkt_id": produkt_var.get().strip().lower(),
            "version": version_var.get().strip(),
            "build": build_var.get().strip(),
            "kb": kb_var.get().strip().upper(),
            "name": name_var.get().strip(),
            "beschreibung": nebenwerte["beschreibung"],
        }

    def pruefe_eingaben(*_e):
        pfade = [e["quelle"] or n for n, e in dateien.items()]
        fehler = msuimport_mod.pruefe(
            aktuelle_werte(), pfade, ziel_name["wert"],
            dateien.get(ziel_name["wert"], {}).get("build", ""))
        befund_var.set("\n".join("• " + f for f in fehler))
        uebernehmen_knopf.configure(
            state="disabled" if fehler else "normal")

    def bei_eingabe(feld):
        if not stille_setzung["aktiv"] and feld:
            feld_quelle[feld] = "benutzer"
        pruefe_eingaben()

    for feld, var in (("version", version_var), ("build", build_var),
                      ("kb", kb_var), ("name", name_var),
                      ("", produkt_var)):
        var.trace_add("write",
                      lambda *_a, _f=feld: bei_eingabe(_f))

    # --- Knopfleiste ----------------------------------------------
    knopfleiste = ttk.Frame(rahmen)
    knopfleiste.grid(row=12, column=0, columnspan=2, sticky="e", pady=(10, 0))

    def uebernehmen():
        werte = aktuelle_werte()
        eintraege = [{"quelle": e["quelle"], "name": n,
                      "ziel": n == ziel_name["wert"],
                      "sha256": e["sha256"], "groesse": e.get("groesse"),
                      "signatur": e.get("signatur", "")}
                     for n, e in sorted(dateien.items())]
        produkt = werte["produkt_id"]
        dialog.destroy()

        def work():
            umgebung.emit("")
            umgebung.emit("--- MSU-Update verwalten: " + produkt)
            try:
                msuimport_mod.uebernehmen(produkt, eintraege, werte, umgebung.emit)
                daten = probe_mod.probe_product(produkt)[0]
                umgebung.emit("Analysiert: " + str(daten.get("installer", "")))
            except Exception as exc:  # noqa: BLE001
                umgebung.emit("FEHLER: " + str(exc))
            # "done" laesst die Produktliste ohnehin neu einlesen.
            umgebung.messages.put(("done", "Bereit."))

        umgebung.busy(True, "MSU-Update wird verwaltet ...")
        threading.Thread(target=work, daemon=True).start()

    uebernehmen_knopf = ttk.Button(knopfleiste, text="Übernehmen",
                                   command=uebernehmen, state="disabled")
    uebernehmen_knopf.pack(side="right", padx=3)
    umgebung.mit_hinweis(uebernehmen_knopf,
                "Schreibt Dateien und Angaben in das Produkt und analysiert es "
                "neu. Die Schaltfläche wird erst aktiv, wenn alle nötigen "
                "Angaben vorhanden sind.")
    umgebung.mit_hinweis(ttk.Button(knopfleiste, text="Abbrechen", command=dialog.destroy),
                "Schließt das Fenster, ohne etwas zu verändern.").pack(
        side="right", padx=3)

    # Vorhandene Dateien der gewaehlten Vorlage als Ausgangszustand.
    def lade_vorhandene():
        """
        Ausgangszustand beim Wechsel des Produkts: seine Dateien und
        das, was es ueber sich weiss.

        Das Vorbelegen ist keine Bequemlichkeit. Ohne es steht beim
        Oeffnen eines vorhandenen Produkts "Es fehlt die Version"
        und "Es fehlt die Ziel-Buildnummer" - obwohl beides in der
        product.toml des Produkts steht.
        """
        produkt = vorlage_var.get().strip().lower()
        produkt_dir = os.path.join(stand.ROOT, "products", produkt)
        files_dir = os.path.join(produkt_dir, "files")
        dateien.clear()
        ziel_name["wert"] = ""
        bekannt = (msuimport_mod.bekanntes_produkt(produkt)
                   if produkt else {"dateien": {}})

        if produkt and os.path.isdir(files_dir):
            for name in sorted(os.listdir(files_dir)):
                if not name.lower().endswith(".msu"):
                    continue
                # Pruefsumme und Groesse aus der version.json des
                # Produkts, damit sie beim Neuschreiben nicht
                # verlorengehen. Kopiert wird nichts - die Datei
                # liegt ja schon am Platz.
                gemerkt = bekannt["dateien"].get(name.lower(), {})
                dateien[name] = {
                    "quelle": os.path.join(files_dir, name),
                    "sha256": gemerkt.get("sha256", ""),
                    # Die gemerkte Groesse NICHT uebernehmen: sie
                    # wuerde gegen die Datei geprueft, die schon am
                    # Platz liegt, und ein Fehler daran waere ohnehin
                    # nicht mehr behebbar. Fehlt sie, traegt sie
                    # msuimport aus der Datei selbst nach.
                    "groesse": None,
                    "signatur": gemerkt.get("signature", ""),
                    "herkunft": "liegt bereits im Produkt",
                }
            aktueller = stand.lade_installer_name(produkt)
            if aktueller in dateien:
                ziel_name["wert"] = aktueller

        nebenwerte["beschreibung"] = bekannt.get("beschreibung", "") or ""

        for feld, var, wert in (("version", version_var, bekannt.get("version")),
                                ("build", build_var, bekannt.get("build")),
                                ("kb", kb_var, bekannt.get("kb")),
                                ("name", name_var, bekannt.get("name"))):
            setze(var, feld, wert or "", "produkt" if wert else "")
        zeichne_liste()

    def leere_form():
        dateien.clear()
        ziel_name["wert"] = ""
        nebenwerte["beschreibung"] = ""
        for feld, var in (("version", version_var), ("build", build_var),
                          ("kb", kb_var), ("name", name_var)):
            setze(var, feld, "", "")
        zeichne_liste()

    def wechsle_modus(*_e):
        zustand = msu_modus_zustand(
            modus_var.get(), vorhandene, vorlage_var.get())
        vorlage_var.set(zustand["vorlage"])
        produkt_var.set(zustand["produkt"])
        if modus_var.get() == "bearbeiten":
            vorlage_box.configure(state="readonly")
            produkt_eingabe.configure(state="disabled")
        elif modus_var.get() == "kopieren":
            vorlage_box.configure(state="readonly")
            produkt_eingabe.configure(state="normal")
        else:
            vorlage_box.configure(state="disabled")
            produkt_eingabe.configure(state="normal")
        if zustand["laden"]:
            lade_vorhandene()
        else:
            leere_form()
        if modus_var.get() == "kopieren":
            produkt_eingabe.focus_set()

    def vorlage_gewaehlt(*_e):
        if modus_var.get() == "neu":
            return
        zustand = msu_modus_zustand(
            modus_var.get(), vorhandene, vorlage_var.get())
        produkt_var.set(zustand["produkt"])
        lade_vorhandene()

    modus_var.trace_add("write", wechsle_modus)
    vorlage_box.bind("<<ComboboxSelected>>", vorlage_gewaehlt)
    wechsle_modus()
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
