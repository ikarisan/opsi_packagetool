import datetime as dt
import importlib.util
import os
import shlex
import sys
import tempfile
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'build', 'depot-list.py')
SPEC = importlib.util.spec_from_file_location('depot_list', MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

def _lade(name, datei):
    """
    Laedt ein Werkzeug aus bin/win/ unter seinem Namen.

    Der Eintrag in sys.modules ist wichtig und keine Zierde: panel_ablauf
    importiert panel_stand. Ohne den Eintrag entstuende dabei eine ZWEITE
    Ausgabe von panel_stand, und ein hier umgebogenes STAND.ROOT gaelte
    fuer den Runner nicht - die Pruefung liefe still gegen das echte
    Repository.
    """
    if name in sys.modules:
        return sys.modules[name]
    pfad = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', datei)
    spec = importlib.util.spec_from_file_location(name, pfad)
    modul = importlib.util.module_from_spec(spec)
    sys.modules[name] = modul
    spec.loader.exec_module(modul)
    return modul


STAND = _lade('panel_stand', 'panel_stand.py')
ABLAUF = _lade('panel_ablauf', 'panel_ablauf.py')
PANEL = _lade('opsi_panel', 'opsi_panel.py')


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


class DepotListHomeTest(unittest.TestCase):
    """
    Was per Hochladen im Repository auf dem Server liegt. "Serverstand
    abrufen" kannte frueher nur das Depot - ein hochgeladenes, aber noch
    nicht eingespieltes Paket war damit nicht zu erkennen.
    """

    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self.wurzel = self._ordner.name

    def tearDown(self):
        self._ordner.cleanup()

    def produkt(self, name, toml, probe=None):
        verzeichnis = os.path.join(self.wurzel, 'products', name)
        _schreibe(verzeichnis, 'product.toml', toml)
        if probe is not None:
            _schreibe(verzeichnis, 'probe.json', probe)

    def test_version_aus_product_toml(self):
        self.produkt('a', '[source]\nversion = "1.2"\n\n[package]\nversion = 3\n')

        eintrag = MODULE.read_home(self.wurzel, 'intern_')[0]

        self.assertEqual(
            (eintrag['id'], eintrag['version'], eintrag['package_version'],
             eintrag['problem']),
            ('intern_a', '1.2', '3', ''))

    def test_version_aus_probe_json(self):
        self.produkt('b', '[source]\nversion = ""\n\n[package]\nversion = 1\n',
                     '{"version": "8.9.8"}')

        self.assertEqual(MODULE.read_home(self.wurzel, '')[0]['version'], '8.9.8')

    def test_version_wie_beim_bauen(self):
        """Sonst stand "Version Server" auf 1.3.315+420b08b2a9, das Depot auf 1.3.315."""
        self.produkt('d', '[source]\nversion = ""\n\n[package]\nversion = 1\n',
                     '{"version": "1.3.315+420b08b2a9"}')

        self.assertEqual(MODULE.read_home(self.wurzel, '')[0]['version'], '1.3.315')

    def test_kaputte_product_toml_wird_benannt(self):
        self.produkt('c', '[package\nversion = ')

        self.assertIn('fehlerhaft', MODULE.read_home(self.wurzel, '')[0]['problem'])

    def test_ohne_repository_leer(self):
        self.assertEqual(MODULE.read_home(self.wurzel, ''), [])

    def test_dateien_unter_products_sind_keine_produkte(self):
        """Im Panel stand sonst ein Produkt "intern_.gitkeep"."""
        _schreibe(os.path.join(self.wurzel, 'products'), '.gitkeep', '')
        _schreibe(os.path.join(self.wurzel, 'products'), 'LIESMICH.txt', 'x')
        os.makedirs(os.path.join(self.wurzel, 'products', '.versteckt'))
        self.produkt('a', '[source]\nversion = "1.2"\n\n[package]\nversion = 3\n')

        self.assertEqual([e['id'] for e in MODULE.read_home(self.wurzel, 'intern_')],
                         ['intern_a'])

    def test_verzeichnis_ohne_product_toml_ist_kein_produkt(self):
        os.makedirs(os.path.join(self.wurzel, 'products', 'leer'))

        self.assertEqual(MODULE.read_home(self.wurzel, ''), [])


class GebautesPaketTest(unittest.TestCase):
    """Welches Paket auf dem Server unter build/<id>/ fertig gebaut liegt."""

    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self.wurzel = self._ordner.name

    def tearDown(self):
        self._ordner.cleanup()

    def lege(self, name, *dateien):
        verzeichnis = os.path.join(self.wurzel, 'build', name)
        os.makedirs(verzeichnis, exist_ok=True)
        for datei in dateien:
            open(os.path.join(verzeichnis, datei), 'wb').close()

    def test_paket_mit_praefix(self):
        self.lege('firefox', 'intern_firefox_156.0.0.0-4.opsi', 'intern_firefox_156.0.0.0-4.opsi.md5',
                  'intern_firefox_156.0.0.0-4.opsi.zsync')
        self.assertEqual(MODULE.gebautes_paket(self.wurzel, 'firefox', 'intern_'), '156.0.0.0-4')

    def test_bindestrich_und_unterstrich_in_der_version(self):
        self.lege('a', 'a_1.0-rc_2-11.opsi')
        self.assertEqual(MODULE.gebautes_paket(self.wurzel, 'a'), '1.0-rc_2-11')

    def test_nicht_gebaut(self):
        self.assertEqual(MODULE.gebautes_paket(self.wurzel, 'fehlt', 'intern_'), '')
        self.lege('b')
        self.assertEqual(MODULE.gebautes_paket(self.wurzel, 'b', 'intern_'), '')

    def test_fremdes_produkt_mit_gleichem_anfang(self):
        self.lege('foo', 'intern_foo_bar_1.0-1.opsi')
        self.assertEqual(MODULE.gebautes_paket(self.wurzel, 'foo', 'intern_'), 'bar_1.0-1')
        self.lege('foo_bar', 'intern_foo_bar_1.0-1.opsi')
        self.assertEqual(MODULE.gebautes_paket(self.wurzel, 'foo_bar', 'intern_'), '1.0-1')

    def test_read_home_meldet_den_baustand(self):
        verzeichnis = os.path.join(self.wurzel, 'products', 'a')
        _schreibe(verzeichnis, 'product.toml', '[source]\nversion = "1.2"\n\n[package]\nversion = 3\n')
        self.assertEqual(MODULE.read_home(self.wurzel, 'intern_')[0]['gebaut'], '')
        self.lege('a', 'intern_a_1.2-3.opsi')
        self.assertEqual(MODULE.read_home(self.wurzel, 'intern_')[0]['gebaut'], '1.2-3')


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
        self.assertEqual(STAND.compare_versions('8.9.8-1', '8.9.8'), 0)
        self.assertLess(STAND.compare_versions('8.9.7', '8.9.8'), 0)
        self.assertGreater(STAND.compare_versions('8.9.9', '8.9.8'), 0)


class VersionsanzeigeTest(unittest.TestCase):
    """
    "Version lokal" und "Version Server" in derselben Form. Links stand
    frueher nur die Produktversion - ein neu gebautes Paket unterschied
    sich vom Server aber gerade in der Paketversion.
    """

    def test_produkt_und_paketversion(self):
        self.assertEqual(STAND.versionsanzeige('8.9.8', '2'), '8.9.8-2')
        self.assertEqual(STAND.versionsanzeige('2026.08.11', 1), '2026.08.11-1')

    def test_nichts_bekannt_bleibt_leer(self):
        """Das eigene Zeichen setzt der Aufrufer: "?" oder "-"."""
        self.assertEqual(STAND.versionsanzeige('', None), '')

    def test_eine_haelfte_fehlt(self):
        self.assertEqual(STAND.versionsanzeige('8.9.8', ''), '8.9.8-?')
        self.assertEqual(STAND.versionsanzeige(None, '3'), '?-3')

    def test_markierung_rechnet_weiter_ohne_paketversion(self):
        """Ein neuer Paketstand allein ist keine abweichende Produktversion."""
        self.assertEqual(STAND.compare_versions('8.9.8-1', '8.9.8-2'), 0)


class VergleichTest(unittest.TestCase):
    """
    Die schmalen Spalten zwischen den Versionsspalten: wie der linke Stand
    zum rechten steht. Die Staende folgen aufeinander - lokal, Server,
    Depot -, links soll also nie aelter sein als rechts.

    Anlass: win11-defender-platform lokal und auf dem Server -3, im Depot
    noch -1.
    """

    def test_der_fall_aus_dem_panel(self):
        self.assertEqual(STAND.vergleich('4.18.26080.3-3', '4.18.26080.3-3'),
                         ('✓', 'v_gleich'))
        self.assertEqual(STAND.vergleich('4.18.26080.3-3', '4.18.26080.3-1'),
                         ('⯈', 'v_neuer'))

    def test_links_neuer_in_der_produktversion(self):
        self.assertEqual(STAND.vergleich('4.19.1.0-1', '4.18.26080.3-9'),
                         ('⯈', 'v_neuer'))

    def test_hochgeladen_aber_nicht_gebaut(self):
        """Der Haken steht erst, wenn der hochgeladene Stand auch gebaut ist."""
        self.assertEqual(STAND.vergleich_lokal_server('8.9.8-4', '8.9.8-4', '8.9.8-3'),
                         ('\u26ed', 'v_bauen'))
        self.assertEqual(STAND.vergleich_lokal_server('8.9.8-4', '8.9.8-4', ''),
                         ('\u26ed', 'v_bauen'))
        self.assertEqual(STAND.vergleich_lokal_server('8.9.8-4', '8.9.8-4', '8.9.8-4'),
                         ('✓', 'v_gleich'))

    def test_ohne_baustand_wie_bisher(self):
        """Eine alte depot-list.py auf dem Server liefert "gebaut" nicht."""
        self.assertEqual(STAND.vergleich_lokal_server('8.9.8-4', '8.9.8-4', None),
                         ('✓', 'v_gleich'))

    def test_andere_zeichen_bleiben(self):
        self.assertEqual(STAND.vergleich_lokal_server('8.9.8-5', '8.9.8-4', ''),
                         ('⯈', 'v_neuer'))
        self.assertEqual(STAND.vergleich_lokal_server('8.9.8-4', '-', ''), STAND.V_FEHLT)

    def test_links_aelter(self):
        self.assertEqual(STAND.vergleich('8.9.8-1', '8.9.8-2'), ('⯇', 'v_aelter'))
        self.assertEqual(STAND.vergleich('8.9.7-5', '8.9.8-1'), ('⯇', 'v_aelter'))

    def test_paketversion_wird_als_zahl_verglichen(self):
        self.assertEqual(STAND.vergleich('8.9.8-10', '8.9.8-9'), ('⯈', 'v_neuer'))

    def test_rechts_nicht_vorhanden(self):
        self.assertEqual(STAND.vergleich('8.9.8-1', '-'), ('✗', 'v_fehlt'))

    def test_leer_solange_nichts_abgefragt_ist(self):
        self.assertEqual(STAND.vergleich('8.9.8-1', ''), ('', ''))

    def test_leer_ohne_linken_stand(self):
        self.assertEqual(STAND.vergleich('-', '8.9.8-1'), ('', ''))
        self.assertEqual(STAND.vergleich('-', '-'), ('', ''))

    def test_unlesbare_version(self):
        self.assertEqual(STAND.vergleich('8.9.8-1', '?'), ('?', ''))
        self.assertEqual(STAND.vergleich('8.9.8-?', '8.9.8-1'), ('?', ''))

    def test_sortiert_nach_zustand(self):
        for spalte in ('lokal_server', 'server_depot', 'server_dist'):
            schluessel = [STAND.sortier_schluessel(spalte, z)
                          for z in ('✗', '⯇', '⯈', '\u26ed', '?', '✓', '')]

            self.assertEqual(schluessel, sorted(schluessel), spalte)

    def test_zeile_nur_bei_lokalen_problemen(self):
        """Die Versionen zeigen die Zeichen, Zelle fuer Zelle - nicht die Zeile."""
        ok = {'braucht_installer': True, 'installer': '3.0 MB', 'probe': 'aktuell'}
        ohne_datei = {'braucht_installer': True, 'installer': 'fehlt', 'probe': 'fehlt'}
        veraltet = {'braucht_installer': True, 'installer': '1.0 MB', 'probe': 'veraltet'}
        dateipaket = {'braucht_installer': False, 'installer': '-', 'probe': '-'}

        self.assertEqual(STAND.zeilen_markierung(ok), '')
        self.assertEqual(STAND.zeilen_markierung(ohne_datei), 'missing')
        self.assertEqual(STAND.zeilen_markierung(veraltet), 'stale')
        self.assertEqual(STAND.zeilen_markierung(dateipaket), '')


class DistVersionTest(unittest.TestCase):
    """
    "Version dist/": frueher stand dort nur "ja", sobald irgendein Paket des
    Produkts dalag - ob es zum Stand auf dem Server passte, war nicht zu sehen.
    """

    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self.dist = self._ordner.name
        self._praefix = STAND.product_prefix
        STAND.product_prefix = lambda: 'firma_'

    def tearDown(self):
        STAND.product_prefix = self._praefix
        self._ordner.cleanup()

    def lege(self, *namen):
        for name in namen:
            open(os.path.join(self.dist, name), 'wb').close()

    def test_neuestes_paket_zaehlt(self):
        self.lege('firma_foo_1.9.0-3.opsi', 'firma_foo_1.10.0-1.opsi',
                  'firma_foo_1.10.0-1.opsi.md5', 'firma_foo_1.10.0-1.opsi.zsync')
        self.assertEqual(STAND.dist_version('foo', self.dist), '1.10.0-1')

    def test_paketversion_als_zahl(self):
        self.lege('firma_foo_2.0-9.opsi', 'firma_foo_2.0-10.opsi')
        self.assertEqual(STAND.dist_version('foo', self.dist), '2.0-10')

    def test_fremdes_produkt_mit_gleichem_anfang(self):
        self.lege('firma_foo_bar_3.0-1.opsi')
        self.assertEqual(STAND.dist_version('foo', self.dist), '')
        self.assertEqual(STAND.dist_version('foo_bar', self.dist), '3.0-1')

    def test_ohne_verzeichnis(self):
        self.assertEqual(STAND.dist_version('foo', os.path.join(self.dist, 'fehlt')), '')

    def test_verzeichnis_aus_der_konfiguration(self):
        self.assertEqual(STAND.dist_verzeichnis({'local': {'dist_dir': self.dist}}), self.dist)
        self.assertEqual(STAND.dist_verzeichnis({}), os.path.join(STAND.ROOT, 'dist'))

    def test_eigene_zeichenspalte_vor_dist(self):
        """
        Das Zeichen steht in einer eigenen schmalen Spalte, damit es so gross
        ist wie in den anderen - in der dist/-Zelle konnte es nur so gross
        sein wie die Versionsnummer daneben.
        """
        self.assertIn('server_dist', STAND.V_SPALTEN)
        self.assertEqual(STAND.vergleich('8.9.8-2', '-'), STAND.V_FEHLT)

    def test_sortiert_nach_version(self):
        self.assertEqual(STAND.sortier_schluessel('dist', '8.9.8-2'),
                         STAND.sortier_schluessel('version', '8.9.8-2'))


class VersionsSortierungTest(unittest.TestCase):
    def schluessel(self, wert):
        return STAND.sortier_schluessel('version', wert)

    def test_paketversion_entscheidet_bei_gleicher_produktversion(self):
        self.assertLess(self.schluessel('8.9.8-2'), self.schluessel('8.9.8-10'))

    def test_produktversion_geht_vor(self):
        self.assertLess(self.schluessel('8.9.8-10'), self.schluessel('8.10.0-1'))
        self.assertLess(self.schluessel('8.9.8-2'), self.schluessel('8.9.8.1-1'))

    def test_unbekannt_steht_vorn_und_bleibt_vergleichbar(self):
        for wert in ('-', '?', ''):
            self.assertLess(self.schluessel(wert), self.schluessel('1.0-1'))

    def test_alle_versionsspalten_sortieren_gleich(self):
        for spalte in ('server', 'depot'):
            self.assertEqual(STAND.sortier_schluessel(spalte, '8.9.8-2'),
                             self.schluessel('8.9.8-2'), spalte)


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
            text = STAND.projekt_versionsinfo(tmpdir, ausfuehren)

        self.assertEqual(text, 'Mein Paketbau v1.0.0-a1522acd8')

    def test_markiert_lokale_aenderungen(self):
        antworten = iter(['a1522acd8\n', ' M bin/win/opsi_panel.py\n'])

        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, 'framework.toml'), 'w',
                      encoding='utf-8') as handle:
                handle.write('[framework]\nversion = "1.0.0"\n')
            text = STAND.projekt_versionsinfo(
                tmpdir, lambda _befehl, **_kwargs: self.Ergebnis(next(antworten)))

        self.assertIn('v1.0.0-a1522acd8', text)
        self.assertIn('lokale Aenderungen', text)

    def test_faellt_ohne_einstellung_auf_den_bisherigen_namen_zurueck(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, 'framework.toml'), 'w',
                      encoding='utf-8') as handle:
                handle.write('[framework]\nversion = "1.0.0"\n')

            self.assertEqual(STAND.projekt_name(tmpdir), 'opsi-Paketbau')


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
        command = ABLAUF.server_cleanup_command('7zip', '/home/adminuser/opsi-framework')

        self.assertIn('/home/adminuser/opsi-framework/build/7zip', command)
        self.assertIn('/home/adminuser/opsi-framework/dist/intern_7zip_', command)
        self.assertNotIn('products/7zip', command)
        self.assertNotIn('rm -rf -- "/home/adminuser/opsi-framework/products/7zip"', command)


