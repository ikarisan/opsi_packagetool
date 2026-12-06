"""
Tests fuer bin/win/review.py - das Bestaetigungsfenster nach dem
Analysieren.

Zwei Dinge stehen im Mittelpunkt, beide aus einem echten Fehlschlag
entstanden:

  * Die typabhaengigen Felder. Die Feldliste entsteht, BEVOR das Fenster
    aufgeht. Wer den Installertyp erst dort auf "generic" setzt, bekam
    das Feld fuer den Installationsbefehl nicht zu sehen - und der Bau
    brach danach ab mit "muss [install] command gesetzt sein".
  * Die Merkposten von newproduct.py. Sie gehen ueber mehrere Zeilen;
    nur die erste zu entfernen liess einen Rumpf stehen, der etwas
    behauptete, das nicht mehr stimmte.
"""

import importlib.util
import io
import os
import tempfile
import tomllib
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win',
                           'review.py')
SPEC = importlib.util.spec_from_file_location('review', MODULE_PATH)
REVIEW = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REVIEW)


class InstallerLogDumpTest(unittest.TestCase):
    """
    Das Ende des Installer-Logs im opsi-Log. Drei Fassungen sind daran
    gescheitert: getSubList mit ungueltiger Syntax, dann powershellCall im
    String-Kontext (liefert laut Handbuch den Exitcode, nicht die Ausgabe)
    mit splitString an "\\n" und einer for-Schleife, die jede Logzeile als
    Skripttext einsetzte - ein Anfuehrungszeichen darin war ein
    Syntaxfehler.
    """

    def setUp(self):
        path = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'ofw-core.opsiinc')
        with io.open(path, encoding='utf-8') as handle:
            text = handle.read()
        self.text = text
        self.block = text.split('\n[Sub_ofw_dump_installer_log]', 1)[1].split('\n[', 1)[0]
        self.line = text.split('\n[Sub_ofw_dump_one_log_line]', 1)[1].split('\n[', 1)[0]

    def test_ausgabe_im_stringlisten_kontext(self):
        """powershellCall liefert die Ausgabe nur, wo eine Stringliste erwartet wird."""
        self.assertIn('Set $OfwLogLines$ = powershellCall(', self.block)
        self.assertNotIn('Set $OfwTmp$ = powershellCall(', self.block)
        self.assertNotIn('splitString', self.block)

    def test_logzeile_wird_nie_zu_skripttext(self):
        """Ueber den Index - eingesetzt wird nur eine Zahl, nie der Zeileninhalt."""
        self.assertNotIn('for %ofwline% in', self.block)
        self.assertIn('for %ofwidx% = "0" to calculate(count($OfwLogLines$) + "-1") do',
                      self.block)
        self.assertIn('takeString("%ofwidx%", $OfwLogLines$)', self.line)
        self.assertNotIn('"%ofwidx%"  |', self.line)

    def test_liste_ist_deklariert(self):
        path = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'declarations.opsiinc')
        with io.open(path, encoding='utf-8') as handle:
            self.assertIn('DefStringList $OfwLogLines$', handle.read())


class InstallerTypesWithTest(unittest.TestCase):
    def test_findet_die_typen_mit_buildnummern_erkennung(self):
        self.assertEqual(REVIEW.installer_types_with('detect_mode', 'osbuild'), ('msu',))

    def test_unbekannte_eigenschaft_liefert_nichts(self):
        self.assertEqual(REVIEW.installer_types_with('gibtesnicht', 'egal'), ())


class OsBuildDetectionTest(unittest.TestCase):
    """
    Der Patchstand von Windows wird aus CurrentBuild + UBR gebildet -
    dem Wert, den auch winver und jedes Inventarwerkzeug anzeigen.

    Eine fruehere Fassung zog stattdessen LCUVer vor, sobald
    RebootPending oder PendingFileRenameOperations gesetzt war ("staged,
    aber nicht angewendet"). Gemessen hat sich das als falsch erwiesen:
    beide Merker stehen nach dem Neustart eines Kumulativupdates fast
    immer noch - PendingFileRenameOperations setzt jeder Installer, der
    eine benutzte Datei ersetzt. Die Regel feuerte damit im Normalfall,
    lieferte den alten Build zurueck, und die Nachpruefung meldete jedes
    erfolgreiche Update als Fehlschlag.

    Diese Tests halten die Ecke fest, damit die Heuristik nicht
    versehentlich zurueckkommt.
    """

    def setUp(self):
        path = os.path.join(
            os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
            'ofw-detect.opsiinc'
        )
        with io.open(path, encoding='utf-8') as handle:
            self.text = handle.read()
        self.block = self.text.split('[Sub_ofw_detect_osbuild]', 1)[1]
        self.block = self.block.split('\n[Sub_', 1)[0]

    def test_currentbuild_und_ubr_sind_die_quelle(self):
        self.assertIn('CurrentBuild + UBR', self.block)
        self.assertIn('$k.CurrentBuild).$($k.UBR)', self.block)

    def test_lcuver_bleibt_als_rueckfallebene(self):
        self.assertIn('LcuVersion', self.block)

    def test_erkennung_haengt_nicht_an_einem_ausstehenden_neustart(self):
        """
        Der Kern des Fehlers. Ob ein Neustart aussteht, sagt nichts
        darueber, welchen Build das System hat - und ist deshalb in der
        ERKENNUNG nichts verloren. Geprueft wird das an der richtigen
        Stelle, in Sub_ofw_verify_after_reboot.
        """
        self.assertNotIn('RebootPending', self.block)
        self.assertNotIn('PendingFileRenameOperations', self.block)

    def test_der_block_steht_nur_einmal_da(self):
        """
        Er stand zweimal in der Datei, wortgleich, durch die
        ntoskrnl-Gegenprobe getrennt.
        """
        self.assertEqual(
            self.block.count('Set $FoundDisplayName$ = "Windows-Patchstand'), 1)

    def test_warnung_nennt_den_wert_den_sie_beanstandet(self):
        """
        Die Warnung ueber eine unerwartete LCUVer-Form stand NACH dem
        Leeren der Variablen - sie gab immer "()" aus, also gerade das,
        was man haette sehen muessen.
        """
        position = self.block.index('LCUVer hat eine unerwartete Form')
        preceding = self.block[:position]
        self.assertNotIn('Set $LcuVersion$ = ""', preceding.rsplit('endif', 1)[-1])


class KbDetectionTest(unittest.TestCase):
    """
    Sub_ofw_detect_kb: ob eine KB-Nummer als Paket installiert ist.

    Anlass: zwei getrennte Abfragen (Installed, Superseded), die je eine
    Anzahl lieferten. Scheiterte die erste und lieferte die zweite "0",
    galt das Update als installiert und wurde uebersprungen - ohne dass
    etwas festgestellt war. Ausserdem lief Get-WindowsPackage zweimal.
    """

    KB = 'KB5120708'

    def setUp(self):
        path = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'ofw-detect.opsiinc')
        with io.open(path, encoding='utf-8') as handle:
            text = handle.read()
        self.block = text.split('\n[Sub_ofw_detect_kb]', 1)[1].split('\n[Sub_', 1)[0]

    def test_nur_eine_abfrage(self):
        self.assertEqual(self.block.count('Get-WindowsPackage -Online'), 1)

    def test_installiert_nur_mit_kennung_in_der_antwort(self):
        """"Gefunden" darf nur im Zweig stehen, der die Kennung gelesen hat."""
        branches = self.block.split('if $OfwTmp$ = ""', 1)[1]
        without_response, with_response = branches.split('\nelse\n', 1)
        self.assertNotIn('$FoundAny$', without_response)
        self.assertIn(',installed,', with_response)
        self.assertIn(',superseded,', with_response)

    def command(self):
        """Die PowerShell-Zeile aus dem Skript, mit eingesetzter KB-Nummer."""
        line = next(z for z in self.block.splitlines() if 'powershellCall(' in z)
        command = line.split("powershellCall('", 1)[1].rsplit("')", 1)[0]
        return command.replace("' + $DetectKb$ + '", self.KB)

    def execute(self, dummy):
        import shutil
        import subprocess
        powershell = shutil.which('powershell') or shutil.which('pwsh')
        if not powershell:
            self.skipTest('PowerShell ist nicht verfuegbar')
        with tempfile.TemporaryDirectory() as folder:
            script = os.path.join(folder, 'probe.ps1')
            with io.open(script, 'w', encoding='utf-8-sig') as handle:
                handle.write(dummy + '\n' + self.command() + '\n')
            run = subprocess.run([powershell, '-NoProfile', '-ExecutionPolicy', 'Bypass',
                                   '-File', script], capture_output=True, text=True,
                                  timeout=120)
        return [z.strip() for z in run.stdout.splitlines() if z.strip()]

    @staticmethod
    def packages(*entries):
        objects = ', '.join(
            "[pscustomobject]@{{PackageName='{0}'; PackageState='{1}'}}".format(n, s)
            for n, s in entries)
        return ('function Get-WindowsPackage { [CmdletBinding()] param([switch]$Online) '
                '@(' + objects + ') }')

    def test_powershell_liefert_alle_zustaende(self):
        output = self.execute(self.packages(
            ('Package_for_KB5120708~31bf3856ad364e35~amd64~~10.0.1.0', 'Superseded'),
            ('Package_for_KB5120708~31bf3856ad364e35~amd64~~10.0.2.0', 'Installed'),
            ('Package_for_KB5099999~31bf3856ad364e35~amd64~~10.0.1.0', 'Installed')))
        self.assertIn('OFW-KB-ZUSTAND:Superseded,Installed', output)

    def test_powershell_ohne_paket(self):
        output = self.execute(self.packages(('Package_for_KB5099999', 'Installed')))
        self.assertIn('OFW-KB-ZUSTAND:', output)

    def test_powershell_fehler_wird_benannt(self):
        output = self.execute(
            'function Get-WindowsPackage { [CmdletBinding()] param([switch]$Online) '
            'throw "Zugriff verweigert" }')
        self.assertTrue(any(z.startswith('OFW-KB-FEHLER:') and 'Zugriff verweigert' in z
                            for z in output), output)
        self.assertFalse(any(z.startswith('OFW-KB-ZUSTAND:') for z in output), output)


class PackageDetectionTest(unittest.TestCase):
    PACKAGE = (
        'Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1')

    def setUp(self):
        path = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'ofw-detect.opsiinc')
        with io.open(path, encoding='utf-8') as handle:
            text = handle.read()
        self.block = text.split('\n[Sub_ofw_detect_package]', 1)[1].split('\n[Sub_', 1)[0]

    def execute(self, dummy):
        import shutil
        import subprocess
        powershell = shutil.which('powershell') or shutil.which('pwsh')
        if not powershell:
            self.skipTest('PowerShell ist nicht verfuegbar')
        with tempfile.TemporaryDirectory() as folder:
            script = os.path.join(folder, 'probe.ps1')
            with io.open(script, 'w', encoding='utf-8-sig') as handle:
                handle.write(dummy + '\n' + self.command() + '\n')
            run = subprocess.run([powershell, '-NoProfile', '-ExecutionPolicy', 'Bypass',
                                  '-File', script], capture_output=True, text=True,
                                 timeout=120)
        return [line.strip() for line in run.stdout.splitlines() if line.strip()]

    @staticmethod
    def packages(*entries):
        objects = ', '.join(
            "[pscustomobject]@{{PackageName='{0}'; PackageState='{1}'}}".format(name, state)
            for name, state in entries)
        return ('function Get-WindowsPackage { [CmdletBinding()] param([switch]$Online) '
                '@(' + objects + ') }')

    def command(self):
        line = next(z for z in self.block.splitlines() if 'powershellCall(' in z)
        command = line.split("powershellCall('", 1)[1].rsplit("')", 1)[0]
        return command.replace("' + $DetectPackageName$ + '", self.PACKAGE)

    def test_exakte_neue_paketversion_zaehlt(self):
        output = self.execute(self.packages(
            ('Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9343.3',
             'Superseded'),
            (self.PACKAGE, 'Installed')))
        self.assertIn('OFW-PAKET-ZUSTAND:Installed', output)

    def test_altes_superseded_paket_zaehlt_nicht(self):
        output = self.execute(self.packages(
            ('Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9343.3',
             'Superseded')))
        self.assertIn('OFW-PAKET-ZUSTAND:', output)

    def test_exakte_superseded_identitaet_zaehlt(self):
        output = self.execute(self.packages((self.PACKAGE, 'Superseded')))
        self.assertIn('OFW-PAKET-ZUSTAND:Superseded', output)


class ProductFixture(unittest.TestCase):
    """
    Basis fuer alles, was collect() braucht: ein Produkt in einem
    Wegwerfverzeichnis.

    Bewusst NICHT gegen products/ im Repository. Was dort liegt, haengt
    am jeweiligen opsi-Server, ist nicht versioniert und kann jederzeit
    verschwinden - genau das ist einmal passiert und hat diese Tests
    rot gemacht, ohne dass an der Anwendung etwas falsch war. Ein Test,
    der von fremden Daten abhaengt, misst nicht das, was er soll.
    """

    def setUp(self):
        self._directory = tempfile.TemporaryDirectory()
        self._old_root = REVIEW.ROOT
        REVIEW.ROOT = self._directory.name
        os.makedirs(os.path.join(REVIEW.ROOT, 'products'))

    def tearDown(self):
        REVIEW.ROOT = self._old_root
        self._directory.cleanup()

    def create(self, product_id, content):
        path = os.path.join(REVIEW.ROOT, 'products', product_id)
        os.makedirs(path, exist_ok=True)
        with io.open(os.path.join(path, 'product.toml'), 'w',
                     encoding='utf-8') as handle:
            handle.write(content)
        return product_id

    def fields(self, product_id, probe=None):
        check_result = REVIEW.collect(product_id, probe or {})
        return {f['key']: f for f in check_result['fields']}

    def error(self, product_id, probe=None):
        check_result = REVIEW.collect(product_id, probe or {})
        return [b['text'] for b in check_result['findings']
                if b['level'] == REVIEW.ERROR]


