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


def _repo(tmpdir, product='beispiel', prefix='intern_', in_depot=True):
    """Ein Serververzeichnis, wie es nach einem Bau aussieht."""
    repo = os.path.join(tmpdir, 'repo')
    depot = os.path.join(tmpdir, 'depot')
    for part in ('products', 'build', 'dist'):
        os.makedirs(os.path.join(repo, part, product)
                    if part != 'dist' else os.path.join(repo, part))
    for path, content in (
        (os.path.join(repo, 'products', product, 'product.toml'), 'id = "x"\n'),
        (os.path.join(repo, 'build', product, 'gebaut.txt'), 'xxxxx'),
        (os.path.join(repo, 'dist', prefix + product + '_1.0-1.opsi'), 'paket'),
        (os.path.join(repo, 'dist', prefix + product + '_1.0-1.opsi.md5'), 'md5'),
        # Ein fremdes Paket, das nicht angefasst werden darf:
        (os.path.join(repo, 'dist', prefix + 'anderes_1.0-1.opsi'), 'fremd'),
    ):
        with io.open(path, 'w', encoding='utf-8') as handle:
            handle.write(content)
    if in_depot:
        os.makedirs(os.path.join(depot, prefix + product, 'OPSI'))
        with io.open(os.path.join(depot, prefix + product, 'OPSI', 'control.toml'),
                     'w', encoding='utf-8') as handle:
            handle.write('[Product]\n')
    else:
        os.makedirs(depot)
    return repo, depot


