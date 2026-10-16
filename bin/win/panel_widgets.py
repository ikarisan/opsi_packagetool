#!/usr/bin/env python3
"""
panel_widgets.py - Bausteine fuer die Oberflaeche.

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
import queue
import sys
import threading
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review as review_mod      # noqa: E402
import logfile                   # noqa: E402


def on_change(variable, callback):
    """Ruft callback() bei jeder Aenderung - an einer StringVar wie an
    den Feldern unten, die nur so tun, als waeren sie eine."""
    if hasattr(variable, "watch"):
        variable.watch(callback)
    else:
        variable.trace_add("write", lambda *_a: callback())


class LinesField:
    """
    Ein mehrzeiliges Eingabefeld mit der Schnittstelle einer StringVar:
    get(), set() und watch(). Das Bestaetigungsfenster behandelt
    damit alle Felder gleich, egal welches Bedienelement dahintersteht.

    Fuer msiProperties: ein Eintrag je Zeile. Als Komma-Liste wie bei den
    Prozessen zerfiele INSTALLDIR="C:\\A,B" in zwei Teile.
    """

    def __init__(self, parent, value, height=2, wrap=False):
        import tkinter as tk
        self._callbacks = []
        # Zwei Zeilen reichen fuer den Alltag (ALLUSERS, REBOOT); mehr
        # rollt. Hoeher hiesse: das ganze Fenster waechst mit.
        self.widget = tk.Text(parent, height=height, width=40,
                              wrap="word" if wrap else "none",
                              undo=True, font="TkDefaultFont")
        self.set(value)
        self.widget.bind("<<Modified>>", self._changed)

    def get(self):
        return self.widget.get("1.0", "end-1c")

    def set(self, value):
        self.widget.delete("1.0", "end")
        self.widget.insert("1.0", value or "")
        self.widget.edit_modified(False)

    def watch(self, callback):
        self._callbacks.append(callback)

    def _changed(self, _event=None):
        # <<Modified>> kommt nur, wenn der Merker umschlaegt. Ohne das
        # Zuruecksetzen gaebe es genau ein Ereignis und danach keines mehr.
        if not self.widget.edit_modified():
            return
        self.widget.edit_modified(False)
        for callback in self._callbacks:
            callback()


class Tooltip:
    """
    Ein Hinweis als kleines Fenster neben dem Mauszeiger ("Tooltip").

    tkinter bringt so etwas nicht mit; idlelib.tooltip gehoert zur IDLE und
    fehlt in manchen Python-Installationen. Das Fenster erscheint nach
    einer kurzen Verzoegerung, bricht lange Texte um, bleibt auf dem
    Bildschirm und verschwindet beim Verlassen, Klicken oder Tippen.

    "status" ist optional ein Paar (set_value(text), zuruecksetzen()) - dann
    steht der Text zusaetzlich in der Statuszeile des Hauptfensters.
    """

    DELAY_MS = 500
    WIDTH = 420            # Umbruchbreite bei 96 dpi, wird skaliert
    BACKGROUND = "#ffffe1"

    def __init__(self, widget, text="", status=None, bind=True):
        self.widget = widget
        self.text = text
        self.status = status
        self.window = None
        self.plan = None
        if bind:
            widget.bind("<Enter>", lambda _e: self.show_later(), add="+")
            for event in ("<Leave>", "<ButtonPress>", "<KeyPress>"):
                widget.bind(event, lambda _e: self.hide(), add="+")
            widget.bind("<Destroy>", lambda _e: self.hide(), add="+")

    def show_later(self, text=None):
        if text is not None:
            self.text = text
        self.hide()
        if not self.text:
            return
        if self.status:
            self.status[0](self.text)
        self.plan = self.widget.after(self.DELAY_MS, self._show)

    def hide(self):
        if self.plan is not None:
            try:
                self.widget.after_cancel(self.plan)
            except Exception:  # noqa: BLE001 - Widget schon weg
                pass
            self.plan = None
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:  # noqa: BLE001
                pass
            self.window = None
            if self.status:
                self.status[1]()
        elif self.status and self.text:
            self.status[1]()

    def _show(self):
        import tkinter as tk
        self.plan = None
        try:
            if not self.widget.winfo_viewable():
                return
            factor = self.widget.winfo_fpixels("1i") / 96.0
            window = tk.Toplevel(self.widget)
        except tk.TclError:
            return
        window.wm_overrideredirect(True)
        try:
            window.attributes("-topmost", True)
        except tk.TclError:
            pass
        tk.Label(window, text=self.text, justify="left", background=self.BACKGROUND,
                 foreground="#000000", relief="solid", borderwidth=1,
                 wraplength=int(self.WIDTH * factor), padx=6, pady=4).pack()
        window.update_idletasks()
        width, height = window.winfo_reqwidth(), window.winfo_reqheight()
        x = self.widget.winfo_pointerx() + int(12 * factor)
        y = self.widget.winfo_pointery() + int(20 * factor)
        screen_b, screen_h = window.winfo_screenwidth(), window.winfo_screenheight()
        if x + width > screen_b - 4:
            x = max(4, screen_b - width - 4)
        if y + height > screen_h - 4:
            y = max(4, self.widget.winfo_pointery() - height - int(8 * factor))
        window.wm_geometry("+{0}+{1}".format(x, y))
        self.window = window


def note(widget, text, status=None):
    """Haengt einen Hinweis an ein Bedienelement - siehe Blasenhilfe."""
    Tooltip(widget, text, status)
    return widget


class HeadingNotes:
    """
    Hinweise fuer die Spaltenueberschriften eines Treeview und, wo
    angegeben, fuer einzelne Zellen. Weder eine Ueberschrift noch eine
    Zelle ist ein eigenes Widget - was gemeint ist, sagt erst die
    Mausposition.

    "zellen" ordnet einer Spalte {Zellinhalt: Text} zu. Gebraucht fuer
    die Vergleichsspalten: das Zeichen allein erklaert sich nicht. Statt
    der Tabelle geht auch ein Rueckruf (zeile, zellinhalt) -> Text, wenn
    derselbe Inhalt je Zeile Verschiedenes bedeutet.
    """

    def __init__(self, tree, texts, status=None, cells=None):
        self.tree = tree
        self.texts = texts
        self.cells = cells or {}
        self.current = None
        self.tooltip = Tooltip(tree, status=status, bind=False)
        tree.bind("<Motion>", self._moved, add="+")
        for event in ("<Leave>", "<ButtonPress>"):
            tree.bind(event, lambda _e: self._route(), add="+")

    def _column(self, x, y, area="heading"):
        if self.tree.identify_region(x, y) != area:
            return None
        tag = self.tree.identify_column(x)
        if tag == "#0":
            return "#0"
        display = self.tree.cget("displaycolumns")
        if not display or display in ("#all", ("#all",)):
            display = self.tree.cget("columns")
        try:
            return display[int(tag[1:]) - 1]
        except (ValueError, IndexError):
            return None

    def _moved(self, event):
        column = self._column(event.x, event.y)
        text = self.texts.get(column) if column else None
        position = ("kopf", column)
        if column is None and self.cells:
            column = self._column(event.x, event.y, "cell")
            line = self.tree.identify_row(event.y)
            if column in self.cells and line:
                content = str(self.tree.set(line, column)).strip()
                texts = self.cells[column]
                # Ein Rueckruf statt einer Tabelle, wo der Text je Zeile
                # verschieden ist - die Spalte URL nennt etwa die
                # Versionsnummer, die in genau dieser Adresse steckt.
                text = texts(line, content) if callable(texts) else texts.get(content)
                position = ("zelle", column, line, content)
        if position == self.current:
            return
        self._route()
        self.current = position
        if text:
            self.tooltip.show_later(text)

    def _route(self):
        self.current = None
        self.tooltip.hide()


class Grid:
    """
    Duenne Linien zwischen den Zeilen und Spalten eines ttk.Treeview.

    ttk kennt keine Gitterlinien. Deshalb liegen 1 Punkt schmale Rahmen
    ueber der Tabelle, neu gesetzt, sobald sich etwas verschiebt: Groesse,
    Spaltenbreite, Rollen, neuer Inhalt. Gezeichnet wird gesammelt im
    naechsten Leerlauf, nicht bei jedem Ereignis einzeln.
    """

    COLOR = "#dcdcdc"

    def __init__(self, tree):
        self.tree = tree
        self.strokes = []
        self.planned = False
        for event in ("<Configure>", "<B1-Motion>", "<ButtonRelease-1>", "<MouseWheel>",
                         "<KeyRelease>", "<<TreeviewSelect>>"):
            tree.bind(event, self.plan, add="+")

    def plan(self, *_arguments):
        if not self.planned:
            self.planned = True
            self.tree.after_idle(self.draw)

    def _stroke(self, number):
        import tkinter as tk
        while number >= len(self.strokes):
            stroke = tk.Frame(self.tree, background=self.COLOR, borderwidth=0,
                             highlightthickness=0)
            # Ein Klick genau auf die Linie geht an die Tabelle weiter,
            # samt Strg/Umschalt fuer die Mehrfachauswahl.
            for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
                stroke.bind(event, lambda e, kind=event: self.tree.event_generate(
                    kind, x=e.x_root - self.tree.winfo_rootx(),
                    y=e.y_root - self.tree.winfo_rooty(), state=e.state))
            self.strokes.append(stroke)
        return self.strokes[number]

    def draw(self):
        self.planned = False
        tree = self.tree
        visible = []
        for iid in tree.get_children(""):
            box = tree.bbox(iid)
            if box:
                visible.append(box)
        number = 0
        if visible:
            top = visible[0][1]
            width = tree.winfo_width()
            height = tree.winfo_height() - top
            x = 0
            columns = ["#0"] if "tree" in str(tree.cget("show")) else []
            columns += list(tree.cget("displaycolumns") if tree.cget("displaycolumns")
                            not in ("#all", ("#all",)) else tree.cget("columns"))
            for column in columns[:-1]:
                x += int(tree.column(column, "width"))
                self._stroke(number).place(x=x - 1, y=top, width=1, height=height)
                number += 1
            for _x, y, _b, h in visible:
                self._stroke(number).place(x=0, y=y + h - 1, width=width, height=1)
                number += 1
        for stroke in self.strokes[number:]:
            stroke.place_forget()


class BlockTable:
    """
    Die Bloecke einer Art ([[pre.registry]] ...) als Tabelle mit
    Hinzufuegen, Bearbeiten, Entfernen und Verschieben. Was eine Angabe
    ist und wie sie geprueft wird, steht in review.BLOECKE - hier ist nur
    die Oberflaeche.

    Jeder Block traegt review.HERKUNFT, seinen Platz in der Datei. Daran
    erkennt set_blocks(), was unveraendert stehen bleiben kann.
    """

    def __init__(self, parent, name, entries, window):
        from tkinter import ttk
        self.name = name
        self.window = window
        self.definition = review_mod.block_def(name)
        self.original = [dict(e) for e in entries]
        self.entries = [dict(e, **{review_mod.ORIGIN: i})
                          for i, e in enumerate(entries)]
        self.widget = ttk.LabelFrame(parent, text=self.definition["title"], padding=6)
        columns = self.definition["columns"]
        title = {a["key"]: a["label"] for a in self.definition["specs"]}
        box = ttk.Frame(self.widget)
        box.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(box, columns=columns, show="headings", height=5,
                                 selectmode="browse")
        for column in columns:
            self.tree.heading(column, text=title[column], anchor="w")
            self.tree.column(column, width=140 if column != columns[-1] else 320,
                             anchor="w")
        bar = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        buttons = ttk.Frame(self.widget)
        buttons.pack(fill="x", pady=(4, 0))
        for text, command, explanation in (
                ("Hinzufügen …", self.add,
                 "Legt einen neuen Block an. Er wird in einem eigenen Fenster "
                 "ausgefüllt und beim Bestätigen sofort geprüft."),
                ("Bearbeiten …", self.edit,
                 "Öffnet den markierten Block zum Bearbeiten. Ein Doppelklick auf "
                 "die Zeile tut dasselbe."),
                ("Entfernen", self.remove,
                 "Entfernt den markierten Block. In product.toml geschrieben wird "
                 "erst mit „Übernehmen und weiter“."),
                ("Nach oben", lambda: self.move(-1),
                 "Schiebt den markierten Block eine Zeile nach oben. Die Reihenfolge "
                 "ist die, in der das Paket die Blöcke abarbeitet."),
                ("Nach unten", lambda: self.move(1),
                 "Schiebt den markierten Block eine Zeile nach unten. Die Reihenfolge "
                 "ist die, in der das Paket die Blöcke abarbeitet.")):
            note(ttk.Button(buttons, text=text, command=command), explanation).pack(
                side="left", padx=(0, 4))
        self.tree.bind("<Double-1>", lambda _e: self.edit())
        self.fill()

    def fill(self, selection=None):
        self.tree.delete(*self.tree.get_children())
        for index, entry in enumerate(self.entries):
            self.tree.insert("", "end", iid=str(index),
                             values=review_mod.block_line(self.name, entry))
        if selection is not None and 0 <= selection < len(self.entries):
            self.tree.selection_set(str(selection))
            self.tree.see(str(selection))

    def selected(self):
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def values(self):
        return [dict(e) for e in self.entries]

    def changed(self):
        clean = [{k: v for k, v in e.items() if k != review_mod.ORIGIN}
                  for e in self.entries]
        return clean != self.original

    def check_with(self, index, entry):
        """Die Meldung fuer die ganze Liste, wenn entry an index stuende."""
        items = self.values()
        if index is None:
            items.append(entry)
        else:
            items[index] = entry
        return review_mod.check_block(self.name, items)

    def add(self):
        entry = block_dialog(self.window, self.name, None,
                               lambda e: self.check_with(None, e))
        if entry is not None:
            self.entries.append(entry)
            self.fill(len(self.entries) - 1)

    def edit(self):
        index = self.selected()
        if index is None:
            return
        old = self.entries[index]
        entry = block_dialog(self.window, self.name, old,
                               lambda e: self.check_with(index, e))
        if entry is not None:
            if review_mod.ORIGIN in old:
                entry[review_mod.ORIGIN] = old[review_mod.ORIGIN]
            self.entries[index] = entry
            self.fill(index)

    def remove(self):
        index = self.selected()
        if index is None:
            return
        del self.entries[index]
        self.fill(min(index, len(self.entries) - 1))

    def move(self, direction):
        index = self.selected()
        if index is None or not 0 <= index + direction < len(self.entries):
            return
        items = self.entries
        items[index], items[index + direction] = items[index + direction], items[index]
        self.fill(index + direction)


def block_dialog(window, name, entry, check):
    """
    Bearbeitet einen Block in einem eigenen Fenster. Rueckgabe: der
    Block oder None bei Abbruch. "check(block)" liefert eine
    Klartextmeldung oder "" - bei einer Meldung bleibt das Fenster offen.
    """
    import tkinter as tk
    from tkinter import ttk

    definition = review_mod.block_def(name)
    texts = review_mod.block_texts(name, entry or {})
    dialog = tk.Toplevel(window)
    dialog.title(("Bearbeiten: " if entry else "Neu: ") + "[[" + name + "]]")
    frame = ttk.Frame(dialog, padding=12)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)
    fields = {}
    for line, spec in enumerate(definition["specs"]):
        kind = spec["kind"]
        top = kind in ("code", "zeilen", "wert")
        ttk.Label(frame, text=spec["label"] + ":").grid(
            row=line * 2, column=0, sticky="nw" if top else "w", padx=(0, 10), pady=(6, 0))
        value = texts.get(spec["key"], "")
        if kind in ("code", "zeilen", "wert"):
            variable = LinesField(frame, value, height=spec.get("height", 3 if kind == "zeilen" else 2))
            widget = variable.widget
            if kind == "code" and spec.get("line_end"):
                widget.configure(font="TkFixedFont", width=80)
        elif kind in ("auswahl", "ja_nein"):
            variable = tk.StringVar(value=value)
            values = spec["values"] if kind == "auswahl" else review_mod.YES_NO_EMPTY
            widget = ttk.Combobox(frame, textvariable=variable, values=list(values),
                                  state="readonly", width=20)
        else:
            variable = tk.StringVar(value=value)
            widget = ttk.Entry(frame, textvariable=variable, width=60)
        widget.grid(row=line * 2, column=1, sticky="ew" if kind not in ("auswahl", "ja_nein")
                    else "w", pady=(6, 0))
        if spec.get("note"):
            ttk.Label(frame, text=spec["note"], foreground="#555").grid(
                row=line * 2 + 1, column=1, sticky="w")
        fields[spec["key"]] = variable

    message = tk.StringVar()
    ttk.Label(frame, textvariable=message, foreground="#b00000", wraplength=700,
              justify="left").grid(row=98, column=0, columnspan=2, sticky="w", pady=(10, 0))
    result = {"value": None}

    def ok():
        new = review_mod.block_from_texts(
            name, {k: v.get() for k, v in fields.items()},
            {k: v for k, v in (entry or {}).items() if k != review_mod.ORIGIN})
        error = check(new)
        if error:
            message.set(error)
            return
        result["value"] = new
        dialog.destroy()

    buttons = ttk.Frame(frame)
    buttons.grid(row=99, column=0, columnspan=2, sticky="e", pady=(10, 0))
    note(ttk.Button(buttons, text="OK", command=ok),
            "Prüft den Block mit denselben Regeln wie beim Bauen und übernimmt ihn "
            "in die Tabelle. Bei einem Fehler bleibt das Fenster offen und nennt "
            "den Grund.").pack(side="left", padx=(0, 6))
    note(ttk.Button(buttons, text="Abbrechen", command=dialog.destroy),
            "Schließt das Fenster, ohne den Block zu ändern.").pack(side="left")
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
    dialog.lift()
    dialog.focus_force()
    dialog.grab_set()
    dialog.wait_window()
    # Das Bestaetigungsfenster ist selbst modal - den Griff zurueckgeben.
    try:
        window.grab_set()
    except tk.TclError:
        pass
    return result["value"]


class FeatureSelection:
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

    def __init__(self, parent, names, title, preset):
        import tkinter as tk
        from tkinter import ttk
        self._callbacks = []
        self._title = title or {}
        self._unknown = [n for n in preset if n not in names]
        self._names = list(names) + self._unknown
        # Das Eingetragene in seiner Reihenfolge. Sortiert nach der
        # Datei saehe jedes Oeffnen nach einer Aenderung aus.
        self._selected = list(preset)
        self._visible = []

        self.widget = ttk.Frame(parent)
        header = ttk.Frame(self.widget)
        header.pack(fill="x")
        ttk.Label(header, text="Suchen:").pack(side="left")
        self._search = tk.StringVar()
        ttk.Entry(header, textvariable=self._search, width=24).pack(
            side="left", padx=(4, 8))
        ttk.Button(header, text="Auswahl leeren",
                   command=self._clear).pack(side="left")
        self._counter = ttk.Label(header, foreground="#555")
        self._counter.pack(side="left", padx=(10, 0))

        box = ttk.Frame(self.widget)
        box.pack(fill="both", expand=True, pady=(4, 0))
        self._items = tk.Listbox(box, selectmode="multiple", height=4,
                                 exportselection=False, activestyle="none")
        bar = ttk.Scrollbar(box, orient="vertical",
                               command=self._items.yview)
        self._items.configure(yscrollcommand=bar.set)
        self._items.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")

        self._items.bind("<<ListboxSelect>>", self._selection_changed)
        self._search.trace_add("write", lambda *_a: self._fill())
        self._fill()

    def get(self):
        return ", ".join(self._selected)

    def watch(self, callback):
        self._callbacks.append(callback)

    def _display(self, name):
        title = self._title.get(name, "")
        text = name if not title or title == name else name + "  –  " + title
        if name in self._unknown:
            text += "   (nicht in dieser Datei)"
        return text

    def _fill(self):
        pattern = self._search.get().strip().lower()
        self._visible = [n for n in self._names
                          if not pattern or pattern in self._display(n).lower()]
        self._items.delete(0, "end")
        for index, name in enumerate(self._visible):
            self._items.insert("end", self._display(name))
            if name in self._unknown:
                self._items.itemconfigure(index, foreground="#b00000")
            if name in self._selected:
                self._items.selection_set(index)
        self._count()

    def _selection_changed(self, _event=None):
        marked = set(self._items.curselection())
        for index, name in enumerate(self._visible):
            if index in marked and name not in self._selected:
                self._selected.append(name)
            elif index not in marked and name in self._selected:
                self._selected.remove(name)
        self._report()

    def _clear(self):
        self._selected = []
        self._items.selection_clear(0, "end")
        self._report()

    def _report(self):
        self._count()
        for callback in self._callbacks:
            callback()

    def _count(self):
        count = len(self._selected)
        text = "{0} von {1} ausgewählt".format(count, len(self._names))
        if not count:
            text += " – der Installer nimmt seinen Standardumfang"
        self._counter.configure(text=text)


class SetupInstallerTypeSelection:
    """
    Der Setup-Typ eines Inno-Setups als Auswahlliste, mit der
    Schnittstelle einer StringVar. Angezeigt wird "name – Titel", get()
    liefert nur den Namen - oder TASKS_DEFAULT.
    """

    SEPARATOR = "  –  "

    def __init__(self, parent, installer_types, preset):
        import tkinter as tk
        from tkinter import ttk
        self._callbacks = []
        self._names = [t["name"] for t in installer_types]
        values = [review_mod.TASKS_DEFAULT] + [
            t["name"] + (self.SEPARATOR + t["title"] if t.get("title")
                         and t["title"] != t["name"] else "")
            for t in installer_types]
        self._var = tk.StringVar()
        self.widget = ttk.Combobox(parent, textvariable=self._var, values=values,
                                   state="readonly")
        name = review_mod.from_text("setuptyp", preset)
        if name and name not in self._names:
            values.append(name + self.SEPARATOR + "(nicht in dieser Datei)")
            self.widget.configure(values=values)
        self._var.set(next((w for w in values if name and w.split(self.SEPARATOR)[0] == name),
                           review_mod.TASKS_DEFAULT))
        self._var.trace_add("write", lambda *_a: self._report())

    def get(self):
        text = self._var.get()
        if text == review_mod.TASKS_DEFAULT:
            return text
        return text.split(self.SEPARATOR)[0]

    def set(self, value):
        self._var.set(value)

    def watch(self, callback):
        self._callbacks.append(callback)

    def _report(self):
        for callback in self._callbacks:
            callback()


class InnoSelection:
    """
    Komponenten oder Aufgaben eines Inno-Setups als Haekchen, mit der
    Schnittstelle einer StringVar wie FeatureSelection.

    Haekchen statt Liste mit Suche: ein Inno-Setup hat eine Handvoll
    Eintraege, und die Einschraenkungen
    - fest, nicht unter Windows 11, gehoert zu einer Komponente - lassen
    sich an einem Haekchen zeigen.

    Daneben der Schalter "Wie der Setup-Typ" bzw. "Vorgabe des
    Installers". Er ist der Unterschied zwischen "nichts eingetragen" und
    "ausdruecklich diese Auswahl":
      Komponenten  an -> get() == ""; die Haekchen zeigen, was der im Feld
                        Setup-Typ gewaehlte Typ installiert
      Aufgaben     an -> get() == TASKS_DEFAULT; aus und nichts
                        angehakt -> "" = ausdruecklich keine
    Beim Ausschalten wird mit dem vorbelegt, was der Installer selbst
    anhaken wuerde - wer nur ein Haekchen aendern will, soll nicht erst
    alle anderen nachbauen muessen.
    """

    # Sechs Zeilen, mehr rollt. Das Fenster richtet sich nach seinem
    # Inhalt und laesst sich maximieren - siehe show_review().
    VISIBLE_LINES = 6

    def __init__(self, parent, entries, preset_text, tasks=False, installer_types=()):
        import tkinter as tk
        from tkinter import ttk
        self._tk = tk
        self._callbacks = []
        self._tasks = tasks
        self._entries = list(entries)
        self._installer_types = list(installer_types)
        self._components_source = None

        if tasks:
            selected = review_mod.from_text("aufgaben", preset_text)
            default = selected is None
        else:
            selected = review_mod.from_text("features", preset_text)
            default = not selected
        selected = selected or []
        known = {e["name"].lower() for e in self._entries}
        for name in selected:
            if name.lower() not in known:
                self._entries.append({"name": name, "title": "", "unknown": True})

        # Schalter und Typauswahl rechts NEBEN der Liste, nicht darueber:
        # zwei Kopfzeilen hoben die Karte Installeraufruf ueber die
        # Fensterhoehe, und das Fenster ist so hoch wie seine hoechste Karte.
        self.widget = ttk.Frame(parent)
        side = ttk.Frame(self.widget)
        side.pack(side="right", fill="y", padx=(10, 0))
        self._default = tk.BooleanVar(value=default)
        ttk.Checkbutton(side, text=("Vorgabe des Installers" if tasks
                                     else "Wie der Setup-Typ"),
                        variable=self._default,
                        command=self._default_toggled).pack(anchor="w")
        self._installer_type_source = None

        background = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
        box = ttk.Frame(self.widget)
        box.pack(side="left", fill="both", expand=True)
        # Die Hoehe wird unten an den tatsaechlichen Zeilen gemessen. Eine
        # feste Pixelzahl je Zeile stimmte nur bei 100 % Skalierung; bei
        # 150 % waren von drei Zeilen noch anderthalb zu sehen.
        self._canvas = tk.Canvas(box, height=1, highlightthickness=0,
                                   background=background)
        bar = ttk.Scrollbar(box, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=bar.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        if self._line_count() > self.VISIBLE_LINES:
            bar.pack(side="right", fill="y")
        inner = tk.Frame(self._canvas, background=background)
        self._canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: self._canvas.configure(
            scrollregion=self._canvas.bbox("all")))

        self._check_vars = {}
        self._buttons = {}
        group = None
        small = ("TkDefaultFont", 8)
        for entry in self._entries:
            if self._with_groups() and entry.get("group", "") != group \
                    and entry.get("group"):
                group = entry["group"]
                tk.Label(inner, text=group, background=background, foreground="#555",
                         font=small).pack(anchor="w", pady=(2, 0))
            name = entry["name"]
            var = tk.BooleanVar(value=name.lower() in {g.lower() for g in selected}
                                or bool(entry.get("fixed")))
            button = tk.Checkbutton(inner, variable=var, anchor="w",
                                   background=background, activebackground=background,
                                   command=self._report)
            button.pack(anchor="w", padx=(4 + 16 * int(entry.get("depth", 0) or 0), 0))
            self._check_vars[name] = var
            self._buttons[name] = button
        self._label()
        self._lock()

        # Hoehe und Breite aus den gezeichneten Zeilen. Das Mausrad an
        # jedem Element einzeln: ein <Enter>/<Leave> am Rahmen schaltete
        # es ab, sobald der Zeiger auf ein Haekchen kam.
        inner.update_idletasks()
        lines = inner.pack_slaves()
        visible = lines[:self.VISIBLE_LINES]
        height = sum(z.winfo_reqheight() + 2 for z in visible) if visible else 20
        self._canvas.configure(height=height, width=inner.winfo_reqwidth())
        for widget in [self._canvas, inner] + lines:
            widget.bind("<MouseWheel>", self._wheel)

    def _with_groups(self):
        """Gruppenueberschriften nur, wenn es mehr als eine Gruppe gibt -
        eine einzige ("Zusaetzliche Symbole") kostet nur eine Zeile."""
        return self._tasks and len(
            {e.get("group") for e in self._entries if e.get("group")}) > 1

    def _line_count(self):
        groups = {e.get("group") for e in self._entries if e.get("group")} \
            if self._with_groups() else set()
        return len(self._entries) + len(groups)

    def _wheel(self, event):
        if self._line_count() > self.VISIBLE_LINES:
            self._canvas.yview_scroll(int(-event.delta / 120), "units")
        return "break"

    def join_components(self, source):
        """Aufgaben: zeigen, wenn ihre Komponente abgewaehlt ist."""
        self._components_source = source
        source.watch(self._label)
        self._label()

    def _label(self):
        components = None
        if self._components_source is not None:
            text = self._components_source.get()
            components = {n.strip().lower() for n in text.split(",") if n.strip()} \
                if text.strip() else None
        for entry in self._entries:
            name = entry["name"]
            title = entry.get("title", "")
            text = name if not title or title == name else name + "  –  " + title
            color = "#000000"
            if entry.get("unknown"):
                text += "   (nicht in dieser Datei)"
                color = "#b00000"
            elif entry.get("fixed"):
                text += "   (fest)"
            if not entry.get("unknown") and not entry.get("applies_win11", True):
                text += "   (nicht unter Windows 11)"
                color = "#888888"
            needed = review_mod.inno_components_in_expression(entry.get("components", ""))
            if needed and components is not None and not any(
                    n.lower() in components for n in needed):
                text += "   ⚠ braucht " + " / ".join(needed)
                color = "#b06000"
            self._buttons[name].configure(text=text, foreground=color)

    def _lock(self):
        default = self._default.get()
        for entry in self._entries:
            locked = default or bool(entry.get("fixed"))
            self._buttons[entry["name"]].configure(
                state="disabled" if locked else "normal")

    def _prefill(self):
        if self._tasks:
            return {e["name"] for e in self._entries
                    if not e.get("unchecked") and e.get("applies_win11", True)
                    and not e.get("unknown")}
        return set(self._current_installer_type().get("components", []))

    def _current_installer_type(self):
        """Der im Feld Setup-Typ gewaehlte Typ; bei der Vorgabe der erste -
        so macht es auch Inno."""
        name = self._installer_type_source.get() if self._installer_type_source is not None else ""
        for installer_type in self._installer_types:
            if installer_type["name"] == name:
                return installer_type
        return self._installer_types[0] if self._installer_types else {"components": []}

    def join_installer_type(self, source):
        """Komponenten: bei 'Wie der Setup-Typ' zeigen, was der Typ installiert."""
        self._installer_type_source = source
        source.watch(self._installer_type_changed)
        self._installer_type_changed()

    def _installer_type_changed(self):
        if self._default.get():
            contained = {n.lower() for n in self._current_installer_type().get("components", [])}
            for entry in self._entries:
                self._check_vars[entry["name"]].set(
                    entry["name"].lower() in contained or bool(entry.get("fixed")))

    def _default_toggled(self):
        if not self._default.get():
            prefilled = self._prefill()
            for entry in self._entries:
                self._check_vars[entry["name"]].set(
                    entry["name"] in prefilled or bool(entry.get("fixed")))
        elif not self._tasks:
            self._installer_type_changed()
        self._lock()
        self._report()

    def get(self):
        if self._default.get():
            return review_mod.TASKS_DEFAULT if self._tasks else ""
        return ", ".join(e["name"] for e in self._entries
                         if self._check_vars[e["name"]].get())

    def watch(self, callback):
        self._callbacks.append(callback)

    def _report(self):
        for callback in self._callbacks:
            callback()


def image_shrink(tk, photo, factor):
    """
    Verkleinert ein PhotoImage exakt auf das Verhaeltnis "factor".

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
    middle = tk.PhotoImage()
    middle.tk.call(middle, "copy", photo,
                   "-zoom", factor.numerator, factor.numerator)
    small = tk.PhotoImage()
    small.tk.call(small, "copy", middle,
                  "-subsample", factor.denominator, factor.denominator)
    return small