class RunnerAblaufTest(unittest.TestCase):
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

        def __init__(self, protokoll, lies):
            self.protokoll = protokoll
            self.lies = lies

        def sync_up(self, log=print, products=None):
            # Festhalten, welche Paketversion beim Hochladen in der Datei steht.
            self.protokoll.append(('sync', tuple(products or ()), self.lies()))

        fehlschlag = ()
        ohne_ergebniszeile = False
        optionen = None

        def ssh(self, befehl, **kwargs):
            self.protokoll.append(('ssh', befehl))
            self.optionen = kwargs
            if 'opsi-build.sh' not in befehl:
                return 0, ''
            if self.ohne_ergebniszeile:
                return 127, 'bash: bin/build/opsi-build.sh: No such file or directory'
            produkte, ueberspringen = [], False
            for wort in shlex.split(befehl.split('opsi-build.sh', 1)[1]):
                if ueberspringen:
                    ueberspringen = False
                elif wort in ('--properties', '--depot'):
                    ueberspringen = True
                elif not wort.startswith('-'):
                    produkte.append(wort)
            gut = [p for p in produkte if p not in self.fehlschlag]
            schlecht = [p for p in produkte if p in self.fehlschlag]
            return 0, ('Fertig\nOFW-ERGEBNIS erfolgreich=' + ','.join(gut)
                       + ' fehlgeschlagen=' + ','.join(schlecht))

    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self._alte_wurzel = STAND.ROOT
        STAND.ROOT = self._ordner.name
        for pid in ('a', 'b'):
            os.makedirs(os.path.join(STAND.ROOT, 'products', pid))
            with open(self.pfad(pid), 'w', encoding='utf-8') as handle:
                handle.write(self.TOML.format(pid))
        self.protokoll = []

    def tearDown(self):
        STAND.ROOT = self._alte_wurzel
        self._ordner.cleanup()

    def pfad(self, pid):
        return os.path.join(STAND.ROOT, 'products', pid, 'product.toml')

    def paketversion(self, pid):
        import tomllib
        with open(self.pfad(pid), 'rb') as handle:
            return tomllib.load(handle)['package']['version']

    def runner(self, bump):
        runner = ABLAUF.Runner(log=lambda _zeile: None, bump=bump)
        runner._server = self.Server(self.protokoll, lambda: self.paketversion('a'))
        runner.step_fetch = lambda pid: self.protokoll.append(('fetch', pid))
        runner.step_probe = lambda pid: self.protokoll.append(('probe', pid))
        runner.step_abholen = lambda produkte: (
            self.protokoll.append(('retrieve', tuple(produkte))), list(produkte))[1]
        return runner

    def test_bearbeiten_laeuft_lokal_ohne_server(self):
        """'Paket bearbeiten' oeffnet nur das Fenster - kein Hochladen, kein Bauen."""
        runner = self.runner(bump=True)
        runner.step_edit = lambda pid: self.protokoll.append(('edit', pid))

        ok, failed = runner.run(['a'], ['edit'])

        self.assertEqual(self.protokoll, [('edit', 'a')])
        self.assertEqual((ok, failed), (['a'], []))

    def test_neue_produktversion_wird_beim_hochladen_nicht_erhoeht(self):
        """140.17.0.0 nach 140.16.0.0-6: die 1 bleibt, auch mit gesetztem Haken."""
        runner = self.runner(bump=True)
        runner.step_probe = lambda pid: pid == 'a' and runner._neu_begonnen.add(pid)

        runner.run(['a', 'b'], ['probe', 'sync'])

        (sync,) = [e for e in self.protokoll if e[0] == 'sync']
        self.assertEqual(sync[2], 4)
        self.assertEqual(self.paketversion('b'), 5)

    def test_bauen_und_einspielen_in_einer_verbindung(self):
        """Frueher je Produkt eine fuers Bauen und eine fuers Einspielen."""
        runner = self.runner(bump=False)

        ok, failed = runner.run(['a', 'b'], ['sync', 'build', 'publish', 'retrieve'])

        server = [e[1] for e in self.protokoll if e[0] == 'ssh']
        self.assertEqual(len(server), 1)
        self.assertIn('--publish', server[0])
        self.assertTrue(runner._server.optionen['tty'])
        self.assertEqual([e for e in self.protokoll if e[0] == 'retrieve'],
                         [('retrieve', ('a', 'b'))])
        self.assertEqual((ok, failed), (['a', 'b'], []))

    def test_fehlgeschlagenes_produkt_wird_nicht_abgeholt(self):
        runner = self.runner(bump=False)
        runner._server.fehlschlag = ('a',)

        ok, failed = runner.run(['a', 'b'], ['build', 'retrieve'])

        self.assertEqual([e for e in self.protokoll if e[0] == 'retrieve'],
                         [('retrieve', ('b',))])
        self.assertEqual((ok, failed), (['b'], ['a']))

    def test_ohne_ergebniszeile_gilt_nichts_als_gebaut(self):
        """Etwa, wenn auf dem Server noch die alte Fassung des Skripts liegt."""
        runner = self.runner(bump=False)
        runner._server.ohne_ergebniszeile = True

        ok, failed = runner.run(['a', 'b'], ['build', 'retrieve'])

        self.assertNotIn('retrieve', self.arten())
        self.assertEqual((ok, failed), ([], ['a', 'b']))

    def test_bei_fehler_ganz_abbrechen(self):
        runner = self.runner(bump=False)
        runner.stop_on_error = True
        runner._server.fehlschlag = ('a',)

        ok, failed = runner.run(['a', 'b'], ['build', 'retrieve'])

        self.assertIn('--stop-on-error', [e[1] for e in self.protokoll if e[0] == 'ssh'][0])
        self.assertNotIn('retrieve', self.arten())
        self.assertEqual((ok, failed), ([], ['a', 'b']))

    def arten(self):
        return [eintrag[0] for eintrag in self.protokoll]

    def test_erst_lokal_dann_hochladen_dann_server(self):
        self.runner(bump=False).run(['a', 'b'], list(ABLAUF.DEFAULT_STEPS))
        arten = self.arten()

        hochladen = arten.index('sync')
        self.assertEqual(arten.count('sync'), 1)
        self.assertTrue(all(i < hochladen for i, art in enumerate(arten)
                            if art in ('fetch', 'probe')), arten)
        self.assertTrue(all(i > hochladen for i, art in enumerate(arten)
                            if art in ('ssh', 'retrieve')), arten)

    def test_paketversion_steht_beim_hochladen_schon_in_der_datei(self):
        ok, failed = self.runner(bump=True).run(['a', 'b'], list(ABLAUF.DEFAULT_STEPS))

        sync = [e for e in self.protokoll if e[0] == 'sync'][0]
        self.assertEqual(sync[2], 5)
        self.assertEqual((self.paketversion('a'), self.paketversion('b')), (5, 5))
        self.assertEqual((sorted(ok), failed), (['a', 'b'], []))

    def test_der_server_erhoeht_nicht_noch_einmal(self):
        self.runner(bump=True).run(['a'], list(ABLAUF.DEFAULT_STEPS))

        bauen = [e[1] for e in self.protokoll if e[0] == 'ssh']
        self.assertTrue(bauen)
        self.assertTrue(all('--bump' not in befehl for befehl in bauen), bauen)

    def test_nur_hochladen_mit_haken_erhoeht(self):
        """
        Der Fall, an dem die erste Fassung scheiterte: Produkte waehlen,
        Haken setzen, 'Hochladen' - die Paketversion blieb stehen, weil nur
        erhoeht wurde, wenn im selben Lauf auch gebaut wurde.
        """
        self.runner(bump=True).run(['a', 'b'], ['sync'])

        self.assertEqual((self.paketversion('a'), self.paketversion('b')), (5, 5))
        self.assertEqual(self.arten(), ['sync'])
        self.assertEqual(self.protokoll[0][2], 5)

    def test_nur_bauen_erhoeht_nicht(self):
        """
        Wer erst hochlaedt und dann mit stehendem Haken baut, soll nicht
        zwei Nummern auf einmal bekommen.
        """
        self.runner(bump=True).run(['a'], ['build'])

        self.assertEqual(self.arten(), ['ssh'])
        self.assertEqual(self.paketversion('a'), 4)

    def test_hochladen_und_danach_bauen_erhoeht_einmal(self):
        self.runner(bump=True).run(['a'], ['sync'])
        self.runner(bump=True).run(['a'], ['build'])

        self.assertEqual(self.paketversion('a'), 5)

    def test_ohne_haken_bleibt_die_paketversion(self):
        self.runner(bump=False).run(['a'], ['sync', 'build'])

        self.assertEqual(self.paketversion('a'), 4)

    def test_ohne_hochladen_wird_nicht_erhoeht(self):
        self.runner(bump=True).run(['a'], ['probe'])

        self.assertEqual(self.paketversion('a'), 4)

    def test_verworfenes_produkt_wird_weder_erhoeht_noch_gebaut(self):
        runner = self.runner(bump=True)

        def probe(pid):
            if pid == 'a':
                raise ABLAUF.Uebersprungen()
        runner.step_probe = probe

        ok, failed = runner.run(['a', 'b'], list(ABLAUF.DEFAULT_STEPS))

        self.assertEqual((self.paketversion('a'), self.paketversion('b')), (4, 5))
        self.assertEqual((ok, failed), (['b'], ['a']))
        sync = [e for e in self.protokoll if e[0] == 'sync'][0]
        self.assertEqual(sync[1], ('b',))
        self.assertFalse([e for e in self.protokoll
                          if e[0] == 'ssh' and "opsi-build.sh a" in e[1]])

    def laden_liefert(self, runner, ergebnis):
        def fetch(pid):
            self.protokoll.append(('fetch', pid))
            if isinstance(ergebnis, Exception):
                raise ergebnis
            return ergebnis
        runner.step_fetch = fetch
        return runner

    def test_nach_dem_laden_wird_analysiert(self):
        runner = self.laden_liefert(self.runner(bump=False), 'products/a/files/x.msi')

        ok, failed = runner.run(['a'], ['fetch'])

        self.assertEqual(self.protokoll, [('fetch', 'a'), ('probe', 'a')])
        self.assertEqual((ok, failed), (['a'], []))

    def test_ohne_geladene_datei_wird_nicht_analysiert(self):
        """Ohne [source] url liefert "Von URL laden" nichts."""
        runner = self.laden_liefert(self.runner(bump=False), None)

        runner.run(['a'], ['fetch'])

        self.assertEqual(self.protokoll, [('fetch', 'a')])

    def test_fehlgeschlagenes_laden_wird_nicht_analysiert(self):
        runner = self.laden_liefert(self.runner(bump=False), RuntimeError('404'))

        ok, failed = runner.run(['a'], ['fetch'])

        self.assertEqual(self.protokoll, [('fetch', 'a')])
        self.assertEqual((ok, failed), ([], ['a']))

    def test_mit_analysieren_in_den_schritten_nur_einmal(self):
        runner = self.laden_liefert(self.runner(bump=False), 'products/a/files/x.msi')

        runner.run(['a'], ['fetch', 'probe'])

        self.assertEqual(self.protokoll, [('fetch', 'a'), ('probe', 'a')])

    def test_kommentar_und_zeile_bleiben_erhalten(self):
        STAND.erhoehe_paketversion('a', log=lambda _z: None)

        with open(self.pfad('a'), encoding='utf-8') as handle:
            text = handle.read()
        self.assertIn('version = 5', text)
        self.assertIn('# Paketversion', text)

    def test_ohne_paketversion_bleibt_die_datei_unangetastet(self):
        with open(self.pfad('a'), 'w', encoding='utf-8') as handle:
            handle.write('[product]\nid = "a"\n')

        self.assertIsNone(STAND.erhoehe_paketversion('a', log=lambda _z: None))
        with open(self.pfad('a'), encoding='utf-8') as handle:
            self.assertEqual(handle.read(), '[product]\nid = "a"\n')


