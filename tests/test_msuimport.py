"""
Tests fuer bin/win/msuimport.py - die Uebernahme von Windows-Updates.

Der Schwerpunkt liegt auf zwei Dingen, die auf einem Client teuer
scheitern wuerden:

  * der Ziel-Buildnummer. An ihr entscheidet sich, ob das Update
    eingespielt wird, und an ihr wird nach dem Neustart nachgewiesen,
    dass es ankam. Ein falscher Wert faellt beim Bauen nicht auf.
  * der Reihenfolge der Quellen. Liegt neben der .msu eine readme.md,
    beschreibt sie GENAU DIESE Datei; ein zentrales Manifest beschreibt
    dagegen einen Lauf des Ladewerkzeugs. Weichen die Pruefsummen ab,
    wuerde die falsche Wahl eine einwandfreie Datei verwerfen.
"""

import importlib.util
import io
import json
import os
import tempfile
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win',
                           'msuimport.py')
SPEC = importlib.util.spec_from_file_location('msuimport', MODULE_PATH)
MSU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MSU)


README = """\
# 2026-06 Cumulative Update for Windows 11, version 25H2 for x64-based Systems \
(KB5094126) (26200.8655)

| Feld | Wert |
|------|------|
| Kategorie | Kumulatives Update 25H2 (LCU+SSU) |
| KB | KB5094126 |
| Erscheinungsdatum | 2026-06-09 |
| Zielprodukt | Windows 11 Version 25H2 |
| Architektur | x64 |

## Dateien

| Datei | Groesse (Bytes) | SHA256 | Signatur |
|-------|-----------------|--------|----------|
| windows11.0-kb5094126-x64.msu | 3032505601 | `93078133CA46` | UnknownError / NICHT Microsoft |

## Beschreibung / Changelog

June 9, 2026-KB5094126 (OS Builds 26200.8655 and 26100.8655)

---

> Dieses Verzeichnis ist fuer die spaetere Verpackung als OPSI-Produkt vorbereitet.
"""

MSU_NAME = 'windows11.0-kb5094126-x64.msu'


def _ordner(tmpdir, readme=README, version_json=None):
    """Legt einen Update-Ordner an, wie der Fetcher ihn hinterlaesst."""
    pfad = os.path.join(tmpdir, 'KB5094126_2026-06-09_Cumulative-25H2-x64')
    os.makedirs(pfad)
    with io.open(os.path.join(pfad, MSU_NAME), 'w') as handle:
        handle.write('nicht wirklich ein Update')
    if readme is not None:
        with io.open(os.path.join(pfad, 'readme.md'), 'w',
                     encoding='utf-8') as handle:
            handle.write(readme)
    if version_json is not None:
        with io.open(os.path.join(pfad, 'version.json'), 'w',
                     encoding='utf-8') as handle:
            handle.write(json.dumps(version_json))
    return os.path.join(pfad, MSU_NAME)


