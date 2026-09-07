"""
Tests fuer bin/build/generate.py - den Uebersetzer von product.toml
nach build/<id>/.

Der Selbsttest in generate.py prueft bereits, dass jeder Typ eine
Kommandozeile ohne opsi-script-Variablen erzeugt. Hier stehen die
Faelle, die er nicht abdeckt: der neue Typ selfextract und der
Versionsbefehl, dessen Inhalt aus product.toml kommt und deshalb alles
enthalten kann.
"""

import importlib.util
import os
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'build',
                           'generate.py')
SPEC = importlib.util.spec_from_file_location('generate', MODULE_PATH)
GEN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GEN)


class SelfextractTest(unittest.TestCase):
    """
    Eine EXE, die von sich aus still laeuft. Der ganze Sinn des Typs ist,
    dass [install] command entfaellt - genau der Eintrag, dessen Fehlen
    den Bau frueher abbrechen liess.
    """

    def test_ruft_schlicht_die_datei_auf(self):
        befehl = GEN.render_install_command(
            'selfextract', 'mpam-fe.exe', 'intern_defender', {})

        self.assertEqual(
            befehl, '"%ScriptPath%\\files\\mpam-fe.exe"')

    def test_braucht_kein_command(self):
        """Bei generic waere derselbe Aufruf ohne command ein Abbruch."""
        with self.assertRaises(GEN.BuildError):
            GEN.render_install_command('generic', 'mpam-fe.exe', 'x', {})
        # selfextract dagegen nicht:
        GEN.render_install_command('selfextract', 'mpam-fe.exe', 'x', {})

    def test_zusatzargumente_bleiben_moeglich(self):
        spec = GEN.INSTALLER_TYPES['selfextract']

        self.assertIn('extra', spec['runtime_args'])

    def test_erbt_die_ueblichen_reboot_codes(self):
        spec = GEN.INSTALLER_TYPES['selfextract']

        self.assertEqual(spec['reboot_codes'], (3010, 1641))
        self.assertEqual(spec['detect_mode'], '')
        self.assertFalse(spec['version_required'])


class VersionCommandTest(unittest.TestCase):
    """
    detect.versionCommand landet als $DetectVersionCommand$ in
    product.opsiinc. opsi-script ersetzt Variablen in EINEM Durchgang -
    stuende im Befehl etwas der Form $Name$, waere das Ergebnis still
    falsch. Deshalb der Abbruch beim Bauen.
    """

    MUSTER = GEN.re.compile(r"\$\w+\$")

    def test_powershell_ohne_abschliessendes_dollar_ist_erlaubt(self):
        for befehl in (
            "(Get-MpComputerStatus).AMProductVersion",
            "(Get-ItemProperty 'HKLM:\\SOFTWARE\\X').Version",
            "Get-Item x | ForEach-Object { $_.VersionInfo.FileVersion }",
            '$k = Get-Item x; "$($k.Length)"',
        ):
            self.assertIsNone(self.MUSTER.search(befehl), befehl)

    def test_opsi_script_variable_wird_erkannt(self):
        for befehl in ("echo $ProductId$",
                       "(Get-Item $InstallerPath$).VersionInfo"):
            self.assertIsNotNone(self.MUSTER.search(befehl), befehl)


class TypentabelleTest(unittest.TestCase):
    def test_jeder_typ_hat_die_vorgabeschluessel(self):
        """
        Ein neuer Eintrag ohne Vorgaben wuerde beim Rendern mit einem
        KeyError abbrechen - und zwar erst beim Bauen eines Produkts,
        nicht beim Selbsttest.
        """
        for name, spec in GEN.INSTALLER_TYPES.items():
            for schluessel in ('needs_installer', 'reboot_codes', 'skip_codes',
                               'copy_source_dir', 'detect_mode', 'reboot_style',
                               'version_required'):
                self.assertIn(schluessel, spec, name + ': ' + schluessel)

    def test_nur_msu_erkennt_ueber_die_buildnummer(self):
        mit_osbuild = [n for n, s in GEN.INSTALLER_TYPES.items()
                       if s['detect_mode'] == 'osbuild']

        self.assertEqual(mit_osbuild, ['msu'])

    def test_nur_msu_startet_sofort_neu(self):
        sofort = [n for n, s in GEN.INSTALLER_TYPES.items()
                  if s['reboot_style'] == 'immediate']

        self.assertEqual(sofort, ['msu'])



class PackageForTheWebTest(unittest.TestCase):
    """
    Der Unterschied zu "installshield" ist der ganze Zweck des Typs:
    PackageForTheWeb kennt /v nicht. Sein /s macht nur den Entpacker
    still; Schalter fuer das innere setup.exe muessen hinter /a stehen.
    """

    def test_schalter_stehen_hinter_a(self):
        befehl = GEN.render_install_command(
            'installshield-pftw', 'setup.exe', 'intern_x', {})

        self.assertIn('/s /a /s /v"/qn REBOOT=ReallySuppress"', befehl)

    def test_unterscheidet_sich_von_installshield(self):
        pftw = GEN.render_install_command(
            'installshield-pftw', 'setup.exe', 'intern_x', {})
        schlicht = GEN.render_install_command(
            'installshield', 'setup.exe', 'intern_x', {})

        self.assertNotEqual(pftw, schlicht)
        # Der schlichte Typ reicht nichts durch - genau das war der Fehler.
        self.assertNotIn(' /a ', schlicht)

    def test_kein_dollar_im_aufruf(self):
        """Die Invariante der Typtabelle gilt auch hier."""
        befehl = GEN.render_install_command(
            'installshield-pftw', 'setup.exe', 'intern_x', {})

        self.assertNotIn('$', befehl)


if __name__ == '__main__':
    unittest.main()
