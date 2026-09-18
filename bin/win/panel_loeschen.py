#!/usr/bin/env python3
"""
panel_loeschen.py - das Fenster zum Entfernen eines Produkts vom Server.

Das Einzige im Panel, das etwas unwiederbringlich entfernt. Deshalb
zeigt das Fenster erst, WAS gefunden wurde - Depot, Repository,
Arbeitsverzeichnis, jeweils mit Groesse -, und erst danach laesst es
loeschen; die Produkt-ID muss dafuer abgetippt werden.

Gefunden wird auf dem Server von bin/build/product-remove.py; hier steht
nur die Anzeige.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import panel_bausteine as bausteine  # noqa: E402


def menschliche_groesse(byte):
    """Bytes als kurze Zahl. Fuer die Auflistung im Loeschfenster."""
    zahl = float(byte or 0)
    for einheit in ("B", "KB", "MB", "GB"):
        if zahl < 1024 or einheit == "GB":
            if einheit == "B":
                return "%d B" % int(zahl)
            return "%.1f %s" % (zahl, einheit)
        zahl /= 1024
    return ""


ARTBESCHRIFTUNG = {
    "quelle": "Quelle auf dem Server",
    "build": "Bauverzeichnis",
    "paket": "Paketdatei",
    "depot": "auf dem Depot",
}


def zeige_loeschen(parent, befunde):
    """
    Fragt nach, bevor auf dem Server etwas verschwindet.

    Zeigt Posten fuer Posten, was betroffen ist - das ist die eigentliche
    Sicherung. Ein blosses "Wirklich loeschen?" beantwortet man nach dem
    dritten Mal ungelesen; eine Liste mit Pfaden und Groessen nicht.

    Rueckgabe: {"teile": [...], "force": bool} oder None bei Abbruch.
    """
    import tkinter as tk
    from tkinter import ttk

    fenster = tk.Toplevel(parent)
    fenster.title("Produkt auf dem Server löschen")
    fenster.transient(parent)
    fenster.grab_set()
    fenster.geometry("820x560")
    rahmen = ttk.Frame(fenster, padding=(14, 12))
    rahmen.pack(fill="both", expand=True)

    ergebnis = {"wert": None}
    betroffen = [b for b in befunde if b.get("clients") or b.get("client_problem")]

    ttk.Label(rahmen, font=("Segoe UI", 11, "bold"),
              text="Das wird auf dem Server entfernt").pack(anchor="w")
    ttk.Label(rahmen, foreground="#555", wraplength=780, justify="left",
              text="Auf diesem Rechner bleibt alles unberührt. Was hier "
                   "verschwindet, lässt sich nur durch erneutes Hochladen "
                   "und Bauen wiederherstellen — der Depot-Eintrag nicht "
                   "einmal dadurch.").pack(anchor="w", pady=(2, 10))

    # --- Auflistung ----------------------------------------------------
    liste = ttk.Treeview(rahmen, columns=("art", "groesse"), height=11)
    liste.heading("#0", text="Produkt / Pfad")
    liste.heading("art", text="Was")
    liste.heading("groesse", text="Größe")
    liste.column("#0", width=520, anchor="w")
    liste.column("art", width=150, anchor="w")
    liste.column("groesse", width=90, anchor="e")
    liste.pack(fill="both", expand=True)

    gesamt = 0
    for befund in befunde:
        knoten = liste.insert("", "end", text=befund["produkt"],
                              values=("", ""), open=True)
        if not befund["eintraege"]:
            liste.insert(knoten, "end", text="(nichts gefunden)",
                         values=("", ""))
        for teil in befund["eintraege"]:
            gesamt += teil.get("groesse") or 0
            liste.insert(knoten, "end", text=teil["pfad"],
                         values=(ARTBESCHRIFTUNG.get(teil["art"], teil["art"]),
                                 menschliche_groesse(teil.get("groesse"))))

    ttk.Label(rahmen, foreground="#555",
              text="Zusammen " + menschliche_groesse(gesamt)).pack(
        anchor="e", pady=(4, 0))

    # --- Umfang --------------------------------------------------------
    umfang = ttk.LabelFrame(rahmen, text="Umfang", padding=8)
    umfang.pack(fill="x", pady=(10, 0))
    depot_var = tk.BooleanVar(value=True)
    dateien_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(umfang, variable=depot_var,
                    text="Vom opsi-Depot entfernen "
                         "(opsi-package-manager -r)").pack(anchor="w")
    ttk.Checkbutton(umfang, variable=dateien_var,
                    text="Dateien im Serververzeichnis entfernen "
                         "(products/, build/, dist/)").pack(anchor="w")

    # --- Clients -------------------------------------------------------
    force_var = tk.BooleanVar(value=False)
    if betroffen:
        warnung = ttk.LabelFrame(rahmen, text="Achtung", padding=8)
        warnung.pack(fill="x", pady=(10, 0))
        zeilen = []
        for befund in betroffen:
            if befund.get("client_problem"):
                zeilen.append(befund["produkt"] + ": Zahl der Clients nicht "
                              "ermittelbar (" + befund["client_problem"] + ")")
            else:
                namen = ", ".join(befund.get("client_namen") or [])
                mehr = ""
                if befund["clients"] > len(befund.get("client_namen") or []):
                    mehr = " und weitere"
                zeilen.append(
                    "%s: %d Client(s) haben es installiert%s"
                    % (befund["produkt"], befund["clients"],
                       (" - " + namen + mehr) if namen else ""))
        ttk.Label(warnung, foreground="#8a1f1f", wraplength=760,
                  justify="left", text="\n".join(zeilen)).pack(anchor="w")
        ttk.Label(warnung, wraplength=760, justify="left", foreground="#555",
                  text="Wird das Produkt jetzt vom Depot genommen, bleiben "
                       "diese Rechner darauf sitzen: die Datensätze bleiben "
                       "stehen, das Produkt ist weg, und damit lässt sich "
                       "dort kein 'uninstall' mehr setzen. Der saubere Weg "
                       "ist, es erst überall zu deinstallieren.").pack(
            anchor="w", pady=(4, 4))
        ttk.Checkbutton(
            warnung, variable=force_var,
            text="Das ist mir bewusst — trotzdem vom Depot entfernen").pack(
            anchor="w")

    # --- Knoepfe -------------------------------------------------------
    knoepfe = ttk.Frame(rahmen)
    knoepfe.pack(fill="x", pady=(12, 0))

    def loeschen():
        teile = []
        if depot_var.get():
            teile.append("depot")
        if dateien_var.get():
            teile.append("files")
        ergebnis["wert"] = {"teile": teile, "force": bool(force_var.get())}
        fenster.destroy()

    def abbrechen():
        ergebnis["wert"] = None
        fenster.destroy()

    loeschknopf = ttk.Button(knoepfe, text="Löschen", command=loeschen)
    loeschknopf.pack(side="right")
    ttk.Button(knoepfe, text="Abbrechen", command=abbrechen).pack(
        side="right", padx=(0, 8))

    def pruefe(*_e):
        """Nichts ausgewaehlt oder Clients betroffen und nicht bestaetigt."""
        etwas = depot_var.get() or dateien_var.get()
        gesperrt = bool(betroffen) and depot_var.get() and not force_var.get()
        loeschknopf.configure(
            state="normal" if (etwas and not gesperrt) else "disabled")

    for var in (depot_var, dateien_var, force_var):
        var.trace_add("write", pruefe)
    pruefe()

    fenster.bind("<Escape>", lambda _e: abbrechen())
    fenster.protocol("WM_DELETE_WINDOW", abbrechen)
    parent.wait_window(fenster)
    return ergebnis["wert"]