class ReadmeTest(unittest.TestCase):
    def test_liest_alles_aus_der_readme(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _ordner(tmpdir)
            info = MSU.wissen_ueber(msu, {})

        self.assertEqual(info['herkunft'], 'readme.md')
        self.assertEqual(info['build'], '26200.8655')
        self.assertEqual(info['version'], '2026.06.09')
        self.assertEqual(info['kb'], 'KB5094126')
        self.assertEqual(info['sha256'], '93078133CA46')
        self.assertEqual(info['groesse'], 3032505601)
        self.assertIn('UnknownError', info['signatur'])
        self.assertIn('OS Builds 26200.8655', info['beschreibung'])

    def test_ohne_readme_bleibt_nur_die_kb_nummer(self):
        """Aus dem Dateinamen laesst sich die KB lesen, sonst nichts."""
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _ordner(tmpdir, readme=None)
            info = MSU.wissen_ueber(msu, {})

        self.assertEqual(info.get('kb'), 'KB5094126')
        self.assertFalse(info.get('build'))
        self.assertFalse(info.get('version'))


class QuellenreihenfolgeTest(unittest.TestCase):
    """
    Der Fall, der das Verfahren ueberhaupt erst noetig gemacht hat: zwei
    Downloads derselben KB-Nummer mit verschiedener Groesse und
    Pruefsumme.
    """

    ZENTRAL = {
        MSU_NAME: {
            'sha256': '7A1E9EC5F215',          # anderer Lauf, andere Datei
            'groesse': 5111500010,
            'build': '26200.8655',
            'version': '2026.06.09',
            'name': 'Windows 11 25H2 - Kumulatives Update',
            'produkt_id': 'win11-25h2-cumulative',
            'herkunft': 'manifest.json',
        }
    }

    def test_readme_schlaegt_manifest_bei_der_pruefsumme(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _ordner(tmpdir)
            info = MSU.wissen_ueber(msu, self.ZENTRAL)

        self.assertEqual(info['sha256'], '93078133CA46')
        self.assertEqual(info['groesse'], 3032505601)

    def test_manifest_liefert_name_und_produkt_id(self):
        """
        Die Ausnahme von der Regel: diese beiden Felder sind gepflegt,
        die readme.md kennt statt eines Namens nur ihre Kategorie.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _ordner(tmpdir)
            info = MSU.wissen_ueber(msu, self.ZENTRAL)

        self.assertEqual(info['name'], 'Windows 11 25H2 - Kumulatives Update')
        self.assertEqual(info['produkt_id'], 'win11-25h2-cumulative')

    def test_version_json_schlaegt_readme(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _ordner(tmpdir, version_json={
                'targetBuild': '26200.9001',
                'releaseDate': '2026-08-11',
                'files': [{'name': MSU_NAME, 'sha256': 'AAAA', 'size': 42}],
            })
            info = MSU.wissen_ueber(msu, {})

        self.assertEqual(info['herkunft'], 'version.json')
        self.assertEqual(info['build'], '26200.9001')
        self.assertEqual(info['version'], '2026.08.11')
        self.assertEqual(info['sha256'], 'AAAA')
        # Was version.json nicht nennt, kommt weiter aus der readme.md.
        self.assertEqual(info['kb'], 'KB5094126')


class BuildnummerTest(unittest.TestCase):
    def test_eindeutige_buildnummer_aus_dem_titel(self):
        self.assertEqual(
            MSU.build_aus_titel('... x64-based Systems (KB5094126) (26200.8655)'),
            '26200.8655')

    def test_mehrere_buildnummern_liefern_nichts(self):
        """
        Nennt ein Titel Builds fuer mehrere Windows-Ausgaben, ist nicht
        entscheidbar, welcher gemeint ist. Dann lieber leer lassen und
        fragen, als den falschen zu nehmen.
        """
        self.assertEqual(
            MSU.build_aus_titel('Update (26200.8655) und (26100.8655)'), '')

    def test_kein_treffer_bleibt_leer(self):
        self.assertEqual(MSU.build_aus_titel('Irgendein Update ohne Nummer'), '')


class PruefungTest(unittest.TestCase):
    BASIS = {'produkt_id': 'win11-25h2-cumulative', 'version': '2026.06.09',
             'build': '26200.8655'}

    def test_vollstaendige_angaben_werden_akzeptiert(self):
        self.assertEqual(
            MSU.pruefe(self.BASIS, ['/pfad/' + MSU_NAME], MSU_NAME), [])

    def test_registryform_der_buildnummer_wird_abgelehnt(self):
        werte = dict(self.BASIS, build='10.0.26200.8655')
        fehler = MSU.pruefe(werte, ['/pfad/' + MSU_NAME], MSU_NAME)

        self.assertEqual(len(fehler), 1)
        self.assertIn("ohne das fuehrende '10.0.'", fehler[0])

    def test_version_muss_ein_datum_sein(self):
        werte = dict(self.BASIS, version='1.2.3')
        fehler = MSU.pruefe(werte, ['/pfad/' + MSU_NAME], MSU_NAME)

        self.assertEqual(len(fehler), 1)
        self.assertIn('JJJJ.MM.TT', fehler[0])

    def test_ohne_zielmarkierung_kein_uebernehmen(self):
        fehler = MSU.pruefe(self.BASIS, ['/pfad/' + MSU_NAME], '')

        self.assertTrue(any('Ziel' in f for f in fehler))

    def test_unzulaessige_produkt_id_wird_abgelehnt(self):
        werte = dict(self.BASIS, produkt_id='Win11 Update')
        fehler = MSU.pruefe(werte, ['/pfad/' + MSU_NAME], MSU_NAME)

        self.assertTrue(any('opsi-Produkt-ID' in f for f in fehler))

    def test_kb_nummer_ersetzt_die_buildnummer(self):
        """
        Nur ein Kumulativupdate aendert die Windows-Buildnummer. Ein
        .NET-Rollup kommt genauso als .msu und tut es nicht - fuer das
        eine Buildnummer zu verlangen hiess, nach etwas zu suchen, das
        dieses Update gar nicht anfasst.
        """
        werte = dict(self.BASIS, build='', kb='KB5120708')

        self.assertEqual(
            MSU.pruefe(werte, ['/pfad/' + MSU_NAME], MSU_NAME), [])

    def test_ohne_build_und_ohne_kb_bleibt_es_ein_fehler(self):
        werte = dict(self.BASIS, build='', kb='')
        fehler = MSU.pruefe(werte, ['/pfad/' + MSU_NAME], MSU_NAME)

        self.assertEqual(len(fehler), 1)
        self.assertIn('Ziel-Buildnummer', fehler[0])
        self.assertIn('KB-Nummer', fehler[0])


class VorschlagTest(unittest.TestCase):
    def test_vorschlag_nennt_die_herkunft_je_feld(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _ordner(tmpdir)
            werte = MSU.vorschlag([msu], {})

        self.assertEqual(werte['build'], '26200.8655')
        self.assertEqual(werte['version'], '2026.06.09')
        self.assertEqual(werte['quellen']['build'], 'readme.md')


if __name__ == '__main__':
    unittest.main()


class GroessenpruefungTest(unittest.TestCase):
    """
    Die Groesse wird VOR dem Kopieren geprueft. Der Sinn ist die
    Reihenfolge: ein abgebrochener Download faellt so in einer Sekunde
    auf, nicht erst nach dem Kopieren von drei Gigabyte.
    """

    def test_passende_groesse_geht_durch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            datei = os.path.join(tmpdir, 'x.msu')
            with io.open(datei, 'w') as handle:
                handle.write('12345')
            MSU.pruefe_groesse(datei, 5)

    def test_abweichende_groesse_bricht_ab(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            datei = os.path.join(tmpdir, 'x.msu')
            with io.open(datei, 'w') as handle:
                handle.write('12345')
            with self.assertRaises(MSU.MsuError) as fall:
                MSU.pruefe_groesse(datei, 3032505601)

        self.assertIn('unvollstaendig', str(fall.exception))

    def test_ohne_angekuendigte_groesse_wird_nicht_geprueft(self):
        """Ohne Begleitdatei gibt es keinen Sollwert - das ist kein Fehler."""
        with tempfile.TemporaryDirectory() as tmpdir:
            datei = os.path.join(tmpdir, 'x.msu')
            with io.open(datei, 'w') as handle:
                handle.write('12345')
            MSU.pruefe_groesse(datei, None)


class VersionJsonSignaturTest(unittest.TestCase):
    def test_signaturstatus_aus_version_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _ordner(tmpdir, readme=None, version_json={
                'targetBuild': '26200.8655',
                'releaseDate': '2026-06-09',
                'files': [{'name': MSU_NAME, 'signature': 'Valid / Microsoft'}],
            })
            info = MSU.wissen_ueber(msu, {})

        self.assertEqual(info['signatur'], 'Valid / Microsoft')


class ZielUndBuildTest(unittest.TestCase):
    """
    Formular und Zieldatei muessen dasselbe Update beschreiben. Sonst
    wuerde die eine Datei gebaut und die Buildnummer der anderen
    nachgewiesen - jeder Client meldete nach dem Neustart einen
    Fehlschlag, und im Paket sieht alles richtig aus.
    """

    BASIS = {'produkt_id': 'win11-25h2-cumulative', 'version': '2026.06.09',
             'build': '26200.8655'}

    def test_passender_build_geht_durch(self):
        self.assertEqual(
            MSU.pruefe(self.BASIS, ['/pfad/' + MSU_NAME], MSU_NAME,
                       ziel_build='26200.8655'), [])

    def test_abweichender_build_wird_gemeldet(self):
        fehler = MSU.pruefe(self.BASIS, ['/pfad/' + MSU_NAME], MSU_NAME,
                            ziel_build='26200.9168')

        self.assertEqual(len(fehler), 1)
        self.assertIn('26200.9168', fehler[0])
        self.assertIn('26200.8655', fehler[0])

    def test_ohne_bekannten_build_wird_nicht_gemeckert(self):
        """Ohne Begleitdatei gibt es nichts zu vergleichen."""
        self.assertEqual(
            MSU.pruefe(self.BASIS, ['/pfad/' + MSU_NAME], MSU_NAME,
                       ziel_build=''), [])


class VersionJsonSchreibenTest(unittest.TestCase):
    """
    Nach dem Uebernehmen muss das Produkt selbst wissen, was es ist -
    sonst steht beim naechsten Oeffnen wieder "Es fehlt die Version".
    """

    def _uebernehmen(self, wurzel, quelle):
        # Echte Pruefsumme: der Kopiervorgang verifiziert sie, und ein
        # erfundener Wert wuerde hier - zu Recht - abbrechen.
        eintraege = [{'quelle': quelle, 'name': MSU_NAME, 'ziel': True,
                      'sha256': MSU.sha256(quelle),
                      'groesse': os.path.getsize(quelle),
                      'signatur': 'Valid / Microsoft'}]
        werte = {'produkt_id': 'testprodukt', 'version': '2026.06.09',
                 'build': '26200.8655', 'name': 'Testprodukt',
                 'beschreibung': 'Beschreibung', 'kb': 'KB5094126'}
        alte_wurzel = MSU.ROOT
        MSU.ROOT = wurzel
        try:
            MSU.uebernehmen('testprodukt', eintraege, werte, log=lambda _t: None)
        finally:
            MSU.ROOT = alte_wurzel

    def test_version_json_wird_neben_die_product_toml_gelegt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            quelle = _ordner(tmpdir)
            wurzel = os.path.join(tmpdir, 'repo')
            os.makedirs(os.path.join(wurzel, 'products'))
            self._uebernehmen(wurzel, quelle)
            produkt_dir = os.path.join(wurzel, 'products', 'testprodukt')

            self.assertTrue(os.path.isfile(
                os.path.join(produkt_dir, 'version.json')))
            # NICHT in files/ - das Verzeichnis wandert vollstaendig ins
            # Paket und damit auf jeden Client.
            self.assertFalse(os.path.isfile(
                os.path.join(produkt_dir, 'files', 'version.json')))

            with io.open(os.path.join(produkt_dir, 'version.json'),
                         encoding='utf-8') as handle:
                daten = json.load(handle)

        self.assertEqual(daten['targetBuild'], '26200.8655')
        self.assertEqual(daten['releaseDate'], '2026-06-09')
        self.assertEqual(len(daten['files'][0]['sha256']), 64)
        self.assertEqual(daten['files'][0]['signature'], 'Valid / Microsoft')
        self.assertTrue(daten['files'][0]['target'])

    def test_produkt_kennt_sich_danach_wieder(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            quelle = _ordner(tmpdir)
            wurzel = os.path.join(tmpdir, 'repo')
            os.makedirs(os.path.join(wurzel, 'products'))
            self._uebernehmen(wurzel, quelle)
            bekannt = MSU.bekanntes_produkt('testprodukt', wurzel=wurzel)

        self.assertEqual(bekannt['version'], '2026.06.09')
        self.assertEqual(bekannt['build'], '26200.8655')
        self.assertEqual(bekannt['name'], 'Testprodukt')
        self.assertEqual(
            len(bekannt['dateien'][MSU_NAME.lower()]['sha256']), 64)


class UebernahmeReihenfolgeTest(unittest.TestCase):
    def test_falscher_quellhash_behaelt_vorhandene_msu(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            files_dir = os.path.join(tmpdir, 'products', 'testprodukt', 'files')
            os.makedirs(files_dir)
            alt = os.path.join(files_dir, 'alt.msu')
            with io.open(alt, 'w') as handle:
                handle.write('funktionierendes altes Update')
            quelle = os.path.join(tmpdir, 'neu.msu')
            with io.open(quelle, 'w') as handle:
                handle.write('beschaedigte neue Datei')
            eintraege = [{'quelle': quelle, 'name': 'neu.msu', 'ziel': True,
                          'sha256': '0' * 64,
                          'groesse': os.path.getsize(quelle)}]
            werte = {'produkt_id': 'testprodukt', 'version': '2026.06.09',
                     'build': '26200.8655', 'name': 'Testprodukt',
                     'beschreibung': '', 'kb': ''}
            alte_wurzel = MSU.ROOT
            MSU.ROOT = tmpdir
            try:
                with self.assertRaises(MSU.MsuError):
                    MSU.uebernehmen('testprodukt', eintraege, werte,
                                    log=lambda _t: None)
            finally:
                MSU.ROOT = alte_wurzel

            self.assertTrue(os.path.isfile(alt))
            self.assertFalse(os.path.exists(os.path.join(files_dir, 'neu.msu')))


class NachtragenTest(unittest.TestCase):
    """
    Liegt die .msu schon im Produkt, steht keine Begleitdatei mehr
    daneben. Ohne Nachrechnen bliebe in der version.json nur der
    Dateiname - und damit waere sie kein Beleg mehr dafuer, WELCHE
    Datei eingespielt wurde. Genau dafuer gibt es sie aber, denn die
    .msu selbst ist zu gross fuer git.
    """

    def _produkt_mit_datei(self, wurzel):
        files_dir = os.path.join(wurzel, 'products', 'testprodukt', 'files')
        os.makedirs(files_dir)
        with io.open(os.path.join(files_dir, MSU_NAME), 'w') as handle:
            handle.write('schon im Produkt')
        return files_dir

    def _uebernehmen_ohne_quelle(self, wurzel):
        eintraege = [{'quelle': '', 'name': MSU_NAME, 'ziel': True,
                      'sha256': '', 'groesse': None, 'signatur': ''}]
        werte = {'produkt_id': 'testprodukt', 'version': '2026.06.09',
                 'build': '26200.8655', 'name': 'Testprodukt',
                 'beschreibung': 'Beschreibung', 'kb': 'KB5094126'}
        alte_wurzel = MSU.ROOT
        MSU.ROOT = wurzel
        try:
            MSU.uebernehmen('testprodukt', eintraege, werte, log=lambda _t: None)
        finally:
            MSU.ROOT = alte_wurzel

    def test_pruefsumme_und_groesse_werden_nachgerechnet(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            files_dir = self._produkt_mit_datei(tmpdir)
            erwartet = MSU.sha256(os.path.join(files_dir, MSU_NAME))
            self._uebernehmen_ohne_quelle(tmpdir)
            with io.open(os.path.join(tmpdir, 'products', 'testprodukt',
                                      'version.json'), encoding='utf-8') as h:
                daten = json.load(h)

        datei = daten['files'][0]
        self.assertEqual(datei['sha256'], erwartet)
        self.assertEqual(datei['size'], len('schon im Produkt'))

    def test_kb_und_beschreibung_landen_in_der_version_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._produkt_mit_datei(tmpdir)
            self._uebernehmen_ohne_quelle(tmpdir)
            with io.open(os.path.join(tmpdir, 'products', 'testprodukt',
                                      'version.json'), encoding='utf-8') as h:
                daten = json.load(h)

        self.assertEqual(daten['kb'], 'KB5094126')
        self.assertEqual(daten['description'], 'Beschreibung')

    def test_zweiter_lauf_behaelt_die_werte(self):
        """
        Beim zweiten Uebernehmen darf nichts verlorengehen - auch dann
        nicht, wenn die Datei nur noch "liegt bereits im Produkt" ist.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            files_dir = self._produkt_mit_datei(tmpdir)
            erwartet = MSU.sha256(os.path.join(files_dir, MSU_NAME))
            self._uebernehmen_ohne_quelle(tmpdir)
            self._uebernehmen_ohne_quelle(tmpdir)
            bekannt = MSU.bekanntes_produkt('testprodukt', wurzel=tmpdir)

        self.assertEqual(bekannt['dateien'][MSU_NAME.lower()]['sha256'], erwartet)
        self.assertEqual(bekannt['kb'], 'KB5094126')
