"""
Jeder Knopf und jeder Menuepunkt des Hauptfensters einmal ausgeloest.

Die Rueckrufe in opsi_panel.py sind verschachtelte Funktionen in run_gui()
und sonst durch keinen Test erreichbar. Genau dort lag einmal ein Fehler,
der erst im Fenster auffiel (UnboundLocalError in start()). Dieser Test baut
das Fenster kopflos auf, loest alles aus und haelt fest, was scheitert.

Nichts verlaesst diesen Rechner und nichts beruehrt das echte Repository:

  * gearbeitet wird in einem Wegwerf-Repository - alle Module zeigen mit
    ROOT dorthin, auch die Konfiguration (keine echte config.toml);
  * Runner ist eine Attrappe, transport.Server wirft sofort;
  * Sockets und Unterprozesse sind gesperrt - kein HTTP, kein ssh, kein wsl;
  * Dateiauswahl und Rueckfragen antworten sofort mit "Abbrechen".

Die Hintergrundfaeden laufen wirklich: Seit dem Auftragsmodell
(env.begin/env.start) haengt das Freigeben eines Auftrags daran, dass sein
Faden endet. Nach jedem Klick wird deshalb so lange die Tk-Schleife
bedient, bis kein Auftragsfaden mehr laeuft.

    python -m unittest tests.test_panel_buttons
"""

import importlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
WIN = os.path.join(REPO, "bin", "win")
BUILD = os.path.join(REPO, "bin", "build")

PRODUCT = """[product]
id = "demo"
name = "Demo"
description = "Wegwerfprodukt fuer den Knopftest"

[package]
version = 1

[source]
installer = "files/demo-x64.msi"
type = "msi"
version = "1.0"

[detect]
displayName = "Demo*"
"""

FRAMEWORK = """[framework]
name = "opsi-Paketbau"
version = "0.0.0"

[products]
prefix = "test_"

[depot]
path = "/var/lib/opsi/depot"
"""

# So lange darf ein Auftragsfaden nach einem Klick brauchen. Alles nach
# aussen scheitert sofort; die Zeit braucht nur das Bedienen der Schleife.
SETTLE_SECONDS = 15


def _blocked(*_args, **_kwargs):
    raise OSError("Im Knopftest gesperrt: kein Netz, kein Unterprozess.")


class PanelButtonsTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            import tkinter
            probe = tkinter.Tk()
            probe.destroy()
        except Exception as exc:  # noqa: BLE001 - ohne Bildschirm kein Fenster
            raise unittest.SkipTest("kein Tk verfuegbar: " + str(exc))

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ofw-knopftest-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for rel, text in (("framework.toml", FRAMEWORK),
                          ("products/demo/product.toml", PRODUCT),
                          ("products/demo/files/demo-x64.msi", "keine echte MSI"),
                          ("dist/test_demo_1.0-1.opsi", "altes Paket"),
                          ("dist/test_demo_2.0-1.opsi", "neues Paket")):
            path = os.path.join(self.tmp, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        os.makedirs(os.path.join(self.tmp, "logs"))
        # Das Produkte-Repo verlangt ein neueres Framework: der Start muss es sagen.
        with open(os.path.join(self.tmp, "products", "products.toml"), "w",
                  encoding="utf-8", newline="\n") as handle:
            handle.write('[products]\nrequires_framework = "99.0.0"\n')
        self.errors = []
        self.messages = []
        self.patches = []

    # ----------------------------------------------------------------- Aufbau

    def patch(self, target, attribute, value):
        patcher = mock.patch.object(target, attribute, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def isolate(self):
        """Alles abklemmen, was nach aussen wirkt, und das Panel laden."""
        for path in (WIN, BUILD):
            if path not in sys.path:
                sys.path.insert(0, path)
        # Netz und Unterprozesse zuerst - noch bevor ein Modul etwas startet.
        self.patch(socket.socket, "connect", _blocked)
        self.patch(socket, "create_connection", _blocked)
        self.patch(subprocess, "Popen", _blocked)
        if hasattr(os, "startfile"):
            self.patch(os, "startfile", lambda *_a, **_k: None)

        import tkinter as tk
        from tkinter import filedialog, messagebox
        self.tk = tk
        opsi_panel = importlib.import_module("opsi_panel")
        runner_mod = importlib.import_module("panel_runner")
        transport = importlib.import_module("transport")
        ofwhttp = importlib.import_module("ofwhttp")
        panel_dist = importlib.import_module("panel_dist")

        # Jedes Modul, das ins echte Repository zeigt, zeigt jetzt ins
        # Wegwerf-Repository. Die echte config.toml bleibt ungelesen.
        for module in list(sys.modules.values()):
            if getattr(module, "ROOT", None) == REPO:
                self.patch(module, "ROOT", self.tmp)
        self.patch(ofwhttp, "CONFIG_PATH",
                   os.path.join(self.tmp, "bin", "win", "config.toml"))

        test = self

        class FakeFlag:
            def is_set(self):
                return False

            def set(self):
                pass

            def clear(self):
                pass

        class FakeRunner:
            server_may_have_changed = False

            def __init__(self, *_a, **_k):
                test.messages.append(("Runner.neu",))
                self.stop_flag = FakeFlag()
                self.config = {}

            def run(self, products, steps):
                test.messages.append(("Runner.run", list(products), list(steps)))
                return [], []

            def server(self, *_a, **_k):
                raise RuntimeError("Attrappe: kein Server")

        self.patch(runner_mod, "Runner", FakeRunner)
        self.patch(transport, "Server", _blocked)
        self.patch(panel_dist, "show_preview", lambda _root, plan:
                   test.messages.append(("dist_preview", plan.files)) or False)

        def answer(kind, default):
            def reply(*args, **_kwargs):
                title = str(args[0]) if args else ""
                test.messages.append((kind, title))
                if kind == "showerror" and title == "Fehler im Fenster":
                    test.errors.append(("Tk-Rueckruf", str(args[1:2])))
                return default
            return reply

        for name, default in (("showinfo", "ok"), ("showwarning", "ok"),
                              ("showerror", "ok"), ("askyesno", False),
                              ("askokcancel", False), ("askyesnocancel", None)):
            self.patch(messagebox, name, answer(name, default))
        for name, default in (("asksaveasfilename", ""), ("askopenfilename", ""),
                              ("askopenfilenames", ()), ("askdirectory", "")):
            self.patch(filedialog, name, lambda *_a, _d=default, **_k: _d)

        # Das Fenster bleibt unsichtbar, und run_gui() kehrt zurueck, statt
        # in der Tk-Schleife zu bleiben - die bedient dieser Test selbst.
        self.roots = []
        original_init = tk.Tk.__init__

        def init(window, *args, **kwargs):
            original_init(window, *args, **kwargs)
            window.withdraw()
            test.roots.append(window)

        self.patch(tk.Tk, "__init__", init)
        self.patch(tk.Misc, "mainloop", lambda *_a, **_k: None)
        self.patch(tk.Misc, "wait_window", lambda *_a, **_k: None)
        self.patch(tk.Misc, "wait_visibility", lambda *_a, **_k: None)
        self.patch(tk.Misc, "grab_set", lambda *_a, **_k: None)
        return opsi_panel

    # --------------------------------------------------------------- Bedienen

    def settle(self, root):
        """Die Tk-Schleife bedienen, bis kein Auftragsfaden mehr laeuft."""
        deadline = time.monotonic() + SETTLE_SECONDS
        quiet = 0
        while time.monotonic() < deadline:
            try:
                root.update()
            except self.tk.TclError:
                return True
            busy = [t for t in threading.enumerate()
                    if t is not threading.main_thread() and t.is_alive()
                    and not t.name.startswith(("pydevd", "asyncio"))]
            quiet = 0 if busy else quiet + 1
            # Ein paar Runden ohne Faden: auch das "done" ist verarbeitet.
            if quiet >= 15:
                return True
            time.sleep(0.02)
        return False

    def close_dialogs(self, root):
        for child in root.winfo_children():
            if isinstance(child, self.tk.Toplevel):
                try:
                    child.destroy()
                except self.tk.TclError:
                    pass

    def press(self, root, label, action):
        try:
            action()
        except Exception:  # noqa: BLE001 - genau das wird gesucht
            self.errors.append((label, traceback.format_exc().splitlines()[-1]))
        if not self.settle(root):
            self.errors.append((label, "Auftrag nach {0} s nicht beendet".format(
                SETTLE_SECONDS)))
        self.close_dialogs(root)
        self.settle(root)

    def buttons(self, widget):
        found = []
        for child in widget.winfo_children():
            if child.winfo_class() in ("TButton", "Button", "TCheckbutton", "Checkbutton"):
                found.append(child)
            found.extend(self.buttons(child))
        return found

    def menu_entries(self, root, menu, path=""):
        found = []
        last = menu.index("end")
        for index in range(0 if last is None else last + 1):
            kind = menu.type(index)
            if kind not in ("cascade", "command", "checkbutton", "radiobutton"):
                continue          # Trennlinie, Abreisskante
            label = path + "/" + str(menu.entrycget(index, "label"))
            if kind == "cascade":
                found.extend(self.menu_entries(
                    root, root.nametowidget(menu.entrycget(index, "menu")), label))
            elif kind in ("command", "checkbutton", "radiobutton"):
                found.append((label, menu, index))
        return found

    def select_demo(self, root):
        """Das Wegwerfprodukt auswaehlen, damit die Schritte etwas zu tun haben."""
        for child in self.all_widgets(root):
            if child.winfo_class() == "Treeview":
                items = [i for i in child.get_children("") if "demo" in str(i)]
                if items:
                    child.selection_set(items)
                    return True
        return False

    def all_widgets(self, widget):
        for child in widget.winfo_children():
            yield child
            yield from self.all_widgets(child)

    # ------------------------------------------------------------------- Test

    def test_jeder_knopf_und_menuepunkt_laeuft_durch(self):
        opsi_panel = self.isolate()
        try:
            opsi_panel.run_gui()
        except Exception:  # noqa: BLE001
            self.fail("run_gui: " + traceback.format_exc())
        self.assertTrue(self.roots, "Es wurde kein Fenster aufgebaut.")
        root = self.roots[0]

        def close_root():
            if root.winfo_exists():
                for after_id in root.tk.call("after", "info"):
                    root.after_cancel(after_id)
                root.destroy()

        self.addCleanup(close_root)
        self.assertTrue(self.settle(root), "Ein Auftrag beim Start endet nicht.")
        # Der Server kann in einem anderen Netz liegen: Versionspruefung und
        # Download laufen dort, wo er nicht erreichbar ist. Der Werkzeug-
        # abgleich beginnt deshalb erst mit der ersten Serverarbeit - beim Start
        # darf noch kein Runner angelegt worden sein.
        self.assertEqual([entry for entry in self.messages if entry[0] == "Runner.neu"], [],
                         "Der Start hat einen Runner angelegt und damit den Server angerufen.")
        # Der Start sagt, dass die Produkte ein neueres Framework verlangen (products.toml).
        start_log = "".join(widget.get("1.0", "end") for widget in self.all_widgets(root)
                            if widget.winfo_class() == "Text")
        self.assertIn("verlangen Framework 99.0.0", start_log)
        self.assertTrue(self.select_demo(root), "Das Wegwerfprodukt fehlt in der Liste.")

        buttons = self.buttons(root)
        for button in buttons:
            label = "Knopf " + str(button.cget("text"))
            if "disabled" in button.state():
                continue
            self.press(root, label, button.invoke)

        entries = []
        menubar = root.nametowidget(root.cget("menu")) if root.cget("menu") else None
        if menubar is not None:
            entries = self.menu_entries(root, menubar)
        for label, menu, index in entries:
            if label.endswith("/Beenden"):
                continue          # schliesst das Fenster, das noch gebraucht wird
            if menu.entrycget(index, "state") == "disabled":
                continue
            self.press(root, "Menue " + label, lambda m=menu, i=index: m.invoke(i))

        # Menueknoepfe ("Ausstehendes"): ihre Eintraege entstehen erst beim
        # Aufklappen (postcommand) - also erst das, dann jeden ausloesen.
        menu_buttons = [widget for widget in self.all_widgets(root)
                        if widget.winfo_class() == "TMenubutton"]
        for button in menu_buttons:
            menu = root.nametowidget(button.cget("menu"))
            if str(menu.cget("postcommand")):
                root.tk.eval(menu.cget("postcommand"))
            for label, sub, index in self.menu_entries(root, menu, "/" + str(button.cget("text"))):
                if sub.entrycget(index, "state") == "disabled":
                    continue
                self.press(root, "Menueknopf " + label, lambda m=sub, i=index: m.invoke(i))
        self.assertTrue(menu_buttons, "Der Menueknopf Ausstehendes fehlt.")

        # Damit eine kaputte Erkennung nicht still nichts prueft. Gezaehlt
        # am 17.10.2026: 19 Knoepfe, 15 Menuepunkte.
        self.assertGreaterEqual(len(buttons), 15, "zu wenige Knoepfe gefunden")
        self.assertGreaterEqual(len(entries), 12, "zu wenige Menuepunkte gefunden")
        self.assertIn("/Client/Dist-Ordner aufräumen ...", [label for label, _, _ in entries])
        previews = [entry[1] for entry in self.messages if entry[0] == "dist_preview"]
        self.assertEqual(previews, [(("test_demo_1.0-1.opsi", len("altes Paket")),)])
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "dist", "test_demo_1.0-1.opsi")))
        self.assertEqual(self.errors, [], "\n".join(
            "{0}: {1}".format(*error) for error in self.errors))

        # Die Schritte kamen wirklich bis zum Runner. Bliebe ein Auftrag
        # haengen, lehnte das Panel jeden weiteren mit "Es laeuft bereits
        # eine Aufgabe" ab - und der Test klickte nur noch ins Leere.
        steps = [entry[2] for entry in self.messages if entry[0] == "Runner.run"]
        for step in ("probe", "sync", "build", "publish", "retrieve"):
            self.assertIn([step], steps)
        log = "".join(widget.get("1.0", "end") for widget in self.all_widgets(root)
                      if widget.winfo_class() == "Text")
        self.assertNotIn("Es läuft bereits eine Aufgabe", log)
        self.assertNotIn("Fremde oder veraltete Abschlussmeldung", log)


if __name__ == "__main__":
    unittest.main()