MSI_PRODUCT = '''\
[product]
id   = "beispiel"
name = "Beispiel"

[source]
installer = "files/setup.msi"
type      = "msi"

[detect]
displayName = "Beispiel*"
'''


# products/ ist ein eigener Klon des Benutzers und fehlt in einem frischen Klon
# dieses Repositorys. Diese Pruefung bewacht die Daten des Besitzers und laeuft
# nur, wo das Produkt liegt; die Beispiele unter examples/ prueft test_examples.py.
EDGE_TOML = os.path.join(os.path.dirname(__file__), '..', 'products',
                         'win11-ms-edge-enterprise', 'product.toml')


@unittest.skipUnless(os.path.isfile(EDGE_TOML), 'products/win11-ms-edge-enterprise fehlt')
class EdgeProductConfigTest(unittest.TestCase):
    def test_edge_msi_productcode_ist_gesetzt(self):
        path = os.path.join(
            os.path.dirname(__file__), '..', 'products',
            'win11-ms-edge-enterprise', 'product.toml'
        )
        with io.open(path, encoding='utf-8') as handle:
            text = handle.read()

        self.assertIn(
            'msiProductCode = "{A51B0E31-B3B0-33A9-A7C9-51F62D76562D}"',
            text,
        )


class TypeDependentFieldsTest(ProductFixture):
    """
    Die Felder muessen IMMER in der Liste stehen, samt "nur_bei_typ" -
    sonst kann die Oberflaeche sie nicht einblenden, wenn der Typ im
    Fenster gewechselt wird.
    """

    def test_command_steht_auch_bei_einem_msi_produkt_bereit(self):
        fields = self.fields(self.create('beispiel', MSI_PRODUCT))

        self.assertIn('install.command', fields)
        self.assertEqual(fields['install.command']['only_on_installer_type'], ('generic',))

    def test_targetbuild_steht_auch_bei_einem_msi_produkt_bereit(self):
        fields = self.fields(self.create('beispiel', MSI_PRODUCT))

        self.assertIn('detect.targetBuild', fields)
        self.assertEqual(fields['detect.targetBuild']['only_on_installer_type'], ('msu',))

    def test_uebrige_felder_haben_keine_typbindung(self):
        fields = self.fields(self.create('beispiel', MSI_PRODUCT))

        for key in ('product.name', 'product.description',
                           'source.type', 'source.version',
                           'detect.displayName'):
            self.assertFalse(fields[key].get('only_on_installer_type'),
                             key + ' sollte immer sichtbar sein')


TOML_WITH_TODO = '''\
[product]
id = "beispiel"

[source]
installer = "files/setup.exe"
type      = ""   # TODO: msi, advancedmsi, inno, nsis,
                 # installshield oder generic. probe.py
                 # konnte den Typ nicht erkennen.
version   = ""   # leer = Wert aus probe.json (1.2.3)

[detect]
displayName = ""
'''


