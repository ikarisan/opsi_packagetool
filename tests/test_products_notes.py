"""
panel_status.products_notes(): was dem Start zum Ordner products/ auffaellt.

products/ ist ein eigener Klon des Benutzers. In einem frischen Klon des
Frameworks fehlt er, und ein Produkte-Repository kann eine neuere
Framework-Version verlangen, als hier laeuft.

    python -m unittest tests.test_products_notes
"""

import importlib.util
import os
import shutil
import sys
import tempfile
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


STATUS = _load('panel_status', 'panel_status.py')

FRAMEWORK = """[framework]
name = "opsi-Paketbau"
version = "1.3.0"

[products]
prefix = ""

[depot]
path = "/var/lib/opsi/depot"
"""


class ProductsNotesTest(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.write('framework.toml', FRAMEWORK)

    def write(self, relative, text):
        path = os.path.join(self.root, *relative.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)

    def product(self):
        self.write('products/demo/product.toml', '[product]\nid = "demo"\n')

    def requires(self, value):
        self.write('products/products.toml',
                   '[products]\nrequires_framework = ' + value + '\n')

    def notes(self):
        return STATUS.products_notes(self.root)

    # --- Kein Produkt -------------------------------------------------

    def test_missing_folder_points_to_the_ways_to_get_products(self):
        text = '\n'.join(self.notes())
        self.assertIn('Keine Produkte gefunden', text)
        self.assertIn('git clone', text)
        self.assertIn('examples/', text)
        self.assertIn('Neues Paket anlegen', text)

    def test_empty_folder_and_folder_without_product_toml_say_the_same(self):
        os.makedirs(os.path.join(self.root, 'products', 'leer'))
        self.assertEqual(len(self.notes()), 1)
        self.assertIn('Keine Produkte gefunden', self.notes()[0])

    def test_a_product_silences_the_hint(self):
        self.product()
        self.assertEqual(self.notes(), [])

    # --- products.toml ------------------------------------------------

    def test_no_file_no_note(self):
        self.product()
        self.assertEqual(self.notes(), [])

    def test_same_or_lower_requirement_is_fine(self):
        self.product()
        for value in ('"1.3.0"', '"1.3"', '"1"', '"1.2.9"', '"0.1"', '"1.3.0.0"'):
            with self.subTest(value):
                self.requires(value)
                self.assertEqual(self.notes(), [])

    def test_higher_requirement_warns_with_both_versions(self):
        self.product()
        for value in ('"1.4.0"', '"1.3.1"', '"2"', '"1.3.0.1"'):
            with self.subTest(value):
                self.requires(value)
                notes = self.notes()
                self.assertEqual(len(notes), 1)
                self.assertIn('WARNUNG', notes[0])
                self.assertIn(value.strip('"'), notes[0])
                self.assertIn('1.3.0', notes[0])

    def test_versions_compare_as_numbers_not_as_text(self):
        self.product()
        self.requires('"1.10.0"')            # als Text kleiner als "1.3.0"
        self.assertEqual(len(self.notes()), 1)
        self.write('framework.toml', FRAMEWORK.replace('"1.3.0"', '"1.10.0"'))
        self.assertEqual(self.notes(), [])

    def test_an_invalid_value_warns_and_does_not_raise(self):
        self.product()
        for value in ('"abc"', '"1.x"', '"v1.3"', '"1..3"'):
            with self.subTest(value):
                self.requires(value)
                notes = self.notes()
                self.assertEqual(len(notes), 1)
                self.assertIn('keine Versionsnummer', notes[0])

    def test_unreadable_file_warns_and_does_not_raise(self):
        self.product()
        self.write('products/products.toml', '[products\nkaputt')
        notes = self.notes()
        self.assertEqual(len(notes), 1)
        self.assertIn('nicht lesbar', notes[0])

    def test_missing_key_or_empty_value_is_no_requirement(self):
        self.product()
        for text in ('[products]\n', '[andere]\nx = 1\n', '[products]\nrequires_framework = ""\n',
                     'products = 5\n'):
            with self.subTest(text):
                self.write('products/products.toml', text)
                self.assertEqual(self.notes(), [])

    def test_a_broken_framework_toml_is_not_this_functions_message(self):
        self.product()
        self.requires('"9.0"')
        self.write('framework.toml', '[framework\nkaputt')
        self.assertEqual(self.notes(), [])

    def test_hint_and_warning_can_come_together(self):
        self.requires('"9.0"')
        self.assertEqual(len(self.notes()), 2)


if __name__ == '__main__':
    unittest.main()
