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


def _lade(name, datei):
    # sys.modules-Eintrag: siehe die Erklaerung in test_depot_list.py.
    if name in sys.modules:
        return sys.modules[name]
    pfad = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', datei)
    spec = importlib.util.spec_from_file_location(name, pfad)
    modul = importlib.util.module_from_spec(spec)
    sys.modules[name] = modul
    spec.loader.exec_module(modul)
    return modul


STAND = _lade('panel_stand', 'panel_stand.py')
TABELLE = _lade('panel_tabelle', 'panel_tabelle.py')


def _tk_da():
    """Ob sich ein Tk-Fenster oeffnen laesst - ohne Bildschirm nicht."""
    try:
        import tkinter
    except ImportError:
        return False
    try:
        wurzel = tkinter.Tk()
    except tkinter.TclError:
        return False
    wurzel.destroy()
    return True


@unittest.skipUnless(_tk_da(), 'kein Tk verfuegbar')
class ProdukttabelleTest(unittest.TestCase):

    def setUp(self):
        import tkinter as tk
        from tkinter import ttk

        self._ordner = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self._ordner, True)
        self._alte_wurzel = STAND.ROOT
        STAND.ROOT = self._ordner
        self.addCleanup(setattr, STAND, 'ROOT', self._alte_wurzel)

        self.schreibe('framework.toml',
                      '[framework]\nname = "Pruefung"\n\n'
                      '[products]\nprefix = "intern_"\n')
        self.produkt('alpha', '1.2', 3)
        self.produkt('beta', '4.5', 1)

        self.wurzel = tk.Tk()
        self.wurzel.withdraw()
        self.addCleanup(self.wurzel.destroy)
        self.gerufen = []
        self.tabelle = TABELLE.Produkttabelle(
            ttk.Frame(self.wurzel), bei_auswahl=lambda: self.gerufen.append(1))

    def schreibe(self, relpfad, inhalt):
        pfad = os.path.join(self._ordner, relpfad)
        os.makedirs(os.path.dirname(pfad), exist_ok=True)
        with open(pfad, 'w', encoding='utf-8') as datei:
            datei.write(inhalt)

    def produkt(self, name, version, paket):
        """Ein Produkt, wie es nach „Analysieren" aussieht."""
        self.schreibe(
            os.path.join('products', name, 'product.toml'),
            '[source]\ninstaller = "files/%s.msi"\ntype = "msi"\n'
            'version = "%s"\n\n[package]\nversion = %d\n'
            % (name, version, paket))
        self.schreibe(os.path.join('products', name, 'files', name + '.msi'),
                      'x' * 2048)
        # Die Groesse muss zur Installerdatei passen, sonst steht in der
        # Spalte probe.json "veraltet" und die Version bleibt leer.
        self.schreibe(os.path.join('products', name, 'probe.json'),
                      '{"version": "%s", "size": 2048}' % version)

    def zeilen(self):
        return list(self.tabelle.baum.get_children(''))

    def spalte(self, iid, name):
        return self.tabelle.baum.set(iid, name)

    # --- Aufbau ------------------------------------------------------

    def test_jedes_produktverzeichnis_wird_eine_zeile(self):
        self.tabelle.aktualisieren()

        self.assertEqual(self.zeilen(), ['alpha', 'beta'])
        self.assertEqual(self.spalte('alpha', 'version'), '1.2-3')
        self.assertEqual(self.spalte('alpha', 'type'), 'msi')

    def test_ohne_serverabfrage_bleiben_die_serverspalten_leer(self):
        """
        Leer heisst "noch nicht gefragt", "-" hiesse "nicht vorhanden".
        Ohne diesen Unterschied saehe ein Panel ohne Serververbindung so
        aus, als fehlte jedes Paket auf dem Depot.
        """
        self.tabelle.aktualisieren()

        self.assertEqual(self.spalte('alpha', 'server'), '')
        self.assertEqual(self.spalte('alpha', 'depot'), '')

    # --- Serverstand -------------------------------------------------

    def test_serverstand_fuellt_die_spalten_und_vergleicht(self):
        self.tabelle.setze_serverstand(
            [{'id': 'intern_alpha', 'version': '1.2', 'package_version': '3'}],
            # "gebaut" ist die Version des Pakets unter build/ auf dem
            # Server. Stimmt sie mit dem hochgeladenen Stand ueberein,
            # steht der Haken; sonst das Zahnrad "Paket bauen fehlt".
            [{'id': 'intern_alpha', 'version': '1.2', 'package_version': '3',
              'gebaut': '1.2-3'}])
        self.tabelle.aktualisieren()

        self.assertEqual(self.spalte('alpha', 'server'), '1.2-3')
        self.assertEqual(self.spalte('alpha', 'depot'), '1.2-3')
        self.assertEqual(self.spalte('alpha', 'lokal_server'), STAND.V_GLEICH[0])
        self.assertEqual(self.spalte('alpha', 'server_depot'), STAND.V_GLEICH[0])
        # beta gibt es nur lokal - das Depot meldet Fehlanzeige.
        self.assertEqual(self.spalte('beta', 'depot'), '-')

    def test_hochgeladen_aber_nicht_gebaut(self):
        """Gleiche Version, aber auf dem Server fehlt das gebaute Paket."""
        self.tabelle.setze_serverstand(
            [], [{'id': 'intern_alpha', 'version': '1.2', 'package_version': '3',
                  'gebaut': ''}])
        self.tabelle.aktualisieren()

        self.assertEqual(self.spalte('alpha', 'lokal_server'), STAND.V_BAUEN[0])

    def test_was_nur_auf_dem_server_liegt_bekommt_eine_eigene_zeile(self):
        self.tabelle.setze_serverstand(
            [{'id': 'intern_gamma', 'version': '9.9', 'package_version': '1'}], [])
        self.tabelle.aktualisieren()

        self.assertIn(STAND.NUR_SERVER + 'intern_gamma', self.zeilen())
        zeile = STAND.NUR_SERVER + 'intern_gamma'
        self.assertEqual(self.spalte(zeile, 'type'), 'nur Server')
        self.assertEqual(self.spalte(zeile, 'depot'), '9.9-1')

    # --- Sortieren ---------------------------------------------------

    def test_zweiter_klick_dreht_die_richtung_um(self):
        """
        Aufsteigend nach Produkt-ID ist der Anfangszustand. Der erste
        Klick auf dieselbe Spalte dreht deshalb um, der zweite zurueck.
        """
        self.tabelle.aktualisieren()
        self.assertEqual(self.zeilen(), ['alpha', 'beta'])

        self.tabelle.sortiere('#0')
        self.assertEqual(self.zeilen(), ['beta', 'alpha'])
        self.tabelle.sortiere('#0')
        self.assertEqual(self.zeilen(), ['alpha', 'beta'])

    def test_die_sortierung_ueberlebt_das_neu_einlesen(self):
        """
        Der Baum wird bei jedem Einlesen neu aufgebaut. Ohne erneutes
        Anwenden stuende die Liste danach wieder so da, wie die
        Verzeichnisse gelesen wurden.
        """
        self.tabelle.aktualisieren()
        self.tabelle.sortiere('#0')
        self.assertEqual(self.zeilen(), ['beta', 'alpha'])

        self.tabelle.aktualisieren()

        self.assertEqual(self.zeilen(), ['beta', 'alpha'])

    # --- Auswahl -----------------------------------------------------

    def test_auswahl_laesst_die_serverzeilen_weg(self):
        self.tabelle.setze_serverstand(
            [{'id': 'intern_gamma', 'version': '9.9', 'package_version': '1'}], [])
        self.tabelle.aktualisieren()
        self.tabelle.alles_markieren()

        self.assertEqual(sorted(self.tabelle.auswahl()), ['alpha', 'beta'])
        self.assertIn('intern_gamma', self.tabelle.auswahl_mit_server())
        self.assertFalse(self.tabelle.nur_server_ausgewaehlt())

    def test_nur_serverzeilen_ausgewaehlt(self):
        self.tabelle.setze_serverstand(
            [{'id': 'intern_gamma', 'version': '9.9', 'package_version': '1'}], [])
        self.tabelle.aktualisieren()
        self.tabelle.baum.selection_set(STAND.NUR_SERVER + 'intern_gamma')

        self.assertTrue(self.tabelle.nur_server_ausgewaehlt())
        self.assertEqual(self.tabelle.auswahl(), [])

    def test_markieren_meldet_sich_beim_fenster(self):
        """Ohne diesen Rueckruf blieben die Schaltflaechen ausgegraut."""
        self.tabelle.aktualisieren()
        vorher = len(self.gerufen)

        self.tabelle.alles_markieren()

        self.assertGreater(len(self.gerufen), vorher)

    # --- Hinweise ----------------------------------------------------

    def test_hinweise_lassen_sich_setzen(self):
        """
        Sie kommen erst nach dem Bauen dazu, weil sie in die Statuszeile
        schreiben. Geprueft wird nur, dass der Nachtrag durchlaeuft.
        """
        self.tabelle.aktualisieren()
        self.tabelle.hinweise((lambda _text: None, lambda: None))


if __name__ == '__main__':
    unittest.main()
