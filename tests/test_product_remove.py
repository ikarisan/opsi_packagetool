"""
Tests fuer bin/build/product-remove.py - das Entfernen eines Produkts
vom opsi-Server.

Das ist die einzige Funktion des Panels, die etwas unwiederbringlich
loescht. Entsprechend liegt der Schwerpunkt nicht darauf, dass sie
loescht, sondern darauf, dass sie es in den richtigen Faellen NICHT tut:

  * solange Clients das Produkt installiert haben,
  * und ebenso, solange sich das nicht nachsehen laesst. "Konnte nicht
    nachfragen" ist nicht dasselbe wie "niemand hat es" - nur die zweite
    Aussage erlaubt bedenkenloses Loeschen.
"""

import importlib.util
import io
import json
import os
import tempfile
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'build',
                           'product-remove.py')
SPEC = importlib.util.spec_from_file_location('product_remove', MODULE_PATH)
PR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PR)


def _repo(tmpdir, produkt='beispiel', prefix='intern_', im_depot=True):
    """Ein Serververzeichnis, wie es nach einem Bau aussieht."""
    repo = os.path.join(tmpdir, 'repo')
    depot = os.path.join(tmpdir, 'depot')
    for teil in ('products', 'build', 'dist'):
        os.makedirs(os.path.join(repo, teil, produkt)
                    if teil != 'dist' else os.path.join(repo, teil))
    for pfad, inhalt in (
        (os.path.join(repo, 'products', produkt, 'product.toml'), 'id = "x"\n'),
        (os.path.join(repo, 'build', produkt, 'gebaut.txt'), 'xxxxx'),
        (os.path.join(repo, 'dist', prefix + produkt + '_1.0-1.opsi'), 'paket'),
        (os.path.join(repo, 'dist', prefix + produkt + '_1.0-1.opsi.md5'), 'md5'),
        # Ein fremdes Paket, das nicht angefasst werden darf:
        (os.path.join(repo, 'dist', prefix + 'anderes_1.0-1.opsi'), 'fremd'),
    ):
        with io.open(pfad, 'w', encoding='utf-8') as handle:
            handle.write(inhalt)
    if im_depot:
        os.makedirs(os.path.join(depot, prefix + produkt, 'OPSI'))
        with io.open(os.path.join(depot, prefix + produkt, 'OPSI', 'control.toml'),
                     'w', encoding='utf-8') as handle:
            handle.write('[Product]\n')
    else:
        os.makedirs(depot)
    return repo, depot


