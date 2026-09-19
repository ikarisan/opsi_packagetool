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
        pfad = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'ofw-core.opsiinc')
        with io.open(pfad, encoding='utf-8') as handle:
            text = handle.read()
        self.text = text
        self.block = text.split('\n[Sub_ofw_dump_installer_log]', 1)[1].split('\n[', 1)[0]
        self.zeile = text.split('\n[Sub_ofw_dump_one_log_line]', 1)[1].split('\n[', 1)[0]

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
        self.assertIn('takeString("%ofwidx%", $OfwLogLines$)', self.zeile)
        self.assertNotIn('"%ofwidx%"  |', self.zeile)

    def test_liste_ist_deklariert(self):
        pfad = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'declarations.opsiinc')
        with io.open(pfad, encoding='utf-8') as handle:
            self.assertIn('DefStringList $OfwLogLines$', handle.read())


class TypenMitTest(unittest.TestCase):
    def test_findet_die_typen_mit_buildnummern_erkennung(self):
        self.assertEqual(REVIEW.typen_mit('detect_mode', 'osbuild'), ('msu',))

    def test_unbekannte_eigenschaft_liefert_nichts(self):
        self.assertEqual(REVIEW.typen_mit('gibtesnicht', 'egal'), ())


class OsBuildErkennungTest(unittest.TestCase):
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
        pfad = os.path.join(
            os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
            'ofw-detect.opsiinc'
        )
        with io.open(pfad, encoding='utf-8') as handle:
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
        stelle = self.block.index('LCUVer hat eine unerwartete Form')
        davor = self.block[:stelle]
        self.assertNotIn('Set $LcuVersion$ = ""', davor.rsplit('endif', 1)[-1])


class KbErkennungTest(unittest.TestCase):
    """
    Sub_ofw_detect_kb: ob eine KB-Nummer als Paket installiert ist.

    Anlass: zwei getrennte Abfragen (Installed, Superseded), die je eine
    Anzahl lieferten. Scheiterte die erste und lieferte die zweite "0",
    galt das Update als installiert und wurde uebersprungen - ohne dass
    etwas festgestellt war. Ausserdem lief Get-WindowsPackage zweimal.
    """

    KB = 'KB5120708'

    def setUp(self):
        pfad = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'ofw-detect.opsiinc')
        with io.open(pfad, encoding='utf-8') as handle:
            text = handle.read()
        self.block = text.split('\n[Sub_ofw_detect_kb]', 1)[1].split('\n[Sub_', 1)[0]

    def test_nur_eine_abfrage(self):
        self.assertEqual(self.block.count('Get-WindowsPackage -Online'), 1)

    def test_installiert_nur_mit_kennung_in_der_antwort(self):
        """"Gefunden" darf nur im Zweig stehen, der die Kennung gelesen hat."""
        zweige = self.block.split('if $OfwTmp$ = ""', 1)[1]
        ohne_antwort, mit_antwort = zweige.split('\nelse\n', 1)
        self.assertNotIn('$FoundAny$', ohne_antwort)
        self.assertIn(',installed,', mit_antwort)
        self.assertIn(',superseded,', mit_antwort)

    def befehl(self):
        """Die PowerShell-Zeile aus dem Skript, mit eingesetzter KB-Nummer."""
        zeile = next(z for z in self.block.splitlines() if 'powershellCall(' in z)
        befehl = zeile.split("powershellCall('", 1)[1].rsplit("')", 1)[0]
        return befehl.replace("' + $DetectKb$ + '", self.KB)

    def fuehre_aus(self, attrappe):
        import shutil
        import subprocess
        powershell = shutil.which('powershell') or shutil.which('pwsh')
        if not powershell:
            self.skipTest('PowerShell ist nicht verfuegbar')
        with tempfile.TemporaryDirectory() as ordner:
            skript = os.path.join(ordner, 'probe.ps1')
            with io.open(skript, 'w', encoding='utf-8-sig') as handle:
                handle.write(attrappe + '\n' + self.befehl() + '\n')
            lauf = subprocess.run([powershell, '-NoProfile', '-ExecutionPolicy', 'Bypass',
                                   '-File', skript], capture_output=True, text=True,
                                  timeout=120)
        return [z.strip() for z in lauf.stdout.splitlines() if z.strip()]

    @staticmethod
    def pakete(*eintraege):
        objekte = ', '.join(
            "[pscustomobject]@{{PackageName='{0}'; PackageState='{1}'}}".format(n, s)
            for n, s in eintraege)
        return ('function Get-WindowsPackage { [CmdletBinding()] param([switch]$Online) '
                '@(' + objekte + ') }')

    def test_powershell_liefert_alle_zustaende(self):
        ausgabe = self.fuehre_aus(self.pakete(
            ('Package_for_KB5120708~31bf3856ad364e35~amd64~~10.0.1.0', 'Superseded'),
            ('Package_for_KB5120708~31bf3856ad364e35~amd64~~10.0.2.0', 'Installed'),
            ('Package_for_KB5099999~31bf3856ad364e35~amd64~~10.0.1.0', 'Installed')))
        self.assertIn('OFW-KB-ZUSTAND:Superseded,Installed', ausgabe)

    def test_powershell_ohne_paket(self):
        ausgabe = self.fuehre_aus(self.pakete(('Package_for_KB5099999', 'Installed')))
        self.assertIn('OFW-KB-ZUSTAND:', ausgabe)

    def test_powershell_fehler_wird_benannt(self):
        ausgabe = self.fuehre_aus(
            'function Get-WindowsPackage { [CmdletBinding()] param([switch]$Online) '
            'throw "Zugriff verweigert" }')
        self.assertTrue(any(z.startswith('OFW-KB-FEHLER:') and 'Zugriff verweigert' in z
                            for z in ausgabe), ausgabe)
        self.assertFalse(any(z.startswith('OFW-KB-ZUSTAND:') for z in ausgabe), ausgabe)


class ProduktKulisse(unittest.TestCase):
    """
    Basis fuer alles, was sammle() braucht: ein Produkt in einem
    Wegwerfverzeichnis.

    Bewusst NICHT gegen products/ im Repository. Was dort liegt, haengt
    am jeweiligen opsi-Server, ist nicht versioniert und kann jederzeit
    verschwinden - genau das ist einmal passiert und hat diese Tests
    rot gemacht, ohne dass an der Anwendung etwas falsch war. Ein Test,
    der von fremden Daten abhaengt, misst nicht das, was er soll.
    """

    def setUp(self):
        self._verzeichnis = tempfile.TemporaryDirectory()
        self._alte_wurzel = REVIEW.ROOT
        REVIEW.ROOT = self._verzeichnis.name
        os.makedirs(os.path.join(REVIEW.ROOT, 'products'))

    def tearDown(self):
        REVIEW.ROOT = self._alte_wurzel
        self._verzeichnis.cleanup()

    def lege_an(self, product_id, inhalt):
        pfad = os.path.join(REVIEW.ROOT, 'products', product_id)
        os.makedirs(pfad, exist_ok=True)
        with io.open(os.path.join(pfad, 'product.toml'), 'w',
                     encoding='utf-8') as handle:
            handle.write(inhalt)
        return product_id

    def felder(self, product_id, probe=None):
        pruefung = REVIEW.sammle(product_id, probe or {})
        return {f['schluessel']: f for f in pruefung['felder']}

    def fehler(self, product_id, probe=None):
        pruefung = REVIEW.sammle(product_id, probe or {})
        return [b['text'] for b in pruefung['befunde']
                if b['stufe'] == REVIEW.FEHLER]


MSI_PRODUKT = '''\
[product]
id   = "beispiel"
name = "Beispiel"

[source]
installer = "files/setup.msi"
type      = "msi"

[detect]
displayName = "Beispiel*"
'''


class EdgeProduktConfigTest(unittest.TestCase):
    def test_edge_msi_productcode_ist_gesetzt(self):
        pfad = os.path.join(
            os.path.dirname(__file__), '..', 'products',
            'win11-ms-edge-enterprise', 'product.toml'
        )
        with io.open(pfad, encoding='utf-8') as handle:
            text = handle.read()

        self.assertIn(
            'msiProductCode = "{A51B0E31-B3B0-33A9-A7C9-51F62D76562D}"',
            text,
        )


class TypabhaengigeFelderTest(ProduktKulisse):
    """
    Die Felder muessen IMMER in der Liste stehen, samt "nur_bei_typ" -
    sonst kann die Oberflaeche sie nicht einblenden, wenn der Typ im
    Fenster gewechselt wird.
    """

    def test_command_steht_auch_bei_einem_msi_produkt_bereit(self):
        felder = self.felder(self.lege_an('beispiel', MSI_PRODUKT))

        self.assertIn('install.command', felder)
        self.assertEqual(felder['install.command']['nur_bei_typ'], ('generic',))

    def test_targetbuild_steht_auch_bei_einem_msi_produkt_bereit(self):
        felder = self.felder(self.lege_an('beispiel', MSI_PRODUKT))

        self.assertIn('detect.targetBuild', felder)
        self.assertEqual(felder['detect.targetBuild']['nur_bei_typ'], ('msu',))

    def test_uebrige_felder_haben_keine_typbindung(self):
        felder = self.felder(self.lege_an('beispiel', MSI_PRODUKT))

        for schluessel in ('product.name', 'product.description',
                           'source.type', 'source.version',
                           'detect.displayName'):
            self.assertFalse(felder[schluessel].get('nur_bei_typ'),
                             schluessel + ' sollte immer sichtbar sein')


TOML_MIT_TODO = '''\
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


class MerkpostenTest(unittest.TestCase):
    def _schreibe(self, tmpdir, inhalt=TOML_MIT_TODO):
        pfad = os.path.join(tmpdir, 'product.toml')
        with io.open(pfad, 'w', encoding='utf-8') as handle:
            handle.write(inhalt)
        return pfad

    def test_merkposten_verschwindet_vollstaendig(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = self._schreibe(tmpdir)
            REVIEW.setze_wert(pfad, 'source', 'type', 'generic')
            with io.open(pfad, encoding='utf-8') as handle:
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
            pfad = self._schreibe(tmpdir)
            REVIEW.setze_wert(pfad, 'source', 'version', '1.2.3')
            with io.open(pfad, encoding='utf-8') as handle:
                text = handle.read()

        self.assertIn('leer = Wert aus probe.json', text)

    def test_leerer_wert_laesst_den_merkposten_stehen(self):
        """Dort ist er ja weiterhin zutreffend."""
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = self._schreibe(tmpdir)
            REVIEW.setze_wert(pfad, 'source', 'type', '')
            with io.open(pfad, encoding='utf-8') as handle:
                text = handle.read()

        self.assertIn('TODO', text)
        self.assertIn('konnte den Typ nicht erkennen', text)

    def test_naechster_abschnitt_bleibt_unberuehrt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pfad = self._schreibe(tmpdir)
            REVIEW.setze_wert(pfad, 'source', 'type', 'generic')
            with io.open(pfad, encoding='utf-8') as handle:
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
            pfad = self._schreibe(
                tmpdir, TOML_MIT_TODO + '\n[install]\nargs = ""\n')
            self.assertTrue(
                REVIEW.setze_wert(pfad, 'install', 'command', 'setup.exe /q'))
            with io.open(pfad, encoding='utf-8') as handle:
                text = handle.read()

        self.assertIn('command = "setup.exe /q"', text)



OHNE_ERKENNUNG = '''\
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

MIT_VERSIONSBEFEHL = OHNE_ERKENNUNG + (
    'versionCommand = "(Get-MpComputerStatus).AMProductVersion"\n')


