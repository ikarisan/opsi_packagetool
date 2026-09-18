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

import panel_ablauf as ablauf        # noqa: E402
import panel_bausteine as bausteine  # noqa: E402
import panel_stand as stand          # noqa: E402
import review as review_mod          # noqa: E402


def zeige_review(parent, pruefung):
    """
    Zeigt die aus der Datei gelesenen Angaben zur Bestaetigung.

    Rueckgabe:
      dict  - die geaenderten Felder (leer, wenn nur bestaetigt wurde)
      None  - abgebrochen; der laufende Durchgang endet dann

    Laeuft ausschliesslich im Tk-Hauptthread.
    """
    import tkinter as tk
    from tkinter import filedialog, ttk

    fenster = tk.Toplevel(parent)
    fenster.title(("Bearbeiten: " if pruefung.get("modus") == "bearbeiten"
                   else "Analyse: ") + pruefung["produkt"])
    # Kein transient(): unter Windows verliert ein solches Fenster die
    # Schaltflaechen zum Maximieren und Minimieren. Modal bleibt es ueber
    # grab_set() am Ende.
    #
    # Gross, weil 1920x1080 die kleinste Aufloesung ist, fuer die das Panel
    # gedacht ist: drei Viertel der Breite, fast die ganze Hoehe. Die
    # frueher festen 1100x860 Punkte reichten bei Windows-Skalierung
    # (125 %, 150 %) nicht - die Schrift waechst mit, das Fenster nicht.
    schirm_b, schirm_h = fenster.winfo_screenwidth(), fenster.winfo_screenheight()
    breite = min(max(1100, int(schirm_b * 0.75)), schirm_b - 40)
    hoehe = min(max(860, int(schirm_h * 0.9)), schirm_h - 80)
    fenster.geometry("{0}x{1}+{2}+{3}".format(
        breite, hoehe, max(0, (schirm_b - breite) // 2), max(0, (schirm_h - hoehe) // 3)))
    fenster.minsize(760, 520)

    ergebnis = {"wert": None}
    ist_neu = pruefung["neu_angelegt"]

    rahmen = ttk.Frame(fenster, padding=12)
    rahmen.pack(fill="both", expand=True)

    ttk.Label(
        rahmen,
        text=("Neues Produkt " if ist_neu else "Vorhandenes Produkt ")
             + pruefung["produkt"],
        font=("TkDefaultFont", 11, "bold"),
    ).pack(anchor="w")
    ttk.Label(
        rahmen, wraplength=900, foreground="#555",
        text=("Die Angaben stammen aus der Installerdatei. Was hier bestätigt "
              "wird, landet in product.toml." if ist_neu else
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
    # uebernehmen() stehen, damit die Funktion darauf zugreifen kann.
    einwand_var = tk.StringVar()

    def uebernehmen():
        geaendert = {}
        einwaende = []
        aktueller_typ = (eingaben["source.type"].get().strip()
                         if "source.type" in eingaben else "")
        for feld in pruefung["felder"]:
            # Ausgeblendete typabhaengige Felder nicht schreiben: wer den
            # Typ waehrend der Bearbeitung wechselt, soll den Rest des
            # vorigen Typs nicht in der product.toml wiederfinden.
            if feld.get("nur_bei_typ") and aktueller_typ not in feld["nur_bei_typ"]:
                continue
            neu = eingaben[feld["schluessel"]].get().strip()
            meldung = review_mod.pruefe_feldwert(feld, neu)
            if meldung:
                einwaende.append(meldung)
                continue
            if neu != str(feld["bisher"]):
                geaendert[feld["schluessel"]] = neu
        # Widersprueche zwischen mehreren Feldern. Ohne diese Runde
        # liesse sich ein Zustand bestaetigen, den erst der Bau ablehnt -
        # lange nachdem das Fenster zu ist.
        einwaende += review_mod.pruefe_felder(
            {f["schluessel"]: eingaben[f["schluessel"]].get().strip()
             for f in pruefung["felder"]})
        if einwaende:
            # Nicht schliessen: sonst waere die Eingabe weg und der
            # Grund mit ihr.
            einwand_var.set("\n".join("• " + e for e in einwaende))
            return
        # Bloecke: nur die geaenderten Arten pruefen und schreiben. Ein
        # schon fehlerhafter, unveraenderter Block soll nicht verhindern,
        # dass sich anderes speichern laesst - den meldet der Bau.
        bloecke = {t.name: t.werte() for t in block_tabellen if t.geaendert()}
        werte_jetzt = {f["schluessel"]: eingaben[f["schluessel"]].get()
                       for f in pruefung["felder"]}
        pruef_bloecke = dict(bloecke)
        args_alt = next((str(f["bisher"]) for f in pruefung["felder"]
                         if f["schluessel"] == "install.property_args"), "")
        if "property" in bloecke or werte_jetzt.get("install.property_args", "").strip() \
                != args_alt.strip():
            pruef_bloecke.setdefault("property", next(
                t.werte() for t in block_tabellen if t.name == "property"))
        else:
            werte_jetzt.pop("install.property_args", None)
        einwaende = review_mod.pruefe_bloecke(pruef_bloecke, werte_jetzt)
        if einwaende:
            einwand_var.set("\n".join("• " + e for e in einwaende))
            return
        if bloecke:
            geaendert[review_mod.BLOECKE_SCHLUESSEL] = bloecke
        if dep_liste is not None:
            gewaehlt = [dep_liste.get(i) for i in dep_liste.curselection()]
            if gewaehlt != list(pruefung["dependency"]):
                geaendert["dependency"] = gewaehlt

        # Das Bild wird HIER geschrieben, im Tk-Faden: das Verkleinern
        # laeuft ueber PhotoImage, und Tk ist nicht threadsicher. Nach
        # draussen geht nur der Protokolltext - genauso wie bei
        # "dependency" ein reservierter Schluessel, kein Feld.
        meldungen = []
        uebernimm_bild(meldungen.append)
        if meldungen:
            geaendert[ablauf.BILD_MELDUNGEN] = meldungen

        ergebnis["wert"] = geaendert
        fenster.destroy()

    def abbrechen():
        ergebnis["wert"] = None
        fenster.destroy()

    knoepfe = ttk.Frame(rahmen)
    knoepfe.pack(side="bottom", fill="x", pady=(10, 0))
    # Nicht "Abbrechen": das waere zweideutig, wenn mehrere Produkte
    # ausgewaehlt sind. Verworfen wird genau dieses eine.
    bausteine.hinweis(ttk.Button(knoepfe, text="Dieses Produkt überspringen", command=abbrechen),
            "Verwirft alle Änderungen in diesem Fenster. Für dieses Produkt "
            "entfallen die weiteren Schritte des laufenden Durchgangs; andere "
            "ausgewählte Produkte laufen weiter.").pack(side="right")
    bausteine.hinweis(ttk.Button(knoepfe, text="Übernehmen und weiter", command=uebernehmen),
            "Prüft alle Angaben und schreibt die geänderten in product.toml. "
            "Bei einem Widerspruch bleibt das Fenster offen, und der Grund "
            "steht darüber.").pack(side="right", padx=(0, 8))
    if review_mod.hat_fehler(pruefung):
        ttk.Label(knoepfe, foreground="#b00000", wraplength=520,
                  text="Mit diesen Befunden wird der Bau fehlschlagen.").pack(
            side="left")
    ttk.Label(rahmen, textvariable=einwand_var, foreground="#b00000",
              wraplength=880, justify="left").pack(side="bottom", anchor="w")
    ttk.Separator(rahmen, orient="horizontal").pack(side="bottom", fill="x")

    # --- Die Felder ---------------------------------------------------
    # Registerkarten statt einer langen Liste: sechzehn Felder
    # untereinander sprengen die Fensterhoehe, und ein Rollbalken
    # versteckt genau das, was man vergleichen will. So ist immer eine
    # ganze Karte auf einen Blick da, und das Fenster bleibt so hoch wie
    # seine laengste.
    #
    # Die Karten sind die Sektionen der product.toml - wer ein Feld
    # sucht, findet es dort, wo es auch in der Datei steht.
    buch = ttk.Notebook(rahmen)
    buch.pack(fill="x", pady=(0, 6))

    eingaben = {}
    typen = review_mod.bekannte_typen()
    # Widgets typabhaengiger Felder, um sie beim Wechsel des
    # Installertyps ein- und auszublenden.
    typ_abhaengig = []
    typ_variable = {"wert": None}

    # Das Bild im Installationsfenster. "quelle" ist der Pfad der
    # gewaehlten Vorlage, solange sie noch ausserhalb des Produkts
    # liegt; "foto" haelt die Referenz auf das angezeigte PhotoImage.
    # Ohne die raeumt Python es ab und das Bild verschwindet wieder -
    # der Klassiker bei tkinter.
    bildzustand = {"quelle": "", "bild": None, "text": None, "foto": None}
    produkt_dir = os.path.join(stand.ROOT, "products", pruefung["produkt"])
    # Die Vorschau des Installeraufrufs auf der Karte Installation. Nicht
    # "vorschau" - so heisst in der Kartenschleife schon der Rahmen der
    # Bildvorschau, und der ueberschrieb dieses Dictionary.
    aufruf_vorschau = {"text": None, "meldung": None}

    def zeige_bild(pfad):
        """Vorschau auffrischen. Sie zeigt das Ergebnis, nicht die Vorlage."""
        if bildzustand["bild"] is None:
            return
        bildzustand["bild"].configure(image="")
        bildzustand["foto"] = None
        if not pfad:
            bildzustand["text"].configure(text="Kein Bild hinterlegt.")
            return
        if not os.path.isfile(pfad):
            bildzustand["text"].configure(
                text="Die Datei fehlt: " + pfad + "  Der Bau bricht damit ab.")
            return
        foto, meldung = bausteine.bild_fuer_produkt(tk, pfad)
        bildzustand["text"].configure(text=meldung)
        if foto is not None:
            bildzustand["bild"].configure(image=foto)
            bildzustand["foto"] = foto

    def waehle_bild(variable):
        pfad = filedialog.askopenfilename(
            parent=fenster, title="Bild fuer das Installationsfenster",
            filetypes=[("PNG-Bilder", "*.png"),
                       ("Alle Dateien", "*.*")])
        if not pfad:
            return
        bildzustand["quelle"] = pfad
        # Im Feld steht der Zielname, nicht der Quellpfad: geschrieben
        # wird immer PNG, wenn wir das Bild selbst erzeugen, sonst die
        # Endung der Vorlage.
        endung = os.path.splitext(pfad)[1].lower()
        variable.set("icon" + (".png" if endung == ".png" else endung))
        zeige_bild(pfad)

    def uebernimm_bild(log):
        """
        Legt das gewaehlte Bild im Produktverzeichnis ab. Laeuft erst
        beim Uebernehmen - wer das Fenster verwirft, hinterlaesst nichts.
        """
        quelle = bildzustand["quelle"]
        if not quelle or not os.path.isfile(quelle):
            return
        name = eingaben["product.icon"].get().strip()
        if not name:
            return
        ziel = os.path.join(produkt_dir, name)
        if os.path.abspath(quelle) == os.path.abspath(ziel):
            return
        foto, _meldung = bausteine.bild_fuer_produkt(tk, quelle)
        kante = review_mod.icon_kante()
        if foto is not None and (foto.width(), foto.height()) == (kante, kante) \
                and review_mod.bildmasse(quelle) != (kante, kante):
            foto.write(ziel, format="png")
            log("  Bild auf {0}x{0} verkleinert: {1}".format(kante, name))
        else:
            shutil.copy2(quelle, ziel)
            log("  Bild uebernommen: " + name)

    # Komponenten und Aufgaben eines Inno-Setups. Die Aufgaben-Auswahl
    # braucht die Komponenten-Auswahl, um abhaengige Aufgaben zu markieren.
    inno = pruefung.get("inno") or {"typen": [], "komponenten": [], "aufgaben": []}
    inno_widgets = {}

    nach_gruppe = {}
    for feld in pruefung["felder"]:
        nach_gruppe.setdefault(feld.get("gruppe", "Sonstiges"), []).append(feld)
    # Die Array-Tabellen ([[pre.registry]] ...) stehen unter den Feldern
    # ihrer Karte; eine Karte kann auch nur aus ihnen bestehen.
    bloecke_nach_gruppe = {}
    for _block in review_mod.BLOECKE:
        bloecke_nach_gruppe.setdefault(_block["gruppe"], []).append(_block["name"])
        nach_gruppe.setdefault(_block["gruppe"], [])
    block_tabellen = []
    reihenfolge = [g for g in review_mod.GRUPPEN if g in nach_gruppe]
    reihenfolge += [g for g in nach_gruppe if g not in reihenfolge]

    karten = []
    for gruppe in reihenfolge:
        blatt = ttk.Frame(buch, padding=10)
        buch.add(blatt, text=" " + gruppe + " ")
        blatt.columnconfigure(2, weight=1)
        if not ist_neu and nach_gruppe[gruppe]:
            ttk.Label(blatt, text="bisher", foreground="#777").grid(
                row=0, column=1, sticky="w", padx=(0, 10))
            ttk.Label(blatt, text="wird gebaut mit", foreground="#777").grid(
                row=0, column=2, sticky="w")

        karten_felder = []
        for zeile, feld in enumerate(nach_gruppe[gruppe], start=1):
            art = feld.get("art", "text")
            # Mehrzeilige Bedienelemente: Beschriftung oben, nicht mittig.
            oben = art in ("zeilen", "umgebung", "mehrzeilig", "features", "aufgaben")
            beschriftung = ttk.Label(blatt, text=feld["beschriftung"] + ":")
            beschriftung.grid(row=zeile, column=0, sticky="nw" if oben else "w",
                              pady=4, padx=(0, 10))
            if not ist_neu:
                abweichung = str(feld["bisher"]) != str(feld["vorschlag"])
                bisher_label = ttk.Label(
                    blatt, text=feld["bisher"] or "-", width=28,
                    wraplength=240, justify="left",
                    foreground="#b06000" if abweichung else "#777",
                )
                bisher_label.grid(row=zeile, column=1, padx=(0, 10), pady=4,
                                  sticky="nw" if oben else "w")
            else:
                bisher_label = None
            variable = tk.StringVar(value=feld["vorschlag"])
            if art in ("zeilen", "umgebung"):
                variable = bausteine.ZeilenFeld(blatt, feld["vorschlag"])
                widget = variable.widget
            elif art == "mehrzeilig":
                variable = bausteine.ZeilenFeld(blatt, feld["vorschlag"],
                                      hoehe=feld.get("hoehe", 3), umbrechen=True)
                widget = variable.widget
            elif art == "setuptyp" and inno["typen"]:
                variable = bausteine.SetupTypAuswahl(blatt, inno["typen"], feld["vorschlag"])
                widget = variable.widget
                inno_widgets["typ"] = variable
            elif art == "setuptyp":
                widget = ttk.Entry(blatt, textvariable=variable)
            elif art == "features" and inno["komponenten"]:
                variable = bausteine.InnoAuswahl(blatt, inno["komponenten"], feld["vorschlag"],
                                       typen=inno["typen"])
                widget = variable.widget
                inno_widgets["komponenten"] = variable
                if inno_widgets.get("typ"):
                    variable.verbinde_typ(inno_widgets["typ"])
            elif art == "aufgaben" and inno["aufgaben"]:
                variable = bausteine.InnoAuswahl(blatt, inno["aufgaben"], feld["vorschlag"],
                                       aufgaben=True)
                widget = variable.widget
                if inno_widgets.get("komponenten"):
                    variable.verbinde_komponenten(inno_widgets["komponenten"])
            elif art == "aufgaben":
                widget = ttk.Frame(blatt)
                ttk.Entry(widget, textvariable=variable).pack(fill="x")
                ttk.Label(widget, foreground="#555", wraplength=520, justify="left",
                          text="Die Datei nennt keine Aufgaben. Namen von Hand, mit "
                               "Komma getrennt; leer = ausdrücklich keine, "
                               + review_mod.AUFGABEN_VORGABE
                               + " = so, wie der Installer es vorsieht.").pack(anchor="w")
            elif art == "features" and pruefung["features"]:
                variable = bausteine.FeatureAuswahl(
                    blatt, pruefung["features"],
                    pruefung.get("feature_titel", {}),
                    review_mod.aus_text("features", feld["vorschlag"]))
                widget = variable.widget
            elif art == "features":
                # Die Datei nennt keine Features - etwa ein Inno-Setup, das
                # sich nicht lesen liess, oder eines ohne Komponenten.
                widget = ttk.Frame(blatt)
                ttk.Entry(widget, textvariable=variable).pack(fill="x")
                ttk.Label(widget, foreground="#555", wraplength=520,
                          justify="left",
                          text="Die Datei nennt keine Features. Namen von Hand, "
                               "mit Komma getrennt - bei Inno die "
                               "Komponenten.").pack(anchor="w")
            elif art == "auswahl" and feld.get("werte") is not None:
                widget = ttk.Combobox(blatt, textvariable=variable,
                                      values=list(feld["werte"]),
                                      state="readonly")
            elif art == "auswahl":
                widget = ttk.Combobox(blatt, textvariable=variable,
                                      values=typen)
                if feld["schluessel"] == "source.type":
                    typ_variable["wert"] = variable
            elif art == "ja_nein_leer":
                widget = ttk.Combobox(blatt, textvariable=variable,
                                      values=list(review_mod.JA_NEIN),
                                      state="readonly")
            elif art == "datei":
                widget = ttk.Frame(blatt)
                ttk.Entry(widget, textvariable=variable).pack(
                    side="left", fill="x", expand=True)
                ttk.Button(widget, text="Auswählen …",
                           command=lambda v=variable: waehle_bild(v)).pack(
                    side="left", padx=(6, 0))
            else:
                widget = ttk.Entry(blatt, textvariable=variable)
            widget.grid(row=zeile, column=2, sticky="ew", pady=4)
            eingaben[feld["schluessel"]] = variable
            widgets = [w for w in (beschriftung, bisher_label, widget) if w]
            karten_felder.append((feld, widgets))
            if feld.get("nur_bei_typ"):
                typ_abhaengig.append((feld, widgets))

        # Die Vorschau steht unter dem Raster, nicht daneben: 160 Punkte
        # Hoehe wuerden die Zeilenhoehe der ganzen Karte sprengen.
        if any(f.get("art") == "datei" for f in nach_gruppe[gruppe]):
            vorschau = ttk.Frame(blatt)
            vorschau.grid(row=len(nach_gruppe[gruppe]) + 1, column=1,
                          columnspan=2, sticky="w", pady=(10, 0))
            bildzustand["bild"] = ttk.Label(vorschau, relief="solid",
                                            borderwidth=1)
            bildzustand["bild"].pack(side="left")
            bildzustand["text"] = ttk.Label(vorschau, foreground="#555",
                                            wraplength=420, justify="left")
            bildzustand["text"].pack(side="left", padx=(10, 0), anchor="n")

        # Was aus den Feldern dieser Karte am Client wird. Wer Argumente
        # blind eintippt, sieht sonst erst im Log des Clients, dass ein
        # Schalter doppelt dasteht oder ein Anfuehrungszeichen fehlt.
        if any(f["schluessel"] == "install.args" for f in nach_gruppe[gruppe]):
            aufruf = ttk.LabelFrame(
                blatt, text="So wird der Installer am Client aufgerufen",
                padding=8)
            aufruf.grid(row=len(nach_gruppe[gruppe]) + 1, column=0,
                        columnspan=3, sticky="ew", pady=(10, 0))
            aufruf_vorschau["text"] = tk.Text(
                aufruf, height=3, width=40, wrap="char", relief="flat",
                font="TkFixedFont",
                background=ttk.Style().lookup("TFrame", "background") or "#f0f0f0")
            aufruf_vorschau["text"].pack(fill="x")
            aufruf_vorschau["meldung"] = ttk.Label(aufruf, wraplength=880,
                                                   justify="left")
            aufruf_vorschau["meldung"].pack(anchor="w", pady=(4, 0))

        for nummer, block_name in enumerate(bloecke_nach_gruppe.get(gruppe, [])):
            tabelle = bausteine.BlockTabelle(blatt, block_name,
                                   pruefung.get("bloecke", {}).get(block_name, []), fenster)
            tabelle.widget.grid(row=len(nach_gruppe[gruppe]) + 2 + nummer, column=0,
                                columnspan=3, sticky="ew", pady=(10, 0))
            block_tabellen.append(tabelle)

        karten.append((blatt, karten_felder))

    def zeige_typabhaengige(*_e):
        """
        Blendet die Felder ein, die nur zu einem bestimmten Installertyp
        gehoeren. Muss auf Aenderungen reagieren: wer den Typ hier erst
        auf 'generic' setzt, braucht das Feld fuer den
        Installationsbefehl sofort und nicht erst beim naechsten
        Analysieren.
        """
        aktuell = typ_variable["wert"].get().strip() if typ_variable["wert"] else ""
        for feld, widgets in typ_abhaengig:
            sichtbar = aktuell in feld["nur_bei_typ"]
            for widget in widgets:
                if sichtbar:
                    widget.grid()
                else:
                    widget.grid_remove()
        # Eine Karte, von der nichts uebrig ist, verschwindet mit. Das
        # betrifft die Karte Installeraufruf bei einem Typ, der keinen
        # Installer aufruft (files) - und jede Karte, die ein spaeter
        # ergaenztes Feld sonst leer hinterliesse. "hidden" statt forget():
        # es behaelt die Position, forget() haenge die Karte beim
        # Zurueckholen ans Ende.
        for blatt, karten_felder in karten:
            uebrig = any(
                (not feld.get("nur_bei_typ")) or aktuell in feld["nur_bei_typ"]
                for feld, _w in karten_felder) or not karten_felder
            buch.tab(blatt, state="normal" if uebrig else "hidden")

    if typ_variable["wert"] is not None:
        typ_variable["wert"].trace_add("write", zeige_typabhaengige)
    zeige_typabhaengige()

    # Steht schon ein Bild in der product.toml, gleich zeigen. Fehlt die
    # Datei, sagt die Unterschrift das - generate.py bricht in dem Fall
    # ab, und das soll man vorher sehen und nicht erst beim Bauen.
    if "product.icon" in eingaben:
        vorhanden = eingaben["product.icon"].get().strip()
        zeige_bild(os.path.join(produkt_dir, vorhanden) if vorhanden else "")

    def aktualisiere_vorschau():
        if aufruf_vorschau["text"] is None:
            return
        werte = {kennung: v.get() for kennung, v in eingaben.items()}
        zeile, meldung = review_mod.vorschau_aufruf(
            werte.get("source.type", "").strip(), pruefung.get("installer", ""),
            pruefung["produkt"], werte, pruefung.get("transform", ""),
            [a["name"] for a in inno["aufgaben"]])
        feld = aufruf_vorschau["text"]
        feld.configure(state="normal")
        feld.delete("1.0", "end")
        feld.insert("1.0", zeile or "-")
        feld.configure(state="disabled")
        aufruf_vorschau["meldung"].configure(
            text=meldung, foreground="#555" if zeile else "#b00000")

    for kennung in ("source.type", "install.command", "install.msiProperties",
                    "install.setupType", "install.addLocal", "install.tasks",
                    "install.args"):
        if kennung in eingaben:
            bausteine.bei_aenderung(eingaben[kennung], aktualisiere_vorschau)
    aktualisiere_vorschau()

    # --- Abhaengigkeiten ----------------------------------------------
    abh = ttk.LabelFrame(rahmen, text="Setzt voraus", padding=8)
    abh.pack(fill="both", expand=True, pady=(10, 0))
    dep_liste = None

    if pruefung["dependency_einfach"]:
        ttk.Label(abh, foreground="#555", wraplength=880,
                  text="Produkte, die vorher installiert sein müssen. opsi sorgt "
                       "selbst für die Reihenfolge und holt Fehlendes nach. "
                       "Mehrfachauswahl mit Strg oder Umschalt; nichts ausgewählt "
                       "bedeutet: keine Abhängigkeit.").pack(anchor="w",
                                                             pady=(0, 6))
        kasten = ttk.Frame(abh)
        kasten.pack(fill="both", expand=True)
        dep_liste = tk.Listbox(kasten, selectmode="extended", height=5,
                               exportselection=False, activestyle="none")
        leiste = ttk.Scrollbar(kasten, orient="vertical",
                               command=dep_liste.yview)
        dep_liste.configure(yscrollcommand=leiste.set)
        dep_liste.pack(side="left", fill="both", expand=True)
        leiste.pack(side="right", fill="y")
        for zeile, name in enumerate(pruefung["dependency_auswahl"]):
            dep_liste.insert("end", name)
            if name in pruefung["dependency"]:
                dep_liste.selection_set(zeile)
        # Eine bereits eingetragene Abhaengigkeit auf ein Produkt, das es
        # hier nicht mehr gibt, darf nicht stillschweigend verschwinden.
        verwaist = [z for z in pruefung["dependency"]
                    if z not in pruefung["dependency_auswahl"]]
        if verwaist:
            ttk.Label(abh, foreground="#b00000", wraplength=880,
                      text="Eingetragen, aber nicht im Repository: "
                           + ", ".join(verwaist)
                           + ". Beim Übernehmen geht dieser Eintrag verloren.").pack(
                anchor="w", pady=(6, 0))
    else:
        # Abweichende Felder lassen sich mit einer blossen Produktliste
        # nicht abbilden, ohne beim Speichern etwas zu verlieren.
        # Also anzeigen, nicht anfassen.
        dep_liste = None
        for zeile, dep in enumerate(review_mod.lade_dependencies(
                pruefung["produkt"])):
            ttk.Label(abh, text="• " + (dep.get("requiredProduct") or "?")
                      + "   (" + ", ".join(
                          k + "=" + str(v) for k, v in sorted(dep.items())
                          if k != "requiredProduct") + ")").grid(
                row=zeile, column=0, columnspan=2, sticky="w")
        ttk.Label(abh, foreground="#b06000", wraplength=880,
                  text="Diese Abhängigkeiten weichen von der einfachen Form ab "
                       "und werden hier nicht verändert — bitte in product.toml "
                       "bearbeiten.").grid(
            row=99, column=0, columnspan=2, sticky="w", pady=(6, 0))

    # --- Die Befunde --------------------------------------------------
    befunde = ttk.LabelFrame(rahmen, text="Befunde", padding=8)
    befunde.pack(fill="both", expand=True, pady=(10, 10))
    text = tk.Text(befunde, height=8, wrap="word", relief="flat",
                   background=fenster.cget("background"))
    text.pack(fill="both", expand=True)
    text.tag_configure(review_mod.FEHLER, foreground="#b00000")
    text.tag_configure(review_mod.WARNUNG, foreground="#b06000")
    text.tag_configure(review_mod.HINWEIS, foreground="#333333")
    if pruefung["befunde"]:
        for befund in pruefung["befunde"]:
            text.insert("end", review_mod.STUFEN_TEXT[befund["stufe"]] + ": "
                        + befund["text"] + "\n\n", befund["stufe"])
    else:
        text.insert("end", "Nichts zu bemerken.", review_mod.HINWEIS)
    text.configure(state="disabled")

    # Das Schliesskreuz zaehlt als Abbruch - sonst haengt der
    # Arbeitsthread, der auf die Antwort wartet.
    fenster.protocol("WM_DELETE_WINDOW", abbrechen)
    # Ohne transient() liegt das Fenster nicht von selbst ueber dem Panel.
    fenster.lift()
    fenster.focus_force()
    fenster.grab_set()
    fenster.wait_window()
    return ergebnis["wert"]