class StagedItemTest(unittest.TestCase):
    def _write(self, tmpdir, content=TOML_WITH_TODO):
        path = os.path.join(tmpdir, 'product.toml')
        with io.open(path, 'w', encoding='utf-8') as handle:
            handle.write(content)
        return path

    def test_merkposten_verschwindet_vollstaendig(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = self._write(tmpdir)
            REVIEW.set_value(path, 'source', 'type', 'generic')
            with io.open(path, encoding='utf-8') as handle:
                text = handle.read()

        self.assertIn('type      = "generic"', text)
        # Weder der Kopf des Merkpostens noch seine Fortsetzung:
        self.assertNotIn('TODO', text)
        self.assertNotIn('konnte den Typ nicht erkennen', text)
        self.assertNotIn('installshield oder generic', text)

    def test_erklaerender_kommentar_bleibt_stehen(self):
        """
        '# leer = Wert aus probe.json' beschreibt auch mit gesetztem Wert
        noch, was ein leeres Feld bedeutet - der gehoert nicht weg.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            path = self._write(tmpdir)
            REVIEW.set_value(path, 'source', 'version', '1.2.3')
            with io.open(path, encoding='utf-8') as handle:
                text = handle.read()

        self.assertIn('leer = Wert aus probe.json', text)

    def test_leerer_wert_laesst_den_merkposten_stehen(self):
        """Dort ist er ja weiterhin zutreffend."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = self._write(tmpdir)
            REVIEW.set_value(path, 'source', 'type', '')
            with io.open(path, encoding='utf-8') as handle:
                text = handle.read()

        self.assertIn('TODO', text)
        self.assertIn('konnte den Typ nicht erkennen', text)

    def test_naechster_abschnitt_bleibt_unberuehrt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = self._write(tmpdir)
            REVIEW.set_value(path, 'source', 'type', 'generic')
            with io.open(path, encoding='utf-8') as handle:
                text = handle.read()

        self.assertIn('[detect]', text)
        self.assertIn('displayName = ""', text)
        self.assertIn('version   = ""', text)

    def test_fehlender_schluessel_wird_eingefuegt(self):
        """
        Wer den Typ nachtraeglich auf generic setzt, hat noch gar kein
        [install] command in der Datei - es muss angelegt werden.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            path = self._write(
                tmpdir, TOML_WITH_TODO + '\n[install]\nargs = ""\n')
            self.assertTrue(
                REVIEW.set_value(path, 'install', 'command', 'setup.exe /q'))
            with io.open(path, encoding='utf-8') as handle:
                text = handle.read()

        self.assertIn('command = "setup.exe /q"', text)



WITHOUT_DETECTION = '''\
[product]
id = "blind"

[source]
installer = "files/setup.exe"
type      = "selfextract"
version   = "1.0"

[detect]
displayName    = ""
msiProductCode = ""
exePath        = ""
'''

WITH_VERSION_COMMAND = WITHOUT_DETECTION + (
    'versionCommand = "(Get-MpComputerStatus).AMProductVersion"\n')


class DetectionFindingTest(ProductFixture):
    """
    Ein Produkt ohne jeden Erkennungsweg baut zwar, geht aber auf jedem
    Client auf failed. Das soll vor dem Ausrollen auffallen, nicht
    danach - und dann bei allen gleichzeitig.
    """

    def test_ohne_jeden_weg_ist_es_ein_fehler(self):
        error = self.error(self.create('blind', WITHOUT_DETECTION))

        self.assertTrue([f for f in error if 'erkennen' in f], error)

    def test_versionsbefehl_genuegt(self):
        error = self.error(self.create('blind', WITH_VERSION_COMMAND))

        self.assertFalse([f for f in error if 'erkennen' in f], error)

    def test_erkennungsmuster_genuegt(self):
        error = self.error(self.create('beispiel', MSI_PRODUCT))

        self.assertFalse([f for f in error if 'erkennen' in f], error)

    def test_opsi_script_variable_im_befehl_wird_gemeldet(self):
        content = WITHOUT_DETECTION + 'versionCommand = "echo $ProductId$"\n'
        error = self.error(self.create('blind', content))

        self.assertTrue([f for f in error if 'Name' in f], error)

    def test_versionsbefehl_steht_immer_im_fenster(self):
        fields = self.fields(self.create('beispiel', MSI_PRODUCT))

        self.assertIn('detect.versionCommand', fields)



MSI_WITH_CODE = '''\
[product]
id   = "beispiel"
name = "Beispiel"

[source]
installer = "files/setup.msi"
type      = "msi"

[detect]
displayName = "Beispiel*"
'''


class ProductCodeFindingTest(ProductFixture):
    """
    Ein gewechselter ProductCode allein sagt wenig - bei Microsoft Edge
    etwa aendert er sich mit jeder Ausgabe. Aussagekraeftig ist der
    UpgradeCode: er ist die Identitaet der Produktlinie.
    """

    UP = '{883C2625-37F7-357F-A0F4-DFAF391B2B9C}'

    def _finding(self, old_upgrade, new_upgrade):
        self.create('beispiel', MSI_WITH_CODE)
        old = {'version': '152.0.4191.62', 'product_code': '{AAA}',
               'upgrade_code': old_upgrade}
        new = {'version': '152.0.4191.66', 'product_code': '{BBB}',
               'upgrade_code': new_upgrade, 'features': [],
               'version_trusted': True}
        check_result = REVIEW.collect('beispiel', new, old)
        return [b for b in check_result['findings'] if 'Code' in b['text']]

    def test_gleiche_produktlinie_ist_nur_ein_hinweis(self):
        findings = self._finding(self.UP, self.UP)

        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]['level'], REVIEW.NOTE)
        self.assertIn('UpgradeCode ist unveraendert', findings[0]['text'])

    def test_hinweis_sagt_dass_nichts_von_hand_zu_tun_ist(self):
        """
        Die frueher Fassung endete auf "die Vorversion wird zuerst
        entfernt" - im Passiv, ohne zu sagen wer. Das las sich wie eine
        Aufforderung, vorher von Hand zu deinstallieren.
        """
        findings = self._finding(self.UP, self.UP)

        self.assertIn('Von Hand ist nichts zu tun', findings[0]['text'])
        self.assertIn('im selben Lauf', findings[0]['text'])

    def test_gewechselte_produktidentitaet_ist_eine_warnung(self):
        findings = self._finding(self.UP, '{99999999-0000-0000-0000-000000000000}')

        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]['level'], REVIEW.WARNING)
        self.assertIn('Produktidentitaet', findings[0]['text'])

    def test_ohne_upgrade_code_bleibt_es_beim_hinweis(self):
        """Aeltere probe.json kennen das Feld nicht."""
        findings = self._finding('', '')

        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]['level'], REVIEW.NOTE)
        self.assertNotIn('UpgradeCode', findings[0]['text'])

    def test_unveraenderter_product_code_meldet_nichts(self):
        self.create('beispiel', MSI_WITH_CODE)
        same = {'version': '1.0', 'product_code': '{AAA}',
                  'upgrade_code': self.UP}
        check_result = REVIEW.collect('beispiel', dict(same, features=[],
                                                  version_trusted=True), same)

        self.assertFalse([b for b in check_result['findings'] if 'Code' in b['text']])


MSU_HEADER = '''\
[product]
id   = "update"
name = "Update"

[source]
installer = "files/windows11.0-{kb}-x64.msu"
type      = "msu"
version   = "2026.08.11"

[detect]
{detection}
'''


class MsuDetectionRouteTest(ProductFixture):
    """
    Eine .msu sagt nichts darueber, woran man das Update erkennt.

    Ein Kumulativupdate hinterlaesst eine neue Windows-Buildnummer. Ein
    .NET-Rollup, ein Servicing-Stack-Update oder die Defender-Plattform
    kommen ebenfalls als .msu und aendern sie nicht - fuer die wurde
    trotzdem nach der Buildnummer gesucht, weshalb die Erkennung nie
    etwas fand und jede Installation als Fehlschlag endete.
    """

    def _create(self, detection, kb='kb5120708'):
        return self.create('update', MSU_HEADER.format(kb=kb,
                                                      detection=detection))

    def test_kumulativupdate_mit_buildnummer_ist_in_ordnung(self):
        self._create('targetBuild = "26200.9168"')

        self.assertEqual(self.error('update'), [])

    def test_dotnet_rollup_mit_kb_nummer_ist_in_ordnung(self):
        """Der Fall, der vorher als Fehler gemeldet wurde."""
        self._create('kb = "KB5120708"')

        self.assertEqual(self.error('update'), [])

    def test_dotnet_rollup_mit_cbs_paketidentitaet_ist_in_ordnung(self):
        self._create('mode = "package"\n'
                     'packageName = "Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1"')

        self.assertEqual(self.error('update'), [])

    def test_paketmodus_ohne_identitaet_wird_abgelehnt(self):
        self._create('mode = "package"')
        error = self.error('update')

        self.assertTrue(any('packageName' in message for message in error))

    def test_ungueltige_cbs_paketidentitaet_wird_abgelehnt(self):
        self._create('mode = "package"\npackageName = "Package_for_DotNetRollup_481"')
        error = self.error('update')

        self.assertTrue(any('CBS-Form' in message for message in error))

    def test_ohne_beides_bleibt_es_ein_fehler(self):
        self._create('displayName = ""')
        error = self.error('update')

        self.assertEqual(len(error), 1)
        self.assertIn('Ziel-Buildnummer', error[0])
        self.assertIn('KB-Nummer', error[0])

    def test_registry_schreibweise_der_buildnummer_faellt_auf(self):
        self._create('targetBuild = "10.0.26200.9168"')
        error = self.error('update')

        self.assertEqual(len(error), 1)
        self.assertIn('10.0.', error[0])

    def test_unbrauchbare_kb_nummer_faellt_auf(self):
        self._create('kb = "5120708"')
        error = self.error('update')

        self.assertEqual(len(error), 1)
        self.assertIn('KB', error[0])

    def test_beides_zugleich_ist_eine_warnung(self):
        """
        Widerspruchsfrei ist nur eines von beiden. Der Client vergleicht
        dann die Buildnummer - bei allem ausser einem Kumulativupdate
        also etwas, das dieses Update gar nicht anfasst.
        """
        self._create('targetBuild = "26200.9168"\nkb = "KB5120708"')
        check_result = REVIEW.collect('update', {})
        warnings = [b['text'] for b in check_result['findings']
                     if b['level'] == REVIEW.WARNING]

        self.assertEqual(self.error('update'), [])
        self.assertTrue([w for w in warnings if 'KB-Nummer' in w])

    def test_das_kb_feld_steht_im_fenster(self):
        self._create('kb = "KB5120708"')
        fields = self.fields('update')

        self.assertIn('detect.kb', fields)
        self.assertEqual(fields['detect.kb']['previous'], 'KB5120708')
        self.assertIn('msu', fields['detect.kb']['only_on_installer_type'])

    def test_cbs_paketidentitaet_steht_im_fenster(self):
        package_name = (
            'Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1')
        self._create('mode = "package"\npackageName = "' + package_name + '"')
        fields = self.fields('update')

        self.assertEqual(fields['detect.packageName']['previous'], package_name)
        self.assertIn('msu', fields['detect.packageName']['only_on_installer_type'])


ONLY_INSTALLABLE = '''\
[product]
id   = "plattform"
name = "Plattform"

[source]
installer = "files/setup.exe"
type      = "selfextract"
version   = "1.0"

[detect]
versionCommand = "(Get-MpComputerStatus).AMProductVersion"

{uninstall}
'''


class NotRemovableTest(ProductFixture):
    """
    Die Notloesung, die es zu ersetzen galt: ein [uninstall] command,
    der nichts tut. Er meldet opsi eine Deinstallation, die nie
    stattgefunden hat - dieselbe Luege wie ein "installed" nach einer
    gescheiterten Installation, nur andersherum.
    """

    def _create(self, uninstall):
        return self.create(
            'plattform', ONLY_INSTALLABLE.format(uninstall=uninstall))

    def _warnings(self, product_id='plattform'):
        check_result = REVIEW.collect(product_id, {})
        return [b['text'] for b in check_result['findings']
                if b['level'] == REVIEW.WARNING]

    def test_leerer_deinstallationsbefehl_wird_beanstandet(self):
        self._create('[uninstall]\ncommand = \'cmd.exe /c "exit /b 0"\'')
        warnings = self._warnings()

        self.assertEqual(len(warnings), 1)
        self.assertIn('possible = false', warnings[0])

    def test_echter_deinstallationsbefehl_bleibt_unbeanstandet(self):
        self._create('[uninstall]\ncommand = \'"%ProgramFiles%\\\\x\\\\uninst.exe" /S\'')

        self.assertEqual(self._warnings(), [])

    def test_possible_false_ist_der_richtige_weg(self):
        self._create('[uninstall]\npossible = false\nnote     = "Von Windows verwaltet."')

        self.assertEqual(self._warnings(), [])
        self.assertEqual(self.error('plattform'), [])

    def test_ohne_begruendung_gibt_es_einen_hinweis(self):
        """
        Wer die Deinstallation trotzdem anfordert, soll im Log lesen,
        WARUM es nicht geht - nicht nur, dass es nicht geht.
        """
        self._create('[uninstall]\npossible = false')
        check_result = REVIEW.collect('plattform', {})
        notes = [b['text'] for b in check_result['findings']
                    if b['level'] == REVIEW.NOTE]

        self.assertTrue([h for h in notes if 'note' in h])


class OverinstallTest(unittest.TestCase):
    """
    Der Riegel in Sub_ofw_decide. Ohne ihn scheitert die Aktualisierung
    eines nicht entfernbaren Produkts im Schritt "Vorversion entfernen"
    - an einem Schritt also, den es gar nicht braucht.
    """

    def setUp(self):
        base = os.path.join(os.path.dirname(__file__), '..', 'common',
                             'CLIENT_DATA')
        with io.open(os.path.join(base, 'ofw-detect.opsiinc'),
                     encoding='utf-8') as handle:
            self.detect = handle.read()
        with io.open(os.path.join(base, 'ofw-uninstall.opsiinc'),
                     encoding='utf-8') as handle:
            self.uninstall = handle.read()

    def test_doremovefirst_wird_zurueckgenommen(self):
        self.assertIn(
            'if ($DoRemoveFirst$ = "true") and ($Overinstall$ = "true")',
            self.detect)

    def test_der_riegel_haengt_nicht_an_der_deinstallierbarkeit(self):
        """
        Zwei Fragen, die frueher an einem Schalter hingen: ob sich ein
        Produkt entfernen laesst, und ob beim Aktualisieren vorher
        entfernt wird. Edge laesst sich sehr wohl deinstallieren,
        wechselt aber mit jeder Ausgabe den ProductCode - das Entfernen
        vor dem Update waere Arbeit ohne Nutzen.
        """
        latch = self.detect[self.detect.index('$DoRemoveFirst$ = "true") and'):]
        latch = latch[:latch.index('endif')]

        self.assertNotIn('UninstallPossible', latch)

    def test_stattdessen_wird_installiert(self):
        position = self.detect.index('$Overinstall$ = "true")')
        block = self.detect[position:position + 600]

        self.assertIn('Set $DoRemoveFirst$ = "false"', block)
        self.assertIn('Set $DoInstall$     = "true"', block)

    def test_deinstallation_scheitert_mit_begruendung(self):
        self.assertIn('if $UninstallPossible$ = "false"', self.uninstall)
        self.assertIn('$UninstallNote$', self.uninstall)

    def test_die_pruefung_steht_vor_allen_anderen_zweigen(self):
        """
        Eine ausdrueckliche Aussage ueber das Produkt darf nicht davon
        abhaengen, ob zufaellig ein anderer Weg gefunden wird.
        """
        block = self.uninstall.split('[Sub_ofw_uninstall_existing]', 1)[1]
        first = block.index('$UninstallPossible$')

        for later in ('$InstallerType$ = "files"', '$UninstallCommand$',
                        '$FoundMsiCode$', '$FoundQuietUninstallCmd$'):
            self.assertLess(first, block.index(later), later)

    def test_haengt_nicht_mehr_am_installertyp(self):
        """
        Die Regel galt nur fuer type = "msu". Ein .NET-Rollup rutschte
        durch, und die Defender-Plattform - eine gewoehnliche EXE -
        erst recht.
        """
        self.assertNotIn('($InstallerType$ = "msu")', self.uninstall)

class FieldCatalogTest(unittest.TestCase):
    """
    FELDER ist die einzige Beschreibung dessen, was im Fenster steht.
    Frueher stand sie doppelt da - als Liste in collect() und als
    Dictionary in apply(). Wer nur eine der beiden aenderte, bekam
    ein Feld, das sich anzeigen, aber nicht speichern liess.
    """

    def test_jedes_feld_ist_vollstaendig_beschrieben(self):
        for field in REVIEW.FIELDS:
            for key in ('key', 'section', 'kind', 'group',
                               'label'):
                self.assertIn(key, field, str(field))

    def test_die_kennungen_sind_eindeutig(self):
        """
        Genau deshalb ist die Kennung 'sektion.schluessel' und nicht der
        Schluessel allein: [install] command und [uninstall] command
        heissen beide 'command' und wuerden einander im Fenster
        ueberschreiben.
        """
        tags = [REVIEW.field_id(f) for f in REVIEW.FIELDS]

        self.assertEqual(len(tags), len(set(tags)))
        self.assertIn('install.command', tags)
        self.assertIn('uninstall.command', tags)

    def test_jede_gruppe_ist_in_der_reihenfolge_bekannt(self):
        """Sonst rutscht sie im Fenster ans Ende, ohne dass es auffaellt."""
        for field in REVIEW.FIELDS:
            self.assertIn(field['group'], REVIEW.GROUPS, field['key'])


    def test_jede_registerkarte_traegt_genug(self):
        """
        Die Karten sind der Grund, warum das Fenster ohne Rollbalken
        auskommt. Eine mit ein oder zwei Feldern waere ein Klick fuer
        fast nichts - dann gehoert sie zu einer anderen dazu.
        """
        for group in REVIEW.GROUPS:
            # Eine Blocktabelle ist so gross wie drei Felder.
            count = len([f for f in REVIEW.FIELDS if f['group'] == group]) \
                + 3 * len([b for b in REVIEW.BLOCKS if b['group'] == group])

            self.assertGreaterEqual(count, 3, group + ' traegt nur ' + str(count))

    def test_keine_karte_besteht_nur_aus_typabhaengigen_feldern(self):
        """
        Sonst stuende sie bei einem anderen Installertyp leer da. Die
        Oberflaeche blendet sie dann zwar aus, aber eine Karte, die je
        nach Typ ganz verschwindet, ist eine Gliederung, auf die man sich
        nicht verlassen kann.

        Einzige Ausnahme ist die Karte Installeraufruf - siehe den
        naechsten Test.
        """
        for group in REVIEW.GROUPS:
            if group == 'Installeraufruf':
                continue
            always = [f for f in REVIEW.FIELDS
                     if f['group'] == group
                     and 'only_on_installer_type' not in f and 'only_on_rule' not in f]
            always += [b for b in REVIEW.BLOCKS if b['group'] == group]

            self.assertTrue(always, group + ' haette keinen festen Inhalt')

    def test_installeraufruf_verschwindet_nur_ohne_aufruf(self):
        """
        Die Karte Installeraufruf besteht nur aus typabhaengigen Feldern
        und darf deshalb verschwinden - aber nur bei einem Typ, der gar
        keinen Installer aufruft. Bei jedem anderen verschwaende mit ihr
        auch die Vorschau des Aufrufs.
        """
        fields = [f for f in REVIEW.FIELDS if f['group'] == 'Installeraufruf']

        for installer_type in REVIEW.known_installer_types():
            visible = [f for f in fields
                        if installer_type in (f.get('only_on_installer_type')
                                   or REVIEW.kinds_for_rule(f['only_on_rule']))]
            if REVIEW.type_spec(installer_type).get('install'):
                self.assertTrue(visible, installer_type + ' haette keine Aufrufkarte')
            else:
                self.assertFalse(visible, installer_type)

    def test_jede_art_ist_bekannt(self):
        allowed = ('text', 'auswahl', 'zahl', 'liste', 'zeilen', 'features',
                   'aufgaben', 'setuptyp', 'umgebung', 'ja_nein_leer', 'datei',
                   'mehrzeilig', 'ganzzahl', 'zahlenliste')
        for field in REVIEW.FIELDS:
            self.assertIn(field['kind'], allowed, field['key'])

    def test_katalog_feld_findet_ueber_die_kennung(self):
        field = REVIEW.catalog_field('uninstall.possible')

        self.assertIsNotNone(field)
        self.assertEqual(field['kind'], 'ja_nein_leer')
        self.assertIsNone(REVIEW.catalog_field('gibt.esnicht'))


class TextConversionTest(unittest.TestCase):
    """
    Anzeige und Vergleich muessen denselben Text benutzen. In der
    product.toml ist blockingProcesses eine Liste, im Fenster
    "OUTLOOK, WINWORD" - ohne gemeinsame Formatierung saehe jedes
    Oeffnen nach einer Aenderung aus.
    """

    def test_liste_hin_und_zurueck(self):
        self.assertEqual(REVIEW.as_text('liste', ['A', 'B']), 'A, B')
        self.assertEqual(REVIEW.from_text('liste', 'A, B'), ['A', 'B'])
        self.assertEqual(REVIEW.from_text('liste', ' A , , B '), ['A', 'B'])
        self.assertEqual(REVIEW.from_text('liste', ''), [])

    def test_dreiwertiger_wahrheitswert(self):
        self.assertEqual(REVIEW.as_text('ja_nein_leer', False), 'nein')
        self.assertEqual(REVIEW.as_text('ja_nein_leer', True), 'ja')
        self.assertEqual(REVIEW.as_text('ja_nein_leer', None), REVIEW.DEFAULT)
        self.assertIs(REVIEW.from_text('ja_nein_leer', 'nein'), False)
        self.assertIs(REVIEW.from_text('ja_nein_leer', REVIEW.DEFAULT), None)

    def test_zahl(self):
        self.assertEqual(REVIEW.as_text('zahl', 20000), '20000')
        self.assertEqual(REVIEW.as_text('zahl', None), '')
        self.assertEqual(REVIEW.from_text('zahl', '20000'), 20000)
        self.assertIsNone(REVIEW.from_text('zahl', ''))

    def test_toml_wert_quotiert_nur_zeichenketten(self):
        """
        Frueher wurde ALLES quotiert. Das ergab minSpaceMB = "20000",
        womit generate.py nicht rechnet, und possible = "false", was den
        Bau abbricht.
        """
        self.assertEqual(REVIEW.toml_value('zahl', 20000), '20000')
        self.assertEqual(REVIEW.toml_value('ja_nein_leer', False), 'false')
        self.assertEqual(REVIEW.toml_value('liste', ['A']), '["A"]')
        self.assertEqual(REVIEW.toml_value('text', 'A'), '"A"')

    def test_none_heisst_zeile_entfernen(self):
        self.assertIsNone(REVIEW.toml_value('ja_nein_leer', None))
        self.assertIsNone(REVIEW.toml_value('zahl', None))

    def test_backslashes_werden_verdoppelt(self):
        """cleanup.paths enthaelt Pfade."""
        result = REVIEW.toml_value('liste', ['%ProgramFiles64Dir%\\App'])

        self.assertEqual(result, '["%ProgramFiles64Dir%\\\\App"]')


class FieldValueCheckResultTest(unittest.TestCase):
    NUMBER = {'kind': 'zahl', 'label': 'Platz'}

    def test_leer_ist_erlaubt(self):
        self.assertEqual(REVIEW.check_field_value(self.NUMBER, ''), '')

    def test_ganze_zahl_ist_erlaubt(self):
        self.assertEqual(REVIEW.check_field_value(self.NUMBER, '20000'), '')

    def test_text_wird_abgelehnt(self):
        self.assertIn('keine Zahl', REVIEW.check_field_value(self.NUMBER, 'zwanzig'))

    def test_null_wird_abgelehnt(self):
        self.assertTrue(REVIEW.check_field_value(self.NUMBER, '0'))

    def test_unbekannte_auswahl_wird_abgelehnt(self):
        field = {'kind': 'ja_nein_leer', 'label': 'Deinstallierbar'}

        self.assertTrue(REVIEW.check_field_value(field, 'vielleicht'))
        self.assertEqual(REVIEW.check_field_value(field, 'nein'), '')


    def test_deinstallation_unmoeglich_und_befehl_widersprechen_sich(self):
        """
        Genau der Zustand, der sich im Fenster bestaetigen liess und
        danach nicht mehr bauen: bei Edge stand 'possible = false' neben
        einem funktionierenden msiexec-Aufruf.
        """
        error = REVIEW.check_fields({
            'uninstall.possible': 'nein',
            'uninstall.command': 'msiexec.exe /x "{A}" /qn',
        })

        self.assertEqual(len(error), 1)
        self.assertIn('ueberinstallieren', error[0])

    def test_ueberinstallieren_ist_der_richtige_weg_dafuer(self):
        """Was Edge eigentlich wollte - und was jetzt widerspruchsfrei ist."""
        error = REVIEW.check_fields({
            'uninstall.possible': REVIEW.DEFAULT,
            'uninstall.command': 'msiexec.exe /x "{A}" /qn',
            'install.overinstall': 'ja',
        })

        self.assertEqual(error, [])

    def test_nicht_entfernbar_und_doch_vorher_entfernen(self):
        error = REVIEW.check_fields({
            'uninstall.possible': 'nein',
            'install.overinstall': 'nein',
        })

        self.assertEqual(len(error), 1)
        self.assertIn('keinen Weg', error[0])

    def test_ohne_widerspruch_keine_meldung(self):
        self.assertEqual(REVIEW.check_fields({}), [])
        self.assertEqual(REVIEW.check_fields({
            'uninstall.possible': 'nein',
            'install.overinstall': 'ja'}), [])


WITH_TODO = (
    '[product]\n'
    'id   = "beispiel"\n'
    'name = "Beispiel"\n'
    '\n'
    '[source]\n'
    'installer = "files/setup.exe"\n'
    'type      = "selfextract"\n'
    'version   = "1.0"\n'
    '\n'
    '[detect]\n'
    'versionCommand = "(Get-MpComputerStatus).AMProductVersion"\n'
    '\n'
    '[install]\n'
    'minSpaceMB        = 200   # geschaetzt\n'
    'blockingProcesses = []   # TODO: Programme, die vorher nicht\n'
    '                         # laufen duerfen, z.B. ["app.exe"]\n'
    '\n'
    '[cleanup]\n'
    'paths    = []\n'
    'registry = []\n'
)


class WriterTest(ProductFixture):
    """
    Was aus dem Fenster kommt, muss so in der product.toml landen, dass
    tomllib denselben Typ zurueckliest - sonst faellt es erst beim Bauen
    auf, oder schlimmer: gar nicht.
    """

    def setUp(self):
        super().setUp()
        self.create('beispiel', WITH_TODO)
        self.path = os.path.join(REVIEW.ROOT, 'products', 'beispiel',
                                 'product.toml')

    def read(self):
        import tomllib
        with open(self.path, 'rb') as handle:
            return tomllib.load(handle)

    def write(self, values):
        return REVIEW.apply('beispiel', values, log=lambda _s: None)

    def test_wahrheitswert_steht_ohne_anfuehrungszeichen(self):
        self.write({'uninstall.possible': 'nein'})

        self.assertIs(self.read()['uninstall']['possible'], False)

    def test_zahl_bleibt_eine_zahl(self):
        self.write({'install.minSpaceMB': '20000'})

        self.assertEqual(self.read()['install']['minSpaceMB'], 20000)

    def test_liste_bleibt_eine_liste(self):
        self.write({'install.blockingProcesses': 'OUTLOOK, WINWORD'})

        self.assertEqual(self.read()['install']['blockingProcesses'],
                         ['OUTLOOK', 'WINWORD'])

    def test_pfade_ueberstehen_ihre_backslashes(self):
        self.write({'cleanup.paths': '%ProgramFiles64Dir%\\App'})

        self.assertEqual(self.read()['cleanup']['paths'],
                         ['%ProgramFiles64Dir%\\App'])

    def test_fehlende_sektion_wird_angelegt(self):
        """
        Der Regelfall, nicht die Ausnahme: die meisten product.toml
        haben gar kein [uninstall]. Frueher gab set_value() hier False
        zurueck und apply() verwarf die Eingabe stillschweigend.
        """
        with io.open(self.path, encoding='utf-8') as handle:
            self.assertNotIn('[uninstall]', handle.read())

        self.assertEqual(self.write({'uninstall.note': 'Weil.'}), 1)
        self.assertEqual(self.read()['uninstall']['note'], 'Weil.')

    def test_leeren_nimmt_den_eintrag_zurueck(self):
        """
        Sonst liesse sich ein einmal gesetztes possible = false ueber das
        Fenster nie wieder auf die Vorgabe des Installertyps
        zuruecknehmen.
        """
        self.write({'uninstall.possible': 'nein'})
        self.write({'uninstall.possible': REVIEW.DEFAULT})

        self.assertNotIn('possible', self.read().get('uninstall', {}))

    def test_erledigter_merkposten_verschwindet(self):
        self.write({'install.blockingProcesses': 'OUTLOOK'})
        with io.open(self.path, encoding='utf-8') as handle:
            text = handle.read()

        self.assertNotIn('TODO', text)
        self.assertNotIn('laufen duerfen', text)

    def test_erklaerender_kommentar_bleibt(self):
        """'# geschaetzt' ist kein Merkposten und beschreibt weiterhin."""
        self.write({'install.minSpaceMB': '20000'})

        with io.open(self.path, encoding='utf-8') as handle:
            self.assertIn('# geschaetzt', handle.read())

    def test_unbekanntes_feld_wird_gemeldet_nicht_verschluckt(self):
        messages = []
        REVIEW.apply('beispiel', {'gibt.esnicht': 'x'},
                           log=messages.append)

        self.assertTrue([m for m in messages if 'Feldkatalog' in m])

    def test_unbrauchbarer_wert_wird_nicht_geschrieben(self):
        messages = []
        REVIEW.apply('beispiel', {'install.minSpaceMB': 'zwanzig'},
                           log=messages.append)

        self.assertEqual(self.read()['install']['minSpaceMB'], 200)
        self.assertTrue([m for m in messages if 'NICHT uebernommen' in m])


    def test_zeilen_werden_eine_liste(self):
        """Ein Komma im Wert bleibt, wo es ist - deshalb Zeilen."""
        self.write({'install.msiProperties':
                       'ALLUSERS=1\nINSTALLDIR="C:\\A,B"'})

        self.assertEqual(self.read()['install']['msiProperties'],
                         ['ALLUSERS=1', 'INSTALLDIR="C:\\A,B"'])

    def test_features_werden_eine_liste(self):
        self.write({'install.addLocal': 'Main, Extra'})

        self.assertEqual(self.read()['install']['addLocal'],
                         ['Main', 'Extra'])

    def test_auskommentierter_vorschlag_weicht_dem_echten_wert(self):
        """
        newproduct.py legt [uninstall] possible als auskommentierten
        Vorschlag an - auskommentiert, weil ein leerer Eintrag hier etwas
        anderes bedeutet als gar keiner. Bleibt er neben dem gesetzten
        Wert stehen, behaupten Hinweis und Wert Verschiedenes.
        """
        draft = WITH_TODO + (
            '\n[uninstall]\n'
            'command  = ""   # optional: eigene Deinstallation statt der\n'
            '                # automatisch ermittelten\n'
            '# possible = false   # setzen, wenn sich das Produkt NUR installieren\n'
            '#                    # und aktualisieren laesst.\n'
            '# note     = "Begruendung, die dann im Log steht."\n')
        self.create('beispiel', draft)

        self.write({'uninstall.possible': 'nein'})
        with io.open(self.path, encoding='utf-8') as handle:
            text = handle.read()

        self.assertIn('possible = false', text)
        self.assertNotIn('# possible', text)
        self.assertNotIn('NUR installieren', text)
        # Der Vorschlag fuer note ist ein anderer Schluessel und bleibt.
        self.assertIn('# note', text)
        self.assertIs(self.read()['uninstall']['possible'], False)


class RoundtripTest(ProductFixture):
    """
    Der Test, der die Formatierung ehrlich haelt: was collect() vorlegt,
    muss apply() unveraendert wieder annehmen. Sonst meldete jedes
    blosse Bestaetigen Aenderungen, die niemand gemacht hat - und die
    product.toml wuerde bei jedem Analysieren umgeschrieben.
    """

    def _roundtrip(self, content):
        self.create('beispiel', content)
        fields = REVIEW.collect('beispiel', {})['fields']
        unchanged = {f['key']: f['suggestion'] for f in fields}
        return REVIEW.apply('beispiel', unchanged,
                                  log=lambda _s: None)

    def test_einfaches_produkt(self):
        self.assertEqual(self._roundtrip(MSI_PRODUCT), 0)

    def test_produkt_mit_listen_und_merkposten(self):
        self.assertEqual(self._roundtrip(WITH_TODO), 0)

    def test_produkt_mit_allen_neuen_feldern(self):
        content = WITH_TODO + (
            '\n[uninstall]\n'
            'possible = false\n'
            'note     = "Von Windows verwaltet."\n')

        self.assertEqual(self._roundtrip(content), 0)

    def test_produkt_mit_installeraufruf(self):
        """
        Die Features stehen absichtlich nicht in der Reihenfolge der
        Datei, und eine Eigenschaft enthaelt ein Komma - beides darf beim
        blossen Bestaetigen nichts umschreiben.
        """
        content = MSI_PRODUCT + (
            '\n[install]\n'
            'msiProperties = ["ALLUSERS=1", "INSTALLDIR=\\"C:\\\\A,B\\""]\n'
            'addLocal      = ["Zweites", "Erstes"]\n'
            'args          = "/L*v x"\n')

        self.assertEqual(self._roundtrip(content), 0)


class InstallerCallFieldsTest(ProductFixture):
    """
    msiProperties, addLocal und args verlaengern alle drei den
    Installeraufruf, wirken aber bei verschiedenen Typen. Bei den uebrigen
    hat generate.py sie still uebergangen.
    """

    def test_msi_eigenschaften_nur_wo_die_vorlage_sie_einsetzt(self):
        self.assertEqual(REVIEW.installer_types_with('platzhalter', 'msi_properties'),
                         ('advancedmsi', 'msi'))

    def test_features_bei_msi_und_inno(self):
        fields = self.fields(self.create('beispiel', MSI_PRODUCT))

        self.assertEqual(fields['install.addLocal']['only_on_installer_type'],
                         ('advancedmsi', 'inno', 'msi'))

    def test_argumente_ueberall_wo_etwas_angehaengt_wird(self):
        installer_types = self.fields(self.create('beispiel', MSI_PRODUCT))[
            'install.args']['only_on_installer_type']

        for installer_type in ('msi', 'inno', 'nsis', 'selfextract', 'msu'):
            self.assertIn(installer_type, installer_types)
        # generic: command ist schon die ganze Zeile. files: kein Aufruf.
        self.assertNotIn('generic', installer_types)
        self.assertNotIn('files', installer_types)

    def warnings(self, content):
        check_result = REVIEW.collect(self.create('beispiel', content), {})
        return [b['text'] for b in check_result['findings']
                if b['level'] == REVIEW.WARNING]

    def test_wirkungsloser_wert_wird_gemeldet(self):
        content = MSI_PRODUCT.replace('type      = "msi"', 'type      = "nsis"') + (
            '\n[install]\nmsiProperties = ["ALLUSERS=1"]\n')

        self.assertTrue([w for w in self.warnings(content)
                         if 'msiProperties' in w and "'nsis'" in w])

    def test_leerer_wert_bleibt_unerwaehnt(self):
        """newproduct.py schreibt msiProperties = [] und args = "" in jedes Produkt."""
        content = MSI_PRODUCT.replace('type      = "msi"', 'type      = "nsis"') + (
            '\n[install]\nmsiProperties = []\nargs = ""\n')

        self.assertFalse([w for w in self.warnings(content)
                          if 'wirkt beim Installertyp' in w])

    def test_von_hand_eingetragene_kleinschreibung_ist_ein_fehler(self):
        content = MSI_PRODUCT + '\n[install]\nmsiProperties = ["allusers=1"]\n'

        self.assertTrue([f for f in self.error(self.create('beispiel', content))
                         if 'ALLUSERS' in f])


class MsiPropertyTest(unittest.TestCase):
    """Jede Regel steht fuer einen Aufruf, der baut und am Client still etwas anderes tut."""

    FIELD = REVIEW.catalog_field('install.msiProperties')

    def check(self, text):
        return REVIEW.check_field_value(self.FIELD, text)

    def test_uebliche_eintraege(self):
        self.assertEqual(self.check('ALLUSERS=1\nREBOOT=ReallySuppress'), '')

    def test_wert_mit_leerzeichen_in_anfuehrungszeichen(self):
        self.assertEqual(self.check('INSTALLDIR="C:\\Program Files\\App"'), '')

    def test_komma_im_wert_zerfaellt_nicht(self):
        self.assertEqual(REVIEW.from_text('zeilen', 'INSTALLDIR="C:\\A,B"\n\nALLUSERS=1'),
                         ['INSTALLDIR="C:\\A,B"', 'ALLUSERS=1'])

    def test_kleinbuchstaben_werden_abgelehnt(self):
        """Private Eigenschaften verwirft msiexec ohne Meldung."""
        self.assertIn('ALLUSERS', self.check('allusers=1'))

    def test_schalter_gehoert_zu_den_argumenten(self):
        self.assertIn('Zusaetzliche Argumente', self.check('/qn'))

    def test_ohne_gleichheitszeichen(self):
        self.assertIn('NAME=Wert', self.check('ALLUSERS'))

    def test_leerzeichen_ohne_anfuehrungszeichen(self):
        self.assertIn('doppelte', self.check('INSTALLDIR=C:\\Program Files\\App'))

    def test_addlocal_gehoert_ins_featurefeld(self):
        self.assertIn('Features', self.check('ADDLOCAL=Main'))

    def test_einfaches_anfuehrungszeichen_geht_nicht(self):
        self.assertTrue(self.check("NAME='x'"))


class ArgumentsTest(unittest.TestCase):
    FIELD = REVIEW.catalog_field('install.args')

    def test_eine_sorte_anfuehrungszeichen_geht(self):
        self.assertEqual(REVIEW.check_field_value(self.FIELD, '/DIR="C:\\App"'), '')

    def test_beide_sorten_werden_abgelehnt(self):
        self.assertTrue(REVIEW.check_field_value(self.FIELD, '/DIR="C:\\App" /X=\'y\''))


class PreviewCallTest(ProductFixture):
    """
    Die Zeile, die das Fenster als Vorschau zeigt. Sie muss dem
    entsprechen, was am Client ankommt - sonst ist sie schlimmer als
    keine.
    """

    def test_msi_in_der_reihenfolge_des_clients(self):
        line, message = REVIEW.preview_call(
            'msi', 'files/setup.msi', 'beispiel',
            {'install.msiProperties': 'ALLUSERS=1\nREBOOT=ReallySuppress',
             'install.addLocal': 'Main, Extra',
             'install.args': 'MYPROP=1'},
            transform='files/firma.mst')

        self.assertEqual(
            line,
            'msiexec /i "%ScriptPath%\\files\\setup.msi" /qn /norestart '
            '/l*v "%opsiLogDir%\\beispiel.installer.log" '
            'ALLUSERS=1 REBOOT=ReallySuppress ADDLOCAL=Main,Extra '
            'TRANSFORMS="%ScriptPath%\\files\\firma.mst" MYPROP=1')
        self.assertEqual(message, '')

    def test_eigene_properties_als_platzhalter(self):
        line, message = REVIEW.preview_call(
            'nsis', 'files/setup.exe', 'beispiel',
            {'install.args': '/NCRC',
             'install.property_args': '-server "{property:zabbix_server}"\n'
                                      'SOURCEIP={property:zabbix_sourceip}'})

        self.assertTrue(line.endswith(
            '/NCRC -server "<zabbix_server>" SOURCEIP=<zabbix_sourceip>'), line)
        self.assertEqual(message, '')

    def test_inno_bekommt_komponenten(self):
        line, _ = REVIEW.preview_call(
            'inno', 'files/setup.exe', 'beispiel', {'install.addLocal': 'main, help'})

        self.assertTrue(line.endswith('/COMPONENTS="main,help"'), line)

    def test_nsis_uebergeht_msi_eigenschaften(self):
        line, _ = REVIEW.preview_call(
            'nsis', 'files/setup.exe', 'beispiel',
            {'install.msiProperties': 'ALLUSERS=1', 'install.args': '/D=C:\\App'})

        self.assertEqual(line, '"%ScriptPath%\\files\\setup.exe" /S /D=C:\\App')

    def test_generic_zeigt_den_befehl(self):
        command = '"%ScriptPath%\\files\\setup.exe" /quiet'
        line, _ = REVIEW.preview_call(
            'generic', 'files/setup.exe', 'beispiel',
            {'install.command': command, 'install.args': '/wirkt-nicht'})

        self.assertEqual(line, command)

    def test_doppelter_schalter_wird_benannt(self):
        line, message = REVIEW.preview_call(
            'msi', 'files/setup.msi', 'beispiel', {'install.args': '/QN'})

        self.assertTrue(line)
        self.assertIn('/QN', message)

    def test_unbaubarer_aufruf_liefert_den_grund(self):
        line, message = REVIEW.preview_call(
            'msi', 'files/setup.msi', 'beispiel',
            {'install.msiProperties': "NAME='x'"})

        self.assertEqual(line, '')
        self.assertIn('Anfuehrungszeichen', message)

    def test_dateipaket_ruft_nichts_auf(self):
        line, message = REVIEW.preview_call('files', '', 'beispiel', {})

        self.assertEqual(line, '')
        self.assertTrue(message)

    def test_unbekannter_typ(self):
        self.assertEqual(REVIEW.preview_call('gibtesnicht', '', 'b', {})[0], '')

    def test_praefix_steht_im_lognamen(self):
        with io.open(os.path.join(REVIEW.ROOT, 'framework.toml'), 'w',
                     encoding='utf-8') as handle:
            handle.write('[products]\nprefix = "firma-"\n')

        line, _ = REVIEW.preview_call('nsis', 'files/setup.exe', 'beispiel', {})
        line, _ = REVIEW.preview_call('msi', 'files/setup.msi', 'beispiel', {})

        self.assertIn('firma-beispiel.installer.log', line)


class InnoTasksFieldTest(ProductFixture):
    """
    Das Feld Aufgaben kennt drei Zustaende. Zwei davon saehen als Liste
    gleich aus - fehlt der Eintrag, entscheidet der Installer; ist er
    leer, laeuft ausdruecklich keine Aufgabe.
    """

    ALL = ['desktopicon', 'quicklaunchicon']

    def test_umwandlung_hin_und_zurueck(self):
        default = REVIEW.TASKS_DEFAULT
        self.assertEqual(REVIEW.as_text('aufgaben', None), default)
        self.assertIsNone(REVIEW.from_text('aufgaben', default))
        self.assertIsNone(REVIEW.toml_value('aufgaben', None), 'Zeile entfernen')
        self.assertEqual(REVIEW.from_text('aufgaben', ''), [])
        self.assertEqual(REVIEW.toml_value('aufgaben', []), '[]')
        self.assertEqual(REVIEW.from_text('aufgaben', 'a, b'), ['a', 'b'])
        self.assertEqual(REVIEW.as_text('aufgaben', ['a', 'b']), 'a, b')

    def preview(self, tasks):
        line, _ = REVIEW.preview_call(
            'inno', 'files/setup.exe', 'beispiel',
            {'install.addLocal': 'core', 'install.tasks': tasks}, tasks=self.ALL)
        return line

    def test_vorschau_vorgabe_haengt_nichts_an(self):
        self.assertTrue(self.preview(REVIEW.TASKS_DEFAULT).endswith(
            '/COMPONENTS="core"'))

    def test_vorschau_auswahl(self):
        self.assertTrue(self.preview('desktopicon').endswith(
            '/COMPONENTS="core" /TASKS="desktopicon"'))

    def test_vorschau_ausdruecklich_keine(self):
        self.assertTrue(self.preview('').endswith(
            '/MERGETASKS="!desktopicon,!quicklaunchicon"'))

    def test_setup_typ(self):
        self.assertEqual(REVIEW.as_text('setuptyp', None), REVIEW.TASKS_DEFAULT)
        self.assertIsNone(REVIEW.from_text('setuptyp', REVIEW.TASKS_DEFAULT))
        self.assertEqual(REVIEW.from_text('setuptyp', 'client'), 'client')

        line, message = REVIEW.preview_call(
            'inno', 'files/setup.exe', 'beispiel', {'install.setupType': 'client'})
        self.assertTrue(line.endswith(' /TYPE=client'), line)
        self.assertEqual(message, '')

        line, message = REVIEW.preview_call(
            'inno', 'files/setup.exe', 'beispiel',
            {'install.setupType': 'client', 'install.addLocal': 'core'})
        self.assertTrue(line.endswith('/TYPE=client /COMPONENTS="core"'), line)
        self.assertIn('es gelten die Features', message)

    def test_uebernehmen_schreibt_leere_liste_und_entfernt_wieder(self):
        self.create('beispiel', '[source]\ninstaller = "files/setup.exe"\ntype = "inno"\n\n'
                                 '[install]\nexitCodesOk = [0]\n')
        REVIEW.apply('beispiel', {'install.tasks': ''}, log=lambda _z: None)
        self.assertEqual(REVIEW.load_toml('beispiel')['install']['tasks'], [])

        REVIEW.apply('beispiel', {'install.tasks': REVIEW.TASKS_DEFAULT},
                           log=lambda _z: None)
        self.assertNotIn('tasks', REVIEW.load_toml('beispiel')['install'])


class InnoFindingsTest(unittest.TestCase):
    PROBE = {
        'inno_version': '6.1.0', 'has_code': True,
        'setup_types': [{'name': 'full', 'custom': False}, {'name': 'custom', 'custom': True}],
        'features': [{'name': 'core', 'fixed': True, 'applies_win11': True},
                     {'name': 'servergui', 'applies_win11': True},
                     {'name': 'clientgui', 'applies_win11': True}],
        'tasks': [{'name': 'desktopicon', 'components': '', 'applies_win11': True},
                  {'name': 'quicklaunchicon', 'components': 'servergui',
                   'applies_win11': False}],
    }

    def texts(self, install, probe=None):
        return [t for t, _s in REVIEW.inno_findings(probe or self.PROBE, install)]

    def test_aufgabe_ohne_ihre_komponente(self):
        texts = self.texts({'addLocal': ['core', 'clientgui'], 'tasks': ['quicklaunchicon']})
        self.assertTrue(any('gehoert zur Komponente servergui' in t for t in texts), texts)
        self.assertTrue(any('unter Windows 11' in t for t in texts), texts)

    def test_feste_komponente_fehlt_in_der_auswahl(self):
        texts = self.texts({'addLocal': ['clientgui'], 'tasks': None})
        self.assertTrue(any('core' in t and 'fest' in t for t in texts), texts)

    def test_unbekannte_aufgabe_ist_ein_fehler(self):
        findings = REVIEW.inno_findings(self.PROBE, {'tasks': ['gibtsnicht']})
        self.assertIn(REVIEW.ERROR, [s for _t, s in findings])

    def test_ohne_custom_typ_wirkt_components_nicht(self):
        probe = dict(self.PROBE, setup_types=[{'name': 'full', 'custom': False}])
        texts = self.texts({'addLocal': ['core']}, probe)
        self.assertTrue(any("keinen Typ 'custom'" in t for t in texts), texts)

    def test_unbekannter_setup_typ(self):
        findings = REVIEW.inno_findings(self.PROBE, {'setupType': 'client'})
        self.assertIn(REVIEW.ERROR, [s for _t, s in findings])
        self.assertNotIn(REVIEW.ERROR,
                         [s for _t, s in REVIEW.inno_findings(self.PROBE, {'setupType': 'full'})])

    def test_neue_version_mit_anderen_optionen(self):
        old = dict(self.PROBE)
        new = dict(self.PROBE,
                   setup_types=[{'name': 'full'}, {'name': 'minimal'}],
                   tasks=[{'name': 'desktopicon'}, {'name': 'addtopath'}])
        texts = [t for t, _s in REVIEW.inno_changes(old, new, {'tasks': ['desktopicon']})]

        self.assertIn('Setup-Typen entfallen: custom', texts)
        self.assertTrue(any(t.startswith('Setup-Typen neu hinzugekommen: minimal') for t in texts))
        self.assertIn('Aufgaben entfallen: quicklaunchicon', texts)
        self.assertTrue(any('addtopath' in t and 'nennt sie nicht' in t for t in texts), texts)

    def test_unlesbare_fassung_meldet_nichts_als_entfallen(self):
        self.assertEqual(REVIEW.inno_changes({'inno_note': 'kaputt'}, self.PROBE, {}), [])
        self.assertEqual(REVIEW.inno_changes(self.PROBE, {'inno_note': 'kaputt'}, {}), [])

    def test_code_hinweis(self):
        self.assertTrue(any('[Code]' in t for t in self.texts({})))

    def test_nicht_lesbares_setup(self):
        texts = self.texts({}, {'inno_note': 'kaputt'})
        self.assertEqual(len(texts), 1)
        self.assertIn('kaputt', texts[0])


class MsiWrapperFindingTest(ProductFixture):
    """
    Das Erkennungsmuster wird bei einer MSI gegen ihren Namen geprueft. Bei
    einer Huelle um einen eingebetteten Installer war das ein Fehlalarm:
    "Mozilla Firefox 140.16.0esr x64 de" gegen "Mozilla Firefox ESR*".
    """

    TOML = ('[source]\ninstaller = "files/setup.msi"\ntype = "msi"\n\n'
            '[detect]\ndisplayName = "Mozilla Firefox ESR*"\n')
    PROBE = {'product_code': '{1294A4C5-9977-480F-9497-C0EA1E630130}',
             'product_name': 'Mozilla Firefox 140.16.0esr x64 de',
             'detected_type': 'msi', 'version': '140.16.0.0'}

    def findings(self, probe):
        self.create('beispiel', self.TOML)
        return REVIEW.collect('beispiel', probe)['findings']

    def test_gewoehnliche_msi_warnt(self):
        texts = [b['text'] for b in self.findings(dict(self.PROBE))
                 if b['level'] == REVIEW.WARNING]
        self.assertTrue(any('passt nicht mehr' in t for t in texts), texts)

    def test_huelle_warnt_nicht_sondern_erklaert(self):
        findings = self.findings(dict(self.PROBE, msi_wrapper=True))
        self.assertFalse(any('passt nicht mehr' in b['text'] for b in findings))
        self.assertTrue(any(b['level'] == REVIEW.NOTE and 'eingebetteten Installer'
                            in b['text'] for b in findings))


class VersionAlignScriptTest(unittest.TestCase):
    """
    "140.16.0.0" aus der MSI und "140.16.0" in der Programmliste sind
    dieselbe Version. Verglichen wird nach dem Auffuellen auf gleich viele
    Stellen - nie nach dem Abschneiden der vierten.
    """

    def setUp(self):
        path = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'ofw-detect.opsiinc')
        with io.open(path, encoding='utf-8') as handle:
            self.text = handle.read()

    def block(self, name):
        return self.text.split('\n[' + name + ']', 1)[1].split('\n[', 1)[0]

    def test_entscheidung_und_nachpruefung_vergleichen_aufgefuellt(self):
        for name in ('Sub_ofw_decide_by_version', 'Sub_ofw_verify_by_detect'):
            block = self.block(name)
            self.assertIn('Sub_ofw_align_versions', block, name)
            self.assertIn('if $OfwVerFound$ = $OfwVerWanted$', block, name)
            self.assertNotIn('if $FoundVersion$ = $ProductVersion$', block, name)
        self.assertIn('CompareDotSeparatedNumbers($OfwVerFound$, "<", $OfwVerWanted$)',
                      self.block('Sub_ofw_decide_by_version'))

    def test_auffuellen_nicht_abschneiden(self):
        block = self.block('Sub_ofw_align_versions')
        self.assertIn('$OfwVerFound$ + ".0"', self.block('Sub_ofw_pad_found_version'))
        self.assertIn('$OfwVerWanted$ + ".0"', self.block('Sub_ofw_pad_wanted_version'))
        self.assertIn('INT<', block)
        self.assertNotIn('takeString', block)


class EnvFieldTest(ProductFixture):
    """Das Feld Umgebungsvariablen: Text im Fenster, Tabelle in product.toml."""

    FIELD = {'kind': 'umgebung', 'label': 'Umgebungsvariablen'}

    def test_hin_und_zurueck(self):
        value = REVIEW.from_text('umgebung', 'FOO=a b\n\n BAR =x=y\n')
        self.assertEqual(value, {'FOO': 'a b', 'BAR': 'x=y'})
        self.assertEqual(REVIEW.as_text('umgebung', value), 'FOO=a b\nBAR=x=y')
        self.assertEqual(REVIEW.toml_value('umgebung', value),
                         '{ FOO = "a b", BAR = "x=y" }')
        self.assertIsNone(REVIEW.toml_value('umgebung', {}))
        self.assertEqual(REVIEW.as_text('umgebung', None), '')

    def test_toml_ist_gueltig(self):
        import tomllib
        value = {'A': 'C:\\Pfad\\x', 'B': "it's"}
        data = tomllib.loads('environment = ' + REVIEW.toml_value('umgebung', value))
        self.assertEqual(data['environment'], value)

    def test_pruefung(self):
        self.assertEqual(REVIEW.check_field_value(self.FIELD, ''), '')
        self.assertEqual(REVIEW.check_field_value(self.FIELD, 'FOO=bar'), '')
        self.assertIn('NAME=Wert', REVIEW.check_field_value(self.FIELD, 'FOO'))
        self.assertIn('zweimal', REVIEW.check_field_value(self.FIELD, 'A=1\na=2'))
        self.assertIn('Anfuehrungszeichen', REVIEW.check_field_value(self.FIELD, 'A=x"y'))
        self.assertIn('Variablenname', REVIEW.check_field_value(self.FIELD, '1A=x'))

    def test_sichtbar_nur_wo_es_wirkt(self):
        field = REVIEW.catalog_field('install.environment')
        installer_types = REVIEW.kinds_for_rule(field['only_on_rule'])
        self.assertIn('inno', installer_types)
        self.assertIn('generic', installer_types)
        for installer_type in ('msi', 'advancedmsi', 'msu', 'files'):
            self.assertNotIn(installer_type, installer_types)

    def test_vorschau(self):
        line, message = REVIEW.preview_call(
            'nsis', 'files/setup.exe', 'beispiel',
            {'install.environment': 'FOO=bar', 'install.args': '/D=C:\\x'})
        self.assertEqual(
            line,
            '"%System%\\cmd.exe" /D /S /C "set "FOO=bar" && '
            '"%ScriptPath%\\files\\setup.exe" /S /D=C:\\x"')
        self.assertEqual(message, '')

    def test_vorschau_bei_msi_nennt_den_grund(self):
        line, message = REVIEW.preview_call(
            'msi', 'files/setup.msi', 'beispiel', {'install.environment': 'FOO=bar'})
        self.assertEqual(line, '')
        self.assertIn('Dienst', message)


class AllSpecsTest(unittest.TestCase):
    """
    Stufe 1 von "product.toml vollstaendig im Panel": jeder einfache Wert,
    den generate.py liest, steht im Feldkatalog. Die Array-Tabellen
    ([[pre.registry]] usw.) sind hier bewusst nicht dabei.
    """

    EXPECTED = {
        'product.name', 'product.description', 'product.advice', 'product.icon',
        'product.priority', 'product.licenseRequired', 'product.min_os_build',
        'package.version',
        'source.type', 'source.version', 'source.url', 'source.transform',
        'detect.displayName', 'detect.exePath', 'detect.msiProductCode',
        'detect.mode', 'detect.versionCommand', 'detect.targetBuild', 'detect.kb',
        'install.command', 'install.msiProperties', 'install.setupType',
        'install.addLocal', 'install.tasks', 'install.args', 'install.property_args',
        'install.environment',
        'install.exitCodesOk', 'install.blockingProcesses',
        'install.rebootBlockingProcesses', 'install.minSpaceMB', 'install.overinstall',
        'post.services', 'post.tasks', 'post.icon_name', 'post.icon_target',
        'post.icon_working_dir', 'post.payload_target',
        'uninstall.possible', 'uninstall.note', 'uninstall.command',
        'cleanup.paths', 'cleanup.registry',
    }

    def test_alle_einfachen_werte_sind_im_katalog(self):
        tags = {REVIEW.field_id(f) for f in REVIEW.FIELDS}
        self.assertEqual(self.EXPECTED - tags, set())

    def test_argumente_aus_properties(self):
        args = self.field('install.args')
        own = self.field('install.property_args')
        self.assertIn('Argumente aus Properties', REVIEW.check_field_value(
            args, 'SERVER="{property:zabbix_server}"'))
        self.assertIn('$Name$', REVIEW.check_field_value(args, 'SERVER=$zabbix_server$'))
        self.assertEqual(REVIEW.check_field_value(
            own, 'SERVER="{property:zabbix_server}"\n-p {property:p}'), '')
        self.assertIn('keinen Platzhalter', REVIEW.check_field_value(own, '/quiet'))

    def test_erkennungswege_wie_im_bauwerkzeug(self):
        import sys
        sys.path.insert(0, REVIEW.BUILD_DIR)
        import generate
        self.assertEqual(REVIEW.DETECT_ROUTES, generate.DETECT_MODES)

    def field(self, tag):
        return REVIEW.catalog_field(tag)

    def test_prioritaet(self):
        field = self.field('product.priority')
        self.assertEqual(REVIEW.check_field_value(field, '-100'), '')
        self.assertEqual(REVIEW.check_field_value(field, ''), '')
        self.assertIn('zwischen', REVIEW.check_field_value(field, '101'))
        self.assertIn('ganze Zahl', REVIEW.check_field_value(field, 'hoch'))
        self.assertEqual(REVIEW.from_text('ganzzahl', '-5'), -5)
        self.assertEqual(REVIEW.toml_value('ganzzahl', -5), '-5')

    def test_exitcodes(self):
        field = self.field('install.exitCodesOk')
        self.assertEqual(REVIEW.check_field_value(field, '0, 3010, -1'), '')
        self.assertIn('keine ganze Zahl', REVIEW.check_field_value(field, '0, x'))
        value = REVIEW.from_text('zahlenliste', '0, 3010')
        self.assertEqual(value, [0, 3010])
        self.assertEqual(REVIEW.toml_value('zahlenliste', value), '[0, 3010]')
        self.assertEqual(REVIEW.as_text('zahlenliste', value), '0, 3010')
        # Leer: der Eintrag entfaellt, es gilt die Vorgabe des Bauwerkzeugs.
        self.assertIsNone(REVIEW.toml_value('zahlenliste', REVIEW.from_text('zahlenliste', '')))

    def test_formen(self):
        guid = self.field('detect.msiProductCode')
        self.assertEqual(REVIEW.check_field_value(
            guid, '{1294A4C5-9977-480F-9497-C0EA1E630130}'), '')
        self.assertIn('Form', REVIEW.check_field_value(guid, '1294A4C5'))
        build = self.field('product.min_os_build')
        self.assertEqual(REVIEW.check_field_value(build, '26100.4061'), '')
        self.assertIn('Buildnummer', REVIEW.check_field_value(build, '24H2'))
        url = self.field('source.url')
        self.assertIn('https://', REVIEW.check_field_value(url, 'ftp://x'))
        mode = self.field('detect.mode')
        self.assertEqual(REVIEW.check_field_value(mode, 'kb'), '')
        self.assertEqual(REVIEW.check_field_value(mode, ''), '')
        self.assertIn('Moeglichkeiten', REVIEW.check_field_value(mode, 'registry'))

    def test_sichtbarkeit_aus_der_typtabelle(self):
        installer_types = lambda k: REVIEW.kinds_for_rule(self.field(k)['only_on_rule'])
        self.assertEqual(installer_types('source.transform'), ('msi',))
        self.assertIn('advancedmsi', installer_types('detect.msiProductCode'))
        self.assertNotIn('inno', installer_types('detect.msiProductCode'))
        self.assertNotIn('files', installer_types('source.url'))


class MultilineTest(unittest.TestCase):
    """set_value() ersetzt einen \"\"\"...\"\"\"-Block als Ganzes."""

    TOML = (
        '# Kopf\n'
        '[product]\n'
        'id     = "x"\n'
        'advice = """Erste Zeile.\n'
        'Zweite [nicht] Zeile."""\n'
        'priority = 0   # Kommentar\n'
        '\n'
        '[[post.registry]]\n'
        'key = "HKEY_LOCAL_MACHINE\\\\SOFTWARE\\\\X"\n'
        'name = "a"\n'
        'value = "1"\n'
    )

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._folder.name, 'product.toml')
        with io.open(self.path, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(self.TOML)

    def tearDown(self):
        self._folder.cleanup()

    def read(self):
        import tomllib
        with io.open(self.path, encoding='utf-8') as handle:
            text = handle.read()
        return text, tomllib.loads(text)

    def test_mehrzeilig_ersetzen(self):
        new = 'Neu mit "Anfuehrung" und C:\\Pfad\nzweite Zeile\ndritte'
        REVIEW.set_value(self.path, 'product', 'advice', new, 'mehrzeilig')
        text, data = self.read()
        self.assertEqual(data['product']['advice'], new)
        self.assertEqual(data['product']['priority'], 0)
        self.assertIn('priority = 0   # Kommentar', text)
        self.assertNotIn('Zweite [nicht] Zeile', text)
        self.assertTrue(text.startswith('# Kopf\n[product]\nid     = "x"\nadvice = """'))

    def test_einzeilig_und_wieder_mehrzeilig(self):
        REVIEW.set_value(self.path, 'product', 'advice', 'kurz', 'mehrzeilig')
        text, data = self.read()
        self.assertEqual(data['product']['advice'], 'kurz')
        self.assertIn('advice = "kurz"\n', text)
        REVIEW.set_value(self.path, 'product', 'advice', 'a\nb', 'mehrzeilig')
        _text, data = self.read()
        self.assertEqual(data['product']['advice'], 'a\nb')

    def test_entfernen(self):
        REVIEW.set_value(self.path, 'product', 'advice', '', 'ganzzahl')
        text, data = self.read()
        self.assertNotIn('advice', data['product'])
        self.assertNotIn('Zeile', text)

    def test_nicht_endender_text(self):
        with io.open(self.path, 'w', encoding='utf-8') as handle:
            handle.write('[product]\nadvice = """offen\n')
        with self.assertRaises(REVIEW.ReviewError):
            REVIEW.set_value(self.path, 'product', 'advice', 'x', 'mehrzeilig')

    def test_post_nach_array_tabellen_anlegen(self):
        """[post] fehlt, [[post.registry]] steht schon da - bleibt gueltig."""
        REVIEW.set_value(self.path, 'post', 'services', ['Dienst'], 'liste')
        _text, data = self.read()
        self.assertEqual(data['post']['services'], ['Dienst'])
        self.assertEqual(data['post']['registry'][0]['name'], 'a')


class PackageVersionSuggestionTest(ProductFixture):
    TOML = ('[product]\nid = "beispiel"\n\n[package]\nversion = 6\n\n'
            '[source]\ninstaller = "files/setup.msi"\ntype = "msi"\n')

    def check_result(self, old, new):
        self.create('beispiel', self.TOML)
        check_result = REVIEW.collect('beispiel', new, old)
        fields = {f['key']: f for f in check_result['fields']}
        return fields['package.version'], [b['text'] for b in check_result['findings']]

    def test_neue_version_schlaegt_1_vor(self):
        field, findings = self.check_result({'version': '140.16.0.0'}, {'version': '140.17.0.0'})
        self.assertEqual((field['previous'], field['suggestion']), ('6', '1'))
        self.assertTrue(any('beginnt wieder bei 1' in b for b in findings), findings)

    def test_gleiche_version_bleibt(self):
        field, _ = self.check_result({'version': '140.16.0.0'}, {'version': '140.16.0.0'})
        self.assertEqual(field['suggestion'], '6')

    def test_ohne_vorigen_stand_nichts(self):
        field, _ = self.check_result({}, {'version': '140.17.0.0'})
        self.assertEqual(field['suggestion'], '6')


BLOCK_PRODUCT = r"""[product]
id   = "beispiel"
name = "Beispiel"

[install]
args = ""

[[pre.registry]]
key   = "HKEY_LOCAL_MACHINE\\SOFTWARE\\Policies\\Demo"
name  = "Eins"
type  = "dword"
value = 1          # Kommentar bleibt

# Erklaerung zum zweiten Eintrag
[[pre.registry]]
key   = "HKEY_LOCAL_MACHINE\\SOFTWARE\\Policies\\Demo"
name  = "Zwei"
type  = "dword"
value = "2"

[post]
services = []

# Richtlinie
[[post.registry]]
key   = "HKEY_LOCAL_MACHINE\\SOFTWARE\\Policies\\Demo"
name  = "Drei"
type  = "string"
value = "a b"

[cleanup]
paths = []

"""


class BlocksTest(ProductFixture):
    """
    Stufe 2: die Array-Tabellen im Fenster bearbeiten. Unveraendertes
    bleibt Zeichen fuer Zeichen stehen - geprueft am Text, nicht nur am
    gelesenen TOML.
    """

    def setUp(self):
        super().setUp()
        self.create('beispiel', BLOCK_PRODUCT)

    def text(self):
        with io.open(os.path.join(REVIEW.ROOT, 'products', 'beispiel', 'product.toml'),
                     encoding='utf-8') as handle:
            return handle.read()

    def blocks(self, name):
        return [dict(e, **{REVIEW.ORIGIN: i}) for i, e in
                enumerate(REVIEW.load_blocks(REVIEW.load_toml('beispiel'))[name])]

    def write(self, name, entries):
        return REVIEW.set_blocks('beispiel', name, entries, log=lambda _z: None)

    def test_katalog_passt_zum_bauwerkzeug(self):
        import sys
        sys.path.insert(0, REVIEW.BUILD_DIR)
        import generate
        registry = REVIEW.block_def('pre.registry')['specs']
        self.assertEqual({a['key'] for a in registry}, generate.REGISTRY_SPECS)
        installer_types = next(a for a in registry if a['key'] == 'type')['values']
        self.assertEqual(set(installer_types), set(generate.REGISTRY_VALUE_TYPES))
        command = REVIEW.block_def('post.command')['specs']
        self.assertEqual({a['key'] for a in command}, generate.COMMAND_SPECS)
        own = REVIEW.block_def('property')['specs']
        self.assertEqual({a['key'] for a in own}, generate.PROPERTY_SPECS)
        for block in REVIEW.BLOCKS:
            self.assertIn(block['group'], REVIEW.GROUPS, block['name'])

    def test_unveraendert_nichts_geschrieben(self):
        before = self.text()
        for block in REVIEW.BLOCKS:
            self.assertFalse(self.write(block['name'], self.blocks(block['name'])))
        self.assertEqual(self.text(), before)

    def test_eine_angabe_aendern_laesst_den_rest_stehen(self):
        before = self.text()
        items = self.blocks('pre.registry')
        texts = REVIEW.block_texts('pre.registry', items[0])
        texts['value'] = '5'
        items[0] = dict(REVIEW.block_from_texts('pre.registry', texts, items[0]),
                        **{REVIEW.ORIGIN: 0})
        self.assertTrue(self.write('pre.registry', items))

        self.assertEqual(self.text(), before.replace(
            'value = 1          # Kommentar bleibt', 'value = "5"        # Kommentar bleibt'))

    def test_unveraenderter_text_behaelt_den_datentyp(self):
        items = self.blocks('pre.registry')
        texts = REVIEW.block_texts('pre.registry', items[0])
        self.assertEqual(REVIEW.block_from_texts('pre.registry', texts, items[0])['value'], 1)

    def test_entfernen_nimmt_den_kommentar_darueber_mit(self):
        self.write('pre.registry', self.blocks('pre.registry')[:1])
        text = self.text()
        self.assertNotIn('Erklaerung zum zweiten Eintrag', text)
        self.assertNotIn('"Zwei"', text)
        self.assertIn('# Richtlinie', text)
        self.assertEqual(len(tomllib.loads(text)['pre']['registry']), 1)

    def test_umsortieren(self):
        items = self.blocks('pre.registry')
        items.reverse()
        self.write('pre.registry', items)
        names = [e['name'] for e in tomllib.loads(self.text())['pre']['registry']]
        self.assertEqual(names, ['Zwei', 'Eins'])
        self.assertLess(self.text().index('# Erklaerung'), self.text().index('"Eins"'))

    def test_neue_blockart_an_der_richtigen_stelle(self):
        command = REVIEW.block_from_texts('post.command', {
            'name': 'Aufraeumen', 'run': 'Remove-Item "C:\\a b\\x"\n$x = \'y\'',
            'on_error': 'warn', 'when': 'always'})
        self.assertEqual(REVIEW.check_block('post.command', [command]), '')
        self.write('post.command', [command])

        text = self.text()
        self.assertLess(text.index('[[post.command]]'), text.index('[cleanup]'))
        read = tomllib.loads(text)['post']['command'][0]
        self.assertEqual(read['run'], 'Remove-Item "C:\\a b\\x"\n$x = \'y\'\n')
        self.assertIn("run      = " + "'" * 3, text)

    def test_befehl_mit_drei_hochkommas(self):
        command = REVIEW.block_from_texts('pre.command', {
            'name': 'Hier', 'run': "$t = @'\n" + "'" * 3 + "\n'@\nWrite-Output \"\"\"x\"\"\""})
        self.write('pre.command', [command])
        read = tomllib.loads(self.text())['pre']['command'][0]['run']
        self.assertEqual(read, command['run'])

    def test_property_mit_auswahl(self):
        prop = REVIEW.block_from_texts('property', {
            'name': 'tls', 'type': 'unicode', 'description': 'TLS',
            'values': 'unencrypted\npsk\ncert', 'default': 'psk',
            'multivalue': 'nein', 'editable': 'nein', 'required': ''})
        self.assertEqual(prop, {'name': 'tls', 'type': 'unicode', 'description': 'TLS',
                                'values': ['unencrypted', 'psk', 'cert'],
                                'default': 'psk', 'multivalue': False,
                                'editable': False})
        self.assertEqual(REVIEW.check_block('property', [prop]), '')
        self.write('property', [prop])
        text = self.text()
        self.assertEqual(tomllib.loads(text)['property'], [prop])
        self.assertLess(text.index('[[property]]'), text.index('[install]'))

    def test_pruefung_wie_beim_bauen(self):
        wrong = REVIEW.block_from_texts('pre.registry', {
            'key': 'HKEY_CURRENT_USER\\Software\\X', 'name': 'a', 'type': 'string',
            'value': 'b'})
        self.assertIn('HKEY_CURRENT_USER', REVIEW.check_block('pre.registry', [wrong]))
        without = REVIEW.block_from_texts('pre.command', {'name': 'x', 'run': ''})
        self.assertIn('PowerShell fehlt', REVIEW.check_block('pre.command', [without]))
        duplicate = [{'name': 'a', 'type': 'unicode'}, {'name': 'a', 'type': 'unicode'}]
        self.assertIn('mehrfach', REVIEW.check_block('property', duplicate))

    def test_property_args_gegen_die_properties(self):
        error = REVIEW.check_blocks(
            {'property': [{'name': 'da', 'type': 'unicode'}]},
            {'install.property_args': 'A={property:da}\nB={property:weg}'})
        self.assertEqual(len(error), 1)
        self.assertIn("'weg'", error[0])

    def test_ungueltiges_ergebnis_wird_nicht_geschrieben(self):
        before = self.text()
        with self.assertRaises(REVIEW.ReviewError):
            self.write('pre.registry', [{'key': float('nan')}])
        self.assertEqual(self.text(), before)

    def test_schreibe_aenderungen_nimmt_bloecke_und_felder(self):
        prop = {'name': 'server', 'type': 'unicode', 'description': 'S', 'default': ''}
        REVIEW.write_changes('beispiel', {
            REVIEW.BLOCKS_KEY: {'property': [prop]},
            'install.args': '/quiet'}, log=lambda _z: None)
        read = tomllib.loads(self.text())
        self.assertEqual(read['property'], [prop])
        self.assertEqual(read['install']['args'], '/quiet')

    def test_sammle_liefert_die_bloecke(self):
        check_result = REVIEW.collect('beispiel', {})
        self.assertEqual([e['name'] for e in check_result['blocks']['pre.registry']],
                         ['Eins', 'Zwei'])
        self.assertEqual(check_result['blocks']['payload'], [])


class RuntimeComponentsTest(unittest.TestCase):
    """
    Die Vorschau bildet nach, was ofw-install.opsiinc am Client an den
    festen Aufruf haengt. Kommt ein Bestandteil in runtime_args hinzu,
    muessen es beide Seiten kennen - sonst zeigt die Vorschau etwas
    anderes als der Client tut.
    """

    def test_client_und_vorschau_kennen_dieselben_bestandteile(self):
        components = set()
        for installer_type in REVIEW.known_installer_types():
            components.update(REVIEW.type_spec(installer_type).get('runtime_args', ()))
        root = os.path.join(os.path.dirname(__file__), '..')
        with io.open(os.path.join(root, 'common', 'CLIENT_DATA',
                                  'ofw-install.opsiinc'), encoding='utf-8') as handle:
            client = handle.read()
        with io.open(MODULE_PATH, encoding='utf-8') as handle:
            preview = handle.read()

        self.assertTrue(components)
        for part in components:
            self.assertIn('"%ofwslot%" = "' + part + '"', client, part)
            self.assertIn('slot == "' + part + '"', preview, part)


class RepeatedClientFindingTest(unittest.TestCase):
    @staticmethod
    def read(name):
        path = os.path.join(os.path.dirname(__file__), '..', 'common',
                            'CLIENT_DATA', name)
        with io.open(path, encoding='utf-8') as handle:
            return handle.read()

    @staticmethod
    def block(text, section):
        return text.split('\n[' + section + ']', 1)[1].split('\n[', 1)[0]

    def test_b1_versionsabweichung_macht_die_verifikation_fatal(self):
        block = self.block(self.read('ofw-detect.opsiinc'),
                           'Sub_ofw_verify_by_detect')
        mismatch = block.split(
            'if $OfwVerFound$ = $OfwVerWanted$', 1)[1]
        mismatch = mismatch.split('\n\t\tendif', 1)[0]
        self.assertIn('Set $OfwFailMsg$', mismatch)
        self.assertIn('Sub_ofw_fail', mismatch)
        self.assertNotIn('LogWarning "ofw: Nach der Installation', mismatch)

    def test_b2_blockierter_oder_unterdrueckter_neustart_bleibt_fehler(self):
        block = self.block(self.read('ofw-core.opsiinc'), 'Sub_ofw_finish')
        blocked = block.split(
            'if not($RebootBlockedBy$ = "")', 1)[1].split(
                'else\n\t\tif $PropRebootPolicy$', 1)[0]
        suppressed = block.split(
            'if $PropRebootPolicy$ = "suppress"', 1)[1].split(
                'else\n\t\t\tcomment "Neustart', 1)[0]
        self.assertIn('Sub_ofw_fail', blocked)
        self.assertIn('Sub_ofw_fail', suppressed)

    def test_b3_payload_kopierfehler_werden_vor_der_verifikation_bereitgestellt(self):
        text = self.read('ofw-post.opsiinc')
        copy_block = self.block(text, 'Sub_ofw_copy_payload')
        self.assertIn('Sub_ofw_prepare_payload', copy_block)
        self.assertIn('Sub_ofw_verify_payload', copy_block)

        prepare = self.block(text, 'Sub_ofw_prepare_payload')
        self.assertIn('Set $OfwList$', prepare)
        self.assertIn('Sub_ofw_prepare_one_payload_file', prepare)
        prepare_one = self.block(text, 'Sub_ofw_prepare_one_payload_file')
        self.assertIn('delete -f', prepare_one)

        setup = self.read('setup.opsiscript')
        self.assertIn('Sub_ofw_post_install\nendif', setup)
        self.assertIn('Sub_ofw_verify_payload', setup)

    def test_b5_marker_bindung_unterscheidet_pending_failed_und_neuen_zielstand(self):
        marker = self.block(self.read('ofw-core.opsiinc'),
                            'Registry_ofw_write_marker')
        staged = self.block(self.read('ofw-detect.opsiinc'),
                            'Sub_ofw_decide_staged')
        verify = self.block(self.read('ofw-detect.opsiinc'),
                            'Sub_ofw_verify_after_reboot')
        self.assertIn('TargetBuild', marker)
        self.assertIn('TargetKb', marker)
        self.assertIn('TargetPackage', marker)
        self.assertIn('StageTargetMismatch', staged)
        self.assertIn('Set $Stage$ = "failed"', verify)
        self.assertIn('Registry_ofw_write_stage', verify)

    def test_b4_cleanup_laeuft_nach_erfolgreicher_deinstallation_nur(self):
        text = self.read('uninstall.opsiscript')
        position = text.index('Sub_ofw_cleanup')
        preceding = text[max(0, text.rfind('\n', 0, position) - 120):position]
        self.assertIn('if ($OfwFailed$ = "false") and ($OfwSkipped$ = "false")',
                      preceding)
        self.assertIn('Sub_ofw_cleanup', text[position:text.index(
            'Sub_ofw_finish', position)])

    def test_b6_mehrere_displayname_treffer_machen_die_erkennung_fatal(self):
        text = self.read('ofw-detect.opsiinc')
        probe = self.block(text, 'Sub_ofw_probe_uninstall_entry')
        finish = self.block(text, 'Sub_ofw_finish_uninstall_candidates')
        self.assertIn('Sub_ofw_collect_uninstall_candidate', probe)
        self.assertIn('$OfwCandidateCount$', finish)
        self.assertIn('INT> "1"', finish)
        self.assertIn('Mehrere passende Uninstall-Eintraege', finish)
        self.assertIn('Sub_ofw_fail', finish)

    def test_b12_msi_productcode_liest_64bit_und_32bit(self):
        text = self.read('ofw-detect.opsiinc')
        self.assertIn('WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall',
                      text)
        self.assertIn('RegKeyExists($OfwCurrentKey$, "32bit")', text)
        self.assertIn('GetRegistryStringValue32', text)


class DellBiosScriptTest(unittest.TestCase):
    """
    Der Ablauf eines BIOS-Updates in den opsi-Skripten. Auf einem echten
    Geraet ist er noch nicht gelaufen; diese Tests halten fest, was die
    Skripte tun sollen, damit es beim Umbauen nicht verloren geht.
    """

    @staticmethod
    def read(name):
        path = os.path.join(os.path.dirname(__file__), '..', 'common',
                            'CLIENT_DATA', name)
        with io.open(path, encoding='utf-8') as handle:
            return handle.read()

    @staticmethod
    def block(text, section):
        return text.split('[' + section + ']', 1)[1].split('\n[', 1)[0]

    def test_erkennung_liest_die_laufende_firmware(self):
        block = self.block(self.read('ofw-detect.opsiinc'), 'Sub_ofw_detect_bios')

        self.assertIn('SMBIOSBIOSVersion', block)

    def test_vergleich_enthaelt_keine_fremden_opsi_variablen(self):
        """
        powershellCall schreibt eine Sektion, und darin ersetzt
        opsi-script alles der Form $Name$. Erlaubt sind nur die
        Variablen, die bewusst eingesetzt werden.
        """
        block = self.block(self.read('ofw-detect.opsiinc'),
                           'Sub_ofw_compare_bios_version')
        found = set(__import__('re').findall(r'\$\w+\$', block))

        self.assertTrue(found <= {'$BiosCompare$', '$FoundVersion$',
                                     '$ProductVersion$'}, found)

    def test_kein_zweiter_neustart_fuer_firmware(self):
        """Die Windows-Merker sagen ueber eine Firmware nichts."""
        block = self.block(self.read('ofw-detect.opsiinc'),
                           'Sub_ofw_verify_after_reboot')

        self.assertIn('if $DetectMode$ = "bios"\n\t\tSet $OfwTmp$ = "false"\n'
                      '\tendif\n\tif ($OfwTmp$ = "true") and ($StageAttempt$ = "1")',
                      block)

    def test_vorbedingungen(self):
        text = self.read('ofw-core.opsiinc')
        block = self.block(text, 'Sub_ofw_preflight_dell')

        for part in ('Manufacturer', 'Win32_Battery', 'PowerOnline',
                     'ProtectionStatus'):
            self.assertIn(part, block)
        # Nicht in der zweiten Stufe: dort wird nur nachgeprueft.
        self.assertIn('($InstallerType$ = "delldup") and not($Stage$ = '
                      '"awaiting-reboot")', text)

    def test_kennwortfehler_wird_erklaert(self):
        self.assertIn('if $ExitCode$ = "7"', self.read('ofw-core.opsiinc'))

    def test_nichts_zu_tun_startet_nicht_neu(self):
        """Code 3 hiess vorher: Neustart und eine Nachpruefung, die scheitert."""
        self.assertIn('($VerifyAfterReboot$ = "true") and ($ExitNothingToDo$ = "false")',
                      self.read('ofw-install.opsiinc'))

    def test_neue_variablen_sind_deklariert(self):
        text = self.read('declarations.opsiinc')

        for name in ('$BiosCompare$', '$ExitNothingToDo$'):
            self.assertIn('DefVar ' + name, text)


class VersionFromTheFileNamesTest(ProductFixture):
    """
    Der Name, unter dem der Hersteller die Datei ausliefert, als letzter
    Anhaltspunkt fuer die Version.

    Im Repository heisst die Datei ueber alle Versionen gleich. Gibt sie
    selbst nichts Brauchbares her - ein selbstentpackender Rahmen nennt
    die Version des Rahmens -, war die Version bisher von Hand
    nachzutragen. probe.py legt jetzt einen Vorschlag daneben; hier
    entscheidet sich, wann er auftritt und wann nicht.
    """

    EXE = '''[product]
id   = "beispiel"
name = "Beispiel"

[source]
installer = "files/beispiel-x64.exe"
type      = "generic"
version   = ""

[install]
command = "setup.exe /S"

[detect]
displayName = "Beispiel*"
'''

    FRAME = {
        'version': '18.05',
        'version_trusted': False,
        'version_note': 'Die Datei ist ein selbstentpackender Rahmen.',
        'detected_type': 'generic',
    }

    def check(self, probe, toml=None):
        self.create('beispiel', toml or self.EXE)
        check_result = REVIEW.collect('beispiel', probe, new_created=False)
        fields = {f['key']: f for f in check_result['fields']}
        return fields['source.version'], check_result['findings']

    def texts(self, findings, level):
        return [b['text'] for b in findings if b['level'] == level]

    def test_feld_wird_vorbelegt_wenn_die_datei_nichts_hergibt(self):
        probe = dict(self.FRAME,
                     version_from_name='140.14.0',
                     version_from_name_source='Dateiname Firefox Setup 140.14.0.msi')

        field, findings = self.check(probe)

        self.assertEqual(field['previous'], '')
        self.assertEqual(field['suggestion'], '140.14.0')
        error = ' '.join(self.texts(findings, REVIEW.ERROR))
        self.assertIn('140.14.0', error)
        self.assertIn('Firefox Setup 140.14.0.msi', error)
        self.assertIn('pruefen', error)

    def test_ohne_vorschlag_bleibt_der_bisherige_text(self):
        """
        Nicht jeder Name traegt eine Version - "vc_redist.x64.exe" etwa.
        Dann bleibt es beim Hinweis, den Wert einzutragen.
        """
        probe = dict(self.FRAME, version_from_name='', version_from_name_source='')

        field, findings = self.check(probe)

        self.assertEqual(field['suggestion'], '')
        error = ' '.join(self.texts(findings, REVIEW.ERROR))
        self.assertIn('nicht verwendbar', error)
        self.assertIn('im Feld Version eintragen', error)

    def test_steht_schon_eine_version_da_wird_nichts_ueberschrieben(self):
        """
        Wer die Version einmal von Hand nachgetragen hat, soll sie beim
        naechsten Analysieren nicht gegen einen Vorschlag tauschen.
        """
        toml = self.EXE.replace('version   = ""', 'version   = "140.3.0"')
        probe = dict(self.FRAME,
                     version_from_name='140.14.0',
                     version_from_name_source='Dateiname Firefox Setup 140.14.0.msi')

        field, _findings = self.check(probe, toml)

        self.assertEqual(field['previous'], '140.3.0')
        self.assertEqual(field['suggestion'], '140.3.0')

    def test_die_lesbare_version_bleibt_unangetastet(self):
        """
        Der Regelfall: die Datei antwortet. Dann bleibt das Feld leer -
        leer heisst "Wert aus der Datei", und das soll es auch bleiben.
        """
        probe = {'version': '8.9.8', 'version_trusted': True, 'version_note': '',
                 'detected_type': 'generic', 'version_from_name': '8.9.8',
                 'version_from_name_source': 'Dateiname npp.8.9.8.Installer.x64.msi'}

        field, findings = self.check(probe)

        self.assertEqual(field['suggestion'], '')
        self.assertEqual(self.texts(findings, REVIEW.WARNING), [])

    def test_widerspruch_zwischen_datei_und_name(self):
        """
        Der Anlass: in products/python3-13 zeigte die Download-Adresse
        auf die 3.14.7. Die Datei war die richtige, die Adresse nicht -
        beim naechsten Laden waere das falsche Programm gekommen.
        """
        probe = {'version': '3.13.15150.0', 'version_trusted': True,
                 'version_note': '', 'detected_type': 'generic',
                 'version_from_name': '3.14.7',
                 'version_from_name_source': 'Dateiname python-3.14.7-amd64.exe'}

        _field, findings = self.check(probe)

        warning = ' '.join(self.texts(findings, REVIEW.WARNING))
        self.assertIn('3.13.15150.0', warning)
        self.assertIn('3.14.7', warning)
        self.assertIn('Adresse', warning)

    def test_verschieden_genau_geschrieben_ist_kein_widerspruch(self):
        """
        Die MSI nennt vier Stellen, der Hersteller zwei: "26.03" und
        "26.03.00.0" sind dieselbe Fassung. Eine Meldung darueber stuende
        bei fast jedem Produkt und waere reines Rauschen.
        """
        for file, name in (('26.03.00.0', '26.03'),
                            ('21.0.12.101', '21.0.12.1'),
                            ('0.85.0.0', '0.85')):
            with self.subTest(file=file):
                probe = {'version': file, 'version_trusted': True,
                         'version_note': '', 'detected_type': 'generic',
                         'version_from_name': name,
                         'version_from_name_source': 'Pfad /' + name + '/'}

                _field, findings = self.check(probe)

                self.assertEqual(self.texts(findings, REVIEW.WARNING), [])

    def test_windows_update_bekommt_keinen_vorschlag(self):
        """
        Ein Windows-Update hat keine Version - eingetragen wird das
        Erscheinungsdatum. Ein Wert aus dem Dateinamen waere dort immer
        falsch: "windows11.0-kb..." ist das Betriebssystem.
        """
        toml = self.EXE.replace('type      = "generic"', 'type      = "msu"')
        probe = {'version': '', 'version_trusted': False,
                 'version_note': 'Ein Windows-Update traegt keine Version.',
                 'detected_type': 'msu', 'version_from_name': '11.0',
                 'version_from_name_source': 'Dateiname windows11.0-kb5121003-x64.msu'}

        field, findings = self.check(probe, toml)

        self.assertEqual(field['suggestion'], '')
        error = ' '.join(self.texts(findings, REVIEW.ERROR))
        self.assertIn('Erscheinungsdatum', error)
        self.assertNotIn('11.0', error)


class DellBiosTemplateTest(unittest.TestCase):
    """Was newproduct.py fuer ein Dell Update Package vorschreibt."""

    def setUp(self):
        import sys
        import tomllib
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'bin', 'win'))
        import newproduct
        text = newproduct.render_toml(
            'dell-test', {'detected_type': 'delldup', 'version': '5.2.1',
                          'version_trusted': True, 'size': 1000},
            'dell-test-x64.exe', '', [])
        self.cfg = tomllib.loads(text)

    def test_version_bleibt_leer(self):
        """Die Version aus der Datei ist die des Update-Rahmens."""
        self.assertEqual(self.cfg['source']['version'], '')

    def test_keine_windows_installer_codes(self):
        self.assertEqual(self.cfg['install']['exitCodesOk'], [0])

    def test_neustart_ueber_die_property(self):
        self.assertEqual(self.cfg['property_defaults']['reboot_policy'], 'allow')
        self.assertIn('rebootBlockingProcesses', self.cfg['install'])


