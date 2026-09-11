import datetime as dt
import importlib.util
import os
import shlex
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


class VersionsanzeigeTest(unittest.TestCase):
    """
    "Version lokal" und "Version Server" in derselben Form. Links stand
    frueher nur die Produktversion - ein neu gebautes Paket unterschied
    sich vom Server aber gerade in der Paketversion.
    """

    def test_produkt_und_paketversion(self):
        self.assertEqual(PANEL.versionsanzeige('8.9.8', '2'), '8.9.8-2')
        self.assertEqual(PANEL.versionsanzeige('2026.08.11', 1), '2026.08.11-1')

    def test_nichts_bekannt_bleibt_leer(self):
        """Das eigene Zeichen setzt der Aufrufer: "?" oder "-"."""
        self.assertEqual(PANEL.versionsanzeige('', None), '')

    def test_eine_haelfte_fehlt(self):
        self.assertEqual(PANEL.versionsanzeige('8.9.8', ''), '8.9.8-?')
        self.assertEqual(PANEL.versionsanzeige(None, '3'), '?-3')

    def test_markierung_rechnet_weiter_ohne_paketversion(self):
        """Ein neuer Paketstand allein ist keine abweichende Produktversion."""
        self.assertEqual(PANEL.compare_versions('8.9.8-1', '8.9.8-2'), 0)


class VersionsSortierungTest(unittest.TestCase):
    def schluessel(self, wert):
        return PANEL.sortier_schluessel('version', wert)

    def test_paketversion_entscheidet_bei_gleicher_produktversion(self):
        self.assertLess(self.schluessel('8.9.8-2'), self.schluessel('8.9.8-10'))

    def test_produktversion_geht_vor(self):
        self.assertLess(self.schluessel('8.9.8-10'), self.schluessel('8.10.0-1'))
        self.assertLess(self.schluessel('8.9.8-2'), self.schluessel('8.9.8.1-1'))

    def test_unbekannt_steht_vorn_und_bleibt_vergleichbar(self):
        for wert in ('-', '?', ''):
            self.assertLess(self.schluessel(wert), self.schluessel('1.0-1'))

    def test_beide_spalten_sortieren_gleich(self):
        self.assertEqual(PANEL.sortier_schluessel('server', '8.9.8-2'),
                         self.schluessel('8.9.8-2'))


class ProjektVersionsinfoTest(unittest.TestCase):
    class Ergebnis:
        def __init__(self, stdout):
            self.stdout = stdout

    def test_zeigt_offizielle_version_und_kurzen_git_hash(self):
        def ausfuehren(befehl, **_kwargs):
            if befehl[-3:] == ['rev-parse', '--short=9', 'HEAD']:
                return self.Ergebnis('a1522acd8\n')
            self.assertEqual(befehl[-2:], ['status', '--porcelain'])
            return self.Ergebnis('')

        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, 'framework.toml'), 'w',
                      encoding='utf-8') as handle:
                handle.write('[framework]\nname = "Mein Paketbau"\n'
                             'version = "1.0.0"\n')
            text = PANEL.projekt_versionsinfo(tmpdir, ausfuehren)

        self.assertEqual(text, 'Mein Paketbau v1.0.0-a1522acd8')

    def test_markiert_lokale_aenderungen(self):
        antworten = iter(['a1522acd8\n', ' M bin/win/opsi_panel.py\n'])

        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, 'framework.toml'), 'w',
                      encoding='utf-8') as handle:
                handle.write('[framework]\nversion = "1.0.0"\n')
            text = PANEL.projekt_versionsinfo(
                tmpdir, lambda _befehl, **_kwargs: self.Ergebnis(next(antworten)))

        self.assertIn('v1.0.0-a1522acd8', text)
        self.assertIn('lokale Aenderungen', text)

    def test_faellt_ohne_einstellung_auf_den_bisherigen_namen_zurueck(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, 'framework.toml'), 'w',
                      encoding='utf-8') as handle:
                handle.write('[framework]\nversion = "1.0.0"\n')

            self.assertEqual(PANEL.projekt_name(tmpdir), 'opsi-Paketbau')


class MsuModusTest(unittest.TestCase):
    VORHANDENE = ['win11-dotnet-framework-4', 'win11-25h2-cumulative']

    def test_bearbeiten_laed_ausgewaehltes_produkt_und_sperrt_seine_id(self):
        zustand = PANEL.msu_modus_zustand(
            'bearbeiten', self.VORHANDENE, 'win11-25h2-cumulative')

        self.assertEqual(zustand['vorlage'], 'win11-25h2-cumulative')
        self.assertEqual(zustand['produkt'], 'win11-25h2-cumulative')
        self.assertTrue(zustand['laden'])

    def test_kopieren_laed_vorlage_aber_beginnt_mit_leerer_id(self):
        zustand = PANEL.msu_modus_zustand(
            'kopieren', self.VORHANDENE, 'win11-25h2-cumulative')

        self.assertEqual(zustand['vorlage'], 'win11-25h2-cumulative')
        self.assertEqual(zustand['produkt'], '')
        self.assertTrue(zustand['laden'])

    def test_neu_anlegen_leert_vorlage_und_formular(self):
        zustand = PANEL.msu_modus_zustand(
            'neu', self.VORHANDENE, 'win11-25h2-cumulative')

        self.assertEqual(zustand['vorlage'], '')
        self.assertEqual(zustand['produkt'], '')
        self.assertFalse(zustand['laden'])


class ServerCleanupCommandTest(unittest.TestCase):
    def test_cleanup_keeps_product_source(self):
        command = PANEL.server_cleanup_command('7zip', '/home/adminuser/opsi-framework')

        self.assertIn('/home/adminuser/opsi-framework/build/7zip', command)
        self.assertIn('/home/adminuser/opsi-framework/dist/intern_7zip_', command)
        self.assertNotIn('products/7zip', command)
        self.assertNotIn('rm -rf -- "/home/adminuser/opsi-framework/products/7zip"', command)


