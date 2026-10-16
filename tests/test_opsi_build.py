"""
Tests fuer bin/build/opsi-build.sh - soweit er sich ohne opsi pruefen
laesst: mit --no-package, in einem Wegwerf-Repository.

Im Mittelpunkt steht die Ergebniszeile. Das Panel ruft das Skript fuer
alle Produkte in einer SSH-Verbindung auf und erfaehrt nur aus ihr, welche
davon geklappt haben.
"""

import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest


ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def _bash():
    bash = shutil.which('bash')
    if not bash:
        return None
    try:
        passes = subprocess.run(
            [bash, '-c', 'command -v python3 >/dev/null && python3 -c "import tomllib"'],
            capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None
    return bash if passes else None


BASH = _bash()

TOML = '''\
[product]
id   = "{0}"
name = "Test {0}"

[source]
installer = "files/bios.exe"
type      = "delldup"
version   = "1.0.0"

[install]
exitCodesOk = [0]
'''


@unittest.skipUnless(BASH, 'bash mit python3 >= 3.11 ist nicht verfuegbar')
class OpsiBuildResultTest(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.root = self._folder.name
        for part in ('bin', 'common'):
            shutil.copytree(os.path.join(ROOT, part), os.path.join(self.root, part),
                            ignore=shutil.ignore_patterns('__pycache__', 'config.toml'))
        for name in ('gut', 'auch-gut'):
            self.product(name)
        # Ohne [source] type bricht generate.py ab.
        self.product('kaputt', TOML.format('kaputt').replace('type      = "delldup"\n', ''))

    def tearDown(self):
        self._folder.cleanup()

    def product(self, name, toml=None):
        directory = os.path.join(self.root, 'products', name)
        os.makedirs(os.path.join(directory, 'files'))
        with open(os.path.join(directory, 'product.toml'), 'w', encoding='utf-8') as h:
            h.write(toml or TOML.format(name))
        with open(os.path.join(directory, 'files', 'bios.exe'), 'wb') as h:
            h.write(b'MZ' + b'\0' * 62)
        with open(os.path.join(directory, 'probe.json'), 'w', encoding='utf-8') as h:
            json.dump({'installer': 'bios.exe', 'size': 64, 'version': '5.2.1',
                       'detected_type': ''}, h)

    def build(self, *arguments):
        script = os.path.join(self.root, 'bin', 'build', 'opsi-build.sh')
        run = subprocess.run([BASH, script.replace('\\', '/'), '--no-package', *arguments],
                              capture_output=True, text=True, timeout=300)
        lines = [z.strip() for z in run.stdout.splitlines()]
        return run, [z for z in lines if z.startswith('OFW-ERGEBNIS')], lines

    def test_ergebniszeile_nennt_erfolg_und_fehlschlag(self):
        run, result, lines = self.build('gut', 'kaputt', 'auch-gut')

        self.assertEqual(result,
                         ['OFW-ERGEBNIS erfolgreich=gut,auch-gut fehlgeschlagen=kaputt'],
                         run.stdout + run.stderr)
        self.assertEqual(lines[-1], result[0], 'die Ergebniszeile steht zuletzt')
        self.assertEqual(run.returncode, 1)

    def test_alles_gut(self):
        run, result, _ = self.build('gut', 'auch-gut')

        self.assertEqual(result, ['OFW-ERGEBNIS erfolgreich=gut,auch-gut fehlgeschlagen='],
                         run.stdout + run.stderr)
        self.assertEqual(run.returncode, 0)

    def test_nach_dem_ersten_fehler_aufhoeren(self):
        run, result, _ = self.build('--stop-on-error', 'kaputt', 'gut')

        self.assertEqual(result, ['OFW-ERGEBNIS erfolgreich= fehlgeschlagen=kaputt'],
                         run.stdout + run.stderr)
        self.assertNotIn('Produkt: gut', run.stdout)

    def package(self, text):
        path = os.path.join(self.root, 'products', 'gut', 'product.toml')
        with open(path, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
        return path

    def test_bump_handles_commented_header_quoted_key_and_crlf(self):
        text = TOML.format('gut').replace('\n', '\r\n')
        path = self.package(text + '[package] # Paket\r\n"version" = 4 # bleibt')
        run, result, _ = self.build('--bump', 'gut')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        with open(path, 'rb') as handle:
            actual = handle.read()
        self.assertEqual(tomllib.loads(actual.decode())['package']['version'], 5)
        self.assertTrue(actual.endswith(b'# bleibt'))
        self.assertNotIn(b'\n', actual.replace(b'\r\n', b''))
        self.assertIn('erfolgreich=gut fehlgeschlagen=', result[0])

    def test_bump_changes_real_package_not_embedded_example(self):
        text = TOML.format('gut').replace('[product]', (
            '[product]\nadvice = \'\'\'\n[package]\nversion = 90\n\'\'\''))
        path = self.package(text + '\n[package]\nversion = 4\n')
        run, _, _ = self.build('--bump', 'gut')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        with open(path, 'rb') as handle:
            actual = tomllib.load(handle)
        expected = tomllib.loads(text + '\n[package]\nversion = 4\n')
        expected['package']['version'] = 5
        self.assertEqual(actual, expected)

    def test_invalid_bump_blocks_generation_and_preserves_file(self):
        for package in ('', '\n[package]\nversion = true\n',
                        '\n[package]\nversion = 1.5\n',
                        '\n[package]\nversion = "kein integer"\n'):
            with self.subTest(package=package):
                text = TOML.format('gut') + package
                path = self.package(text)
                run, result, _ = self.build('--bump', 'gut')
                self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertEqual(result, ['OFW-ERGEBNIS erfolgreich= fehlgeschlagen=gut'])
                with open(path, encoding='utf-8', newline='') as handle:
                    self.assertEqual(handle.read(), text)
                self.assertFalse(os.path.exists(os.path.join(self.root, 'build', 'gut')))


if __name__ == '__main__':
    unittest.main()