class BestandTest(unittest.TestCase):
    def test_findet_quelle_build_pakete_und_depot(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            ergebnis = PR.bestand(repo, depot, 'intern_', 'beispiel')

        arten = sorted(e['art'] for e in ergebnis['eintraege'])
        self.assertEqual(arten, ['build', 'depot', 'paket', 'paket', 'quelle'])
        self.assertTrue(ergebnis['im_depot'])
        self.assertEqual(ergebnis['opsi_id'], 'intern_beispiel')

    def test_fremde_pakete_bleiben_unbeachtet(self):
        """
        dist/ enthaelt die Pakete aller Produkte. Das Praefix allein
        reicht nicht - es muss der ganze Produktname passen.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            ergebnis = PR.bestand(repo, depot, 'intern_', 'beispiel')

        pfade = " ".join(e['pfad'] for e in ergebnis['eintraege'])
        self.assertNotIn('anderes', pfade)

    def test_nicht_vorhandenes_produkt_liefert_leere_liste(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            ergebnis = PR.bestand(repo, depot, 'intern_', 'gibtsnicht')

        self.assertEqual(ergebnis['eintraege'], [])
        self.assertFalse(ergebnis['im_depot'])


class PaketmanagerAufrufTest(unittest.TestCase):
    """
    opsi-package-manager ohne -q/-v startet curses und scheiterte ohne
    Terminal mit "cbreak() returned ERR".
    """

    def test_ohne_curses_oberflaeche(self):
        aufrufe = []

        class Ergebnis:
            returncode = 0
            stdout = "removed"
            stderr = ""

        alt_which, alt_run = PR.shutil.which, PR.subprocess.run
        PR.shutil.which = lambda _name: "/usr/bin/opsi-package-manager"
        PR.subprocess.run = lambda befehl, **_kw: aufrufe.append(befehl) or Ergebnis()
        try:
            protokoll = []
            self.assertTrue(PR.entferne_vom_depot("intern_git-scm", protokoll))
        finally:
            PR.shutil.which, PR.subprocess.run = alt_which, alt_run
        self.assertEqual(aufrufe, [["/usr/bin/opsi-package-manager", "-v", "-r",
                                    "intern_git-scm"]])


class ProduktIdTest(unittest.TestCase):
    def test_pfadtraversierung_wird_vor_jedem_dateizugriff_abgelehnt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            puffer = io.StringIO()
            import contextlib
            with contextlib.redirect_stderr(puffer):
                code = PR.main([
                    'product-remove.py', '--remove', repo, depot, 'intern_', '..',
                    '--files'])

            self.assertEqual(code, 2)
            self.assertIn('Ungueltige Produkt-ID', puffer.getvalue())
            self.assertTrue(os.path.isdir(os.path.join(repo, 'products')))
            self.assertTrue(os.path.isdir(os.path.join(repo, 'build')))


class SperreTest(unittest.TestCase):
    """
    Der eigentliche Zweck der Uebung: nicht loeschen, wenn es weh tut.
    """

    def _lauf(self, argv, clients=(0, [], ""), monkeypatch_depot=True):
        """Ruft main() mit vorgegebener Client-Antwort und faengt das JSON."""
        alt_clients = PR.clients_mit_produkt
        alt_depot = PR.entferne_vom_depot
        entfernt = []
        PR.clients_mit_produkt = lambda _id: clients
        if monkeypatch_depot:
            PR.entferne_vom_depot = (
                lambda opsi_id, protokoll: entfernt.append(opsi_id) or True)
        import contextlib
        puffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(puffer):
                code = PR.main(['product-remove.py'] + argv)
        finally:
            PR.clients_mit_produkt = alt_clients
            PR.entferne_vom_depot = alt_depot
        return code, json.loads(puffer.getvalue().strip()), entfernt

    def test_mit_clients_wird_nicht_geloescht(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            code, daten, _ = self._lauf(
                ['--remove', repo, depot, 'intern_', 'beispiel'],
                clients=(3, ['a.lan', 'b.lan', 'c.lan'], ''))

            self.assertEqual(code, 1)
            self.assertIn('Sackgasse', daten['error'])
            # Und wirklich nichts angefasst:
            self.assertTrue(os.path.isdir(os.path.join(repo, 'products', 'beispiel')))
            self.assertTrue(os.path.isdir(os.path.join(repo, 'build', 'beispiel')))

    def test_unklare_lage_sperrt_ebenso(self):
        """
        'Konnte nicht nachsehen' ist nicht 'niemand hat es'. Ein
        abgeschalteter opsi-Dienst darf nicht dazu fuehren, dass
        bedenkenlos geloescht wird.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            code, daten, _ = self._lauf(
                ['--remove', repo, depot, 'intern_', 'beispiel'],
                clients=(0, [], 'opsi-cli nicht gefunden'))

        self.assertEqual(code, 1)
        self.assertIn('nicht nachsehen', daten['error'])

    def test_force_ueberstimmt_die_sperre(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            code, _daten, entfernt = self._lauf(
                ['--remove', repo, depot, 'intern_', 'beispiel', '--force'],
                clients=(3, ['a.lan'], ''))

            self.assertEqual(code, 0)
            self.assertEqual(entfernt, ['intern_beispiel'])
            self.assertFalse(os.path.exists(os.path.join(repo, 'products', 'beispiel')))

    def test_depot_fehler_behaelt_die_bauartefakte(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            alt_depot = PR.entferne_vom_depot
            try:
                PR.entferne_vom_depot = lambda _id, protokoll: (
                    protokoll.append('FEHLER beim Entfernen vom Depot') or False)
                code, daten, _ = self._lauf(
                    ['--remove', repo, depot, 'intern_', 'beispiel'],
                    monkeypatch_depot=False)
            finally:
                PR.entferne_vom_depot = alt_depot

            self.assertEqual(code, 1)
            self.assertIn('nicht vom Depot entfernt', daten['error'])
            self.assertTrue(os.path.isdir(os.path.join(repo, 'products', 'beispiel')))
            self.assertTrue(os.path.isdir(os.path.join(repo, 'build', 'beispiel')))
            self.assertTrue(os.path.exists(
                os.path.join(repo, 'dist', 'intern_beispiel_1.0-1.opsi')))

    def test_nur_dateien_laesst_das_depot_in_ruhe(self):
        """
        Ohne --depot wird der opsi-package-manager nicht gerufen. Dann
        ist auch die Client-Sperre gegenstandslos: die Dateien im
        Serververzeichnis lassen sich durch erneutes Hochladen
        wiederherstellen, der Depot-Eintrag nicht.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            code, _daten, entfernt = self._lauf(
                ['--remove', repo, depot, 'intern_', 'beispiel', '--files'],
                clients=(5, ['a.lan'], ''))

            self.assertEqual(code, 0)
            self.assertEqual(entfernt, [])
            self.assertFalse(os.path.exists(os.path.join(repo, 'products', 'beispiel')))
            # Das Depotverzeichnis wird nie von Hand angefasst.
            self.assertTrue(os.path.isdir(os.path.join(depot, 'intern_beispiel')))


class LoeschenTest(unittest.TestCase):
    def _lauf_ohne_clients(self, argv):
        alt = PR.clients_mit_produkt
        alt_depot = PR.entferne_vom_depot
        PR.clients_mit_produkt = lambda _id: (0, [], "")
        PR.entferne_vom_depot = lambda opsi_id, protokoll: True
        import contextlib
        puffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(puffer):
                code = PR.main(['product-remove.py'] + argv)
        finally:
            PR.clients_mit_produkt = alt
            PR.entferne_vom_depot = alt_depot
        return code, json.loads(puffer.getvalue().strip())

    def test_entfernt_quelle_build_und_pakete(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            code, _ = self._lauf_ohne_clients(
                ['--remove', repo, depot, 'intern_', 'beispiel'])

            self.assertEqual(code, 0)
            self.assertFalse(os.path.exists(os.path.join(repo, 'products', 'beispiel')))
            self.assertFalse(os.path.exists(os.path.join(repo, 'build', 'beispiel')))
            self.assertFalse(os.path.exists(
                os.path.join(repo, 'dist', 'intern_beispiel_1.0-1.opsi')))
            # Das fremde Paket ueberlebt.
            self.assertTrue(os.path.exists(
                os.path.join(repo, 'dist', 'intern_anderes_1.0-1.opsi')))

    def test_inventory_aendert_nichts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            code, daten = self._lauf_ohne_clients(
                ['--inventory', repo, depot, 'intern_', 'beispiel'])

            self.assertEqual(code, 0)
            self.assertEqual(len(daten['produkte']), 1)
            self.assertTrue(os.path.isdir(os.path.join(repo, 'products', 'beispiel')))
            self.assertTrue(os.path.isdir(os.path.join(depot, 'intern_beispiel')))

    def test_mehrere_produkte_in_einem_lauf(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir, 'eins')
            os.makedirs(os.path.join(repo, 'products', 'zwei'))
            code, daten = self._lauf_ohne_clients(
                ['--inventory', repo, depot, 'intern_', 'eins', 'zwei'])

        self.assertEqual(code, 0)
        self.assertEqual([p['produkt'] for p in daten['produkte']],
                         ['eins', 'zwei'])


if __name__ == '__main__':
    unittest.main()