class RunnerShellCommandTest(unittest.TestCase):
    class Server:
        remote = '/srv/opsi repo; touch /tmp/unerwuenscht'
        depot = '/var/lib/opsi/depot; touch /tmp/unerwuenscht'

        def __init__(self):
            self.befehle = []

        def ssh(self, befehl, **kwargs):
            self.befehle.append((befehl, kwargs))

    def _runner(self):
        runner = PANEL.Runner(properties='keep; touch /tmp/unerwuenscht')
        runner._server = self.Server()
        return runner

    def test_build_quotiert_remote_pfad_und_produkt_id(self):
        runner = self._runner()
        produkt_id = 'x; touch /tmp/unerwuenscht'

        runner.step_build(produkt_id)

        command, _kwargs = runner._server.befehle[0]
        self.assertIn('cd ' + shlex.quote(runner._server.remote) + ' &&', command)
        self.assertIn('opsi-build.sh ' + shlex.quote(produkt_id), command)

    def test_publish_quotiert_alle_uebernommenen_shell_werte(self):
        runner = self._runner()
        produkt_id = 'x; touch /tmp/unerwuenscht'

        runner.step_publish(produkt_id)

        command, kwargs = runner._server.befehle[0]
        self.assertIn('cd ' + shlex.quote(runner._server.remote) + ' &&', command)
        self.assertIn('ls -1t ' + shlex.quote('build/' + produkt_id) + '/*.opsi', command)
        self.assertIn('-p ' + shlex.quote(runner.properties), command)
        self.assertIn('-d ' + shlex.quote(runner._server.depot), command)
        self.assertTrue(kwargs['tty'])


if __name__ == '__main__':
    unittest.main()


TRANSPORT_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', 'transport.py')
TRANSPORT_SPEC = importlib.util.spec_from_file_location('transport', TRANSPORT_PATH)
TRANSPORT = importlib.util.module_from_spec(TRANSPORT_SPEC)
TRANSPORT_SPEC.loader.exec_module(TRANSPORT)


class WerkzeugAbgleichTest(unittest.TestCase):
    """
    Der Abgleich der Server-Skripte beim Start. Er entscheidet daran, ob
    sich der Fingerabdruck unterscheidet - deshalb muss "nichts geaendert"
    verlaesslich leer bleiben, sonst meldet das Panel bei jedem Start
    etwas.
    """

    def _baue(self, wurzel):
        os.makedirs(os.path.join(wurzel, 'bin', 'build'))
        os.makedirs(os.path.join(wurzel, 'bin', 'win'))
        os.makedirs(os.path.join(wurzel, 'bin', 'win', '__pycache__'))
        os.makedirs(os.path.join(wurzel, 'common'))
        os.makedirs(os.path.join(wurzel, 'products', 'firefox'))
        for pfad, inhalt in (
            (('bin', 'build', 'generate.py'), 'print(1)\n'),
            (('bin', 'win', 'transport.py'), 'print(2)\n'),
            (('bin', 'win', 'config.toml'), 'geheim = "x"\n'),
            (('bin', 'win', '__pycache__', 'x.pyc'), 'egal'),
            (('common', 'setup.opsiscript'), '[Actions]\n'),
            (('framework.toml',), 'prefix = "intern_"\n'),
            (('products', 'firefox', 'product.toml'), 'id = "firefox"\n'),
        ):
            with open(os.path.join(wurzel, *pfad), 'w', encoding='utf-8') as h:
                h.write(inhalt)

    def test_manifest_nimmt_nur_werkzeuge(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._baue(tmpdir)
            m = TRANSPORT.tool_manifest(tmpdir)

        self.assertIn('bin/build/generate.py', m)
        self.assertIn('common/setup.opsiscript', m)
        self.assertIn('framework.toml', m)
        # Produkte gehen den Abgleich nichts an - sonst wuerde bei jedem
        # neuen Paket "etwas aktualisiert" gemeldet.
        self.assertNotIn('products/firefox/product.toml', m)
        # Die lokalen Zugangsdaten bleiben lokal.
        self.assertNotIn('bin/win/config.toml', m)
        self.assertFalse([p for p in m if '__pycache__' in p])

    def test_gleicher_stand_meldet_nichts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._baue(tmpdir)
            m = TRANSPORT.tool_manifest(tmpdir)

        neu, geaendert, entfallen = TRANSPORT.manifest_unterschied(m, dict(m))
        self.assertEqual((neu, geaendert, entfallen), ([], [], []))

    def test_erkennt_aenderung_neu_und_entfallen(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._baue(tmpdir)
            lokal = TRANSPORT.tool_manifest(tmpdir)

        entfernt = dict(lokal)
        entfernt['bin/build/generate.py'] = '0' * 64        # geaendert
        entfernt['bin/build/veraltet.py'] = '1' * 64        # nur dort
        del entfernt['framework.toml']                       # nur hier

        neu, geaendert, entfallen = TRANSPORT.manifest_unterschied(lokal, entfernt)
        self.assertEqual(neu, ['framework.toml'])
        self.assertEqual(geaendert, ['bin/build/generate.py'])
        self.assertEqual(entfallen, ['bin/build/veraltet.py'])

    def test_leeres_gegenueber_bedeutet_alles_neu(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._baue(tmpdir)
            lokal = TRANSPORT.tool_manifest(tmpdir)

        neu, geaendert, entfallen = TRANSPORT.manifest_unterschied(lokal, {})
        self.assertEqual(sorted(neu), sorted(lokal))
        self.assertEqual((geaendert, entfallen), ([], []))
