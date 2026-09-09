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
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win',
                           'review.py')
SPEC = importlib.util.spec_from_file_location('review', MODULE_PATH)
REVIEW = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REVIEW)


class InstallerLogDumpTest(unittest.TestCase):
    def test_verwendet_keine_ungueltige_getsublist_syntax(self):
        pfad = os.path.join(
            os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
            'ofw-core.opsiinc'
        )
        with io.open(pfad, encoding='utf-8') as handle:
            text = handle.read()

        self.assertNotIn('getSubList(-60, -1, $OfwList$)', text)
        self.assertIn('Get-Content -Path', text)
        self.assertIn('-Tail 60', text)


class TypenMitTest(unittest.TestCase):
    def test_findet_die_typen_mit_buildnummern_erkennung(self):
        self.assertEqual(REVIEW.typen_mit('detect_mode', 'osbuild'), ('msu',))

    def test_unbekannte_eigenschaft_liefert_nichts(self):
        self.assertEqual(REVIEW.typen_mit('gibtesnicht', 'egal'), ())


class OsBuildErkennungTest(unittest.TestCase):
    def test_staged_but_not_applied_ist_im_framework_vermerkt(self):
        pfad = os.path.join(
            os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
            'ofw-detect.opsiinc'
        )
        with io.open(pfad, encoding='utf-8') as handle:
            text = handle.read()

        self.assertIn('staged-but-not-applied', text)
        self.assertIn('CurrentBuild + UBR', text)
        self.assertIn('LcuVersion', text)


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

        self.assertIn('command', felder)
        self.assertEqual(felder['command']['nur_bei_typ'], ('generic',))

    def test_targetbuild_steht_auch_bei_einem_msi_produkt_bereit(self):
        felder = self.felder(self.lege_an('beispiel', MSI_PRODUKT))

        self.assertIn('targetBuild', felder)
        self.assertEqual(felder['targetBuild']['nur_bei_typ'], ('msu',))

    def test_uebrige_felder_haben_keine_typbindung(self):
        felder = self.felder(self.lege_an('beispiel', MSI_PRODUKT))

        for schluessel in ('name', 'description', 'type', 'version',
                           'displayName'):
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

        self.assertIn('versionCommand', felder)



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


if __name__ == '__main__':
    unittest.main()
