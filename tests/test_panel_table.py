"""
Prueft die Produktliste des Panels an einem echten Tk-Baum.

Das Fenster selbst laesst sich nicht pruefen - sein Start gleicht die
Werkzeuge mit dem Server ab. Die Tabelle dagegen schon: sie braucht nur
ein Elternwidget, und das Fenster dazu bleibt versteckt.

Geprueft wird der Weg, den keine andere Pruefung nimmt: aus den
Verzeichnissen unter products/ werden Zeilen, aus zwei Versionen wird ein
Vergleichszeichen, ein Klick auf die Ueberschrift sortiert, und was nur
auf dem Server liegt, bekommt eine eigene Zeile.
"""

import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch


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


STATUS = _load('panel_status', 'panel_status.py')
TABLE = _load('panel_table', 'panel_table.py')


def _tk_available():
    """Ob sich ein Tk-Fenster oeffnen laesst - ohne Bildschirm nicht."""
    try:
        import tkinter
    except ImportError:
        return False
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        return False
    root.destroy()
    return True


@unittest.skipUnless(_tk_available(), 'kein Tk verfuegbar')
class ProductTableTest(unittest.TestCase):

    def setUp(self):
        import tkinter as tk
        from tkinter import ttk

        self._folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self._folder, True)
        self._old_root = STATUS.ROOT
        STATUS.ROOT = self._folder
        self.addCleanup(setattr, STATUS, 'ROOT', self._old_root)
        for module in (STATUS.review_mod, STATUS.versioncheck):
            root_patch = patch.object(module, 'ROOT', self._folder)
            root_patch.start()
            self.addCleanup(root_patch.stop)
        config_patch = patch.object(TABLE.ofwhttp, 'load_config', return_value={})
        config_patch.start()
        self.addCleanup(config_patch.stop)

        self.write('framework.toml',
                      '[framework]\nname = "Pruefung"\n\n'
                      '[products]\nprefix = "intern_"\n')
        self.product('alpha', '1.2', 3)
        self.product('beta', '4.5', 1)

        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.called = []
        self.table = TABLE.ProductTable(
            ttk.Frame(self.root), on_selection=lambda: self.called.append(1))

    def write(self, rel_path, content):
        path = os.path.join(self._folder, rel_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as file:
            file.write(content)

    def product(self, name, version, package):
        """Ein Produkt, wie es nach „Analysieren" aussieht."""
        self.write(
            os.path.join('products', name, 'product.toml'),
            '[source]\ninstaller = "files/%s.msi"\ntype = "msi"\n'
            'version = "%s"\n\n[package]\nversion = %d\n'
            % (name, version, package))
        self.write(os.path.join('products', name, 'files', name + '.msi'),
                      'x' * 2048)
        # Die Groesse muss zur Installerdatei passen, sonst steht in der
        # Spalte probe.json "veraltet". Auch der Analysename muss passen.
        self.write(os.path.join('products', name, 'probe.json'),
                      '{"version": "%s", "size": 2048, "installer": "%s.msi"}'
                      % (version, name))

    def lines(self):
        return list(self.table.tree.get_children(''))

    def column(self, iid, name):
        return self.table.tree.set(iid, name)

    # --- Aufbau ------------------------------------------------------

    def test_jedes_produktverzeichnis_wird_eine_zeile(self):
        self.table.refresh()

        self.assertEqual(self.lines(), ['alpha', 'beta'])
        self.assertEqual(self.column('alpha', 'version'), '1.2-3')
        self.assertEqual(self.column('alpha', 'type'), 'msi')

    def test_ohne_serverabfrage_bleiben_die_serverspalten_leer(self):
        """
        Leer heisst "noch nicht gefragt", "-" hiesse "nicht vorhanden".
        Ohne diesen Unterschied saehe ein Panel ohne Serververbindung so
        aus, als fehlte jedes Paket auf dem Depot.
        """
        self.table.refresh()

        self.assertEqual(self.column('alpha', 'server'), '')
        self.assertEqual(self.column('alpha', 'depot'), '')

    def test_failed_refresh_keeps_server_rows_but_not_old_versions(self):
        self.table.set_server_status(
            [{'id': 'intern_gamma', 'version': '9.9', 'package_version': '1'}], [])
        self.table.invalidate_server_status()
        self.table.refresh()
        row = STATUS.ONLY_SERVER + 'intern_gamma'
        self.assertIn(row, self.lines())
        self.assertEqual(self.column(row, 'depot'), '?')
        self.assertEqual(self.column('alpha', 'depot'), '')

    def test_failed_vendor_check_keeps_last_version_but_not_success_comparison(self):
        self.write(os.path.join('products', 'alpha', 'check.json'),
                   '{"version": "1.2", "error": "Timeout"}')
        self.table.refresh()
        self.assertEqual(self.column('alpha', 'vendor'), '1.2 ?')
        self.assertEqual(self.column('alpha', 'vendor_local'), '?')

    JRE_NAME = 'OpenJDK21U-jre_x64_windows_hotspot_21.0.13.1_2.msi'

    def jre(self, vendor='21.0.13.1.2', delivered=JRE_NAME):
        """
        Eclipse Temurin 21.0.13.1+2: die MSI fuehrt 21.0.13.10002, die Pruefquelle
        meldet 21.0.13.1.2, und beim Hersteller liegt die lokale Datei.
        """
        self.product('jre', '21.0.13.10002', 1)
        self.write(os.path.join('products', 'jre', 'probe.json'),
                   '{"version": "21.0.13.10002", "size": 2048, "installer": "jre.msi", '
                   '"vendor_filename": "%s", "vendor_filename_size": 2048}' % self.JRE_NAME)
        self.write(os.path.join('products', 'jre', 'check.json'),
                   '{"version": "%s", "error": "", "download_error": "", '
                   '"download_probe": {"name": "%s", "size": 2048}}' % (vendor, delivered))

    def test_gleiche_datei_in_anderer_schreibweise_zeigt_keinen_pfeil(self):
        self.jre()
        self.table.refresh()
        self.assertEqual(self.column('jre', 'vendor'), '21.0.13.1.2')
        self.assertEqual(self.column('jre', 'version'), '21.0.13.10002-1')
        self.assertEqual(self.column('jre', 'vendor_local'), STATUS.V_SAME[0])
        self.assertIn('Dieselbe Datei', self.table.vendor_notes['jre'])

    def test_gleiche_datei_bei_neuerer_zahl_zeigt_ebenfalls_keinen_pfeil(self):
        # Die Schreibweise kann auch "mehr" ergeben: 21.0.13.1.2 gegen 21.0.13.1.
        self.jre()
        self.write(os.path.join('products', 'jre', 'product.toml'),
                   '[source]\ninstaller = "files/jre.msi"\ntype = "msi"\n'
                   'version = "21.0.13.1"\n\n[package]\nversion = 1\n')
        self.table.refresh()
        self.assertEqual(STATUS.comparison_vendor('21.0.13.1.2', '21.0.13.1')[0],
                         STATUS.V_NEWER[0])
        self.assertEqual(self.column('jre', 'vendor_local'), STATUS.V_SAME[0])

    def test_der_hinweis_zur_schreibweise_bleibt_nicht_stehen(self):
        self.jre()
        self.table.refresh()
        self.assertIn('jre', self.table.vendor_notes)
        self.jre(delivered='OpenJDK21U-jre_x64_windows_hotspot_21.0.14_7.msi')
        self.table.refresh()
        self.assertNotIn('jre', self.table.vendor_notes)

    def test_liest_die_regel_daneben_bleibt_der_pfeil(self):
        # Die Quelle meldet 3.13.9, der Dateiname (= die lokale Datei) nennt 21.0.13.1.2.
        self.jre(vendor='3.13.9', delivered=self.JRE_NAME)
        self.table.refresh()
        self.assertEqual(self.column('jre', 'vendor_local'), STATUS.V_OLDER[0])
        self.assertNotIn('jre', self.table.vendor_notes)

    def test_andere_datei_beim_hersteller_zeigt_den_pfeil(self):
        self.jre(delivered='OpenJDK21U-jre_x64_windows_hotspot_21.0.14_7.msi')
        self.table.refresh()
        self.assertEqual(self.column('jre', 'vendor_local'), STATUS.V_OLDER[0])

    def test_mouse_over_nennt_die_schreibweise_je_zeile(self):
        self.jre()
        self.product('alpha', '1.2', 3)
        self.write(os.path.join('products', 'alpha', 'check.json'),
                   '{"version": "1.2", "error": ""}')
        self.table.refresh()
        with patch.object(TABLE.widgets_mod, 'HeadingNotes') as notes:
            self.table.notes(lambda *_args: None)
        text = notes.call_args.kwargs['cells']['vendor_local']
        self.assertIn('Dieselbe Datei', text('jre', STATUS.V_SAME[0]))
        self.assertEqual(text('alpha', STATUS.V_SAME[0]),
                         TABLE.VENDOR_TEXTS[STATUS.V_SAME[0]])
        self.assertEqual(text('alpha', STATUS.V_NEWER[0]), TABLE.VENDOR_TEXTS[STATUS.V_NEWER[0]])

    def test_invalid_boolean_is_visible_without_breaking_table_refresh(self):
        self.write(os.path.join('products', 'alpha', 'product.toml'),
                   '[product]\nlicenseRequired = "false"\n'
                   '[source]\ntype = "msi"\ninstaller = "files/alpha.msi"\n')
        self.table.refresh()
        self.assertEqual(self.column('alpha', 'type'), 'product.toml fehlerhaft')

    # --- Serverstand -------------------------------------------------

    def test_serverstand_fuellt_die_spalten_und_vergleicht(self):
        self.table.set_server_status(
            [{'id': 'intern_alpha', 'version': '1.2', 'package_version': '3'}],
            # "gebaut" ist die Version des Pakets unter build/ auf dem
            # Server. Stimmt sie mit dem hochgeladenen Stand ueberein,
            # steht der Haken; sonst das Zahnrad "Paket bauen fehlt".
            [{'id': 'intern_alpha', 'version': '1.2', 'package_version': '3',
              'built': '1.2-3'}])
        self.table.refresh()

        self.assertEqual(self.column('alpha', 'server'), '1.2-3')
        self.assertEqual(self.column('alpha', 'depot'), '1.2-3')
        self.assertEqual(self.column('alpha', 'local_server'), STATUS.V_SAME[0])
        self.assertEqual(self.column('alpha', 'server_depot'), STATUS.V_SAME[0])
        # beta gibt es nur lokal - das Depot meldet Fehlanzeige.
        self.assertEqual(self.column('beta', 'depot'), '-')

    def test_hochgeladen_aber_nicht_gebaut(self):
        """Gleiche Version, aber auf dem Server fehlt das gebaute Paket."""
        self.table.set_server_status(
            [], [{'id': 'intern_alpha', 'version': '1.2', 'package_version': '3',
                  'built': ''}])
        self.table.refresh()

        self.assertEqual(self.column('alpha', 'local_server'), STATUS.V_BUILD[0])

    def test_ausstehendes_bekommt_zeichen_und_bauzustand_je_zeile(self):
        # alpha: lokal 1.2-3, auf dem Server 1.2-2 hochgeladen und gebaut,
        # auf dem Depot 1.2-1. beta: hochgeladen, aber nicht gebaut.
        self.table.set_server_status(
            [{'id': 'intern_alpha', 'version': '1.2', 'package_version': '1'},
             {'id': 'intern_beta', 'version': '4.5', 'package_version': '1'}],
            [{'id': 'intern_alpha', 'version': '1.2', 'package_version': '2',
              'built': '1.2-2'},
             {'id': 'intern_beta', 'version': '4.5', 'package_version': '1',
              'built': ''}])
        self.table.refresh()

        rows = {row['id']: row for row in self.table.pending_rows}
        self.assertEqual(set(rows), {'alpha', 'beta'})
        self.assertEqual(rows['alpha']['local_server'], STATUS.V_NEWER[0])
        self.assertEqual(rows['alpha']['server_depot'], STATUS.V_NEWER[0])
        self.assertIs(rows['alpha']['built'], True)
        self.assertIs(rows['beta']['built'], False)
        pending = _load('panel_pending', 'panel_pending.py')
        result = pending.plan(self.table.pending_rows, self.table.queried)
        self.assertEqual(result[pending.LOCAL]['products'], ['alpha', 'beta'])
        self.assertEqual(result[pending.PUBLISH]['products'], ['alpha'])

    def test_was_nur_auf_dem_server_liegt_bekommt_eine_eigene_zeile(self):
        self.table.set_server_status(
            [{'id': 'intern_gamma', 'version': '9.9', 'package_version': '1'}], [])
        self.table.refresh()

        self.assertIn(STATUS.ONLY_SERVER + 'intern_gamma', self.lines())
        line = STATUS.ONLY_SERVER + 'intern_gamma'
        self.assertEqual(self.column(line, 'type'), 'nur Server')
        self.assertEqual(self.column(line, 'depot'), '9.9-1')

    # --- Sortieren ---------------------------------------------------

    def test_zweiter_klick_dreht_die_richtung_um(self):
        """
        Aufsteigend nach Produkt-ID ist der Anfangszustand. Der erste
        Klick auf dieselbe Spalte dreht deshalb um, der zweite zurueck.
        """
        self.table.refresh()
        self.assertEqual(self.lines(), ['alpha', 'beta'])

        self.table.sort('#0')
        self.assertEqual(self.lines(), ['beta', 'alpha'])
        self.table.sort('#0')
        self.assertEqual(self.lines(), ['alpha', 'beta'])

    def test_die_sortierung_ueberlebt_das_neu_einlesen(self):
        """
        Der Baum wird bei jedem Einlesen neu aufgebaut. Ohne erneutes
        Anwenden stuende die Liste danach wieder so da, wie die
        Verzeichnisse gelesen wurden.
        """
        self.table.refresh()
        self.table.sort('#0')
        self.assertEqual(self.lines(), ['beta', 'alpha'])

        self.table.refresh()

        self.assertEqual(self.lines(), ['beta', 'alpha'])

    # --- Auswahl -----------------------------------------------------

    def test_auswahl_laesst_die_serverzeilen_weg(self):
        self.table.set_server_status(
            [{'id': 'intern_gamma', 'version': '9.9', 'package_version': '1'}], [])
        self.table.refresh()
        self.table.select_all()

        self.assertEqual(sorted(self.table.selection()), ['alpha', 'beta'])
        self.assertIn('intern_gamma', self.table.selection_with_server())
        self.assertFalse(self.table.only_server_from_selected())

    def test_nur_serverzeilen_ausgewaehlt(self):
        self.table.set_server_status(
            [{'id': 'intern_gamma', 'version': '9.9', 'package_version': '1'}], [])
        self.table.refresh()
        self.table.tree.selection_set(STATUS.ONLY_SERVER + 'intern_gamma')

        self.assertTrue(self.table.only_server_from_selected())
        self.assertEqual(self.table.selection(), [])

    def test_markieren_meldet_sich_beim_fenster(self):
        """Ohne diesen Rueckruf blieben die Schaltflaechen ausgegraut."""
        self.table.refresh()
        before = len(self.called)

        self.table.select_all()

        self.assertGreater(len(self.called), before)

    # --- Hinweise ----------------------------------------------------

    def test_hinweise_lassen_sich_setzen(self):
        """
        Sie kommen erst nach dem Bauen dazu, weil sie in die Statuszeile
        schreiben. Geprueft wird nur, dass der Nachtrag durchlaeuft.
        """
        self.table.refresh()
        self.table.notes((lambda _text: None, lambda: None))


if __name__ == '__main__':
    unittest.main()
