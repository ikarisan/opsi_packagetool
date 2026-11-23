#!/usr/bin/env python3
"""
panel_table.py - die Produktliste im Hauptfenster.

Eine Zeile je Produkt, daneben die Staende in der Reihenfolge, die eine
Version durchlaeuft: beim Hersteller, lokal, im Repository auf dem
Server, auf dem Depot, in dist/. Zwischen je zwei Staenden eine schmale
Spalte mit einem farbigen Zeichen, wie sie zueinander stehen.

Die Tabelle haelt ihren Zustand selbst - den abgefragten Serverstand, die
Sortierung, die Pfeilbilder. Das Fenster sagt ihr nur, wann sie sich neu
einlesen soll, und fragt sie nach der Auswahl.

Womit verglichen wird und was dabei herauskommt, steht in panel_status.py.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp                       # noqa: E402
import panel_widgets as widgets_mod  # noqa: E402
import panel_status as status        # noqa: E402


# immer am rechten Rand (Layout "side right") - dafuer der eigene Stil in
# centered_headings_layout(). Und Bild und Text teilen sich dann
# denselben Platz; der Sortierpfeil ist deshalb Teil des Bildes.
ARROW_CHAR = "\u21d4"
ARROW_PATH = ('<path d="M7 2 L2 7 L7 12 M17 2 L22 7 L17 12 M4 5 H20 M4 9 H20" '
              'fill="none" stroke="#202020" stroke-width="1.8" '
              'stroke-linecap="round" stroke-linejoin="round"/>')
# Wie das Zeichen hinter den anderen Ueberschriften: ▲ aufsteigend, ▼ absteigend.
SORT_PATH = {None: "",
                "auf": '<path d="M29 10 L32.5 4 L36 10 Z" fill="#202020"/>',
                "ab": '<path d="M29 4 L36 4 L32.5 10 Z" fill="#202020"/>'}
COMPARISON_STYLE = "Vergleich.Treeview"


def arrow_images(widget):
    """
    Die Doppelpfeile als Bilder in Bildschirmgroesse, je Sortierrichtung
    (None, "auf", "ab") eines - oder None ohne SVG-Unterstuetzung.
    """
    import tkinter
    factor = widget.winfo_fpixels("1i") / 96.0
    images = {}
    try:
        for direction, sorting in SORT_PATH.items():
            width = 24 if direction is None else 38
            images[direction] = tkinter.PhotoImage(
                master=widget, format="svg",
                data=('<svg xmlns="http://www.w3.org/2000/svg" width="{0}" height="{1}" '
                      'viewBox="0 0 {2} 14">{3}{4}</svg>').format(
                          round(width * 0.85 * factor), round(12 * factor), width,
                          ARROW_PATH, sorting))
    except tkinter.TclError:
        return None
    return images


def centered_headings_layout(style):
    """
    Der Stil COMPARISON_STYLE: wie Treeview, nur steht ein Bild in der
    Spaltenueberschrift mittig statt am rechten Rand. Ueberschriften mit
    Text sehen unveraendert aus - das Bild-Element ist bei ihnen leer.
    """
    style.layout(COMPARISON_STYLE + ".Heading", [
        ("Treeheading.cell", {"sticky": "nswe"}),
        ("Treeheading.border", {"sticky": "nswe", "children": [
            ("Treeheading.padding", {"sticky": "nswe", "children": [
                ("Treeheading.image", {"sticky": ""}),
                ("Treeheading.text", {"sticky": "we"}),
            ]}),
        ]}),
    ])



# Drei Staende nebeneinander, in der Reihenfolge, in der eine Version
# sie durchlaeuft: lokal, im Repository auf dem Server (Hochladen), im
# Depot (Einspielen). Dazwischen je eine schmale Spalte mit einem
# farbigen Zeichen, wie die beiden Nachbarn zueinander stehen.
#
# "Version dist/" steht daneben und vergleicht sich mit "Version
# Server", nicht mit dem Depot: das Paket in dist/ entsteht wie das im
# Depot aus dem Stand auf dem Server. Das Zeichen steht deshalb in der
# Zelle selbst, vor der Version - eine Vergleichsspalte zwischen Depot
# und dist/ laese sich als Vergleich dieser beiden.
#
# "url" steht vor dem Hersteller: ob sich dessen Datei ueberhaupt holen
# laesst, ist die Frage vor allen Versionen - siehe
# status.download_state().
COLUMNS = ("type", "url", "vendor", "vendor_local", "version",
           "local_server", "server", "server_depot",
           "depot", "server_dist", "dist", "installer", "probe")
# Die schmalen Vergleichsspalten zeigen in der Ueberschrift einen
# Doppelpfeil wie U+21D4 - siehe PFEIL_SVG. server_dist vergleicht dabei
# Server gegen dist/, nicht Depot gegen dist/ - siehe V_COLUMNS.
HEADINGS = {
    "type": "Typ", "url": "URL",
    "vendor": "Version Hersteller", "vendor_local": "",
    "version": "Version lokal", "local_server": "",
    "server": "Version Server", "server_depot": "", "depot": "Version Depot",
    "server_dist": "",
    "dist": "Version dist/", "installer": "Installer", "probe": "probe.json",
}
WIDTHS = {"type": 85, "url": 50, "vendor": 120, "vendor_local": 34,
          "version": 120, "local_server": 34, "server": 120,
          "server_depot": 34, "depot": 120, "server_dist": 34, "dist": 120,
          "installer": 85,
          "probe": 85}


# Der Mouse-Over-Text der Spalte zwischen "Version Hersteller" und "Version lokal".
VENDOR_TEXTS = {
    status.V_SAME[0]: "Das Paket ist auf dem Stand des Herstellers.",
    status.V_NEWER[0]: "Beim Hersteller gibt es eine neuere Version. „Von URL "
                       "laden“ und „Analysieren“ stehen an.",
    status.V_OLDER[0]: "Lokal liegt eine neuere Version als beim Hersteller - "
                       "etwa eine Vorabfassung oder eine zurückgezogene Version.",
    "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
         "nicht lesbar ist.",
}
# Statt des Pfeils bei gleicher Datei und anderer Schreibweise.
NOTATION_NOTE = ("✓ Dieselbe Datei: Der Hersteller liefert genau die lokale Datei, und "
                 "ihr Name nennt die gemeldete Version. Die Zahlen unterscheiden sich "
                 "nur in der Schreibweise - die MSI führt die Version anders als die "
                 "Prüfquelle. Es gibt nichts zu laden.")


class ProductTable:
    """
    Die Produktliste als eigenes Ding.

    on_selection laeuft, sobald sich die Markierung aendert - das Fenster
    graut danach die Schaltflaechen aus, die fuer die Auswahl nicht
    taugen. Der Rueckruf wird als Lambda hereingereicht, weil er im
    Fenster erst spaeter entsteht.
    """

    def __init__(self, parent, on_selection):
        from tkinter import ttk

        self.on_selection = on_selection
        # Serverstand: opsi-Produkt-ID -> Eintrag aus depot-list.py.
        # Bleibt leer, bis "Serverstand abrufen" gelaufen ist - das Panel
        # soll ohne Serververbindung uneingeschraenkt benutzbar sein.
        self.server = {}
        # Was per Hochladen im Repository auf dem Server liegt.
        self.home = {}
        self.queried = False
        try:
            self.prefix = status.product_prefix()
        except status.FrameworkError:
            # Nur fuer die Anzeige der Serverzeilen; den Fehler meldet das
            # Panel beim Start, und jede Serveraktion scheitert daran.
            self.prefix = ""
        # Sortierung der Liste: (Spalte, absteigend). "#0" ist die
        # Namensspalte des Baums.
        self.sorting = ("#0", False)
        # Eine eigene Kopie: ohne SVG-Unterstuetzung wird das Pfeilzeichen
        # unten in die Ueberschriften der Vergleichsspalten geschrieben.
        self.headings = dict(HEADINGS)
        self.arrows = arrow_images(parent.winfo_toplevel())
        if self.arrows is not None:
            centered_headings_layout(ttk.Style())
        self.tree = ttk.Treeview(
            parent, columns=COLUMNS, selectmode="extended", height=9,
            style=COMPARISON_STYLE if self.arrows else "Treeview")
        self.tree.heading("#0", text="Produkt")
        self.tree.column("#0", width=180, anchor="w")
        for name in COLUMNS:
            self.tree.heading(name, text=self.headings[name])
            self.tree.column(name, width=WIDTHS[name], anchor="w")
        scroll = ttk.Scrollbar(parent, orient="vertical", command=self.tree.yview)
        self.grid = widgets_mod.Grid(self.tree)
        self.tree.configure(yscrollcommand=lambda *a: (scroll.set(*a), self.grid.plan()))
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.tag_configure("stale", foreground="#b06000")
        self.tree.tag_configure("missing", foreground="#a00000")
        self.tree.tag_configure("nur_server", foreground="#606060")
        for _column in status.V_COLUMNS + ("url",):
            self.tree.column(_column, anchor="center")
        # Je Zeile, was "Von URL laden" dort vorfindet: die Erklaerung
        # zum Zeichen in der Spalte Download (Mouse-Over) und ob es
        # ueberhaupt etwas zu laden gibt (Ausgrauen des Knopfes).
        self.download_notes = {}
        self.vendor_notes = {}
        self.fetchable = set()
        # Je lokales Produkt die Zeichen der Vergleichsspalten - fuer
        # "Ausstehendes" (panel_pending.plan()).
        self.pending_rows = []
        for _column in status.V_COLUMNS:
            if self.arrows is not None:
                self.tree.heading(_column, image=self.arrows[None])
            else:
                self.headings[_column] = ARROW_CHAR
                self.tree.heading(_column, text=ARROW_CHAR)
        for _tag, _color in (("v_gleich", "#1a7f37"), ("v_neuer", "#d97706"),
                             ("v_bauen", "#d97706"),
                             ("v_aelter", "#c62828"), ("v_fehlt", "#c62828")):
            self.tree.tag_configure(_tag, foreground=_color,
                                    font=("Segoe UI", 11, "bold"))

        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.on_selection())
        self.tree.bind("<Control-a>", self.select_all)
        self.tree.bind("<Control-A>", self.select_all)
        # Klick auf eine Ueberschrift sortiert danach.
        self.tree.heading("#0", command=lambda: self.sort("#0"))
        for _name in COLUMNS:
            self.tree.heading(_name, command=lambda s=_name: self.sort(s))

    def _cell_colorize(self, iid, column, tag):
        """
        Faerbt eine einzelne Zelle - das Zeichen in einer Vergleichsspalte.
        Einzelne Zellen kann erst Tk 9 gestalten ("tag cell", TIP 552); mit
        aelterem Tk bleibt das Zeichen ungefaerbt.
        """
        import tkinter
        try:
            self.tree.tk.call(self.tree, "tag", "cell", "add", tag, [(iid, column)])
        except tkinter.TclError:
            pass

    def select_all(self, _event=None):
        """Markiert alle sichtbaren Zeilen (Strg+A)."""
        all_of = self.tree.get_children("")
        if all_of:
            self.tree.selection_set(all_of)
        self.on_selection()
        return "break"

    def refresh(self):
        """Liest products/ neu ein und baut die Liste auf."""
        selected = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        server = self.server
        home = self.home
        queried = self.queried
        seen = set()
        self.download_notes = {}
        self.vendor_notes = {}
        self.fetchable = set()
        self.pending_rows = []
        try:
            dist_dir = status.dist_directory(ofwhttp.load_config())
        except Exception:  # noqa: BLE001 - ohne config.toml gilt dist/
            dist_dir = status.dist_directory()

        for product_id in status.list_products():
            info = status.product_status(product_id, dist_dir)
            opsi_id = self.prefix + product_id
            entry = server.get(opsi_id)
            uploaded = home.get(opsi_id)
            seen.add(opsi_id)

            # Produkt- und Paketversion, in derselben Form in allen
            # Versionsspalten. Ist die lokale Produktversion unbekannt,
            # bleibt es beim "-": ein "?-3" saehe nach mehr Wissen aus, als
            # da ist, und warum, sagt die Spalte probe.json.
            values = dict(info)
            if info["version"] not in ("", "-"):
                values["version"] = status.version_display(
                    info["version"],
                    "" if info["package"] == "-" else info["package"])

            if uploaded:
                values["server"] = status.version_display(
                    uploaded.get("version"),
                    uploaded.get("package_version")) or "?"
            else:
                values["server"] = "-" if queried else ""
            if entry:
                # "?" heisst: im Depot vorhanden, die Version aber nicht
                # lesbar. Der Grund steht im Protokoll von "Serverstand
                # abrufen".
                values["depot"] = status.version_display(
                    entry.get("version"), entry.get("package_version")) or "?"
            else:
                values["depot"] = "-" if queried else ""
            cells = {}
            for column, left, right in (("server_depot", "server", "depot"),
                                          ("server_dist", "server", "dist")):
                values[column], cells[column] = status.comparison(values[left], values[right])
            values["local_server"], cells["local_server"] = status.comparison_local_server(
                values["version"], values["server"],
                uploaded.get("built") if uploaded else None)
            values["vendor_local"], cells["vendor_local"] = (
                status.comparison_vendor(values["vendor"], values["version"]))
            if (info["vendor_notation"]
                    and values["vendor_local"] in (status.V_NEWER[0], status.V_OLDER[0])):
                # Dieselbe Datei, nur anders geschrieben: kein Pfeil. Die Zelle
                # sagt es, sonst fragt man sich, warum die Zahlen nicht gleich sind.
                values["vendor_local"], cells["vendor_local"] = status.V_SAME
                self.vendor_notes[product_id] = NOTATION_NOTE
            values["url"] = info["download"]
            cells["url"] = info["download_tag"]
            self.download_notes[product_id] = info["download_note"]
            if info["can_fetch"]:
                self.fetchable.add(product_id)
            tag = status.lines_marker(info)
            # Gebaut ist der hochgeladene Stand, wenn das Paket unter
            # build/ dieselbe Version hat. None: der Server sagt dazu
            # nichts (alte Fassung von depot-list.py) oder nichts liegt dort.
            built = uploaded.get("built") if uploaded else None
            self.pending_rows.append({
                "id": product_id, "marker": tag,
                "built": None if built is None else built == values["server"],
                **{column: values[column] for column in status.V_COLUMNS + ("url",)}})

            self.tree.insert("", "end", iid=product_id, text=product_id,
                        values=tuple(values[name] for name in COLUMNS),
                        tags=(tag,) if tag else ())
            for column, cell_tag in cells.items():
                if cell_tag:
                    self._cell_colorize(product_id, column, cell_tag)

        # Produkte, die es nur auf dem Server gibt - auf dem Depot oder im
        # Repository dort.
        for opsi_id in sorted((set(server) | set(home)) - seen):
            entry = server.get(opsi_id)
            uploaded = home.get(opsi_id)
            values = {name: "" for name in COLUMNS}
            values["type"] = "nur Server"
            values["server"] = (status.version_display(
                uploaded.get("version"), uploaded.get("package_version"))
                or "?") if uploaded else "-"
            values["depot"] = (status.version_display(
                entry.get("version"), entry.get("package_version"))
                or "?") if entry else "-"
            # Ohne lokales Produkt bleibt der Vergleich lokal/Server leer.
            values["server_depot"], cell_tag = status.comparison(values["server"], values["depot"])
            self.tree.insert("", "end", iid=status.ONLY_SERVER + opsi_id, text=opsi_id,
                        values=tuple(values[name] for name in COLUMNS),
                        tags=("nur_server",))
            if cell_tag:
                self._cell_colorize(status.ONLY_SERVER + opsi_id, "server_depot", cell_tag)

        for iid in selected:
            if self.tree.exists(iid):
                self.tree.selection_add(iid)
        # Der Baum wird bei jeder Aktualisierung neu aufgebaut, deshalb
        # muss die gewaehlte Sortierung danach erneut angewandt werden.
        self._sorting_apply()
        self.on_selection()

    def _sorting_apply(self):
        column, descending = self.sorting
        lines = list(self.tree.get_children(""))

        def key(iid):
            value = self.tree.item(iid, "text") if column == "#0" else self.tree.set(iid, column)
            return status.sort_key(column, value)

        lines.sort(key=key, reverse=descending)
        for space, iid in enumerate(lines):
            self.tree.move(iid, "", space)

        # Die Richtung an der Ueberschrift zeigen - sonst raet man, wie
        # der naechste Klick wirkt.
        for name in ("#0",) + COLUMNS:
            if name in status.V_COLUMNS and self.arrows is not None:
                direction = None if name != column else ("ab" if descending else "auf")
                self.tree.heading(name, image=self.arrows[direction])
                continue
            text = "Produkt" if name == "#0" else self.headings[name]
            if name == column:
                text += "  ▼" if descending else "  ▲"
            self.tree.heading(name, text=text)

    def sort(self, column):
        """Erneuter Klick auf dieselbe Spalte dreht die Richtung um."""
        """Erneuter Klick auf dieselbe Spalte dreht die Richtung um."""
        current, descending = self.sorting
        self.sorting = (column,
                               not descending if column == current else False)
        self._sorting_apply()

    def notes(self, status_pair):
        """
        Die Erklaerungen zu Ueberschriften und Vergleichszeichen. Erst
        nach dem Bauen zu haben: sie schreiben auch in die Statuszeile,
        und die entsteht im Fenster weiter unten.
        """
        widgets_mod.HeadingNotes(self.tree, {
            "#0": "Die Produkt-ID, so wie das Verzeichnis unter products/ heißt. Das "
                  "Präfix aus framework.toml kommt erst beim Bauen dazu. Ein Klick auf "
                  "eine Überschrift sortiert die Liste, ein zweiter kehrt die Reihenfolge um.",
            "type": "Der Installertyp aus product.toml, zum Beispiel msi, inno oder msu. "
                    "„nur Server“ steht bei Produkten, die es nur auf dem Server gibt.",
            "url": "Woher „Von URL laden“ die Installerdatei holt:\n\n"
                   "✓   feste Adresse ohne Versionsnummer - bleibt gültig\n"
                   "↻   Adresse wird bei jedem Laden von der Seite des "
                   "Herstellers abgelesen - bleibt gültig\n"
                   "!    feste Adresse mit Versionsnummer - veraltet beim "
                   "nächsten Release\n"
                   "‼   wie !, und der Hersteller ist schon weiter: geladen "
                   "würde wieder die alte Version\n"
                   "≠   die Adresse geht, aber die Prüfquelle und die Datei "
                   "beim Hersteller passen nicht zusammen\n"
                   "✗   das Ablesen oder Abrufen der Adresse ist gescheitert\n"
                   "–   keine Adresse, die Datei wird von Hand abgelegt\n\n"
                   "Über einer einzelnen Zelle steht, was bei diesem Produkt "
                   "zu tun ist.",
            "vendor": "Die Version, die beim Hersteller aktuell ist - zuletzt "
                          "abgefragt von „Versionen prüfen“. Die Spalte bleibt leer, "
                          "solange in product.toml keine [source] checkUrl steht.",
            "vendor_local": "Vergleicht „Version Hersteller“ mit „Version lokal“. "
                                "⯈ heißt: Der Hersteller ist weiter, ein Update steht an. "
                                "✓ heißt: aktuell. Verglichen wird nur die Produktversion, "
                                "denn eine Paketversion kennt der Hersteller nicht.",
            "version": "Produkt- und Paketversion, mit der lokal gebaut würde. Die "
                       "Produktversion stammt aus der Analyse der Installerdatei oder "
                       "aus [source] version, die Paketversion aus [package] version.",
            "local_server": "Vergleicht „Version lokal“ mit „Version Server“. ✓ heißt "
                            "gleich und auf dem Server gebaut, \u26ed gleich, aber noch "
                            "nicht gebaut (Paket bauen steht aus), ⯈ lokal neuer "
                            "(Hochladen steht aus), ⯇ lokal älter und ✗ auf dem Server "
                            "nicht vorhanden.",
            "server": "Der Stand, der per Hochladen im Repository auf dem opsi-Server "
                      "liegt. Die Spalte füllt sich erst nach „Serverstand abrufen“.",
            "server_depot": "Vergleicht „Version Server“ mit „Version Depot“. ⯈ heißt: "
                            "hochgeladen, aber noch nicht gebaut und eingespielt.",
            "depot": "Der Stand, der auf dem Depot eingespielt ist - also das, "
                     "was die Clients bekommen. Die Spalte füllt sich erst nach "
                     "„Serverstand abrufen“.",
            "server_dist": "Vergleicht „Version Server“ mit dem neuesten Paket "
                           "in dist/, nicht das Depot. ⯈ heißt: Paket bauen und "
                           "Paket abholen stehen aus.",
            "dist": "Das neueste fertige Paket im lokalen Ordner dist/ bzw. im Ordner aus "
                    "[local] dist_dir.",
            "installer": "Die Größe der Installerdatei unter files/. „fehlt“ heißt, dass "
                         "keine Datei da ist; so lässt sich das Produkt nicht bauen.",
            "probe": "Ob probe.json zur Installerdatei passt. „veraltet“ heißt, dass sich "
                     "die Datei seit dem letzten Analysieren geändert hat.",
        }, status_pair, cells={
            # Je Zeile ein eigener Text: er nennt die Versionsnummer in
            # genau dieser Adresse bzw. die zuletzt ermittelte Adresse.
            "url": lambda line, _content: self.download_notes.get(line, ""),
            "vendor_local": lambda line, content: (
                self.vendor_notes.get(line) or VENDOR_TEXTS.get(content, "")),
            "local_server": {
                status.V_SAME[0]: "Stimmt mit dem OPSI-Paket auf dem Server überein.",
                status.V_BUILD[0]: "Dateien übertragen, aber „Paket bauen“ muss "
                            "noch ausgeführt werden.",
                status.V_MISSING[0]: "Paket ist auf dem Server nicht vorhanden.",
                status.V_NEWER[0]: "Lokal liegt eine neuere Version als auf dem Server. "
                            "„Hochladen“ muss noch ausgeführt werden.",
                status.V_OLDER[0]: "Auf dem Server liegt eine neuere Version als lokal, etwa "
                             "von einem anderen Rechner hochgeladen.",
                "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                     "nicht lesbar ist.",
            },
            "server_depot": {
                status.V_SAME[0]: "Das Depot hat denselben Stand wie der Server.",
                status.V_MISSING[0]: "Das Produkt ist auf dem Depot nicht eingespielt.",
                status.V_NEWER[0]: "Auf dem Server liegt eine neuere Version als auf dem Depot. "
                            "„Paket bauen“ und „Auf Depot einspielen“ stehen noch aus.",
                status.V_OLDER[0]: "Auf dem Depot ist eine neuere Version eingespielt, als auf "
                             "dem Server liegt.",
                "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                     "nicht lesbar ist.",
            },
            "server_dist": {
                status.V_SAME[0]: "Das neueste Paket in dist/ entspricht dem "
                             "Stand auf dem Server.",
                status.V_MISSING[0]: "In dist/ liegt kein Paket dieses Produkts.",
                status.V_NEWER[0]: "Auf dem Server liegt eine neuere Version als in dist/. "
                            "„Paket bauen“ und „Paket abholen“ stehen noch aus.",
                status.V_OLDER[0]: "In dist/ liegt eine neuere Version, als auf dem Server liegt.",
                "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                     "nicht lesbar ist.",
            },
        })

    # --- Was das Fenster von der Auswahl wissen will -----------------

    def selection(self):
        """Nur die lokal vorhandenen Produkte der Auswahl."""
        return [iid for iid in self.tree.selection()
                if not iid.startswith(status.ONLY_SERVER)]

    def selection_with_server(self):
        """
        Alle ausgewaehlten Produkte, auch die, die es nur auf dem Server
        gibt - ohne das Praefix, das solche Zeilen im Baum tragen. Nur
        das Loeschen auf dem Server braucht sie.
        """
        return [iid.replace(status.ONLY_SERVER, "")
                for iid in self.tree.selection()]

    def can_fetch(self):
        """
        True, wenn mindestens ein gewaehltes Produkt eine Download-Adresse
        hat. Bei gemischter Auswahl bleibt "Von URL laden" also bedienbar;
        die Produkte ohne Adresse werden dann mit einem Hinweis uebersprungen.
        """
        return any(iid in self.fetchable for iid in self.tree.selection())

    def only_server_from_selected(self):
        """True, wenn ausgewaehlt wurde, aber ausschliesslich Server-Zeilen."""
        selection = self.tree.selection()
        return bool(selection) and all(iid.startswith(status.ONLY_SERVER)
                                     for iid in selection)

    def set_server_status(self, products, uploaded):
        """Das Ergebnis von "Serverstand abrufen" uebernehmen."""
        self.server = {p["id"]: p for p in products}
        self.home = {h["id"]: h for h in uploaded}
        self.queried = True

    def invalidate_server_status(self):
        """Alte Versionsvergleiche nach einem gescheiterten Abruf verwerfen."""
        self.server = {key: dict(value, version="", package_version="",
                                 problem="Serverstand unbekannt")
                       for key, value in self.server.items()}
        self.home = {key: dict(value, version="", package_version="", built=None,
                               problem="Serverstand unbekannt")
                     for key, value in self.home.items()}
        self.queried = False