class ScaleFactorTest(unittest.TestCase):
    """
    Der Bruch, mit dem Tk ein Symbol genau auf 160x160 bringt.

    Rein rechnerisch und deshalb ohne Tk testbar - das ist der Grund,
    warum die Funktion in review.py steht und nicht im Panel.
    """

    def test_uebliche_symbolgroessen(self):
        from fractions import Fraction
        for edge, expected in ((512, Fraction(5, 16)),
                                (1024, Fraction(5, 32)),
                                (300, Fraction(8, 15)),
                                (320, Fraction(1, 2)),
                                (256, Fraction(5, 8))):
            self.assertEqual(REVIEW.scale_factor(edge), expected, edge)

    def test_der_bruch_trifft_genau(self):
        """Kein Rundungsrest: kante mal Bruch ergibt exakt die Zielkante."""
        target = REVIEW.icon_edge()
        for edge in (512, 1024, 300, 320, 256, 200):
            factor = REVIEW.scale_factor(edge)

            self.assertEqual(edge * factor, target, edge)

    def test_passende_groesse_wird_nicht_angefasst(self):
        self.assertIsNone(REVIEW.scale_factor(REVIEW.icon_edge()))

    def test_kleinere_bilder_werden_nicht_aufgeblasen(self):
        """Vergroessern durch Punktabtastung saehe klobig aus."""
        self.assertIsNone(REVIEW.scale_factor(128))
        self.assertIsNone(REVIEW.scale_factor(100))

    def test_krumme_kantenlaenge_wird_abgelehnt(self):
        """
        Der Test, der die Explosion des Zwischenbildes verhindert. Bei
        161 waere der Bruch 160/161 - Tk muesste erst auf 25 760 Punkte
        hochzoomen, ueber 600 Megapunkte fuer ein Symbol.
        """
        self.assertIsNone(REVIEW.scale_factor(161))
        self.assertIsNone(REVIEW.scale_factor(337))

    def test_das_zwischenbild_bleibt_im_rahmen(self):
        """Was durchkommt, muss auch bezahlbar sein."""
        for edge in range(161, 4200):
            factor = REVIEW.scale_factor(edge)
            if factor is None:
                continue

            self.assertLessEqual(edge * factor.numerator,
                                 REVIEW.MAX_INTERMEDIATE_EDGE, edge)


class ImageFieldTest(unittest.TestCase):
    def test_das_bild_steht_im_katalog(self):
        field = REVIEW.catalog_field('product.icon')

        self.assertIsNotNone(field)
        self.assertEqual(field['kind'], 'datei')
        self.assertEqual(field['group'], 'Produkt')

    def test_endungen_kommen_aus_der_typtabelle(self):
        """Keine zweite Liste - die stand hier schon einmal doppelt."""
        self.assertIn('.png', REVIEW.icon_extensions())
        self.assertIn('.bmp', REVIEW.icon_extensions())

    def test_erlaubte_endungen_werden_angenommen(self):
        field = {'kind': 'datei', 'label': 'Bild'}
        for name in ('icon.png', 'logo.BMP', 'x.jpeg', ''):
            self.assertEqual(REVIEW.check_field_value(field, name), '', name)

    def test_falsche_endung_wird_abgelehnt(self):
        field = {'kind': 'datei', 'label': 'Bild'}
        message = REVIEW.check_field_value(field, 'icon.ico')

        self.assertIn('.ico', message)
        self.assertIn('.png', message)


if __name__ == '__main__':
    unittest.main()
