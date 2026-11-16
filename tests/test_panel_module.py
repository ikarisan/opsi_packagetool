"""
Prueft die Aufteilung des Panels selbst.

Nicht, was die Module tun - das steht in den uebrigen Pruefdateien -,
sondern dass die Trennung haelt:

  * kein Modul holt tkinter beim Import, sonst laesst sich der kopflose
    Betrieb nicht mehr auf einem Rechner ohne Bildschirm fahren;
  * panel_status und panel_runner kennen tkinter ueberhaupt nicht;
  * kein Dialog importiert opsi_panel - das Fenster kennt seine Dialoge,
    kein Dialog das Fenster. Ein Ring darin faellt sonst erst auf, wenn
    die Reihenfolge der Importe sich einmal aendert;
  * keine Funktion vergibt einen Namen, den schon ein Modul traegt.
"""

import ast
import os
import subprocess
import symtable
import sys
import unittest

BIN = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win')

# Das Fenster und alles, was daran haengt.
PANEL_MODULE = (
    'opsi_panel',
    'logfile',
    'panel_runner',
    'panel_widgets',
    'panel_remove',
    'panel_dist',
    'panel_msu',
    'panel_package',
    'panel_checkurl',
    'panel_downloadurl',
    'panel_review',
    'panel_status',
    'panel_table',
)

# Die drei, die von der Oberflaeche gar nichts wissen duerfen.
# logfile gehoert dazu, weil auch der kopflose Lauf mitschreibt - und
# weil opsi_panel.pyw es noch importieren koennen muss, wenn der Import
# des Fensters gerade gescheitert ist.
HEADLESS = ('panel_status', 'panel_runner', 'logfile')


def _source(name):
    with open(os.path.join(BIN, name + '.py'), encoding='utf-8') as file:
        return file.read()


def _imports_top_level(name):
    """Namen, die das Modul beim Import holt - ohne die in den Rumpfen."""
    fetched = []
    for node in ast.parse(_source(name)).body:
        if isinstance(node, ast.Import):
            fetched.extend(part.name.split('.')[0] for part in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            fetched.append(node.module.split('.')[0])
        elif isinstance(node, ast.Try):
            # try: import tomllib / except ModuleNotFoundError
            for branch in node.body:
                if isinstance(branch, ast.Import):
                    fetched.extend(t.name.split('.')[0] for t in branch.names)
    return fetched


class ImportWithoutScreenTest(unittest.TestCase):

    def test_kein_modul_holt_tkinter_beim_import(self):
        for name in PANEL_MODULE:
            self.assertNotIn('tkinter', _imports_top_level(name),
                             name + ' holt tkinter beim Import')

    def test_alle_module_laden_ohne_tkinter(self):
        """
        Die Gegenprobe im eigenen Prozess: nach dem Import aller Module
        darf tkinter nicht in sys.modules stehen. Der Test oben sieht nur
        die eigene Datei, dieser auch alles, was sie nachzieht.
        """
        script = (
            'import sys; sys.path.insert(0, %r)\n' % os.path.abspath(BIN)
            + ''.join('import %s\n' % n for n in PANEL_MODULE)
            + 'print("tkinter" in sys.modules)\n'
        )
        result = subprocess.run([sys.executable, '-c', script],
                                  capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'False',
                         'irgendwer zieht tkinter nach: ' + result.stdout)


class SeparationTest(unittest.TestCase):

    def test_kopfloser_kern_kennt_tkinter_nicht(self):
        for name in HEADLESS:
            self.assertNotIn('tkinter', _source(name),
                             name + ' erwaehnt tkinter')

    def test_kein_dialog_importiert_das_fenster(self):
        for name in PANEL_MODULE:
            if name == 'opsi_panel':
                continue
            for node in ast.walk(ast.parse(_source(name))):
                if isinstance(node, ast.Import):
                    names = [t.name for t in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or '']
                else:
                    continue
                self.assertNotIn('opsi_panel', names,
                                 name + ' importiert opsi_panel')

    def test_das_fenster_kennt_seine_teile(self):
        """
        Umgekehrt: opsi_panel holt alle panel_*-Module. Faellt eines aus
        der Liste, ist entweder ein Dialog unerreichbar geworden oder
        diese Pruefung veraltet - beides will man sehen.
        """
        fetched = _imports_top_level('opsi_panel')
        for name in PANEL_MODULE:
            if name == 'opsi_panel':
                continue
            self.assertIn(name, fetched, 'opsi_panel holt ' + name + ' nicht')


class HiddenModuleNamesTest(unittest.TestCase):
    """
    stand.versionsanzeige() geht schief, sobald in derselben Funktion ein
    "stand = ..." steht: der Name gehoert dann der Funktion, und schon der
    erste Zugriff davor scheitert mit UnboundLocalError.

    Genau das ist beim Aufteilen zweimal passiert - die alte oertliche
    Variable hiess "stand", und aus version_display() wurde
    stand.versionsanzeige(). Ein Fenster haette es gezeigt, die Pruefungen
    nicht. Deshalb steht es hier.
    """

    def test_keine_funktion_verdeckt_einen_modulnamen(self):
        for name in PANEL_MODULE:
            source = _source(name)
            root = symtable.symtable(source, name + '.py', 'exec')
            module = {z.get_name() for z in root.get_symbols()
                      if z.is_imported()}
            self.assertTrue(module, name + ' importiert nichts?')

            def walk(table, route):
                for char in table.get_symbols():
                    if char.get_name() in module and char.is_local():
                        self.fail('%s: %s vergibt den Modulnamen %r'
                                  % (name, ' > '.join(route),
                                     char.get_name()))
                for kind in table.get_children():
                    walk(kind, route + [kind.get_name()])

            for kind in root.get_children():
                walk(kind, [kind.get_name()])


if __name__ == '__main__':
    unittest.main()
