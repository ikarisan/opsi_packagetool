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


PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', 'transport.py')
SPEC = importlib.util.spec_from_file_location('transport_bundle', PATH)
TRANSPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSPORT)


def _write(root, rel_path, content='x'):
    path = os.path.join(root, *rel_path.split('/'))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(content)


class StagingLastTest(unittest.TestCase):
    """
    Der Merkzettel reist im Archiv mit, als LETZTER Eintrag: tar packt der
    Reihe nach aus, bei einem Abbruch fehlt er also. Frueher schrieb eine
    eigene Verbindung ihn hinterher.
    """

    MANIFEST = {'bin/build/generate.py': 'abc123'}

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.root = os.path.join(self._folder.name, 'repo')
        for rel_path in ('bin/build/generate.py', 'bin/win/config.toml',
                        'common/CLIENT_DATA/setup.opsiscript', 'framework.toml',
                        'products/a/product.toml', 'products/a/files/setup.msi',
                        'products/b/product.toml', 'products/b/files/setup.msi',
                        'build/a/alt.opsi', 'dist/a.opsi',
                        'logs/panel-2026-09-19_214700.log'):
            _write(self.root, rel_path)
        self.archive = os.path.join(self._folder.name, 'archiv.tar.gz')

    def tearDown(self):
        self._folder.cleanup()

    def names_and_staging(self):
        with tarfile.open(self.archive) as tar:
            names = tar.getnames()
            staging = json.loads(tar.extractfile(TRANSPORT.TOOL_STAMP).read())
        return names, staging

    def test_repository(self):
        TRANSPORT.pack_repository(self.archive, ['a'], self.MANIFEST, root=self.root)
        names, staging = self.names_and_staging()

        self.assertEqual(names[-1], TRANSPORT.TOOL_STAMP)
        self.assertEqual(staging, self.MANIFEST)
        self.assertIn('products/a/files/setup.msi', names)
        self.assertNotIn('products/b/files/setup.msi', names)
        self.assertIn('products/b/product.toml', names)
        for excluded in ('bin/win/config.toml', 'build/a/alt.opsi', 'dist/a.opsi',
                         'logs/panel-2026-09-19_214700.log'):
            self.assertNotIn(excluded, names)

    def test_werkzeuge(self):
        TRANSPORT.pack_tools(self.archive, self.MANIFEST, root=self.root)
        names, staging = self.names_and_staging()

        self.assertEqual(names[-1], TRANSPORT.TOOL_STAMP)
        self.assertEqual(staging, self.MANIFEST)
        self.assertIn('bin/build/generate.py', names)
        self.assertFalse([n for n in names if n.startswith('products')])
        self.assertNotIn('bin/win/config.toml', names)


class RsyncCommandTest(unittest.TestCase):
    def command(self):
        return TRANSPORT.rsync_command('/mnt/e/repo', '/tmp/merkzettel', 'u@h',
                                      '/srv/repo', 'ssh -o BatchMode=yes')

    def test_merkzettel_als_zweite_quelle(self):
        self.assertEqual(self.command()[-3:],
                         ['/mnt/e/repo/', '/tmp/merkzettel/', 'u@h:/srv/repo/'])

    def test_erst_am_ende_an_ihren_platz(self):
        """Sonst kaeme der Merkzettel vor den Werkzeugen an, die er beschreibt."""
        self.assertIn('--delay-updates', self.command())

    def test_keine_ausnahme_mehr_fuer_den_merkzettel(self):
        self.assertNotIn('/' + TRANSPORT.TOOL_STAMP, self.command())


class PackagesUnpackTest(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.target = self._folder.name

    def tearDown(self):
        self._folder.cleanup()

    @staticmethod
    def stream(files):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w') as tar:
            for name, content in files:
                data = content.encode('utf-8')
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        buffer.seek(0)
        return buffer

    def test_legt_pakete_flach_ab_und_ordnet_sie_zu(self):
        fetched = TRANSPORT.unpack_packages(self.stream([
            ('build/a/intern_a_1.0-1.opsi', 'opsi'),
            ('build/a/intern_a_1.0-1.opsi.md5', 'md5'),
            ('build/b/intern_b_2.0-3.opsi', 'opsi'),
        ]), self.target)

        self.assertEqual(fetched, {'a': ['intern_a_1.0-1.opsi', 'intern_a_1.0-1.opsi.md5'],
                                  'b': ['intern_b_2.0-3.opsi']})
        self.assertTrue(os.path.isfile(os.path.join(self.target, 'intern_b_2.0-3.opsi')))

    def test_uebergeht_fremde_und_gefaehrliche_namen(self):
        fetched = TRANSPORT.unpack_packages(self.stream([
            ('build/a/../../boese.opsi', 'x'),
            ('build/../x.opsi', 'x'),
            ('etc/passwd', 'x'),
            ('build/a/notizen.txt', 'x'),
        ]), self.target)

        self.assertEqual(fetched, {})
        self.assertEqual(os.listdir(self.target), [])

    def test_leerer_strom_heisst_nichts_zu_holen(self):
        self.assertEqual(TRANSPORT.unpack_packages(io.BytesIO(b''), self.target), {})
        self.assertEqual(TRANSPORT.unpack_packages(self.stream([]), self.target), {})


if __name__ == '__main__':
    unittest.main()
