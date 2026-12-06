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
import json
import os
import shutil
import tempfile
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'build',
                           'generate.py')
SPEC = importlib.util.spec_from_file_location('generate', MODULE_PATH)
GEN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GEN)


class InlineLiteralSafetyTest(unittest.TestCase):
    def test_steuerzeichen_werden_mit_variablenkontext_abgelehnt(self):
        for code in [code for code in range(32) if code != 9] + [127]:
            with self.subTest(code=code):
                with self.assertRaisesRegex(GEN.BuildError, r"\$InstallerArgs\$.*U\+"):
                    GEN.set_line("InstallerArgs", "first" + chr(code) + "second")

    def test_alle_literalwege_weisen_zeilenumbrueche_ab(self):
        for render in (GEN.o_str, GEN.o_expression):
            for value in ("first\nsecond", 'a"b\'c\rnext'):
                with self.subTest(render=render.__name__, value=value):
                    with self.assertRaises(GEN.BuildError):
                        render(value)

    def test_tab_pfade_und_unicode_bleiben_unveraendert(self):
        value = "C:\\Programme\\Test\t--name=Gr\u00fc\u00dfe"
        self.assertEqual(GEN.o_str(value), '"' + value + '"')
        self.assertEqual(GEN.o_str('say "hello"'), "'say \"hello\"'")
        self.assertEqual(GEN.o_expression('a"b\'c'), '"a" + \'"\' + "b\'c"')


class PayloadSafetyTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.product = os.path.join(self.folder.name, "product")
        self.payload = os.path.join(self.product, "payload")
        os.makedirs(self.payload)
        self.write_file("plugins/sub/tool.dll")

    def write_file(self, relative):
        path = os.path.join(self.payload, *relative.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("synthetic payload")
        return path

    def config(self, source="plugins", target="C:\\App"):
        return {"payload": [{"from": source, "to": target}]}

    def symlink(self, source, target, directory=False):
        try:
            os.symlink(target, source, target_is_directory=directory)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("Windows erlaubt hier keine symbolischen Links.")
            raise

    def test_normale_unterordner_mit_beiden_trennern(self):
        for source in ("plugins/sub", "plugins\\sub", "./plugins//sub/."):
            with self.subTest(source=source):
                pairs, files = GEN.collect_payload(self.product, self.config(source))
                self.assertEqual(pairs, [("plugins\\sub", "C:\\App")])
                self.assertEqual(files, ["C:\\App\\tool.dll"])

    def test_leere_quelle_und_altform_bedeuten_payload_wurzel(self):
        for cfg in (self.config(""), self.config("."),
                    {"post": {"payload_target": "C:\\App"}}):
            with self.subTest(cfg=cfg):
                self.assertEqual(
                    GEN.collect_payload(self.product, cfg),
                    ([("", "C:\\App")], ["C:\\App\\plugins\\sub\\tool.dll"]))

    def test_absolut_laufwerk_unc_und_parent_vor_verzeichnislauf_abweisen(self):
        from unittest.mock import patch
        for source in ("/tmp", "\\rooted", "C:\\external", "C:relative",
                       "\\\\server\\share", "\\\\?\\C:\\external",
                       "..", "../payload-other", "plugins\\..\\outside",
                       "plugins/../sub"):
            with self.subTest(source=source), patch.object(GEN.os, "walk") as walk:
                with self.assertRaisesRegex(GEN.BuildError, "payload.*from"):
                    GEN.collect_payload(self.product, self.config(source))
                walk.assert_not_called()

    def test_trennzeichen_auch_in_quelle_vor_verzeichnislauf_abweisen(self):
        from unittest.mock import patch
        for source, target in (("a|b", "C:\\App"), ("a>>b", "C:\\App"),
                               ("plugins", "C:\\App|other")):
            with self.subTest(source=source, target=target):
                with patch.object(GEN.os, "walk") as walk:
                    with self.assertRaises(GEN.BuildError):
                        GEN.collect_payload(self.product, self.config(source, target))
                    walk.assert_not_called()

    def test_steuerzeichen_in_payload_quelle_und_ziel(self):
        for source, target in (("plugins\nother", "C:\\App"),
                               ("plugins", "C:\\App\nother")):
            with self.subTest(source=source, target=target):
                with self.assertRaisesRegex(GEN.BuildError, "payload"):
                    GEN.collect_payload(self.product, self.config(source, target))

    def test_randstaendige_steuerzeichen_werden_nicht_weggetrimmt(self):
        for source, target in (("\nplugins", "C:\\App"),
                               ("plugins", "C:\\App\r")):
            with self.subTest(source=source, target=target):
                with self.assertRaisesRegex(GEN.BuildError, "U\\+"):
                    GEN.collect_payload(self.product, self.config(source, target))

    def test_unlesbare_payload_wurzel_ist_auch_ohne_mapping_ein_fehler(self):
        from unittest.mock import patch
        lstat = os.lstat

        def denied(path, *args, **kwargs):
            if path == self.payload:
                raise PermissionError(13, "denied", path)
            return lstat(path, *args, **kwargs)

        with patch.object(GEN.os, "lstat", side_effect=denied):
            with self.assertRaisesRegex(GEN.BuildError, "denied"):
                GEN.collect_payload(self.product, {})

    def test_dateiliste_enthaelt_keine_aehnlich_benannten_nachbarordner(self):
        self.write_file("plugins-other/unrelated.dll")
        self.assertEqual(
            GEN.collect_payload(self.product, self.config())[1],
            ["C:\\App\\sub\\tool.dll"])

    def test_fehlende_und_leere_quellen_bleiben_fehler(self):
        os.makedirs(os.path.join(self.payload, "empty"))
        for source in ("missing", "empty"):
            with self.subTest(source=source), self.assertRaises(GEN.BuildError):
                GEN.collect_payload(self.product, self.config(source))

    def test_dateilinks_auch_in_nicht_ausgewaehlten_ordnern_abweisen(self):
        external = os.path.join(self.folder.name, "external.txt")
        with open(external, "w", encoding="utf-8") as handle:
            handle.write("not packaged")
        self.symlink(os.path.join(self.payload, "external.txt"), external)
        with self.assertRaisesRegex(GEN.BuildError, "Link|Verknuepfung"):
            GEN.collect_payload(self.product, self.config())

    def test_interne_und_defekte_links_werden_ebenfalls_abgewiesen(self):
        link = os.path.join(self.payload, "alias.dll")
        for target in (os.path.join(self.payload, "plugins", "sub", "tool.dll"),
                       os.path.join(self.folder.name, "missing")):
            with self.subTest(target=target):
                self.symlink(link, target)
                try:
                    with self.assertRaisesRegex(GEN.BuildError, "Link|Verknuepfung"):
                        GEN.collect_payload(self.product, self.config())
                finally:
                    os.unlink(link)

    def test_verzeichnislink_wird_nicht_durchlaufen(self):
        self.symlink(os.path.join(self.payload, "cycle"), self.payload, directory=True)
        with self.assertRaisesRegex(GEN.BuildError, "Link|Verknuepfung"):
            GEN.collect_payload(self.product, self.config())

    @unittest.skipUnless(os.name == "nt", "Windows-Verzeichnisverknuepfung")
    def test_windows_junction_auch_ohne_payload_mapping_abweisen(self):
        import subprocess
        external = os.path.join(self.folder.name, "external")
        os.makedirs(external)
        link = os.path.join(self.payload, "junction")
        subprocess.run([os.environ["COMSPEC"], "/c", "mklink", "/J", link, external],
                       check=True, capture_output=True)
        with self.assertRaisesRegex(GEN.BuildError, "Link|Verknuepfung"):
            GEN.collect_payload(self.product, {})

    def test_payload_wurzel_darf_selbst_kein_link_sein(self):
        linked_product = os.path.join(self.folder.name, "linked-product")
        os.makedirs(linked_product)
        self.symlink(os.path.join(linked_product, "payload"), self.payload, directory=True)
        with self.assertRaisesRegex(GEN.BuildError, "Link|Verknuepfung"):
            GEN.collect_payload(linked_product, {})

    def test_verzeichnisfehler_wird_nicht_als_leere_payload_verschluckt(self):
        from unittest.mock import patch

        def denied(path, **kwargs):
            onerror = kwargs.get("onerror")
            if onerror:
                onerror(PermissionError(13, "denied", path))
            return iter(())

        with patch.object(GEN.os, "walk", side_effect=denied):
            with self.assertRaisesRegex(GEN.BuildError, "denied"):
                GEN.collect_payload(self.product, self.config())


class SelfextractTest(unittest.TestCase):
    """
    Eine EXE, die von sich aus still laeuft. Der ganze Sinn des Typs ist,
    dass [install] command entfaellt - genau der Eintrag, dessen Fehlen
    den Bau frueher abbrechen liess.
    """

    def test_ruft_schlicht_die_datei_auf(self):
        command = GEN.render_install_command(
            'selfextract', 'mpam-fe.exe', 'intern_defender', {})

        self.assertEqual(
            command, '"%ScriptPath%\\files\\mpam-fe.exe"')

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

    PATTERN = GEN.re.compile(r"\$\w+\$")

    def test_powershell_ohne_abschliessendes_dollar_ist_erlaubt(self):
        for command in (
            "(Get-MpComputerStatus).AMProductVersion",
            "(Get-ItemProperty 'HKLM:\\SOFTWARE\\X').Version",
            "Get-Item x | ForEach-Object { $_.VersionInfo.FileVersion }",
            '$k = Get-Item x; "$($k.Length)"',
        ):
            self.assertIsNone(self.PATTERN.search(command), command)

    def test_opsi_script_variable_wird_erkannt(self):
        for command in ("echo $ProductId$",
                       "(Get-Item $InstallerPath$).VersionInfo"):
            self.assertIsNotNone(self.PATTERN.search(command), command)


class VersionCleanUpTest(unittest.TestCase):
    """sanitize_version: dieselbe Regel fuer Bau, Server-Liste und Panel."""

    def test_build_metadaten_fallen_weg(self):
        self.assertEqual(GEN.sanitize_version('1.3.315+420b08b2a9'), '1.3.315')
        with self.assertRaises(GEN.BuildError):
            GEN.sanitize_version('1.2.3-beta+exp.sha.5114f85')

    def test_bisherige_regeln_bleiben(self):
        self.assertEqual(GEN.sanitize_version('115.0.1esr'), '115.0.1esr')
        self.assertEqual(GEN.sanitize_version('1.0 (Build 7)'), '1.0.Build.7')

    def test_nur_metadaten_ist_ein_fehler(self):
        with self.assertRaises(GEN.BuildError):
            GEN.sanitize_version('+abc')

    def test_unzulaessige_zeichen_und_laenge(self):
        for value in ('1.2-rc1', '2024_01', 'a' * 33):
            with self.subTest(value=value), self.assertRaises(GEN.BuildError):
                GEN.sanitize_version(value)
        self.assertEqual(GEN.sanitize_version('a' * 32), 'a' * 32)


class RegistryEntriesTest(unittest.TestCase):
    """
    [[pre.registry]] und [[post.registry]]. Alles, was die Registry-Sektion
    am Client zerbrechen oder still etwas anderes tun liesse, bricht hier
    schon beim Bauen ab.
    """

    KEY = 'HKEY_LOCAL_MACHINE\\SOFTWARE\\Demo'

    def entries(self, *blocks, section='post'):
        return GEN.registry_entries({section: {'registry': list(blocks)}}, section)

    def entry(self, **values):
        block = {'key': self.KEY, 'name': 'Wert', 'type': 'string', 'value': 'x'}
        block.update(values)
        return self.entries(block)[0]

    def error(self, **values):
        block = {'key': self.KEY, 'name': 'Wert', 'type': 'string', 'value': 'x'}
        block.update(values)
        for key in [k for k, v in values.items() if v is None]:
            del block[key]
        with self.assertRaises(GEN.BuildError) as exception:
            self.entries(block)
        return str(exception.exception)

    def test_alle_typen(self):
        cases = (
            ('string', '%ProgramFiles%\\x', 'REG_SZ:"%ProgramFiles%\\x"'),
            ('expandstring', '%SystemRoot%', 'REG_EXPAND_SZ:"%SystemRoot%"'),
            ('dword', '0x7b', 'REG_DWORD:123'),
            ('dword', 1, 'REG_DWORD:1'),
            ('qword', '59049772908', 'REG_QWORD:59049772908'),
            ('multistring', ['A', 'BC', 'de'], 'REG_MULTI_SZ:"A|BC|de"'),
            ('binary', '00 01  0f', 'REG_BINARY:00 01 0F'),
        )
        for installer_type, value, expected in cases:
            self.assertEqual(self.entry(type=installer_type, value=value)['value'], expected, installer_type)

    def test_string_ist_nie_still_expand(self):
        """Laut Handbuch wird set ohne Typ bei einem % zu REG_EXPAND_SZ."""
        self.assertTrue(self.entry(value='50%')['value'].startswith('REG_SZ:'))

    def test_vorgaben(self):
        entry = self.entries({'key': self.KEY, 'name': 'A', 'value': 'x'})[0]
        self.assertEqual((entry['value_type'], entry['view'], entry['rollback']),
                         ('string', '64', 'remove'))

    def test_vertippter_typ(self):
        self.assertIn('Moeglich sind', self.error(type='DWROD'))

    def test_vertippte_angabe(self):
        self.assertIn('vaule', self.error(vaule='1'))

    def test_anfuehrungszeichen(self):
        self.assertIn('Anfuehrungszeichen', self.error(value='sagt "ja"'))
        self.assertIn('Anfuehrungszeichen', self.error(name='a"b'))

    def test_zahlen(self):
        self.assertIn('keine Zahl', self.error(type='dword', value='eins'))
        self.assertIn('ausserhalb', self.error(type='dword', value='4294967296'))
        self.assertIn('ausserhalb', self.error(type='dword', value=-1))

    def test_hkcu_wird_erklaert(self):
        self.assertIn('SYSTEM', self.error(key='HKEY_CURRENT_USER\\Software\\Demo'))
        self.assertIn('beginnen', self.error(key='SOFTWARE\\Demo'))

    def test_name_muss_da_sein_darf_aber_leer_sein(self):
        self.assertIn('name fehlt', self.error(name=None))
        self.assertEqual(self.entry(name='')['name'], '')

    def test_opsi_variable_im_wert(self):
        self.assertIn('$Name$', self.error(value='$Pfad$'))
        self.assertEqual(self.entry(value='\\\\server\\C$')['value'], 'REG_SZ:"\\\\server\\C$"')

    def test_ansicht_und_rueckbau_pruefen(self):
        self.assertIn('view', self.error(view='128'))
        self.assertIn('uninstall', self.error(uninstall='loeschen'))


class ProductSectionsTest(unittest.TestCase):
    """product-sections.opsiinc: setzen, nach Ansicht getrennt, und Rueckbau."""

    def entry(self, name, **values):
        block = {'key': 'HKEY_LOCAL_MACHINE\\SOFTWARE\\Demo', 'name': name,
                 'type': 'dword', 'value': 1}
        block.update(values)
        return GEN.registry_entries({'x': {'registry': [block]}}, 'x')[0]

    def test_setzen_und_zuruecknehmen(self):
        text = GEN.render_product_sections(
            'demo',
            pre_registry=[self.entry('Vorher')],
            post_registry=[self.entry('Nachher'),
                           self.entry('Bleibt', uninstall='keep'),
                           self.entry('Alt', view='32')])

        before = text.split('[Sub_ofw_product_pre]', 1)[1].split('[Sub_ofw_product_post]', 1)[0]
        self.assertIn('Registry_ofw_product_pre_64 /64Bit', before)
        self.assertIn('set "Vorher" = REG_DWORD:1', before)

        to = text.split('[Sub_ofw_product_post]', 1)[1].split('[Sub_ofw_product_uninstall]', 1)[0]
        self.assertIn('Registry_ofw_product_post_64 /64Bit', to)
        self.assertIn('Registry_ofw_product_post_32 /32Bit', to)
        self.assertIn('set "Alt" = REG_DWORD:1',
                      to.split('[Registry_ofw_product_post_32]', 1)[1])

        back = text.split('[Sub_ofw_product_uninstall]', 1)[1]
        self.assertIn('deleteVar "Vorher"', back)
        self.assertIn('deleteVar "Nachher"', back)
        self.assertIn('deleteVar "Alt"', back)
        self.assertNotIn('"Bleibt"', back)
        self.assertNotIn('deleteKey', text)

    def test_ohne_eintraege_lesbare_texte(self):
        text = GEN.render_product_sections('demo')
        self.assertIn('comment "Keine Registry-Eintraege vor der Installation konfiguriert."', text)
        self.assertIn('comment "Keine Registry-Eintraege nach der Installation konfiguriert."', text)
        self.assertIn('comment "Keine Registry-Werte zurueckzunehmen."', text)
        self.assertNotIn('Registry_', text)

    def test_skripte_rufen_die_sektionen_auf(self):
        root = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        with open(os.path.join(root, 'setup.opsiscript'), encoding='utf-8') as handle:
            setup = handle.read()
        with open(os.path.join(root, 'uninstall.opsiscript'), encoding='utf-8') as handle:
            uninstall = handle.read()
        with open(os.path.join(root, 'ofw-uninstall.opsiinc'), encoding='utf-8') as handle:
            remove = handle.read()

        self.assertIn('ofw-pre.opsiinc', GEN.FRAMEWORK_FILES)
        self.assertIn('Sub_ofw_pre_install', setup)
        self.assertLess(setup.index('Sub_ofw_pre_install\n'),
                        setup.index('Sub_ofw_install\n'))
        self.assertIn('Sub_ofw_product_uninstall', uninstall)
        # Nicht beim Aktualisieren: dort waeren die Werte aus [[pre.registry]]
        # gerade erst gesetzt worden.
        self.assertNotIn('Sub_ofw_product_uninstall', remove)


class CommandsTest(unittest.TestCase):
    """
    [[pre.command]] und [[post.command]]: PowerShell vor bzw. nach dem
    Installer. Geprueft wird der Aufbau beim Bauen - und die erzeugte Zeile
    einmal in echter PowerShell, soweit vorhanden.
    """

    def commands(self, *blocks, section='pre'):
        return GEN.command_entries({section: {'command': list(blocks)}}, section)

    def error(self, block, section='pre'):
        with self.assertRaises(GEN.BuildError) as exception:
            self.commands(block, section=section)
        return str(exception.exception)

    def test_vorgaben(self):
        (command,) = self.commands({'name': 'Test', 'run': 'Write-Output 1'}, section='post')
        self.assertEqual((command['on_error'], command['when']), ('fail', 'success'))

    def test_pruefungen(self):
        self.assertIn('name fehlt', self.error({'run': 'x'}))
        self.assertIn('run fehlt', self.error({'name': 'A'}))
        self.assertIn('on_error', self.error({'name': 'A', 'run': 'x', 'on_error': 'egal'}))
        self.assertIn('when', self.error({'name': 'A', 'run': 'x', 'when': 'nie'},
                                          section='post'))
        self.assertIn('nur bei [[post.command]]',
                      self.error({'name': 'A', 'run': 'x', 'when': 'always'}))
        self.assertIn('rnu', self.error({'name': 'A', 'rnu': 'x'}))
        self.assertIn('Anfuehrungszeichen', self.error({'name': 'A "B"', 'run': 'x'}))
        self.assertIn('Zeichen lang',
                      self.error({'name': 'A', 'run': 'x' * (GEN.COMMAND_MAX_CHAR + 1)}))

    def test_aufruf_bricht_die_opsi_zeile_nicht(self):
        """Anfuehrungszeichen, $Name$ und Zeilenumbrueche stehen nur Base64-kodiert darin."""
        run = 'Write-Output \'a "b"\'\n$ProductId$ = 1\nexit 0'
        call = GEN.command_call(run)
        self.assertNotIn("'", call)
        self.assertNotIn('\n', call)
        self.assertIsNone(GEN.re.search(r'\$\w+\$', call))
        GEN.o_str(call)

    def test_sektionen(self):
        text = GEN.render_product_sections(
            'demo',
            pre_commands=self.commands({'name': 'Wegraeumen', 'run': 'x'},
                                      {'name': 'Pruefen', 'run': 'y', 'on_error': 'warn'}),
            post_commands=self.commands({'name': 'Zurueckholen', 'run': 'x', 'when': 'always'},
                                       {'name': 'Nacharbeit', 'run': 'y'}, section='post'))

        before = text.split('[Sub_ofw_product_pre_commands]', 1)[1].split('\n[', 1)[0]
        self.assertEqual(before.count('Sub_ofw_run_command'), 2)
        self.assertEqual(before.count('if $OfwFailed$ = "false"'), 2,
                         'nach einem gescheiterten Befehl laeuft keiner mehr')
        self.assertIn('Set $OfwCmdOnError$ = "warn"', before)

        lines = [z.strip() for z in
                  text.split('[Sub_ofw_product_post_commands]', 1)[1].splitlines()]

        def preceding(name):
            return lines[lines.index('Set $OfwCmdName$    = "{0}"'.format(name)) - 1]

        # when = "always" laeuft auch nach einem Fehler, "success" nur ohne.
        self.assertNotEqual(preceding('Zurueckholen'), 'if $OfwFailed$ = "false"')
        self.assertEqual(preceding('Nacharbeit'), 'if $OfwFailed$ = "false"')

    def test_ohne_befehle(self):
        text = GEN.render_product_sections('demo')
        self.assertIn('comment "Keine Befehle vor der Installation konfiguriert."', text)
        self.assertIn('comment "Keine Befehle nach der Installation konfiguriert."', text)

    def test_ablauf_im_skript(self):
        root = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')

        def read(name):
            with open(os.path.join(root, name), encoding='utf-8') as handle:
                return handle.read()

        setup, before, core = read('setup.opsiscript'), read('ofw-pre.opsiinc'), read('ofw-core.opsiinc')
        self.assertIn('Set $OfwPreRan$ = "true"', before)
        self.assertLess(before.index('Sub_ofw_product_pre\n'), before.index('Sub_ofw_product_pre_commands'))
        # Nach der Installation und vor dem Marker - "always" auch nach einem Fehler.
        position = setup.index('Sub_ofw_product_post_commands')
        self.assertLess(setup.index('Sub_ofw_post_install\n'), position)
        self.assertLess(position, setup.index('Sub_ofw_write_marker'))
        self.assertIn('if $OfwPreRan$ = "true"', setup[position - 60:position])
        self.assertIn('[Sub_ofw_run_command]', core)

    def test_powershell_liefert_ausgabe_und_exitcode(self):
        import shutil
        import subprocess
        powershell = shutil.which('powershell')
        if not powershell:
            self.skipTest('Windows PowerShell ist nicht verfuegbar')
        cases = (('Write-Output \'er sagt "ja"\'', 'er sagt "ja"', '0'),
                  ('exit 3', None, '3'),
                  ('throw "kaputt"', 'kaputt', '1'),
                  ('Get-Item C:\\gibt\\es\\nicht.txt\nWrite-Output weiter', None, '1'))
        for run, output, code in cases:
            with tempfile.TemporaryDirectory() as folder:
                script = os.path.join(folder, 'aufruf.ps1')
                with open(script, 'w', encoding='utf-8-sig') as handle:
                    handle.write(GEN.command_call(run) + '\n')
                completed = subprocess.run([powershell, '-NoProfile', '-ExecutionPolicy', 'Bypass',
                                       '-File', script], capture_output=True, text=True,
                                      timeout=120)
            lines = [z.strip() for z in completed.stdout.splitlines() if z.strip()]
            self.assertIn(GEN.COMMAND_TAG + code, lines, run)
            if output:
                self.assertIn(output, lines, run)
            self.assertNotIn('weiter', lines, 'ein Cmdlet-Fehler bricht den Befehl ab')


class ErrorAbortTest(unittest.TestCase):
    """
    isFatalError beendet laut opsi-script-Handbuch das Skript sofort. Es
    steht deshalb nur in Sub_ofw_finish - sonst liefe nach einem Fehler
    weder das Aufraeumen noch ein Befehl mit when = "always".
    """

    def test_abbruch_erst_am_ende(self):
        path = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'ofw-core.opsiinc')
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
        fail = text.split('\n[Sub_ofw_fail]', 1)[1].split('\n[', 1)[0]
        finish = text.split('\n[Sub_ofw_finish]', 1)[1].split('\n[', 1)[0]

        instructions = [z for z in text.splitlines()
                       if 'isFatalError' in z and not z.lstrip().startswith(';')]
        self.assertNotIn('isFatalError', ''.join(
            z for z in fail.splitlines() if not z.lstrip().startswith(';')))
        self.assertEqual(len(instructions), 1, instructions)
        self.assertIn('isFatalError $OfwFatalMsg$', finish)
        self.assertLess(finish.index('isFatalError'), finish.index('ExitWindows'))


