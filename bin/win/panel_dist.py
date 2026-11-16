#!/usr/bin/env python3
"""Vorschau und Bereinigung alter lokaler opsi-Pakete."""

import functools
import os
import re
import stat
from dataclasses import dataclass

import panel_remove
import panel_status as status


_PRODUCT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_VERSION = re.compile(r"^([A-Za-z0-9.]{1,32})-(\d+)$")
_SUFFIXES = (".opsi", ".opsi.md5", ".opsi.zsync")


@dataclass(frozen=True)
class CleanupPlan:
    directory: str
    files: tuple
    warnings: tuple
    snapshot: tuple

    @property
    def total_bytes(self):
        return sum(size for _, size in self.files)


def _snapshot(directory):
    root = os.stat(directory)
    entries = []
    with os.scandir(directory) as scan_entries:
        for entry in scan_entries:
            if not entry.name.endswith(_SUFFIXES):
                continue
            info = os.stat(entry.path, follow_symlinks=False)
            entries.append((entry.name, info.st_mode, info.st_size,
                            info.st_mtime_ns, info.st_ino))
    return (os.path.realpath(directory), root.st_dev, root.st_ino,
            tuple(sorted(entries)))


def _compare(left, right):
    result = status.compare_versions(left[1], right[1])
    return result or (left[2] > right[2]) - (left[2] < right[2])


def scan(directory):
    snapshot = _snapshot(directory)
    entries = {item[0]: item for item in snapshot[3]}
    products = {}
    blocked = set()
    warnings = []
    for name, mode, size, _mtime, _ino in snapshot[3]:
        if not name.endswith(".opsi"):
            continue
        core = name[:-len(".opsi")]
        if "_" not in core:
            warnings.append("Nicht zuordenbare Paketdatei: " + name)
            continue
        product, version = core.rsplit("_", 1)
        if not _PRODUCT.fullmatch(product):
            warnings.append("Nicht zuordenbare Paketdatei: " + name)
            continue
        key = product.lower()
        match = _VERSION.fullmatch(version)
        if not match or not stat.S_ISREG(mode):
            blocked.add(key)
            warnings.append("Nicht vergleichbares Paket, Produkt bleibt unverändert: " + name)
            continue
        products.setdefault(key, []).append((name, match.group(1), int(match.group(2))))

    files = []
    for product, packages in sorted(products.items()):
        if product in blocked:
            continue
        newest = max(packages, key=functools.cmp_to_key(_compare))
        for package in packages:
            if _compare(package, newest) >= 0:
                continue
            for name in (package[0], package[0] + ".md5", package[0] + ".zsync"):
                item = entries.get(name)
                if item and stat.S_ISREG(item[1]):
                    files.append((name, item[2]))
                elif item:
                    warnings.append("Keine reguläre Datei, bleibt erhalten: " + name)
    return CleanupPlan(os.path.abspath(directory), tuple(sorted(files)),
                       tuple(warnings), snapshot)


def run_cleanup(directory, confirm, log, cancelled=lambda: False):
    plan = scan(directory)
    log("--- Lokalen Dist-Ordner aufräumen: " + plan.directory)
    for warning in plan.warnings:
        log("WARNUNG: " + warning)
    if not plan.files:
        log("Keine alten Paketdateien zum Löschen gefunden.")
        return
    if cancelled() or not confirm(plan) or cancelled():
        log("Abgebrochen - es wurde nichts entfernt.")
        return
    if _snapshot(plan.directory) != plan.snapshot:
        raise OSError("Der Dist-Ordner hat sich seit der Vorschau verändert; "
                      "bitte erneut aufräumen.")
    original = {item[0]: item for item in plan.snapshot[3]}
    count = 0
    for name, _size in plan.files:
        if cancelled():
            log("Abgebrochen - bereits gelöscht: {0} Datei(en).".format(count))
            return
        path = os.path.join(plan.directory, name)
        info = os.stat(path, follow_symlinks=False)
        current = (name, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ino)
        if current != original[name]:
            raise OSError("Datei hat sich seit der Vorschau verändert: " + name)
        try:
            os.remove(path)
        except OSError as exc:
            raise OSError("Löschen von {0} fehlgeschlagen (bereits gelöscht: {1}): {2}"
                          .format(name, count, exc)) from exc
        count += 1
        log("  Gelöscht: " + name)
    log("Fertig: {0} Datei(en) gelöscht.".format(count))


def show_preview(parent, plan):
    import tkinter as tk
    from tkinter import scrolledtext, ttk

    window = tk.Toplevel(parent)
    window.title("Dist-Ordner aufräumen")
    window.transient(parent)
    window.grab_set()
    window.geometry("820x500")
    frame = ttk.Frame(window, padding=12)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Diese lokalen Dateien werden gelöscht:",
              font=("Segoe UI", 11, "bold")).pack(anchor="w")
    ttk.Label(frame, text=plan.directory, wraplength=780).pack(anchor="w", pady=(4, 8))
    listing = scrolledtext.ScrolledText(frame, wrap="none", height=15)
    listing.pack(fill="both", expand=True)
    horizontal = ttk.Scrollbar(frame, orient="horizontal", command=listing.xview)
    horizontal.pack(fill="x")
    listing.configure(xscrollcommand=horizontal.set)
    for name, size in plan.files:
        listing.insert("end", "{0}  ({1})\n".format(name, panel_remove.human_size(size)))
    listing.configure(state="disabled")
    ttk.Label(frame, text="{0} Datei(en), zusammen {1}".format(
        len(plan.files), panel_remove.human_size(plan.total_bytes))).pack(anchor="e", pady=6)
    result = {"confirmed": False}
    buttons = ttk.Frame(frame)
    buttons.pack(fill="x")

    def close(confirmed=False):
        result["confirmed"] = confirmed
        window.destroy()

    ttk.Button(buttons, text="Löschen", command=lambda: close(True)).pack(side="right")
    ttk.Button(buttons, text="Abbrechen", command=close).pack(side="right", padx=(0, 8))
    window.bind("<Escape>", lambda _event: close())
    window.protocol("WM_DELETE_WINDOW", close)
    parent.wait_window(window)
    return result["confirmed"]
