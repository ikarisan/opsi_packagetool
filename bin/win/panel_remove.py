#!/usr/bin/env python3
"""
panel_remove.py - das Fenster zum Entfernen eines Produkts vom Server.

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

import panel_widgets as widgets_mod  # noqa: E402


def human_size(byte):
    """Bytes als kurze Zahl. Fuer die Auflistung im Loeschfenster."""
    number = float(byte or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if number < 1024 or unit == "GB":
            if unit == "B":
                return "%d B" % int(number)
            return "%.1f %s" % (number, unit)
        number /= 1024
    return ""


KIND_LABEL = {
    "quelle": "Quelle auf dem Server",
    "build": "Bauverzeichnis",
    "paket": "Paketdatei",
    "depot": "auf dem Depot",
}


def show_delete(parent, findings):
    """
    Fragt nach, bevor auf dem Server etwas verschwindet.

    Zeigt Posten fuer Posten, was betroffen ist - das ist die eigentliche
    Sicherung. Ein blosses "Wirklich loeschen?" beantwortet man nach dem
    dritten Mal ungelesen; eine Liste mit Pfaden und Groessen nicht.

    Rueckgabe: {"teile": [...], "force": bool} oder None bei Abbruch.
    """
    import tkinter as tk
    from tkinter import ttk

    window = tk.Toplevel(parent)
    window.title("Produkt auf dem Server löschen")
    window.transient(parent)
    window.grab_set()
    window.geometry("820x560")
    frame = ttk.Frame(window, padding=(14, 12))
    frame.pack(fill="both", expand=True)

    result = {"value": None}
    affected = [b for b in findings if b.get("clients") or b.get("client_problem")]

    ttk.Label(frame, font=("Segoe UI", 11, "bold"),
              text="Das wird auf dem Server entfernt").pack(anchor="w")
    ttk.Label(frame, foreground="#555", wraplength=780, justify="left",
              text="Auf diesem Rechner bleibt alles unberührt. Was hier "
                   "verschwindet, lässt sich nur durch erneutes Hochladen "
                   "und Bauen wiederherstellen — der Depot-Eintrag nicht "
                   "einmal dadurch.").pack(anchor="w", pady=(2, 10))

    # --- Auflistung ----------------------------------------------------
    items = ttk.Treeview(frame, columns=("art", "groesse"), height=11)
    items.heading("#0", text="Produkt / Pfad")
    items.heading("art", text="Was")
    items.heading("groesse", text="Größe")
    items.column("#0", width=520, anchor="w")
    items.column("art", width=150, anchor="w")
    items.column("groesse", width=90, anchor="e")
    items.pack(fill="both", expand=True)

    total = 0
    for finding in findings:
        node = items.insert("", "end", text=finding["product"],
                              values=("", ""), open=True)
        if not finding["entries"]:
            items.insert(node, "end", text="(nichts gefunden)",
                         values=("", ""))
        for part in finding["entries"]:
            total += part.get("size") or 0
            items.insert(node, "end", text=part["path"],
                         values=(KIND_LABEL.get(part["kind"], part["kind"]),
                                 human_size(part.get("size"))))

    ttk.Label(frame, foreground="#555",
              text="Zusammen " + human_size(total)).pack(
        anchor="e", pady=(4, 0))

    # --- Umfang --------------------------------------------------------
    scope = ttk.LabelFrame(frame, text="Umfang", padding=8)
    scope.pack(fill="x", pady=(10, 0))
    depot_var = tk.BooleanVar(value=True)
    files_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(scope, variable=depot_var,
                    text="Vom opsi-Depot entfernen "
                         "(opsi-package-manager -r)").pack(anchor="w")
    ttk.Checkbutton(scope, variable=files_var,
                    text="Dateien im Serververzeichnis entfernen "
                         "(products/, build/, dist/)").pack(anchor="w")

    # --- Clients -------------------------------------------------------
    force_var = tk.BooleanVar(value=False)
    if affected:
        warning = ttk.LabelFrame(frame, text="Achtung", padding=8)
        warning.pack(fill="x", pady=(10, 0))
        lines = []
        for finding in affected:
            if finding.get("client_problem"):
                lines.append(finding["product"] + ": Zahl der Clients nicht "
                              "ermittelbar (" + finding["client_problem"] + ")")
            else:
                names = ", ".join(finding.get("client_names") or [])
                more = ""
                if finding["clients"] > len(finding.get("client_names") or []):
                    more = " und weitere"
                lines.append(
                    "%s: %d Client(s) haben es installiert%s"
                    % (finding["product"], finding["clients"],
                       (" - " + names + more) if names else ""))
        ttk.Label(warning, foreground="#8a1f1f", wraplength=760,
                  justify="left", text="\n".join(lines)).pack(anchor="w")
        ttk.Label(warning, wraplength=760, justify="left", foreground="#555",
                  text="Wird das Produkt jetzt vom Depot genommen, bleiben "
                       "diese Rechner darauf sitzen: die Datensätze bleiben "
                       "stehen, das Produkt ist weg, und damit lässt sich "
                       "dort kein 'uninstall' mehr setzen. Der saubere Weg "
                       "ist, es erst überall zu deinstallieren.").pack(
            anchor="w", pady=(4, 4))
        ttk.Checkbutton(
            warning, variable=force_var,
            text="Das ist mir bewusst — trotzdem vom Depot entfernen").pack(
            anchor="w")

    # --- Knoepfe -------------------------------------------------------
    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=(12, 0))

    def delete():
        parts = []
        if depot_var.get():
            parts.append("depot")
        if files_var.get():
            parts.append("files")
        result["value"] = {"parts": parts, "force": bool(force_var.get())}
        window.destroy()

    def cancel():
        result["value"] = None
        window.destroy()

    delete_button = ttk.Button(buttons, text="Löschen", command=delete)
    delete_button.pack(side="right")
    ttk.Button(buttons, text="Abbrechen", command=cancel).pack(
        side="right", padx=(0, 8))

    def check(*_e):
        """Nichts ausgewaehlt oder Clients betroffen und nicht bestaetigt."""
        something = depot_var.get() or files_var.get()
        locked = bool(affected) and depot_var.get() and not force_var.get()
        delete_button.configure(
            state="normal" if (something and not locked) else "disabled")

    for var in (depot_var, files_var, force_var):
        var.trace_add("write", check)
    check()

    window.bind("<Escape>", lambda _e: cancel())
    window.protocol("WM_DELETE_WINDOW", cancel)
    parent.wait_window(window)
    return result["value"]