class InventoryTest(unittest.TestCase):
    def test_findet_quelle_build_pakete_und_depot(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            result = PR.inventory(repo, depot, 'intern_', 'beispiel')

        kinds = sorted(e['kind'] for e in result['entries'])
        self.assertEqual(kinds, ['build', 'depot', 'paket', 'paket', 'quelle'])
        self.assertTrue(result['in_depot'])
        self.assertEqual(result['opsi_id'], 'intern_beispiel')

    def test_fremde_pakete_bleiben_unbeachtet(self):
        """
        dist/ enthaelt die Pakete aller Produkte. Das Praefix allein
        reicht nicht - es muss der ganze Produktname passen.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            result = PR.inventory(repo, depot, 'intern_', 'beispiel')

        paths = " ".join(e['path'] for e in result['entries'])
        self.assertNotIn('anderes', paths)

    def test_nicht_vorhandenes_produkt_liefert_leere_liste(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            result = PR.inventory(repo, depot, 'intern_', 'gibtsnicht')

        self.assertEqual(result['entries'], [])
        self.assertFalse(result['in_depot'])


class PackageManagerCallTest(unittest.TestCase):
    """
    opsi-package-manager ohne -q/-v startet curses und scheiterte ohne
    Terminal mit "cbreak() returned ERR".
    """

    def test_ohne_curses_oberflaeche(self):
        calls = []

        class Result:
            returncode = 0
            stdout = "removed"
            stderr = ""

        old_which, old_run = PR.shutil.which, PR.subprocess.run
        PR.shutil.which = lambda _name: "/usr/bin/opsi-package-manager"
        PR.subprocess.run = lambda command, **_kw: calls.append(command) or Result()
        try:
            log = []
            self.assertTrue(PR.remove_from_depot("intern_git-scm", log))
        finally:
            PR.shutil.which, PR.subprocess.run = old_which, old_run
        self.assertEqual(calls, [["/usr/bin/opsi-package-manager", "-v", "-r",
                                    "intern_git-scm"]])


class ProductIdTest(unittest.TestCase):
    def test_pfadtraversierung_wird_vor_jedem_dateizugriff_abgelehnt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            buffer = io.StringIO()
            import contextlib
            with contextlib.redirect_stderr(buffer):
                code = PR.main([
                    'product-remove.py', '--remove', repo, depot, 'intern_', '..',
                    '--files'])

            self.assertEqual(code, 2)
            self.assertIn('Ungueltige Produkt-ID', buffer.getvalue())
            self.assertTrue(os.path.isdir(os.path.join(repo, 'products')))
            self.assertTrue(os.path.isdir(os.path.join(repo, 'build')))


class LockTest(unittest.TestCase):
    """
    Der eigentliche Zweck der Uebung: nicht loeschen, wenn es weh tut.
    """

    def _run(self, argv, clients=(0, [], ""), monkeypatch_depot=True):
        """Ruft main() mit vorgegebener Client-Antwort und faengt das JSON."""
        old_clients = PR.clients_with_product
        old_depot = PR.remove_from_depot
        removed = []
        PR.clients_with_product = lambda _id: clients
        if monkeypatch_depot:
            PR.remove_from_depot = (
                lambda opsi_id, log: removed.append(opsi_id) or True)
        import contextlib
        buffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(buffer):
                code = PR.main(['product-remove.py'] + argv)
        finally:
            PR.clients_with_product = old_clients
            PR.remove_from_depot = old_depot
        return code, json.loads(buffer.getvalue().strip()), removed

    def test_mit_clients_wird_nicht_geloescht(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            code, data, _ = self._run(
                ['--remove', repo, depot, 'intern_', 'beispiel'],
                clients=(3, ['a.lan', 'b.lan', 'c.lan'], ''))

            self.assertEqual(code, 1)
            self.assertIn('Sackgasse', data['error'])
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
            code, data, _ = self._run(
                ['--remove', repo, depot, 'intern_', 'beispiel'],
                clients=(0, [], 'opsi-cli nicht gefunden'))

        self.assertEqual(code, 1)
        self.assertIn('nicht nachsehen', data['error'])

    def test_force_ueberstimmt_die_sperre(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            code, _data, removed = self._run(
                ['--remove', repo, depot, 'intern_', 'beispiel', '--force'],
                clients=(3, ['a.lan'], ''))

            self.assertEqual(code, 0)
            self.assertEqual(removed, ['intern_beispiel'])
            self.assertFalse(os.path.exists(os.path.join(repo, 'products', 'beispiel')))

    def test_depot_fehler_behaelt_die_bauartefakte(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            old_depot = PR.remove_from_depot
            try:
                PR.remove_from_depot = lambda _id, log: (
                    log.append('FEHLER beim Entfernen vom Depot') or False)
                code, data, _ = self._run(
                    ['--remove', repo, depot, 'intern_', 'beispiel'],
                    monkeypatch_depot=False)
            finally:
                PR.remove_from_depot = old_depot

            self.assertEqual(code, 1)
            self.assertIn('nicht vom Depot entfernt', data['error'])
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
            code, _data, removed = self._run(
                ['--remove', repo, depot, 'intern_', 'beispiel', '--files'],
                clients=(5, ['a.lan'], ''))

            self.assertEqual(code, 0)
            self.assertEqual(removed, [])
            self.assertFalse(os.path.exists(os.path.join(repo, 'products', 'beispiel')))
            # Das Depotverzeichnis wird nie von Hand angefasst.
            self.assertTrue(os.path.isdir(os.path.join(depot, 'intern_beispiel')))


class DeleteTest(unittest.TestCase):
    def _run_without_clients(self, argv):
        old = PR.clients_with_product
        old_depot = PR.remove_from_depot
        PR.clients_with_product = lambda _id: (0, [], "")
        PR.remove_from_depot = lambda opsi_id, log: True
        import contextlib
        buffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(buffer):
                code = PR.main(['product-remove.py'] + argv)
        finally:
            PR.clients_with_product = old
            PR.remove_from_depot = old_depot
        return code, json.loads(buffer.getvalue().strip())

    def test_entfernt_quelle_build_und_pakete(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir)
            code, _ = self._run_without_clients(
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
            code, data = self._run_without_clients(
                ['--inventory', repo, depot, 'intern_', 'beispiel'])

            self.assertEqual(code, 0)
            self.assertEqual(len(data['products']), 1)
            self.assertTrue(os.path.isdir(os.path.join(repo, 'products', 'beispiel')))
            self.assertTrue(os.path.isdir(os.path.join(depot, 'intern_beispiel')))

    def test_mehrere_produkte_in_einem_lauf(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo, depot = _repo(tmpdir, 'eins')
            os.makedirs(os.path.join(repo, 'products', 'zwei'))
            code, data = self._run_without_clients(
                ['--inventory', repo, depot, 'intern_', 'eins', 'zwei'])

        self.assertEqual(code, 0)
        self.assertEqual([p['product'] for p in data['products']],
                         ['eins', 'zwei'])


if __name__ == '__main__':
    unittest.main()
