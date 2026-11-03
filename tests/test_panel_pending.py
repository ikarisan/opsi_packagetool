"""
"Ausstehendes": welche Produkte jede Art erfasst (panel_pending.plan())
und was das Bestaetigungsfenster sagt.

    python -m unittest tests.test_panel_pending
"""

import importlib.util
import os
import sys
import types
import unittest


def _load(name, file):
    # sys.modules-Eintrag: siehe die Erklaerung in test_depot_list.py.
    if name in sys.modules:
        return sys.modules[name]
    path = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', file)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


PENDING = _load('panel_pending', 'panel_pending.py')
STATUS = PENDING.status

NEWER, OLDER = STATUS.V_NEWER[0], STATUS.V_OLDER[0]
SAME, MISSING, BUILD = STATUS.V_SAME[0], STATUS.V_MISSING[0], STATUS.V_BUILD[0]


def row(product, **values):
    """Eine Zeile wie ProductTable.pending_rows: alles gleich, gebaut."""
    data = {"id": product, "marker": "", "built": True, "url": STATUS.D_RESOLVED[0],
            "vendor_local": SAME, "local_server": SAME,
            "server_depot": SAME, "server_dist": SAME}
    data.update(values)
    return data


class PlanTest(unittest.TestCase):

    def plan(self, *rows, server_known=True):
        return PENDING.plan(list(rows), server_known)

    def test_alles_gleich_erfasst_nichts(self):
        result = self.plan(row("a"), row("b"))
        for key in PENDING.STEPS:
            self.assertEqual((result[key]["products"], result[key]["skipped"]), ([], []))

    def test_jede_art_erfasst_ihren_unterschied(self):
        result = self.plan(row("hersteller", vendor_local=NEWER),
                           row("lokal", local_server=NEWER),
                           row("depot", server_depot=NEWER),
                           row("dist", server_dist=NEWER))
        self.assertEqual(result[PENDING.VENDOR]["products"], ["hersteller"])
        self.assertEqual(result[PENDING.LOCAL]["products"], ["lokal"])
        self.assertEqual(result[PENDING.PUBLISH]["products"], ["depot"])
        self.assertEqual(result[PENDING.DIST]["products"], ["dist"])

    def test_rote_dreiecke_werden_nie_angefasst(self):
        result = self.plan(row("a", vendor_local=OLDER, local_server=OLDER,
                               server_depot=OLDER, server_dist=OLDER))
        for key in PENDING.STEPS:
            self.assertEqual((result[key]["products"], result[key]["skipped"]), ([], []))

    def test_auf_dem_depot_fehlend_wird_nicht_erstmals_eingespielt(self):
        result = self.plan(row("neu", server_depot=MISSING))
        self.assertEqual(result[PENDING.PUBLISH]["products"], [])
        self.assertEqual(result[PENDING.PUBLISH]["skipped"],
                         [("neu", PENDING.WHY_NEVER_PUBLISHED)])

    def test_lokal_umfasst_neuer_fehlend_und_nicht_gebaut(self):
        result = self.plan(row("a", local_server=NEWER), row("b", local_server=MISSING),
                           row("c", local_server=BUILD))
        self.assertEqual(result[PENDING.LOCAL]["products"], ["a", "b", "c"])

    def test_lokal_ohne_baufaehige_quellen_wird_ausgenommen(self):
        result = self.plan(row("ohne", local_server=NEWER, marker="missing"),
                           row("alt", local_server=NEWER, marker="stale"))
        self.assertEqual(result[PENDING.LOCAL]["products"], [])
        self.assertEqual(result[PENDING.LOCAL]["skipped"],
                         [("ohne", PENDING.WHY_NO_INSTALLER),
                          ("alt", PENDING.WHY_PROBE_STALE)])

    def test_einspielen_und_abholen_nur_was_gebaut_ist(self):
        # Gebaut ist es nicht: eingespielt oder geholt wuerde das alte Paket.
        result = self.plan(row("offen", server_depot=NEWER, server_dist=NEWER, built=False),
                           row("unklar", server_depot=NEWER, server_dist=MISSING, built=None))
        for key in (PENDING.PUBLISH, PENDING.DIST):
            self.assertEqual(result[key]["products"], [])
            self.assertEqual(result[key]["skipped"],
                             [("offen", PENDING.WHY_NOT_BUILT),
                              ("unklar", PENDING.WHY_BUILD_UNKNOWN)])

    def test_abholen_auch_wenn_dist_leer_ist(self):
        result = self.plan(row("a", server_dist=MISSING))
        self.assertEqual(result[PENDING.DIST]["products"], ["a"])

    def test_herstellerabgleich_nur_wo_von_url_laden_die_aktuelle_datei_holt(self):
        result = self.plan(
            row("fest", vendor_local=NEWER, url=STATUS.D_FIXED[0]),
            row("abgelesen", vendor_local=NEWER, url=STATUS.D_RESOLVED[0]),
            row("versioniert", vendor_local=NEWER, url=STATUS.D_VERSIONED[0]),
            row("veraltet", vendor_local=NEWER, url=STATUS.D_STALE[0]),
            row("kaputt", vendor_local=NEWER, url=STATUS.D_BROKEN[0]),
            row("hand", vendor_local=NEWER, url=STATUS.D_NONE[0]))
        self.assertEqual(result[PENDING.VENDOR]["products"], ["fest", "abgelesen"])
        self.assertEqual(result[PENDING.VENDOR]["skipped"], [
            ("versioniert", PENDING.WHY_URL_VERSIONED),
            ("veraltet", PENDING.WHY_URL_VERSIONED),
            ("kaputt", PENDING.WHY_URL_BROKEN),
            ("hand", PENDING.WHY_URL_NONE)])

    def test_ohne_serverstand_nur_der_herstellerabgleich(self):
        result = self.plan(row("a", vendor_local=NEWER, local_server=NEWER,
                               server_depot=NEWER, server_dist=NEWER),
                           server_known=False)
        self.assertTrue(result[PENDING.VENDOR]["available"])
        self.assertEqual(result[PENDING.VENDOR]["products"], ["a"])
        for key in (PENDING.LOCAL, PENDING.PUBLISH, PENDING.DIST):
            self.assertFalse(result[key]["available"])
            self.assertEqual(result[key]["products"], [])
            self.assertIn("erst Serverstand abrufen",
                          PENDING.menu_label(key, result[key]))

    def test_schritte_passen_zu_den_schritten_des_runners(self):
        for steps in PENDING.STEPS.values():
            for step in steps:
                self.assertIn(step, PENDING.runner_mod.ALL_STEPS)
        # Einspielen allein - nicht neu bauen.
        self.assertEqual(PENDING.STEPS[PENDING.PUBLISH], ("publish",))
        self.assertNotIn("publish", PENDING.STEPS[PENDING.VENDOR])


