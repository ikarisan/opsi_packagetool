"""
Prueft die Aufteilung des Panels selbst.

Nicht, was die Module tun - das steht in den uebrigen Pruefdateien -,
sondern dass die Trennung haelt:

  * kein Modul holt tkinter beim Import, sonst laesst sich der kopflose
    Betrieb nicht mehr auf einem Rechner ohne Bildschirm fahren;
  * panel_stand und panel_ablauf kennen tkinter ueberhaupt nicht;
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
    'panel_ablauf',
    'panel_bausteine',
    'panel_loeschen',
    'panel_msu',
    'panel_paket',
    'panel_pruefadresse',
    'panel_review',
    'panel_stand',
    'panel_tabelle',
)

# Die beiden, die von der Oberflaeche gar nichts wissen duerfen.
KOPFLOS = ('panel_stand', 'panel_ablauf')


def _quelle(name):
    with open(os.path.join(BIN, name + '.py'), encoding='utf-8') as datei:
        return datei.read()


def _importe_oberste_ebene(name):
    """Namen, die das Modul beim Import holt - ohne die in den Rumpfen."""
    geholt = []
    for knoten in ast.parse(_quelle(name)).body:
        if isinstance(knoten, ast.Import):
            geholt.extend(teil.name.split('.')[0] for teil in knoten.names)
        elif isinstance(knoten, ast.ImportFrom) and knoten.module:
            geholt.append(knoten.module.split('.')[0])
        elif isinstance(knoten, ast.Try):
            # try: import tomllib / except ModuleNotFoundError
            for zweig in knoten.body:
                if isinstance(zweig, ast.Import):
                    geholt.extend(t.name.split('.')[0] for t in zweig.names)
    return geholt


class ImportOhneBildschirmTest(unittest.TestCase):

    def test_kein_modul_holt_tkinter_beim_import(self):
        for name in PANEL_MODULE:
            self.assertNotIn('tkinter', _importe_oberste_ebene(name),
                             name + ' holt tkinter beim Import')

    def test_alle_module_laden_ohne_tkinter(self):
        """
        Die Gegenprobe im eigenen Prozess: nach dem Import aller Module
        darf tkinter nicht in sys.modules stehen. Der Test oben sieht nur
        die eigene Datei, dieser auch alles, was sie nachzieht.
        """
        skript = (
            'import sys; sys.path.insert(0, %r)\n' % os.path.abspath(BIN)
            + ''.join('import %s\n' % n for n in PANEL_MODULE)
            + 'print("tkinter" in sys.modules)\n'
        )
        ergebnis = subprocess.run([sys.executable, '-c', skript],
                                  capture_output=True, text=True)
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertEqual(ergebnis.stdout.strip(), 'False',
                         'irgendwer zieht tkinter nach: ' + ergebnis.stdout)


class TrennungTest(unittest.TestCase):

    def test_kopfloser_kern_kennt_tkinter_nicht(self):
        for name in KOPFLOS:
            self.assertNotIn('tkinter', _quelle(name),
                             name + ' erwaehnt tkinter')

    def test_kein_dialog_importiert_das_fenster(self):
        for name in PANEL_MODULE:
            if name == 'opsi_panel':
                continue
            for knoten in ast.walk(ast.parse(_quelle(name))):
                if isinstance(knoten, ast.Import):
                    namen = [t.name for t in knoten.names]
                elif isinstance(knoten, ast.ImportFrom):
                    namen = [knoten.module or '']
                else:
                    continue
                self.assertNotIn('opsi_panel', namen,
                                 name + ' importiert opsi_panel')

    def test_das_fenster_kennt_seine_teile(self):
        """
        Umgekehrt: opsi_panel holt alle panel_*-Module. Faellt eines aus
        der Liste, ist entweder ein Dialog unerreichbar geworden oder
        diese Pruefung veraltet - beides will man sehen.
        """
        geholt = _importe_oberste_ebene('opsi_panel')
        for name in PANEL_MODULE:
            if name == 'opsi_panel':
                continue
            self.assertIn(name, geholt, 'opsi_panel holt ' + name + ' nicht')


class VerdeckteModulnamenTest(unittest.TestCase):
    """
    stand.versionsanzeige() geht schief, sobald in derselben Funktion ein
    "stand = ..." steht: der Name gehoert dann der Funktion, und schon der
    erste Zugriff davor scheitert mit UnboundLocalError.

    Genau das ist beim Aufteilen zweimal passiert - die alte oertliche
    Variable hiess "stand", und aus versionsanzeige() wurde
    stand.versionsanzeige(). Ein Fenster haette es gezeigt, die Pruefungen
    nicht. Deshalb steht es hier.
    """

    def test_keine_funktion_verdeckt_einen_modulnamen(self):
        for name in PANEL_MODULE:
            quelle = _quelle(name)
            wurzel = symtable.symtable(quelle, name + '.py', 'exec')
            module = {z.get_name() for z in wurzel.get_symbols()
                      if z.is_imported()}
            self.assertTrue(module, name + ' importiert nichts?')

            def wandere(tabelle, weg):
                for zeichen in tabelle.get_symbols():
                    if zeichen.get_name() in module and zeichen.is_local():
                        self.fail('%s: %s vergibt den Modulnamen %r'
                                  % (name, ' > '.join(weg),
                                     zeichen.get_name()))
                for kind in tabelle.get_children():
                    wandere(kind, weg + [kind.get_name()])

            for kind in wurzel.get_children():
                wandere(kind, [kind.get_name()])


if __name__ == '__main__':
    unittest.main()
