import datetime as dt
import importlib.util
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'build', 'depot-list.py')
SPEC = importlib.util.spec_from_file_location('depot_list', MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

def _load(name, file):
    """
    Laedt ein Werkzeug aus bin/win/ unter seinem Namen.

    Der Eintrag in sys.modules ist wichtig und keine Zierde: panel_runner
    importiert panel_status. Ohne den Eintrag entstuende dabei eine ZWEITE
    Ausgabe von panel_status, und ein hier umgebogenes STAND.ROOT gaelte
    fuer den Runner nicht - die Pruefung liefe still gegen das echte
    Repository.
    """
    if name in sys.modules:
        return sys.modules[name]
    path = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', file)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


STATUS = _load('panel_status', 'panel_status.py')
RUNNER = _load('panel_runner', 'panel_runner.py')
MSU = _load('panel_msu', 'panel_msu.py')


def _write(opsi_dir, name, content):
    os.makedirs(opsi_dir, exist_ok=True)
    with open(os.path.join(opsi_dir, name), 'w', encoding='utf-8') as handle:
        handle.write(content)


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
            _write(os.path.join(tmpdir, 'OPSI'), 'control.toml',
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
            _write(os.path.join(tmpdir, 'OPSI'), 'control',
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
            _write(os.path.join(tmpdir, 'OPSI'), 'control.toml',
                      'version = "1\n[Prod')
            result = MODULE.read_control(tmpdir)

        self.assertEqual(result['version'], '')
        self.assertIn('syntaktisch fehlerhaft', result['problem'])


class DepotListHomeTest(unittest.TestCase):
    """
    Was per Hochladen im Repository auf dem Server liegt. "Serverstand
    abrufen" kannte frueher nur das Depot - ein hochgeladenes, aber noch
    nicht eingespieltes Paket war damit nicht zu erkennen.
    """

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.root = self._folder.name

    def tearDown(self):
        self._folder.cleanup()

    def product(self, name, toml, probe=None):
        directory = os.path.join(self.root, 'products', name)
        _write(directory, 'product.toml', toml)
        if probe is not None:
            _write(directory, 'probe.json', probe)

    def test_version_aus_product_toml(self):
        self.product('a', '[source]\nversion = "1.2"\n\n[package]\nversion = 3\n')

        entry = MODULE.read_home(self.root, 'intern_')[0]

        self.assertEqual(
            (entry['id'], entry['version'], entry['package_version'],
             entry['problem']),
            ('intern_a', '1.2', '3', ''))

    def test_version_aus_probe_json(self):
        self.product('b', '[source]\nversion = ""\n\n[package]\nversion = 1\n',
                     '{"version": "8.9.8"}')

        self.assertEqual(MODULE.read_home(self.root, '')[0]['version'], '8.9.8')

    def test_version_wie_beim_bauen(self):
        """Sonst stand "Version Server" auf 1.3.315+420b08b2a9, das Depot auf 1.3.315."""
        self.product('d', '[source]\nversion = ""\n\n[package]\nversion = 1\n',
                     '{"version": "1.3.315+420b08b2a9"}')

        self.assertEqual(MODULE.read_home(self.root, '')[0]['version'], '1.3.315')

    def test_kaputte_product_toml_wird_benannt(self):
        self.product('c', '[package\nversion = ')

        self.assertIn('fehlerhaft', MODULE.read_home(self.root, '')[0]['problem'])

    def test_ohne_repository_leer(self):
        self.assertEqual(MODULE.read_home(self.root, ''), [])

    def test_dateien_unter_products_sind_keine_produkte(self):
        """Im Panel stand sonst ein Produkt "intern_.gitkeep"."""
        _write(os.path.join(self.root, 'products'), '.gitkeep', '')
        _write(os.path.join(self.root, 'products'), 'LIESMICH.txt', 'x')
        os.makedirs(os.path.join(self.root, 'products', '.versteckt'))
        self.product('a', '[source]\nversion = "1.2"\n\n[package]\nversion = 3\n')

        self.assertEqual([e['id'] for e in MODULE.read_home(self.root, 'intern_')],
                         ['intern_a'])

    def test_verzeichnis_ohne_product_toml_ist_kein_produkt(self):
        os.makedirs(os.path.join(self.root, 'products', 'leer'))

        self.assertEqual(MODULE.read_home(self.root, ''), [])


class BuiltPackageTest(unittest.TestCase):
    """Welches Paket auf dem Server unter build/<id>/ fertig gebaut liegt."""

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.root = self._folder.name

    def tearDown(self):
        self._folder.cleanup()

    def create(self, name, *files):
        directory = os.path.join(self.root, 'build', name)
        os.makedirs(directory, exist_ok=True)
        for file in files:
            open(os.path.join(directory, file), 'wb').close()

    def test_paket_mit_praefix(self):
        self.create('firefox', 'intern_firefox_156.0.0.0-4.opsi', 'intern_firefox_156.0.0.0-4.opsi.md5',
                  'intern_firefox_156.0.0.0-4.opsi.zsync')
        self.assertEqual(MODULE.built_package(self.root, 'firefox', 'intern_'), '156.0.0.0-4')

    def test_bindestrich_und_unterstrich_in_der_version(self):
        self.create('a', 'a_1.0-rc_2-11.opsi')
        self.assertEqual(MODULE.built_package(self.root, 'a'), '1.0-rc_2-11')

    def test_nicht_gebaut(self):
        self.assertEqual(MODULE.built_package(self.root, 'fehlt', 'intern_'), '')
        self.create('b')
        self.assertEqual(MODULE.built_package(self.root, 'b', 'intern_'), '')

    def test_fremdes_produkt_mit_gleichem_anfang(self):
        self.create('foo', 'intern_foo_bar_1.0-1.opsi')
        self.assertEqual(MODULE.built_package(self.root, 'foo', 'intern_'), 'bar_1.0-1')
        self.create('foo_bar', 'intern_foo_bar_1.0-1.opsi')
        self.assertEqual(MODULE.built_package(self.root, 'foo_bar', 'intern_'), '1.0-1')

    def test_read_home_meldet_den_baustand(self):
        directory = os.path.join(self.root, 'products', 'a')
        _write(directory, 'product.toml', '[source]\nversion = "1.2"\n\n[package]\nversion = 3\n')
        self.assertEqual(MODULE.read_home(self.root, 'intern_')[0]['built'], '')
        self.create('a', 'intern_a_1.2-3.opsi')
        self.assertEqual(MODULE.read_home(self.root, 'intern_')[0]['built'], '1.2-3')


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
        self.assertEqual(STATUS.compare_versions('8.9.8-1', '8.9.8'), 0)
        self.assertLess(STATUS.compare_versions('8.9.7', '8.9.8'), 0)
        self.assertGreater(STATUS.compare_versions('8.9.9', '8.9.8'), 0)


class VersionDisplayTest(unittest.TestCase):
    """
    "Version lokal" und "Version Server" in derselben Form. Links stand
    frueher nur die Produktversion - ein neu gebautes Paket unterschied
    sich vom Server aber gerade in der Paketversion.
    """

    def test_produkt_und_paketversion(self):
        self.assertEqual(STATUS.version_display('8.9.8', '2'), '8.9.8-2')
        self.assertEqual(STATUS.version_display('2026.08.11', 1), '2026.08.11-1')

    def test_nichts_bekannt_bleibt_leer(self):
        """Das eigene Zeichen setzt der Aufrufer: "?" oder "-"."""
        self.assertEqual(STATUS.version_display('', None), '')

    def test_eine_haelfte_fehlt(self):
        self.assertEqual(STATUS.version_display('8.9.8', ''), '8.9.8-?')
        self.assertEqual(STATUS.version_display(None, '3'), '?-3')

    def test_markierung_rechnet_weiter_ohne_paketversion(self):
        """Ein neuer Paketstand allein ist keine abweichende Produktversion."""
        self.assertEqual(STATUS.compare_versions('8.9.8-1', '8.9.8-2'), 0)


class ComparisonTest(unittest.TestCase):
    """
    Die schmalen Spalten zwischen den Versionsspalten: wie der linke Stand
    zum rechten steht. Die Staende folgen aufeinander - lokal, Server,
    Depot -, links soll also nie aelter sein als rechts.

    Anlass: win11-defender-platform lokal und auf dem Server -3, im Depot
    noch -1.
    """

    def test_der_fall_aus_dem_panel(self):
        self.assertEqual(STATUS.comparison('4.18.26080.3-3', '4.18.26080.3-3'),
                         ('✓', 'v_gleich'))
        self.assertEqual(STATUS.comparison('4.18.26080.3-3', '4.18.26080.3-1'),
                         ('⯈', 'v_neuer'))

    def test_links_neuer_in_der_produktversion(self):
        self.assertEqual(STATUS.comparison('4.19.1.0-1', '4.18.26080.3-9'),
                         ('⯈', 'v_neuer'))

    def test_hochgeladen_aber_nicht_gebaut(self):
        """Der Haken steht erst, wenn der hochgeladene Stand auch gebaut ist."""
        self.assertEqual(STATUS.comparison_local_server('8.9.8-4', '8.9.8-4', '8.9.8-3'),
                         ('\u26ed', 'v_bauen'))
        self.assertEqual(STATUS.comparison_local_server('8.9.8-4', '8.9.8-4', ''),
                         ('\u26ed', 'v_bauen'))
        self.assertEqual(STATUS.comparison_local_server('8.9.8-4', '8.9.8-4', '8.9.8-4'),
                         ('✓', 'v_gleich'))

    def test_ohne_baustand_wie_bisher(self):
        """Eine alte depot-list.py auf dem Server liefert "gebaut" nicht."""
        self.assertEqual(STATUS.comparison_local_server('8.9.8-4', '8.9.8-4', None),
                         ('✓', 'v_gleich'))

    def test_andere_zeichen_bleiben(self):
        self.assertEqual(STATUS.comparison_local_server('8.9.8-5', '8.9.8-4', ''),
                         ('⯈', 'v_neuer'))
        self.assertEqual(STATUS.comparison_local_server('8.9.8-4', '-', ''), STATUS.V_MISSING)

    def test_links_aelter(self):
        self.assertEqual(STATUS.comparison('8.9.8-1', '8.9.8-2'), ('⯇', 'v_aelter'))
        self.assertEqual(STATUS.comparison('8.9.7-5', '8.9.8-1'), ('⯇', 'v_aelter'))

    def test_paketversion_wird_als_zahl_verglichen(self):
        self.assertEqual(STATUS.comparison('8.9.8-10', '8.9.8-9'), ('⯈', 'v_neuer'))

    def test_rechts_nicht_vorhanden(self):
        self.assertEqual(STATUS.comparison('8.9.8-1', '-'), ('✗', 'v_fehlt'))

    def test_leer_solange_nichts_abgefragt_ist(self):
        self.assertEqual(STATUS.comparison('8.9.8-1', ''), ('', ''))

    def test_leer_ohne_linken_stand(self):
        self.assertEqual(STATUS.comparison('-', '8.9.8-1'), ('', ''))
        self.assertEqual(STATUS.comparison('-', '-'), ('', ''))

    def test_unlesbare_version(self):
        self.assertEqual(STATUS.comparison('8.9.8-1', '?'), ('?', ''))
        self.assertEqual(STATUS.comparison('8.9.8-?', '8.9.8-1'), ('?', ''))

    def test_sortiert_nach_zustand(self):
        for column in ('local_server', 'server_depot', 'server_dist'):
            key = [STATUS.sort_key(column, z)
                          for z in ('✗', '⯇', '⯈', '\u26ed', '?', '✓', '')]

            self.assertEqual(key, sorted(key), column)

    def test_zeile_nur_bei_lokalen_problemen(self):
        """Die Versionen zeigen die Zeichen, Zelle fuer Zelle - nicht die Zeile."""
        ok = {'needs_installer': True, 'installer': '3.0 MB', 'probe': 'aktuell'}
        without_file = {'needs_installer': True, 'installer': 'fehlt', 'probe': 'fehlt'}
        stale = {'needs_installer': True, 'installer': '1.0 MB', 'probe': 'veraltet'}
        file_package = {'needs_installer': False, 'installer': '-', 'probe': '-'}

        self.assertEqual(STATUS.lines_marker(ok), '')
        self.assertEqual(STATUS.lines_marker(without_file), 'missing')
        self.assertEqual(STATUS.lines_marker(stale), 'stale')
        self.assertEqual(STATUS.lines_marker(file_package), '')


class DistVersionTest(unittest.TestCase):
    """
    "Version dist/": frueher stand dort nur "ja", sobald irgendein Paket des
    Produkts dalag - ob es zum Stand auf dem Server passte, war nicht zu sehen.
    """

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.dist = self._folder.name
        self._prefix = STATUS.product_prefix
        STATUS.product_prefix = lambda: 'firma_'

    def tearDown(self):
        STATUS.product_prefix = self._prefix
        self._folder.cleanup()

    def create(self, *names):
        for name in names:
            open(os.path.join(self.dist, name), 'wb').close()

    def test_neuestes_paket_zaehlt(self):
        self.create('firma_foo_1.9.0-3.opsi', 'firma_foo_1.10.0-1.opsi',
                  'firma_foo_1.10.0-1.opsi.md5', 'firma_foo_1.10.0-1.opsi.zsync')
        self.assertEqual(STATUS.dist_version('foo', self.dist), '1.10.0-1')

    def test_paketversion_als_zahl(self):
        self.create('firma_foo_2.0-9.opsi', 'firma_foo_2.0-10.opsi')
        self.assertEqual(STATUS.dist_version('foo', self.dist), '2.0-10')

    def test_fremdes_produkt_mit_gleichem_anfang(self):
        self.create('firma_foo_bar_3.0-1.opsi')
        self.assertEqual(STATUS.dist_version('foo', self.dist), '')
        self.assertEqual(STATUS.dist_version('foo_bar', self.dist), '3.0-1')

    def test_ohne_verzeichnis(self):
        self.assertEqual(STATUS.dist_version('foo', os.path.join(self.dist, 'fehlt')), '')

    def test_verzeichnis_aus_der_konfiguration(self):
        self.assertEqual(STATUS.dist_directory({'local': {'dist_dir': self.dist}}), self.dist)
        self.assertEqual(STATUS.dist_directory({}), os.path.join(STATUS.ROOT, 'dist'))

    def test_eigene_zeichenspalte_vor_dist(self):
        """
        Das Zeichen steht in einer eigenen schmalen Spalte, damit es so gross
        ist wie in den anderen - in der dist/-Zelle konnte es nur so gross
        sein wie die Versionsnummer daneben.
        """
        self.assertIn('server_dist', STATUS.V_COLUMNS)
        self.assertEqual(STATUS.comparison('8.9.8-2', '-'), STATUS.V_MISSING)

    def test_sortiert_nach_version(self):
        self.assertEqual(STATUS.sort_key('dist', '8.9.8-2'),
                         STATUS.sort_key('version', '8.9.8-2'))


class VersionsSortingTest(unittest.TestCase):
    def key(self, value):
        return STATUS.sort_key('version', value)

    def test_paketversion_entscheidet_bei_gleicher_produktversion(self):
        self.assertLess(self.key('8.9.8-2'), self.key('8.9.8-10'))

    def test_produktversion_geht_vor(self):
        self.assertLess(self.key('8.9.8-10'), self.key('8.10.0-1'))
        self.assertLess(self.key('8.9.8-2'), self.key('8.9.8.1-1'))

    def test_unbekannt_steht_vorn_und_bleibt_vergleichbar(self):
        for value in ('-', '?', ''):
            self.assertLess(self.key(value), self.key('1.0-1'))

    def test_alle_versionsspalten_sortieren_gleich(self):
        for column in ('server', 'depot'):
            self.assertEqual(STATUS.sort_key(column, '8.9.8-2'),
                             self.key('8.9.8-2'), column)


class ProjectVersionInfoTest(unittest.TestCase):
    class Result:
        def __init__(self, stdout):
            self.stdout = stdout

    def test_zeigt_offizielle_version_und_kurzen_git_hash(self):
        def execute(command, **_kwargs):
            if command[-3:] == ['rev-parse', '--short=9', 'HEAD']:
                return self.Result('a1522acd8\n')
            self.assertEqual(command[-2:], ['status', '--porcelain'])
            return self.Result('')

        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, 'framework.toml'), 'w',
                      encoding='utf-8') as handle:
                handle.write('[framework]\nname = "Mein Paketbau"\n'
                             'version = "1.0.0"\n')
            text = STATUS.project_version_info(tmpdir, execute)

        self.assertEqual(text, 'Mein Paketbau v1.0.0-a1522acd8')

    def test_markiert_lokale_aenderungen(self):
        responses = iter(['a1522acd8\n', ' M bin/win/opsi_panel.py\n'])

        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, 'framework.toml'), 'w',
                      encoding='utf-8') as handle:
                handle.write('[framework]\nversion = "1.0.0"\n')
            text = STATUS.project_version_info(
                tmpdir, lambda _command, **_kwargs: self.Result(next(responses)))

        self.assertIn('v1.0.0-a1522acd8', text)
        self.assertIn('lokale Aenderungen', text)

    def test_faellt_ohne_einstellung_auf_den_bisherigen_namen_zurueck(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, 'framework.toml'), 'w',
                      encoding='utf-8') as handle:
                handle.write('[framework]\nversion = "1.0.0"\n')

            self.assertEqual(STATUS.project_name(tmpdir), 'opsi-Paketbau')