class TextTest(unittest.TestCase):

    def test_menue_nennt_die_anzahl(self):
        entry = {"products": ["a", "b"], "skipped": [], "available": True}
        self.assertEqual(PENDING.menu_label(PENDING.PUBLISH, entry),
                         "Gebaute Pakete einspielen (2)")

    def test_ausgenommene_stehen_nach_grund_zusammengefasst(self):
        entry = {"products": ["a"], "available": True,
                 "skipped": [("x", "Grund 1"), ("y", "Grund 1"), ("z", "Grund 2")]}
        text = PENDING.summary(PENDING.LOCAL, entry)
        self.assertIn("Hochladen → Paket bauen → Paket abholen", text)
        self.assertIn("  x, y:", text)
        self.assertEqual(text.count("Grund 1"), 1)

    def test_herstellerabgleich_nennt_den_aeltesten_pruefstand(self):
        checked = PENDING.oldest_check(["2026-11-03T19:15:32", "2026-10-30T08:00:00",
                                        "", "kaputt"])
        self.assertEqual(checked, "30.10.2026 08:00")
        entry = {"products": ["a"], "skipped": [], "available": True}
        text = PENDING.summary(PENDING.VENDOR, entry, checked)
        self.assertIn("30.10.2026 08:00", text)
        self.assertIn("Bestätigungsfenster", text)
        self.assertEqual(PENDING.oldest_check([]), "")


class ConfirmWindowTest(unittest.TestCase):
    """Das Bestaetigungsfenster, kopflos."""

    def setUp(self):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('kein Tk verfuegbar')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.env = types.SimpleNamespace(root=self.root, with_note=lambda widget, text: widget)

    def answer(self, entry, button):
        def press():
            window = next(w for w in self.root.winfo_children()
                          if isinstance(w, self.tk.Toplevel))
            found = [w for w in self.widgets(window)
                     if isinstance(w, self.ttk.Button) and w.cget('text') == button]
            self.pressed_state = found[0].state()
            found[0].invoke()
            # Ein ausgegrauter Knopf tut nichts - dann schliesst Abbrechen,
            # sonst wartete confirm() ewig.
            if window.winfo_exists():
                next(w for w in self.widgets(window)
                     if isinstance(w, self.ttk.Button)
                     and w.cget('text') == 'Abbrechen').invoke()
        self.root.after(50, press)
        return PENDING.confirm(self.env, PENDING.PUBLISH, entry)

    def widgets(self, parent):
        for widget in parent.winfo_children():
            yield widget
            yield from self.widgets(widget)

    def test_starten_und_nur_auswaehlen(self):
        entry = {"products": ["a"], "skipped": [], "available": True}
        self.assertEqual(self.answer(entry, 'Starten'), PENDING.START)
        self.assertEqual(self.answer(entry, 'Nur auswählen'), PENDING.SELECT)
        self.assertIsNone(self.answer(entry, 'Abbrechen'))

    def test_ohne_produkte_ist_starten_ausgegraut(self):
        entry = {"products": [], "skipped": [("x", "Grund")], "available": True}
        self.assertIsNone(self.answer(entry, 'Starten'))
        self.assertIn('disabled', self.pressed_state)


if __name__ == '__main__':
    unittest.main()
