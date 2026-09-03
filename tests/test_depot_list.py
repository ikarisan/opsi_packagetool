import datetime as dt
import importlib.util
import os
import tempfile
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'build', 'depot-list.py')
SPEC = importlib.util.spec_from_file_location('depot_list', MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

PANEL_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', 'opsi_panel.py')
PANEL_SPEC = importlib.util.spec_from_file_location('opsi_panel', PANEL_PATH)
PANEL = importlib.util.module_from_spec(PANEL_SPEC)
PANEL_SPEC.loader.exec_module(PANEL)


def _schreibe(opsi_dir, name, inhalt):
    os.makedirs(opsi_dir, exist_ok=True)
    with open(os.path.join(opsi_dir, name), 'w', encoding='utf-8') as handle:
        handle.write(inhalt)


class DepotListReadControlTest(unittest.TestCase):
    """
    read_control() kennt genau zwei Dateien: OPSI/control.toml und als
    Rueckfallebene das Altformat OPSI/control. Frueher stand hier ein
    dritter Kandidat "OPSI7control" - das war ein Vertipper fuer
    OPSI/control (auf deutscher Tastatur ist / gleich Umschalt+7) und
    haette als TOML geparst ohnehin fehlschlagen muessen, weil das
    Altformat "schluessel: wert" mit Doppelpunkt benutzt.
    """

    def test_liest_control_toml(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _schreibe(os.path.join(tmpdir, 'OPSI'), 'control.toml',
                      '[Product]\nversion = "2.3.4"\nname = "Zabbix Agent"\n'
                      'description = "Beschreibung"\n\n[Package]\nversion = "9"\n')
            result = MODULE.read_control(tmpdir)

        self.assertEqual(result['version'], '2.3.4')
        self.assertEqual(result['package_version'], '9')
        self.assertEqual(result['name'], 'Zabbix Agent')
        self.assertEqual(result['problem'], '')

    def test_liest_altformat_control(self):
        """Pakete, die nicht mit diesem Framework gebaut wurden."""
        with tempfile.TemporaryDirectory() as tmpdir:
            _schreibe(os.path.join(tmpdir, 'OPSI'), 'control',
                      '[Product]\nid: fremdpaket\nname: Fremdes Paket\n'
                      'version: 3.2.1\n\n[Package]\nversion: 7\n')
            result = MODULE.read_control(tmpdir)

        self.assertEqual(result['version'], '3.2.1')
        self.assertEqual(result['package_version'], '7')
        self.assertEqual(result['problem'], '')

    def test_meldet_fehlende_control_datei(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            os.makedirs(os.path.join(tmpdir, 'OPSI'))
            result = MODULE.read_control(tmpdir)

        self.assertEqual(result['version'], '')
        self.assertIn('Weder', result['problem'])

    def test_meldet_kaputte_control_toml(self):
        """Eine unlesbare Datei darf nicht wie eine fehlende aussehen."""
        with tempfile.TemporaryDirectory() as tmpdir:
            _schreibe(os.path.join(tmpdir, 'OPSI'), 'control.toml',
                      'version = "1\n[Prod')
            result = MODULE.read_control(tmpdir)

        self.assertEqual(result['version'], '')
        self.assertIn('syntaktisch fehlerhaft', result['problem'])


class OpsiCliPackageListParseTest(unittest.TestCase):
    def test_parses_cli_package_list_output(self):
        payload = [
            {
                'id': 'intern_zabbix-agent2',
                'version': '1.2.3',
                'packageVersion': '42',
                'name': 'Zabbix Agent',
                'description': 'Monitoring agent',
            }
        ]

        result = MODULE.parse_opsi_cli_package_list(payload)

        self.assertEqual(result[0]['id'], 'intern_zabbix-agent2')
        self.assertEqual(result[0]['version'], '1.2.3')
        self.assertEqual(result[0]['package_version'], '42')
        self.assertEqual(result[0]['problem'], '')

    def test_supports_depot_mtime_scan_when_cli_has_no_timestamp(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            os.makedirs(os.path.join(tmpdir, 'intern_zabbix-agent2'))
            os.utime(os.path.join(tmpdir, 'intern_zabbix-agent2'), (1234, 1234))

            result = MODULE.fill_package_times(
                [{'id': 'intern_zabbix-agent2', 'version': '1.2.3'}],
                tmpdir,
            )

        self.assertEqual(result[0]['mtime'], 1234)

    def test_parses_iso_timestamps_with_utc_z_suffix(self):
        expected = int(dt.datetime(2024, 1, 2, 3, 4, 5,
                                   tzinfo=dt.timezone.utc).timestamp())
        self.assertEqual(MODULE.parse_maybe_epoch('2024-01-02T03:04:05Z'), expected)


class VersionComparisonTest(unittest.TestCase):
    def test_package_suffix_does_not_change_product_version(self):
        self.assertEqual(PANEL.compare_versions('8.9.8-1', '8.9.8'), 0)
        self.assertLess(PANEL.compare_versions('8.9.7', '8.9.8'), 0)
        self.assertGreater(PANEL.compare_versions('8.9.9', '8.9.8'), 0)


class ServerCleanupCommandTest(unittest.TestCase):
    def test_cleanup_keeps_product_source(self):
        command = PANEL.server_cleanup_command('7zip', '/home/adminuser/opsi-framework')

        self.assertIn('/home/adminuser/opsi-framework/build/7zip', command)
        self.assertIn('/home/adminuser/opsi-framework/dist/intern_7zip_', command)
        self.assertNotIn('products/7zip', command)
        self.assertNotIn('rm -rf -- "/home/adminuser/opsi-framework/products/7zip"', command)


if __name__ == '__main__':
    unittest.main()