class PaketversionNeuTest(unittest.TestCase):
    """Neue Produktversion - die Paketversion beginnt wieder bei 1."""

    TOML = ('[product]\nid = "a"\n\n[package]\nversion = 6   # Paketversion\n\n'
            '[source]\ninstaller = "files/setup.exe"\ntype = "nsis"\n{0}')

    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self._alte = (STAND.ROOT, STAND.review_mod.ROOT)
        STAND.ROOT = STAND.review_mod.ROOT = self._ordner.name
        os.makedirs(os.path.join(self._ordner.name, 'products', 'a'))
        self.protokoll = []
        self.runner = ABLAUF.Runner(log=self.protokoll.append)

    def tearDown(self):
        STAND.ROOT, STAND.review_mod.ROOT = self._alte
        self._ordner.cleanup()

    def schreibe(self, version_zeile=''):
        with open(os.path.join(self._ordner.name, 'products', 'a', 'product.toml'),
                  'w', encoding='utf-8') as handle:
            handle.write(self.TOML.format(version_zeile))

    def lies(self):
        import tomllib
        with open(os.path.join(self._ordner.name, 'products', 'a', 'product.toml'),
                  'rb') as handle:
            return tomllib.load(handle)['package']['version']

    def test_neue_datei(self):
        self.schreibe()
        self.runner.paketversion_neu_beginnen('a', '140.16.0.0', {'version': '140.17.0.0'})
        self.assertEqual(self.lies(), 1)
        self.assertIn('a', self.runner._neu_begonnen)
        self.assertTrue(any('6 -> 1' in z for z in self.protokoll), self.protokoll)

    def test_gleiche_version_bleibt(self):
        self.schreibe()
        self.runner.paketversion_neu_beginnen('a', '140.16.0.0', {'version': '140.16.0.0'})
        self.assertEqual(self.lies(), 6)
        self.assertNotIn('a', self.runner._neu_begonnen)

    def test_build_metadaten_sind_keine_neue_version(self):
        self.schreibe()
        self.runner.paketversion_neu_beginnen('a', '1.3.315', {'version': '1.3.315+420b08b2a9'})
        self.assertEqual(self.lies(), 6)

    def test_source_version_gewinnt(self):
        self.schreibe('version = "2.0"\n')
        self.runner.paketversion_neu_beginnen('a', '1.0', {'version': '1.0'})
        self.assertEqual(self.lies(), 1)

    def test_ausdruecklich_eingetragen_bleibt(self):
        self.schreibe()
        self.runner.paketversion_neu_beginnen('a', '1.0', {'version': '2.0'},
                                              ausdruecklich=True)
        self.assertEqual(self.lies(), 6)
        self.assertIn('a', self.runner._neu_begonnen)

    def test_ohne_bisherige_version_nichts(self):
        self.schreibe()
        self.runner.paketversion_neu_beginnen('a', '', {'version': '2.0'})
        self.assertEqual(self.lies(), 6)


