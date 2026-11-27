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
from unittest.mock import patch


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


def _folder(tmpdir, readme=README, version_json=None):
    """Legt einen Update-Ordner an, wie der Fetcher ihn hinterlaesst."""
    path = os.path.join(tmpdir, 'KB5094126_2026-06-09_Cumulative-25H2-x64')
    os.makedirs(path)
    with io.open(os.path.join(path, MSU_NAME), 'w') as handle:
        handle.write('nicht wirklich ein Update')
    if readme is not None:
        with io.open(os.path.join(path, 'readme.md'), 'w',
                     encoding='utf-8') as handle:
            handle.write(readme)
    if version_json is not None:
        with io.open(os.path.join(path, 'version.json'), 'w',
                     encoding='utf-8') as handle:
            handle.write(json.dumps(version_json))
    return os.path.join(path, MSU_NAME)


class ReadmeTest(unittest.TestCase):
    def test_liest_alles_aus_der_readme(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _folder(tmpdir)
            info = MSU.knowledge_about(msu, {})

        self.assertEqual(info['origin'], 'readme.md')
        self.assertEqual(info['build'], '26200.8655')
        self.assertEqual(info['version'], '2026.06.09')
        self.assertEqual(info['kb'], 'KB5094126')
        self.assertEqual(info['sha256'], '93078133CA46')
        self.assertEqual(info['size'], 3032505601)
        self.assertIn('UnknownError', info['signature'])
        self.assertIn('OS Builds 26200.8655', info['description'])

    def test_ohne_readme_bleibt_nur_die_kb_nummer(self):
        """Aus dem Dateinamen laesst sich die KB lesen, sonst nichts."""
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _folder(tmpdir, readme=None)
            info = MSU.knowledge_about(msu, {})

        self.assertEqual(info.get('kb'), 'KB5094126')
        self.assertFalse(info.get('build'))
        self.assertFalse(info.get('version'))


class PackageIdentityTest(unittest.TestCase):
    XML = b'''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="urn:schemas-microsoft-com:asm.v3" action="install">
  <assemblyIdentity name="Package_for_DotNetRollup_481"
    version="10.0.9363.1" language="neutral" processorArchitecture="amd64"
    publicKeyToken="31bf3856ad364e35" />
  <source location="%configsetroot%\\Windows11.0-KB5127690-x64-NDP481.CAB" />
</package>
'''
    EXPECTED = (
        'Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1')

    def test_builds_cbs_package_name_from_update_xml(self):
        self.assertEqual(MSU.package_name_from_xml(self.XML), self.EXPECTED)

    def test_rejects_package_name_with_quotes(self):
        malicious = self.XML.replace(
            b"Package_for_DotNetRollup_481",
            b"Package_&quot;for_DotNetRollup_481")
        self.assertEqual(MSU.package_name_from_xml(malicious), "")

    def test_extracts_only_xml_member_from_msu(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, 'update.msu')
            with open(path, 'wb') as handle:
                handle.write(b'not expanded by the test double')

            def expand_xml(command, **kwargs):
                self.assertEqual(command[1], '-F:*.xml')
                self.assertEqual(command[2], path)
                self.assertTrue(os.path.isdir(command[3]))
                self.assertFalse(kwargs.get("text", False))
                with open(os.path.join(command[3], 'update.xml'), 'wb') as handle:
                    handle.write(self.XML)
                return type('Completed', (), {'returncode': 0})()

            with patch.object(MSU.subprocess, 'run', side_effect=expand_xml) as run:
                result = MSU.package_name_from_msu(path)

        self.assertEqual(result, self.EXPECTED)
        run.assert_called_once()

    def test_knowledge_about_adds_identity_from_the_msu(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = _folder(tmpdir, readme=None)
            with patch.object(MSU, 'package_name_from_msu',
                              return_value=self.EXPECTED):
                info = MSU.knowledge_about(path, {})

        self.assertEqual(info['package_name'], self.EXPECTED)


class SourceOrderTest(unittest.TestCase):
    """
    Der Fall, der das Verfahren ueberhaupt erst noetig gemacht hat: zwei
    Downloads derselben KB-Nummer mit verschiedener Groesse und
    Pruefsumme.
    """

    CENTRAL = {
        MSU_NAME: {
            'sha256': '7A1E9EC5F215',          # anderer Lauf, andere Datei
            'size': 5111500010,
            'build': '26200.8655',
            'version': '2026.06.09',
            'name': 'Windows 11 25H2 - Kumulatives Update',
            'product_id': 'win11-25h2-cumulative',
            'origin': 'manifest.json',
        }
    }

    def test_readme_schlaegt_manifest_bei_der_pruefsumme(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _folder(tmpdir)
            info = MSU.knowledge_about(msu, self.CENTRAL)

        self.assertEqual(info['sha256'], '93078133CA46')
        self.assertEqual(info['size'], 3032505601)

    def test_manifest_liefert_name_und_produkt_id(self):
        """
        Die Ausnahme von der Regel: diese beiden Felder sind gepflegt,
        die readme.md kennt statt eines Namens nur ihre Kategorie.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _folder(tmpdir)
            info = MSU.knowledge_about(msu, self.CENTRAL)

        self.assertEqual(info['name'], 'Windows 11 25H2 - Kumulatives Update')
        self.assertEqual(info['product_id'], 'win11-25h2-cumulative')

    def test_version_json_schlaegt_readme(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _folder(tmpdir, version_json={
                'targetBuild': '26200.9001',
                'releaseDate': '2026-08-11',
                'files': [{'name': MSU_NAME, 'sha256': 'AAAA', 'size': 42}],
            })
            info = MSU.knowledge_about(msu, {})

        self.assertEqual(info['origin'], 'version.json')
        self.assertEqual(info['build'], '26200.9001')
        self.assertEqual(info['version'], '2026.08.11')
        self.assertEqual(info['sha256'], 'AAAA')
        # Was version.json nicht nennt, kommt weiter aus der readme.md.
        self.assertEqual(info['kb'], 'KB5094126')


class BuildNumberTest(unittest.TestCase):
    def test_eindeutige_buildnummer_aus_dem_titel(self):
        self.assertEqual(
            MSU.build_from_title('... x64-based Systems (KB5094126) (26200.8655)'),
            '26200.8655')

    def test_mehrere_buildnummern_liefern_nichts(self):
        """
        Nennt ein Titel Builds fuer mehrere Windows-Ausgaben, ist nicht
        entscheidbar, welcher gemeint ist. Dann lieber leer lassen und
        fragen, als den falschen zu nehmen.
        """
        self.assertEqual(
            MSU.build_from_title('Update (26200.8655) und (26100.8655)'), '')

    def test_kein_treffer_bleibt_leer(self):
        self.assertEqual(MSU.build_from_title('Irgendein Update ohne Nummer'), '')


class CheckResultTest(unittest.TestCase):
    BASE = {'product_id': 'win11-25h2-cumulative', 'version': '2026.06.09',
             'build': '26200.8655'}

    def test_vollstaendige_angaben_werden_akzeptiert(self):
        self.assertEqual(
            MSU.check(self.BASE, ['/pfad/' + MSU_NAME], MSU_NAME), [])

    def test_registryform_der_buildnummer_wird_abgelehnt(self):
        values = dict(self.BASE, build='10.0.26200.8655')
        error = MSU.check(values, ['/pfad/' + MSU_NAME], MSU_NAME)

        self.assertEqual(len(error), 1)
        self.assertIn("ohne das fuehrende '10.0.'", error[0])

    def test_version_muss_ein_datum_sein(self):
        values = dict(self.BASE, version='1.2.3')
        error = MSU.check(values, ['/pfad/' + MSU_NAME], MSU_NAME)

        self.assertEqual(len(error), 1)
        self.assertIn('JJJJ.MM.TT', error[0])

    def test_ohne_zielmarkierung_kein_uebernehmen(self):
        error = MSU.check(self.BASE, ['/pfad/' + MSU_NAME], '')

        self.assertTrue(any('Ziel' in f for f in error))

    def test_unzulaessige_produkt_id_wird_abgelehnt(self):
        values = dict(self.BASE, product_id='Win11 Update')
        error = MSU.check(values, ['/pfad/' + MSU_NAME], MSU_NAME)

        self.assertTrue(any('opsi-Produkt-ID' in f for f in error))

    def test_kb_nummer_ersetzt_die_buildnummer(self):
        """
        Nur ein Kumulativupdate aendert die Windows-Buildnummer. Ein
        .NET-Rollup kommt genauso als .msu und tut es nicht - fuer das
        eine Buildnummer zu verlangen hiess, nach etwas zu suchen, das
        dieses Update gar nicht anfasst.
        """
        values = dict(self.BASE, build='', kb='KB5120708')
        target = 'windows11.0-kb5120708-x64.msu'

        self.assertEqual(
            MSU.check(values, ['/pfad/' + target], target), [])

    def test_ohne_build_und_ohne_kb_bleibt_es_ein_fehler(self):
        values = dict(self.BASE, build='', kb='')
        error = MSU.check(values, ['/pfad/' + MSU_NAME], MSU_NAME)

        self.assertEqual(len(error), 1)
        self.assertIn('Ziel-Buildnummer', error[0])
        self.assertIn('KB-Nummer', error[0])


class SuggestionTest(unittest.TestCase):
    def test_vorschlag_nennt_die_herkunft_je_feld(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _folder(tmpdir)
            values = MSU.suggestion([msu], {})

        self.assertEqual(values['build'], '26200.8655')
        self.assertEqual(values['version'], '2026.06.09')
        self.assertEqual(values['sources']['build'], 'readme.md')


class IdentityReadingTest(unittest.TestCase):
    """Format zuerst, Ergebnis merken, Fehlschlag nicht merken, Warnung nur wo sinnvoll."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def file(self, head, name='update.msu'):
        path = os.path.join(self.folder, name)
        with open(path, 'wb') as handle:
            handle.write(head + b'rest of the container')
        return path

    def expand(self, returncode=0, xml=None, error=None):
        def run(command, **_kwargs):
            if error:
                raise error
            if xml is not None:
                with open(os.path.join(command[3], 'update.xml'), 'wb') as handle:
                    handle.write(xml)
            return type('Completed', (), {'returncode': returncode})()
        return patch.object(MSU.subprocess, 'run', side_effect=run)

    def test_wim_is_not_handed_to_expand(self):
        path = self.file(b'MSWIM\0\0\0')
        with self.expand() as run:
            self.assertEqual(MSU.read_package_name(path), '')
        run.assert_not_called()
        self.assertTrue(MSU.is_wim(path))
        self.assertFalse(MSU.is_wim(self.file(b'MSCF', 'cab.msu')))
        self.assertFalse(MSU.is_wim(os.path.join(self.folder, 'fehlt.msu')))

    def test_an_empty_result_is_remembered(self):
        path = self.file(b'MSCF')
        self.assertIsNone(MSU.cached_package_name(path))
        with self.expand() as run:
            self.assertEqual(MSU.read_package_name(path), '')
            self.assertEqual(MSU.read_package_name(path), '')
        run.assert_called_once()
        self.assertEqual(MSU.cached_package_name(path), '')

    def test_a_changed_file_is_read_again(self):
        path = self.file(b'MSCF')
        with self.expand() as run:
            MSU.read_package_name(path)
            with open(path, 'ab') as handle:
                handle.write(b' and more')
            MSU.read_package_name(path)
        self.assertEqual(run.call_count, 2)

    def test_a_failure_is_not_remembered(self):
        for number, options in enumerate((
                {'returncode': 1},
                {'error': MSU.subprocess.TimeoutExpired('expand.exe', 30)},
                {'error': OSError('kein expand.exe')})):
            path = self.file(b'MSCF', 'f{0}.msu'.format(number))
            with self.expand(**options) as run:
                self.assertIsNone(MSU.read_package_name(path), options)
                self.assertEqual(MSU.package_name_from_msu(path), '')
            self.assertEqual(run.call_count, 2)
            self.assertIsNone(MSU.cached_package_name(path))

    def test_knowledge_about_without_identity_runs_nothing(self):
        path = self.file(b'MSCF')
        with self.expand() as run:
            MSU.knowledge_about(path, {}, identity=False)
        run.assert_not_called()

    def test_warning_only_for_a_cabinet_without_build_and_identity(self):
        cab = self.file(b'MSCF')
        self.assertIn('liess sich nicht lesen', MSU.identity_warning(cab, {}))
        self.assertEqual(MSU.identity_warning(cab, {'build': '26200.1'}), '')
        self.assertEqual(MSU.identity_warning(cab, {'package_name': 'x'}), '')
        self.assertEqual(MSU.identity_warning(self.file(b'MSWIM', 'w.msu'), {}), '')
        self.assertEqual(MSU.identity_warning(os.path.join(self.folder, 'fehlt'), {}), '')


if __name__ == '__main__':
    unittest.main()


class SizeCheckResultTest(unittest.TestCase):
    """
    Die Groesse wird VOR dem Kopieren geprueft. Der Sinn ist die
    Reihenfolge: ein abgebrochener Download faellt so in einer Sekunde
    auf, nicht erst nach dem Kopieren von drei Gigabyte.
    """

    def test_passende_groesse_geht_durch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            file = os.path.join(tmpdir, 'x.msu')
            with io.open(file, 'w') as handle:
                handle.write('12345')
            MSU.check_size(file, 5)

    def test_abweichende_groesse_bricht_ab(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            file = os.path.join(tmpdir, 'x.msu')
            with io.open(file, 'w') as handle:
                handle.write('12345')
            with self.assertRaises(MSU.MsuError) as case:
                MSU.check_size(file, 3032505601)

        self.assertIn('unvollstaendig', str(case.exception))

    def test_ohne_angekuendigte_groesse_wird_nicht_geprueft(self):
        """Ohne Begleitdatei gibt es keinen Sollwert - das ist kein Fehler."""
        with tempfile.TemporaryDirectory() as tmpdir:
            file = os.path.join(tmpdir, 'x.msu')
            with io.open(file, 'w') as handle:
                handle.write('12345')
            MSU.check_size(file, None)


class VersionJsonSignatureTest(unittest.TestCase):
    def test_signaturstatus_aus_version_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            msu = _folder(tmpdir, readme=None, version_json={
                'targetBuild': '26200.8655',
                'releaseDate': '2026-06-09',
                'files': [{'name': MSU_NAME, 'signature': 'Valid / Microsoft'}],
            })
            info = MSU.knowledge_about(msu, {})

        self.assertEqual(info['signature'], 'Valid / Microsoft')


class TargetAndBuildTest(unittest.TestCase):
    """
    Formular und Zieldatei muessen dasselbe Update beschreiben. Sonst
    wuerde die eine Datei gebaut und die Buildnummer der anderen
    nachgewiesen - jeder Client meldete nach dem Neustart einen
    Fehlschlag, und im Paket sieht alles richtig aus.
    """

    BASE = {'product_id': 'win11-25h2-cumulative', 'version': '2026.06.09',
             'build': '26200.8655'}

    def test_passender_build_geht_durch(self):
        self.assertEqual(
            MSU.check(self.BASE, ['/pfad/' + MSU_NAME], MSU_NAME,
                       target_build='26200.8655'), [])

    def test_abweichender_build_wird_gemeldet(self):
        error = MSU.check(self.BASE, ['/pfad/' + MSU_NAME], MSU_NAME,
                            target_build='26200.9168')

        self.assertEqual(len(error), 1)
        self.assertIn('26200.9168', error[0])
        self.assertIn('26200.8655', error[0])

    def test_ohne_bekannten_build_wird_nicht_gemeckert(self):
        """Ohne Begleitdatei gibt es nichts zu vergleichen."""
        self.assertEqual(
            MSU.check(self.BASE, ['/pfad/' + MSU_NAME], MSU_NAME,
                       target_build=''), [])


class VersionJsonWriteTest(unittest.TestCase):
    """
    Nach dem Uebernehmen muss das Produkt selbst wissen, was es ist -
    sonst steht beim naechsten Oeffnen wieder "Es fehlt die Version".
    """

    def _apply(self, root, source):
        # Echte Pruefsumme: der Kopiervorgang verifiziert sie, und ein
        # erfundener Wert wuerde hier - zu Recht - abbrechen.
        entries = [{'source': source, 'name': MSU_NAME, 'target': True,
                      'sha256': MSU.sha256(source),
                      'size': os.path.getsize(source),
                      'signature': 'Valid / Microsoft'}]
        values = {'product_id': 'testprodukt', 'version': '2026.06.09',
                 'build': '26200.8655', 'name': 'Testprodukt',
                 'description': 'Beschreibung', 'kb': 'KB5094126'}
        old_root = MSU.ROOT
        MSU.ROOT = root
        try:
            MSU.apply('testprodukt', entries, values, log=lambda _t: None)
        finally:
            MSU.ROOT = old_root

    def test_version_json_wird_neben_die_product_toml_gelegt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            source = _folder(tmpdir)
            root = os.path.join(tmpdir, 'repo')
            os.makedirs(os.path.join(root, 'products'))
            self._apply(root, source)
            product_dir = os.path.join(root, 'products', 'testprodukt')

            self.assertTrue(os.path.isfile(
                os.path.join(product_dir, 'version.json')))
            # NICHT in files/ - das Verzeichnis wandert vollstaendig ins
            # Paket und damit auf jeden Client.
            self.assertFalse(os.path.isfile(
                os.path.join(product_dir, 'files', 'version.json')))

            with io.open(os.path.join(product_dir, 'version.json'),
                         encoding='utf-8') as handle:
                data = json.load(handle)

        self.assertEqual(data['targetBuild'], '26200.8655')
        self.assertEqual(data['releaseDate'], '2026-06-09')
        self.assertEqual(len(data['files'][0]['sha256']), 64)
        self.assertEqual(data['files'][0]['signature'], 'Valid / Microsoft')
        self.assertTrue(data['files'][0]['target'])

    def test_produkt_kennt_sich_danach_wieder(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            source = _folder(tmpdir)
            root = os.path.join(tmpdir, 'repo')
            os.makedirs(os.path.join(root, 'products'))
            self._apply(root, source)
            known = MSU.known_product('testprodukt', root=root)

        self.assertEqual(known['version'], '2026.06.09')
        self.assertEqual(known['build'], '26200.8655')
        self.assertEqual(known['name'], 'Testprodukt')
        self.assertEqual(
            len(known['files'][MSU_NAME.lower()]['sha256']), 64)


class HandoverOrderTest(unittest.TestCase):
    def test_falscher_quellhash_behaelt_vorhandene_msu(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            files_dir = os.path.join(tmpdir, 'products', 'testprodukt', 'files')
            os.makedirs(files_dir)
            old = os.path.join(files_dir, 'alt.msu')
            with io.open(old, 'w') as handle:
                handle.write('funktionierendes altes Update')
            source = os.path.join(tmpdir, 'neu.msu')
            with io.open(source, 'w') as handle:
                handle.write('beschaedigte neue Datei')
            entries = [{'source': source, 'name': 'neu.msu', 'target': True,
                          'sha256': '0' * 64,
                          'size': os.path.getsize(source)}]
            values = {'product_id': 'testprodukt', 'version': '2026.06.09',
                     'build': '26200.8655', 'name': 'Testprodukt',
                     'description': '', 'kb': ''}
            old_root = MSU.ROOT
            MSU.ROOT = tmpdir
            try:
                with self.assertRaises(MSU.MsuError):
                    MSU.apply('testprodukt', entries, values,
                                    log=lambda _t: None)
            finally:
                MSU.ROOT = old_root

            self.assertTrue(os.path.isfile(old))
            self.assertFalse(os.path.exists(os.path.join(files_dir, 'neu.msu')))


class BackfillTest(unittest.TestCase):
    """
    Liegt die .msu schon im Produkt, steht keine Begleitdatei mehr
    daneben. Ohne Nachrechnen bliebe in der version.json nur der
    Dateiname - und damit waere sie kein Beleg mehr dafuer, WELCHE
    Datei eingespielt wurde. Genau dafuer gibt es sie aber, denn die
    .msu selbst ist zu gross fuer git.
    """

    def _product_with_file(self, root):
        files_dir = os.path.join(root, 'products', 'testprodukt', 'files')
        os.makedirs(files_dir)
        with io.open(os.path.join(files_dir, MSU_NAME), 'w') as handle:
            handle.write('schon im Produkt')
        return files_dir

    def _apply_without_source(self, root):
        entries = [{'source': '', 'name': MSU_NAME, 'target': True,
                      'sha256': '', 'size': None, 'signature': ''}]
        values = {'product_id': 'testprodukt', 'version': '2026.06.09',
                 'build': '26200.8655', 'name': 'Testprodukt',
                 'description': 'Beschreibung', 'kb': 'KB5094126'}
        old_root = MSU.ROOT
        MSU.ROOT = root
        try:
            MSU.apply('testprodukt', entries, values, log=lambda _t: None)
        finally:
            MSU.ROOT = old_root

    def test_pruefsumme_und_groesse_werden_nachgerechnet(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            files_dir = self._product_with_file(tmpdir)
            expected = MSU.sha256(os.path.join(files_dir, MSU_NAME))
            self._apply_without_source(tmpdir)
            with io.open(os.path.join(tmpdir, 'products', 'testprodukt',
                                      'version.json'), encoding='utf-8') as h:
                data = json.load(h)

        file = data['files'][0]
        self.assertEqual(file['sha256'], expected)
        self.assertEqual(file['size'], len('schon im Produkt'))

    def test_kb_und_beschreibung_landen_in_der_version_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._product_with_file(tmpdir)
            self._apply_without_source(tmpdir)
            with io.open(os.path.join(tmpdir, 'products', 'testprodukt',
                                      'version.json'), encoding='utf-8') as h:
                data = json.load(h)

        self.assertEqual(data['kb'], 'KB5094126')
        self.assertEqual(data['description'], 'Beschreibung')

    def test_zweiter_lauf_behaelt_die_werte(self):
        """
        Beim zweiten Uebernehmen darf nichts verlorengehen - auch dann
        nicht, wenn die Datei nur noch "liegt bereits im Produkt" ist.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            files_dir = self._product_with_file(tmpdir)
            expected = MSU.sha256(os.path.join(files_dir, MSU_NAME))
            self._apply_without_source(tmpdir)
            self._apply_without_source(tmpdir)
            known = MSU.known_product('testprodukt', root=tmpdir)

        self.assertEqual(known['files'][MSU_NAME.lower()]['sha256'], expected)
        self.assertEqual(known['kb'], 'KB5094126')


class CommandLinePackageNameTest(unittest.TestCase):
    """
    main() baut die Werte von Hand auf. Fehlt dort die CBS-Paketidentitaet,
    meldet check() sie als Widerspruch zur Zieldatei, und der Import bricht
    bei jeder MSU ab, die eine enthaelt.
    """

    PACKAGE = ('Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~'
               '10.0.9363.1')

    def run_main(self, *extra, package=PACKAGE, build=''):
        applied = []
        known = {'version': '2026.10.13', 'kb': 'KB5127690', 'build': build,
                 'package_name': package, 'name': 'Testprodukt',
                 'description': '', 'product_id': 'testprodukt'}
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, 'windows11.0-kb5127690-x64.msu')
            with io.open(path, 'w') as handle:
                handle.write('x')
            with patch.object(MSU, 'knowledge_about', return_value=dict(known)), \
                    patch.object(MSU, 'manifest_path', return_value=''), \
                    patch.object(MSU, 'apply',
                                 side_effect=lambda *args: applied.append(args)), \
                    patch('sys.stdout', new_callable=io.StringIO), \
                    patch('sys.stderr', new_callable=io.StringIO) as err:
                code = MSU.main(['msuimport.py', '--produkt', 'testprodukt',
                                 *extra, path])
        return code, applied, err.getvalue()

    def test_identity_from_the_file_is_passed_on(self):
        code, applied, err = self.run_main()
        self.assertEqual(code, 0, err)
        self.assertEqual(applied[0][2]['package_name'], self.PACKAGE)

    def test_explicit_kb_keeps_the_identity(self):
        # Die KB bleibt Metadatum; erkannt wird wie im Fenster ueber die Identitaet.
        code, applied, err = self.run_main('--kb', 'kb5127690')
        self.assertEqual(code, 0, err)
        values = applied[0][2]
        self.assertEqual((values['kb'], values['build'], values['package_name']),
                         ('KB5127690', '', self.PACKAGE))

    def test_without_identity_nothing_changes(self):
        code, applied, err = self.run_main(package='')
        self.assertEqual(code, 0, err)
        self.assertEqual(applied[0][2]['package_name'], '')