class BlockingProcessesTest(unittest.TestCase):
    """
    kill_running_processes beendet hart (Stop-Process, also
    TerminateProcess) - ein WM_CLOSE waere aus Session 0 wirkungslos.
    Damit der Benutzer trotzdem speichern kann, steht davor die Frist
    aus kill_wait_seconds.
    """

    def setUp(self):
        root = os.path.join(os.path.dirname(__file__), '..', 'common')
        with open(os.path.join(root, 'CLIENT_DATA', 'ofw-core.opsiinc'),
                  encoding='utf-8') as handle:
            self.core = handle.read()
        with open(os.path.join(root, 'CLIENT_DATA', 'declarations.opsiinc'),
                  encoding='utf-8') as handle:
            self.decl = handle.read()
        self.standard = GEN.load_toml(os.path.join(
            root, 'OPSI', 'properties.d', 'standard.toml'))

    def _property(self, name):
        for entry in self.standard.get('property', []):
            if entry.get('name') == name:
                return entry
        self.fail('Property ' + name + ' fehlt in standard.toml')

    def test_frist_ist_eine_property_mit_festen_werten(self):
        entry = self._property('kill_wait_seconds')

        self.assertEqual(entry['default'], ['120'])
        self.assertIn('0', entry['values'])
        # Der Wert geht unveraendert an sleepSeconds - eine freie
        # Eingabe wie "zwei Minuten" scheiterte erst auf dem Client.
        self.assertFalse(entry['editable'])
        self.assertFalse(entry['multivalue'])

    def test_variablen_sind_deklariert(self):
        for name in ('PropKillWaitSeconds', 'OfwRunningProcs', 'OfwLoggedOnUser'):
            self.assertIn('DefVar $' + name + '$', self.decl)
        self.assertIn('Set $PropKillWaitSeconds$   = '
                      'GetProductProperty("kill_wait_seconds", "120")', self.core)

    def test_erst_sammeln_dann_einmal_entscheiden(self):
        """
        Drei blockierende Programme duerfen nicht drei Fristen
        nacheinander ergeben - und die Meldung soll alle nennen.
        """
        collect = self.core.index('[Sub_ofw_check_one_process]')
        decide = self.core.index('Sub_ofw_close_processes')

        self.assertLess(decide, collect)
        self.assertNotIn('Stop-Process', self.core[collect:collect + 400])
        self.assertIn('Set $OfwFailMsg$ = "Diese Programme laufen und wuerden '
                      'den Vorgang stoeren: " + $OfwRunningProcs$', self.core)

    def test_frist_nur_mit_angemeldetem_benutzer(self):
        block = self.core[self.core.index('[Sub_ofw_close_processes]'):]
        block = block[:block.index('[Sub_ofw_kill_one_process]')]

        self.assertIn('Win32_ComputerSystem).UserName', block)
        self.assertIn('if ($PropKillWaitSeconds$ = "0") or '
                      '($OfwLoggedOnUser$ = "")', block)
        # Die Meldung erscheint im opsi-Fenster des angemeldeten
        # Benutzers - ohne sie waere die Frist fuer ihn unsichtbar.
        self.assertIn('Set $OfwMsgText$ = "Bitte jetzt speichern und '
                      'schliessen: " + $OfwRunningProcs$', block)
        self.assertIn('Message $OfwMsgText$', block)
        # Die Zeile im opsi-Fenster kann auf dem winlogon-Desktop
        # landen; msg.exe geht an die Sitzung und ist davon unabhaengig.
        self.assertIn('if (Get-Command msg.exe -ErrorAction SilentlyContinue)', block)
        # Wait-Process statt sleepSeconds: wer sein Dokument sofort
        # speichert und schliesst, haelt die Installation nicht die
        # ganze Frist lang auf.
        self.assertNotIn('sleepSeconds $PropKillWaitSeconds$', block)
        self.assertIn('Wait-Process -Name (', block)
        self.assertIn('-Timeout \' + $PropKillWaitSeconds$ + \'', block)
        self.assertLess(block.index('Wait-Process'),
                        block.index('Sub_ofw_kill_one_process'))

    def test_nachpruefung_nach_dem_beenden(self):
        """
        Ein Prozess, der sich nicht beenden liess, brachte sonst den
        Installer mit einem nichtssagenden Exitcode zu Fall.
        """
        block = self.core[self.core.index('[Sub_ofw_close_processes]'):]
        block = block[:block.index('[Sub_ofw_kill_one_process]')]
        after_the_kill = block[block.index('do Sub_ofw_kill_one_process'):]

        self.assertIn('Sub_ofw_collect_processes', after_the_kill)
        self.assertIn('Set $OfwFailMsg$ = "Diese Programme liessen sich nicht '
                      'beenden: " + $OfwRunningProcs$', after_the_kill)

    def test_ohne_ueberlebende_wird_nicht_beendet(self):
        """
        Hat der Benutzer alles geschlossen, soll weder Stop-Process noch
        die Wartezeit fuer die Dateihandles anfallen.
        """
        block = self.core[self.core.index('[Sub_ofw_close_processes]'):]
        block = block[:block.index('[Sub_ofw_kill_one_process]')]
        position = block.index('Sub_ofw_collect_processes')

        self.assertIn('if $OfwRunningProcs$ = ""', block[position:])
        self.assertIn('comment "Alle blockierenden Programme wurden geschlossen',
                      block[position:])
        self.assertLess(block.index('comment "Alle blockierenden Programme'),
                        block.index('do Sub_ofw_kill_one_process'))

    def test_hart_beendet_wird_nur_an_einer_stelle(self):
        self.assertEqual(self.core.count("powershellCall('Stop-Process"), 1)
        block = self.core[self.core.index('[Sub_ofw_kill_one_process]'):]
        self.assertIn('Stop-Process -Name "%ofwproc%" -Force', block)


class ScriptConventionTest(unittest.TestCase):
    """
    opsi-Skripte sind reines ASCII mit LF - siehe README. Ohne encoding=
    liest opsi-script sie in der Codepage des Clients; ein Umlaut ergibt
    dort eine Warnung oder Zeichensalat.
    """

    def test_ascii_und_lf(self):
        root = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        for name in sorted(os.listdir(root)):
            if not name.endswith(('.opsiinc', '.opsiscript')):
                continue
            with open(os.path.join(root, name), 'rb') as handle:
                content = handle.read()
            self.assertNotIn(b'\r', content, name + ' hat CRLF')
            self.assertTrue(all(b < 128 for b in content), name + ' ist nicht reines ASCII')


class InstallerTypeTableTest(unittest.TestCase):
    def test_jeder_typ_hat_die_vorgabeschluessel(self):
        """
        Ein neuer Eintrag ohne Vorgaben wuerde beim Rendern mit einem
        KeyError abbrechen - und zwar erst beim Bauen eines Produkts,
        nicht beim Selbsttest.
        """
        for name, spec in GEN.INSTALLER_TYPES.items():
            for key in ('needs_installer', 'reboot_codes', 'skip_codes',
                               'copy_source_dir', 'detect_mode', 'reboot_style',
                               'version_required'):
                self.assertIn(key, spec, name + ': ' + key)

    def test_nur_msu_erkennt_ueber_die_buildnummer(self):
        with_osbuild = [n for n, s in GEN.INSTALLER_TYPES.items()
                       if s['detect_mode'] == 'osbuild']

        self.assertEqual(with_osbuild, ['msu'])

    def test_nur_msu_und_delldup_starten_sofort_neu(self):
        """
        Beide wirken erst nach dem Neustart: das Windows-Update beim
        Booten, die Firmware beim POST.
        """
        immediately = sorted(n for n, s in GEN.INSTALLER_TYPES.items()
                        if s['reboot_style'] == 'immediate')

        self.assertEqual(immediately, ['delldup', 'msu'])