def image_for_product(tk, path):
    """
    Laedt das Bild und bringt es auf die Groesse, die opsi verlangt.

    Rueckgabe: (foto, meldung). foto ist None, wenn sich nichts anzeigen
    laesst - dann sagt die Meldung, warum. Die Meldung ist auch bei
    Erfolg gefuellt: sie nennt die Masse und, falls verkleinert wurde,
    dass verkleinert wurde.
    """
    target = review_mod.icon_edge()
    width, height = review_mod.image_dimensions(path)
    dimensions = "{0}x{1}".format(width, height) if width else ""

    if not path.lower().endswith(".png"):
        # Tk laedt nur PNG (und GIF/PPM). BMP und JPG bleiben erlaubt,
        # wandern aber unveraendert ins Produkt.
        parts = [t for t in (dimensions, "Vorschau nur fuer PNG.") if t]
        if width and (width, height) != (target, target):
            parts.append("opsi verlangt {0}x{0}.".format(target))
        return None, "  ".join(parts)

    try:
        photo = tk.PhotoImage(file=path)
    except tk.TclError as error:
        return None, "Das Bild laesst sich nicht anzeigen: " + str(error)

    width, height = photo.width(), photo.height()
    if (width, height) == (target, target):
        return photo, "{0}x{0} - genau richtig.".format(target)

    if width != height:
        return photo, ("{0}x{1} und nicht quadratisch. opsi verlangt {2}x{2}; "
                      "was zu tun ist, entscheidest besser du - das Bild "
                      "wandert unveraendert ins Produkt."
                      .format(width, height, target))

    factor = review_mod.scale_factor(width)
    if factor is None:
        if width < target:
            return photo, ("{0}x{0} - kleiner als die von opsi verlangten "
                          "{1}x{1}. Es wandert unveraendert ins Produkt."
                          .format(width, target))
        return photo, ("{0}x{0} - laesst sich nicht sauber auf {1}x{1} "
                      "bringen. Bitte vorher anpassen; unveraendert wuerde "
                      "es am Client nicht passen.".format(width, target))

    small = image_shrink(tk, photo, factor)
    return small, ("{0}x{0} - wird beim Uebernehmen auf {1}x{1} verkleinert. "
                   "Punktabtastung, keine Glaettung: bei feinen Details "
                   "sieht ein Bildbearbeitungsprogramm besser aus."
                   .format(width, target))
