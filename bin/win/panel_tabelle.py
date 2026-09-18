#!/usr/bin/env python3
"""
panel_tabelle.py - die Produktliste im Hauptfenster.

Eine Zeile je Produkt, daneben die Staende in der Reihenfolge, die eine
Version durchlaeuft: beim Hersteller, lokal, im Repository auf dem
Server, auf dem Depot, in dist/. Zwischen je zwei Staenden eine schmale
Spalte mit einem farbigen Zeichen, wie sie zueinander stehen.

Die Tabelle haelt ihren Zustand selbst - den abgefragten Serverstand, die
Sortierung, die Pfeilbilder. Das Fenster sagt ihr nur, wann sie sich neu
einlesen soll, und fragt sie nach der Auswahl.

Womit verglichen wird und was dabei herauskommt, steht in panel_stand.py.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp                       # noqa: E402
import panel_bausteine as bausteine  # noqa: E402
import panel_stand as stand          # noqa: E402


# immer am rechten Rand (Layout "side right") - dafuer der eigene Stil in
# mittiges_ueberschriften_layout(). Und Bild und Text teilen sich dann
# denselben Platz; der Sortierpfeil ist deshalb Teil des Bildes.
PFEIL_ZEICHEN = "\u21d4"
PFEIL_PFAD = ('<path d="M7 2 L2 7 L7 12 M17 2 L22 7 L17 12 M4 5 H20 M4 9 H20" '
              'fill="none" stroke="#202020" stroke-width="1.8" '
              'stroke-linecap="round" stroke-linejoin="round"/>')
# Wie das Zeichen hinter den anderen Ueberschriften: ▲ aufsteigend, ▼ absteigend.
SORTIER_PFAD = {None: "",
                "auf": '<path d="M29 10 L32.5 4 L36 10 Z" fill="#202020"/>',
                "ab": '<path d="M29 4 L36 4 L32.5 10 Z" fill="#202020"/>'}
VERGLEICH_STIL = "Vergleich.Treeview"


def pfeil_bilder(widget):
    """
    Die Doppelpfeile als Bilder in Bildschirmgroesse, je Sortierrichtung
    (None, "auf", "ab") eines - oder None ohne SVG-Unterstuetzung.
    """
    import tkinter
    faktor = widget.winfo_fpixels("1i") / 96.0
    bilder = {}
    try:
        for richtung, sortierung in SORTIER_PFAD.items():
            breite = 24 if richtung is None else 38
            bilder[richtung] = tkinter.PhotoImage(
                master=widget, format="svg",
                data=('<svg xmlns="http://www.w3.org/2000/svg" width="{0}" height="{1}" '
                      'viewBox="0 0 {2} 14">{3}{4}</svg>').format(
                          round(breite * 0.85 * faktor), round(12 * faktor), breite,
                          PFEIL_PFAD, sortierung))
    except tkinter.TclError:
        return None
    return bilder


def mittiges_ueberschriften_layout(style):
    """
    Der Stil VERGLEICH_STIL: wie Treeview, nur steht ein Bild in der
    Spaltenueberschrift mittig statt am rechten Rand. Ueberschriften mit
    Text sehen unveraendert aus - das Bild-Element ist bei ihnen leer.
    """
    style.layout(VERGLEICH_STIL + ".Heading", [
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
SPALTEN = ("type", "hersteller", "hersteller_lokal", "version",
           "lokal_server", "server", "server_depot",
           "depot", "server_dist", "dist", "installer", "probe")
# Die schmalen Vergleichsspalten zeigen in der Ueberschrift einen
# Doppelpfeil wie U+21D4 - siehe PFEIL_SVG. server_dist vergleicht dabei
# Server gegen dist/, nicht Depot gegen dist/ - siehe V_SPALTEN.
UEBERSCHRIFTEN = {
    "type": "Typ", "hersteller": "Version Hersteller", "hersteller_lokal": "",
    "version": "Version lokal", "lokal_server": "",
    "server": "Version Server", "server_depot": "", "depot": "Version Depot",
    "server_dist": "",
    "dist": "Version dist/", "installer": "Installer", "probe": "probe.json",
}
BREITEN = {"type": 85, "hersteller": 120, "hersteller_lokal": 34,
          "version": 120, "lokal_server": 34, "server": 120,
          "server_depot": 34, "depot": 120, "server_dist": 34, "dist": 120,
          "installer": 85,
          "probe": 85}


class Produkttabelle:
    """
    Die Produktliste als eigenes Ding.

    bei_auswahl laeuft, sobald sich die Markierung aendert - das Fenster
    graut danach die Schaltflaechen aus, die fuer die Auswahl nicht
    taugen. Der Rueckruf wird als Lambda hereingereicht, weil er im
    Fenster erst spaeter entsteht.
    """

    def __init__(self, eltern, bei_auswahl):
        from tkinter import ttk

        self.bei_auswahl = bei_auswahl
        # Serverstand: opsi-Produkt-ID -> Eintrag aus depot-list.py.
        # Bleibt leer, bis "Serverstand abrufen" gelaufen ist - das Panel
        # soll ohne Serververbindung uneingeschraenkt benutzbar sein.
        self.server = {}
        # Was per Hochladen im Repository auf dem Server liegt.
        self.home = {}
        self.abgefragt = False
        self.praefix = stand.product_prefix()
        # Sortierung der Liste: (Spalte, absteigend). "#0" ist die
        # Namensspalte des Baums.
        self.sortierung = ("#0", False)
        # Eine eigene Kopie: ohne SVG-Unterstuetzung wird das Pfeilzeichen
        # unten in die Ueberschriften der Vergleichsspalten geschrieben.
        self.ueberschriften = dict(UEBERSCHRIFTEN)
        self.pfeile = pfeil_bilder(eltern.winfo_toplevel())
        if self.pfeile is not None:
            mittiges_ueberschriften_layout(ttk.Style())
        self.baum = ttk.Treeview(
            eltern, columns=SPALTEN, selectmode="extended", height=9,
            style=VERGLEICH_STIL if self.pfeile else "Treeview")
        self.baum.heading("#0", text="Produkt")
        self.baum.column("#0", width=180, anchor="w")
        for name in SPALTEN:
            self.baum.heading(name, text=self.ueberschriften[name])
            self.baum.column(name, width=BREITEN[name], anchor="w")
        scroll = ttk.Scrollbar(eltern, orient="vertical", command=self.baum.yview)
        self.gitter = bausteine.Gitternetz(self.baum)
        self.baum.configure(yscrollcommand=lambda *a: (scroll.set(*a), self.gitter.planen()))
        self.baum.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.baum.tag_configure("stale", foreground="#b06000")
        self.baum.tag_configure("missing", foreground="#a00000")
        self.baum.tag_configure("nur_server", foreground="#606060")
        for _spalte in stand.V_SPALTEN:
            self.baum.column(_spalte, anchor="center")
        for _spalte in stand.V_SPALTEN:
            if self.pfeile is not None:
                self.baum.heading(_spalte, image=self.pfeile[None])
            else:
                self.ueberschriften[_spalte] = PFEIL_ZEICHEN
                self.baum.heading(_spalte, text=PFEIL_ZEICHEN)
        for _tag, _farbe in (("v_gleich", "#1a7f37"), ("v_neuer", "#d97706"),
                             ("v_bauen", "#d97706"),
                             ("v_aelter", "#c62828"), ("v_fehlt", "#c62828")):
            self.baum.tag_configure(_tag, foreground=_farbe,
                                    font=("Segoe UI", 11, "bold"))

        self.baum.bind("<<TreeviewSelect>>", lambda _e: self.bei_auswahl())
        self.baum.bind("<Control-a>", self.alles_markieren)
        self.baum.bind("<Control-A>", self.alles_markieren)
        # Klick auf eine Ueberschrift sortiert danach.
        self.baum.heading("#0", command=lambda: self.sortiere("#0"))
        for _name in SPALTEN:
            self.baum.heading(_name, command=lambda s=_name: self.sortiere(s))

    def _zelle_faerben(self, iid, spalte, tag):
        """
        Faerbt eine einzelne Zelle - das Zeichen in einer Vergleichsspalte.
        Einzelne Zellen kann erst Tk 9 gestalten ("tag cell", TIP 552); mit
        aelterem Tk bleibt das Zeichen ungefaerbt.
        """
        import tkinter
        try:
            self.baum.tk.call(self.baum, "tag", "cell", "add", tag, [(iid, spalte)])
        except tkinter.TclError:
            pass

    def alles_markieren(self, _ereignis=None):
        """Markiert alle sichtbaren Zeilen (Strg+A)."""
        alle = self.baum.get_children("")
        if alle:
            self.baum.selection_set(alle)
        self.bei_auswahl()
        return "break"

    def aktualisieren(self):
        """Liest products/ neu ein und baut die Liste auf."""
        selected = set(self.baum.selection())
        self.baum.delete(*self.baum.get_children())
        server = self.server
        home = self.home
        abgefragt = self.abgefragt
        gesehen = set()
        try:
            dist_dir = stand.dist_verzeichnis(ofwhttp.load_config())
        except Exception:  # noqa: BLE001 - ohne config.toml gilt dist/
            dist_dir = stand.dist_verzeichnis()

        for product_id in stand.list_products():
            info = stand.product_status(product_id, dist_dir)
            opsi_id = self.praefix + product_id
            eintrag = server.get(opsi_id)
            hochgeladen = home.get(opsi_id)
            gesehen.add(opsi_id)

            # Produkt- und Paketversion, in derselben Form in allen
            # Versionsspalten. Ist die lokale Produktversion unbekannt,
            # bleibt es beim "-": ein "?-3" saehe nach mehr Wissen aus, als
            # da ist, und warum, sagt die Spalte probe.json.
            werte = dict(info)
            if info["version"] not in ("", "-"):
                werte["version"] = stand.versionsanzeige(
                    info["version"],
                    "" if info["package"] == "-" else info["package"])

            if hochgeladen:
                werte["server"] = stand.versionsanzeige(
                    hochgeladen.get("version"),
                    hochgeladen.get("package_version")) or "?"
            else:
                werte["server"] = "-" if abgefragt else ""
            if eintrag:
                # "?" heisst: im Depot vorhanden, die Version aber nicht
                # lesbar. Der Grund steht im Protokoll von "Serverstand
                # abrufen".
                werte["depot"] = stand.versionsanzeige(
                    eintrag.get("version"), eintrag.get("package_version")) or "?"
            else:
                werte["depot"] = "-" if abgefragt else ""
            zellen = {}
            for spalte, links, rechts in (("server_depot", "server", "depot"),
                                          ("server_dist", "server", "dist")):
                werte[spalte], zellen[spalte] = stand.vergleich(werte[links], werte[rechts])
            werte["lokal_server"], zellen["lokal_server"] = stand.vergleich_lokal_server(
                werte["version"], werte["server"],
                hochgeladen.get("gebaut") if hochgeladen else None)
            werte["hersteller_lokal"], zellen["hersteller_lokal"] = (
                stand.vergleich_hersteller(werte["hersteller"], werte["version"]))
            tag = stand.zeilen_markierung(info)

            self.baum.insert("", "end", iid=product_id, text=product_id,
                        values=tuple(werte[name] for name in SPALTEN),
                        tags=(tag,) if tag else ())
            for spalte, zelltag in zellen.items():
                if zelltag:
                    self._zelle_faerben(product_id, spalte, zelltag)

        # Produkte, die es nur auf dem Server gibt - auf dem Depot oder im
        # Repository dort.
        for opsi_id in sorted((set(server) | set(home)) - gesehen):
            eintrag = server.get(opsi_id)
            hochgeladen = home.get(opsi_id)
            werte = {name: "" for name in SPALTEN}
            werte["type"] = "nur Server"
            werte["server"] = (stand.versionsanzeige(
                hochgeladen.get("version"), hochgeladen.get("package_version"))
                or "?") if hochgeladen else "-"
            werte["depot"] = (stand.versionsanzeige(
                eintrag.get("version"), eintrag.get("package_version"))
                or "?") if eintrag else "-"
            # Ohne lokales Produkt bleibt der Vergleich lokal/Server leer.
            werte["server_depot"], zelltag = stand.vergleich(werte["server"], werte["depot"])
            self.baum.insert("", "end", iid=stand.NUR_SERVER + opsi_id, text=opsi_id,
                        values=tuple(werte[name] for name in SPALTEN),
                        tags=("nur_server",))
            if zelltag:
                self._zelle_faerben(stand.NUR_SERVER + opsi_id, "server_depot", zelltag)

        for iid in selected:
            if self.baum.exists(iid):
                self.baum.selection_add(iid)
        # Der Baum wird bei jeder Aktualisierung neu aufgebaut, deshalb
        # muss die gewaehlte Sortierung danach erneut angewandt werden.
        self._sortierung_anwenden()
        self.bei_auswahl()

    def _sortierung_anwenden(self):
        spalte, absteigend = self.sortierung
        zeilen = list(self.baum.get_children(""))

        def schluessel(iid):
            wert = self.baum.item(iid, "text") if spalte == "#0" else self.baum.set(iid, spalte)
            return stand.sortier_schluessel(spalte, wert)

        zeilen.sort(key=schluessel, reverse=absteigend)
        for platz, iid in enumerate(zeilen):
            self.baum.move(iid, "", platz)

        # Die Richtung an der Ueberschrift zeigen - sonst raet man, wie
        # der naechste Klick wirkt.
        for name in ("#0",) + SPALTEN:
            if name in stand.V_SPALTEN and self.pfeile is not None:
                richtung = None if name != spalte else ("ab" if absteigend else "auf")
                self.baum.heading(name, image=self.pfeile[richtung])
                continue
            text = "Produkt" if name == "#0" else self.ueberschriften[name]
            if name == spalte:
                text += "  ▼" if absteigend else "  ▲"
            self.baum.heading(name, text=text)

    def sortiere(self, spalte):
        """Erneuter Klick auf dieselbe Spalte dreht die Richtung um."""
        """Erneuter Klick auf dieselbe Spalte dreht die Richtung um."""
        aktuell, absteigend = self.sortierung
        self.sortierung = (spalte,
                               not absteigend if spalte == aktuell else False)
        self._sortierung_anwenden()

    def hinweise(self, status_paar):
        """
        Die Erklaerungen zu Ueberschriften und Vergleichszeichen. Erst
        nach dem Bauen zu haben: sie schreiben auch in die Statuszeile,
        und die entsteht im Fenster weiter unten.
        """
        bausteine.UeberschriftHinweise(self.baum, {
            "#0": "Die Produkt-ID, so wie das Verzeichnis unter products/ heißt. Das "
                  "Präfix aus framework.toml kommt erst beim Bauen dazu. Ein Klick auf "
                  "eine Überschrift sortiert die Liste, ein zweiter kehrt die Reihenfolge um.",
            "type": "Der Installertyp aus product.toml, zum Beispiel msi, inno oder msu. "
                    "„nur Server“ steht bei Produkten, die es nur auf dem Server gibt.",
            "hersteller": "Die Version, die beim Hersteller aktuell ist - zuletzt "
                          "abgefragt von „Versionen prüfen“. Die Spalte bleibt leer, "
                          "solange in product.toml keine [source] checkUrl steht.",
            "hersteller_lokal": "Vergleicht „Version Hersteller“ mit „Version lokal“. "
                                "⯈ heißt: Der Hersteller ist weiter, ein Update steht an. "
                                "✓ heißt: aktuell. Verglichen wird nur die Produktversion, "
                                "denn eine Paketversion kennt der Hersteller nicht.",
            "version": "Produkt- und Paketversion, mit der lokal gebaut würde. Die "
                       "Produktversion stammt aus der Analyse der Installerdatei oder "
                       "aus [source] version, die Paketversion aus [package] version.",
            "lokal_server": "Vergleicht „Version lokal“ mit „Version Server“. ✓ heißt "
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
        }, status_paar, zellen={
            "hersteller_lokal": {
                stand.V_GLEICH[0]: "Das Paket ist auf dem Stand des Herstellers.",
                stand.V_NEUER[0]: "Beim Hersteller gibt es eine neuere Version. „Von URL "
                            "laden“ und „Analysieren“ stehen an.",
                stand.V_AELTER[0]: "Lokal liegt eine neuere Version als beim Hersteller - "
                             "etwa eine Vorabfassung oder eine zurückgezogene Version.",
                "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                     "nicht lesbar ist.",
            },
            "lokal_server": {
                stand.V_GLEICH[0]: "Stimmt mit dem OPSI-Paket auf dem Server überein.",
                stand.V_BAUEN[0]: "Dateien übertragen, aber „Paket bauen“ muss "
                            "noch ausgeführt werden.",
                stand.V_FEHLT[0]: "Paket ist auf dem Server nicht vorhanden.",
                stand.V_NEUER[0]: "Lokal liegt eine neuere Version als auf dem Server. "
                            "„Hochladen“ muss noch ausgeführt werden.",
                stand.V_AELTER[0]: "Auf dem Server liegt eine neuere Version als lokal, etwa "
                             "von einem anderen Rechner hochgeladen.",
                "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                     "nicht lesbar ist.",
            },
            "server_depot": {
                stand.V_GLEICH[0]: "Das Depot hat denselben Stand wie der Server.",
                stand.V_FEHLT[0]: "Das Produkt ist auf dem Depot nicht eingespielt.",
                stand.V_NEUER[0]: "Auf dem Server liegt eine neuere Version als auf dem Depot. "
                            "„Paket bauen“ und „Auf Depot einspielen“ stehen noch aus.",
                stand.V_AELTER[0]: "Auf dem Depot ist eine neuere Version eingespielt, als auf "
                             "dem Server liegt.",
                "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                     "nicht lesbar ist.",
            },
            "server_dist": {
                stand.V_GLEICH[0]: "Das neueste Paket in dist/ entspricht dem "
                             "Stand auf dem Server.",
                stand.V_FEHLT[0]: "In dist/ liegt kein Paket dieses Produkts.",
                stand.V_NEUER[0]: "Auf dem Server liegt eine neuere Version als in dist/. "
                            "„Paket bauen“ und „Paket abholen“ stehen noch aus.",
                stand.V_AELTER[0]: "In dist/ liegt eine neuere Version, als auf dem Server liegt.",
                "?": "Die Versionen lassen sich nicht vergleichen, weil eine davon "
                     "nicht lesbar ist.",
            },
        })

    # --- Was das Fenster von der Auswahl wissen will -----------------

    def auswahl(self):
        """Nur die lokal vorhandenen Produkte der Auswahl."""
        return [iid for iid in self.baum.selection()
                if not iid.startswith(stand.NUR_SERVER)]

    def auswahl_mit_server(self):
        """
        Alle ausgewaehlten Produkte, auch die, die es nur auf dem Server
        gibt - ohne das Praefix, das solche Zeilen im Baum tragen. Nur
        das Loeschen auf dem Server braucht sie.
        """
        return [iid.replace(stand.NUR_SERVER, "")
                for iid in self.baum.selection()]

    def nur_server_ausgewaehlt(self):
        """True, wenn ausgewaehlt wurde, aber ausschliesslich Server-Zeilen."""
        auswahl = self.baum.selection()
        return bool(auswahl) and all(iid.startswith(stand.NUR_SERVER)
                                     for iid in auswahl)

    def setze_serverstand(self, produkte, hochgeladen):
        """Das Ergebnis von "Serverstand abrufen" uebernehmen."""
        self.server = {p["id"]: p for p in produkte}
        self.home = {h["id"]: h for h in hochgeladen}
        self.abgefragt = True
