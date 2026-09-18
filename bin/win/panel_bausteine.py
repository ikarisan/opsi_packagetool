#!/usr/bin/env python3
"""
panel_bausteine.py - Bausteine fuer die Oberflaeche.

Widgets ohne Produktwissen: eine Blasenhilfe, ein mehrzeiliges Eingabe-
feld, ein Gitternetz ueber einer Tabelle, eine Liste zum Bearbeiten von
Bloecken, die Auswahlfelder fuer MSI-Features und Inno-Komponenten. Sie
wissen nichts von Schritten, Produkten oder dem Server - deshalb stehen
sie hier und nicht im Fenster, und deshalb kann jeder Dialog sie
benutzen.

tkinter wird ueberall erst im Rumpf geholt, nie beim Import. So laesst
sich dieses Modul auch dort einlesen, wo es keinen Bildschirm gibt.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review as review_mod      # noqa: E402


def bei_aenderung(variable, rueckruf):
    """Ruft rueckruf() bei jeder Aenderung - an einer StringVar wie an
    den Feldern unten, die nur so tun, als waeren sie eine."""
    if hasattr(variable, "beobachte"):
        variable.beobachte(rueckruf)
    else:
        variable.trace_add("write", lambda *_a: rueckruf())


class ZeilenFeld:
    """
    Ein mehrzeiliges Eingabefeld mit der Schnittstelle einer StringVar:
    get(), set() und beobachte(). Das Bestaetigungsfenster behandelt
    damit alle Felder gleich, egal welches Bedienelement dahintersteht.

    Fuer msiProperties: ein Eintrag je Zeile. Als Komma-Liste wie bei den
    Prozessen zerfiele INSTALLDIR="C:\\A,B" in zwei Teile.
    """

    def __init__(self, eltern, wert, hoehe=2, umbrechen=False):
        import tkinter as tk
        self._rueckrufe = []
        # Zwei Zeilen reichen fuer den Alltag (ALLUSERS, REBOOT); mehr
        # rollt. Hoeher hiesse: das ganze Fenster waechst mit.
        self.widget = tk.Text(eltern, height=hoehe, width=40,
                              wrap="word" if umbrechen else "none",
                              undo=True, font="TkDefaultFont")
        self.set(wert)
        self.widget.bind("<<Modified>>", self._geaendert)

    def get(self):
        return self.widget.get("1.0", "end-1c")

    def set(self, wert):
        self.widget.delete("1.0", "end")
        self.widget.insert("1.0", wert or "")
        self.widget.edit_modified(False)

    def beobachte(self, rueckruf):
        self._rueckrufe.append(rueckruf)

    def _geaendert(self, _ereignis=None):
        # <<Modified>> kommt nur, wenn der Merker umschlaegt. Ohne das
        # Zuruecksetzen gaebe es genau ein Ereignis und danach keines mehr.
        if not self.widget.edit_modified():
            return
        self.widget.edit_modified(False)
        for rueckruf in self._rueckrufe:
            rueckruf()


class Blasenhilfe:
    """
    Ein Hinweis als kleines Fenster neben dem Mauszeiger ("Tooltip").

    tkinter bringt so etwas nicht mit; idlelib.tooltip gehoert zur IDLE und
    fehlt in manchen Python-Installationen. Das Fenster erscheint nach
    einer kurzen Verzoegerung, bricht lange Texte um, bleibt auf dem
    Bildschirm und verschwindet beim Verlassen, Klicken oder Tippen.

    "status" ist optional ein Paar (setzen(text), zuruecksetzen()) - dann
    steht der Text zusaetzlich in der Statuszeile des Hauptfensters.
    """

    VERZOEGERUNG_MS = 500
    BREITE = 420            # Umbruchbreite bei 96 dpi, wird skaliert
    HINTERGRUND = "#ffffe1"

    def __init__(self, widget, text="", status=None, binden=True):
        self.widget = widget
        self.text = text
        self.status = status
        self.fenster = None
        self.plan = None
        if binden:
            widget.bind("<Enter>", lambda _e: self.zeige_spaeter(), add="+")
            for ereignis in ("<Leave>", "<ButtonPress>", "<KeyPress>"):
                widget.bind(ereignis, lambda _e: self.verstecke(), add="+")
            widget.bind("<Destroy>", lambda _e: self.verstecke(), add="+")

    def zeige_spaeter(self, text=None):
        if text is not None:
            self.text = text
        self.verstecke()
        if not self.text:
            return
        if self.status:
            self.status[0](self.text)
        self.plan = self.widget.after(self.VERZOEGERUNG_MS, self._zeige)

    def verstecke(self):
        if self.plan is not None:
            try:
                self.widget.after_cancel(self.plan)
            except Exception:  # noqa: BLE001 - Widget schon weg
                pass
            self.plan = None
        if self.fenster is not None:
            try:
                self.fenster.destroy()
            except Exception:  # noqa: BLE001
                pass
            self.fenster = None
            if self.status:
                self.status[1]()
        elif self.status and self.text:
            self.status[1]()

    def _zeige(self):
        import tkinter as tk
        self.plan = None
        try:
            if not self.widget.winfo_viewable():
                return
            faktor = self.widget.winfo_fpixels("1i") / 96.0
            fenster = tk.Toplevel(self.widget)
        except tk.TclError:
            return
        fenster.wm_overrideredirect(True)
        try:
            fenster.attributes("-topmost", True)
        except tk.TclError:
            pass
        tk.Label(fenster, text=self.text, justify="left", background=self.HINTERGRUND,
                 foreground="#000000", relief="solid", borderwidth=1,
                 wraplength=int(self.BREITE * faktor), padx=6, pady=4).pack()
        fenster.update_idletasks()
        breite, hoehe = fenster.winfo_reqwidth(), fenster.winfo_reqheight()
        x = self.widget.winfo_pointerx() + int(12 * faktor)
        y = self.widget.winfo_pointery() + int(20 * faktor)
        schirm_b, schirm_h = fenster.winfo_screenwidth(), fenster.winfo_screenheight()
        if x + breite > schirm_b - 4:
            x = max(4, schirm_b - breite - 4)
        if y + hoehe > schirm_h - 4:
            y = max(4, self.widget.winfo_pointery() - hoehe - int(8 * faktor))
        fenster.wm_geometry("+{0}+{1}".format(x, y))
        self.fenster = fenster


def hinweis(widget, text, status=None):
    """Haengt einen Hinweis an ein Bedienelement - siehe Blasenhilfe."""
    Blasenhilfe(widget, text, status)
    return widget


class UeberschriftHinweise:
    """
    Hinweise fuer die Spaltenueberschriften eines Treeview und, wo
    angegeben, fuer einzelne Zellen. Weder eine Ueberschrift noch eine
    Zelle ist ein eigenes Widget - was gemeint ist, sagt erst die
    Mausposition.

    "zellen" ordnet einer Spalte {Zellinhalt: Text} zu. Gebraucht fuer
    die Vergleichsspalten: das Zeichen allein erklaert sich nicht.
    """

    def __init__(self, tree, texte, status=None, zellen=None):
        self.tree = tree
        self.texte = texte
        self.zellen = zellen or {}
        self.aktuell = None
        self.blase = Blasenhilfe(tree, status=status, binden=False)
        tree.bind("<Motion>", self._bewegt, add="+")
        for ereignis in ("<Leave>", "<ButtonPress>"):
            tree.bind(ereignis, lambda _e: self._weg(), add="+")

    def _spalte(self, x, y, bereich="heading"):
        if self.tree.identify_region(x, y) != bereich:
            return None
        kennung = self.tree.identify_column(x)
        if kennung == "#0":
            return "#0"
        anzeige = self.tree.cget("displaycolumns")
        if not anzeige or anzeige in ("#all", ("#all",)):
            anzeige = self.tree.cget("columns")
        try:
            return anzeige[int(kennung[1:]) - 1]
        except (ValueError, IndexError):
            return None

    def _bewegt(self, ereignis):
        spalte = self._spalte(ereignis.x, ereignis.y)
        text = self.texte.get(spalte) if spalte else None
        stelle = ("kopf", spalte)
        if spalte is None and self.zellen:
            spalte = self._spalte(ereignis.x, ereignis.y, "cell")
            zeile = self.tree.identify_row(ereignis.y)
            if spalte in self.zellen and zeile:
                inhalt = str(self.tree.set(zeile, spalte)).strip()
                text = self.zellen[spalte].get(inhalt)
                stelle = ("zelle", spalte, zeile, inhalt)
        if stelle == self.aktuell:
            return
        self._weg()
        self.aktuell = stelle
        if text:
            self.blase.zeige_spaeter(text)

    def _weg(self):
        self.aktuell = None
        self.blase.verstecke()


class Gitternetz:
    """
    Duenne Linien zwischen den Zeilen und Spalten eines ttk.Treeview.

    ttk kennt keine Gitterlinien. Deshalb liegen 1 Punkt schmale Rahmen
    ueber der Tabelle, neu gesetzt, sobald sich etwas verschiebt: Groesse,
    Spaltenbreite, Rollen, neuer Inhalt. Gezeichnet wird gesammelt im
    naechsten Leerlauf, nicht bei jedem Ereignis einzeln.
    """

    FARBE = "#dcdcdc"

    def __init__(self, tree):
        self.tree = tree
        self.linien = []
        self.geplant = False
        for ereignis in ("<Configure>", "<B1-Motion>", "<ButtonRelease-1>", "<MouseWheel>",
                         "<KeyRelease>", "<<TreeviewSelect>>"):
            tree.bind(ereignis, self.planen, add="+")

    def planen(self, *_argumente):
        if not self.geplant:
            self.geplant = True
            self.tree.after_idle(self.zeichne)

    def _linie(self, nummer):
        import tkinter as tk
        while nummer >= len(self.linien):
            linie = tk.Frame(self.tree, background=self.FARBE, borderwidth=0,
                             highlightthickness=0)
            # Ein Klick genau auf die Linie geht an die Tabelle weiter,
            # samt Strg/Umschalt fuer die Mehrfachauswahl.
            for ereignis in ("<ButtonPress-1>", "<ButtonRelease-1>"):
                linie.bind(ereignis, lambda e, art=ereignis: self.tree.event_generate(
                    art, x=e.x_root - self.tree.winfo_rootx(),
                    y=e.y_root - self.tree.winfo_rooty(), state=e.state))
            self.linien.append(linie)
        return self.linien[nummer]

    def zeichne(self):
        self.geplant = False
        tree = self.tree
        sichtbar = []
        for iid in tree.get_children(""):
            kasten = tree.bbox(iid)
            if kasten:
                sichtbar.append(kasten)
        nummer = 0
        if sichtbar:
            oben = sichtbar[0][1]
            breite = tree.winfo_width()
            hoehe = tree.winfo_height() - oben
            x = 0
            spalten = ["#0"] if "tree" in str(tree.cget("show")) else []
            spalten += list(tree.cget("displaycolumns") if tree.cget("displaycolumns")
                            not in ("#all", ("#all",)) else tree.cget("columns"))
            for spalte in spalten[:-1]:
                x += int(tree.column(spalte, "width"))
                self._linie(nummer).place(x=x - 1, y=oben, width=1, height=hoehe)
                nummer += 1
            for _x, y, _b, h in sichtbar:
                self._linie(nummer).place(x=0, y=y + h - 1, width=breite, height=1)
                nummer += 1
        for linie in self.linien[nummer:]:
            linie.place_forget()


class BlockTabelle:
    """
    Die Bloecke einer Art ([[pre.registry]] ...) als Tabelle mit
    Hinzufuegen, Bearbeiten, Entfernen und Verschieben. Was eine Angabe
    ist und wie sie geprueft wird, steht in review.BLOECKE - hier ist nur
    die Oberflaeche.

    Jeder Block traegt review.HERKUNFT, seinen Platz in der Datei. Daran
    erkennt setze_bloecke(), was unveraendert stehen bleiben kann.
    """

    def __init__(self, eltern, name, eintraege, fenster):
        from tkinter import ttk
        self.name = name
        self.fenster = fenster
        self.definition = review_mod.block_def(name)
        self.original = [dict(e) for e in eintraege]
        self.eintraege = [dict(e, **{review_mod.HERKUNFT: i})
                          for i, e in enumerate(eintraege)]
        self.widget = ttk.LabelFrame(eltern, text=self.definition["titel"], padding=6)
        spalten = self.definition["spalten"]
        titel = {a["schluessel"]: a["beschriftung"] for a in self.definition["angaben"]}
        kasten = ttk.Frame(self.widget)
        kasten.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(kasten, columns=spalten, show="headings", height=5,
                                 selectmode="browse")
        for spalte in spalten:
            self.tree.heading(spalte, text=titel[spalte], anchor="w")
            self.tree.column(spalte, width=140 if spalte != spalten[-1] else 320,
                             anchor="w")
        leiste = ttk.Scrollbar(kasten, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=leiste.set)
        self.tree.pack(side="left", fill="both", expand=True)
        leiste.pack(side="right", fill="y")
        knoepfe = ttk.Frame(self.widget)
        knoepfe.pack(fill="x", pady=(4, 0))
        for text, befehl, erklaerung in (
                ("Hinzufügen …", self.hinzufuegen,
                 "Legt einen neuen Block an. Er wird in einem eigenen Fenster "
                 "ausgefüllt und beim Bestätigen sofort geprüft."),
                ("Bearbeiten …", self.bearbeiten,
                 "Öffnet den markierten Block zum Bearbeiten. Ein Doppelklick auf "
                 "die Zeile tut dasselbe."),
                ("Entfernen", self.entfernen,
                 "Entfernt den markierten Block. In product.toml geschrieben wird "
                 "erst mit „Übernehmen und weiter“."),
                ("Nach oben", lambda: self.verschieben(-1),
                 "Schiebt den markierten Block eine Zeile nach oben. Die Reihenfolge "
                 "ist die, in der das Paket die Blöcke abarbeitet."),
                ("Nach unten", lambda: self.verschieben(1),
                 "Schiebt den markierten Block eine Zeile nach unten. Die Reihenfolge "
                 "ist die, in der das Paket die Blöcke abarbeitet.")):
            hinweis(ttk.Button(knoepfe, text=text, command=befehl), erklaerung).pack(
                side="left", padx=(0, 4))
        self.tree.bind("<Double-1>", lambda _e: self.bearbeiten())
        self.fuelle()

    def fuelle(self, auswahl=None):
        self.tree.delete(*self.tree.get_children())
        for index, eintrag in enumerate(self.eintraege):
            self.tree.insert("", "end", iid=str(index),
                             values=review_mod.block_zeile(self.name, eintrag))
        if auswahl is not None and 0 <= auswahl < len(self.eintraege):
            self.tree.selection_set(str(auswahl))
            self.tree.see(str(auswahl))

    def gewaehlt(self):
        auswahl = self.tree.selection()
        return int(auswahl[0]) if auswahl else None

    def werte(self):
        return [dict(e) for e in self.eintraege]

    def geaendert(self):
        sauber = [{k: v for k, v in e.items() if k != review_mod.HERKUNFT}
                  for e in self.eintraege]
        return sauber != self.original

    def pruefe_mit(self, index, eintrag):
        """Die Meldung fuer die ganze Liste, wenn eintrag an index stuende."""
        liste = self.werte()
        if index is None:
            liste.append(eintrag)
        else:
            liste[index] = eintrag
        return review_mod.pruefe_block(self.name, liste)

    def hinzufuegen(self):
        eintrag = block_dialog(self.fenster, self.name, None,
                               lambda e: self.pruefe_mit(None, e))
        if eintrag is not None:
            self.eintraege.append(eintrag)
            self.fuelle(len(self.eintraege) - 1)

    def bearbeiten(self):
        index = self.gewaehlt()
        if index is None:
            return
        alt = self.eintraege[index]
        eintrag = block_dialog(self.fenster, self.name, alt,
                               lambda e: self.pruefe_mit(index, e))
        if eintrag is not None:
            if review_mod.HERKUNFT in alt:
                eintrag[review_mod.HERKUNFT] = alt[review_mod.HERKUNFT]
            self.eintraege[index] = eintrag
            self.fuelle(index)

    def entfernen(self):
        index = self.gewaehlt()
        if index is None:
            return
        del self.eintraege[index]
        self.fuelle(min(index, len(self.eintraege) - 1))

    def verschieben(self, richtung):
        index = self.gewaehlt()
        if index is None or not 0 <= index + richtung < len(self.eintraege):
            return
        liste = self.eintraege
        liste[index], liste[index + richtung] = liste[index + richtung], liste[index]
        self.fuelle(index + richtung)


def block_dialog(fenster, name, eintrag, pruefen):
    """
    Bearbeitet einen Block in einem eigenen Fenster. Rueckgabe: der
    Block oder None bei Abbruch. "pruefen(block)" liefert eine
    Klartextmeldung oder "" - bei einer Meldung bleibt das Fenster offen.
    """
    import tkinter as tk
    from tkinter import ttk

    definition = review_mod.block_def(name)
    texte = review_mod.block_texte(name, eintrag or {})
    dialog = tk.Toplevel(fenster)
    dialog.title(("Bearbeiten: " if eintrag else "Neu: ") + "[[" + name + "]]")
    rahmen = ttk.Frame(dialog, padding=12)
    rahmen.pack(fill="both", expand=True)
    rahmen.columnconfigure(1, weight=1)
    felder = {}
    for zeile, angabe in enumerate(definition["angaben"]):
        art = angabe["art"]
        oben = art in ("code", "zeilen", "wert")
        ttk.Label(rahmen, text=angabe["beschriftung"] + ":").grid(
            row=zeile * 2, column=0, sticky="nw" if oben else "w", padx=(0, 10), pady=(6, 0))
        wert = texte.get(angabe["schluessel"], "")
        if art in ("code", "zeilen", "wert"):
            variable = ZeilenFeld(rahmen, wert, hoehe=angabe.get("hoehe", 3 if art == "zeilen" else 2))
            widget = variable.widget
            if art == "code" and angabe.get("zeilenende"):
                widget.configure(font="TkFixedFont", width=80)
        elif art in ("auswahl", "ja_nein"):
            variable = tk.StringVar(value=wert)
            werte = angabe["werte"] if art == "auswahl" else review_mod.JA_NEIN_LEER
            widget = ttk.Combobox(rahmen, textvariable=variable, values=list(werte),
                                  state="readonly", width=20)
        else:
            variable = tk.StringVar(value=wert)
            widget = ttk.Entry(rahmen, textvariable=variable, width=60)
        widget.grid(row=zeile * 2, column=1, sticky="ew" if art not in ("auswahl", "ja_nein")
                    else "w", pady=(6, 0))
        if angabe.get("hinweis"):
            ttk.Label(rahmen, text=angabe["hinweis"], foreground="#555").grid(
                row=zeile * 2 + 1, column=1, sticky="w")
        felder[angabe["schluessel"]] = variable

    meldung = tk.StringVar()
    ttk.Label(rahmen, textvariable=meldung, foreground="#b00000", wraplength=700,
              justify="left").grid(row=98, column=0, columnspan=2, sticky="w", pady=(10, 0))
    ergebnis = {"wert": None}

    def ok():
        neu = review_mod.block_aus_texten(
            name, {k: v.get() for k, v in felder.items()},
            {k: v for k, v in (eintrag or {}).items() if k != review_mod.HERKUNFT})
        fehler = pruefen(neu)
        if fehler:
            meldung.set(fehler)
            return
        ergebnis["wert"] = neu
        dialog.destroy()

    knoepfe = ttk.Frame(rahmen)
    knoepfe.grid(row=99, column=0, columnspan=2, sticky="e", pady=(10, 0))
    hinweis(ttk.Button(knoepfe, text="OK", command=ok),
            "Prüft den Block mit denselben Regeln wie beim Bauen und übernimmt ihn "
            "in die Tabelle. Bei einem Fehler bleibt das Fenster offen und nennt "
            "den Grund.").pack(side="left", padx=(0, 6))
    hinweis(ttk.Button(knoepfe, text="Abbrechen", command=dialog.destroy),
            "Schließt das Fenster, ohne den Block zu ändern.").pack(side="left")
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
    dialog.lift()
    dialog.focus_force()
    dialog.grab_set()
    dialog.wait_window()
    # Das Bestaetigungsfenster ist selbst modal - den Griff zurueckgeben.
    try:
        fenster.grab_set()
    except tk.TclError:
        pass
    return ergebnis["wert"]


class FeatureAuswahl:
    """
    Die Features aus probe.json als Mehrfachauswahl, ebenfalls mit der
    Schnittstelle einer StringVar - get() liefert "A, B" wie ein
    Listenfeld.

    Eine Liste mit Suchfeld und keine Haekchen: LibreOffice bringt 1680
    Features mit. Die Auswahl lebt deshalb unabhaengig davon, was die
    Liste gerade zeigt; sonst verloere jedes Filtern die Auswahl der
    ausgeblendeten Eintraege.

    Ein eingetragenes Feature, das die Datei nicht mehr kennt, bleibt
    ausgewaehlt und steht rot da. Stillschweigend verschwinden darf es
    nicht - abwaehlen ist eine Entscheidung.
    """

    def __init__(self, eltern, namen, titel, vorwahl):
        import tkinter as tk
        from tkinter import ttk
        self._rueckrufe = []
        self._titel = titel or {}
        self._unbekannt = [n for n in vorwahl if n not in namen]
        self._namen = list(namen) + self._unbekannt
        # Das Eingetragene in seiner Reihenfolge. Sortiert nach der
        # Datei saehe jedes Oeffnen nach einer Aenderung aus.
        self._gewaehlt = list(vorwahl)
        self._sichtbar = []

        self.widget = ttk.Frame(eltern)
        kopf = ttk.Frame(self.widget)
        kopf.pack(fill="x")
        ttk.Label(kopf, text="Suchen:").pack(side="left")
        self._suche = tk.StringVar()
        ttk.Entry(kopf, textvariable=self._suche, width=24).pack(
            side="left", padx=(4, 8))
        ttk.Button(kopf, text="Auswahl leeren",
                   command=self._leeren).pack(side="left")
        self._zaehler = ttk.Label(kopf, foreground="#555")
        self._zaehler.pack(side="left", padx=(10, 0))

        kasten = ttk.Frame(self.widget)
        kasten.pack(fill="both", expand=True, pady=(4, 0))
        self._liste = tk.Listbox(kasten, selectmode="multiple", height=4,
                                 exportselection=False, activestyle="none")
        leiste = ttk.Scrollbar(kasten, orient="vertical",
                               command=self._liste.yview)
        self._liste.configure(yscrollcommand=leiste.set)
        self._liste.pack(side="left", fill="both", expand=True)
        leiste.pack(side="right", fill="y")

        self._liste.bind("<<ListboxSelect>>", self._auswahl_geaendert)
        self._suche.trace_add("write", lambda *_a: self._fuelle())
        self._fuelle()

    def get(self):
        return ", ".join(self._gewaehlt)

    def beobachte(self, rueckruf):
        self._rueckrufe.append(rueckruf)

    def _anzeige(self, name):
        titel = self._titel.get(name, "")
        text = name if not titel or titel == name else name + "  –  " + titel
        if name in self._unbekannt:
            text += "   (nicht in dieser Datei)"
        return text

    def _fuelle(self):
        muster = self._suche.get().strip().lower()
        self._sichtbar = [n for n in self._namen
                          if not muster or muster in self._anzeige(n).lower()]
        self._liste.delete(0, "end")
        for index, name in enumerate(self._sichtbar):
            self._liste.insert("end", self._anzeige(name))
            if name in self._unbekannt:
                self._liste.itemconfigure(index, foreground="#b00000")
            if name in self._gewaehlt:
                self._liste.selection_set(index)
        self._zaehle()

    def _auswahl_geaendert(self, _ereignis=None):
        markiert = set(self._liste.curselection())
        for index, name in enumerate(self._sichtbar):
            if index in markiert and name not in self._gewaehlt:
                self._gewaehlt.append(name)
            elif index not in markiert and name in self._gewaehlt:
                self._gewaehlt.remove(name)
        self._melde()

    def _leeren(self):
        self._gewaehlt = []
        self._liste.selection_clear(0, "end")
        self._melde()

    def _melde(self):
        self._zaehle()
        for rueckruf in self._rueckrufe:
            rueckruf()

    def _zaehle(self):
        anzahl = len(self._gewaehlt)
        text = "{0} von {1} ausgewählt".format(anzahl, len(self._namen))
        if not anzahl:
            text += " – der Installer nimmt seinen Standardumfang"
        self._zaehler.configure(text=text)


class SetupTypAuswahl:
    """
    Der Setup-Typ eines Inno-Setups als Auswahlliste, mit der
    Schnittstelle einer StringVar. Angezeigt wird "name – Titel", get()
    liefert nur den Namen - oder AUFGABEN_VORGABE.
    """

    TRENNER = "  –  "

    def __init__(self, eltern, typen, vorwahl):
        import tkinter as tk
        from tkinter import ttk
        self._rueckrufe = []
        self._namen = [t["name"] for t in typen]
        werte = [review_mod.AUFGABEN_VORGABE] + [
            t["name"] + (self.TRENNER + t["title"] if t.get("title")
                         and t["title"] != t["name"] else "")
            for t in typen]
        self._var = tk.StringVar()
        self.widget = ttk.Combobox(eltern, textvariable=self._var, values=werte,
                                   state="readonly")
        name = review_mod.aus_text("setuptyp", vorwahl)
        if name and name not in self._namen:
            werte.append(name + self.TRENNER + "(nicht in dieser Datei)")
            self.widget.configure(values=werte)
        self._var.set(next((w for w in werte if name and w.split(self.TRENNER)[0] == name),
                           review_mod.AUFGABEN_VORGABE))
        self._var.trace_add("write", lambda *_a: self._melde())

    def get(self):
        text = self._var.get()
        if text == review_mod.AUFGABEN_VORGABE:
            return text
        return text.split(self.TRENNER)[0]

    def set(self, wert):
        self._var.set(wert)

    def beobachte(self, rueckruf):
        self._rueckrufe.append(rueckruf)

    def _melde(self):
        for rueckruf in self._rueckrufe:
            rueckruf()


class InnoAuswahl:
    """
    Komponenten oder Aufgaben eines Inno-Setups als Haekchen, mit der
    Schnittstelle einer StringVar wie FeatureAuswahl.

    Haekchen statt Liste mit Suche: ein Inno-Setup hat eine Handvoll
    Eintraege, und die Einschraenkungen
    - fest, nicht unter Windows 11, gehoert zu einer Komponente - lassen
    sich an einem Haekchen zeigen.

    Daneben der Schalter "Wie der Setup-Typ" bzw. "Vorgabe des
    Installers". Er ist der Unterschied zwischen "nichts eingetragen" und
    "ausdruecklich diese Auswahl":
      Komponenten  an -> get() == ""; die Haekchen zeigen, was der im Feld
                        Setup-Typ gewaehlte Typ installiert
      Aufgaben     an -> get() == AUFGABEN_VORGABE; aus und nichts
                        angehakt -> "" = ausdruecklich keine
    Beim Ausschalten wird mit dem vorbelegt, was der Installer selbst
    anhaken wuerde - wer nur ein Haekchen aendern will, soll nicht erst
    alle anderen nachbauen muessen.
    """

    # Sechs Zeilen, mehr rollt. Das Fenster richtet sich nach seinem
    # Inhalt und laesst sich maximieren - siehe zeige_review().
    SICHTBARE_ZEILEN = 6

    def __init__(self, eltern, eintraege, vorwahl_text, aufgaben=False, typen=()):
        import tkinter as tk
        from tkinter import ttk
        self._tk = tk
        self._rueckrufe = []
        self._aufgaben = aufgaben
        self._eintraege = list(eintraege)
        self._typen = list(typen)
        self._komponenten_quelle = None

        if aufgaben:
            gewaehlt = review_mod.aus_text("aufgaben", vorwahl_text)
            vorgabe = gewaehlt is None
        else:
            gewaehlt = review_mod.aus_text("features", vorwahl_text)
            vorgabe = not gewaehlt
        gewaehlt = gewaehlt or []
        bekannt = {e["name"].lower() for e in self._eintraege}
        for name in gewaehlt:
            if name.lower() not in bekannt:
                self._eintraege.append({"name": name, "title": "", "unbekannt": True})

        # Schalter und Typauswahl rechts NEBEN der Liste, nicht darueber:
        # zwei Kopfzeilen hoben die Karte Installeraufruf ueber die
        # Fensterhoehe, und das Fenster ist so hoch wie seine hoechste Karte.
        self.widget = ttk.Frame(eltern)
        seite = ttk.Frame(self.widget)
        seite.pack(side="right", fill="y", padx=(10, 0))
        self._vorgabe = tk.BooleanVar(value=vorgabe)
        ttk.Checkbutton(seite, text=("Vorgabe des Installers" if aufgaben
                                     else "Wie der Setup-Typ"),
                        variable=self._vorgabe,
                        command=self._vorgabe_umgeschaltet).pack(anchor="w")
        self._typ_quelle = None

        hintergrund = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
        kasten = ttk.Frame(self.widget)
        kasten.pack(side="left", fill="both", expand=True)
        # Die Hoehe wird unten an den tatsaechlichen Zeilen gemessen. Eine
        # feste Pixelzahl je Zeile stimmte nur bei 100 % Skalierung; bei
        # 150 % waren von drei Zeilen noch anderthalb zu sehen.
        self._leinwand = tk.Canvas(kasten, height=1, highlightthickness=0,
                                   background=hintergrund)
        leiste = ttk.Scrollbar(kasten, orient="vertical", command=self._leinwand.yview)
        self._leinwand.configure(yscrollcommand=leiste.set)
        self._leinwand.pack(side="left", fill="both", expand=True)
        if self._zeilenzahl() > self.SICHTBARE_ZEILEN:
            leiste.pack(side="right", fill="y")
        innen = tk.Frame(self._leinwand, background=hintergrund)
        self._leinwand.create_window((0, 0), window=innen, anchor="nw")
        innen.bind("<Configure>", lambda _e: self._leinwand.configure(
            scrollregion=self._leinwand.bbox("all")))

        self._haken = {}
        self._knoepfe = {}
        gruppe = None
        klein = ("TkDefaultFont", 8)
        for eintrag in self._eintraege:
            if self._mit_gruppen() and eintrag.get("group", "") != gruppe \
                    and eintrag.get("group"):
                gruppe = eintrag["group"]
                tk.Label(innen, text=gruppe, background=hintergrund, foreground="#555",
                         font=klein).pack(anchor="w", pady=(2, 0))
            name = eintrag["name"]
            var = tk.BooleanVar(value=name.lower() in {g.lower() for g in gewaehlt}
                                or bool(eintrag.get("fixed")))
            knopf = tk.Checkbutton(innen, variable=var, anchor="w",
                                   background=hintergrund, activebackground=hintergrund,
                                   command=self._melde)
            knopf.pack(anchor="w", padx=(4 + 16 * int(eintrag.get("depth", 0) or 0), 0))
            self._haken[name] = var
            self._knoepfe[name] = knopf
        self._beschrifte()
        self._sperre()

        # Hoehe und Breite aus den gezeichneten Zeilen. Das Mausrad an
        # jedem Element einzeln: ein <Enter>/<Leave> am Rahmen schaltete
        # es ab, sobald der Zeiger auf ein Haekchen kam.
        innen.update_idletasks()
        zeilen = innen.pack_slaves()
        sichtbar = zeilen[:self.SICHTBARE_ZEILEN]
        hoehe = sum(z.winfo_reqheight() + 2 for z in sichtbar) if sichtbar else 20
        self._leinwand.configure(height=hoehe, width=innen.winfo_reqwidth())
        for widget in [self._leinwand, innen] + zeilen:
            widget.bind("<MouseWheel>", self._rad)

    def _mit_gruppen(self):
        """Gruppenueberschriften nur, wenn es mehr als eine Gruppe gibt -
        eine einzige ("Zusaetzliche Symbole") kostet nur eine Zeile."""
        return self._aufgaben and len(
            {e.get("group") for e in self._eintraege if e.get("group")}) > 1

    def _zeilenzahl(self):
        gruppen = {e.get("group") for e in self._eintraege if e.get("group")} \
            if self._mit_gruppen() else set()
        return len(self._eintraege) + len(gruppen)

    def _rad(self, ereignis):
        if self._zeilenzahl() > self.SICHTBARE_ZEILEN:
            self._leinwand.yview_scroll(int(-ereignis.delta / 120), "units")
        return "break"

    def verbinde_komponenten(self, quelle):
        """Aufgaben: zeigen, wenn ihre Komponente abgewaehlt ist."""
        self._komponenten_quelle = quelle
        quelle.beobachte(self._beschrifte)
        self._beschrifte()

    def _beschrifte(self):
        komponenten = None
        if self._komponenten_quelle is not None:
            text = self._komponenten_quelle.get()
            komponenten = {n.strip().lower() for n in text.split(",") if n.strip()} \
                if text.strip() else None
        for eintrag in self._eintraege:
            name = eintrag["name"]
            titel = eintrag.get("title", "")
            text = name if not titel or titel == name else name + "  –  " + titel
            farbe = "#000000"
            if eintrag.get("unbekannt"):
                text += "   (nicht in dieser Datei)"
                farbe = "#b00000"
            elif eintrag.get("fixed"):
                text += "   (fest)"
            if not eintrag.get("unbekannt") and not eintrag.get("applies_win11", True):
                text += "   (nicht unter Windows 11)"
                farbe = "#888888"
            noetig = review_mod.inno_komponenten_im_ausdruck(eintrag.get("components", ""))
            if noetig and komponenten is not None and not any(
                    n.lower() in komponenten for n in noetig):
                text += "   ⚠ braucht " + " / ".join(noetig)
                farbe = "#b06000"
            self._knoepfe[name].configure(text=text, foreground=farbe)

    def _sperre(self):
        vorgabe = self._vorgabe.get()
        for eintrag in self._eintraege:
            gesperrt = vorgabe or bool(eintrag.get("fixed"))
            self._knoepfe[eintrag["name"]].configure(
                state="disabled" if gesperrt else "normal")

    def _vorbelegung(self):
        if self._aufgaben:
            return {e["name"] for e in self._eintraege
                    if not e.get("unchecked") and e.get("applies_win11", True)
                    and not e.get("unbekannt")}
        return set(self._aktueller_typ().get("components", []))

    def _aktueller_typ(self):
        """Der im Feld Setup-Typ gewaehlte Typ; bei der Vorgabe der erste -
        so macht es auch Inno."""
        name = self._typ_quelle.get() if self._typ_quelle is not None else ""
        for typ in self._typen:
            if typ["name"] == name:
                return typ
        return self._typen[0] if self._typen else {"components": []}

    def verbinde_typ(self, quelle):
        """Komponenten: bei 'Wie der Setup-Typ' zeigen, was der Typ installiert."""
        self._typ_quelle = quelle
        quelle.beobachte(self._typ_geaendert)
        self._typ_geaendert()

    def _typ_geaendert(self):
        if self._vorgabe.get():
            enthalten = {n.lower() for n in self._aktueller_typ().get("components", [])}
            for eintrag in self._eintraege:
                self._haken[eintrag["name"]].set(
                    eintrag["name"].lower() in enthalten or bool(eintrag.get("fixed")))

    def _vorgabe_umgeschaltet(self):
        if not self._vorgabe.get():
            vorbelegt = self._vorbelegung()
            for eintrag in self._eintraege:
                self._haken[eintrag["name"]].set(
                    eintrag["name"] in vorbelegt or bool(eintrag.get("fixed")))
        elif not self._aufgaben:
            self._typ_geaendert()
        self._sperre()
        self._melde()

    def get(self):
        if self._vorgabe.get():
            return review_mod.AUFGABEN_VORGABE if self._aufgaben else ""
        return ", ".join(e["name"] for e in self._eintraege
                         if self._haken[e["name"]].get())

    def beobachte(self, rueckruf):
        self._rueckrufe.append(rueckruf)

    def _melde(self):
        for rueckruf in self._rueckrufe:
            rueckruf()


def bild_verkleinern(tk, foto, faktor):
    """
    Verkleinert ein PhotoImage exakt auf das Verhaeltnis "faktor".

    In ZWEI Schritten, und das ist keine Umstaendlichkeit: Tk wendet in
    einem einzigen copy-Aufruf zuerst das Unterabtasten an. Aus einem
    512er Bild wuerden damit erst 32 Punkte und daraus wieder 160 - ein
    Ergebnis, das nur noch aus Kloetzen besteht. Gemessen an einem
    Streifenmuster kam dabei eine einfarbige Flaeche heraus.

    Erst zoomen, dann unterabtasten, liefert die uebliche
    Punktabtastung: das Muster bleibt erhalten, wenn auch ohne
    Glaettung. Mehr ist ohne Fremdbibliothek nicht zu haben, und fuer
    ein flaechiges Symbol reicht es.
    """
    mittel = tk.PhotoImage()
    mittel.tk.call(mittel, "copy", foto,
                   "-zoom", faktor.numerator, faktor.numerator)
    klein = tk.PhotoImage()
    klein.tk.call(klein, "copy", mittel,
                  "-subsample", faktor.denominator, faktor.denominator)
    return klein


def bild_fuer_produkt(tk, pfad):
    """
    Laedt das Bild und bringt es auf die Groesse, die opsi verlangt.

    Rueckgabe: (foto, meldung). foto ist None, wenn sich nichts anzeigen
    laesst - dann sagt die Meldung, warum. Die Meldung ist auch bei
    Erfolg gefuellt: sie nennt die Masse und, falls verkleinert wurde,
    dass verkleinert wurde.
    """
    ziel = review_mod.icon_kante()
    breite, hoehe = review_mod.bildmasse(pfad)
    masse = "{0}x{1}".format(breite, hoehe) if breite else ""

    if not pfad.lower().endswith(".png"):
        # Tk laedt nur PNG (und GIF/PPM). BMP und JPG bleiben erlaubt,
        # wandern aber unveraendert ins Produkt.
        teile = [t for t in (masse, "Vorschau nur fuer PNG.") if t]
        if breite and (breite, hoehe) != (ziel, ziel):
            teile.append("opsi verlangt {0}x{0}.".format(ziel))
        return None, "  ".join(teile)

    try:
        foto = tk.PhotoImage(file=pfad)
    except tk.TclError as fehler:
        return None, "Das Bild laesst sich nicht anzeigen: " + str(fehler)

    breite, hoehe = foto.width(), foto.height()
    if (breite, hoehe) == (ziel, ziel):
        return foto, "{0}x{0} - genau richtig.".format(ziel)

    if breite != hoehe:
        return foto, ("{0}x{1} und nicht quadratisch. opsi verlangt {2}x{2}; "
                      "was zu tun ist, entscheidest besser du - das Bild "
                      "wandert unveraendert ins Produkt."
                      .format(breite, hoehe, ziel))

    faktor = review_mod.skalierungsfaktor(breite)
    if faktor is None:
        if breite < ziel:
            return foto, ("{0}x{0} - kleiner als die von opsi verlangten "
                          "{1}x{1}. Es wandert unveraendert ins Produkt."
                          .format(breite, ziel))
        return foto, ("{0}x{0} - laesst sich nicht sauber auf {1}x{1} "
                      "bringen. Bitte vorher anpassen; unveraendert wuerde "
                      "es am Client nicht passen.".format(breite, ziel))

    klein = bild_verkleinern(tk, foto, faktor)
    return klein, ("{0}x{0} - wird beim Uebernehmen auf {1}x{1} verkleinert. "
                   "Punktabtastung, keine Glaettung: bei feinen Details "
                   "sieht ein Bildbearbeitungsprogramm besser aus."
                   .format(breite, ziel))
# =====================================================================
# Was ein Dialog vom Hauptfenster braucht
# =====================================================================

class Umgebung:
    """
    Der schmale Draht vom Hauptfenster zu einem Dialog.

    Die grossen Dialoge lagen frueher als verschachtelte Funktionen in
    run_gui() und griffen sich aus dessen Umgebung, was sie brauchten.
    Beim Herausloesen zeigte sich, wie wenig das ist: das Elternfenster,
    das Protokoll, das Sperren der Knoepfe, die Nachrichtenschlange und
    eine Handvoll Rueckrufe.

    Ein Traegerobjekt statt neun Einzelparameter - und die Dialoge
    muessen opsi_panel nicht importieren. Damit bleibt die Richtung
    eindeutig: das Fenster kennt seine Dialoge, kein Dialog kennt das
    Fenster.

    root                Elternfenster fuer Toplevel und Meldungen
    emit(zeile)         eine Zeile ins Protokoll
    busy(flag, text)    Knoepfe sperren oder freigeben
    messages            Queue zum Hauptthread; Arbeitsthreads fassen
                        kein Widget an
    mit_hinweis(w, t)   Widget mit Blasenhilfe versehen, gibt w zurueck
    refresh_tree()      Produktliste neu einlesen
    selected_products() die ausgewaehlten Produkt-IDs
    review_anfrage(p)   Bestaetigungsfenster zeigen, blockiert bis zum
                        Schliessen
    loesch_anfrage(b)   dasselbe fuer das Loeschfenster
    """

    def __init__(self, root, emit, busy, messages, mit_hinweis,
                 refresh_tree, selected_products, review_anfrage,
                 loesch_anfrage):
        self.root = root
        self.emit = emit
        self.busy = busy
        self.messages = messages
        self.mit_hinweis = mit_hinweis
        self.refresh_tree = refresh_tree
        self.selected_products = selected_products
        self.review_anfrage = review_anfrage
        self.loesch_anfrage = loesch_anfrage