class EnvTest(unittest.TestCase):
    """
    [install] environment: Umgebungsvariablen nur fuer den Installer. Er
    laeuft dann ueber cmd.exe - geprueft wird der Aufbau, das Skript am
    Client und die erzeugte Zeile einmal in echtem cmd.exe.
    """

    def entries(self, env, installer_type='inno'):
        return GEN.environment_entries({'environment': env}, installer_type)

    def error(self, env, installer_type='inno'):
        with self.assertRaises(GEN.BuildError) as exception:
            self.entries(env, installer_type)
        return str(exception.exception)

    def test_ohne_angabe_bleibt_alles_wie_bisher(self):
        self.assertEqual(GEN.environment_entries({}, 'inno'), [])
        self.assertEqual(self.entries({}), [])
        self.assertEqual(GEN.environment_set([]), '')
        self.assertEqual(GEN.environment_wrap('"x.exe" /S', ''), '"x.exe" /S')

    def test_aufbau(self):
        preamble = GEN.environment_set(self.entries({'FOO': 'a b&c', 'BAR': 'x=y'}))
        self.assertEqual(preamble, 'set "FOO=a b&c" && set "BAR=x=y" && ')
        self.assertEqual(
            GEN.environment_wrap('"%ScriptPath%\\files\\s.exe" /S', preamble),
            '"%System%\\cmd.exe" /D /S /C "set "FOO=a b&c" && set "BAR=x=y" && '
            '"%ScriptPath%\\files\\s.exe" /S"')

    def test_pruefungen(self):
        self.assertIn('Tabelle', self.error('FOO=bar'))
        self.assertIn('Variablenname', self.error({'1A': 'x'}))
        self.assertIn('Variablenname', self.error({'A-B': 'x'}))
        self.assertIn('dieselbe Variable', self.error({'foo': '1', 'FOO': '2'}))
        self.assertIn('Anfuehrungszeichen stehen', self.error({'A': 1}))
        self.assertIn('keinen Wert', self.error({'A': ''}))
        self.assertIn('doppeltes Anfuehrungszeichen', self.error({'A': 'a"b'}))
        self.assertIn('Steuerzeichen', self.error({'A': 'a\nb'}))
        self.assertIn('$Name$', self.error({'A': '$ProductId$'}))

    def test_typen_ohne_wirkung(self):
        self.assertIn('Dienst', self.error({'A': '1'}, 'msi'))
        self.assertIn('Dienst', self.error({'A': '1'}, 'advancedmsi'))
        self.assertIn('nicht dokumentiert', self.error({'A': '1'}, 'msu'))
        self.assertIn('keinen Installer', self.error({'A': '1'}, 'files'))
        for installer_type in ('inno', 'nsis', 'generic', 'selfextract'):
            self.assertTrue(self.entries({'A': '1'}, installer_type), installer_type)

    def test_opsi_script_literal_mit_beiden_anfuehrungszeichen(self):
        preamble = GEN.environment_set(self.entries({'A': "it's"}))
        literal = GEN.o_expression(preamble)
        self.assertEqual(
            literal,
            '"set " + \'"\' + "A=it\'s" + \'"\' + " && "')
        self.assertEqual(GEN.o_expression('set "A=1" && '), '\'set "A=1" && \'')

    def test_skript_am_client(self):
        root = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        with open(os.path.join(root, 'ofw-install.opsiinc'), encoding='utf-8') as handle:
            script = handle.read()
        with open(os.path.join(root, 'declarations.opsiinc'), encoding='utf-8') as handle:
            decl = handle.read()

        # Dieselbe Zeile wie environment_wrap() - Vorschau und Client
        # duerfen nicht auseinanderlaufen.
        self.assertIn("Set $InstallCommandLine$ = '" + GEN.CMD_CALL
                      + "' + $InstallEnvSet$ + $InstallCommandLine$ + '\"'", script)
        self.assertIn('strLength($InstallCommandLine$)', script)
        self.assertIn('INT> "' + str(GEN.CMD_MAX_CHAR) + '"', script)
        self.assertIn('DefVar $InstallEnvSet$', decl)
        # Umhuellt wird erst nach dem Umbiegen auf die lokale Kopie, und
        # gestartet erst, wenn die Laengenpruefung nichts gefunden hat.
        self.assertLess(script.index('$LocalFilesDir$ + "\\")'),
                        script.index('+ $InstallEnvSet$ +'))
        self.assertLess(script.index('+ $InstallEnvSet$ +'),
                        script.index('\tWinBatch_ofw_install'))

    @unittest.skipUnless(os.name == 'nt', 'cmd.exe gibt es nur unter Windows')
    def test_echtes_cmd(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as folder:
            directory = os.path.join(folder, 'mit Leerzeichen & Zeichen')
            os.makedirs(directory)
            program = os.path.join(directory, 'zeige umgebung.py')
            with open(program, 'w', encoding='utf-8') as handle:
                handle.write('import os, sys\n'
                             'print(os.environ.get("OFW_A"))\n'
                             'print(os.environ.get("OFW_B"))\n'
                             'print(sys.argv[2])\n'
                             'sys.exit(int(sys.argv[1]))\n')
            preamble = GEN.environment_set(self.entries(
                {'OFW_A': 'a b&c|d<e>f^g', 'OFW_B': "it's=1"}))
            call = ('"' + sys.executable + '" "' + program + '" 3010 '
                      '/LOG="C:\\a b\\l.log"')
            line = GEN.environment_wrap(call, preamble).replace(
                '%System%', os.path.join(os.environ['SystemRoot'], 'System32'))
            run = subprocess.run(line, capture_output=True, text=True, timeout=60)

        self.assertEqual(run.returncode, 3010, run.stderr)
        self.assertEqual(run.stdout.splitlines(),
                         ['a b&c|d<e>f^g', "it's=1", '/LOG=C:\\a b\\l.log'])


class PackageForTheWebTest(unittest.TestCase):
    """
    Der Unterschied zu "installshield" ist der ganze Zweck des Typs:
    PackageForTheWeb kennt /v nicht. Sein /s macht nur den Entpacker
    still; Schalter fuer das innere setup.exe muessen hinter /a stehen.
    """

    def test_schalter_stehen_hinter_a(self):
        command = GEN.render_install_command(
            'installshield-pftw', 'setup.exe', 'intern_x', {})

        self.assertIn('/s /a /s /v"/qn REBOOT=ReallySuppress"', command)

    def test_unterscheidet_sich_von_installshield(self):
        pftw = GEN.render_install_command(
            'installshield-pftw', 'setup.exe', 'intern_x', {})
        plain = GEN.render_install_command(
            'installshield', 'setup.exe', 'intern_x', {})

        self.assertNotEqual(pftw, plain)
        # Der schlichte Typ reicht nichts durch - genau das war der Fehler.
        self.assertNotIn(' /a ', plain)

    def test_kein_dollar_im_aufruf(self):
        """Die Invariante der Typtabelle gilt auch hier."""
        command = GEN.render_install_command(
            'installshield-pftw', 'setup.exe', 'intern_x', {})

        self.assertNotIn('$', command)


class DetectionRouteTest(unittest.TestCase):
    """
    Der Erkennungsweg gehoert zum Produkt, nicht zum Installertyp.

    Anlass: win11-dotnet-framework-4 ist eine .msu und wurde deshalb
    ueber die Windows-Buildnummer gesucht. Ein .NET-Rollup aendert die
    aber nicht. Die Erkennung fand nie etwas, die Nachpruefung nach dem
    Neustart schlug jedes Mal fehl - und das Produkt liess sich nur
    retten, indem man den Typ auf "generic" stellte und den
    DISM-Aufruf von Hand schrieb. Damit gingen Checkpoint-Kette,
    zweistufige Nachpruefung und copy_to_local mit verloren.
    """

    MSU = GEN.INSTALLER_TYPES['msu']
    MSI = GEN.INSTALLER_TYPES['msi']

    def test_msu_mit_zielbuild_vergleicht_die_buildnummer(self):
        self.assertEqual(
            GEN.resolve_detect_mode(self.MSU, {'targetBuild': '26200.9168'}),
            'osbuild')

    def test_msu_mit_kb_nummer_fragt_die_paketliste(self):
        """Der Fall, an dem es scheiterte."""
        self.assertEqual(
            GEN.resolve_detect_mode(self.MSU, {'kb': 'KB5120708'}), 'kb')

    def test_msu_mit_cbs_paketidentitaet_nimmt_paketmodus(self):
        self.assertEqual(
            GEN.resolve_detect_mode(
                self.MSU,
                {'packageName': 'Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1'}),
            'package')

    def test_cbs_identitaet_hat_vorrang_vor_kb_metadatum(self):
        self.assertEqual(
            GEN.resolve_detect_mode(
                self.MSU,
                {'packageName': 'Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1',
                 'kb': 'KB5127690'}),
            'package')

    def test_paketidentitaet_mit_quote_wird_abgelehnt(self):
        errors = GEN.configuration_errors({
            'source': {'type': 'msu', 'installer': 'files/update.msu'},
            'detect': {
                'mode': 'package',
                'packageName': 'Package_"bad~31bf3856ad364e35~amd64~~10.0.1.0',
            },
        })

        self.assertTrue(any('CBS-Form' in error for error in errors))

    def test_zielbuild_hat_vorrang_vor_cbs_paketidentitaet(self):
        self.assertEqual(
            GEN.resolve_detect_mode(
                self.MSU,
                {'targetBuild': '26200.9168',
                 'packageName': 'Package_for_RollupFix~31bf3856ad364e35~amd64~~1.0'}),
            'osbuild')

    def test_msu_mit_versionsbefehl_nimmt_die_registry_kaskade(self):
        self.assertEqual(
            GEN.resolve_detect_mode(self.MSU, {'versionCommand': '(x).Y'}), '')

    def test_zielbuild_schlaegt_kb_nummer(self):
        """
        Beides zugleich ist widerspruechlich; review.py warnt davor. Der
        Bau muss trotzdem eindeutig entscheiden.
        """
        self.assertEqual(
            GEN.resolve_detect_mode(
                self.MSU, {'targetBuild': '26200.9168', 'kb': 'KB5120708'}),
            'osbuild')

    def test_ohne_angabe_bleibt_es_bei_der_typvorgabe(self):
        """Dann faellt es beim Bauen auf, nicht auf dem Client."""
        self.assertEqual(GEN.resolve_detect_mode(self.MSU, {}), 'osbuild')

    def test_explizite_angabe_gewinnt_immer(self):
        self.assertEqual(
            GEN.resolve_detect_mode(
                self.MSU, {'mode': 'kb', 'targetBuild': '26200.9168'}), 'kb')

    def test_unbekannter_modus_bricht_ab(self):
        with self.assertRaises(GEN.BuildError):
            GEN.resolve_detect_mode(self.MSU, {'mode': 'raten'})

    def test_andere_typen_bleiben_bei_der_registry_kaskade(self):
        for detect in ({}, {'kb': 'KB5120708'}, {'displayName': 'X*'}):
            self.assertEqual(GEN.resolve_detect_mode(self.MSI, detect), '')


class PackageIdentityBuildTest(unittest.TestCase):
    PACKAGE_NAME = (
        "Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1")

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = self.temporary.name
        repository = os.path.dirname(os.path.dirname(__file__))
        shutil.copytree(os.path.join(repository, "common"),
                        os.path.join(self.root, "common"))
        self.product = os.path.join(self.root, "products", "dotnet-test")
        files = os.path.join(self.product, "files")
        os.makedirs(files)
        with open(os.path.join(files, "update.msu"), "wb") as handle:
            handle.write(b"test msu")
        with open(os.path.join(self.product, "probe.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"installer": "update.msu", "size": 8,
                       "detected_type": "msu"}, handle)
        with open(os.path.join(self.product, "product.toml"), "w",
                  encoding="utf-8") as handle:
            handle.write(
                '[product]\nid = "dotnet-test"\nname = "DotNet Test"\n'
                '[package]\nversion = 1\n'
                '[source]\ntype = "msu"\ninstaller = "files/update.msu"\n'
                'version = "2026.10.13"\n'
                '[detect]\nmode = "package"\npackageName = "'
                + self.PACKAGE_NAME + '"\n'
                '[install]\nexitCodesOk = [0]\n')

    def test_build_passes_package_identity_to_client_script(self):
        built, _version, _package_version, _warnings = GEN.build(
            self.root, "dotnet-test")
        path = os.path.join(built, "CLIENT_DATA", "product.opsiinc")
        with open(path, encoding="utf-8") as handle:
            product_script = handle.read()

        self.assertRegex(product_script, r'Set \$DetectMode\$\s+= "package"')
        package_line = next(line for line in product_script.splitlines()
                            if "Set $DetectPackageName$" in line)
        self.assertIn('"' + self.PACKAGE_NAME + '"', package_line)


class TwoStageTest(unittest.TestCase):
    """
    "Wirkt erst nach dem Neustart" und "wird an der Buildnummer
    erkannt" sind zwei verschiedene Aussagen. Sie hingen an derselben
    Bedingung, weshalb ein .NET-Rollup ohne Buildnummern-Erkennung auch
    seine Nachpruefung verlor.
    """

    def test_zweistufig_haengt_am_typ_nicht_am_erkennungsweg(self):
        two_stage = sorted(n for n, s in GEN.INSTALLER_TYPES.items()
                            if s['reboot_style'] == 'immediate')

        self.assertEqual(two_stage, ['delldup', 'msu'])
        # Und die beiden erkennen auf verschiedenen Wegen.
        self.assertNotEqual(GEN.INSTALLER_TYPES['delldup']['detect_mode'],
                            GEN.INSTALLER_TYPES['msu']['detect_mode'])

    def test_das_framework_fragt_nach_verifyafterreboot(self):
        import io
        import os as _os
        base = _os.path.join(_os.path.dirname(__file__), '..', 'common',
                              'CLIENT_DATA')
        for name in ('ofw-core.opsiinc', 'ofw-install.opsiinc',
                     'ofw-detect.opsiinc'):
            with io.open(_os.path.join(base, name), encoding='utf-8') as h:
                text = h.read()
            self.assertIn('$VerifyAfterReboot$', text, name)


class DellBiosTest(unittest.TestCase):
    """
    Das Dell Update Package flasht nicht selbst, es stellt die Firmware
    fuer den naechsten POST bereit. Daraus folgt der ganze Aufbau: zwei
    Stufen, Erkennung ueber Win32_BIOS, und den Neustart loest das
    Framework aus - nicht das DUP.
    """

    SPEC = GEN.INSTALLER_TYPES['delldup']

    def test_ohne_r(self):
        """
        Mit /r startete das DUP neu, waehrend opsi-script noch laeuft -
        ohne Ergebnis in opsi und ohne Nachpruefung.
        """
        parts = GEN.render_install_command(
            'delldup', 'bios.exe', 'intern_x', {}).split()

        self.assertIn('/s', parts)
        self.assertNotIn('/r', [t.lower() for t in parts])

    def test_zweistufig_mit_bios_erkennung(self):
        self.assertEqual(self.SPEC['reboot_style'], 'immediate')
        self.assertEqual(self.SPEC['detect_mode'], 'bios')

    def test_version_ist_pflicht(self):
        """probe.py liest die Version des DUP-Rahmens, nicht die des BIOS."""
        self.assertTrue(self.SPEC['version_required'])

    def test_exitcodes(self):
        self.assertIn(2, self.SPEC['reboot_codes'])
        self.assertEqual(self.SPEC['skip_codes'], (3,))
        # Falsches Modell und fehlendes Kennwort sind Fehler.
        for code in (5, 7):
            self.assertNotIn(code, self.SPEC['reboot_codes'])
            self.assertNotIn(code, self.SPEC['skip_codes'])

    def test_erkennungsweg(self):
        self.assertIn('bios', GEN.DETECT_MODES)
        self.assertEqual(GEN.resolve_detect_mode(self.SPEC, {}), 'bios')
        self.assertEqual(
            GEN.resolve_detect_mode(GEN.INSTALLER_TYPES['msi'], {'mode': 'bios'}),
            'bios')


class DellBiosBuildTest(unittest.TestCase):
    """
    Ein BIOS-Produkt einmal ganz bauen - in einem Wegwerfverzeichnis mit
    einer Kopie von common/, nicht im Repository.
    """

    TOML = (
        '[product]\n'
        'id   = "dell-bios-test"\n'
        'name = "Dell BIOS Test"\n'
        '\n'
        '[source]\n'
        'installer = "files/bios.exe"\n'
        'type      = "delldup"\n'
        '{version}'
        '\n'
        '[install]\n'
        'exitCodesOk = [0]\n'
    )

    def setUp(self):
        import json
        import shutil
        self._folder = tempfile.TemporaryDirectory()
        self.root = self._folder.name
        shutil.copytree(os.path.join(os.path.dirname(__file__), '..', 'common'),
                        os.path.join(self.root, 'common'))
        self.product = os.path.join(self.root, 'products', 'dell-bios-test')
        os.makedirs(os.path.join(self.product, 'files'))
        with open(os.path.join(self.product, 'files', 'bios.exe'), 'wb') as handle:
            handle.write(b'MZ' + b'\0' * 62)
        with open(os.path.join(self.product, 'probe.json'), 'w',
                  encoding='utf-8') as handle:
            # Die Version des Update-Rahmens - genau die, die NICHT gelten darf.
            json.dump({'installer': 'bios.exe', 'size': 64,
                       'version': '5.2.1', 'detected_type': ''}, handle)

    def tearDown(self):
        self._folder.cleanup()

    def test_spaeter_fehler_erhaelt_letzten_build(self):
        previous = self.build('version = "1.0"\n')
        path = os.path.join(self.product, 'product.toml')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(self.TOML.format(version='version = "2.0"\n')
                         + '\n[[post.registry]]\nkey = "ungueltig"\nname = "x"\nvalue = "y"\n')
        with self.assertRaises(GEN.BuildError):
            GEN.build(self.root, 'dell-bios-test')
        built = os.path.join(self.root, 'build', 'dell-bios-test',
                             'CLIENT_DATA', 'product.opsiinc')
        with open(built, encoding='utf-8') as handle:
            self.assertEqual(handle.read(), previous)

    def test_mehrzeilige_installerargumente_erhalten_letzten_build(self):
        previous = self.build('version = "1.0"\n')
        with open(os.path.join(self.product, 'product.toml'), 'w',
                  encoding='utf-8') as handle:
            handle.write(self.TOML.format(version='version = "2.0"\n')
                         + 'args = "first\\nsecond"\n')
        with self.assertRaisesRegex(GEN.BuildError, "InstallerArgs"):
            GEN.build(self.root, 'dell-bios-test')
        with open(os.path.join(self.root, 'build', 'dell-bios-test',
                               'CLIENT_DATA', 'product.opsiinc'),
                  encoding='utf-8') as handle:
            self.assertEqual(handle.read(), previous)

    def test_payload_mapping_entspricht_paketinhalt(self):
        payload = os.path.join(self.product, 'payload', 'plugins', 'sub')
        os.makedirs(payload)
        with open(os.path.join(payload, 'tool.dll'), 'wb') as handle:
            handle.write(b'packaged content')
        with open(os.path.join(self.product, 'product.toml'), 'w',
                  encoding='utf-8') as handle:
            handle.write(self.TOML.format(version='version = "1.0"\n')
                         + '\n[[payload]]\nfrom = "plugins\\\\sub"\n'
                           "to = 'C:\\App'\n")
        built, _version, _package_version, _warnings = GEN.build(self.root, 'dell-bios-test')
        with open(os.path.join(built, 'CLIENT_DATA', 'product.opsiinc'),
                  encoding='utf-8') as handle:
            text = handle.read()
        self.assertIn('"plugins\\sub>>C:\\App"', text)
        self.assertIn('"C:\\App\\tool.dll"', text)
        with open(os.path.join(built, 'CLIENT_DATA', 'payload', 'plugins',
                               'sub', 'tool.dll'), 'rb') as handle:
            self.assertEqual(handle.read(), b'packaged content')

    def test_payload_fehler_erhaelt_letzten_build_ohne_kopieren(self):
        from unittest.mock import patch
        previous = self.build('version = "1.0"\n')
        outside = os.path.join(self.product, 'outside')
        os.makedirs(outside)
        with open(os.path.join(outside, 'external.txt'), 'w', encoding='utf-8') as handle:
            handle.write('not part of payload')
        with open(os.path.join(self.product, 'product.toml'), 'w',
                  encoding='utf-8') as handle:
            handle.write(self.TOML.format(version='version = "2.0"\n')
                         + '\n[[payload]]\nfrom = "../outside"\n'
                           "to = 'C:\\App'\n")
        with patch.object(GEN.shutil, "copytree") as copy:
            with self.assertRaisesRegex(GEN.BuildError, "payload.*from"):
                GEN.build(self.root, 'dell-bios-test')
            copy.assert_not_called()
        with open(os.path.join(self.root, 'build', 'dell-bios-test',
                               'CLIENT_DATA', 'product.opsiinc'),
                  encoding='utf-8') as handle:
            self.assertEqual(handle.read(), previous)

    def test_ungueltige_paketversion_wird_abgelehnt(self):
        for value in ("-7", "1_rc1", "1" * 17):
            with self.subTest(value=value), self.assertRaises(GEN.BuildError):
                self.build('version = "1.0"\n\n[package]\nversion = "' + value + '"\n')
        self.build('version = "1.0"\n\n[package]\nversion = "' + "1" * 16 + '"\n')

    def test_commit_fehler_stellt_vorherigen_build_wieder_her(self):
        from unittest.mock import patch
        previous = self.build('version = "1.0"\n')
        final = os.path.join(self.root, "build", "dell-bios-test")
        replace = os.replace

        def fail_commit(source, target):
            if os.path.basename(source) == "new" and target == final:
                raise PermissionError("commit")
            return replace(source, target)

        with patch.object(GEN.os, "replace", side_effect=fail_commit):
            with self.assertRaises(PermissionError):
                self.build('version = "2.0"\n')
        with open(os.path.join(final, "CLIENT_DATA", "product.opsiinc"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), previous)

    def test_rollback_fehler_erhaelt_sicherung(self):
        from unittest.mock import patch
        previous = self.build('version = "1.0"\n')
        parent = os.path.join(self.root, "build")
        final = os.path.join(parent, "dell-bios-test")
        replace = os.replace

        def fail_commit_and_recovery(source, target):
            if target == final:
                raise PermissionError("commit or recovery")
            return replace(source, target)

        with patch.object(GEN.os, "replace", side_effect=fail_commit_and_recovery):
            with self.assertRaisesRegex(GEN.BuildError, "bleibt erhalten unter"):
                self.build('version = "2.0"\n')
        backups = [os.path.join(parent, name) for name in os.listdir(parent) if name.endswith(".previous")]
        self.assertEqual(len(backups), 1)
        with open(os.path.join(backups[0], "CLIENT_DATA", "product.opsiinc"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), previous)

    def build(self, version_line):
        with open(os.path.join(self.product, 'product.toml'), 'w',
                  encoding='utf-8') as handle:
            handle.write(self.TOML.format(version=version_line))
        GEN.build(self.root, 'dell-bios-test')
        with open(os.path.join(self.root, 'build', 'dell-bios-test',
                               'CLIENT_DATA', 'product.opsiinc'),
                  encoding='utf-8') as handle:
            return handle.read()

    def value(self, text, name):
        match = GEN.re.search(r'Set \$' + name + r'\$\s+= "([^"]*)"', text)
        self.assertIsNotNone(match, name)
        return match.group(1)

    def test_zweistufig_mit_bios_erkennung(self):
        text = self.build('version   = "1.28.0"\n')

        self.assertEqual(self.value(text, 'DetectMode'), 'bios')
        self.assertEqual(self.value(text, 'VerifyAfterReboot'), 'true')
        self.assertEqual(self.value(text, 'RebootStyle'), 'immediate')
        self.assertEqual(self.value(text, 'UninstallPossible'), 'false')

    def test_sollversion_ist_die_bios_version(self):
        """Nicht 5.2.1 aus probe.json - das ist der Update-Rahmen."""
        text = self.build('version   = "1.28.0"\n')

        self.assertEqual(self.value(text, 'ProductVersion'), '1.28.0')

    def test_ohne_version_bricht_der_bau_ab_und_sagt_warum(self):
        with self.assertRaises(GEN.BuildError) as error:
            self.build('')

        self.assertIn('Update-Rahmens', str(error.exception))
        self.assertIn('Dell-Downloadseite', str(error.exception))


class EnvBuildTest(unittest.TestCase):
    """Ein Inno-Produkt ganz bauen, einmal mit und einmal ohne Variablen."""

    # Das Geruest von DellBiosBuildTest, ohne dessen Tests zu erben.
    setUp = DellBiosBuildTest.setUp
    tearDown = DellBiosBuildTest.tearDown
    build = DellBiosBuildTest.build
    value = DellBiosBuildTest.value

    TOML = (
        '[product]\n'
        'id   = "dell-bios-test"\n'
        'name = "Umgebung Test"\n'
        '\n'
        '[source]\n'
        'installer = "files/bios.exe"\n'
        'type      = "inno"\n'
        'version   = "1.0"\n'
        '\n'
        '[detect]\n'
        'displayName = "Umgebung Test*"\n'
        '\n'
        '[install]\n'
        '{version}'
    )

    def test_mit_und_ohne(self):
        text = self.build("environment = { OFW_A = \"it's\" }\n")
        self.assertIn('Set $InstallEnvSet$', text)
        self.assertIn('"set " + \'"\' + "OFW_A=it\'s" + \'"\' + " && "', text)
        self.assertEqual(self.value(self.build(''), 'InstallEnvSet'), '')

    def test_zu_lang(self):
        with self.assertRaises(GEN.BuildError) as exception:
            self.build('environment = { OFW_A = "' + 'x' * 9000 + '" }\n')
        self.assertIn('8191', str(exception.exception))


class OwnPropertyTest(unittest.TestCase):
    """[[property]]-Bloecke und [install] property_args."""

    def prop(self, **values):
        block = {'type': 'unicode', 'name': 'zabbix_server', 'description': 'Server',
                 'default': '', 'editable': True}
        block.update(values)
        return block

    def error(self, function, *arguments):
        with self.assertRaises(GEN.BuildError) as exception:
            function(*arguments)
        return str(exception.exception)

    def test_gueltige_properties(self):
        props = [self.prop(required=True), self.prop(name='flag', type='bool', default=False)]
        self.assertEqual(GEN.own_property_entries({'property': props}), props)

    def test_unbekannte_angabe(self):
        self.assertIn('unbekannte Angabe(n) defualt', self.error(
            GEN.own_property_entries, {'property': [self.prop(defualt='x')]}))

    def test_name(self):
        self.assertIn('Kleinbuchstaben', self.error(
            GEN.own_property_entries, {'property': [self.prop(name='Zabbix-Server')]}))

    def test_required_nur_bei_unicode(self):
        self.assertIn('required gibt es nur', self.error(
            GEN.own_property_entries,
            {'property': [self.prop(type='bool', required=True, default=False)]}))
        self.assertIn('required gibt es nur', self.error(
            GEN.own_property_entries,
            {'property': [self.prop(multivalue=True, required=True)]}))

    def test_nicht_editierbar_ohne_werte(self):
        self.assertIn('kein Wert eintragen', self.error(
            GEN.own_property_entries, {'property': [self.prop(editable=False)]}))

    def test_leere_vorgabe_ist_keine_vorgabe(self):
        text = GEN.render_property(self.prop(required=True), {}, [], [])
        self.assertIn('default = []', text)
        self.assertIn('values = []', text)
        self.assertNotIn('required', text)
        text = GEN.render_property(self.prop(default='192.168.199.13'), {}, [], [])
        self.assertIn('default = ["192.168.199.13"]', text)

    def entries(self, args, installer_type='msi', props=None):
        props = [self.prop(required=True), self.prop(name='zabbix_sourceip')] \
            if props is None else props
        return GEN.property_arg_entries({'property_args': args}, installer_type, props)

    def test_eintraege_zerlegen(self):
        (one, two) = self.entries(['SERVER="{property:zabbix_server}"',
                                       '-src {property:zabbix_sourceip}:{property:zabbix_server}'])
        self.assertEqual(one['chunks'], [('text', 'SERVER="'),
                                           ('property', 'zabbix_server', True),
                                           ('text', '"')])
        self.assertEqual(two['chunks'], [('text', '-src '),
                                           ('property', 'zabbix_sourceip', False),
                                           ('text', ':'),
                                           ('property', 'zabbix_server', True)])

    def test_eintrag_ohne_platzhalter(self):
        self.assertIn('gehoeren nach [install] args',
                      self.error(self.entries, ['/quiet']))

    def test_unbekannte_property(self):
        self.assertIn("keine eigene Property 'gibtsnicht'",
                      self.error(self.entries, ['X={property:gibtsnicht}']))

    def test_bool_property(self):
        props = [self.prop(name='flag', type='bool', default=False)]
        self.assertIn('unicode', self.error(self.entries, ['X={property:flag}'],
                                             'msi', props))

    def test_unvollstaendiger_platzhalter(self):
        self.assertIn('unvollstaendig', self.error(
            self.entries, ['X={property:zabbix_server} Y={property:zabbix_sourceip']))

    def test_variable_im_eintrag(self):
        self.assertIn('$Name$', self.error(
            self.entries, ['X={property:zabbix_server} $Foo$']))

    def test_typ_ohne_angehaengte_argumente(self):
        self.assertIn('generic', self.error(
            self.entries, ['X={property:zabbix_server}'], 'generic'))

    def test_ohne_typ_und_properties_nur_die_form(self):
        (entry,) = GEN.property_arg_entries({'property_args': ['X={property:egal}']})
        self.assertEqual(entry['chunks'][1], ('property', 'egal', False))

    def test_platzhalter_an_falscher_stelle(self):
        for install in ({'args': 'SERVER={property:x}'},
                        {'msiProperties': ['SERVER={property:x}']},
                        {'environment': {'A': '{property:x}'}}):
            self.assertIn('property_args', self.error(
                GEN.check_property_placeholders, install, {}))
        self.assertIn('property_args', self.error(
            GEN.check_property_placeholders, {}, {'command': 'x {property:x}'}))

    def test_variable_in_args(self):
        self.assertIn('woertlich', self.error(
            GEN.check_property_placeholders, {'args': 'SERVER=$zabbix_server$'}, {}))
        GEN.check_property_placeholders({'args': '/S /D=%ProgramFiles%'}, {})

    def test_sektion(self):
        text = GEN.render_product_sections('demo', property_args=self.entries(
            ['SERVER="{property:zabbix_server}"', 'SOURCEIP="{property:zabbix_sourceip}"']))
        part = text.split('[Sub_ofw_product_property_args]', 1)[1]
        self.assertIn('trim(GetProductProperty("zabbix_server", ""))', part)
        self.assertIn("Set $OfwPropArg$  = $OfwPropArg$ + 'SERVER=\"'", part)
        self.assertIn('Set $InstallerArgs$ = $InstallerArgs$ + " " + $OfwPropArg$', part)
        # Nur die Pflicht-Property bricht ab; die Pruefung auf " gilt fuer beide.
        server, source = part.split('; SOURCEIP=')
        self.assertIn('Die Property zabbix_server ist leer', server)
        self.assertNotIn('ist leer, wird fuer die Installation', source)
        self.assertIn('Die Property zabbix_sourceip enthaelt', source)
        # Nichts, was opsi-script als Variable laese, ausser den eigenen.
        allowed = {'$OfwPropArg$', '$OfwPropValue$', '$OfwPropSkip$', '$InstallerArgs$',
                   '$OfwFailMsg$', '$OfwTmp$'}
        self.assertEqual(set(GEN.re.findall(r'\$\w+\$', part)) - allowed, set())

    def test_sektion_ohne_eintraege(self):
        text = GEN.render_product_sections('demo')
        self.assertIn('[Sub_ofw_product_property_args]\n'
                      'comment "Keine Argumente aus Properties konfiguriert."', text)

    def test_quoted_property_ends_on_backslash_is_rejected(self):
        quoted = GEN.render_product_sections(
            'demo',
            property_args=self.entries(['/DIR="{property:zabbix_server}"']))
        part = quoted.split('[Sub_ofw_product_property_args]', 1)[1]
        self.assertIn('takeString(-1, splitString($OfwPropValue$', part)
        self.assertIn('abschliessenden Rueckwaertsschr', part)

    def test_unquoted_property_does_not_need_backslash_guard(self):
        unquoted = GEN.render_product_sections(
            'demo',
            property_args=self.entries(['/DEST={property:zabbix_server}']))
        part = unquoted.split('[Sub_ofw_product_property_args]', 1)[1]
        self.assertNotIn('takeString(-1, splitString($OfwPropValue$', part)

    def test_setup_ruft_die_sektion_vor_jeder_aenderung(self):
        root = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        with open(os.path.join(root, 'setup.opsiscript'), encoding='utf-8') as handle:
            setup = handle.read()
        with open(os.path.join(root, 'declarations.opsiinc'), encoding='utf-8') as handle:
            declarations = handle.read()
        position = setup.index('\tSub_ofw_product_property_args')
        self.assertLess(setup.index('Sub_ofw_decide'), position)
        self.assertLess(position, setup.index('\tSub_ofw_pre_install'))
        self.assertLess(position, setup.index('\tSub_ofw_uninstall_existing'))
        for name in ('$OfwPropArg$', '$OfwPropValue$', '$OfwPropSkip$'):
            self.assertIn('DefVar ' + name, declarations)


class OwnPropertyBuildTest(unittest.TestCase):
    """Ein Produkt mit eigenen Properties ganz bauen."""

    setUp = DellBiosBuildTest.setUp
    tearDown = DellBiosBuildTest.tearDown
    build = DellBiosBuildTest.build
    value = DellBiosBuildTest.value

    TOML = (
        '[product]\n'
        'id   = "dell-bios-test"\n'
        'name = "Property Test"\n'
        '\n'
        '[source]\n'
        'installer = "files/bios.exe"\n'
        'type      = "nsis"\n'
        'version   = "1.0"\n'
        '\n'
        '[detect]\n'
        'displayName = "Property Test*"\n'
        '\n'
        '[install]\n'
        'args = "/S"\n'
        '{version}'
    )

    PROPS = (
        '\n[[property]]\n'
        'type = "unicode"\n'
        'name = "zabbix_server"\n'
        'description = "Server"\n'
        'default = "192.168.199.13"\n'
        'editable = true\n'
        'required = true\n'
        '\n[[property]]\n'
        'type = "unicode"\n'
        'name = "zabbix_sourceip"\n'
        'description = "Quelle"\n'
        'default = ""\n'
        'editable = true\n'
    )

    def read(self, name):
        with open(os.path.join(self.root, 'build', 'dell-bios-test', name),
                  encoding='utf-8') as handle:
            return handle.read()

    def test_bauen(self):
        import tomllib
        without = self.build('')
        with_it = self.build("property_args = ['-server \"{property:zabbix_server}\"', "
                        "'-source {property:zabbix_sourceip}']\n" + self.PROPS)
        # product.opsiinc aendert sich nicht - die Werte kommen am Client dazu.
        self.assertEqual(without, with_it)
        self.assertEqual(self.value(with_it, 'InstallerArgs'), '/S')

        sections = self.read(os.path.join('CLIENT_DATA', 'product-sections.opsiinc'))
        self.assertIn('GetProductProperty("zabbix_sourceip", "")', sections)

        control = tomllib.loads(self.read(os.path.join('OPSI', 'control.toml')))
        own = {p['name']: p for p in control['ProductProperty']}
        self.assertEqual(own['zabbix_server']['default'], ['192.168.199.13'])
        self.assertEqual(own['zabbix_sourceip']['default'], [])
        self.assertTrue(own['zabbix_sourceip']['editable'])

    def test_unbekannte_property_bricht_ab(self):
        with self.assertRaises(GEN.BuildError) as exception:
            self.build("property_args = ['-x {property:fehlt}']\n")
        self.assertIn("'fehlt'", str(exception.exception))


class NotRemovableTest(unittest.TestCase):
    """
    Manche Produkte lassen sich nur installieren und aktualisieren, nie
    entfernen: Windows-Updates, geflashte Firmware, die
    Defender-Plattform.

    Das war bisher eine Notloesung in product.toml - ein
    [uninstall] command, der nichts tut. Der Grund dafuer war NICHT die
    Aktion "uninstall", sondern das Aktualisieren: bei einer neueren
    Paketversion setzt Sub_ofw_decide $DoRemoveFirst$, und
    Sub_ofw_uninstall_existing findet dann keinen Weg zum Entfernen und
    bricht ab. Das Update scheiterte also an einem Schritt, den es gar
    nicht braucht.
    """

    def spec(self, name):
        return GEN.INSTALLER_TYPES[name]

    def test_die_meisten_typen_lassen_sich_entfernen(self):
        for name in ('msi', 'inno', 'nsis', 'generic', 'selfextract'):
            self.assertTrue(self.spec(name)['removable'], name)

    def test_windows_update_und_firmware_nicht(self):
        for name in ('msu', 'delldup'):
            self.assertFalse(self.spec(name)['removable'], name)
            self.assertTrue(self.spec(name)['removal_note'], name)

    def test_typvorgabe_gilt_ohne_angabe(self):
        self.assertEqual(
            GEN.resolve_uninstall(self.spec('msu'), {})[0], False)
        self.assertEqual(
            GEN.resolve_uninstall(self.spec('selfextract'), {})[0], True)

    def test_produkt_uebersteuert_den_typ(self):
        """
        Die Defender-Plattform ist eine gewoehnliche selbstentpackende
        EXE - am Installertyp ist ihr nicht anzusehen, dass sie sich
        nicht entfernen laesst.
        """
        possible, _ = GEN.resolve_uninstall(
            self.spec('selfextract'), {'possible': False})

        self.assertFalse(possible)

    def test_auch_andersherum(self):
        possible, _ = GEN.resolve_uninstall(
            self.spec('msu'), {'possible': True})

        self.assertTrue(possible)

    def test_eigene_begruendung_schlaegt_die_des_typs(self):
        _, note = GEN.resolve_uninstall(
            self.spec('msu'), {'note': 'Weil ich es sage.'})

        self.assertEqual(note, 'Weil ich es sage.')

    def test_ohne_eigene_begruendung_kommt_die_des_typs(self):
        _, note = GEN.resolve_uninstall(self.spec('delldup'), {})

        self.assertIn('Firmware', note)

    def test_befehl_und_possible_false_zugleich_bricht_ab(self):
        """
        Genau die Kombination, die beim Umstellen entsteht, wenn jemand
        die alte Notloesung stehen laesst. Sie ist widerspruechlich:
        der Befehl liefe nie.
        """
        with self.assertRaises(GEN.BuildError):
            GEN.resolve_uninstall(
                self.spec('selfextract'),
                {'possible': False, 'command': 'cmd.exe /c "exit /b 0"'})

    def test_possible_muss_ein_wahrheitswert_sein(self):
        with self.assertRaises(GEN.BuildError):
            GEN.resolve_uninstall(self.spec('msi'), {'possible': 'false'})

    def test_begruendung_enthaelt_keine_anfuehrungszeichen(self):
        """
        o_str() muesste sonst auf einfache Anfuehrungszeichen
        ausweichen, und die doppelten stuenden woertlich im Log.
        """
        for name, s in GEN.INSTALLER_TYPES.items():
            self.assertNotIn('"', s['removal_note'], name)


class OverinstallTest(unittest.TestCase):
    """
    "Laesst sich nicht entfernen" und "beim Aktualisieren nicht vorher
    entfernen" sind zweierlei. Sie hingen an einem Schalter, und das ging
    bei Microsoft Edge auf: der wechselt mit jeder Ausgabe den
    ProductCode, weshalb das Framework vor jedem Update zuerst entfernt -
    ueberfluessig, denn der Installer kann es selbst. Deinstallieren
    laesst sich Edge trotzdem, und der msiexec-Aufruf dafuer soll
    erhalten bleiben.
    """

    MSI = GEN.INSTALLER_TYPES['msi']
    MSU = GEN.INSTALLER_TYPES['msu']

    def test_was_sich_nicht_entfernen_laesst_wird_ueberinstalliert(self):
        self.assertTrue(GEN.resolve_overinstall(self.MSU, {}, False))

    def test_sonst_wird_vorher_entfernt(self):
        self.assertFalse(GEN.resolve_overinstall(self.MSI, {}, True))

    def test_das_produkt_darf_es_einzeln_bestimmen(self):
        """Der Fall Edge: entfernbar, aber ueberinstallieren."""
        self.assertTrue(
            GEN.resolve_overinstall(self.MSI, {'overinstall': True}, True))

    def test_widerspruch_bricht_ab(self):
        """
        Vorher entfernen, obwohl es keinen Weg dahin gibt - daran
        scheiterte sonst jedes Update.
        """
        with self.assertRaises(GEN.BuildError):
            GEN.resolve_overinstall(self.MSU, {'overinstall': False}, False)

    def test_overinstall_muss_ein_wahrheitswert_sein(self):
        with self.assertRaises(GEN.BuildError):
            GEN.resolve_overinstall(self.MSI, {'overinstall': 'ja'}, True)


# products/ ist ein eigener Klon des Benutzers und fehlt in einem frischen Klon
# dieses Repositorys. Diese Pruefung bewacht die Daten des Besitzers und laeuft
# nur, wo das Produkt liegt; die Beispiele unter examples/ prueft test_examples.py.
EDGE_TOML = os.path.join(os.path.dirname(__file__), '..', 'products',
                         'win11-ms-edge-enterprise', 'product.toml')


@unittest.skipUnless(os.path.isfile(EDGE_TOML), 'products/win11-ms-edge-enterprise fehlt')
class EdgeOverinstallTest(unittest.TestCase):
    def test_edge_installiert_ueber_und_bleibt_entfernbar(self):
        import io as _io
        import os as _os
        path = _os.path.join(_os.path.dirname(__file__), '..', 'products',
                             'win11-ms-edge-enterprise', 'product.toml')
        with _io.open(path, encoding='utf-8') as handle:
            text = handle.read()

        self.assertIn('overinstall       = true', text)
        self.assertIn('msiexec.exe /x', text)
        # Beides zugleich waere widerspruechlich und wuerde den Bau
        # abbrechen.
        self.assertNotIn('possible = false', text)


class InnoTasksTest(unittest.TestCase):
    """
    [install] tasks kennt drei Zustaende: fehlt (Vorgabe des Installers),
    eine Liste (genau diese) und eine leere Liste (ausdruecklich keine).
    Die letzten beiden saehen als Property-Wert ohne eigenen Vorgabewert
    gleich aus.
    """

    TOML = (
        '[product]\n'
        'id   = "inno-test"\n'
        'name = "Inno Test"\n'
        '\n'
        '[source]\n'
        'installer = "files/setup.exe"\n'
        'type      = "inno"\n'
        '\n'
        '[detect]\n'
        'displayName = "Inno Test*"\n'
        '\n'
        '[install]\n'
        'exitCodesOk = [0]\n'
        '{tasks}'
    )

    def setUp(self):
        import json
        import shutil
        self._folder = tempfile.TemporaryDirectory()
        self.root = self._folder.name
        shutil.copytree(os.path.join(os.path.dirname(__file__), '..', 'common'),
                        os.path.join(self.root, 'common'))
        self.product = os.path.join(self.root, 'products', 'inno-test')
        os.makedirs(os.path.join(self.product, 'files'))
        with open(os.path.join(self.product, 'files', 'setup.exe'), 'wb') as handle:
            handle.write(b'MZ' + b'\0' * 62)
        self.probe = {'installer': 'setup.exe', 'size': 64, 'version': '1.0',
                      'detected_type': 'inno', 'features': [],
                      'tasks': [{'name': 'desktopicon'}, {'name': 'addtopath'}]}
        self._write_probe()

    def _write_probe(self):
        import json
        with open(os.path.join(self.product, 'probe.json'), 'w',
                  encoding='utf-8') as handle:
            json.dump(self.probe, handle)

    def tearDown(self):
        self._folder.cleanup()

    def build(self, tasks_line=''):
        with open(os.path.join(self.product, 'product.toml'), 'w',
                  encoding='utf-8') as handle:
            handle.write(self.TOML.format(tasks=tasks_line))
        GEN.build(self.root, 'inno-test')
        base = os.path.join(self.root, 'build', 'inno-test')
        with open(os.path.join(base, 'CLIENT_DATA', 'product.opsiinc'),
                  encoding='utf-8') as handle:
            opsiinc = handle.read()
        with open(os.path.join(base, 'OPSI', 'control.toml'), 'rb') as handle:
            control = GEN.tomllib.load(handle)
        return opsiinc, control

    def value(self, text, name):
        match = GEN.re.search(r'Set \$' + name + r'\$\s+= "([^"]*)"', text)
        self.assertIsNotNone(match, name)
        return match.group(1)

    def property_tasks(self, control):
        return [p for p in control['ProductProperty'] if p['name'] == 'tasks']

    def test_ohne_eintrag_gilt_die_vorgabe_des_installers(self):
        opsiinc, control = self.build()

        self.assertEqual(self.value(opsiinc, 'DefaultTasks'), 'installer_default')
        self.assertEqual(self.value(opsiinc, 'AllTasks'), 'desktopicon,addtopath')
        self.assertIn('tasks', self.value(opsiinc, 'RuntimeArgSlots').split(','))
        (prop,) = self.property_tasks(control)
        self.assertEqual(prop['default'], ['installer_default'])
        self.assertEqual(prop['values'], ['installer_default', 'desktopicon', 'addtopath'])
        self.assertTrue(prop['multivalue'])

    def test_auswahl(self):
        opsiinc, control = self.build('tasks = ["addtopath"]\n')

        self.assertEqual(self.value(opsiinc, 'DefaultTasks'), 'addtopath')
        self.assertEqual(self.property_tasks(control)[0]['default'], ['addtopath'])

    def test_ausdruecklich_keine(self):
        opsiinc, control = self.build('tasks = []\n')

        self.assertEqual(self.value(opsiinc, 'DefaultTasks'), '')
        self.assertEqual(self.property_tasks(control)[0]['default'], [])

    def test_unbekannte_aufgabe_bricht_ab(self):
        with self.assertRaises(GEN.BuildError) as error:
            self.build('tasks = ["gibtsnicht"]\n')
        self.assertIn('gibtsnicht', str(error.exception))
        self.assertIn('desktopicon', str(error.exception))

    def test_ohne_aufgaben_im_installer_keine_property(self):
        self.probe['tasks'] = []
        self._write_probe()
        opsiinc, control = self.build()

        self.assertEqual(self.value(opsiinc, 'AllTasks'), '')
        self.assertEqual(self.property_tasks(control), [])

    def property(self, control, name):
        return [p for p in control['ProductProperty'] if p['name'] == name]

    def test_setup_typ_ohne_eintrag_vorgabe(self):
        self.probe['setup_types'] = [{'name': 'full'}, {'name': 'client'}]
        self._write_probe()
        opsiinc, control = self.build()

        self.assertEqual(self.value(opsiinc, 'DefaultSetupType'), 'installer_default')
        self.assertEqual(self.value(opsiinc, 'AllSetupTypes'), 'full,client')
        self.assertEqual(self.value(opsiinc, 'RuntimeArgSlots'),
                         'setuptype,components,tasks,extra')
        (prop,) = self.property(control, 'setup_type')
        self.assertEqual(prop['values'], ['installer_default', 'full', 'client'])
        self.assertEqual(prop['default'], ['installer_default'])
        self.assertFalse(prop['multivalue'])

    def test_setup_typ_gesetzt(self):
        self.probe['setup_types'] = [{'name': 'full'}, {'name': 'client'}]
        self._write_probe()
        opsiinc, control = self.build('setupType = "client"\n')

        self.assertEqual(self.value(opsiinc, 'DefaultSetupType'), 'client')
        self.assertEqual(self.property(control, 'setup_type')[0]['default'], ['client'])

    def test_unbekannter_setup_typ_bricht_ab(self):
        self.probe['setup_types'] = [{'name': 'full'}]
        self._write_probe()
        with self.assertRaises(GEN.BuildError) as error:
            self.build('setupType = "client"\n')
        self.assertIn('full', str(error.exception))

    def test_ohne_setup_typen_keine_property(self):
        _opsiinc, control = self.build()
        self.assertEqual(self.property(control, 'setup_type'), [])

    def test_andere_typen_kennen_keine_aufgaben(self):
        spec = GEN.INSTALLER_TYPES['nsis']
        with self.assertRaises(GEN.BuildError):
            GEN.resolve_tasks(spec, {'tasks': ['x']}, {}, 'p')
        self.assertEqual(GEN.resolve_tasks(spec, {}, {'tasks': [{'name': 'x'}]}, 'p'),
                         (None, []))


class InnoTasksScriptTest(unittest.TestCase):
    """Der Client bildet dieselben drei Faelle wie die Vorschau im Fenster."""

    def test_drei_faelle_im_skript(self):
        root = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        with open(os.path.join(root, 'ofw-core.opsiinc'), encoding='utf-8') as handle:
            core = handle.read()
        with open(os.path.join(root, 'declarations.opsiinc'), encoding='utf-8') as handle:
            decl = handle.read()

        self.assertIn('GetProductProperty("tasks", $DefaultTasks$)', core)
        self.assertIn(',' + GEN.TASKS_DEFAULT + ',', core)
        self.assertIn('"/MERGETASKS="', core)
        self.assertIn('"/TASKS="', core)
        self.assertIn('GetProductProperty("setup_type", $DefaultSetupType$)', core)
        self.assertIn('"/TYPE="', core)
        for name in ('DefaultTasks', 'AllTasks', 'EffectiveTasks', 'TasksArg',
                     'DefaultSetupType', 'AllSetupTypes', 'EffectiveSetupType',
                     'SetupTypeArg'):
            self.assertIn('DefVar $' + name + '$', decl)


class RestartLockTest(unittest.TestCase):
    """
    install.rebootBlockingProcesses ist nur noch die VORGABE einer
    Property. Gilt am Client etwas anderes, soll das ohne neues Paket
    gehen - wie bei features und tasks.
    """

    setUp = DellBiosBuildTest.setUp
    tearDown = DellBiosBuildTest.tearDown

    TOML = (
        '[product]\n'
        'id   = "dell-bios-test"\n'
        'name = "Dell BIOS Test"\n'
        '\n'
        '[source]\n'
        'installer = "files/bios.exe"\n'
        'type      = "delldup"\n'
        'version   = "1.44.0"\n'
        '\n'
        '[install]\n'
        'exitCodesOk = [0]\n'
        'rebootBlockingProcesses = ["OUTLOOK", "WINWORD.exe"]\n'
        '{extra}'
    )

    def build(self, extra=''):
        with open(os.path.join(self.product, 'product.toml'), 'w',
                  encoding='utf-8') as handle:
            handle.write(self.TOML.format(extra=extra))
        GEN.build(self.root, 'dell-bios-test')
        built = os.path.join(self.root, 'build', 'dell-bios-test')
        with open(os.path.join(built, 'CLIENT_DATA', 'product.opsiinc'),
                  encoding='utf-8') as handle:
            product = handle.read()
        with open(os.path.join(built, 'OPSI', 'control.toml'),
                  encoding='utf-8') as handle:
            control = handle.read()
        return product, control

    def _property_block(self, control):
        position = control.index('name = "reboot_blocking_processes"')
        end = control.find('[[ProductProperty]]', position)
        return control[position:end if end > 0 else len(control)]

    def test_vorgabe_steht_als_property_im_paket(self):
        product, control = self.build()
        block = self._property_block(control)

        # Die Namen ohne .exe - Get-Process erwartet den blossen Namen.
        self.assertIn('default = ["OUTLOOK", "WINWORD"]', block)
        # Auch unter values, sonst liesse sich die Vorgabe in configed
        # nicht wieder herstellen, wenn sie einmal abgewaehlt ist.
        self.assertIn('values = ["OUTLOOK", "WINWORD"]', block)
        self.assertIn('multivalue = true', block)
        self.assertIn('Set $DefaultRebootBlockingProcesses$ = "OUTLOOK,WINWORD"',
                      product)

    def test_property_defaults_sticht_das_paket(self):
        _product, control = self.build(
            '\n[property_defaults]\n'
            'reboot_blocking_processes = ["EXCEL"]\n')
        block = self._property_block(control)

        self.assertIn('default = ["EXCEL"]', block)

    def test_client_liest_die_property_und_normalisiert(self):
        root = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        with open(os.path.join(root, 'ofw-core.opsiinc'), encoding='utf-8') as handle:
            core = handle.read()

        self.assertIn('Set $RebootBlockingProcesses$ = GetProductProperty('
                      '"reboot_blocking_processes", $DefaultRebootBlockingProcesses$)',
                      core)
        block = core[core.index('[Sub_ofw_normalize_reboot_blocking]'):]
        block = block[:block.index('[Sub_ofw_normalize_tasks]')]
        # Aus configed getippt: "OUTLOOK.EXE" faende Get-Process nicht.
        self.assertIn('lower($RebootBlockingProcesses$)', block)
        self.assertIn('stringReplace($RebootBlockingProcesses$, ".exe", "")', block)


class ImageDimensionsTest(unittest.TestCase):
    """
    Die Masse kommen aus dem Dateikopf, ohne Bibliothek - das Projekt
    hat bis heute keine einzige Fremdabhaengigkeit, und fuer eine
    Groessenangabe soll das so bleiben.

    Gelesen werden nur die ersten 32 Byte. Eine gueltige Bilddatei
    braucht es dafuer nicht, was diese Tests angenehm klein macht.
    """

    import struct as _struct

    def _png(self, width, height):
        return (b'\x89PNG\r\n\x1a\n' + self._struct.pack('>I', 13) + b'IHDR'
                + self._struct.pack('>II', width, height))

    def _bmp(self, width, height):
        return (b'BM' + b'\x00' * 16
                + width.to_bytes(4, 'little')
                + height.to_bytes(4, 'little') + b'\x00' * 8)

    def _with(self, content, name='x'):
        path = os.path.join(self.folder.name, name)
        with open(path, 'wb') as handle:
            handle.write(content)
        return path

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.folder.cleanup()

    def test_png(self):
        self.assertEqual(GEN.image_dimensions(self._with(self._png(512, 512))),
                         (512, 512))

    def test_bmp(self):
        self.assertEqual(GEN.image_dimensions(self._with(self._bmp(160, 160))),
                         (160, 160))

    def test_bmp_mit_negativer_hoehe(self):
        """Bei einem BMP von oben nach unten ist die Hoehe negativ."""
        header = (b'BM' + b'\x00' * 16 + (160).to_bytes(4, 'little')
                + (-160).to_bytes(4, 'little', signed=True) + b'\x00' * 8)

        self.assertEqual(GEN.image_dimensions(self._with(header)), (160, 160))

    def test_unbekanntes_format_liefert_null(self):
        self.assertEqual(GEN.image_dimensions(self._with(b'\xff\xd8\xff' * 12)), (0, 0))

    def test_fehlende_datei_liefert_null(self):
        self.assertEqual(GEN.image_dimensions('/gibt/es/nicht.png'), (0, 0))

    def test_warnung_nur_bei_abweichender_groesse(self):
        self.assertEqual(
            GEN.check_image_size(self._with(self._png(160, 160), 'a.png')), [])
        messages = GEN.check_image_size(
            self._with(self._png(512, 512), 'b.png'))

        self.assertEqual(len(messages), 1)
        self.assertIn('512x512', messages[0])
        self.assertIn('160x160', messages[0])

    def test_unlesbares_bild_meldet_nichts(self):
        """Keine Groesse, keine Aussage - und schon gar kein Abbruch."""
        self.assertEqual(
            GEN.check_image_size(self._with(b'kein Bild', 'c.jpg')), [])


if __name__ == '__main__':
    unittest.main()
