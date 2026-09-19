"""
Tests fuer die Typerkennung in bin/win/probe.py.

Anlass war ein stilles Versagen: der Installer von Brother P-touch
Editor 6 enthaelt die Zeichenkette "InstallShield" genau einmal - und
zwar in UTF-16, wie es bei Ressourcen einer Windows-Binaerdatei ueblich
ist. Die Suche kannte nur ASCII und fand deshalb nichts, obwohl der
Marker in der Liste stand. Das Ergebnis war kein Fehler, sondern ein
leeres Feld: "Typ konnte nicht erkannt werden".
"""

import importlib.util
import os
import shutil
import tempfile
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win',
                           'probe.py')
SPEC = importlib.util.spec_from_file_location('probe', MODULE_PATH)
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)


def _datei(tmpdir, inhalt, name='setup.exe'):
    pfad = os.path.join(tmpdir, name)
    with open(pfad, 'wb') as handle:
        handle.write(inhalt)
    return pfad


def _utf16(text):
    return text.encode('utf-16-le')


class KodierungTest(unittest.TestCase):
    def test_ascii_marker_wird_gefunden(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = _datei(tmpdir, b'\x00' * 4096 + b'Inno Setup' + b'\x00' * 4096)

            self.assertEqual(PROBE.detect_type(pfad), 'inno')

    def test_utf16_marker_wird_gefunden(self):
        """Der Fall, an dem es scheiterte."""
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = _datei(tmpdir,
                          b'\x00' * 4096 + _utf16('InstallShield') + b'\xff' * 4096)

            self.assertEqual(PROBE.detect_type(pfad), 'installshield')

    def test_utf16_fuer_jeden_marker_der_liste(self):
        for marker, erwartet in PROBE.MARKERS:
            with tempfile.TemporaryDirectory() as tmpdir:
                pfad = _datei(tmpdir,
                              b'x' * 100 + _utf16(marker.decode('latin1')))
                erkannt = PROBE.detect_type(pfad)

            # Bei mehreren Kandidaten gewinnt der spezifischere Typ; hier
            # steht immer nur einer in der Datei.
            self.assertEqual(erkannt, erwartet, marker.decode())

    def test_ohne_marker_bleibt_es_leer(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = _datei(tmpdir, b'nichts Verwertbares' * 1000)

            self.assertEqual(PROBE.detect_type(pfad), '')


class DellFirmwareTest(unittest.TestCase):
    """
    Dell liefert BIOS-Updates in zwei Familien aus: das aeltere "Dell
    Update Package" und die neuere "Dell Firmware Update"-EXE
    (InternalName DFU.exe). Schalter und Exitcodes sind dieselben, also
    fuehren beide auf denselben Typ.
    """

    def test_beide_familien_ergeben_delldup(self):
        for marker in (b'Dell Update Package', b'Dell Firmware Update'):
            with tempfile.TemporaryDirectory() as tmpdir:
                pfad = _datei(tmpdir, b'MZ' + b'\x00' * 2048 + marker)

                self.assertEqual(PROBE.detect_type(pfad), 'delldup', marker.decode())

    def test_utf16_wie_in_der_echten_datei(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = _datei(tmpdir, b'MZ' + b'\x00' * 2048
                          + _utf16('Dell Firmware Update'))

            self.assertEqual(PROBE.detect_type(pfad), 'delldup')


class BlockgrenzeTest(unittest.TestCase):
    """
    Gelesen wird in Bloecken zu 1 MB. Ein Marker, der genau auf der
    Grenze liegt, waere ohne Ueberlappung in zwei Haelften zerschnitten
    und in keiner davon zu finden. Das faellt nur bei ganz bestimmten
    Dateigroessen auf - also so gut wie nie, und dann unerklaerlich.
    """

    BLOCK = 1 << 20

    def _mit_marker_an_grenze(self, tmpdir, marker_bytes, versatz):
        # Der Marker beginnt "versatz" Byte VOR der Blockgrenze und ragt
        # damit in den naechsten Block hinein.
        vorne = b'\x00' * (self.BLOCK - versatz)
        return _datei(tmpdir, vorne + marker_bytes + b'\x00' * 4096)

    def test_ascii_marker_ueber_der_grenze(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = self._mit_marker_an_grenze(tmpdir, b'Inno Setup', 5)

            self.assertEqual(PROBE.detect_type(pfad), 'inno')

    def test_utf16_marker_ueber_der_grenze(self):
        """
        Die UTF-16-Formen sind doppelt so lang - genau deshalb wird die
        Ueberlappung aus der laengsten Variante abgeleitet und nicht fest
        gesetzt.
        """
        marker = _utf16('Nullsoft Install System')
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = self._mit_marker_an_grenze(tmpdir, marker, len(marker) // 2)

            self.assertEqual(PROBE.detect_type(pfad), 'nsis')

    def test_ueberlappung_deckt_die_laengste_variante(self):
        laengste = max(len(m) for m, _ in PROBE.MARKER_VARIANTEN)

        self.assertGreaterEqual(PROBE.MARKER_UEBERLAPPUNG, laengste - 1)


class EndungTest(unittest.TestCase):
    def test_msi_wird_an_der_endung_erkannt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = _datei(tmpdir, b'egal', 'x.msi')

            self.assertEqual(PROBE.detect_type(pfad), 'msi')

    def test_msu_wird_nicht_durchsucht(self):
        """
        Ein Windows-Update kann mehrere Gigabyte gross sein. Die Endung
        ist eindeutig, der Inhalt braucht nicht gelesen zu werden.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = _datei(tmpdir, _utf16('Inno Setup'), 'x.msu')

            self.assertEqual(PROBE.detect_type(pfad), 'msu')


class VorrangTest(unittest.TestCase):
    def test_installshield_schlaegt_nsis(self):
        """
        InstallShield-Pakete enthalten haeufig NSIS-Fragmente. Der
        spezifischere Treffer gewinnt - unabhaengig von der Kodierung.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = _datei(tmpdir,
                          b'NullsoftInst' + b'\x00' * 100
                          + _utf16('InstallShield'))

            self.assertEqual(PROBE.detect_type(pfad), 'installshield')



class PackageForTheWebTest(unittest.TestCase):
    """
    Ein PackageForTheWeb-Paket umschliesst eine InstallShield-
    Installation und enthaelt deshalb IMMER beide Zeichenketten. Die
    Huelle muss gewinnen: sie kennt /v nicht, ihre Schalter fuer das
    innere setup.exe stehen hinter /a. Mit dem Aufruf von
    "installshield" liefe der Entpacker still und danach ginge das
    Installationsfenster auf.
    """

    def test_huelle_schlaegt_inhalt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = _datei(tmpdir,
                          _utf16('InstallShield') + b'\x00' * 512
                          + _utf16('PackageForTheWeb'))

            self.assertEqual(PROBE.detect_type(pfad), 'installshield-pftw')

    def test_reihenfolge_in_der_datei_ist_egal(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = _datei(tmpdir,
                          _utf16('PackageForTheWeb') + b'\x00' * 512
                          + _utf16('InstallShield'))

            self.assertEqual(PROBE.detect_type(pfad), 'installshield-pftw')

    def test_ohne_huelle_bleibt_es_installshield(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = _datei(tmpdir, _utf16('InstallShield'))

            self.assertEqual(PROBE.detect_type(pfad), 'installshield')



class BuildMetadatenTest(unittest.TestCase):
    """
    "1.3.315+420b08b2a9": der Teil nach dem "+" sind nach Semantic
    Versioning Build-Metadaten. Beim Bauen wurde daraus ".420b08b2a9", und
    das Depot sah neuer aus als der lokale Stand.
    """

    def test_anhang_faellt_weg_mit_hinweis(self):
        version, hinweis = PROBE.bereinige_version('1.3.315+420b08b2a9')
        self.assertEqual(version, '1.3.315')
        self.assertIn('Build-Metadaten', hinweis)

    def test_vorabversion_bleibt(self):
        self.assertEqual(PROBE.bereinige_version('1.2.3-beta+exp.sha.5114f85')[0],
                         '1.2.3-beta')

    def test_ohne_anhang_unveraendert(self):
        self.assertEqual(PROBE.bereinige_version('140.14.0'), ('140.14.0', ''))



class VersionImNamenTest(unittest.TestCase):
    """
    Die Version aus dem Namen, unter dem der Hersteller die Datei
    ausliefert. Im Repository heisst sie ueber alle Versionen gleich -
    gibt die Datei selbst nichts her, ist der Herstellername das Einzige,
    was noch da ist.

    Geprueft wird an echten Namen, und zwar in beide Richtungen: was eine
    Version ist, und was keine ist. Das Zweite ist das Wichtigere. Ein
    falsch geratener Wert waere schlimmer als gar keiner - er wuerde als
    Paketversion vorgeschlagen, und mit einer falschen Paketversion kaeme
    kein spaeteres Update mehr auf den Clients an.
    """

    ECHTE_NAMEN = (
        ('FileZilla_3.71.1_win64-setup.exe', '3.71.1'),
        ('Git-2.55.0.5-64-bit.exe', '2.55.0.5'),
        ('Greenshot-INSTALLER-1.3.315-RELEASE.exe', '1.3.315'),
        ('KeePassXC-2.7.12-Win64.msi', '2.7.12'),
        ('npp.8.9.8.Installer.x64.msi', '8.9.8'),
        ('putty-64bit-0.85-installer.msi', '0.85'),
        ('python-3.14.7-amd64.exe', '3.14.7'),
        ('TortoiseGit-2.19.1.0-64bit.msi', '2.19.1.0'),
        ('zabbix_agent2-7.4.14-windows-amd64-openssl.msi', '7.4.14'),
        ('LibreOffice_26.8.0.3_Win_x86-64.msi', '26.8.0.3'),
        ('OpenJDK21U-jre_x64_windows_hotspot_21.0.12.1_1.msi', '21.0.12.1'),
        ('Firefox Setup 156.0.msi', '156.0'),
        ('VSCodeSetup-x64-1.138.0.exe', '1.138.0'),
    )

    KEINE_VERSION = (
        # Die Version steckt drin, aber ohne Punkt: 26.03 als "2603".
        # Raten verbietet sich - 2603 waere eine falsche Paketversion.
        '7z2603-x64.msi',
        # Eine Architekturangabe ist keine Version.
        'vc_redist.x64.exe',
        'googlechromestandaloneenterprise64.msi',
        # Gar nichts drin.
        'usb_network_gate.exe',
        # Der gefaehrlichste Fall: "windows11.0" ist das Betriebssystem,
        # nicht das Update. Ein Windows-Update hat ueberhaupt keine
        # Version - dort wird das Erscheinungsdatum eingetragen.
        'windows11.0-kb5121003-x64.msu',
        # Prozentkodiert, wie er aus einer Zieladresse kaeme: vor der
        # 156.0 stuende die 20 aus dem %20. ofwhttp.gelieferter_name()
        # loest das auf, bevor der Name hier ankommt - haelt sich jemand
        # nicht daran, faellt die Version lieber durch, als falsch zu
        # raten.
        'Firefox%20Setup%20156.0.msi',
    )

    def test_echte_namen(self):
        for name, erwartet in self.ECHTE_NAMEN:
            with self.subTest(name=name):
                self.assertEqual(PROBE.version_aus_dateiname(name), erwartet)

    def test_was_keine_version_ist(self):
        for name in self.KEINE_VERSION:
            with self.subTest(name=name):
                self.assertEqual(PROBE.version_aus_dateiname(name), '')

    def test_adresse_nimmt_den_dateinamen(self):
        version, quelle = PROBE.version_aus_adresse(
            'https://download.tortoisegit.org/tgit/2.19.0.0/'
            'TortoiseGit-2.19.1.0-64bit.msi')
        # Das Verzeichnis sagt 2.19.0.0, die Datei 2.19.1.0. Die Datei
        # zaehlt - das Verzeichnis ist nur der Ablageort beim Hersteller.
        self.assertEqual(version, '2.19.1.0')
        self.assertIn('TortoiseGit-2.19.1.0-64bit.msi', quelle)

    def test_adresse_faellt_auf_das_verzeichnis_zurueck(self):
        version, quelle = PROBE.version_aus_adresse(
            'https://github.com/ip7z/7zip/releases/download/26.03/7z2603-x64.msi')
        self.assertEqual(version, '26.03')
        self.assertEqual(quelle, 'Pfad /26.03/')

    def test_verzeichnis_muss_ganz_eine_version_sein(self):
        """
        "v2.55.0.windows.5" enthaelt zwar Ziffern mit Punkten, ist aber
        keine Version. Gesucht darin faende man "55.0".
        """
        version, _quelle = PROBE.version_aus_adresse(
            'https://example.invalid/releases/v2.55.0.windows.5/setup')
        self.assertEqual(version, '')

    def test_adresse_ohne_dateinamen(self):
        """Weiterleitungsadressen sagen gar nichts - dann eben nichts."""
        self.assertEqual(
            PROBE.version_aus_adresse(
                'https://download.mozilla.org/?product=firefox-msi-latest-ssl'),
            ('', ''))
        self.assertEqual(PROBE.version_aus_adresse(''), ('', ''))


class QuellnameTest(unittest.TestCase):
    """
    Bei Adressen wie download.mozilla.org/?product=... steht der
    Dateiname nirgends in der Adresse - er kommt erst mit der Antwort des
    Servers. fetch.py haelt ihn deshalb in probe.json fest.

    Der Eintrag ueberlebt jedes weitere probe.py, aber nur solange er zu
    der Datei gehoert, die gerade daliegt.
    """

    def test_quellname_bleibt_bei_gleicher_groesse(self):
        alt = {'quellname': 'Firefox Setup 156.0.msi', 'quellname_groesse': 4096}
        self.assertEqual(PROBE.uebernommener_quellname(alt, 4096),
                         'Firefox Setup 156.0.msi')

    def test_andere_groesse_verwirft_ihn(self):
        """
        Der gefaehrliche Fall: jemand legt eine neue Fassung von Hand ab.
        Der gemerkte Name gehoert dann zur vorigen - und wuerde eine alte
        Versionsnummer vorschlagen, die glaubwuerdig aussieht.
        """
        alt = {'quellname': 'Firefox Setup 156.0.msi', 'quellname_groesse': 4096}
        self.assertEqual(PROBE.uebernommener_quellname(alt, 5000), '')

    def test_ohne_eintrag(self):
        self.assertEqual(PROBE.uebernommener_quellname({}, 4096), '')
        self.assertEqual(
            PROBE.uebernommener_quellname({'quellname_groesse': 4096}, 4096), '')

    def test_quellname_geht_der_adresse_vor(self):
        """
        Die Adresse sagt nur, wo die Datei herkommen SOLL. Der Quellname
        gehoert zu der Datei, die wirklich geladen wurde.
        """
        version, quelle = PROBE.versionsvorschlag(
            'VSCodeSetup-x64-1.138.0.exe',
            'https://code.visualstudio.com/sha/download?build=stable&os=win32-x64')
        self.assertEqual(version, '1.138.0')
        self.assertEqual(quelle, 'Dateiname VSCodeSetup-x64-1.138.0.exe')

    def test_quellname_ohne_version_faellt_auf_die_adresse_zurueck(self):
        version, quelle = PROBE.versionsvorschlag(
            '7z2603-x64.msi',
            'https://github.com/ip7z/7zip/releases/download/26.03/7z2603-x64.msi')
        self.assertEqual(version, '26.03')
        self.assertEqual(quelle, 'Pfad /26.03/')

    def test_gar_nichts(self):
        self.assertEqual(PROBE.versionsvorschlag('', ''), ('', ''))


class QuellnameSchreibenTest(unittest.TestCase):
    """merke_quellname() legt probe.json an oder ergaenzt sie."""

    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.ordner, True)
        self.alte_wurzel = PROBE.ROOT
        PROBE.ROOT = self.ordner
        self.addCleanup(setattr, PROBE, 'ROOT', self.alte_wurzel)
        os.makedirs(os.path.join(self.ordner, 'products', 'pruef'))

    def test_legt_die_datei_an(self):
        PROBE.merke_quellname('pruef', 'Firefox Setup 156.0.msi', 4096)

        self.assertEqual(PROBE.lies_probe('pruef'),
                         {'quellname': 'Firefox Setup 156.0.msi',
                          'quellname_groesse': 4096})

    def test_ergaenzt_eine_vorhandene(self):
        PROBE.schreibe_probe('pruef', {'version': '155.0', 'size': 4000})
        PROBE.merke_quellname('pruef', 'Firefox Setup 156.0.msi', 4096)

        daten = PROBE.lies_probe('pruef')
        self.assertEqual(daten['version'], '155.0')
        self.assertEqual(daten['quellname'], 'Firefox Setup 156.0.msi')

    def test_ohne_namen_passiert_nichts(self):
        """Nennt der Server keinen Namen, bleibt das Feld weg."""
        PROBE.merke_quellname('pruef', '', 4096)

        self.assertEqual(PROBE.lies_probe('pruef'), {})



class MsiHuelleTest(unittest.TestCase):
    """
    Eine MSI, die selbst keine Dateien installiert, sondern einen
    eingebetteten Installer startet (Firefox, Chrome, Edge). Den Eintrag in
    der Programmliste schreibt dort der innere Installer.
    """

    def setUp(self):
        self._alt = PROBE.msi_query
        self.tabellen = {}

        def abfrage(_pfad, sql, _felder):
            for tabelle, zeilen in self.tabellen.items():
                if "FROM `" + tabelle + "`" in sql:
                    if zeilen is None:
                        raise PROBE.ProbeError("Tabelle fehlt")
                    return zeilen
            return []
        PROBE.msi_query = abfrage

    def tearDown(self):
        PROBE.msi_query = self._alt

    def test_ohne_dateien_mit_exe_aktion(self):
        self.tabellen = {"File": [], "CustomAction": [("RunInstall", "3074")]}
        self.assertTrue(PROBE.msi_ist_huelle("x.msi"))

    def test_gewoehnliche_msi_mit_hilfs_exe(self):
        self.tabellen = {"File": [("a.dll",)], "CustomAction": [("ShowLog", "226")]}
        self.assertFalse(PROBE.msi_ist_huelle("x.msi"))

    def test_ohne_dateien_ohne_exe(self):
        self.tabellen = {"File": [], "CustomAction": [("SetProp", "51")]}
        self.assertFalse(PROBE.msi_ist_huelle("x.msi"))

    def test_ohne_file_tabelle(self):
        self.tabellen = {"File": None, "CustomAction": [("Run", "18")]}
        self.assertTrue(PROBE.msi_ist_huelle("x.msi"))


if __name__ == '__main__':
    unittest.main()
