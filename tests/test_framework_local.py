"""
framework.local.toml: rechnerbezogene Abweichungen von framework.toml,
gelesen vom Bau auf dem Server (generate.py) und vom Panel (panel_status.py)
nach derselben Regel.

    python -m unittest tests.test_framework_local
"""

import importlib.util
import os
import shutil
import sys
import tempfile
import unittest


def _load(name, file, folder='win'):
    # sys.modules-Eintrag: siehe die Erklaerung in test_depot_list.py.
    if name in sys.modules:
        return sys.modules[name]
    path = os.path.join(os.path.dirname(__file__), '..', 'bin', folder, file)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GEN = _load('generate', 'generate.py', 'build')
STATUS = _load('panel_status', 'panel_status.py')

FRAMEWORK = """[framework]
name = "opsi-Paketbau"
version = "1.3.0"

[products]
prefix = "intern_"

[depot]
path = "/var/lib/opsi/depot"
"""


class RepoCase(unittest.TestCase):
    """Ein Wegwerf-Wurzelverzeichnis mit framework.toml."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.write('framework.toml', FRAMEWORK)

    def write(self, name, text):
        with open(os.path.join(self.root, name), 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(text)


class MergeTest(RepoCase):
    """generate.load_framework() - die Regel, nach der beide Seiten lesen."""

    def test_neuer_konfigurationsordner(self):
        os.remove(os.path.join(self.root, 'framework.toml'))
        os.mkdir(os.path.join(self.root, 'conf'))
        self.write('conf/framework.toml', FRAMEWORK)
        self.write('conf/framework.local.toml', '[products]\nprefix = "firma_"\n')
        self.assertEqual(GEN.load_framework(self.root)['products']['prefix'], 'firma_')

    def test_alte_und_neue_datei_sind_ein_konflikt(self):
        os.mkdir(os.path.join(self.root, 'conf'))
        self.write('conf/framework.toml', FRAMEWORK)
        with self.assertRaisesRegex(GEN.BuildError, r'framework\.toml'):
            GEN.load_framework(self.root)

    def test_alte_und_neue_lokale_datei_sind_ein_konflikt(self):
        os.mkdir(os.path.join(self.root, 'conf'))
        self.write('framework.local.toml', '[products]\nprefix = "alt_"\n')
        self.write('conf/framework.local.toml', '[products]\nprefix = "neu_"\n')
        with self.assertRaisesRegex(GEN.BuildError, r'framework\.local\.toml'):
            GEN.load_framework(self.root)

    def test_ohne_lokale_datei_gilt_framework_toml(self):
        cfg = GEN.load_framework(self.root)
        self.assertEqual(cfg['products']['prefix'], 'intern_')

    def test_nur_das_praefix_ueberschreiben(self):
        self.write('framework.local.toml', '[products]\nprefix = "firma_"\n')
        cfg = GEN.load_framework(self.root)
        self.assertEqual(cfg['products']['prefix'], 'firma_')
        # Alles andere bleibt, wie es in framework.toml steht.
        self.assertEqual(cfg['framework'], {'name': 'opsi-Paketbau', 'version': '1.3.0'})
        self.assertEqual(cfg['depot']['path'], '/var/lib/opsi/depot')

    def test_leeres_praefix_ist_erlaubt(self):
        self.write('framework.local.toml', '[products]\nprefix = ""\n')
        self.assertEqual(GEN.load_framework(self.root)['products']['prefix'], '')

    def test_depot_pfad_ueberschreiben(self):
        self.write('framework.local.toml', '[depot]\npath = "/srv/opsi/depot"\n')
        self.assertEqual(GEN.load_framework(self.root)['depot']['path'], '/srv/opsi/depot')

    def test_leere_lokale_datei_aendert_nichts(self):
        self.write('framework.local.toml', '# nur ein Kommentar\n')
        self.assertEqual(GEN.load_framework(self.root)['products']['prefix'], 'intern_')

    def test_tippfehler_im_schluessel_ist_ein_fehler(self):
        # Ein still unwirksames "prefx" baute mit intern_ - fuer opsi ein
        # anderes Produkt als das auf den Clients.
        self.write('framework.local.toml', '[products]\nprefx = "firma_"\n')
        with self.assertRaisesRegex(GEN.BuildError, r'prefx.*Tippfehler'):
            GEN.load_framework(self.root)

    def test_falscher_typ_ist_ein_fehler(self):
        self.write('framework.local.toml', '[products]\nprefix = 7\n')
        with self.assertRaisesRegex(GEN.BuildError, r'prefix.*str'):
            GEN.load_framework(self.root)

    def test_framework_abschnitt_laesst_sich_nicht_ueberschreiben(self):
        # Name und Version beschreiben die Software selbst.
        self.write('framework.local.toml', '[framework]\nversion = "9.9.9"\n')
        with self.assertRaisesRegex(GEN.BuildError, r'\[framework\].*nicht lokal'):
            GEN.load_framework(self.root)

    def test_unbekannter_abschnitt_und_wert_statt_tabelle(self):
        for text in ('[server]\nhost = "x"\n', 'products = "firma_"\n'):
            with self.subTest(text=text):
                self.write('framework.local.toml', text)
                with self.assertRaises(GEN.BuildError):
                    GEN.load_framework(self.root)

    def test_kaputtes_toml_nennt_die_datei(self):
        self.write('framework.local.toml', '[products\nprefix = "firma_"\n')
        with self.assertRaisesRegex(GEN.BuildError, r'framework\.local\.toml'):
            GEN.load_framework(self.root)

    def test_framework_toml_bleibt_unveraendert(self):
        base = {'products': {'prefix': 'intern_'}}
        GEN.merge_framework(base, {'products': {'prefix': 'firma_'}}, 'x')
        self.assertEqual(base, {'products': {'prefix': 'intern_'}})


class PanelTest(RepoCase):
    """panel_status liest nach derselben Regel - und verschweigt keinen Fehler."""

    def setUp(self):
        super().setUp()
        self.old_root = STATUS.ROOT
        STATUS.ROOT = self.root
        self.addCleanup(setattr, STATUS, 'ROOT', self.old_root)

    def test_praefix_und_depot_aus_der_lokalen_datei(self):
        self.write('framework.local.toml',
                   '[products]\nprefix = "firma_"\n\n[depot]\npath = "/srv/depot"\n')
        self.assertEqual(STATUS.product_prefix(), 'firma_')
        self.assertEqual(STATUS.depot_path(), '/srv/depot')
        self.assertEqual(STATUS.framework_problem(), '')

    def test_fehler_ist_kein_leeres_praefix(self):
        # Frueher kam bei einer kaputten Datei still {} zurueck: "Auf dem
        # Server loeschen" haette dann mit leerem Praefix gesucht.
        self.write('framework.local.toml', '[products]\nprefx = "firma_"\n')
        with self.assertRaises(STATUS.FrameworkError):
            STATUS.product_prefix()
        with self.assertRaises(STATUS.FrameworkError):
            STATUS.depot_path()
        self.assertIn('prefx', STATUS.framework_problem())

    def test_anzeigen_bleiben_bei_einem_fehler_benutzbar(self):
        self.write('framework.local.toml', '[products]\nprefx = "firma_"\n')
        self.assertEqual(STATUS.project_name(), 'opsi-Paketbau')
        self.assertIn('opsi-Paketbau', STATUS.project_version_info(self.root))
        dist = os.path.join(self.root, 'dist')
        os.makedirs(dist)
        open(os.path.join(dist, 'intern_a_1.0-1.opsi'), 'w').close()
        self.assertEqual(STATUS.dist_version('a', dist), '')


class IgnoreTest(unittest.TestCase):
    """Die lokale Datei darf nie ins Repository geraten."""

    def test_gitignore_nimmt_sie_aus(self):
        path = os.path.join(os.path.dirname(__file__), '..', '.gitignore')
        with open(path, encoding='utf-8') as handle:
            lines = [line.strip() for line in handle]
        self.assertIn('/framework.local.toml', lines)


if __name__ == '__main__':
    unittest.main()