class ServerabgleichTest(unittest.TestCase):
    """
    Nach Hochladen, Bauen und Einspielen gleicht das Panel die Liste von
    selbst mit dem Server ab - sonst zeigte sie nach dem Einspielen weiter
    den alten Depot-Stand.
    """

    def test_nach_schritten_mit_serverwirkung(self):
        for steps in (['sync'], ['build'], ['publish'], list(ABLAUF.DEFAULT_STEPS),
                      list(ABLAUF.DEFAULT_STEPS) + ['publish']):
            self.assertTrue(ABLAUF.serverabgleich_noetig(steps, ['a']), steps)

    def test_nicht_nach_rein_lokalen_schritten(self):
        for steps in (['fetch'], ['probe'], ['fetch', 'probe'], ['retrieve']):
            self.assertFalse(ABLAUF.serverabgleich_noetig(steps, ['a']), steps)

    def test_nicht_ohne_erfolgreiches_produkt(self):
        self.assertFalse(ABLAUF.serverabgleich_noetig(['sync', 'build'], []))


class ServerBefehlTest(unittest.TestCase):
    """
    Der eine Aufruf von opsi-build.sh je Serverphase. Jeder uebernommene
    Wert muss ein einziges Shell-Argument bleiben.
    """

    REMOTE = '/srv/opsi repo; touch /tmp/unerwuenscht'
    DEPOT = 'depot01; touch /tmp/unerwuenscht'
    ID = 'x; touch /tmp/unerwuenscht'

    def test_bauen_quotiert_pfad_und_produkt_ids(self):
        befehl = ABLAUF.server_befehl(self.REMOTE, [self.ID, 'b'], True, False)

        self.assertIn('cd ' + shlex.quote(self.REMOTE) + ' &&', befehl)
        self.assertTrue(befehl.endswith('opsi-build.sh ' + shlex.quote(self.ID) + ' b'),
                        befehl)
        self.assertNotIn('publish', befehl)

    def test_bauen_und_einspielen_in_einem_aufruf(self):
        properties = 'keep; touch /tmp/unerwuenscht'
        befehl = ABLAUF.server_befehl(self.REMOTE, ['a', 'b'], True, True,
                                     properties=properties, depot=self.DEPOT)

        self.assertEqual(befehl.count('opsi-build.sh'), 1)
        self.assertIn('--publish', befehl)
        self.assertIn('--properties ' + shlex.quote(properties), befehl)
        self.assertIn('--depot ' + shlex.quote(self.DEPOT), befehl)

    def test_nur_einspielen(self):
        self.assertIn('--only-publish',
                      ABLAUF.server_befehl(self.REMOTE, ['a'], False, True))

    def test_bei_fehler_ganz_abbrechen(self):
        self.assertIn('--stop-on-error',
                      ABLAUF.server_befehl(self.REMOTE, ['a'], True, False,
                                          stop_on_error=True))

    def test_ergebniszeile(self):
        ausgabe = ('Produkt: a\nFertig: 2 erfolgreich\n'
                   'OFW-ERGEBNIS erfolgreich=a,c fehlgeschlagen=b\n')

        self.assertEqual(ABLAUF.lies_ergebnis(ausgabe), (['a', 'c'], ['b']))

    def test_leere_listen(self):
        self.assertEqual(ABLAUF.lies_ergebnis('OFW-ERGEBNIS erfolgreich= fehlgeschlagen=a'),
                         ([], ['a']))

    def test_ohne_ergebniszeile(self):
        self.assertIsNone(ABLAUF.lies_ergebnis('FEHLER: python3 wurde nicht gefunden.'))

    def test_aufraeumen_in_einem_aufruf(self):
        befehl = ABLAUF.aufraeum_befehl(['a', 'b'], '/srv/repo')

        self.assertIn('/srv/repo/build/a', befehl)
        self.assertIn('/srv/repo/build/b', befehl)
        self.assertNotIn('products/', befehl)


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
