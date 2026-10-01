"""
Tests fuer den Installertyp "treiberpaket" - Treiberpaket (.inf-Dateien).

Anlass war der Treiber zum Brother PT-9700PC: ein WinZip-Entpacker, darin
ein InstallShield-Setup, das sich nicht still ausfuehren laesst, und
daneben der eigentliche Treiber als .inf mit signiertem Katalog. Der Typ
spielt den Treiber ueber pnputil ein, am Setup vorbei.

Geprueft wird die ganze Kette, soweit sie ohne Client pruefbar ist: die
Typtabelle, der Bau, das Lesen der .inf, das Erkennen des Archivs und das
Anlegen eines Produkts. Kein Test ruft pnputil auf.
"""

import base64
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(__file__)


def _load(name, *path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(HERE, '..', *path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GEN = _load('generate', 'bin', 'build', 'generate.py')
PROBE = _load('probe', 'bin', 'win', 'probe.py')
REVIEW = _load('review', 'bin', 'win', 'review.py')
NEW = _load('newproduct', 'bin', 'win', 'newproduct.py')

SPEC = GEN.INSTALLER_TYPES['treiberpaket']

# Die .inf des Brother PT-9700PC, gekuerzt auf das, was gelesen wird.
# Kodiert wie das Original: ANSI, mit %Verweisen% auf [Strings].
INF = (
    '; Kommentar mit "Anfuehrungszeichen"; und Semikolon\r\n'
    '[Strings]\r\n'
    'DriverModelName="Brother PT-9700PC"\r\n'
    'PnPID="BrotherPT-9700PC0268"\r\n'
    '\r\n'
    '[Version]\r\n'
    'Signature="$Windows NT$"\r\n'
    'Provider="Brother"\r\n'
    'Class=Printer\r\n'
    'DriverVer=08/29/2011,1.03.00.00\r\n'
    'DriverPackageDisplayName=%DriverModelName%\r\n'
    'CatalogFile=BSP970v.cat   ; die Signatur\r\n'
    '\r\n'
    '[Manufacturer]\r\n'
    '"Brother"=PRINTERS, NTamd64\r\n'
    '\r\n'
    '[PRINTERS.NTamd64]\r\n'
    '%DriverModelName%=INSTALL,USBPRINT\\%PnPID%,%PnPID%\r\n'
).encode('cp1252')


class TypeTableTest(unittest.TestCase):

    def test_name_fuer_die_oberflaeche(self):
        self.assertEqual(SPEC['label'], 'Treiberpaket (.inf-Dateien)')

    def test_jeder_typ_hat_einen_namen(self):
        # Die Auswahl im Fenster zeigt die Schluessel; der Mouse-Over
        # erklaert sie. Ein neuer Typ ohne Namen bliebe dort stumm.
        for name, spec in GEN.INSTALLER_TYPES.items():
            self.assertTrue(spec['label'], name + ' ohne Klartextnamen')

    def test_aufruf_ueber_pnputil(self):
        command = GEN.render_install_command('treiberpaket', 'bsp970v.inf', 'x', {})
        self.assertEqual(command,
                         'pnputil.exe /add-driver "%ScriptPath%\\files\\bsp970v.inf" /install')

    def test_259_ist_erfolg_mit_erklaerung(self):
        # Laut Microsoft: kein passendes Geraet angeschlossen. Bei einem
        # USB-Drucker, der nicht steckt, ist das der Normalfall.
        self.assertIn(259, SPEC['ok_codes'])
        self.assertIn('Geraet', SPEC['code_notes'][259])
        for text in SPEC['code_notes'].values():
            # Der Text steht am Client in einem opsi-script-Literal und in
            # einer Liste, die an | getrennt wird.
            for char in '"\'|$':
                self.assertNotIn(char, text)

    def test_ueberinstallieren_ist_vorgabe(self):
        # Eine neuere Fassung kommt neben die alte in den Treiberspeicher.
        self.assertTrue(GEN.resolve_overinstall(SPEC, {}, True))
        self.assertFalse(GEN.resolve_overinstall(SPEC, {'overinstall': False}, True))
        # Die uebrigen Typen behalten ihre Regel.
        self.assertFalse(GEN.resolve_overinstall(GEN.INSTALLER_TYPES['msi'], {}, True))

    def test_entfernbar(self):
        self.assertEqual(GEN.resolve_uninstall(SPEC, {})[0], True)

    def test_keine_opsi_variable_im_erkennungsbefehl(self):
        import re
        command = SPEC['detect_command'].replace('{installer_name}', 'bsp970v.inf')
        self.assertIsNone(re.search(r'\$\w+\$', command))
        self.assertNotIn("'", command)   # o_str() nimmt dann einfache Zeichen


class BuildTest(unittest.TestCase):
    """Ein Treiberpaket einmal ganz bauen - im Wegwerfverzeichnis."""

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.root = self._folder.name
        shutil.copytree(os.path.join(HERE, '..', 'common'),
                        os.path.join(self.root, 'common'))
        self.product = os.path.join(self.root, 'products', 'drucker')
        self.files = os.path.join(self.product, 'files')
        os.makedirs(os.path.join(self.files, 'x64'))
        for rel, content in (('bsp970v.inf', INF), ('BSP970v.cat', b'cat'),
                             ('x64/treiber.dll', b'x' * 1000)):
            with open(os.path.join(self.files, *rel.split('/')), 'wb') as handle:
                handle.write(content)
        with open(os.path.join(self.product, 'probe.json'), 'w', encoding='utf-8') as handle:
            json.dump({'installer': 'bsp970v.inf', 'size': len(INF),
                       'version': '1.3.0.0', 'detected_type': 'treiberpaket'}, handle)

    def tearDown(self):
        self._folder.cleanup()

    def build(self, source_extra='', sections=''):
        with open(os.path.join(self.product, 'product.toml'), 'w', encoding='utf-8') as handle:
            handle.write('[product]\nid = "drucker"\nname = "Drucker"\n\n[source]\n'
                         'installer = "files/bsp970v.inf"\ntype = "treiberpaket"\n'
                         + source_extra + '\n[install]\nexitCodesOk = [0, 3010, 1641]\n'
                         + sections)
        GEN.build(self.root, 'drucker')
        base = os.path.join(self.root, 'build', 'drucker', 'CLIENT_DATA')
        with open(os.path.join(base, 'product.opsiinc'), encoding='utf-8') as handle:
            lines = {}
            for line in handle:
                if line.startswith('Set $'):
                    name, _, value = line.partition('=')
                    lines[name.strip()[5:-1]] = value.strip()[1:-1]
        return base, lines

    def test_ganzer_ordner_mit_unterordnern(self):
        base, _ = self.build()
        self.assertTrue(os.path.isfile(os.path.join(base, 'files', 'bsp970v.inf')))
        self.assertTrue(os.path.isfile(os.path.join(base, 'files', 'BSP970v.cat')))
        self.assertTrue(os.path.isfile(os.path.join(base, 'files', 'x64', 'treiber.dll')))

    def test_259_gilt_auch_wenn_product_toml_die_liste_nennt(self):
        # Die erzeugten product.toml schreiben exitCodesOk aus - ohne das
        # Zusammenfuehren fehlte 259 in jeder von ihnen.
        _, lines = self.build()
        self.assertEqual(lines['ExitCodesOk'], '0,3010,1641,259')
        self.assertTrue(lines['ExitCodeNotes'].startswith('[259] '))

    def test_erkennung_ueber_den_treiberspeicher(self):
        _, lines = self.build()
        self.assertIn('Get-WindowsDriver -Online', lines['DetectVersionCommand'])
        self.assertIn('*\\bsp970v.inf', lines['DetectVersionCommand'])
        self.assertEqual(lines['DetectMode'], '')
        self.assertEqual(lines['ProductVersion'], '1.3.0.0')

    def test_eigener_versionsbefehl_geht_vor(self):
        _, lines = self.build(sections='\n[detect]\nversionCommand = "echo 1.3.0.0"\n')
        self.assertEqual(lines['DetectVersionCommand'], 'echo 1.3.0.0')

    def test_deinstallation_als_kodiertes_skript(self):
        _, lines = self.build()
        command = lines['UninstallCommand']
        self.assertTrue(command.startswith('powershell.exe '))
        self.assertNotIn('$', command)
        script = base64.b64decode(command.split('-EncodedCommand ')[1]).decode('utf-16-le')
        self.assertIn('pnputil.exe /delete-driver $package.Driver /uninstall', script)
        self.assertIn('*\\bsp970v.inf', script)

    def test_eigenes_uninstall_command_geht_vor(self):
        _, lines = self.build(sections='\n[uninstall]\ncommand = "eigen.exe /x"\n')
        self.assertEqual(lines['UninstallCommand'], 'eigen.exe /x')

    def test_ueberinstallieren(self):
        _, lines = self.build()
        self.assertEqual(lines['Overinstall'], 'true')
        self.assertEqual(lines['UninstallPossible'], 'true')

    def test_platzbedarf_zaehlt_unterordner(self):
        with open(os.path.join(self.files, 'x64', 'gross.bin'), 'wb') as handle:
            handle.write(b'\0' * (3 * 1048576))
        _, lines = self.build()
        self.assertEqual(lines['CopySpaceMB'], '53')

    def test_inf_muss_oben_in_files_liegen(self):
        os.rename(os.path.join(self.files, 'bsp970v.inf'),
                  os.path.join(self.files, 'x64', 'bsp970v.inf'))
        with open(os.path.join(self.product, 'product.toml'), 'w', encoding='utf-8') as handle:
            handle.write('[product]\nid = "drucker"\n\n[source]\n'
                         'installer = "files/x64/bsp970v.inf"\ntype = "treiberpaket"\n')
        with self.assertRaises(GEN.BuildError) as caught:
            GEN.build(self.root, 'drucker')
        self.assertIn('direkt unter files/', str(caught.exception))


class InfTest(unittest.TestCase):

    def test_eckdaten(self):
        data = PROBE.parse_inf(INF)
        self.assertEqual(data['version'], '1.3.0.0')
        self.assertTrue(data['version_trusted'])
        self.assertEqual(data['driver_date'], '2011-08-29')
        self.assertEqual(data['driver_class'], 'Printer')
        self.assertEqual(data['manufacturer'], 'Brother')
        self.assertEqual(data['driver_catalog'], 'BSP970v.cat')
        self.assertEqual(data['product_name'], 'Brother PT-9700PC')
        self.assertEqual(data['detected_type'], 'treiberpaket')

    def test_version_ohne_fuehrende_nullen(self):
        # So meldet Windows sie aus dem Treiberspeicher. "1.03.00.00" gegen
        # "1.3.0.0" gaelte am Client sonst als verschieden.
        self.assertEqual(PROBE.parse_inf(b'[Version]\nDriverVer=01/02/2020,10.00.0190.07\n')
                         ['version'], '10.0.190.7')

    def test_geraete_mit_aufgeloesten_verweisen(self):
        data = PROBE.parse_inf(INF)
        self.assertEqual(data['driver_models'], ['Brother PT-9700PC'])
        self.assertEqual(data['driver_hardware_ids'],
                         ['USBPRINT\\BrotherPT-9700PC0268', 'BrotherPT-9700PC0268'])

    def test_nur_datum_ist_keine_version(self):
        data = PROBE.parse_inf(b'[Version]\nClass=USB\nDriverVer=03/04/2021\n')
        self.assertEqual(data['version'], '')
        self.assertFalse(data['version_trusted'])
        self.assertIn('[source] version', data['version_note'])

    def test_utf16_mit_bom(self):
        raw = b'\xff\xfe' + '[Version]\r\nClass=Net\r\nDriverVer=05/06/2022,2.1.0.0\r\n'.encode('utf-16-le')
        data = PROBE.parse_inf(raw)
        self.assertEqual((data['driver_class'], data['version']), ('Net', '2.1.0.0'))

    def test_endung_sagt_den_typ(self):
        self.assertEqual(PROBE.detect_type('C:/x/treiber.INF'), 'treiberpaket')

    def test_katalog_wird_gesucht(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'bsp970v.inf')
            with open(path, 'wb') as handle:
                handle.write(INF)
            self.assertFalse(PROBE.probe_inf(path)['driver_catalog_present'])
            with open(os.path.join(folder, 'bsp970v.CAT'), 'wb') as handle:
                handle.write(b'cat')
            data = PROBE.probe_inf(path)
            # Gross/klein zaehlt unter Windows nicht.
            self.assertTrue(data['driver_catalog_present'])
            self.assertEqual(data['package_size'], len(INF) + 3)


class ArchiveTest(unittest.TestCase):
    """Ein ZIP mit vorangestelltem Entpacker - kein Installer."""

    def sfx(self, folder, entries):
        path = os.path.join(folder, 'treiber.exe')
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            for name, content in entries.items():
                archive.writestr(name, content)
        with open(path, 'wb') as handle:
            handle.write(b'MZ' + b'\0' * 4000 + buffer.getvalue())
        return path

    def test_treiberpaket_im_archiv(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.sfx(folder, {'p/D_SETUP.exe': b'MZ', 'p/x64/setup.exe': b'MZ',
                                     'p/x64/Driver/x64/bsp970v.inf': INF,
                                     'p/x64/Driver/x64/bsp970v.cat': b'c'})
            found = PROBE.archive_contents(path)
            self.assertEqual(found['inf'], [{'path': 'p/x64/Driver/x64/bsp970v.inf',
                                             'class': 'Printer', 'version': '1.3.0.0'}])
            hint = ' '.join(PROBE.archive_hint(found))
            self.assertIn('kein Installer', hint)
            self.assertIn('p/x64/Driver/x64/bsp970v.inf', hint)
            self.assertIn('treiberpaket', hint)

    def test_steuerdatei_ist_kein_treiber(self):
        # autorun.inf und aehnliche haben keine [Version]-Klasse.
        with tempfile.TemporaryDirectory() as folder:
            path = self.sfx(folder, {'autorun.inf': b'[autorun]\nopen=setup.exe\n',
                                     'setup.msi': b'x'})
            found = PROBE.archive_contents(path)
            self.assertEqual(found['inf'], [])
            self.assertIn('MSI', ' '.join(PROBE.archive_hint(found)))

    def test_gewoehnliche_exe_ist_kein_archiv(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'setup.exe')
            with open(path, 'wb') as handle:
                handle.write(b'MZ' + b'\0' * 5000)
            self.assertIsNone(PROBE.archive_contents(path))
            self.assertEqual(PROBE.archive_hint(None), [])


class RootedTest(unittest.TestCase):
    """Gemeinsames Wegwerf-Repository fuer review und newproduct."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = (PROBE.ROOT, REVIEW.ROOT, NEW.ROOT)
        PROBE.ROOT = REVIEW.ROOT = NEW.ROOT = self.tmp
        self.source = os.path.join(self.tmp, 'quelle')
        os.makedirs(os.path.join(self.source, 'x64'))
        for rel, content in (('bsp970v.inf', INF), ('BSP970v.cat', b'cat'),
                             ('x64/treiber.dll', b'dll')):
            with open(os.path.join(self.source, *rel.split('/')), 'wb') as handle:
                handle.write(content)

    def tearDown(self):
        PROBE.ROOT, REVIEW.ROOT, NEW.ROOT = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)


class NewProductTest(RootedTest):

    def create(self):
        return NEW.create('drucker', 'file', os.path.join(self.source, 'bsp970v.inf'),
                          log=lambda _line: None)

    def test_der_ganze_ordner_kommt_mit(self):
        self.create()
        files = os.path.join(self.tmp, 'products', 'drucker', 'files')
        self.assertTrue(os.path.isfile(os.path.join(files, 'bsp970v.inf')))
        self.assertTrue(os.path.isfile(os.path.join(files, 'BSP970v.cat')))
        self.assertTrue(os.path.isfile(os.path.join(files, 'x64', 'treiber.dll')))

    def test_product_toml(self):
        import tomllib
        with open(self.create(), 'rb') as handle:
            cfg = tomllib.load(handle)
        # Die .inf behaelt ihren Namen - daran erkennt der Client das Paket.
        self.assertEqual(cfg['source']['installer'], 'files/bsp970v.inf')
        self.assertEqual(cfg['source']['type'], 'treiberpaket')
        self.assertEqual(cfg['product']['name'], 'Brother PT-9700PC')

    def test_zu_grosser_ordner_wird_abgelehnt(self):
        old = NEW.DRIVER_MAX_FILES
        NEW.DRIVER_MAX_FILES = 2
        try:
            with self.assertRaises(NEW.NewProductError):
                self.create()
        finally:
            NEW.DRIVER_MAX_FILES = old
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'products', 'drucker')))

    def test_inf_per_url_geht_nicht(self):
        # Eine einzelne .inf aus dem Netz waere kein Paket - der Ordner
        # fehlte. Die Antwort des Servers ist untergeschoben, kein Test
        # geht ins Netz.
        old = NEW.ofwhttp.probe_download
        NEW.ofwhttp.probe_download = lambda url, cfg=None: (url, 'treiber.inf')
        try:
            with self.assertRaises(NEW.NewProductError):
                NEW.create('drucker', 'url', 'https://example.invalid/treiber.inf',
                           cfg={}, log=lambda _line: None)
        finally:
            NEW.ofwhttp.probe_download = old


class ReviewTest(RootedTest):

    def collect(self, with_catalog=True):
        path = NEW.create('drucker', 'file', os.path.join(self.source, 'bsp970v.inf'),
                          log=lambda _line: None)
        if not with_catalog:
            os.remove(os.path.join(os.path.dirname(path), 'files', 'BSP970v.cat'))
        data, _ = PROBE.probe_product('drucker')
        return REVIEW.collect('drucker', data, {})

    def levels(self, result):
        return [(f['level'], f['text']) for f in result['findings']]

    def test_kein_fehler_bei_vollstaendigem_paket(self):
        # Insbesondere nicht "kein Weg, die Installation zu erkennen" - den
        # bringt der Typ selbst mit.
        findings = self.levels(self.collect())
        self.assertEqual([t for level, t in findings if level == REVIEW.ERROR], [])
        self.assertTrue(any('pnputil' in text for _level, text in findings))

    def test_fehlender_katalog_ist_ein_fehler(self):
        errors = [t for level, t in self.levels(self.collect(False)) if level == REVIEW.ERROR]
        self.assertEqual(len(errors), 1)
        self.assertIn('Katalogdatei', errors[0])

    def test_archiv_hinweis_kommt_ins_fenster(self):
        os.makedirs(os.path.join(self.tmp, 'products', 'sfx', 'files'))
        with open(os.path.join(self.tmp, 'products', 'sfx', 'product.toml'), 'w',
                  encoding='utf-8') as handle:
            handle.write('[product]\nid = "sfx"\n\n[source]\ninstaller = "files/a.exe"\n')
        result = REVIEW.collect('sfx', {'detected_type': '', 'archive_hint': [
            'Die Datei ist kein Installer, sondern ein ZIP-Archiv.', 'Darin: x.inf']}, {})
        self.assertTrue(any('kein Installer' in text and 'x.inf' in text
                            for _level, text in self.levels(result)))

    def test_legende_am_feld_installertyp(self):
        field = next(f for f in self.collect()['fields'] if f['key'] == 'source.type')
        self.assertIn('treiberpaket  -  Treiberpaket (.inf-Dateien)', field['tip'])


class ClientScriptTest(unittest.TestCase):
    """Was am Client steht - gelesen, nicht ausgefuehrt."""

    def read(self, name):
        with open(os.path.join(HERE, '..', 'common', 'CLIENT_DATA', name),
                  encoding='utf-8') as handle:
            return handle.read()

    def test_variable_ist_deklariert(self):
        self.assertIn('DefVar $ExitCodeNotes$', self.read('declarations.opsiinc'))

    def test_hinweis_zum_exitcode(self):
        core = self.read('ofw-core.opsiinc')
        self.assertIn('takeFirstStringContaining(splitString($ExitCodeNotes$, "|"), '
                      '"[" + $ExitCode$ + "] ")', core)

    def test_fehlertext_fuer_den_typ(self):
        self.assertIn('if $InstallerType$ = "treiberpaket"', self.read('ofw-core.opsiinc'))


if __name__ == '__main__':
    unittest.main()