class ErkennungsbefundTest(ProduktKulisse):
    """
    Ein Produkt ohne jeden Erkennungsweg baut zwar, geht aber auf jedem
    Client auf failed. Das soll vor dem Ausrollen auffallen, nicht
    danach - und dann bei allen gleichzeitig.
    """

    def test_ohne_jeden_weg_ist_es_ein_fehler(self):
        fehler = self.fehler(self.lege_an('blind', OHNE_ERKENNUNG))

        self.assertTrue([f for f in fehler if 'erkennen' in f], fehler)

    def test_versionsbefehl_genuegt(self):
        fehler = self.fehler(self.lege_an('blind', MIT_VERSIONSBEFEHL))

        self.assertFalse([f for f in fehler if 'erkennen' in f], fehler)

    def test_erkennungsmuster_genuegt(self):
        fehler = self.fehler(self.lege_an('beispiel', MSI_PRODUKT))

        self.assertFalse([f for f in fehler if 'erkennen' in f], fehler)

    def test_opsi_script_variable_im_befehl_wird_gemeldet(self):
        inhalt = OHNE_ERKENNUNG + 'versionCommand = "echo $ProductId$"\n'
        fehler = self.fehler(self.lege_an('blind', inhalt))

        self.assertTrue([f for f in fehler if 'Name' in f], fehler)

    def test_versionsbefehl_steht_immer_im_fenster(self):
        felder = self.felder(self.lege_an('beispiel', MSI_PRODUKT))

        self.assertIn('detect.versionCommand', felder)



MSI_MIT_CODE = '''\
[product]
id   = "beispiel"
name = "Beispiel"

[source]
installer = "files/setup.msi"
type      = "msi"

[detect]
displayName = "Beispiel*"
'''


class ProductCodeBefundTest(ProduktKulisse):
    """
    Ein gewechselter ProductCode allein sagt wenig - bei Microsoft Edge
    etwa aendert er sich mit jeder Ausgabe. Aussagekraeftig ist der
    UpgradeCode: er ist die Identitaet der Produktlinie.
    """

    UP = '{883C2625-37F7-357F-A0F4-DFAF391B2B9C}'

    def _befund(self, alt_upgrade, neu_upgrade):
        self.lege_an('beispiel', MSI_MIT_CODE)
        alt = {'version': '152.0.4191.62', 'product_code': '{AAA}',
               'upgrade_code': alt_upgrade}
        neu = {'version': '152.0.4191.66', 'product_code': '{BBB}',
               'upgrade_code': neu_upgrade, 'features': [],
               'version_trusted': True}
        pruefung = REVIEW.sammle('beispiel', neu, alt)
        return [b for b in pruefung['befunde'] if 'Code' in b['text']]

    def test_gleiche_produktlinie_ist_nur_ein_hinweis(self):
        befunde = self._befund(self.UP, self.UP)

        self.assertEqual(len(befunde), 1)
        self.assertEqual(befunde[0]['stufe'], REVIEW.HINWEIS)
        self.assertIn('UpgradeCode ist unveraendert', befunde[0]['text'])

    def test_hinweis_sagt_dass_nichts_von_hand_zu_tun_ist(self):
        """
        Die frueher Fassung endete auf "die Vorversion wird zuerst
        entfernt" - im Passiv, ohne zu sagen wer. Das las sich wie eine
        Aufforderung, vorher von Hand zu deinstallieren.
        """
        befunde = self._befund(self.UP, self.UP)

        self.assertIn('Von Hand ist nichts zu tun', befunde[0]['text'])
        self.assertIn('im selben Lauf', befunde[0]['text'])

    def test_gewechselte_produktidentitaet_ist_eine_warnung(self):
        befunde = self._befund(self.UP, '{99999999-0000-0000-0000-000000000000}')

        self.assertEqual(len(befunde), 1)
        self.assertEqual(befunde[0]['stufe'], REVIEW.WARNUNG)
        self.assertIn('Produktidentitaet', befunde[0]['text'])

    def test_ohne_upgrade_code_bleibt_es_beim_hinweis(self):
        """Aeltere probe.json kennen das Feld nicht."""
        befunde = self._befund('', '')

        self.assertEqual(len(befunde), 1)
        self.assertEqual(befunde[0]['stufe'], REVIEW.HINWEIS)
        self.assertNotIn('UpgradeCode', befunde[0]['text'])

    def test_unveraenderter_product_code_meldet_nichts(self):
        self.lege_an('beispiel', MSI_MIT_CODE)
        gleich = {'version': '1.0', 'product_code': '{AAA}',
                  'upgrade_code': self.UP}
        pruefung = REVIEW.sammle('beispiel', dict(gleich, features=[],
                                                  version_trusted=True), gleich)

        self.assertFalse([b for b in pruefung['befunde'] if 'Code' in b['text']])


MSU_KOPF = '''\
[product]
id   = "update"
name = "Update"

[source]
installer = "files/windows11.0-{kb}-x64.msu"
type      = "msu"
version   = "2026.08.11"

[detect]
{erkennung}
'''


class MsuErkennungswegTest(ProduktKulisse):
    """
    Eine .msu sagt nichts darueber, woran man das Update erkennt.

    Ein Kumulativupdate hinterlaesst eine neue Windows-Buildnummer. Ein
    .NET-Rollup, ein Servicing-Stack-Update oder die Defender-Plattform
    kommen ebenfalls als .msu und aendern sie nicht - fuer die wurde
    trotzdem nach der Buildnummer gesucht, weshalb die Erkennung nie
    etwas fand und jede Installation als Fehlschlag endete.
    """

    def _lege_an(self, erkennung, kb='kb5120708'):
        return self.lege_an('update', MSU_KOPF.format(kb=kb,
                                                      erkennung=erkennung))

    def test_kumulativupdate_mit_buildnummer_ist_in_ordnung(self):
        self._lege_an('targetBuild = "26200.9168"')

        self.assertEqual(self.fehler('update'), [])

    def test_dotnet_rollup_mit_kb_nummer_ist_in_ordnung(self):
        """Der Fall, der vorher als Fehler gemeldet wurde."""
        self._lege_an('kb = "KB5120708"')

        self.assertEqual(self.fehler('update'), [])

    def test_ohne_beides_bleibt_es_ein_fehler(self):
        self._lege_an('displayName = ""')
        fehler = self.fehler('update')

        self.assertEqual(len(fehler), 1)
        self.assertIn('Ziel-Buildnummer', fehler[0])
        self.assertIn('KB-Nummer', fehler[0])

    def test_registry_schreibweise_der_buildnummer_faellt_auf(self):
        self._lege_an('targetBuild = "10.0.26200.9168"')
        fehler = self.fehler('update')

        self.assertEqual(len(fehler), 1)
        self.assertIn('10.0.', fehler[0])

    def test_unbrauchbare_kb_nummer_faellt_auf(self):
        self._lege_an('kb = "5120708"')
        fehler = self.fehler('update')

        self.assertEqual(len(fehler), 1)
        self.assertIn('KB', fehler[0])

    def test_beides_zugleich_ist_eine_warnung(self):
        """
        Widerspruchsfrei ist nur eines von beiden. Der Client vergleicht
        dann die Buildnummer - bei allem ausser einem Kumulativupdate
        also etwas, das dieses Update gar nicht anfasst.
        """
        self._lege_an('targetBuild = "26200.9168"\nkb = "KB5120708"')
        pruefung = REVIEW.sammle('update', {})
        warnungen = [b['text'] for b in pruefung['befunde']
                     if b['stufe'] == REVIEW.WARNUNG]

        self.assertEqual(self.fehler('update'), [])
        self.assertTrue([w for w in warnungen if 'KB-Nummer' in w])

    def test_das_kb_feld_steht_im_fenster(self):
        self._lege_an('kb = "KB5120708"')
        felder = self.felder('update')

        self.assertIn('detect.kb', felder)
        self.assertEqual(felder['detect.kb']['bisher'], 'KB5120708')
        self.assertIn('msu', felder['detect.kb']['nur_bei_typ'])