class ProjectVersionWithoutGitTest(unittest.TestCase):
    """
    "Info -> Version anzeigen" dort, wo git fehlt: auf einem Rechner ohne
    git, und in einem entpackten "git archive" ohne .git.
    """

    HASH = 'a1522acd8f3e4b5c6d7e8f9a0b1c2d3e4f5a6b7c'

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.write('framework.toml', '[framework]\nversion = "1.2.0"\n')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, text):
        path = os.path.join(self.tmp, *rel.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(text)

    @staticmethod
    def no_git(*_a, **_k):
        raise FileNotFoundError(2, 'nicht gefunden', 'git')

    @staticmethod
    def git_says_nothing(*_a, **_k):
        class Result:
            stdout = ''
        return Result()

    def info(self, execute=None):
        return STATUS.project_version_info(self.tmp, execute or self.no_git)

    def test_ohne_git_und_ohne_alles_kein_absturz(self):
        self.assertEqual(self.info(), 'opsi-Paketbau v1.2.0\nGit-Stand nicht verfuegbar.')

    def test_archiv(self):
        self.write('git-stand.txt', self.HASH + ' 2026-09-30\n')
        text = self.info()
        self.assertIn('v1.2.0-a1522acd8\n', text)
        self.assertIn('Archiv vom 30.09.2026', text)

    def test_archiv_geht_vor_einem_umgebenden_repository(self):
        # Innerhalb eines fremden Repositorys entpackt, faende git dessen
        # Stand - die Archivdatei ist eindeutiger.
        self.write('git-stand.txt', self.HASH + ' 2026-09-30\n')

        def foreign_git(command, **_k):
            class Result:
                stdout = 'fffffffff\n'
            return Result()
        self.assertIn('-a1522acd8', self.info(foreign_git))

    def test_platzhalter_im_arbeitsbaum_zaehlt_nicht(self):
        self.write('git-stand.txt', '$Format:%H %cs$\n')
        self.assertIn('Git-Stand nicht verfuegbar', self.info())

    def test_zweig_als_datei(self):
        self.write('.git/HEAD', 'ref: refs/heads/main\n')
        self.write('.git/refs/heads/main', self.HASH + '\n')
        text = self.info()
        self.assertIn('v1.2.0-a1522acd8\n', text)
        self.assertIn('git ist nicht installiert', text)

    def test_zweig_in_packed_refs(self):
        self.write('.git/HEAD', 'ref: refs/heads/main\n')
        self.write('.git/packed-refs', '# pack-refs with: peeled fully-peeled sorted\n'
                   'ffffffffffffffffffffffffffffffffffffffff refs/heads/anderer\n'
                   + self.HASH + ' refs/heads/main\n')
        self.assertIn('-a1522acd8', self.info())

    def test_losgeloester_head(self):
        self.write('.git/HEAD', self.HASH + '\n')
        self.assertIn('-a1522acd8', self.info())

    def test_worktree(self):
        # .git ist dort eine Datei, die Zweige liegen im gemeinsamen Ordner.
        self.write('.git', 'gitdir: haupt/.git/worktrees/wt\n')
        self.write('haupt/.git/worktrees/wt/HEAD', 'ref: refs/heads/main\n')
        self.write('haupt/.git/worktrees/wt/commondir', '../..\n')
        self.write('haupt/.git/refs/heads/main', self.HASH + '\n')
        self.assertIn('-a1522acd8', self.info())

    def test_git_da_aber_stumm(self):
        # git installiert, liefert aber nichts - etwa ein Netzlaufwerk, dem
        # es misstraut. "nicht installiert" waere dann falsch.
        self.write('.git/HEAD', self.HASH + '\n')
        text = self.info(self.git_says_nothing)
        self.assertIn('git lieferte keinen Stand', text)
        self.assertNotIn('nicht installiert', text)


class MsuModeTest(unittest.TestCase):
    EXISTING = ['win11-dotnet-framework-4', 'win11-25h2-cumulative']

    def test_bearbeiten_laed_ausgewaehltes_produkt_und_sperrt_seine_id(self):
        state = MSU.msu_mode_state(
            'bearbeiten', self.EXISTING, 'win11-25h2-cumulative')

        self.assertEqual(state['template'], 'win11-25h2-cumulative')
        self.assertEqual(state['product'], 'win11-25h2-cumulative')
        self.assertTrue(state['load'])

    def test_kopieren_laed_vorlage_aber_beginnt_mit_leerer_id(self):
        state = MSU.msu_mode_state(
            'kopieren', self.EXISTING, 'win11-25h2-cumulative')

        self.assertEqual(state['template'], 'win11-25h2-cumulative')
        self.assertEqual(state['product'], '')
        self.assertTrue(state['load'])

    def test_neu_anlegen_leert_vorlage_und_formular(self):
        state = MSU.msu_mode_state(
            'neu', self.EXISTING, 'win11-25h2-cumulative')

        self.assertEqual(state['template'], '')
        self.assertEqual(state['product'], '')
        self.assertFalse(state['load'])


class ServerCleanupCommandTest(unittest.TestCase):
    def test_cleanup_keeps_product_source(self):
        # Ein festes Praefix: das echte kaeme aus framework.toml und einer
        # gegebenenfalls vorhandenen framework.local.toml dieses Rechners.
        with patch.object(STATUS, 'product_prefix', return_value='intern_'):
            command = RUNNER.server_cleanup_command('7zip', '/home/adminuser/opsi-framework')

        self.assertIn('/home/adminuser/opsi-framework/build/7zip', command)
        self.assertIn('/home/adminuser/opsi-framework/dist/intern_7zip_', command)
        self.assertNotIn('products/7zip', command)
        self.assertNotIn('rm -rf -- "/home/adminuser/opsi-framework/products/7zip"', command)


class RunnerFlowTest(unittest.TestCase):
    """
    Erst lokal, dann einmal hochladen, dann der Server - und die
    Paketversion wird lokal erhoeht, bevor hochgeladen wird.

    Beides war vorher falsch herum: das Hochladen lief vor Laden und
    Analysieren, und --bump aenderte nur die Kopie auf dem Server, die das
    naechste Hochladen wieder ueberschrieb.
    """

    TOML = '[product]\nid = "{0}"\n\n[package]\nversion = 4   # Paketversion\n'

    class Server:
        target = 'user@server'
        remote = '/srv/repo'
        depot = ''
        mode = 'scp'

        def __init__(self, log, read):
            self.log = log
            self.read = read

        def sync_up(self, log=print, products=None):
            # Festhalten, welche Paketversion beim Hochladen in der Datei steht.
            self.log.append(('sync', tuple(products or ()), self.read()))

        failure = ()
        without_result_line = False
        options = None

        def ssh(self, command, **kwargs):
            self.log.append(('ssh', command))
            self.options = kwargs
            if 'opsi-build.sh' not in command:
                return 0, ''
            if self.without_result_line:
                return 127, 'bash: bin/build/opsi-build.sh: No such file or directory'
            products, skip = [], False
            for word in shlex.split(command.split('opsi-build.sh', 1)[1]):
                if skip:
                    skip = False
                elif word in ('--properties', '--depot'):
                    skip = True
                elif not word.startswith('-'):
                    products.append(word)
            good = [p for p in products if p not in self.failure]
            bad = [p for p in products if p in self.failure]
            return 0, ('Fertig\nOFW-ERGEBNIS erfolgreich=' + ','.join(good)
                       + ' fehlgeschlagen=' + ','.join(bad))

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self._old_root = STATUS.ROOT
        STATUS.ROOT = self._folder.name
        for pid in ('a', 'b'):
            os.makedirs(os.path.join(STATUS.ROOT, 'products', pid))
            with open(self.path(pid), 'w', encoding='utf-8') as handle:
                handle.write(self.TOML.format(pid))
        self.log = []

    def tearDown(self):
        STATUS.ROOT = self._old_root
        self._folder.cleanup()

    def path(self, pid):
        return os.path.join(STATUS.ROOT, 'products', pid, 'product.toml')

    def package_version(self, pid):
        import tomllib
        with open(self.path(pid), 'rb') as handle:
            return tomllib.load(handle)['package']['version']

    def runner(self, bump):
        runner = RUNNER.Runner(log=lambda _line: None, bump=bump)
        runner._server = self.Server(self.log, lambda: self.package_version('a'))
        runner.step_fetch = lambda pid: self.log.append(('fetch', pid))
        runner.step_probe = lambda pid: self.log.append(('probe', pid))
        runner.step_retrieve = lambda products: (
            self.log.append(('retrieve', tuple(products))), list(products))[1]
        return runner

    def test_failed_publish_still_requires_server_refresh(self):
        runner = self.runner(bump=False)
        runner._server.failure = ('a',)
        ok, failed = runner.run(['a'], ['build', 'publish'])
        self.assertEqual((ok, failed), ([], ['a']))
        self.assertTrue(RUNNER.server_sync_needed(
            ['build', 'publish'], ok,
            server_may_have_changed=runner.server_may_have_changed))

    def test_local_abort_keeps_successes_and_names_unprocessed_products(self):
        runner = self.runner(bump=False)
        runner.stop_on_error = True
        os.makedirs(os.path.join(STATUS.ROOT, 'products', 'c'))
        with open(self.path('c'), 'w', encoding='utf-8') as handle:
            handle.write(self.TOML.format('c'))
        def probe(pid):
            if pid == 'b':
                raise ValueError('Analyse fehlgeschlagen')
        runner.step_probe = probe
        self.assertEqual(runner.run(['a', 'b', 'c'], ['probe']), (['a'], ['b']))
        self.assertEqual(runner.unprocessed, ['c'])
        self.assertEqual(runner.completed_steps['a'], ['probe'])

    def test_remote_unprocessed_products_are_distinct_from_failures(self):
        from unittest.mock import patch
        runner = self.runner(bump=False)
        with patch.object(runner._server, 'ssh', return_value=(
                1, 'OFW-ERGEBNIS erfolgreich=a fehlgeschlagen=')):
            self.assertEqual(runner.run(['a', 'b'], ['build']), (['a'], []))
        self.assertEqual(runner.unprocessed, ['b'])
        self.assertEqual(runner.completed_steps['a'], ['build'])

    def test_cli_unprocessed_products_do_not_return_success(self):
        from unittest.mock import patch
        runner = self.runner(bump=False)
        runner.unprocessed = ['b']
        with patch.object(RUNNER, 'Runner', return_value=runner), \
                patch.object(runner, 'run', return_value=(['a'], [])):
            self.assertEqual(RUNNER.run_cli(
                ['--products', 'a,b', '--steps', 'build']), 1)

    def test_cli_skipped_products_do_not_return_complete_success(self):
        runner = self.runner(bump=False)
        runner.skipped = ['a']
        with patch.object(RUNNER, 'Runner', return_value=runner), \
                patch.object(runner, 'run', return_value=([], [])):
            self.assertEqual(RUNNER.run_cli(
                ['--products', 'a', '--steps', 'probe']), 1)

    def test_bearbeiten_laeuft_lokal_ohne_server(self):
        """'Paket bearbeiten' oeffnet nur das Fenster - kein Hochladen, kein Bauen."""
        runner = self.runner(bump=True)
        runner.step_edit = lambda pid: self.log.append(('edit', pid))

        ok, failed = runner.run(['a'], ['edit'])

        self.assertEqual(self.log, [('edit', 'a')])
        self.assertEqual((ok, failed), (['a'], []))

    def test_neue_produktversion_wird_beim_hochladen_nicht_erhoeht(self):
        """140.17.0.0 nach 140.16.0.0-6: die 1 bleibt, auch mit gesetztem Haken."""
        runner = self.runner(bump=True)
        runner.step_probe = lambda pid: pid == 'a' and runner._newly_begun.add(pid)

        runner.run(['a', 'b'], ['probe', 'sync'])

        (sync,) = [e for e in self.log if e[0] == 'sync']
        self.assertEqual(sync[2], 4)
        self.assertEqual(self.package_version('b'), 5)

    def test_bauen_und_einspielen_in_einer_verbindung(self):
        """Frueher je Produkt eine fuers Bauen und eine fuers Einspielen."""
        runner = self.runner(bump=False)

        ok, failed = runner.run(['a', 'b'], ['sync', 'build', 'publish', 'retrieve'])

        server = [e[1] for e in self.log if e[0] == 'ssh']
        self.assertEqual(len(server), 1)
        self.assertIn('--publish', server[0])
        self.assertTrue(runner._server.options['tty'])
        self.assertEqual([e for e in self.log if e[0] == 'retrieve'],
                         [('retrieve', ('a', 'b'))])
        self.assertEqual((ok, failed), (['a', 'b'], []))

    def test_fehlgeschlagenes_produkt_wird_nicht_abgeholt(self):
        runner = self.runner(bump=False)
        runner._server.failure = ('a',)

        ok, failed = runner.run(['a', 'b'], ['build', 'retrieve'])

        self.assertEqual([e for e in self.log if e[0] == 'retrieve'],
                         [('retrieve', ('b',))])
        self.assertEqual((ok, failed), (['b'], ['a']))

    def test_ohne_ergebniszeile_gilt_nichts_als_gebaut(self):
        """Etwa, wenn auf dem Server noch die alte Fassung des Skripts liegt."""
        runner = self.runner(bump=False)
        runner._server.without_result_line = True

        ok, failed = runner.run(['a', 'b'], ['build', 'retrieve'])

        self.assertNotIn('retrieve', self.kinds())
        self.assertEqual((ok, failed), ([], ['a', 'b']))

    def test_bei_fehler_ganz_abbrechen(self):
        runner = self.runner(bump=False)
        runner.stop_on_error = True
        runner._server.failure = ('a',)

        ok, failed = runner.run(['a', 'b'], ['build', 'retrieve'])

        self.assertIn('--stop-on-error', [e[1] for e in self.log if e[0] == 'ssh'][0])
        self.assertNotIn('retrieve', self.kinds())
        self.assertEqual((ok, failed), ([], ['a', 'b']))

    def kinds(self):
        return [entry[0] for entry in self.log]

    def test_erst_lokal_dann_hochladen_dann_server(self):
        self.runner(bump=False).run(['a', 'b'], list(RUNNER.DEFAULT_STEPS))
        kinds = self.kinds()

        upload = kinds.index('sync')
        self.assertEqual(kinds.count('sync'), 1)
        self.assertTrue(all(i < upload for i, kind in enumerate(kinds)
                            if kind in ('fetch', 'probe')), kinds)
        self.assertTrue(all(i > upload for i, kind in enumerate(kinds)
                            if kind in ('ssh', 'retrieve')), kinds)

    def test_paketversion_steht_beim_hochladen_schon_in_der_datei(self):
        ok, failed = self.runner(bump=True).run(['a', 'b'], list(RUNNER.DEFAULT_STEPS))

        sync = [e for e in self.log if e[0] == 'sync'][0]
        self.assertEqual(sync[2], 5)
        self.assertEqual((self.package_version('a'), self.package_version('b')), (5, 5))
        self.assertEqual((sorted(ok), failed), (['a', 'b'], []))

    def test_der_server_erhoeht_nicht_noch_einmal(self):
        self.runner(bump=True).run(['a'], list(RUNNER.DEFAULT_STEPS))

        build = [e[1] for e in self.log if e[0] == 'ssh']
        self.assertTrue(build)
        self.assertTrue(all('--bump' not in command for command in build), build)

    def test_nur_hochladen_mit_haken_erhoeht(self):
        """
        Der Fall, an dem die erste Fassung scheiterte: Produkte waehlen,
        Haken setzen, 'Hochladen' - die Paketversion blieb stehen, weil nur
        erhoeht wurde, wenn im selben Lauf auch gebaut wurde.
        """
        self.runner(bump=True).run(['a', 'b'], ['sync'])

        self.assertEqual((self.package_version('a'), self.package_version('b')), (5, 5))
        self.assertEqual(self.kinds(), ['sync'])
        self.assertEqual(self.log[0][2], 5)

    def test_nur_bauen_erhoeht_nicht(self):
        """
        Wer erst hochlaedt und dann mit stehendem Haken baut, soll nicht
        zwei Nummern auf einmal bekommen.
        """
        self.runner(bump=True).run(['a'], ['build'])

        self.assertEqual(self.kinds(), ['ssh'])
        self.assertEqual(self.package_version('a'), 4)

    def test_hochladen_und_danach_bauen_erhoeht_einmal(self):
        self.runner(bump=True).run(['a'], ['sync'])
        self.runner(bump=True).run(['a'], ['build'])

        self.assertEqual(self.package_version('a'), 5)

    def test_ohne_haken_bleibt_die_paketversion(self):
        self.runner(bump=False).run(['a'], ['sync', 'build'])

        self.assertEqual(self.package_version('a'), 4)

    def test_ohne_hochladen_wird_nicht_erhoeht(self):
        self.runner(bump=True).run(['a'], ['probe'])

        self.assertEqual(self.package_version('a'), 4)

    def test_verworfenes_produkt_wird_weder_erhoeht_noch_gebaut(self):
        runner = self.runner(bump=True)
        runner.stop_on_error = True

        def probe(pid):
            if pid == 'a':
                raise RUNNER.Skipped()
        runner.step_probe = probe

        ok, failed = runner.run(['a', 'b'], list(RUNNER.DEFAULT_STEPS))

        self.assertEqual((self.package_version('a'), self.package_version('b')), (4, 5))
        self.assertEqual((ok, failed), (['b'], []))
        self.assertEqual(runner.skipped, ['a'])
        sync = [e for e in self.log if e[0] == 'sync'][0]
        self.assertEqual(sync[1], ('b',))
        self.assertFalse([e for e in self.log
                          if e[0] == 'ssh' and "opsi-build.sh a" in e[1]])

    def test_skipped_only_run_has_no_error_and_no_followup_actions(self):
        runner = self.runner(bump=True)
        lines = []
        runner.log = lines.append
        runner.stop_on_error = True
        runner.step_probe = Mock(side_effect=RUNNER.Skipped())
        ok, failed = runner.run(['a'], ['probe', 'sync', 'build', 'publish',
                                        'retrieve', 'cleanup'])
        self.assertEqual((ok, failed), ([], []))
        self.assertEqual(runner.skipped, ['a'])
        self.assertEqual(self.package_version('a'), 4)
        self.assertEqual(self.log, [])
        self.assertFalse(runner.server_may_have_changed)
        self.assertTrue(any('1 uebersprungen (a)' in line for line in lines), lines)
        self.assertFalse(any(line.startswith(('FEHLER', 'OK:')) for line in lines), lines)

    def test_real_error_remains_failed_next_to_skipped_product(self):
        runner = self.runner(bump=False)
        lines = []
        runner.log = lines.append

        def probe(pid):
            if pid == 'a':
                raise RUNNER.Skipped()
            raise ValueError('echter Fehler')

        runner.step_probe = probe
        self.assertEqual(runner.run(['a', 'b'], ['probe']), ([], ['b']))
        self.assertEqual(runner.skipped, ['a'])
        self.assertTrue(any('Lauf mit fehlgeschlagenen Produkten' in line for line in lines))

    def test_skip_state_is_reset_for_next_run(self):
        runner = self.runner(bump=False)
        runner.step_probe = Mock(side_effect=RUNNER.Skipped())
        runner.run(['a'], ['probe'])
        runner.step_probe = Mock()
        self.assertEqual(runner.run(['a'], ['probe']), (['a'], []))
        self.assertEqual(runner.skipped, [])

    def test_msu_probe_logs_configured_date_instead_of_missing_file_version(self):
        runner = self.runner(bump=False)
        lines = []
        runner.log = lines.append
        data = {'detected_type': 'msu', 'version': '', 'version_trusted': False,
                'version_override': '2026.10.13'}
        with patch.object(RUNNER.review_mod, 'needs_installer', return_value=True), \
                patch.object(RUNNER.review_mod, 'load_probe', return_value={}), \
                patch.object(RUNNER.probe_mod, 'probe_product', return_value=(data, 'synthetic')), \
                patch.object(runner, 'check_result_before_create'):
            RUNNER.Runner.step_probe(runner, 'a')
        self.assertTrue(any('Paketdatum' in line and '2026.10.13' in line
                            and 'source.version' in line for line in lines), lines)
        self.assertFalse(any('NICHT ERMITTELBAR' in line for line in lines), lines)

    def load_returns(self, runner, result):
        def fetch(pid):
            self.log.append(('fetch', pid))
            if isinstance(result, Exception):
                raise result
            return result
        runner.step_fetch = fetch
        return runner

    def test_nach_dem_laden_wird_analysiert(self):
        runner = self.load_returns(self.runner(bump=False), 'products/a/files/x.msi')

        ok, failed = runner.run(['a'], ['fetch'])

        self.assertEqual(self.log, [('fetch', 'a'), ('probe', 'a')])
        self.assertEqual((ok, failed), (['a'], []))

    def test_ohne_geladene_datei_wird_nicht_analysiert(self):
        """Ohne [source] url liefert "Von URL laden" nichts."""
        runner = self.load_returns(self.runner(bump=False), None)

        runner.run(['a'], ['fetch'])

        self.assertEqual(self.log, [('fetch', 'a')])

    def test_fehlgeschlagenes_laden_wird_nicht_analysiert(self):
        runner = self.load_returns(self.runner(bump=False), RuntimeError('404'))

        ok, failed = runner.run(['a'], ['fetch'])

        self.assertEqual(self.log, [('fetch', 'a')])
        self.assertEqual((ok, failed), ([], ['a']))

    def test_mit_analysieren_in_den_schritten_nur_einmal(self):
        runner = self.load_returns(self.runner(bump=False), 'products/a/files/x.msi')

        runner.run(['a'], ['fetch', 'probe'])

        self.assertEqual(self.log, [('fetch', 'a'), ('probe', 'a')])

    def test_kommentar_und_zeile_bleiben_erhalten(self):
        STATUS.bump_package_version('a', log=lambda _z: None)

        with open(self.path('a'), encoding='utf-8') as handle:
            text = handle.read()
        self.assertIn('version = 5', text)
        self.assertIn('# Paketversion', text)

    def test_ohne_paketversion_bleibt_die_datei_unangetastet(self):
        with open(self.path('a'), 'w', encoding='utf-8') as handle:
            handle.write('[product]\nid = "a"\n')

        self.assertIsNone(STATUS.bump_package_version('a', log=lambda _z: None))
        with open(self.path('a'), encoding='utf-8') as handle:
            self.assertEqual(handle.read(), '[product]\nid = "a"\n')


class PackageVersionNewTest(unittest.TestCase):
    """Neue Produktversion - die Paketversion beginnt wieder bei 1."""

    TOML = ('[product]\nid = "a"\n\n[package]\nversion = 6   # Paketversion\n\n'
            '[source]\ninstaller = "files/setup.exe"\ntype = "nsis"\n{0}')

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self._old = (STATUS.ROOT, STATUS.review_mod.ROOT)
        STATUS.ROOT = STATUS.review_mod.ROOT = self._folder.name
        os.makedirs(os.path.join(self._folder.name, 'products', 'a'))
        self.log = []
        self.runner = RUNNER.Runner(log=self.log.append)

    def tearDown(self):
        STATUS.ROOT, STATUS.review_mod.ROOT = self._old
        self._folder.cleanup()

    def write(self, version_line=''):
        with open(os.path.join(self._folder.name, 'products', 'a', 'product.toml'),
                  'w', encoding='utf-8') as handle:
            handle.write(self.TOML.format(version_line))

    def read(self):
        import tomllib
        with open(os.path.join(self._folder.name, 'products', 'a', 'product.toml'),
                  'rb') as handle:
            return tomllib.load(handle)['package']['version']

    def test_neue_datei(self):
        self.write()
        self.runner.package_version_new_begin('a', '140.16.0.0', {'version': '140.17.0.0'})
        self.assertEqual(self.read(), 1)
        self.assertIn('a', self.runner._newly_begun)
        self.assertTrue(any('6 -> 1' in z for z in self.log), self.log)

    def test_gleiche_version_bleibt(self):
        self.write()
        self.runner.package_version_new_begin('a', '140.16.0.0', {'version': '140.16.0.0'})
        self.assertEqual(self.read(), 6)
        self.assertNotIn('a', self.runner._newly_begun)

    def test_build_metadaten_sind_keine_neue_version(self):
        self.write()
        self.runner.package_version_new_begin('a', '1.3.315', {'version': '1.3.315+420b08b2a9'})
        self.assertEqual(self.read(), 6)

    def test_source_version_gewinnt(self):
        self.write('version = "2.0"\n')
        self.runner.package_version_new_begin('a', '1.0', {'version': '1.0'})
        self.assertEqual(self.read(), 1)

    def test_ausdruecklich_eingetragen_bleibt(self):
        self.write()
        self.runner.package_version_new_begin('a', '1.0', {'version': '2.0'},
                                              explicit=True)
        self.assertEqual(self.read(), 6)
        self.assertIn('a', self.runner._newly_begun)

    def test_ohne_bisherige_version_nichts(self):
        self.write()
        self.runner.package_version_new_begin('a', '', {'version': '2.0'})
        self.assertEqual(self.read(), 6)


class ServerSyncTest(unittest.TestCase):
    """
    Nach Hochladen, Bauen und Einspielen gleicht das Panel die Liste von
    selbst mit dem Server ab - sonst zeigte sie nach dem Einspielen weiter
    den alten Depot-Stand.
    """

    def test_nach_schritten_mit_serverwirkung(self):
        for steps in (['sync'], ['build'], ['publish'], list(RUNNER.DEFAULT_STEPS),
                      list(RUNNER.DEFAULT_STEPS) + ['publish']):
            self.assertTrue(RUNNER.server_sync_needed(steps, ['a']), steps)

    def test_nicht_nach_rein_lokalen_schritten(self):
        for steps in (['fetch'], ['probe'], ['fetch', 'probe'], ['retrieve']):
            self.assertFalse(RUNNER.server_sync_needed(steps, ['a']), steps)

    def test_nicht_ohne_erfolgreiches_produkt(self):
        self.assertFalse(RUNNER.server_sync_needed(['sync', 'build'], []))


class ServerCommandTest(unittest.TestCase):
    """
    Der eine Aufruf von opsi-build.sh je Serverphase. Jeder uebernommene
    Wert muss ein einziges Shell-Argument bleiben.
    """

    REMOTE = '/srv/opsi repo; touch /tmp/unerwuenscht'
    DEPOT = 'depot01; touch /tmp/unerwuenscht'
    ID = 'x; touch /tmp/unerwuenscht'

    def test_bauen_quotiert_pfad_und_produkt_ids(self):
        command = RUNNER.server_command(self.REMOTE, [self.ID, 'b'], True, False)

        self.assertIn('cd ' + shlex.quote(self.REMOTE) + ' &&', command)
        self.assertTrue(command.endswith('opsi-build.sh ' + shlex.quote(self.ID) + ' b'),
                        command)
        self.assertNotIn('publish', command)

    def test_bauen_und_einspielen_in_einem_aufruf(self):
        properties = 'keep; touch /tmp/unerwuenscht'
        command = RUNNER.server_command(self.REMOTE, ['a', 'b'], True, True,
                                     properties=properties, depot=self.DEPOT)

        self.assertEqual(command.count('opsi-build.sh'), 1)
        self.assertIn('--publish', command)
        self.assertIn('--properties ' + shlex.quote(properties), command)
        self.assertIn('--depot ' + shlex.quote(self.DEPOT), command)

    def test_nur_einspielen(self):
        self.assertIn('--only-publish',
                      RUNNER.server_command(self.REMOTE, ['a'], False, True))

    def test_bei_fehler_ganz_abbrechen(self):
        self.assertIn('--stop-on-error',
                      RUNNER.server_command(self.REMOTE, ['a'], True, False,
                                          stop_on_error=True))

    def test_ergebniszeile(self):
        output = ('Produkt: a\nFertig: 2 erfolgreich\n'
                   'OFW-ERGEBNIS erfolgreich=a,c fehlgeschlagen=b\n')

        self.assertEqual(RUNNER.read_result(output), (['a', 'c'], ['b']))

    def test_leere_listen(self):
        self.assertEqual(RUNNER.read_result('OFW-ERGEBNIS erfolgreich= fehlgeschlagen=a'),
                         ([], ['a']))

    def test_ohne_ergebniszeile(self):
        self.assertIsNone(RUNNER.read_result('FEHLER: python3 wurde nicht gefunden.'))

    def test_aufraeumen_in_einem_aufruf(self):
        command = RUNNER.cleanup_command(['a', 'b'], '/srv/repo')

        self.assertIn('/srv/repo/build/a', command)
        self.assertIn('/srv/repo/build/b', command)
        self.assertNotIn('products/', command)


class DownloadCancelTest(unittest.TestCase):
    """
    "Stopp" waehrend eines Downloads: frueher lief er zu Ende - bei einem
    Kumulativupdate Minuten -, weil der Abbruch nur zwischen zwei Schritten
    geprueft wurde.
    """

    def test_abbruchsignal_erreicht_den_download(self):
        seen = {}

        def fetch_product(product_id, cfg=None, log=print, remember=True, cancel=None):
            seen['cancel'] = cancel
            return None

        runner = RUNNER.Runner(log=lambda line: None)
        runner._config = {}
        with patch.object(RUNNER.status, 'product_status', return_value={}), \
                patch.object(RUNNER.fetch_mod, 'fetch_product', fetch_product):
            runner.step_fetch('alpha')
        self.assertFalse(seen['cancel']())
        runner.stop_flag.set()
        self.assertTrue(seen['cancel']())

    def test_abgebrochener_download_beendet_den_lauf(self):
        lines = []
        runner = RUNNER.Runner(log=lines.append)
        runner._config = {}
        with patch.object(RUNNER.status, 'product_status', return_value={}), \
                patch.object(RUNNER.fetch_mod, 'fetch_product',
                             side_effect=RUNNER.ofwhttp.Cancelled('abgebrochen')):
            with self.assertRaises(RUNNER.Stopped):
                runner.step_fetch('alpha')
        self.assertTrue(any('bisherige Datei bleibt' in line for line in lines))


class UnchangedVersionTest(unittest.TestCase):
    """
    "Neue Herstellerversionen uebernehmen": hat die geladene Datei keine
    neue Version, wird das Produkt uebersprungen - vor dem
    Bestaetigungsfenster. Der gemeldete Fall: Python 3.13.18 gab es nur
    als Quellcode, geladen wurde wieder 3.13.17.
    """

    def probe(self, before, after, require=True):
        lines = []
        runner = RUNNER.Runner(log=lines.append, require_new_version=require)
        with patch.object(RUNNER.review_mod, 'needs_installer', return_value=True), \
                patch.object(RUNNER.review_mod, 'load_probe', return_value=before), \
                patch.object(RUNNER.probe_mod, 'probe_product',
                             return_value=(after, 'probe.json')), \
                patch.object(RUNNER.probe_mod, 'version_message', return_value='Version'), \
                patch.object(runner, 'check_result_before_create') as review:
            try:
                runner.step_probe('python3-13')
                skipped = False
            except RUNNER.Skipped:
                skipped = True
        return skipped, review, lines

    def test_gleiche_version_wird_vor_dem_fenster_uebersprungen(self):
        skipped, review, lines = self.probe({'version': '3.13.17150.0'},
                                            {'version': '3.13.17150.0'})
        self.assertTrue(skipped)
        review.assert_not_called()
        self.assertTrue(any('weiterhin die Version 3.13.17150.0' in line for line in lines))

    def test_neue_version_geht_weiter_zum_fenster(self):
        skipped, review, _lines = self.probe({'version': '3.13.17150.0'},
                                             {'version': '3.13.18150.0'})
        self.assertFalse(skipped)
        review.assert_called_once()

    def test_ohne_den_schalter_bleibt_alles_wie_bisher(self):
        # "Von URL laden" und "Analysieren" einzeln: dort darf dieselbe
        # Version gerade gewollt sein, etwa eine neu gebaute Datei.
        skipped, review, _lines = self.probe({'version': '1.0'}, {'version': '1.0'},
                                             require=False)
        self.assertFalse(skipped)
        review.assert_called_once()

    def test_ohne_vorherige_oder_lesbare_version_wird_nicht_entschieden(self):
        for before, after in (({}, {'version': '1.0'}), ({'version': '1.0'}, {}),
                              (None, {'version': '1.0'})):
            with self.subTest(before=before, after=after):
                skipped, review, _lines = self.probe(before, after)
                self.assertFalse(skipped)
                review.assert_called_once()

    def test_herstellerbuilds_mit_bindestrich_bleiben_verschieden(self):
        skipped, _review, _lines = self.probe({'version': '26.04-1'}, {'version': '26.04-2'})
        self.assertFalse(skipped)

    def test_uebersprungenes_produkt_wird_nicht_hochgeladen_oder_gebaut(self):
        runner = RUNNER.Runner(log=lambda _line: None, require_new_version=True)
        runner.step_fetch = Mock(return_value='datei')
        runner.step_sync = Mock()
        runner.step_server = Mock()
        with patch.object(RUNNER.os.path, 'isfile', return_value=True), \
                patch.object(RUNNER.review_mod, 'needs_installer', return_value=True), \
                patch.object(RUNNER.review_mod, 'load_probe', return_value={'version': '2'}), \
                patch.object(RUNNER.probe_mod, 'probe_product',
                             return_value=({'version': '2'}, 'probe.json')), \
                patch.object(RUNNER.probe_mod, 'version_message', return_value='Version'):
            ok, failed = runner.run(['python3-13'], ['fetch', 'probe', 'sync', 'build'])
        self.assertEqual((ok, failed, runner.skipped), ([], [], ['python3-13']))
        runner.step_sync.assert_not_called()
        runner.step_server.assert_not_called()


if __name__ == '__main__':
    unittest.main()


TRANSPORT_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', 'transport.py')
TRANSPORT_SPEC = importlib.util.spec_from_file_location('transport', TRANSPORT_PATH)
TRANSPORT = importlib.util.module_from_spec(TRANSPORT_SPEC)
TRANSPORT_SPEC.loader.exec_module(TRANSPORT)


class ToolSyncTest(unittest.TestCase):
    """
    Der Abgleich der Server-Skripte beim Start. Er entscheidet daran, ob
    sich der Fingerabdruck unterscheidet - deshalb muss "nichts geaendert"
    verlaesslich leer bleiben, sonst meldet das Panel bei jedem Start
    etwas.
    """

    def _build(self, root):
        os.makedirs(os.path.join(root, 'bin', 'build'))
        os.makedirs(os.path.join(root, 'bin', 'win'))
        os.makedirs(os.path.join(root, 'bin', 'win', '__pycache__'))
        os.makedirs(os.path.join(root, 'common'))
        os.makedirs(os.path.join(root, 'products', 'firefox'))
        for path, content in (
            (('bin', 'build', 'generate.py'), 'print(1)\n'),
            (('bin', 'win', 'transport.py'), 'print(2)\n'),
            (('bin', 'win', 'config.toml'), 'geheim = "x"\n'),
            (('bin', 'win', '__pycache__', 'x.pyc'), 'egal'),
            (('common', 'setup.opsiscript'), '[Actions]\n'),
            (('framework.toml',), 'prefix = "intern_"\n'),
            (('products', 'firefox', 'product.toml'), 'id = "firefox"\n'),
        ):
            with open(os.path.join(root, *path), 'w', encoding='utf-8') as h:
                h.write(content)

    def test_manifest_nimmt_nur_werkzeuge(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._build(tmpdir)
            m = TRANSPORT.tool_manifest(tmpdir)

        self.assertIn('bin/build/generate.py', m)
        self.assertIn('common/setup.opsiscript', m)
        self.assertIn('framework.toml', m)
        self.assertNotIn('framework.local.toml', m)
        # Produkte gehen den Abgleich nichts an - sonst wuerde bei jedem
        # neuen Paket "etwas aktualisiert" gemeldet.
        self.assertNotIn('products/firefox/product.toml', m)
        # Die lokalen Zugangsdaten bleiben lokal.
        self.assertNotIn('bin/win/config.toml', m)
        self.assertFalse([p for p in m if '__pycache__' in p])

    def test_lokale_framework_datei_gehoert_zu_den_werkzeugen(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._build(tmpdir)
            with open(os.path.join(tmpdir, 'framework.local.toml'), 'w',
                      encoding='utf-8') as handle:
                handle.write('[products]\nprefix = "firma_"\n')
            m = TRANSPORT.tool_manifest(tmpdir)
        self.assertIn('framework.local.toml', m)

    def test_gleicher_stand_meldet_nichts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._build(tmpdir)
            m = TRANSPORT.tool_manifest(tmpdir)

        new, changed, dropped = TRANSPORT.manifest_difference(m, dict(m))
        self.assertEqual((new, changed, dropped), ([], [], []))

    def test_erkennt_aenderung_neu_und_entfallen(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._build(tmpdir)
            local = TRANSPORT.tool_manifest(tmpdir)

        removed = dict(local)
        removed['bin/build/generate.py'] = '0' * 64        # geaendert
        removed['bin/build/veraltet.py'] = '1' * 64        # nur dort
        del removed['framework.toml']                       # nur hier

        new, changed, dropped = TRANSPORT.manifest_difference(local, removed)
        self.assertEqual(new, ['framework.toml'])
        self.assertEqual(changed, ['bin/build/generate.py'])
        self.assertEqual(dropped, ['bin/build/veraltet.py'])

    def test_leeres_gegenueber_bedeutet_alles_neu(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._build(tmpdir)
            local = TRANSPORT.tool_manifest(tmpdir)

        new, changed, dropped = TRANSPORT.manifest_difference(local, {})
        self.assertEqual(sorted(new), sorted(local))
        self.assertEqual((changed, dropped), ([], []))