# =====================================================================
# Was ein Dialog vom Hauptfenster braucht
# =====================================================================

class LogView:
    """Lesbare Anzeige; Dateiausfaelle werden nie in denselben Sink zurueckgeschickt."""

    def __init__(self, widget, indicator):
        self.widget = widget
        self.indicator = indicator
        for tag, color in (("warn", "#b06000"), ("error", "#a00000"),
                           ("head", "#00468c"), ("ok", "#187020")):
            widget.tag_configure(tag, foreground=color)

    def append(self, value):
        record = value if isinstance(value, logfile.Entry) else logfile.entry(value)
        follow = self.widget.yview()[1] >= 1.0
        self.widget.insert("end", logfile.display(record), record.tag)
        if follow:
            self.widget.see("end")

    def refresh_status(self):
        problem = logfile.failure()
        session = logfile.session()
        if problem is not None:
            self.indicator.configure(text=problem.describe(), foreground="#a00000")
        elif session is not None and session.state == "active":
            self.indicator.configure(text="Dateiprotokoll aktiv: " + session.path,
                                     foreground="#187020")
        else:
            self.indicator.configure(text="Dateiprotokoll geschlossen.", foreground="#555555")
        for notice in logfile.take_notices():
            self.append(logfile.Entry(notice.describe(), notice.when, "logging", ""))

    def clear(self):
        self.widget.delete("1.0", "end")

    def export(self, path):
        self.refresh_status()
        with open(path, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(self.widget.get("1.0", "end-1c"))


class DialogTask:
    """Ein Dialogauftrag; Arbeit ohne Tk, Ergebnis und Abschluss im Tk-Faden."""

    def __init__(self, env, say, buttons, idle=None, *, log_action=None, product_id=None):
        self.env = env
        self.say = say
        self.buttons = buttons
        self.idle = idle
        self.running = False
        self.closed = False
        self.log_action = log_action or logfile.current_action()
        self.product_id = (product_id if product_id is not None
                           else logfile.current_product())

    def _call(self, callback, *args):
        with logfile.action(self.log_action), logfile.product(self.product_id):
            return callback(*args)

    def emit(self, line):
        self._call(self.env.emit, line)

    def run(self, work, finished, label, valid=lambda: True, after_close=None, owner=None):
        if self.running or self.closed:
            return False
        if owner is None:
            owner = self.env.begin(label)
            if owner is None:
                return False
        self.running = True
        for button in self.buttons:
            button.state(["disabled"])
        completed = queue.Queue()
        log_action, product_id = self.log_action, self.product_id

        def background():
            try:
                with logfile.action(log_action), logfile.product(product_id):
                    completed.put((work(), None))
            except Exception as exc:
                completed.put((None, exc))

        def poll():
            try:
                value, error = completed.get_nowait()
            except queue.Empty:
                self.env.root.after(30, poll)
                return
            try:
                if self.closed:
                    if after_close is not None:
                        self._call(after_close, value, error)
                    elif error is not None:
                        self.emit("FEHLER nach Dialogschluss: " + str(error))
                elif not valid():
                    self.emit("Veraltetes Dialogergebnis verworfen."
                              + (" FEHLER: " + str(error) if error is not None else ""))
                elif error is not None:
                    self.say("FEHLER: " + str(error))
                    self.emit("FEHLER im Dialogauftrag: " + str(error))
                else:
                    self._call(finished, value)
            finally:
                self.running = False
                if not self.closed:
                    for button in self.buttons:
                        button.state(["!disabled"])
                self.env.finish(owner)
                if not self.closed and self.idle is not None:
                    self.idle()

        try:
            threading.Thread(target=background, daemon=True).start()
        except Exception as exc:
            self.running = False
            for button in self.buttons:
                button.state(["!disabled"])
            self.emit("FEHLER beim Start des Dialogauftrags: " + str(exc))
            self.env.finish(owner)
            raise
        self.env.root.after(30, poll)
        return True


class Env:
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
    begin(text)         Auftrag reservieren; None, falls bereits beschaeftigt
    finish(owner)       Abschluss mit Auftragskennung an den Hauptthread melden
    messages            Queue zum Hauptthread; Arbeitsthreads fassen
                        kein Widget an
    with_note(w, t)   Widget mit Blasenhilfe versehen, gibt w zurueck
    refresh_tree()      Produktliste neu einlesen
    selected_products() die ausgewaehlten Produkt-IDs
    review_request(p)   Bestaetigungsfenster zeigen, blockiert bis zum
                        Schliessen
    """

    def __init__(self, root, emit, begin, finish, messages, with_note,
                 refresh_tree, selected_products, review_request):
        self.root = root
        self.emit = emit
        self.begin = begin
        self._finish = finish
        self.messages = messages
        self.with_note = with_note
        self.refresh_tree = refresh_tree
        self.selected_products = selected_products
        self.review_request = review_request

    def finish(self, owner, text="Bereit."):
        if threading.current_thread() is threading.main_thread():
            return self._finish(owner, text)
        self.messages.put(("done", owner, text))

    def start(self, owner, work):
        def run():
            try:
                work()
            except Exception:
                self.emit("FEHLER im Auftrag:\n" + traceback.format_exc())
            finally:
                self.finish(owner)
        worker = threading.Thread(target=run, daemon=True)
        try:
            worker.start()
        except Exception:
            self.finish(owner)
            raise
        return worker
