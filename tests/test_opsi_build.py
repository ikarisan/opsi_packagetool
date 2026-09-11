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
import unittest


WURZEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def _bash():
    bash = shutil.which('bash')
    if not bash:
        return None
    try:
        geht = subprocess.run(
            [bash, '-c', 'command -v python3 >/dev/null && python3 -c "import tomllib"'],
            capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None
    return bash if geht else None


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
class OpsiBuildErgebnisTest(unittest.TestCase):
    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self.wurzel = self._ordner.name
        for teil in ('bin', 'common'):
            shutil.copytree(os.path.join(WURZEL, teil), os.path.join(self.wurzel, teil),
                            ignore=shutil.ignore_patterns('__pycache__', 'config.toml'))
        for name in ('gut', 'auch-gut'):
            self.produkt(name)
        # Ohne [source] type bricht generate.py ab.
        self.produkt('kaputt', TOML.format('kaputt').replace('type      = "delldup"\n', ''))

    def tearDown(self):
        self._ordner.cleanup()

    def produkt(self, name, toml=None):
        verzeichnis = os.path.join(self.wurzel, 'products', name)
        os.makedirs(os.path.join(verzeichnis, 'files'))
        with open(os.path.join(verzeichnis, 'product.toml'), 'w', encoding='utf-8') as h:
            h.write(toml or TOML.format(name))
        with open(os.path.join(verzeichnis, 'files', 'bios.exe'), 'wb') as h:
            h.write(b'MZ' + b'\0' * 62)
        with open(os.path.join(verzeichnis, 'probe.json'), 'w', encoding='utf-8') as h:
            json.dump({'installer': 'bios.exe', 'size': 64, 'version': '5.2.1',
                       'detected_type': ''}, h)

    def baue(self, *argumente):
        skript = os.path.join(self.wurzel, 'bin', 'build', 'opsi-build.sh')
        lauf = subprocess.run([BASH, skript.replace('\\', '/'), '--no-package', *argumente],
                              capture_output=True, text=True, timeout=300)
        zeilen = [z.strip() for z in lauf.stdout.splitlines()]
        return lauf, [z for z in zeilen if z.startswith('OFW-ERGEBNIS')], zeilen

    def test_ergebniszeile_nennt_erfolg_und_fehlschlag(self):
        lauf, ergebnis, zeilen = self.baue('gut', 'kaputt', 'auch-gut')

        self.assertEqual(ergebnis,
                         ['OFW-ERGEBNIS erfolgreich=gut,auch-gut fehlgeschlagen=kaputt'],
                         lauf.stdout + lauf.stderr)
        self.assertEqual(zeilen[-1], ergebnis[0], 'die Ergebniszeile steht zuletzt')
        self.assertEqual(lauf.returncode, 1)

    def test_alles_gut(self):
        lauf, ergebnis, _ = self.baue('gut', 'auch-gut')

        self.assertEqual(ergebnis, ['OFW-ERGEBNIS erfolgreich=gut,auch-gut fehlgeschlagen='],
                         lauf.stdout + lauf.stderr)
        self.assertEqual(lauf.returncode, 0)

    def test_nach_dem_ersten_fehler_aufhoeren(self):
        lauf, ergebnis, _ = self.baue('--stop-on-error', 'kaputt', 'gut')

        self.assertEqual(ergebnis, ['OFW-ERGEBNIS erfolgreich= fehlgeschlagen=kaputt'],
                         lauf.stdout + lauf.stderr)
        self.assertNotIn('Produkt: gut', lauf.stdout)


if __name__ == '__main__':
    unittest.main()
