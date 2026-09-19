"""
Tests fuer das Buendeln der SSH-Verbindungen in bin/win/transport.py:
je Phase eine Verbindung statt einer je Produkt und Schritt.

Ein echter Server ist dafuer nicht noetig - geprueft wird, was ueber die
Leitung gehen soll: die Archive fuer das Hochladen, der rsync-Aufruf und
das Auspacken beim Abholen.
"""

import importlib.util
import io
import json
import os
import tarfile
import tempfile
import unittest


PFAD = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', 'transport.py')
SPEC = importlib.util.spec_from_file_location('transport_buendel', PFAD)
TRANSPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSPORT)


def _schreibe(wurzel, relpfad, inhalt='x'):
    pfad = os.path.join(wurzel, *relpfad.split('/'))
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, 'w', encoding='utf-8') as handle:
        handle.write(inhalt)


class MerkzettelZuletztTest(unittest.TestCase):
    """
    Der Merkzettel reist im Archiv mit, als LETZTER Eintrag: tar packt der
    Reihe nach aus, bei einem Abbruch fehlt er also. Frueher schrieb eine
    eigene Verbindung ihn hinterher.
    """

    MANIFEST = {'bin/build/generate.py': 'abc123'}

    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self.wurzel = os.path.join(self._ordner.name, 'repo')
        for relpfad in ('bin/build/generate.py', 'bin/win/config.toml',
                        'common/CLIENT_DATA/setup.opsiscript', 'framework.toml',
                        'products/a/product.toml', 'products/a/files/setup.msi',
                        'products/b/product.toml', 'products/b/files/setup.msi',
                        'build/a/alt.opsi', 'dist/a.opsi'):
            _schreibe(self.wurzel, relpfad)
        self.archiv = os.path.join(self._ordner.name, 'archiv.tar.gz')

    def tearDown(self):
        self._ordner.cleanup()

    def namen_und_merkzettel(self):
        with tarfile.open(self.archiv) as tar:
            namen = tar.getnames()
            merkzettel = json.loads(tar.extractfile(TRANSPORT.TOOL_STAMP).read())
        return namen, merkzettel

    def test_repository(self):
        TRANSPORT.packe_repository(self.archiv, ['a'], self.MANIFEST, wurzel=self.wurzel)
        namen, merkzettel = self.namen_und_merkzettel()

        self.assertEqual(namen[-1], TRANSPORT.TOOL_STAMP)
        self.assertEqual(merkzettel, self.MANIFEST)
        self.assertIn('products/a/files/setup.msi', namen)
        self.assertNotIn('products/b/files/setup.msi', namen)
        self.assertIn('products/b/product.toml', namen)
        for ausgeschlossen in ('bin/win/config.toml', 'build/a/alt.opsi', 'dist/a.opsi'):
            self.assertNotIn(ausgeschlossen, namen)

    def test_werkzeuge(self):
        TRANSPORT.packe_werkzeuge(self.archiv, self.MANIFEST, wurzel=self.wurzel)
        namen, merkzettel = self.namen_und_merkzettel()

        self.assertEqual(namen[-1], TRANSPORT.TOOL_STAMP)
        self.assertEqual(merkzettel, self.MANIFEST)
        self.assertIn('bin/build/generate.py', namen)
        self.assertFalse([n for n in namen if n.startswith('products')])
        self.assertNotIn('bin/win/config.toml', namen)


class RsyncBefehlTest(unittest.TestCase):
    def befehl(self):
        return TRANSPORT.rsync_befehl('/mnt/e/repo', '/tmp/merkzettel', 'u@h',
                                      '/srv/repo', 'ssh -o BatchMode=yes')

    def test_merkzettel_als_zweite_quelle(self):
        self.assertEqual(self.befehl()[-3:],
                         ['/mnt/e/repo/', '/tmp/merkzettel/', 'u@h:/srv/repo/'])

    def test_erst_am_ende_an_ihren_platz(self):
        """Sonst kaeme der Merkzettel vor den Werkzeugen an, die er beschreibt."""
        self.assertIn('--delay-updates', self.befehl())

    def test_keine_ausnahme_mehr_fuer_den_merkzettel(self):
        self.assertNotIn('/' + TRANSPORT.TOOL_STAMP, self.befehl())


class PaketeAuspackenTest(unittest.TestCase):
    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self.ziel = self._ordner.name

    def tearDown(self):
        self._ordner.cleanup()

    @staticmethod
    def strom(dateien):
        puffer = io.BytesIO()
        with tarfile.open(fileobj=puffer, mode='w') as tar:
            for name, inhalt in dateien:
                daten = inhalt.encode('utf-8')
                info = tarfile.TarInfo(name)
                info.size = len(daten)
                tar.addfile(info, io.BytesIO(daten))
        puffer.seek(0)
        return puffer

    def test_legt_pakete_flach_ab_und_ordnet_sie_zu(self):
        geholt = TRANSPORT.packe_pakete_aus(self.strom([
            ('build/a/intern_a_1.0-1.opsi', 'opsi'),
            ('build/a/intern_a_1.0-1.opsi.md5', 'md5'),
            ('build/b/intern_b_2.0-3.opsi', 'opsi'),
        ]), self.ziel)

        self.assertEqual(geholt, {'a': ['intern_a_1.0-1.opsi', 'intern_a_1.0-1.opsi.md5'],
                                  'b': ['intern_b_2.0-3.opsi']})
        self.assertTrue(os.path.isfile(os.path.join(self.ziel, 'intern_b_2.0-3.opsi')))

    def test_uebergeht_fremde_und_gefaehrliche_namen(self):
        geholt = TRANSPORT.packe_pakete_aus(self.strom([
            ('build/a/../../boese.opsi', 'x'),
            ('build/../x.opsi', 'x'),
            ('etc/passwd', 'x'),
            ('build/a/notizen.txt', 'x'),
        ]), self.ziel)

        self.assertEqual(geholt, {})
        self.assertEqual(os.listdir(self.ziel), [])

    def test_leerer_strom_heisst_nichts_zu_holen(self):
        self.assertEqual(TRANSPORT.packe_pakete_aus(io.BytesIO(b''), self.ziel), {})
        self.assertEqual(TRANSPORT.packe_pakete_aus(self.strom([]), self.ziel), {})


if __name__ == '__main__':
    unittest.main()