NUR_INSTALLIERBAR = '''\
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


class NichtEntfernbarTest(ProduktKulisse):
    """
    Die Notloesung, die es zu ersetzen galt: ein [uninstall] command,
    der nichts tut. Er meldet opsi eine Deinstallation, die nie
    stattgefunden hat - dieselbe Luege wie ein "installed" nach einer
    gescheiterten Installation, nur andersherum.
    """

    def _lege_an(self, uninstall):
        return self.lege_an(
            'plattform', NUR_INSTALLIERBAR.format(uninstall=uninstall))

    def _warnungen(self, product_id='plattform'):
        pruefung = REVIEW.sammle(product_id, {})
        return [b['text'] for b in pruefung['befunde']
                if b['stufe'] == REVIEW.WARNUNG]

    def test_leerer_deinstallationsbefehl_wird_beanstandet(self):
        self._lege_an('[uninstall]\ncommand = \'cmd.exe /c "exit /b 0"\'')
        warnungen = self._warnungen()

        self.assertEqual(len(warnungen), 1)
        self.assertIn('possible = false', warnungen[0])

    def test_echter_deinstallationsbefehl_bleibt_unbeanstandet(self):
        self._lege_an('[uninstall]\ncommand = \'"%ProgramFiles%\\\\x\\\\uninst.exe" /S\'')

        self.assertEqual(self._warnungen(), [])

    def test_possible_false_ist_der_richtige_weg(self):
        self._lege_an('[uninstall]\npossible = false\nnote     = "Von Windows verwaltet."')

        self.assertEqual(self._warnungen(), [])
        self.assertEqual(self.fehler('plattform'), [])

    def test_ohne_begruendung_gibt_es_einen_hinweis(self):
        """
        Wer die Deinstallation trotzdem anfordert, soll im Log lesen,
        WARUM es nicht geht - nicht nur, dass es nicht geht.
        """
        self._lege_an('[uninstall]\npossible = false')
        pruefung = REVIEW.sammle('plattform', {})
        hinweise = [b['text'] for b in pruefung['befunde']
                    if b['stufe'] == REVIEW.HINWEIS]

        self.assertTrue([h for h in hinweise if 'note' in h])


class UeberinstallierenTest(unittest.TestCase):
    """
    Der Riegel in Sub_ofw_decide. Ohne ihn scheitert die Aktualisierung
    eines nicht entfernbaren Produkts im Schritt "Vorversion entfernen"
    - an einem Schritt also, den es gar nicht braucht.
    """

    def setUp(self):
        basis = os.path.join(os.path.dirname(__file__), '..', 'common',
                             'CLIENT_DATA')
        with io.open(os.path.join(basis, 'ofw-detect.opsiinc'),
                     encoding='utf-8') as handle:
            self.detect = handle.read()
        with io.open(os.path.join(basis, 'ofw-uninstall.opsiinc'),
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
        riegel = self.detect[self.detect.index('$DoRemoveFirst$ = "true") and'):]
        riegel = riegel[:riegel.index('endif')]

        self.assertNotIn('UninstallPossible', riegel)

    def test_stattdessen_wird_installiert(self):
        stelle = self.detect.index('$Overinstall$ = "true")')
        block = self.detect[stelle:stelle + 600]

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
        zuerst = block.index('$UninstallPossible$')

        for spaeter in ('$InstallerType$ = "files"', '$UninstallCommand$',
                        '$FoundMsiCode$', '$FoundQuietUninstallCmd$'):
            self.assertLess(zuerst, block.index(spaeter), spaeter)

    def test_haengt_nicht_mehr_am_installertyp(self):
        """
        Die Regel galt nur fuer type = "msu". Ein .NET-Rollup rutschte
        durch, und die Defender-Plattform - eine gewoehnliche EXE -
        erst recht.
        """
        self.assertNotIn('($InstallerType$ = "msu")', self.uninstall)

class FeldkatalogTest(unittest.TestCase):
    """
    FELDER ist die einzige Beschreibung dessen, was im Fenster steht.
    Frueher stand sie doppelt da - als Liste in sammle() und als
    Dictionary in uebernehmen(). Wer nur eine der beiden aenderte, bekam
    ein Feld, das sich anzeigen, aber nicht speichern liess.
    """

    def test_jedes_feld_ist_vollstaendig_beschrieben(self):
        for feld in REVIEW.FELDER:
            for schluessel in ('schluessel', 'sektion', 'art', 'gruppe',
                               'beschriftung'):
                self.assertIn(schluessel, feld, str(feld))

    def test_die_kennungen_sind_eindeutig(self):
        """
        Genau deshalb ist die Kennung 'sektion.schluessel' und nicht der
        Schluessel allein: [install] command und [uninstall] command
        heissen beide 'command' und wuerden einander im Fenster
        ueberschreiben.
        """
        kennungen = [REVIEW.feld_id(f) for f in REVIEW.FELDER]

        self.assertEqual(len(kennungen), len(set(kennungen)))
        self.assertIn('install.command', kennungen)
        self.assertIn('uninstall.command', kennungen)

    def test_jede_gruppe_ist_in_der_reihenfolge_bekannt(self):
        """Sonst rutscht sie im Fenster ans Ende, ohne dass es auffaellt."""
        for feld in REVIEW.FELDER:
            self.assertIn(feld['gruppe'], REVIEW.GRUPPEN, feld['schluessel'])


    def test_jede_registerkarte_traegt_genug(self):
        """
        Die Karten sind der Grund, warum das Fenster ohne Rollbalken
        auskommt. Eine mit ein oder zwei Feldern waere ein Klick fuer
        fast nichts - dann gehoert sie zu einer anderen dazu.
        """
        for gruppe in REVIEW.GRUPPEN:
            # Eine Blocktabelle ist so gross wie drei Felder.
            anzahl = len([f for f in REVIEW.FELDER if f['gruppe'] == gruppe]) \
                + 3 * len([b for b in REVIEW.BLOECKE if b['gruppe'] == gruppe])

            self.assertGreaterEqual(anzahl, 3, gruppe + ' traegt nur ' + str(anzahl))

    def test_keine_karte_besteht_nur_aus_typabhaengigen_feldern(self):
        """
        Sonst stuende sie bei einem anderen Installertyp leer da. Die
        Oberflaeche blendet sie dann zwar aus, aber eine Karte, die je
        nach Typ ganz verschwindet, ist eine Gliederung, auf die man sich
        nicht verlassen kann.

        Einzige Ausnahme ist die Karte Installeraufruf - siehe den
        naechsten Test.
        """
        for gruppe in REVIEW.GRUPPEN:
            if gruppe == 'Installeraufruf':
                continue
            immer = [f for f in REVIEW.FELDER
                     if f['gruppe'] == gruppe
                     and 'nur_bei_typ' not in f and 'nur_bei_regel' not in f]
            immer += [b for b in REVIEW.BLOECKE if b['gruppe'] == gruppe]

            self.assertTrue(immer, gruppe + ' haette keinen festen Inhalt')

    def test_installeraufruf_verschwindet_nur_ohne_aufruf(self):
        """
        Die Karte Installeraufruf besteht nur aus typabhaengigen Feldern
        und darf deshalb verschwinden - aber nur bei einem Typ, der gar
        keinen Installer aufruft. Bei jedem anderen verschwaende mit ihr
        auch die Vorschau des Aufrufs.
        """
        felder = [f for f in REVIEW.FELDER if f['gruppe'] == 'Installeraufruf']

        for typ in REVIEW.bekannte_typen():
            sichtbar = [f for f in felder
                        if typ in (f.get('nur_bei_typ')
                                   or REVIEW.typen_fuer_regel(f['nur_bei_regel']))]
            if REVIEW.typ_spec(typ).get('install'):
                self.assertTrue(sichtbar, typ + ' haette keine Aufrufkarte')
            else:
                self.assertFalse(sichtbar, typ)

    def test_jede_art_ist_bekannt(self):
        erlaubt = ('text', 'auswahl', 'zahl', 'liste', 'zeilen', 'features',
                   'aufgaben', 'setuptyp', 'umgebung', 'ja_nein_leer', 'datei',
                   'mehrzeilig', 'ganzzahl', 'zahlenliste')
        for feld in REVIEW.FELDER:
            self.assertIn(feld['art'], erlaubt, feld['schluessel'])

    def test_katalog_feld_findet_ueber_die_kennung(self):
        feld = REVIEW.katalog_feld('uninstall.possible')

        self.assertIsNotNone(feld)
        self.assertEqual(feld['art'], 'ja_nein_leer')
        self.assertIsNone(REVIEW.katalog_feld('gibt.esnicht'))


class TextUmwandlungTest(unittest.TestCase):
    """
    Anzeige und Vergleich muessen denselben Text benutzen. In der
    product.toml ist blockingProcesses eine Liste, im Fenster
    "OUTLOOK, WINWORD" - ohne gemeinsame Formatierung saehe jedes
    Oeffnen nach einer Aenderung aus.
    """

    def test_liste_hin_und_zurueck(self):
        self.assertEqual(REVIEW.als_text('liste', ['A', 'B']), 'A, B')
        self.assertEqual(REVIEW.aus_text('liste', 'A, B'), ['A', 'B'])
        self.assertEqual(REVIEW.aus_text('liste', ' A , , B '), ['A', 'B'])
        self.assertEqual(REVIEW.aus_text('liste', ''), [])

    def test_dreiwertiger_wahrheitswert(self):
        self.assertEqual(REVIEW.als_text('ja_nein_leer', False), 'nein')
        self.assertEqual(REVIEW.als_text('ja_nein_leer', True), 'ja')
        self.assertEqual(REVIEW.als_text('ja_nein_leer', None), REVIEW.VORGABE)
        self.assertIs(REVIEW.aus_text('ja_nein_leer', 'nein'), False)
        self.assertIs(REVIEW.aus_text('ja_nein_leer', REVIEW.VORGABE), None)

    def test_zahl(self):
        self.assertEqual(REVIEW.als_text('zahl', 20000), '20000')
        self.assertEqual(REVIEW.als_text('zahl', None), '')
        self.assertEqual(REVIEW.aus_text('zahl', '20000'), 20000)
        self.assertIsNone(REVIEW.aus_text('zahl', ''))

    def test_toml_wert_quotiert_nur_zeichenketten(self):
        """
        Frueher wurde ALLES quotiert. Das ergab minSpaceMB = "20000",
        womit generate.py nicht rechnet, und possible = "false", was den
        Bau abbricht.
        """
        self.assertEqual(REVIEW.toml_wert('zahl', 20000), '20000')
        self.assertEqual(REVIEW.toml_wert('ja_nein_leer', False), 'false')
        self.assertEqual(REVIEW.toml_wert('liste', ['A']), '["A"]')
        self.assertEqual(REVIEW.toml_wert('text', 'A'), '"A"')

    def test_none_heisst_zeile_entfernen(self):
        self.assertIsNone(REVIEW.toml_wert('ja_nein_leer', None))
        self.assertIsNone(REVIEW.toml_wert('zahl', None))

    def test_backslashes_werden_verdoppelt(self):
        """cleanup.paths enthaelt Pfade."""
        ergebnis = REVIEW.toml_wert('liste', ['%ProgramFiles64Dir%\\App'])

        self.assertEqual(ergebnis, '["%ProgramFiles64Dir%\\\\App"]')


class FeldwertPruefungTest(unittest.TestCase):
    ZAHL = {'art': 'zahl', 'beschriftung': 'Platz'}

    def test_leer_ist_erlaubt(self):
        self.assertEqual(REVIEW.pruefe_feldwert(self.ZAHL, ''), '')

    def test_ganze_zahl_ist_erlaubt(self):
        self.assertEqual(REVIEW.pruefe_feldwert(self.ZAHL, '20000'), '')

    def test_text_wird_abgelehnt(self):
        self.assertIn('keine Zahl', REVIEW.pruefe_feldwert(self.ZAHL, 'zwanzig'))

    def test_null_wird_abgelehnt(self):
        self.assertTrue(REVIEW.pruefe_feldwert(self.ZAHL, '0'))

    def test_unbekannte_auswahl_wird_abgelehnt(self):
        feld = {'art': 'ja_nein_leer', 'beschriftung': 'Deinstallierbar'}

        self.assertTrue(REVIEW.pruefe_feldwert(feld, 'vielleicht'))
        self.assertEqual(REVIEW.pruefe_feldwert(feld, 'nein'), '')


    def test_deinstallation_unmoeglich_und_befehl_widersprechen_sich(self):
        """
        Genau der Zustand, der sich im Fenster bestaetigen liess und
        danach nicht mehr bauen: bei Edge stand 'possible = false' neben
        einem funktionierenden msiexec-Aufruf.
        """
        fehler = REVIEW.pruefe_felder({
            'uninstall.possible': 'nein',
            'uninstall.command': 'msiexec.exe /x "{A}" /qn',
        })

        self.assertEqual(len(fehler), 1)
        self.assertIn('ueberinstallieren', fehler[0])

    def test_ueberinstallieren_ist_der_richtige_weg_dafuer(self):
        """Was Edge eigentlich wollte - und was jetzt widerspruchsfrei ist."""
        fehler = REVIEW.pruefe_felder({
            'uninstall.possible': REVIEW.VORGABE,
            'uninstall.command': 'msiexec.exe /x "{A}" /qn',
            'install.overinstall': 'ja',
        })

        self.assertEqual(fehler, [])

    def test_nicht_entfernbar_und_doch_vorher_entfernen(self):
        fehler = REVIEW.pruefe_felder({
            'uninstall.possible': 'nein',
            'install.overinstall': 'nein',
        })

        self.assertEqual(len(fehler), 1)
        self.assertIn('keinen Weg', fehler[0])

    def test_ohne_widerspruch_keine_meldung(self):
        self.assertEqual(REVIEW.pruefe_felder({}), [])
        self.assertEqual(REVIEW.pruefe_felder({
            'uninstall.possible': 'nein',
            'install.overinstall': 'ja'}), [])


MIT_TODO = (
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


class SchreiberTest(ProduktKulisse):
    """
    Was aus dem Fenster kommt, muss so in der product.toml landen, dass
    tomllib denselben Typ zurueckliest - sonst faellt es erst beim Bauen
    auf, oder schlimmer: gar nicht.
    """

    def setUp(self):
        super().setUp()
        self.lege_an('beispiel', MIT_TODO)
        self.pfad = os.path.join(REVIEW.ROOT, 'products', 'beispiel',
                                 'product.toml')

    def gelesen(self):
        import tomllib
        with open(self.pfad, 'rb') as handle:
            return tomllib.load(handle)

    def schreibe(self, werte):
        return REVIEW.uebernehmen('beispiel', werte, log=lambda _s: None)

    def test_wahrheitswert_steht_ohne_anfuehrungszeichen(self):
        self.schreibe({'uninstall.possible': 'nein'})

        self.assertIs(self.gelesen()['uninstall']['possible'], False)

    def test_zahl_bleibt_eine_zahl(self):
        self.schreibe({'install.minSpaceMB': '20000'})

        self.assertEqual(self.gelesen()['install']['minSpaceMB'], 20000)

    def test_liste_bleibt_eine_liste(self):
        self.schreibe({'install.blockingProcesses': 'OUTLOOK, WINWORD'})

        self.assertEqual(self.gelesen()['install']['blockingProcesses'],
                         ['OUTLOOK', 'WINWORD'])

    def test_pfade_ueberstehen_ihre_backslashes(self):
        self.schreibe({'cleanup.paths': '%ProgramFiles64Dir%\\App'})

        self.assertEqual(self.gelesen()['cleanup']['paths'],
                         ['%ProgramFiles64Dir%\\App'])

    def test_fehlende_sektion_wird_angelegt(self):
        """
        Der Regelfall, nicht die Ausnahme: die meisten product.toml
        haben gar kein [uninstall]. Frueher gab setze_wert() hier False
        zurueck und uebernehmen() verwarf die Eingabe stillschweigend.
        """
        with io.open(self.pfad, encoding='utf-8') as handle:
            self.assertNotIn('[uninstall]', handle.read())

        self.assertEqual(self.schreibe({'uninstall.note': 'Weil.'}), 1)
        self.assertEqual(self.gelesen()['uninstall']['note'], 'Weil.')

    def test_leeren_nimmt_den_eintrag_zurueck(self):
        """
        Sonst liesse sich ein einmal gesetztes possible = false ueber das
        Fenster nie wieder auf die Vorgabe des Installertyps
        zuruecknehmen.
        """
        self.schreibe({'uninstall.possible': 'nein'})
        self.schreibe({'uninstall.possible': REVIEW.VORGABE})

        self.assertNotIn('possible', self.gelesen().get('uninstall', {}))

    def test_erledigter_merkposten_verschwindet(self):
        self.schreibe({'install.blockingProcesses': 'OUTLOOK'})
        with io.open(self.pfad, encoding='utf-8') as handle:
            text = handle.read()

        self.assertNotIn('TODO', text)
        self.assertNotIn('laufen duerfen', text)

    def test_erklaerender_kommentar_bleibt(self):
        """'# geschaetzt' ist kein Merkposten und beschreibt weiterhin."""
        self.schreibe({'install.minSpaceMB': '20000'})

        with io.open(self.pfad, encoding='utf-8') as handle:
            self.assertIn('# geschaetzt', handle.read())

    def test_unbekanntes_feld_wird_gemeldet_nicht_verschluckt(self):
        meldungen = []
        REVIEW.uebernehmen('beispiel', {'gibt.esnicht': 'x'},
                           log=meldungen.append)

        self.assertTrue([m for m in meldungen if 'Feldkatalog' in m])

    def test_unbrauchbarer_wert_wird_nicht_geschrieben(self):
        meldungen = []
        REVIEW.uebernehmen('beispiel', {'install.minSpaceMB': 'zwanzig'},
                           log=meldungen.append)

        self.assertEqual(self.gelesen()['install']['minSpaceMB'], 200)
        self.assertTrue([m for m in meldungen if 'NICHT uebernommen' in m])


    def test_zeilen_werden_eine_liste(self):
        """Ein Komma im Wert bleibt, wo es ist - deshalb Zeilen."""
        self.schreibe({'install.msiProperties':
                       'ALLUSERS=1\nINSTALLDIR="C:\\A,B"'})

        self.assertEqual(self.gelesen()['install']['msiProperties'],
                         ['ALLUSERS=1', 'INSTALLDIR="C:\\A,B"'])

    def test_features_werden_eine_liste(self):
        self.schreibe({'install.addLocal': 'Main, Extra'})

        self.assertEqual(self.gelesen()['install']['addLocal'],
                         ['Main', 'Extra'])

    def test_auskommentierter_vorschlag_weicht_dem_echten_wert(self):
        """
        newproduct.py legt [uninstall] possible als auskommentierten
        Vorschlag an - auskommentiert, weil ein leerer Eintrag hier etwas
        anderes bedeutet als gar keiner. Bleibt er neben dem gesetzten
        Wert stehen, behaupten Hinweis und Wert Verschiedenes.
        """
        entwurf = MIT_TODO + (
            '\n[uninstall]\n'
            'command  = ""   # optional: eigene Deinstallation statt der\n'
            '                # automatisch ermittelten\n'
            '# possible = false   # setzen, wenn sich das Produkt NUR installieren\n'
            '#                    # und aktualisieren laesst.\n'
            '# note     = "Begruendung, die dann im Log steht."\n')
        self.lege_an('beispiel', entwurf)

        self.schreibe({'uninstall.possible': 'nein'})
        with io.open(self.pfad, encoding='utf-8') as handle:
            text = handle.read()

        self.assertIn('possible = false', text)
        self.assertNotIn('# possible', text)
        self.assertNotIn('NUR installieren', text)
        # Der Vorschlag fuer note ist ein anderer Schluessel und bleibt.
        self.assertIn('# note', text)
        self.assertIs(self.gelesen()['uninstall']['possible'], False)


class RundlaufTest(ProduktKulisse):
    """
    Der Test, der die Formatierung ehrlich haelt: was sammle() vorlegt,
    muss uebernehmen() unveraendert wieder annehmen. Sonst meldete jedes
    blosse Bestaetigen Aenderungen, die niemand gemacht hat - und die
    product.toml wuerde bei jedem Analysieren umgeschrieben.
    """

    def _rundlauf(self, inhalt):
        self.lege_an('beispiel', inhalt)
        felder = REVIEW.sammle('beispiel', {})['felder']
        unveraendert = {f['schluessel']: f['vorschlag'] for f in felder}
        return REVIEW.uebernehmen('beispiel', unveraendert,
                                  log=lambda _s: None)

    def test_einfaches_produkt(self):
        self.assertEqual(self._rundlauf(MSI_PRODUKT), 0)

    def test_produkt_mit_listen_und_merkposten(self):
        self.assertEqual(self._rundlauf(MIT_TODO), 0)

    def test_produkt_mit_allen_neuen_feldern(self):
        inhalt = MIT_TODO + (
            '\n[uninstall]\n'
            'possible = false\n'
            'note     = "Von Windows verwaltet."\n')

        self.assertEqual(self._rundlauf(inhalt), 0)

    def test_produkt_mit_installeraufruf(self):
        """
        Die Features stehen absichtlich nicht in der Reihenfolge der
        Datei, und eine Eigenschaft enthaelt ein Komma - beides darf beim
        blossen Bestaetigen nichts umschreiben.
        """
        inhalt = MSI_PRODUKT + (
            '\n[install]\n'
            'msiProperties = ["ALLUSERS=1", "INSTALLDIR=\\"C:\\\\A,B\\""]\n'
            'addLocal      = ["Zweites", "Erstes"]\n'
            'args          = "/L*v x"\n')

        self.assertEqual(self._rundlauf(inhalt), 0)


class InstalleraufrufFelderTest(ProduktKulisse):
    """
    msiProperties, addLocal und args verlaengern alle drei den
    Installeraufruf, wirken aber bei verschiedenen Typen. Bei den uebrigen
    hat generate.py sie still uebergangen.
    """

    def test_msi_eigenschaften_nur_wo_die_vorlage_sie_einsetzt(self):
        self.assertEqual(REVIEW.typen_mit('platzhalter', 'msi_properties'),
                         ('advancedmsi', 'msi'))

    def test_features_bei_msi_und_inno(self):
        felder = self.felder(self.lege_an('beispiel', MSI_PRODUKT))

        self.assertEqual(felder['install.addLocal']['nur_bei_typ'],
                         ('advancedmsi', 'inno', 'msi'))

    def test_argumente_ueberall_wo_etwas_angehaengt_wird(self):
        typen = self.felder(self.lege_an('beispiel', MSI_PRODUKT))[
            'install.args']['nur_bei_typ']

        for typ in ('msi', 'inno', 'nsis', 'selfextract', 'msu'):
            self.assertIn(typ, typen)
        # generic: command ist schon die ganze Zeile. files: kein Aufruf.
        self.assertNotIn('generic', typen)
        self.assertNotIn('files', typen)

    def warnungen(self, inhalt):
        pruefung = REVIEW.sammle(self.lege_an('beispiel', inhalt), {})
        return [b['text'] for b in pruefung['befunde']
                if b['stufe'] == REVIEW.WARNUNG]

    def test_wirkungsloser_wert_wird_gemeldet(self):
        inhalt = MSI_PRODUKT.replace('type      = "msi"', 'type      = "nsis"') + (
            '\n[install]\nmsiProperties = ["ALLUSERS=1"]\n')

        self.assertTrue([w for w in self.warnungen(inhalt)
                         if 'msiProperties' in w and "'nsis'" in w])

    def test_leerer_wert_bleibt_unerwaehnt(self):
        """newproduct.py schreibt msiProperties = [] und args = "" in jedes Produkt."""
        inhalt = MSI_PRODUKT.replace('type      = "msi"', 'type      = "nsis"') + (
            '\n[install]\nmsiProperties = []\nargs = ""\n')

        self.assertFalse([w for w in self.warnungen(inhalt)
                          if 'wirkt beim Installertyp' in w])

    def test_von_hand_eingetragene_kleinschreibung_ist_ein_fehler(self):
        inhalt = MSI_PRODUKT + '\n[install]\nmsiProperties = ["allusers=1"]\n'

        self.assertTrue([f for f in self.fehler(self.lege_an('beispiel', inhalt))
                         if 'ALLUSERS' in f])


class MsiEigenschaftTest(unittest.TestCase):
    """Jede Regel steht fuer einen Aufruf, der baut und am Client still etwas anderes tut."""

    FELD = REVIEW.katalog_feld('install.msiProperties')

    def pruefe(self, text):
        return REVIEW.pruefe_feldwert(self.FELD, text)

    def test_uebliche_eintraege(self):
        self.assertEqual(self.pruefe('ALLUSERS=1\nREBOOT=ReallySuppress'), '')

    def test_wert_mit_leerzeichen_in_anfuehrungszeichen(self):
        self.assertEqual(self.pruefe('INSTALLDIR="C:\\Program Files\\App"'), '')

    def test_komma_im_wert_zerfaellt_nicht(self):
        self.assertEqual(REVIEW.aus_text('zeilen', 'INSTALLDIR="C:\\A,B"\n\nALLUSERS=1'),
                         ['INSTALLDIR="C:\\A,B"', 'ALLUSERS=1'])

    def test_kleinbuchstaben_werden_abgelehnt(self):
        """Private Eigenschaften verwirft msiexec ohne Meldung."""
        self.assertIn('ALLUSERS', self.pruefe('allusers=1'))

    def test_schalter_gehoert_zu_den_argumenten(self):
        self.assertIn('Zusaetzliche Argumente', self.pruefe('/qn'))

    def test_ohne_gleichheitszeichen(self):
        self.assertIn('NAME=Wert', self.pruefe('ALLUSERS'))

    def test_leerzeichen_ohne_anfuehrungszeichen(self):
        self.assertIn('doppelte', self.pruefe('INSTALLDIR=C:\\Program Files\\App'))

    def test_addlocal_gehoert_ins_featurefeld(self):
        self.assertIn('Features', self.pruefe('ADDLOCAL=Main'))

    def test_einfaches_anfuehrungszeichen_geht_nicht(self):
        self.assertTrue(self.pruefe("NAME='x'"))


class ArgumenteTest(unittest.TestCase):
    FELD = REVIEW.katalog_feld('install.args')

    def test_eine_sorte_anfuehrungszeichen_geht(self):
        self.assertEqual(REVIEW.pruefe_feldwert(self.FELD, '/DIR="C:\\App"'), '')

    def test_beide_sorten_werden_abgelehnt(self):
        self.assertTrue(REVIEW.pruefe_feldwert(self.FELD, '/DIR="C:\\App" /X=\'y\''))


class VorschauAufrufTest(ProduktKulisse):
    """
    Die Zeile, die das Fenster als Vorschau zeigt. Sie muss dem
    entsprechen, was am Client ankommt - sonst ist sie schlimmer als
    keine.
    """

    def test_msi_in_der_reihenfolge_des_clients(self):
        zeile, meldung = REVIEW.vorschau_aufruf(
            'msi', 'files/setup.msi', 'beispiel',
            {'install.msiProperties': 'ALLUSERS=1\nREBOOT=ReallySuppress',
             'install.addLocal': 'Main, Extra',
             'install.args': 'MYPROP=1'},
            transform='files/firma.mst')

        self.assertEqual(
            zeile,
            'msiexec /i "%ScriptPath%\\files\\setup.msi" /qn /norestart '
            '/l*v "%opsiLogDir%\\beispiel.installer.log" '
            'ALLUSERS=1 REBOOT=ReallySuppress ADDLOCAL=Main,Extra '
            'TRANSFORMS="%ScriptPath%\\files\\firma.mst" MYPROP=1')
        self.assertEqual(meldung, '')

    def test_eigene_properties_als_platzhalter(self):
        zeile, meldung = REVIEW.vorschau_aufruf(
            'nsis', 'files/setup.exe', 'beispiel',
            {'install.args': '/NCRC',
             'install.property_args': '-server "{property:zabbix_server}"\n'
                                      'SOURCEIP={property:zabbix_sourceip}'})

        self.assertTrue(zeile.endswith(
            '/NCRC -server "<zabbix_server>" SOURCEIP=<zabbix_sourceip>'), zeile)
        self.assertEqual(meldung, '')

    def test_inno_bekommt_komponenten(self):
        zeile, _ = REVIEW.vorschau_aufruf(
            'inno', 'files/setup.exe', 'beispiel', {'install.addLocal': 'main, help'})

        self.assertTrue(zeile.endswith('/COMPONENTS="main,help"'), zeile)

    def test_nsis_uebergeht_msi_eigenschaften(self):
        zeile, _ = REVIEW.vorschau_aufruf(
            'nsis', 'files/setup.exe', 'beispiel',
            {'install.msiProperties': 'ALLUSERS=1', 'install.args': '/D=C:\\App'})

        self.assertEqual(zeile, '"%ScriptPath%\\files\\setup.exe" /S /D=C:\\App')

    def test_generic_zeigt_den_befehl(self):
        befehl = '"%ScriptPath%\\files\\setup.exe" /quiet'
        zeile, _ = REVIEW.vorschau_aufruf(
            'generic', 'files/setup.exe', 'beispiel',
            {'install.command': befehl, 'install.args': '/wirkt-nicht'})

        self.assertEqual(zeile, befehl)

    def test_doppelter_schalter_wird_benannt(self):
        zeile, meldung = REVIEW.vorschau_aufruf(
            'msi', 'files/setup.msi', 'beispiel', {'install.args': '/QN'})

        self.assertTrue(zeile)
        self.assertIn('/QN', meldung)

    def test_unbaubarer_aufruf_liefert_den_grund(self):
        zeile, meldung = REVIEW.vorschau_aufruf(
            'msi', 'files/setup.msi', 'beispiel',
            {'install.msiProperties': "NAME='x'"})

        self.assertEqual(zeile, '')
        self.assertIn('Anfuehrungszeichen', meldung)

    def test_dateipaket_ruft_nichts_auf(self):
        zeile, meldung = REVIEW.vorschau_aufruf('files', '', 'beispiel', {})

        self.assertEqual(zeile, '')
        self.assertTrue(meldung)

    def test_unbekannter_typ(self):
        self.assertEqual(REVIEW.vorschau_aufruf('gibtesnicht', '', 'b', {})[0], '')

    def test_praefix_steht_im_lognamen(self):
        with io.open(os.path.join(REVIEW.ROOT, 'framework.toml'), 'w',
                     encoding='utf-8') as handle:
            handle.write('[products]\nprefix = "firma-"\n')

        zeile, _ = REVIEW.vorschau_aufruf('nsis', 'files/setup.exe', 'beispiel', {})
        zeile, _ = REVIEW.vorschau_aufruf('msi', 'files/setup.msi', 'beispiel', {})

        self.assertIn('firma-beispiel.installer.log', zeile)


class InnoAufgabenFeldTest(ProduktKulisse):
    """
    Das Feld Aufgaben kennt drei Zustaende. Zwei davon saehen als Liste
    gleich aus - fehlt der Eintrag, entscheidet der Installer; ist er
    leer, laeuft ausdruecklich keine Aufgabe.
    """

    ALLE = ['desktopicon', 'quicklaunchicon']

    def test_umwandlung_hin_und_zurueck(self):
        vorgabe = REVIEW.AUFGABEN_VORGABE
        self.assertEqual(REVIEW.als_text('aufgaben', None), vorgabe)
        self.assertIsNone(REVIEW.aus_text('aufgaben', vorgabe))
        self.assertIsNone(REVIEW.toml_wert('aufgaben', None), 'Zeile entfernen')
        self.assertEqual(REVIEW.aus_text('aufgaben', ''), [])
        self.assertEqual(REVIEW.toml_wert('aufgaben', []), '[]')
        self.assertEqual(REVIEW.aus_text('aufgaben', 'a, b'), ['a', 'b'])
        self.assertEqual(REVIEW.als_text('aufgaben', ['a', 'b']), 'a, b')

    def vorschau(self, aufgaben):
        zeile, _ = REVIEW.vorschau_aufruf(
            'inno', 'files/setup.exe', 'beispiel',
            {'install.addLocal': 'core', 'install.tasks': aufgaben}, aufgaben=self.ALLE)
        return zeile

    def test_vorschau_vorgabe_haengt_nichts_an(self):
        self.assertTrue(self.vorschau(REVIEW.AUFGABEN_VORGABE).endswith(
            '/COMPONENTS="core"'))

    def test_vorschau_auswahl(self):
        self.assertTrue(self.vorschau('desktopicon').endswith(
            '/COMPONENTS="core" /TASKS="desktopicon"'))

    def test_vorschau_ausdruecklich_keine(self):
        self.assertTrue(self.vorschau('').endswith(
            '/MERGETASKS="!desktopicon,!quicklaunchicon"'))

    def test_setup_typ(self):
        self.assertEqual(REVIEW.als_text('setuptyp', None), REVIEW.AUFGABEN_VORGABE)
        self.assertIsNone(REVIEW.aus_text('setuptyp', REVIEW.AUFGABEN_VORGABE))
        self.assertEqual(REVIEW.aus_text('setuptyp', 'client'), 'client')

        zeile, meldung = REVIEW.vorschau_aufruf(
            'inno', 'files/setup.exe', 'beispiel', {'install.setupType': 'client'})
        self.assertTrue(zeile.endswith(' /TYPE=client'), zeile)
        self.assertEqual(meldung, '')

        zeile, meldung = REVIEW.vorschau_aufruf(
            'inno', 'files/setup.exe', 'beispiel',
            {'install.setupType': 'client', 'install.addLocal': 'core'})
        self.assertTrue(zeile.endswith('/TYPE=client /COMPONENTS="core"'), zeile)
        self.assertIn('es gelten die Features', meldung)

    def test_uebernehmen_schreibt_leere_liste_und_entfernt_wieder(self):
        self.lege_an('beispiel', '[source]\ninstaller = "files/setup.exe"\ntype = "inno"\n\n'
                                 '[install]\nexitCodesOk = [0]\n')
        REVIEW.uebernehmen('beispiel', {'install.tasks': ''}, log=lambda _z: None)
        self.assertEqual(REVIEW.lade_toml('beispiel')['install']['tasks'], [])

        REVIEW.uebernehmen('beispiel', {'install.tasks': REVIEW.AUFGABEN_VORGABE},
                           log=lambda _z: None)
        self.assertNotIn('tasks', REVIEW.lade_toml('beispiel')['install'])


class InnoBefundeTest(unittest.TestCase):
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

    def texte(self, install, probe=None):
        return [t for t, _s in REVIEW.inno_befunde(probe or self.PROBE, install)]

    def test_aufgabe_ohne_ihre_komponente(self):
        texte = self.texte({'addLocal': ['core', 'clientgui'], 'tasks': ['quicklaunchicon']})
        self.assertTrue(any('gehoert zur Komponente servergui' in t for t in texte), texte)
        self.assertTrue(any('unter Windows 11' in t for t in texte), texte)

    def test_feste_komponente_fehlt_in_der_auswahl(self):
        texte = self.texte({'addLocal': ['clientgui'], 'tasks': None})
        self.assertTrue(any('core' in t and 'fest' in t for t in texte), texte)

    def test_unbekannte_aufgabe_ist_ein_fehler(self):
        befunde = REVIEW.inno_befunde(self.PROBE, {'tasks': ['gibtsnicht']})
        self.assertIn(REVIEW.FEHLER, [s for _t, s in befunde])

    def test_ohne_custom_typ_wirkt_components_nicht(self):
        probe = dict(self.PROBE, setup_types=[{'name': 'full', 'custom': False}])
        texte = self.texte({'addLocal': ['core']}, probe)
        self.assertTrue(any("keinen Typ 'custom'" in t for t in texte), texte)

    def test_unbekannter_setup_typ(self):
        befunde = REVIEW.inno_befunde(self.PROBE, {'setupType': 'client'})
        self.assertIn(REVIEW.FEHLER, [s for _t, s in befunde])
        self.assertNotIn(REVIEW.FEHLER,
                         [s for _t, s in REVIEW.inno_befunde(self.PROBE, {'setupType': 'full'})])

    def test_neue_version_mit_anderen_optionen(self):
        alt = dict(self.PROBE)
        neu = dict(self.PROBE,
                   setup_types=[{'name': 'full'}, {'name': 'minimal'}],
                   tasks=[{'name': 'desktopicon'}, {'name': 'addtopath'}])
        texte = [t for t, _s in REVIEW.inno_aenderungen(alt, neu, {'tasks': ['desktopicon']})]

        self.assertIn('Setup-Typen entfallen: custom', texte)
        self.assertTrue(any(t.startswith('Setup-Typen neu hinzugekommen: minimal') for t in texte))
        self.assertIn('Aufgaben entfallen: quicklaunchicon', texte)
        self.assertTrue(any('addtopath' in t and 'nennt sie nicht' in t for t in texte), texte)

    def test_unlesbare_fassung_meldet_nichts_als_entfallen(self):
        self.assertEqual(REVIEW.inno_aenderungen({'inno_note': 'kaputt'}, self.PROBE, {}), [])
        self.assertEqual(REVIEW.inno_aenderungen(self.PROBE, {'inno_note': 'kaputt'}, {}), [])

    def test_code_hinweis(self):
        self.assertTrue(any('[Code]' in t for t in self.texte({})))

    def test_nicht_lesbares_setup(self):
        texte = self.texte({}, {'inno_note': 'kaputt'})
        self.assertEqual(len(texte), 1)
        self.assertIn('kaputt', texte[0])


class MsiHuelleBefundTest(ProduktKulisse):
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

    def befunde(self, probe):
        self.lege_an('beispiel', self.TOML)
        return REVIEW.sammle('beispiel', probe)['befunde']

    def test_gewoehnliche_msi_warnt(self):
        texte = [b['text'] for b in self.befunde(dict(self.PROBE))
                 if b['stufe'] == REVIEW.WARNUNG]
        self.assertTrue(any('passt nicht mehr' in t for t in texte), texte)

    def test_huelle_warnt_nicht_sondern_erklaert(self):
        befunde = self.befunde(dict(self.PROBE, msi_wrapper=True))
        self.assertFalse(any('passt nicht mehr' in b['text'] for b in befunde))
        self.assertTrue(any(b['stufe'] == REVIEW.HINWEIS and 'eingebetteten Installer'
                            in b['text'] for b in befunde))


class VersionAngleichenSkriptTest(unittest.TestCase):
    """
    "140.16.0.0" aus der MSI und "140.16.0" in der Programmliste sind
    dieselbe Version. Verglichen wird nach dem Auffuellen auf gleich viele
    Stellen - nie nach dem Abschneiden der vierten.
    """

    def setUp(self):
        pfad = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'ofw-detect.opsiinc')
        with io.open(pfad, encoding='utf-8') as handle:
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


class UmgebungFeldTest(ProduktKulisse):
    """Das Feld Umgebungsvariablen: Text im Fenster, Tabelle in product.toml."""

    FELD = {'art': 'umgebung', 'beschriftung': 'Umgebungsvariablen'}

    def test_hin_und_zurueck(self):
        wert = REVIEW.aus_text('umgebung', 'FOO=a b\n\n BAR =x=y\n')
        self.assertEqual(wert, {'FOO': 'a b', 'BAR': 'x=y'})
        self.assertEqual(REVIEW.als_text('umgebung', wert), 'FOO=a b\nBAR=x=y')
        self.assertEqual(REVIEW.toml_wert('umgebung', wert),
                         '{ FOO = "a b", BAR = "x=y" }')
        self.assertIsNone(REVIEW.toml_wert('umgebung', {}))
        self.assertEqual(REVIEW.als_text('umgebung', None), '')

    def test_toml_ist_gueltig(self):
        import tomllib
        wert = {'A': 'C:\\Pfad\\x', 'B': "it's"}
        daten = tomllib.loads('environment = ' + REVIEW.toml_wert('umgebung', wert))
        self.assertEqual(daten['environment'], wert)

    def test_pruefung(self):
        self.assertEqual(REVIEW.pruefe_feldwert(self.FELD, ''), '')
        self.assertEqual(REVIEW.pruefe_feldwert(self.FELD, 'FOO=bar'), '')
        self.assertIn('NAME=Wert', REVIEW.pruefe_feldwert(self.FELD, 'FOO'))
        self.assertIn('zweimal', REVIEW.pruefe_feldwert(self.FELD, 'A=1\na=2'))
        self.assertIn('Anfuehrungszeichen', REVIEW.pruefe_feldwert(self.FELD, 'A=x"y'))
        self.assertIn('Variablenname', REVIEW.pruefe_feldwert(self.FELD, '1A=x'))

    def test_sichtbar_nur_wo_es_wirkt(self):
        feld = REVIEW.katalog_feld('install.environment')
        typen = REVIEW.typen_fuer_regel(feld['nur_bei_regel'])
        self.assertIn('inno', typen)
        self.assertIn('generic', typen)
        for typ in ('msi', 'advancedmsi', 'msu', 'files'):
            self.assertNotIn(typ, typen)

    def test_vorschau(self):
        zeile, meldung = REVIEW.vorschau_aufruf(
            'nsis', 'files/setup.exe', 'beispiel',
            {'install.environment': 'FOO=bar', 'install.args': '/D=C:\\x'})
        self.assertEqual(
            zeile,
            '"%System%\\cmd.exe" /D /S /C "set "FOO=bar" && '
            '"%ScriptPath%\\files\\setup.exe" /S /D=C:\\x"')
        self.assertEqual(meldung, '')

    def test_vorschau_bei_msi_nennt_den_grund(self):
        zeile, meldung = REVIEW.vorschau_aufruf(
            'msi', 'files/setup.msi', 'beispiel', {'install.environment': 'FOO=bar'})
        self.assertEqual(zeile, '')
        self.assertIn('Dienst', meldung)


class AlleAngabenTest(unittest.TestCase):
    """
    Stufe 1 von "product.toml vollstaendig im Panel": jeder einfache Wert,
    den generate.py liest, steht im Feldkatalog. Die Array-Tabellen
    ([[pre.registry]] usw.) sind hier bewusst nicht dabei.
    """

    ERWARTET = {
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
        kennungen = {REVIEW.feld_id(f) for f in REVIEW.FELDER}
        self.assertEqual(self.ERWARTET - kennungen, set())

    def test_argumente_aus_properties(self):
        args = self.feld('install.args')
        eigene = self.feld('install.property_args')
        self.assertIn('Argumente aus Properties', REVIEW.pruefe_feldwert(
            args, 'SERVER="{property:zabbix_server}"'))
        self.assertIn('$Name$', REVIEW.pruefe_feldwert(args, 'SERVER=$zabbix_server$'))
        self.assertEqual(REVIEW.pruefe_feldwert(
            eigene, 'SERVER="{property:zabbix_server}"\n-p {property:p}'), '')
        self.assertIn('keinen Platzhalter', REVIEW.pruefe_feldwert(eigene, '/quiet'))

    def test_erkennungswege_wie_im_bauwerkzeug(self):
        import sys
        sys.path.insert(0, REVIEW.BUILD_DIR)
        import generate
        self.assertEqual(REVIEW.ERKENNUNGSWEGE, generate.DETECT_MODES)

    def feld(self, kennung):
        return REVIEW.katalog_feld(kennung)

    def test_prioritaet(self):
        feld = self.feld('product.priority')
        self.assertEqual(REVIEW.pruefe_feldwert(feld, '-100'), '')
        self.assertEqual(REVIEW.pruefe_feldwert(feld, ''), '')
        self.assertIn('zwischen', REVIEW.pruefe_feldwert(feld, '101'))
        self.assertIn('ganze Zahl', REVIEW.pruefe_feldwert(feld, 'hoch'))
        self.assertEqual(REVIEW.aus_text('ganzzahl', '-5'), -5)
        self.assertEqual(REVIEW.toml_wert('ganzzahl', -5), '-5')

    def test_exitcodes(self):
        feld = self.feld('install.exitCodesOk')
        self.assertEqual(REVIEW.pruefe_feldwert(feld, '0, 3010, -1'), '')
        self.assertIn('keine ganze Zahl', REVIEW.pruefe_feldwert(feld, '0, x'))
        wert = REVIEW.aus_text('zahlenliste', '0, 3010')
        self.assertEqual(wert, [0, 3010])
        self.assertEqual(REVIEW.toml_wert('zahlenliste', wert), '[0, 3010]')
        self.assertEqual(REVIEW.als_text('zahlenliste', wert), '0, 3010')
        # Leer: der Eintrag entfaellt, es gilt die Vorgabe des Bauwerkzeugs.
        self.assertIsNone(REVIEW.toml_wert('zahlenliste', REVIEW.aus_text('zahlenliste', '')))

    def test_formen(self):
        guid = self.feld('detect.msiProductCode')
        self.assertEqual(REVIEW.pruefe_feldwert(
            guid, '{1294A4C5-9977-480F-9497-C0EA1E630130}'), '')
        self.assertIn('Form', REVIEW.pruefe_feldwert(guid, '1294A4C5'))
        build = self.feld('product.min_os_build')
        self.assertEqual(REVIEW.pruefe_feldwert(build, '26100.4061'), '')
        self.assertIn('Buildnummer', REVIEW.pruefe_feldwert(build, '24H2'))
        url = self.feld('source.url')
        self.assertIn('https://', REVIEW.pruefe_feldwert(url, 'ftp://x'))
        modus = self.feld('detect.mode')
        self.assertEqual(REVIEW.pruefe_feldwert(modus, 'kb'), '')
        self.assertEqual(REVIEW.pruefe_feldwert(modus, ''), '')
        self.assertIn('Moeglichkeiten', REVIEW.pruefe_feldwert(modus, 'registry'))

    def test_sichtbarkeit_aus_der_typtabelle(self):
        typen = lambda k: REVIEW.typen_fuer_regel(self.feld(k)['nur_bei_regel'])
        self.assertEqual(typen('source.transform'), ('msi',))
        self.assertIn('advancedmsi', typen('detect.msiProductCode'))
        self.assertNotIn('inno', typen('detect.msiProductCode'))
        self.assertNotIn('files', typen('source.url'))


class MehrzeiligTest(unittest.TestCase):
    """setze_wert() ersetzt einen \"\"\"...\"\"\"-Block als Ganzes."""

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
        self._ordner = tempfile.TemporaryDirectory()
        self.pfad = os.path.join(self._ordner.name, 'product.toml')
        with io.open(self.pfad, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(self.TOML)

    def tearDown(self):
        self._ordner.cleanup()

    def lies(self):
        import tomllib
        with io.open(self.pfad, encoding='utf-8') as handle:
            text = handle.read()
        return text, tomllib.loads(text)

    def test_mehrzeilig_ersetzen(self):
        neu = 'Neu mit "Anfuehrung" und C:\\Pfad\nzweite Zeile\ndritte'
        REVIEW.setze_wert(self.pfad, 'product', 'advice', neu, 'mehrzeilig')
        text, daten = self.lies()
        self.assertEqual(daten['product']['advice'], neu)
        self.assertEqual(daten['product']['priority'], 0)
        self.assertIn('priority = 0   # Kommentar', text)
        self.assertNotIn('Zweite [nicht] Zeile', text)
        self.assertTrue(text.startswith('# Kopf\n[product]\nid     = "x"\nadvice = """'))

    def test_einzeilig_und_wieder_mehrzeilig(self):
        REVIEW.setze_wert(self.pfad, 'product', 'advice', 'kurz', 'mehrzeilig')
        text, daten = self.lies()
        self.assertEqual(daten['product']['advice'], 'kurz')
        self.assertIn('advice = "kurz"\n', text)
        REVIEW.setze_wert(self.pfad, 'product', 'advice', 'a\nb', 'mehrzeilig')
        _text, daten = self.lies()
        self.assertEqual(daten['product']['advice'], 'a\nb')

    def test_entfernen(self):
        REVIEW.setze_wert(self.pfad, 'product', 'advice', '', 'ganzzahl')
        text, daten = self.lies()
        self.assertNotIn('advice', daten['product'])
        self.assertNotIn('Zeile', text)

    def test_nicht_endender_text(self):
        with io.open(self.pfad, 'w', encoding='utf-8') as handle:
            handle.write('[product]\nadvice = """offen\n')
        with self.assertRaises(REVIEW.ReviewError):
            REVIEW.setze_wert(self.pfad, 'product', 'advice', 'x', 'mehrzeilig')

    def test_post_nach_array_tabellen_anlegen(self):
        """[post] fehlt, [[post.registry]] steht schon da - bleibt gueltig."""
        REVIEW.setze_wert(self.pfad, 'post', 'services', ['Dienst'], 'liste')
        _text, daten = self.lies()
        self.assertEqual(daten['post']['services'], ['Dienst'])
        self.assertEqual(daten['post']['registry'][0]['name'], 'a')


class PaketversionVorschlagTest(ProduktKulisse):
    TOML = ('[product]\nid = "beispiel"\n\n[package]\nversion = 6\n\n'
            '[source]\ninstaller = "files/setup.msi"\ntype = "msi"\n')

    def pruefung(self, alt, neu):
        self.lege_an('beispiel', self.TOML)
        pruefung = REVIEW.sammle('beispiel', neu, alt)
        felder = {f['schluessel']: f for f in pruefung['felder']}
        return felder['package.version'], [b['text'] for b in pruefung['befunde']]

    def test_neue_version_schlaegt_1_vor(self):
        feld, befunde = self.pruefung({'version': '140.16.0.0'}, {'version': '140.17.0.0'})
        self.assertEqual((feld['bisher'], feld['vorschlag']), ('6', '1'))
        self.assertTrue(any('beginnt wieder bei 1' in b for b in befunde), befunde)

    def test_gleiche_version_bleibt(self):
        feld, _ = self.pruefung({'version': '140.16.0.0'}, {'version': '140.16.0.0'})
        self.assertEqual(feld['vorschlag'], '6')

    def test_ohne_vorigen_stand_nichts(self):
        feld, _ = self.pruefung({}, {'version': '140.17.0.0'})
        self.assertEqual(feld['vorschlag'], '6')


BLOCK_PRODUKT = r"""[product]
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


class BloeckeTest(ProduktKulisse):
    """
    Stufe 2: die Array-Tabellen im Fenster bearbeiten. Unveraendertes
    bleibt Zeichen fuer Zeichen stehen - geprueft am Text, nicht nur am
    gelesenen TOML.
    """

    def setUp(self):
        super().setUp()
        self.lege_an('beispiel', BLOCK_PRODUKT)

    def text(self):
        with io.open(os.path.join(REVIEW.ROOT, 'products', 'beispiel', 'product.toml'),
                     encoding='utf-8') as handle:
            return handle.read()

    def bloecke(self, name):
        return [dict(e, **{REVIEW.HERKUNFT: i}) for i, e in
                enumerate(REVIEW.lade_bloecke(REVIEW.lade_toml('beispiel'))[name])]

    def schreibe(self, name, eintraege):
        return REVIEW.setze_bloecke('beispiel', name, eintraege, log=lambda _z: None)

    def test_katalog_passt_zum_bauwerkzeug(self):
        import sys
        sys.path.insert(0, REVIEW.BUILD_DIR)
        import generate
        registry = REVIEW.block_def('pre.registry')['angaben']
        self.assertEqual({a['schluessel'] for a in registry}, generate.REGISTRY_ANGABEN)
        typen = next(a for a in registry if a['schluessel'] == 'type')['werte']
        self.assertEqual(set(typen), set(generate.REGISTRY_TYPEN))
        befehl = REVIEW.block_def('post.command')['angaben']
        self.assertEqual({a['schluessel'] for a in befehl}, generate.BEFEHL_ANGABEN)
        eigene = REVIEW.block_def('property')['angaben']
        self.assertEqual({a['schluessel'] for a in eigene}, generate.PROPERTY_ANGABEN)
        for block in REVIEW.BLOECKE:
            self.assertIn(block['gruppe'], REVIEW.GRUPPEN, block['name'])

    def test_unveraendert_nichts_geschrieben(self):
        vorher = self.text()
        for block in REVIEW.BLOECKE:
            self.assertFalse(self.schreibe(block['name'], self.bloecke(block['name'])))
        self.assertEqual(self.text(), vorher)

    def test_eine_angabe_aendern_laesst_den_rest_stehen(self):
        vorher = self.text()
        liste = self.bloecke('pre.registry')
        texte = REVIEW.block_texte('pre.registry', liste[0])
        texte['value'] = '5'
        liste[0] = dict(REVIEW.block_aus_texten('pre.registry', texte, liste[0]),
                        **{REVIEW.HERKUNFT: 0})
        self.assertTrue(self.schreibe('pre.registry', liste))

        self.assertEqual(self.text(), vorher.replace(
            'value = 1          # Kommentar bleibt', 'value = "5"        # Kommentar bleibt'))

    def test_unveraenderter_text_behaelt_den_datentyp(self):
        liste = self.bloecke('pre.registry')
        texte = REVIEW.block_texte('pre.registry', liste[0])
        self.assertEqual(REVIEW.block_aus_texten('pre.registry', texte, liste[0])['value'], 1)

    def test_entfernen_nimmt_den_kommentar_darueber_mit(self):
        self.schreibe('pre.registry', self.bloecke('pre.registry')[:1])
        text = self.text()
        self.assertNotIn('Erklaerung zum zweiten Eintrag', text)
        self.assertNotIn('"Zwei"', text)
        self.assertIn('# Richtlinie', text)
        self.assertEqual(len(tomllib.loads(text)['pre']['registry']), 1)

    def test_umsortieren(self):
        liste = self.bloecke('pre.registry')
        liste.reverse()
        self.schreibe('pre.registry', liste)
        namen = [e['name'] for e in tomllib.loads(self.text())['pre']['registry']]
        self.assertEqual(namen, ['Zwei', 'Eins'])
        self.assertLess(self.text().index('# Erklaerung'), self.text().index('"Eins"'))

    def test_neue_blockart_an_der_richtigen_stelle(self):
        befehl = REVIEW.block_aus_texten('post.command', {
            'name': 'Aufraeumen', 'run': 'Remove-Item "C:\\a b\\x"\n$x = \'y\'',
            'on_error': 'warn', 'when': 'always'})
        self.assertEqual(REVIEW.pruefe_block('post.command', [befehl]), '')
        self.schreibe('post.command', [befehl])

        text = self.text()
        self.assertLess(text.index('[[post.command]]'), text.index('[cleanup]'))
        gelesen = tomllib.loads(text)['post']['command'][0]
        self.assertEqual(gelesen['run'], 'Remove-Item "C:\\a b\\x"\n$x = \'y\'\n')
        self.assertIn("run      = " + "'" * 3, text)

    def test_befehl_mit_drei_hochkommas(self):
        befehl = REVIEW.block_aus_texten('pre.command', {
            'name': 'Hier', 'run': "$t = @'\n" + "'" * 3 + "\n'@\nWrite-Output \"\"\"x\"\"\""})
        self.schreibe('pre.command', [befehl])
        gelesen = tomllib.loads(self.text())['pre']['command'][0]['run']
        self.assertEqual(gelesen, befehl['run'])

    def test_property_mit_auswahl(self):
        prop = REVIEW.block_aus_texten('property', {
            'name': 'tls', 'type': 'unicode', 'description': 'TLS',
            'values': 'unencrypted\npsk\ncert', 'default': 'psk',
            'multivalue': 'nein', 'editable': 'nein', 'required': ''})
        self.assertEqual(prop, {'name': 'tls', 'type': 'unicode', 'description': 'TLS',
                                'values': ['unencrypted', 'psk', 'cert'],
                                'default': 'psk', 'multivalue': False,
                                'editable': False})
        self.assertEqual(REVIEW.pruefe_block('property', [prop]), '')
        self.schreibe('property', [prop])
        text = self.text()
        self.assertEqual(tomllib.loads(text)['property'], [prop])
        self.assertLess(text.index('[[property]]'), text.index('[install]'))

    def test_pruefung_wie_beim_bauen(self):
        falsch = REVIEW.block_aus_texten('pre.registry', {
            'key': 'HKEY_CURRENT_USER\\Software\\X', 'name': 'a', 'type': 'string',
            'value': 'b'})
        self.assertIn('HKEY_CURRENT_USER', REVIEW.pruefe_block('pre.registry', [falsch]))
        ohne = REVIEW.block_aus_texten('pre.command', {'name': 'x', 'run': ''})
        self.assertIn('PowerShell fehlt', REVIEW.pruefe_block('pre.command', [ohne]))
        doppelt = [{'name': 'a', 'type': 'unicode'}, {'name': 'a', 'type': 'unicode'}]
        self.assertIn('mehrfach', REVIEW.pruefe_block('property', doppelt))

    def test_property_args_gegen_die_properties(self):
        fehler = REVIEW.pruefe_bloecke(
            {'property': [{'name': 'da', 'type': 'unicode'}]},
            {'install.property_args': 'A={property:da}\nB={property:weg}'})
        self.assertEqual(len(fehler), 1)
        self.assertIn("'weg'", fehler[0])

    def test_ungueltiges_ergebnis_wird_nicht_geschrieben(self):
        vorher = self.text()
        with self.assertRaises(REVIEW.ReviewError):
            self.schreibe('pre.registry', [{'key': float('nan')}])
        self.assertEqual(self.text(), vorher)

    def test_schreibe_aenderungen_nimmt_bloecke_und_felder(self):
        prop = {'name': 'server', 'type': 'unicode', 'description': 'S', 'default': ''}
        REVIEW.schreibe_aenderungen('beispiel', {
            REVIEW.BLOECKE_SCHLUESSEL: {'property': [prop]},
            'install.args': '/quiet'}, log=lambda _z: None)
        gelesen = tomllib.loads(self.text())
        self.assertEqual(gelesen['property'], [prop])
        self.assertEqual(gelesen['install']['args'], '/quiet')

    def test_sammle_liefert_die_bloecke(self):
        pruefung = REVIEW.sammle('beispiel', {})
        self.assertEqual([e['name'] for e in pruefung['bloecke']['pre.registry']],
                         ['Eins', 'Zwei'])
        self.assertEqual(pruefung['bloecke']['payload'], [])


class LaufzeitbestandteileTest(unittest.TestCase):
    """
    Die Vorschau bildet nach, was ofw-install.opsiinc am Client an den
    festen Aufruf haengt. Kommt ein Bestandteil in runtime_args hinzu,
    muessen es beide Seiten kennen - sonst zeigt die Vorschau etwas
    anderes als der Client tut.
    """

    def test_client_und_vorschau_kennen_dieselben_bestandteile(self):
        bestandteile = set()
        for typ in REVIEW.bekannte_typen():
            bestandteile.update(REVIEW.typ_spec(typ).get('runtime_args', ()))
        wurzel = os.path.join(os.path.dirname(__file__), '..')
        with io.open(os.path.join(wurzel, 'common', 'CLIENT_DATA',
                                  'ofw-install.opsiinc'), encoding='utf-8') as handle:
            client = handle.read()
        with io.open(MODULE_PATH, encoding='utf-8') as handle:
            vorschau = handle.read()

        self.assertTrue(bestandteile)
        for teil in bestandteile:
            self.assertIn('"%ofwslot%" = "' + teil + '"', client, teil)
            self.assertIn('slot == "' + teil + '"', vorschau, teil)


class DellBiosSkriptTest(unittest.TestCase):
    """
    Der Ablauf eines BIOS-Updates in den opsi-Skripten. Auf einem echten
    Geraet ist er noch nicht gelaufen; diese Tests halten fest, was die
    Skripte tun sollen, damit es beim Umbauen nicht verloren geht.
    """

    @staticmethod
    def lies(name):
        pfad = os.path.join(os.path.dirname(__file__), '..', 'common',
                            'CLIENT_DATA', name)
        with io.open(pfad, encoding='utf-8') as handle:
            return handle.read()

    @staticmethod
    def block(text, sektion):
        return text.split('[' + sektion + ']', 1)[1].split('\n[', 1)[0]

    def test_erkennung_liest_die_laufende_firmware(self):
        block = self.block(self.lies('ofw-detect.opsiinc'), 'Sub_ofw_detect_bios')

        self.assertIn('SMBIOSBIOSVersion', block)

    def test_vergleich_enthaelt_keine_fremden_opsi_variablen(self):
        """
        powershellCall schreibt eine Sektion, und darin ersetzt
        opsi-script alles der Form $Name$. Erlaubt sind nur die
        Variablen, die bewusst eingesetzt werden.
        """
        block = self.block(self.lies('ofw-detect.opsiinc'),
                           'Sub_ofw_compare_bios_version')
        gefunden = set(__import__('re').findall(r'\$\w+\$', block))

        self.assertTrue(gefunden <= {'$BiosCompare$', '$FoundVersion$',
                                     '$ProductVersion$'}, gefunden)

    def test_kein_zweiter_neustart_fuer_firmware(self):
        """Die Windows-Merker sagen ueber eine Firmware nichts."""
        block = self.block(self.lies('ofw-detect.opsiinc'),
                           'Sub_ofw_verify_after_reboot')

        self.assertIn('if $DetectMode$ = "bios"\n\t\tSet $OfwTmp$ = "false"\n'
                      '\tendif\n\tif ($OfwTmp$ = "true") and ($StageAttempt$ = "1")',
                      block)

    def test_vorbedingungen(self):
        text = self.lies('ofw-core.opsiinc')
        block = self.block(text, 'Sub_ofw_preflight_dell')

        for teil in ('Manufacturer', 'Win32_Battery', 'PowerOnline',
                     'ProtectionStatus'):
            self.assertIn(teil, block)
        # Nicht in der zweiten Stufe: dort wird nur nachgeprueft.
        self.assertIn('($InstallerType$ = "delldup") and not($Stage$ = '
                      '"awaiting-reboot")', text)

    def test_kennwortfehler_wird_erklaert(self):
        self.assertIn('if $ExitCode$ = "7"', self.lies('ofw-core.opsiinc'))

    def test_nichts_zu_tun_startet_nicht_neu(self):
        """Code 3 hiess vorher: Neustart und eine Nachpruefung, die scheitert."""
        self.assertIn('($VerifyAfterReboot$ = "true") and ($ExitNothingToDo$ = "false")',
                      self.lies('ofw-install.opsiinc'))

    def test_neue_variablen_sind_deklariert(self):
        text = self.lies('declarations.opsiinc')

        for name in ('$BiosCompare$', '$ExitNothingToDo$'):
            self.assertIn('DefVar ' + name, text)


class VersionAusDemDateinamenTest(ProduktKulisse):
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

    RAHMEN = {
        'version': '18.05',
        'version_trusted': False,
        'version_note': 'Die Datei ist ein selbstentpackender Rahmen.',
        'detected_type': 'generic',
    }

    def pruefe(self, probe, toml=None):
        self.lege_an('beispiel', toml or self.EXE)
        pruefung = REVIEW.sammle('beispiel', probe, neu_angelegt=False)
        felder = {f['schluessel']: f for f in pruefung['felder']}
        return felder['source.version'], pruefung['befunde']

    def texte(self, befunde, stufe):
        return [b['text'] for b in befunde if b['stufe'] == stufe]

    def test_feld_wird_vorbelegt_wenn_die_datei_nichts_hergibt(self):
        probe = dict(self.RAHMEN,
                     version_im_namen='140.14.0',
                     version_im_namen_quelle='Dateiname Firefox Setup 140.14.0.msi')

        feld, befunde = self.pruefe(probe)

        self.assertEqual(feld['bisher'], '')
        self.assertEqual(feld['vorschlag'], '140.14.0')
        fehler = ' '.join(self.texte(befunde, REVIEW.FEHLER))
        self.assertIn('140.14.0', fehler)
        self.assertIn('Firefox Setup 140.14.0.msi', fehler)
        self.assertIn('pruefen', fehler)

    def test_ohne_vorschlag_bleibt_der_bisherige_text(self):
        """
        Nicht jeder Name traegt eine Version - "vc_redist.x64.exe" etwa.
        Dann bleibt es beim Hinweis, den Wert einzutragen.
        """
        probe = dict(self.RAHMEN, version_im_namen='', version_im_namen_quelle='')

        feld, befunde = self.pruefe(probe)

        self.assertEqual(feld['vorschlag'], '')
        fehler = ' '.join(self.texte(befunde, REVIEW.FEHLER))
        self.assertIn('nicht verwendbar', fehler)
        self.assertIn('im Feld Version eintragen', fehler)

    def test_steht_schon_eine_version_da_wird_nichts_ueberschrieben(self):
        """
        Wer die Version einmal von Hand nachgetragen hat, soll sie beim
        naechsten Analysieren nicht gegen einen Vorschlag tauschen.
        """
        toml = self.EXE.replace('version   = ""', 'version   = "140.3.0"')
        probe = dict(self.RAHMEN,
                     version_im_namen='140.14.0',
                     version_im_namen_quelle='Dateiname Firefox Setup 140.14.0.msi')

        feld, _befunde = self.pruefe(probe, toml)

        self.assertEqual(feld['bisher'], '140.3.0')
        self.assertEqual(feld['vorschlag'], '140.3.0')

    def test_die_lesbare_version_bleibt_unangetastet(self):
        """
        Der Regelfall: die Datei antwortet. Dann bleibt das Feld leer -
        leer heisst "Wert aus der Datei", und das soll es auch bleiben.
        """
        probe = {'version': '8.9.8', 'version_trusted': True, 'version_note': '',
                 'detected_type': 'generic', 'version_im_namen': '8.9.8',
                 'version_im_namen_quelle': 'Dateiname npp.8.9.8.Installer.x64.msi'}

        feld, befunde = self.pruefe(probe)

        self.assertEqual(feld['vorschlag'], '')
        self.assertEqual(self.texte(befunde, REVIEW.WARNUNG), [])

    def test_widerspruch_zwischen_datei_und_name(self):
        """
        Der Anlass: in products/python3-13 zeigte die Download-Adresse
        auf die 3.14.7. Die Datei war die richtige, die Adresse nicht -
        beim naechsten Laden waere das falsche Programm gekommen.
        """
        probe = {'version': '3.13.15150.0', 'version_trusted': True,
                 'version_note': '', 'detected_type': 'generic',
                 'version_im_namen': '3.14.7',
                 'version_im_namen_quelle': 'Dateiname python-3.14.7-amd64.exe'}

        _feld, befunde = self.pruefe(probe)

        warnung = ' '.join(self.texte(befunde, REVIEW.WARNUNG))
        self.assertIn('3.13.15150.0', warnung)
        self.assertIn('3.14.7', warnung)
        self.assertIn('Adresse', warnung)

    def test_verschieden_genau_geschrieben_ist_kein_widerspruch(self):
        """
        Die MSI nennt vier Stellen, der Hersteller zwei: "26.03" und
        "26.03.00.0" sind dieselbe Fassung. Eine Meldung darueber stuende
        bei fast jedem Produkt und waere reines Rauschen.
        """
        for datei, name in (('26.03.00.0', '26.03'),
                            ('21.0.12.101', '21.0.12.1'),
                            ('0.85.0.0', '0.85')):
            with self.subTest(datei=datei):
                probe = {'version': datei, 'version_trusted': True,
                         'version_note': '', 'detected_type': 'generic',
                         'version_im_namen': name,
                         'version_im_namen_quelle': 'Pfad /' + name + '/'}

                _feld, befunde = self.pruefe(probe)

                self.assertEqual(self.texte(befunde, REVIEW.WARNUNG), [])

    def test_windows_update_bekommt_keinen_vorschlag(self):
        """
        Ein Windows-Update hat keine Version - eingetragen wird das
        Erscheinungsdatum. Ein Wert aus dem Dateinamen waere dort immer
        falsch: "windows11.0-kb..." ist das Betriebssystem.
        """
        toml = self.EXE.replace('type      = "generic"', 'type      = "msu"')
        probe = {'version': '', 'version_trusted': False,
                 'version_note': 'Ein Windows-Update traegt keine Version.',
                 'detected_type': 'msu', 'version_im_namen': '11.0',
                 'version_im_namen_quelle': 'Dateiname windows11.0-kb5121003-x64.msu'}

        feld, befunde = self.pruefe(probe, toml)

        self.assertEqual(feld['vorschlag'], '')
        fehler = ' '.join(self.texte(befunde, REVIEW.FEHLER))
        self.assertIn('Erscheinungsdatum', fehler)
        self.assertNotIn('11.0', fehler)


class DellBiosVorlageTest(unittest.TestCase):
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


class SkalierungsfaktorTest(unittest.TestCase):
    """
    Der Bruch, mit dem Tk ein Symbol genau auf 160x160 bringt.

    Rein rechnerisch und deshalb ohne Tk testbar - das ist der Grund,
    warum die Funktion in review.py steht und nicht im Panel.
    """

    def test_uebliche_symbolgroessen(self):
        from fractions import Fraction
        for kante, erwartet in ((512, Fraction(5, 16)),
                                (1024, Fraction(5, 32)),
                                (300, Fraction(8, 15)),
                                (320, Fraction(1, 2)),
                                (256, Fraction(5, 8))):
            self.assertEqual(REVIEW.skalierungsfaktor(kante), erwartet, kante)

    def test_der_bruch_trifft_genau(self):
        """Kein Rundungsrest: kante mal Bruch ergibt exakt die Zielkante."""
        ziel = REVIEW.icon_kante()
        for kante in (512, 1024, 300, 320, 256, 200):
            faktor = REVIEW.skalierungsfaktor(kante)

            self.assertEqual(kante * faktor, ziel, kante)

    def test_passende_groesse_wird_nicht_angefasst(self):
        self.assertIsNone(REVIEW.skalierungsfaktor(REVIEW.icon_kante()))

    def test_kleinere_bilder_werden_nicht_aufgeblasen(self):
        """Vergroessern durch Punktabtastung saehe klobig aus."""
        self.assertIsNone(REVIEW.skalierungsfaktor(128))
        self.assertIsNone(REVIEW.skalierungsfaktor(100))

    def test_krumme_kantenlaenge_wird_abgelehnt(self):
        """
        Der Test, der die Explosion des Zwischenbildes verhindert. Bei
        161 waere der Bruch 160/161 - Tk muesste erst auf 25 760 Punkte
        hochzoomen, ueber 600 Megapunkte fuer ein Symbol.
        """
        self.assertIsNone(REVIEW.skalierungsfaktor(161))
        self.assertIsNone(REVIEW.skalierungsfaktor(337))

    def test_das_zwischenbild_bleibt_im_rahmen(self):
        """Was durchkommt, muss auch bezahlbar sein."""
        for kante in range(161, 4200):
            faktor = REVIEW.skalierungsfaktor(kante)
            if faktor is None:
                continue

            self.assertLessEqual(kante * faktor.numerator,
                                 REVIEW.MAX_ZWISCHENKANTE, kante)


class BildfeldTest(unittest.TestCase):
    def test_das_bild_steht_im_katalog(self):
        feld = REVIEW.katalog_feld('product.icon')

        self.assertIsNotNone(feld)
        self.assertEqual(feld['art'], 'datei')
        self.assertEqual(feld['gruppe'], 'Produkt')

    def test_endungen_kommen_aus_der_typtabelle(self):
        """Keine zweite Liste - die stand hier schon einmal doppelt."""
        self.assertIn('.png', REVIEW.icon_endungen())
        self.assertIn('.bmp', REVIEW.icon_endungen())

    def test_erlaubte_endungen_werden_angenommen(self):
        feld = {'art': 'datei', 'beschriftung': 'Bild'}
        for name in ('icon.png', 'logo.BMP', 'x.jpeg', ''):
            self.assertEqual(REVIEW.pruefe_feldwert(feld, name), '', name)

    def test_falsche_endung_wird_abgelehnt(self):
        feld = {'art': 'datei', 'beschriftung': 'Bild'}
        meldung = REVIEW.pruefe_feldwert(feld, 'icon.ico')

        self.assertIn('.ico', meldung)
        self.assertIn('.png', meldung)


if __name__ == '__main__':
    unittest.main()
