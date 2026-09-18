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
import tempfile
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


class VersionBereinigenTest(unittest.TestCase):
    """sanitize_version: dieselbe Regel fuer Bau, Server-Liste und Panel."""

    def test_build_metadaten_fallen_weg(self):
        self.assertEqual(GEN.sanitize_version('1.3.315+420b08b2a9'), '1.3.315')
        self.assertEqual(GEN.sanitize_version('1.2.3-beta+exp.sha.5114f85'), '1.2.3-beta')

    def test_bisherige_regeln_bleiben(self):
        self.assertEqual(GEN.sanitize_version('115.0.1esr'), '115.0.1esr')
        self.assertEqual(GEN.sanitize_version('1.0 (Build 7)'), '1.0.Build.7')

    def test_nur_metadaten_ist_ein_fehler(self):
        with self.assertRaises(GEN.BuildError):
            GEN.sanitize_version('+abc')


class RegistryEintraegeTest(unittest.TestCase):
    """
    [[pre.registry]] und [[post.registry]]. Alles, was die Registry-Sektion
    am Client zerbrechen oder still etwas anderes tun liesse, bricht hier
    schon beim Bauen ab.
    """

    KEY = 'HKEY_LOCAL_MACHINE\\SOFTWARE\\Demo'

    def eintraege(self, *bloecke, abschnitt='post'):
        return GEN.registry_entries({abschnitt: {'registry': list(bloecke)}}, abschnitt)

    def eintrag(self, **werte):
        block = {'key': self.KEY, 'name': 'Wert', 'type': 'string', 'value': 'x'}
        block.update(werte)
        return self.eintraege(block)[0]

    def fehler(self, **werte):
        block = {'key': self.KEY, 'name': 'Wert', 'type': 'string', 'value': 'x'}
        block.update(werte)
        for schluessel in [k for k, v in werte.items() if v is None]:
            del block[schluessel]
        with self.assertRaises(GEN.BuildError) as ausnahme:
            self.eintraege(block)
        return str(ausnahme.exception)

    def test_alle_typen(self):
        faelle = (
            ('string', '%ProgramFiles%\\x', 'REG_SZ:"%ProgramFiles%\\x"'),
            ('expandstring', '%SystemRoot%', 'REG_EXPAND_SZ:"%SystemRoot%"'),
            ('dword', '0x7b', 'REG_DWORD:123'),
            ('dword', 1, 'REG_DWORD:1'),
            ('qword', '59049772908', 'REG_QWORD:59049772908'),
            ('multistring', ['A', 'BC', 'de'], 'REG_MULTI_SZ:"A|BC|de"'),
            ('binary', '00 01  0f', 'REG_BINARY:00 01 0F'),
        )
        for typ, wert, erwartet in faelle:
            self.assertEqual(self.eintrag(type=typ, value=wert)['wert'], erwartet, typ)

    def test_string_ist_nie_still_expand(self):
        """Laut Handbuch wird set ohne Typ bei einem % zu REG_EXPAND_SZ."""
        self.assertTrue(self.eintrag(value='50%')['wert'].startswith('REG_SZ:'))

    def test_vorgaben(self):
        eintrag = self.eintraege({'key': self.KEY, 'name': 'A', 'value': 'x'})[0]
        self.assertEqual((eintrag['typ'], eintrag['ansicht'], eintrag['rueckbau']),
                         ('string', '64', 'remove'))

    def test_vertippter_typ(self):
        self.assertIn('Moeglich sind', self.fehler(type='DWROD'))

    def test_vertippte_angabe(self):
        self.assertIn('vaule', self.fehler(vaule='1'))

    def test_anfuehrungszeichen(self):
        self.assertIn('Anfuehrungszeichen', self.fehler(value='sagt "ja"'))
        self.assertIn('Anfuehrungszeichen', self.fehler(name='a"b'))

    def test_zahlen(self):
        self.assertIn('keine Zahl', self.fehler(type='dword', value='eins'))
        self.assertIn('ausserhalb', self.fehler(type='dword', value='4294967296'))
        self.assertIn('ausserhalb', self.fehler(type='dword', value=-1))

    def test_hkcu_wird_erklaert(self):
        self.assertIn('SYSTEM', self.fehler(key='HKEY_CURRENT_USER\\Software\\Demo'))
        self.assertIn('beginnen', self.fehler(key='SOFTWARE\\Demo'))

    def test_name_muss_da_sein_darf_aber_leer_sein(self):
        self.assertIn('name fehlt', self.fehler(name=None))
        self.assertEqual(self.eintrag(name='')['name'], '')

    def test_opsi_variable_im_wert(self):
        self.assertIn('$Name$', self.fehler(value='$Pfad$'))
        self.assertEqual(self.eintrag(value='\\\\server\\C$')['wert'], 'REG_SZ:"\\\\server\\C$"')

    def test_ansicht_und_rueckbau_pruefen(self):
        self.assertIn('view', self.fehler(view='128'))
        self.assertIn('uninstall', self.fehler(uninstall='loeschen'))


class ProduktSektionenTest(unittest.TestCase):
    """product-sections.opsiinc: setzen, nach Ansicht getrennt, und Rueckbau."""

    def eintrag(self, name, **werte):
        block = {'key': 'HKEY_LOCAL_MACHINE\\SOFTWARE\\Demo', 'name': name,
                 'type': 'dword', 'value': 1}
        block.update(werte)
        return GEN.registry_entries({'x': {'registry': [block]}}, 'x')[0]

    def test_setzen_und_zuruecknehmen(self):
        text = GEN.render_product_sections(
            'demo',
            pre_registry=[self.eintrag('Vorher')],
            post_registry=[self.eintrag('Nachher'),
                           self.eintrag('Bleibt', uninstall='keep'),
                           self.eintrag('Alt', view='32')])

        vor = text.split('[Sub_ofw_product_pre]', 1)[1].split('[Sub_ofw_product_post]', 1)[0]
        self.assertIn('Registry_ofw_product_pre_64 /64Bit', vor)
        self.assertIn('set "Vorher" = REG_DWORD:1', vor)

        nach = text.split('[Sub_ofw_product_post]', 1)[1].split('[Sub_ofw_product_uninstall]', 1)[0]
        self.assertIn('Registry_ofw_product_post_64 /64Bit', nach)
        self.assertIn('Registry_ofw_product_post_32 /32Bit', nach)
        self.assertIn('set "Alt" = REG_DWORD:1',
                      nach.split('[Registry_ofw_product_post_32]', 1)[1])

        rueck = text.split('[Sub_ofw_product_uninstall]', 1)[1]
        self.assertIn('deleteVar "Vorher"', rueck)
        self.assertIn('deleteVar "Nachher"', rueck)
        self.assertIn('deleteVar "Alt"', rueck)
        self.assertNotIn('"Bleibt"', rueck)
        self.assertNotIn('deleteKey', text)

    def test_ohne_eintraege_lesbare_texte(self):
        text = GEN.render_product_sections('demo')
        self.assertIn('comment "Keine Registry-Eintraege vor der Installation konfiguriert."', text)
        self.assertIn('comment "Keine Registry-Eintraege nach der Installation konfiguriert."', text)
        self.assertIn('comment "Keine Registry-Werte zurueckzunehmen."', text)
        self.assertNotIn('Registry_', text)

    def test_skripte_rufen_die_sektionen_auf(self):
        wurzel = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        with open(os.path.join(wurzel, 'setup.opsiscript'), encoding='utf-8') as handle:
            setup = handle.read()
        with open(os.path.join(wurzel, 'uninstall.opsiscript'), encoding='utf-8') as handle:
            uninstall = handle.read()
        with open(os.path.join(wurzel, 'ofw-uninstall.opsiinc'), encoding='utf-8') as handle:
            entfernen = handle.read()

        self.assertIn('ofw-pre.opsiinc', GEN.FRAMEWORK_FILES)
        self.assertIn('Sub_ofw_pre_install', setup)
        self.assertLess(setup.index('Sub_ofw_pre_install\n'),
                        setup.index('Sub_ofw_install\n'))
        self.assertIn('Sub_ofw_product_uninstall', uninstall)
        # Nicht beim Aktualisieren: dort waeren die Werte aus [[pre.registry]]
        # gerade erst gesetzt worden.
        self.assertNotIn('Sub_ofw_product_uninstall', entfernen)


class BefehleTest(unittest.TestCase):
    """
    [[pre.command]] und [[post.command]]: PowerShell vor bzw. nach dem
    Installer. Geprueft wird der Aufbau beim Bauen - und die erzeugte Zeile
    einmal in echter PowerShell, soweit vorhanden.
    """

    def befehle(self, *bloecke, abschnitt='pre'):
        return GEN.command_entries({abschnitt: {'command': list(bloecke)}}, abschnitt)

    def fehler(self, block, abschnitt='pre'):
        with self.assertRaises(GEN.BuildError) as ausnahme:
            self.befehle(block, abschnitt=abschnitt)
        return str(ausnahme.exception)

    def test_vorgaben(self):
        (befehl,) = self.befehle({'name': 'Test', 'run': 'Write-Output 1'}, abschnitt='post')
        self.assertEqual((befehl['on_error'], befehl['when']), ('fail', 'success'))

    def test_pruefungen(self):
        self.assertIn('name fehlt', self.fehler({'run': 'x'}))
        self.assertIn('run fehlt', self.fehler({'name': 'A'}))
        self.assertIn('on_error', self.fehler({'name': 'A', 'run': 'x', 'on_error': 'egal'}))
        self.assertIn('when', self.fehler({'name': 'A', 'run': 'x', 'when': 'nie'},
                                          abschnitt='post'))
        self.assertIn('nur bei [[post.command]]',
                      self.fehler({'name': 'A', 'run': 'x', 'when': 'always'}))
        self.assertIn('rnu', self.fehler({'name': 'A', 'rnu': 'x'}))
        self.assertIn('Anfuehrungszeichen', self.fehler({'name': 'A "B"', 'run': 'x'}))
        self.assertIn('Zeichen lang',
                      self.fehler({'name': 'A', 'run': 'x' * (GEN.BEFEHL_MAX_ZEICHEN + 1)}))

    def test_aufruf_bricht_die_opsi_zeile_nicht(self):
        """Anfuehrungszeichen, $Name$ und Zeilenumbrueche stehen nur Base64-kodiert darin."""
        run = 'Write-Output \'a "b"\'\n$ProductId$ = 1\nexit 0'
        aufruf = GEN.befehl_aufruf(run)
        self.assertNotIn("'", aufruf)
        self.assertNotIn('\n', aufruf)
        self.assertIsNone(GEN.re.search(r'\$\w+\$', aufruf))
        GEN.o_str(aufruf)

    def test_sektionen(self):
        text = GEN.render_product_sections(
            'demo',
            pre_commands=self.befehle({'name': 'Wegraeumen', 'run': 'x'},
                                      {'name': 'Pruefen', 'run': 'y', 'on_error': 'warn'}),
            post_commands=self.befehle({'name': 'Zurueckholen', 'run': 'x', 'when': 'always'},
                                       {'name': 'Nacharbeit', 'run': 'y'}, abschnitt='post'))

        vor = text.split('[Sub_ofw_product_pre_commands]', 1)[1].split('\n[', 1)[0]
        self.assertEqual(vor.count('Sub_ofw_run_command'), 2)
        self.assertEqual(vor.count('if $OfwFailed$ = "false"'), 2,
                         'nach einem gescheiterten Befehl laeuft keiner mehr')
        self.assertIn('Set $OfwCmdOnError$ = "warn"', vor)

        zeilen = [z.strip() for z in
                  text.split('[Sub_ofw_product_post_commands]', 1)[1].splitlines()]

        def davor(name):
            return zeilen[zeilen.index('Set $OfwCmdName$    = "{0}"'.format(name)) - 1]

        # when = "always" laeuft auch nach einem Fehler, "success" nur ohne.
        self.assertNotEqual(davor('Zurueckholen'), 'if $OfwFailed$ = "false"')
        self.assertEqual(davor('Nacharbeit'), 'if $OfwFailed$ = "false"')

    def test_ohne_befehle(self):
        text = GEN.render_product_sections('demo')
        self.assertIn('comment "Keine Befehle vor der Installation konfiguriert."', text)
        self.assertIn('comment "Keine Befehle nach der Installation konfiguriert."', text)

    def test_ablauf_im_skript(self):
        wurzel = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')

        def lies(name):
            with open(os.path.join(wurzel, name), encoding='utf-8') as handle:
                return handle.read()

        setup, vor, kern = lies('setup.opsiscript'), lies('ofw-pre.opsiinc'), lies('ofw-core.opsiinc')
        self.assertIn('Set $OfwPreRan$ = "true"', vor)
        self.assertLess(vor.index('Sub_ofw_product_pre\n'), vor.index('Sub_ofw_product_pre_commands'))
        # Nach der Installation und vor dem Marker - "always" auch nach einem Fehler.
        stelle = setup.index('Sub_ofw_product_post_commands')
        self.assertLess(setup.index('Sub_ofw_post_install\n'), stelle)
        self.assertLess(stelle, setup.index('Sub_ofw_write_marker'))
        self.assertIn('if $OfwPreRan$ = "true"', setup[stelle - 60:stelle])
        self.assertIn('[Sub_ofw_run_command]', kern)

    def test_powershell_liefert_ausgabe_und_exitcode(self):
        import shutil
        import subprocess
        powershell = shutil.which('powershell')
        if not powershell:
            self.skipTest('Windows PowerShell ist nicht verfuegbar')
        faelle = (('Write-Output \'er sagt "ja"\'', 'er sagt "ja"', '0'),
                  ('exit 3', None, '3'),
                  ('throw "kaputt"', 'kaputt', '1'),
                  ('Get-Item C:\\gibt\\es\\nicht.txt\nWrite-Output weiter', None, '1'))
        for run, ausgabe, code in faelle:
            with tempfile.TemporaryDirectory() as ordner:
                skript = os.path.join(ordner, 'aufruf.ps1')
                with open(skript, 'w', encoding='utf-8-sig') as handle:
                    handle.write(GEN.befehl_aufruf(run) + '\n')
                lauf = subprocess.run([powershell, '-NoProfile', '-ExecutionPolicy', 'Bypass',
                                       '-File', skript], capture_output=True, text=True,
                                      timeout=120)
            zeilen = [z.strip() for z in lauf.stdout.splitlines() if z.strip()]
            self.assertIn(GEN.BEFEHL_KENNUNG + code, zeilen, run)
            if ausgabe:
                self.assertIn(ausgabe, zeilen, run)
            self.assertNotIn('weiter', zeilen, 'ein Cmdlet-Fehler bricht den Befehl ab')


class FehlerAbbruchTest(unittest.TestCase):
    """
    isFatalError beendet laut opsi-script-Handbuch das Skript sofort. Es
    steht deshalb nur in Sub_ofw_finish - sonst liefe nach einem Fehler
    weder das Aufraeumen noch ein Befehl mit when = "always".
    """

    def test_abbruch_erst_am_ende(self):
        pfad = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA',
                            'ofw-core.opsiinc')
        with open(pfad, encoding='utf-8') as handle:
            text = handle.read()
        fail = text.split('\n[Sub_ofw_fail]', 1)[1].split('\n[', 1)[0]
        finish = text.split('\n[Sub_ofw_finish]', 1)[1].split('\n[', 1)[0]

        anweisungen = [z for z in text.splitlines()
                       if 'isFatalError' in z and not z.lstrip().startswith(';')]
        self.assertNotIn('isFatalError', ''.join(
            z for z in fail.splitlines() if not z.lstrip().startswith(';')))
        self.assertEqual(len(anweisungen), 1, anweisungen)
        self.assertIn('isFatalError $OfwFatalMsg$', finish)
        self.assertLess(finish.index('isFatalError'), finish.index('ExitWindows'))


class BlockierendeProzesseTest(unittest.TestCase):
    """
    kill_running_processes beendet hart (Stop-Process, also
    TerminateProcess) - ein WM_CLOSE waere aus Session 0 wirkungslos.
    Damit der Benutzer trotzdem speichern kann, steht davor die Frist
    aus kill_wait_seconds.
    """

    def setUp(self):
        wurzel = os.path.join(os.path.dirname(__file__), '..', 'common')
        with open(os.path.join(wurzel, 'CLIENT_DATA', 'ofw-core.opsiinc'),
                  encoding='utf-8') as handle:
            self.kern = handle.read()
        with open(os.path.join(wurzel, 'CLIENT_DATA', 'declarations.opsiinc'),
                  encoding='utf-8') as handle:
            self.dekl = handle.read()
        self.standard = GEN.load_toml(os.path.join(
            wurzel, 'OPSI', 'properties.d', 'standard.toml'))

    def _property(self, name):
        for eintrag in self.standard.get('property', []):
            if eintrag.get('name') == name:
                return eintrag
        self.fail('Property ' + name + ' fehlt in standard.toml')

    def test_frist_ist_eine_property_mit_festen_werten(self):
        eintrag = self._property('kill_wait_seconds')

        self.assertEqual(eintrag['default'], ['120'])
        self.assertIn('0', eintrag['values'])
        # Der Wert geht unveraendert an sleepSeconds - eine freie
        # Eingabe wie "zwei Minuten" scheiterte erst auf dem Client.
        self.assertFalse(eintrag['editable'])
        self.assertFalse(eintrag['multivalue'])

    def test_variablen_sind_deklariert(self):
        for name in ('PropKillWaitSeconds', 'OfwRunningProcs', 'OfwLoggedOnUser'):
            self.assertIn('DefVar $' + name + '$', self.dekl)
        self.assertIn('Set $PropKillWaitSeconds$   = '
                      'GetProductProperty("kill_wait_seconds", "120")', self.kern)

    def test_erst_sammeln_dann_einmal_entscheiden(self):
        """
        Drei blockierende Programme duerfen nicht drei Fristen
        nacheinander ergeben - und die Meldung soll alle nennen.
        """
        sammeln = self.kern.index('[Sub_ofw_check_one_process]')
        entscheiden = self.kern.index('Sub_ofw_close_processes')

        self.assertLess(entscheiden, sammeln)
        self.assertNotIn('Stop-Process', self.kern[sammeln:sammeln + 400])
        self.assertIn('Set $OfwFailMsg$ = "Diese Programme laufen und wuerden '
                      'den Vorgang stoeren: " + $OfwRunningProcs$', self.kern)

    def test_frist_nur_mit_angemeldetem_benutzer(self):
        block = self.kern[self.kern.index('[Sub_ofw_close_processes]'):]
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
        block = self.kern[self.kern.index('[Sub_ofw_close_processes]'):]
        block = block[:block.index('[Sub_ofw_kill_one_process]')]
        nach_dem_toeten = block[block.index('do Sub_ofw_kill_one_process'):]

        self.assertIn('Sub_ofw_collect_processes', nach_dem_toeten)
        self.assertIn('Set $OfwFailMsg$ = "Diese Programme liessen sich nicht '
                      'beenden: " + $OfwRunningProcs$', nach_dem_toeten)

    def test_ohne_ueberlebende_wird_nicht_beendet(self):
        """
        Hat der Benutzer alles geschlossen, soll weder Stop-Process noch
        die Wartezeit fuer die Dateihandles anfallen.
        """
        block = self.kern[self.kern.index('[Sub_ofw_close_processes]'):]
        block = block[:block.index('[Sub_ofw_kill_one_process]')]
        stelle = block.index('Sub_ofw_collect_processes')

        self.assertIn('if $OfwRunningProcs$ = ""', block[stelle:])
        self.assertIn('comment "Alle blockierenden Programme wurden geschlossen',
                      block[stelle:])
        self.assertLess(block.index('comment "Alle blockierenden Programme'),
                        block.index('do Sub_ofw_kill_one_process'))

    def test_hart_beendet_wird_nur_an_einer_stelle(self):
        self.assertEqual(self.kern.count("powershellCall('Stop-Process"), 1)
        block = self.kern[self.kern.index('[Sub_ofw_kill_one_process]'):]
        self.assertIn('Stop-Process -Name "%ofwproc%" -Force', block)


class SkriptKonventionTest(unittest.TestCase):
    """
    opsi-Skripte sind reines ASCII mit LF - siehe README. Ohne encoding=
    liest opsi-script sie in der Codepage des Clients; ein Umlaut ergibt
    dort eine Warnung oder Zeichensalat.
    """

    def test_ascii_und_lf(self):
        wurzel = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        for name in sorted(os.listdir(wurzel)):
            if not name.endswith(('.opsiinc', '.opsiscript')):
                continue
            with open(os.path.join(wurzel, name), 'rb') as handle:
                inhalt = handle.read()
            self.assertNotIn(b'\r', inhalt, name + ' hat CRLF')
            self.assertTrue(all(b < 128 for b in inhalt), name + ' ist nicht reines ASCII')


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

    def test_nur_msu_und_delldup_starten_sofort_neu(self):
        """
        Beide wirken erst nach dem Neustart: das Windows-Update beim
        Booten, die Firmware beim POST.
        """
        sofort = sorted(n for n, s in GEN.INSTALLER_TYPES.items()
                        if s['reboot_style'] == 'immediate')

        self.assertEqual(sofort, ['delldup', 'msu'])



class UmgebungTest(unittest.TestCase):
    """
    [install] environment: Umgebungsvariablen nur fuer den Installer. Er
    laeuft dann ueber cmd.exe - geprueft wird der Aufbau, das Skript am
    Client und die erzeugte Zeile einmal in echtem cmd.exe.
    """

    def eintraege(self, umgebung, typ='inno'):
        return GEN.environment_entries({'environment': umgebung}, typ)

    def fehler(self, umgebung, typ='inno'):
        with self.assertRaises(GEN.BuildError) as ausnahme:
            self.eintraege(umgebung, typ)
        return str(ausnahme.exception)

    def test_ohne_angabe_bleibt_alles_wie_bisher(self):
        self.assertEqual(GEN.environment_entries({}, 'inno'), [])
        self.assertEqual(self.eintraege({}), [])
        self.assertEqual(GEN.environment_set([]), '')
        self.assertEqual(GEN.environment_wrap('"x.exe" /S', ''), '"x.exe" /S')

    def test_aufbau(self):
        vorspann = GEN.environment_set(self.eintraege({'FOO': 'a b&c', 'BAR': 'x=y'}))
        self.assertEqual(vorspann, 'set "FOO=a b&c" && set "BAR=x=y" && ')
        self.assertEqual(
            GEN.environment_wrap('"%ScriptPath%\\files\\s.exe" /S', vorspann),
            '"%System%\\cmd.exe" /D /S /C "set "FOO=a b&c" && set "BAR=x=y" && '
            '"%ScriptPath%\\files\\s.exe" /S"')

    def test_pruefungen(self):
        self.assertIn('Tabelle', self.fehler('FOO=bar'))
        self.assertIn('Variablenname', self.fehler({'1A': 'x'}))
        self.assertIn('Variablenname', self.fehler({'A-B': 'x'}))
        self.assertIn('dieselbe Variable', self.fehler({'foo': '1', 'FOO': '2'}))
        self.assertIn('Anfuehrungszeichen stehen', self.fehler({'A': 1}))
        self.assertIn('keinen Wert', self.fehler({'A': ''}))
        self.assertIn('doppeltes Anfuehrungszeichen', self.fehler({'A': 'a"b'}))
        self.assertIn('Steuerzeichen', self.fehler({'A': 'a\nb'}))
        self.assertIn('$Name$', self.fehler({'A': '$ProductId$'}))

    def test_typen_ohne_wirkung(self):
        self.assertIn('Dienst', self.fehler({'A': '1'}, 'msi'))
        self.assertIn('Dienst', self.fehler({'A': '1'}, 'advancedmsi'))
        self.assertIn('nicht dokumentiert', self.fehler({'A': '1'}, 'msu'))
        self.assertIn('keinen Installer', self.fehler({'A': '1'}, 'files'))
        for typ in ('inno', 'nsis', 'generic', 'selfextract'):
            self.assertTrue(self.eintraege({'A': '1'}, typ), typ)

    def test_opsi_script_literal_mit_beiden_anfuehrungszeichen(self):
        vorspann = GEN.environment_set(self.eintraege({'A': "it's"}))
        literal = GEN.o_ausdruck(vorspann)
        self.assertEqual(
            literal,
            '"set " + \'"\' + "A=it\'s" + \'"\' + " && "')
        self.assertEqual(GEN.o_ausdruck('set "A=1" && '), '\'set "A=1" && \'')

    def test_skript_am_client(self):
        wurzel = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        with open(os.path.join(wurzel, 'ofw-install.opsiinc'), encoding='utf-8') as handle:
            skript = handle.read()
        with open(os.path.join(wurzel, 'declarations.opsiinc'), encoding='utf-8') as handle:
            dekl = handle.read()

        # Dieselbe Zeile wie environment_wrap() - Vorschau und Client
        # duerfen nicht auseinanderlaufen.
        self.assertIn("Set $InstallCommandLine$ = '" + GEN.CMD_AUFRUF
                      + "' + $InstallEnvSet$ + $InstallCommandLine$ + '\"'", skript)
        self.assertIn('strLength($InstallCommandLine$)', skript)
        self.assertIn('INT> "' + str(GEN.CMD_MAX_ZEICHEN) + '"', skript)
        self.assertIn('DefVar $InstallEnvSet$', dekl)
        # Umhuellt wird erst nach dem Umbiegen auf die lokale Kopie, und
        # gestartet erst, wenn die Laengenpruefung nichts gefunden hat.
        self.assertLess(skript.index('$LocalFilesDir$ + "\\")'),
                        skript.index('+ $InstallEnvSet$ +'))
        self.assertLess(skript.index('+ $InstallEnvSet$ +'),
                        skript.index('\tWinBatch_ofw_install'))

    @unittest.skipUnless(os.name == 'nt', 'cmd.exe gibt es nur unter Windows')
    def test_echtes_cmd(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as ordner:
            verzeichnis = os.path.join(ordner, 'mit Leerzeichen & Zeichen')
            os.makedirs(verzeichnis)
            programm = os.path.join(verzeichnis, 'zeige umgebung.py')
            with open(programm, 'w', encoding='utf-8') as handle:
                handle.write('import os, sys\n'
                             'print(os.environ.get("OFW_A"))\n'
                             'print(os.environ.get("OFW_B"))\n'
                             'print(sys.argv[2])\n'
                             'sys.exit(int(sys.argv[1]))\n')
            vorspann = GEN.environment_set(self.eintraege(
                {'OFW_A': 'a b&c|d<e>f^g', 'OFW_B': "it's=1"}))
            aufruf = ('"' + sys.executable + '" "' + programm + '" 3010 '
                      '/LOG="C:\\a b\\l.log"')
            zeile = GEN.environment_wrap(aufruf, vorspann).replace(
                '%System%', os.path.join(os.environ['SystemRoot'], 'System32'))
            lauf = subprocess.run(zeile, capture_output=True, text=True, timeout=60)

        self.assertEqual(lauf.returncode, 3010, lauf.stderr)
        self.assertEqual(lauf.stdout.splitlines(),
                         ['a b&c|d<e>f^g', "it's=1", '/LOG=C:\\a b\\l.log'])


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


class ErkennungswegTest(unittest.TestCase):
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


class ZweistufigTest(unittest.TestCase):
    """
    "Wirkt erst nach dem Neustart" und "wird an der Buildnummer
    erkannt" sind zwei verschiedene Aussagen. Sie hingen an derselben
    Bedingung, weshalb ein .NET-Rollup ohne Buildnummern-Erkennung auch
    seine Nachpruefung verlor.
    """

    def test_zweistufig_haengt_am_typ_nicht_am_erkennungsweg(self):
        zweistufig = sorted(n for n, s in GEN.INSTALLER_TYPES.items()
                            if s['reboot_style'] == 'immediate')

        self.assertEqual(zweistufig, ['delldup', 'msu'])
        # Und die beiden erkennen auf verschiedenen Wegen.
        self.assertNotEqual(GEN.INSTALLER_TYPES['delldup']['detect_mode'],
                            GEN.INSTALLER_TYPES['msu']['detect_mode'])

    def test_das_framework_fragt_nach_verifyafterreboot(self):
        import io
        import os as _os
        basis = _os.path.join(_os.path.dirname(__file__), '..', 'common',
                              'CLIENT_DATA')
        for name in ('ofw-core.opsiinc', 'ofw-install.opsiinc',
                     'ofw-detect.opsiinc'):
            with io.open(_os.path.join(basis, name), encoding='utf-8') as h:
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
        teile = GEN.render_install_command(
            'delldup', 'bios.exe', 'intern_x', {}).split()

        self.assertIn('/s', teile)
        self.assertNotIn('/r', [t.lower() for t in teile])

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


class DellBiosBauTest(unittest.TestCase):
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
        self._ordner = tempfile.TemporaryDirectory()
        self.wurzel = self._ordner.name
        shutil.copytree(os.path.join(os.path.dirname(__file__), '..', 'common'),
                        os.path.join(self.wurzel, 'common'))
        self.produkt = os.path.join(self.wurzel, 'products', 'dell-bios-test')
        os.makedirs(os.path.join(self.produkt, 'files'))
        with open(os.path.join(self.produkt, 'files', 'bios.exe'), 'wb') as handle:
            handle.write(b'MZ' + b'\0' * 62)
        with open(os.path.join(self.produkt, 'probe.json'), 'w',
                  encoding='utf-8') as handle:
            # Die Version des Update-Rahmens - genau die, die NICHT gelten darf.
            json.dump({'installer': 'bios.exe', 'size': 64,
                       'version': '5.2.1', 'detected_type': ''}, handle)

    def tearDown(self):
        self._ordner.cleanup()

    def baue(self, version_zeile):
        with open(os.path.join(self.produkt, 'product.toml'), 'w',
                  encoding='utf-8') as handle:
            handle.write(self.TOML.format(version=version_zeile))
        GEN.build(self.wurzel, 'dell-bios-test')
        with open(os.path.join(self.wurzel, 'build', 'dell-bios-test',
                               'CLIENT_DATA', 'product.opsiinc'),
                  encoding='utf-8') as handle:
            return handle.read()

    def wert(self, text, name):
        treffer = GEN.re.search(r'Set \$' + name + r'\$\s+= "([^"]*)"', text)
        self.assertIsNotNone(treffer, name)
        return treffer.group(1)

    def test_zweistufig_mit_bios_erkennung(self):
        text = self.baue('version   = "1.28.0"\n')

        self.assertEqual(self.wert(text, 'DetectMode'), 'bios')
        self.assertEqual(self.wert(text, 'VerifyAfterReboot'), 'true')
        self.assertEqual(self.wert(text, 'RebootStyle'), 'immediate')
        self.assertEqual(self.wert(text, 'UninstallPossible'), 'false')

    def test_sollversion_ist_die_bios_version(self):
        """Nicht 5.2.1 aus probe.json - das ist der Update-Rahmen."""
        text = self.baue('version   = "1.28.0"\n')

        self.assertEqual(self.wert(text, 'ProductVersion'), '1.28.0')

    def test_ohne_version_bricht_der_bau_ab_und_sagt_warum(self):
        with self.assertRaises(GEN.BuildError) as fehler:
            self.baue('')

        self.assertIn('Update-Rahmens', str(fehler.exception))
        self.assertIn('Dell-Downloadseite', str(fehler.exception))


class UmgebungBauTest(unittest.TestCase):
    """Ein Inno-Produkt ganz bauen, einmal mit und einmal ohne Variablen."""

    # Das Geruest von DellBiosBauTest, ohne dessen Tests zu erben.
    setUp = DellBiosBauTest.setUp
    tearDown = DellBiosBauTest.tearDown
    baue = DellBiosBauTest.baue
    wert = DellBiosBauTest.wert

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
        text = self.baue("environment = { OFW_A = \"it's\" }\n")
        self.assertIn('Set $InstallEnvSet$', text)
        self.assertIn('"set " + \'"\' + "OFW_A=it\'s" + \'"\' + " && "', text)
        self.assertEqual(self.wert(self.baue(''), 'InstallEnvSet'), '')

    def test_zu_lang(self):
        with self.assertRaises(GEN.BuildError) as ausnahme:
            self.baue('environment = { OFW_A = "' + 'x' * 9000 + '" }\n')
        self.assertIn('8191', str(ausnahme.exception))


class EigenePropertyTest(unittest.TestCase):
    """[[property]]-Bloecke und [install] property_args."""

    def prop(self, **werte):
        block = {'type': 'unicode', 'name': 'zabbix_server', 'description': 'Server',
                 'default': '', 'editable': True}
        block.update(werte)
        return block

    def fehler(self, funktion, *argumente):
        with self.assertRaises(GEN.BuildError) as ausnahme:
            funktion(*argumente)
        return str(ausnahme.exception)

    def test_gueltige_properties(self):
        props = [self.prop(required=True), self.prop(name='flag', type='bool', default=False)]
        self.assertEqual(GEN.own_property_entries({'property': props}), props)

    def test_unbekannte_angabe(self):
        self.assertIn('unbekannte Angabe(n) defualt', self.fehler(
            GEN.own_property_entries, {'property': [self.prop(defualt='x')]}))

    def test_name(self):
        self.assertIn('Kleinbuchstaben', self.fehler(
            GEN.own_property_entries, {'property': [self.prop(name='Zabbix-Server')]}))

    def test_required_nur_bei_unicode(self):
        self.assertIn('required gibt es nur', self.fehler(
            GEN.own_property_entries,
            {'property': [self.prop(type='bool', required=True, default=False)]}))
        self.assertIn('required gibt es nur', self.fehler(
            GEN.own_property_entries,
            {'property': [self.prop(multivalue=True, required=True)]}))

    def test_nicht_editierbar_ohne_werte(self):
        self.assertIn('kein Wert eintragen', self.fehler(
            GEN.own_property_entries, {'property': [self.prop(editable=False)]}))

    def test_leere_vorgabe_ist_keine_vorgabe(self):
        text = GEN.render_property(self.prop(required=True), {}, [], [])
        self.assertIn('default = []', text)
        self.assertIn('values = []', text)
        self.assertNotIn('required', text)
        text = GEN.render_property(self.prop(default='192.168.199.13'), {}, [], [])
        self.assertIn('default = ["192.168.199.13"]', text)

    def eintraege(self, args, typ='msi', props=None):
        props = [self.prop(required=True), self.prop(name='zabbix_sourceip')] \
            if props is None else props
        return GEN.property_arg_entries({'property_args': args}, typ, props)

    def test_eintraege_zerlegen(self):
        (eins, zwei) = self.eintraege(['SERVER="{property:zabbix_server}"',
                                       '-src {property:zabbix_sourceip}:{property:zabbix_server}'])
        self.assertEqual(eins['stuecke'], [('text', 'SERVER="'),
                                           ('property', 'zabbix_server', True),
                                           ('text', '"')])
        self.assertEqual(zwei['stuecke'], [('text', '-src '),
                                           ('property', 'zabbix_sourceip', False),
                                           ('text', ':'),
                                           ('property', 'zabbix_server', True)])

    def test_eintrag_ohne_platzhalter(self):
        self.assertIn('gehoeren nach [install] args',
                      self.fehler(self.eintraege, ['/quiet']))

    def test_unbekannte_property(self):
        self.assertIn("keine eigene Property 'gibtsnicht'",
                      self.fehler(self.eintraege, ['X={property:gibtsnicht}']))

    def test_bool_property(self):
        props = [self.prop(name='flag', type='bool', default=False)]
        self.assertIn('unicode', self.fehler(self.eintraege, ['X={property:flag}'],
                                             'msi', props))

    def test_unvollstaendiger_platzhalter(self):
        self.assertIn('unvollstaendig', self.fehler(
            self.eintraege, ['X={property:zabbix_server} Y={property:zabbix_sourceip']))

    def test_variable_im_eintrag(self):
        self.assertIn('$Name$', self.fehler(
            self.eintraege, ['X={property:zabbix_server} $Foo$']))

    def test_typ_ohne_angehaengte_argumente(self):
        self.assertIn('generic', self.fehler(
            self.eintraege, ['X={property:zabbix_server}'], 'generic'))

    def test_ohne_typ_und_properties_nur_die_form(self):
        (eintrag,) = GEN.property_arg_entries({'property_args': ['X={property:egal}']})
        self.assertEqual(eintrag['stuecke'][1], ('property', 'egal', False))

    def test_platzhalter_an_falscher_stelle(self):
        for install in ({'args': 'SERVER={property:x}'},
                        {'msiProperties': ['SERVER={property:x}']},
                        {'environment': {'A': '{property:x}'}}):
            self.assertIn('property_args', self.fehler(
                GEN.check_property_placeholders, install, {}))
        self.assertIn('property_args', self.fehler(
            GEN.check_property_placeholders, {}, {'command': 'x {property:x}'}))

    def test_variable_in_args(self):
        self.assertIn('woertlich', self.fehler(
            GEN.check_property_placeholders, {'args': 'SERVER=$zabbix_server$'}, {}))
        GEN.check_property_placeholders({'args': '/S /D=%ProgramFiles%'}, {})

    def test_sektion(self):
        text = GEN.render_product_sections('demo', property_args=self.eintraege(
            ['SERVER="{property:zabbix_server}"', 'SOURCEIP="{property:zabbix_sourceip}"']))
        teil = text.split('[Sub_ofw_product_property_args]', 1)[1]
        self.assertIn('trim(GetProductProperty("zabbix_server", ""))', teil)
        self.assertIn("Set $OfwPropArg$  = $OfwPropArg$ + 'SERVER=\"'", teil)
        self.assertIn('Set $InstallerArgs$ = $InstallerArgs$ + " " + $OfwPropArg$', teil)
        # Nur die Pflicht-Property bricht ab; die Pruefung auf " gilt fuer beide.
        server, quelle = teil.split('; SOURCEIP=')
        self.assertIn('Die Property zabbix_server ist leer', server)
        self.assertNotIn('ist leer, wird fuer die Installation', quelle)
        self.assertIn('Die Property zabbix_sourceip enthaelt', quelle)
        # Nichts, was opsi-script als Variable laese, ausser den eigenen.
        erlaubt = {'$OfwPropArg$', '$OfwPropValue$', '$OfwPropSkip$', '$InstallerArgs$',
                   '$OfwFailMsg$'}
        self.assertEqual(set(GEN.re.findall(r'\$\w+\$', teil)) - erlaubt, set())

    def test_sektion_ohne_eintraege(self):
        text = GEN.render_product_sections('demo')
        self.assertIn('[Sub_ofw_product_property_args]\n'
                      'comment "Keine Argumente aus Properties konfiguriert."', text)

    def test_setup_ruft_die_sektion_vor_jeder_aenderung(self):
        wurzel = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        with open(os.path.join(wurzel, 'setup.opsiscript'), encoding='utf-8') as handle:
            setup = handle.read()
        with open(os.path.join(wurzel, 'declarations.opsiinc'), encoding='utf-8') as handle:
            deklarationen = handle.read()
        position = setup.index('\tSub_ofw_product_property_args')
        self.assertLess(setup.index('Sub_ofw_decide'), position)
        self.assertLess(position, setup.index('\tSub_ofw_pre_install'))
        self.assertLess(position, setup.index('\tSub_ofw_uninstall_existing'))
        for name in ('$OfwPropArg$', '$OfwPropValue$', '$OfwPropSkip$'):
            self.assertIn('DefVar ' + name, deklarationen)


class EigenePropertyBauTest(unittest.TestCase):
    """Ein Produkt mit eigenen Properties ganz bauen."""

    setUp = DellBiosBauTest.setUp
    tearDown = DellBiosBauTest.tearDown
    baue = DellBiosBauTest.baue
    wert = DellBiosBauTest.wert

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

    def lies(self, name):
        with open(os.path.join(self.wurzel, 'build', 'dell-bios-test', name),
                  encoding='utf-8') as handle:
            return handle.read()

    def test_bauen(self):
        import tomllib
        ohne = self.baue('')
        mit = self.baue("property_args = ['-server \"{property:zabbix_server}\"', "
                        "'-source {property:zabbix_sourceip}']\n" + self.PROPS)
        # product.opsiinc aendert sich nicht - die Werte kommen am Client dazu.
        self.assertEqual(ohne, mit)
        self.assertEqual(self.wert(mit, 'InstallerArgs'), '/S')

        sektionen = self.lies(os.path.join('CLIENT_DATA', 'product-sections.opsiinc'))
        self.assertIn('GetProductProperty("zabbix_sourceip", "")', sektionen)

        control = tomllib.loads(self.lies(os.path.join('OPSI', 'control.toml')))
        eigene = {p['name']: p for p in control['ProductProperty']}
        self.assertEqual(eigene['zabbix_server']['default'], ['192.168.199.13'])
        self.assertEqual(eigene['zabbix_sourceip']['default'], [])
        self.assertTrue(eigene['zabbix_sourceip']['editable'])

    def test_unbekannte_property_bricht_ab(self):
        with self.assertRaises(GEN.BuildError) as ausnahme:
            self.baue("property_args = ['-x {property:fehlt}']\n")
        self.assertIn("'fehlt'", str(ausnahme.exception))


class NichtEntfernbarTest(unittest.TestCase):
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
        moeglich, _ = GEN.resolve_uninstall(
            self.spec('selfextract'), {'possible': False})

        self.assertFalse(moeglich)

    def test_auch_andersherum(self):
        moeglich, _ = GEN.resolve_uninstall(
            self.spec('msu'), {'possible': True})

        self.assertTrue(moeglich)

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


class UeberinstallierenTest(unittest.TestCase):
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


class EdgeUeberinstallierenTest(unittest.TestCase):
    def test_edge_installiert_ueber_und_bleibt_entfernbar(self):
        import io as _io
        import os as _os
        pfad = _os.path.join(_os.path.dirname(__file__), '..', 'products',
                             'win11-ms-edge-enterprise', 'product.toml')
        with _io.open(pfad, encoding='utf-8') as handle:
            text = handle.read()

        self.assertIn('overinstall       = true', text)
        self.assertIn('msiexec.exe /x', text)
        # Beides zugleich waere widerspruechlich und wuerde den Bau
        # abbrechen.
        self.assertNotIn('possible = false', text)


class InnoAufgabenTest(unittest.TestCase):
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
        self._ordner = tempfile.TemporaryDirectory()
        self.wurzel = self._ordner.name
        shutil.copytree(os.path.join(os.path.dirname(__file__), '..', 'common'),
                        os.path.join(self.wurzel, 'common'))
        self.produkt = os.path.join(self.wurzel, 'products', 'inno-test')
        os.makedirs(os.path.join(self.produkt, 'files'))
        with open(os.path.join(self.produkt, 'files', 'setup.exe'), 'wb') as handle:
            handle.write(b'MZ' + b'\0' * 62)
        self.probe = {'installer': 'setup.exe', 'size': 64, 'version': '1.0',
                      'detected_type': 'inno', 'features': [],
                      'tasks': [{'name': 'desktopicon'}, {'name': 'addtopath'}]}
        self._schreibe_probe()

    def _schreibe_probe(self):
        import json
        with open(os.path.join(self.produkt, 'probe.json'), 'w',
                  encoding='utf-8') as handle:
            json.dump(self.probe, handle)

    def tearDown(self):
        self._ordner.cleanup()

    def baue(self, tasks_zeile=''):
        with open(os.path.join(self.produkt, 'product.toml'), 'w',
                  encoding='utf-8') as handle:
            handle.write(self.TOML.format(tasks=tasks_zeile))
        GEN.build(self.wurzel, 'inno-test')
        basis = os.path.join(self.wurzel, 'build', 'inno-test')
        with open(os.path.join(basis, 'CLIENT_DATA', 'product.opsiinc'),
                  encoding='utf-8') as handle:
            opsiinc = handle.read()
        with open(os.path.join(basis, 'OPSI', 'control.toml'), 'rb') as handle:
            control = GEN.tomllib.load(handle)
        return opsiinc, control

    def wert(self, text, name):
        treffer = GEN.re.search(r'Set \$' + name + r'\$\s+= "([^"]*)"', text)
        self.assertIsNotNone(treffer, name)
        return treffer.group(1)

    def property_tasks(self, control):
        return [p for p in control['ProductProperty'] if p['name'] == 'tasks']

    def test_ohne_eintrag_gilt_die_vorgabe_des_installers(self):
        opsiinc, control = self.baue()

        self.assertEqual(self.wert(opsiinc, 'DefaultTasks'), 'installer_default')
        self.assertEqual(self.wert(opsiinc, 'AllTasks'), 'desktopicon,addtopath')
        self.assertIn('tasks', self.wert(opsiinc, 'RuntimeArgSlots').split(','))
        (prop,) = self.property_tasks(control)
        self.assertEqual(prop['default'], ['installer_default'])
        self.assertEqual(prop['values'], ['installer_default', 'desktopicon', 'addtopath'])
        self.assertTrue(prop['multivalue'])

    def test_auswahl(self):
        opsiinc, control = self.baue('tasks = ["addtopath"]\n')

        self.assertEqual(self.wert(opsiinc, 'DefaultTasks'), 'addtopath')
        self.assertEqual(self.property_tasks(control)[0]['default'], ['addtopath'])

    def test_ausdruecklich_keine(self):
        opsiinc, control = self.baue('tasks = []\n')

        self.assertEqual(self.wert(opsiinc, 'DefaultTasks'), '')
        self.assertEqual(self.property_tasks(control)[0]['default'], [])

    def test_unbekannte_aufgabe_bricht_ab(self):
        with self.assertRaises(GEN.BuildError) as fehler:
            self.baue('tasks = ["gibtsnicht"]\n')
        self.assertIn('gibtsnicht', str(fehler.exception))
        self.assertIn('desktopicon', str(fehler.exception))

    def test_ohne_aufgaben_im_installer_keine_property(self):
        self.probe['tasks'] = []
        self._schreibe_probe()
        opsiinc, control = self.baue()

        self.assertEqual(self.wert(opsiinc, 'AllTasks'), '')
        self.assertEqual(self.property_tasks(control), [])

    def property(self, control, name):
        return [p for p in control['ProductProperty'] if p['name'] == name]

    def test_setup_typ_ohne_eintrag_vorgabe(self):
        self.probe['setup_types'] = [{'name': 'full'}, {'name': 'client'}]
        self._schreibe_probe()
        opsiinc, control = self.baue()

        self.assertEqual(self.wert(opsiinc, 'DefaultSetupType'), 'installer_default')
        self.assertEqual(self.wert(opsiinc, 'AllSetupTypes'), 'full,client')
        self.assertEqual(self.wert(opsiinc, 'RuntimeArgSlots'),
                         'setuptype,components,tasks,extra')
        (prop,) = self.property(control, 'setup_type')
        self.assertEqual(prop['values'], ['installer_default', 'full', 'client'])
        self.assertEqual(prop['default'], ['installer_default'])
        self.assertFalse(prop['multivalue'])

    def test_setup_typ_gesetzt(self):
        self.probe['setup_types'] = [{'name': 'full'}, {'name': 'client'}]
        self._schreibe_probe()
        opsiinc, control = self.baue('setupType = "client"\n')

        self.assertEqual(self.wert(opsiinc, 'DefaultSetupType'), 'client')
        self.assertEqual(self.property(control, 'setup_type')[0]['default'], ['client'])

    def test_unbekannter_setup_typ_bricht_ab(self):
        self.probe['setup_types'] = [{'name': 'full'}]
        self._schreibe_probe()
        with self.assertRaises(GEN.BuildError) as fehler:
            self.baue('setupType = "client"\n')
        self.assertIn('full', str(fehler.exception))

    def test_ohne_setup_typen_keine_property(self):
        _opsiinc, control = self.baue()
        self.assertEqual(self.property(control, 'setup_type'), [])

    def test_andere_typen_kennen_keine_aufgaben(self):
        spec = GEN.INSTALLER_TYPES['nsis']
        with self.assertRaises(GEN.BuildError):
            GEN.resolve_tasks(spec, {'tasks': ['x']}, {}, 'p')
        self.assertEqual(GEN.resolve_tasks(spec, {}, {'tasks': [{'name': 'x'}]}, 'p'),
                         (None, []))


class InnoAufgabenSkriptTest(unittest.TestCase):
    """Der Client bildet dieselben drei Faelle wie die Vorschau im Fenster."""

    def test_drei_faelle_im_skript(self):
        wurzel = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        with open(os.path.join(wurzel, 'ofw-core.opsiinc'), encoding='utf-8') as handle:
            kern = handle.read()
        with open(os.path.join(wurzel, 'declarations.opsiinc'), encoding='utf-8') as handle:
            dekl = handle.read()

        self.assertIn('GetProductProperty("tasks", $DefaultTasks$)', kern)
        self.assertIn(',' + GEN.TASKS_VORGABE + ',', kern)
        self.assertIn('"/MERGETASKS="', kern)
        self.assertIn('"/TASKS="', kern)
        self.assertIn('GetProductProperty("setup_type", $DefaultSetupType$)', kern)
        self.assertIn('"/TYPE="', kern)
        for name in ('DefaultTasks', 'AllTasks', 'EffectiveTasks', 'TasksArg',
                     'DefaultSetupType', 'AllSetupTypes', 'EffectiveSetupType',
                     'SetupTypeArg'):
            self.assertIn('DefVar $' + name + '$', dekl)


class NeustartsperreTest(unittest.TestCase):
    """
    install.rebootBlockingProcesses ist nur noch die VORGABE einer
    Property. Gilt am Client etwas anderes, soll das ohne neues Paket
    gehen - wie bei features und tasks.
    """

    setUp = DellBiosBauTest.setUp
    tearDown = DellBiosBauTest.tearDown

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

    def baue(self, extra=''):
        with open(os.path.join(self.produkt, 'product.toml'), 'w',
                  encoding='utf-8') as handle:
            handle.write(self.TOML.format(extra=extra))
        GEN.build(self.wurzel, 'dell-bios-test')
        gebaut = os.path.join(self.wurzel, 'build', 'dell-bios-test')
        with open(os.path.join(gebaut, 'CLIENT_DATA', 'product.opsiinc'),
                  encoding='utf-8') as handle:
            produkt = handle.read()
        with open(os.path.join(gebaut, 'OPSI', 'control.toml'),
                  encoding='utf-8') as handle:
            control = handle.read()
        return produkt, control

    def _property_block(self, control):
        stelle = control.index('name = "reboot_blocking_processes"')
        ende = control.find('[[ProductProperty]]', stelle)
        return control[stelle:ende if ende > 0 else len(control)]

    def test_vorgabe_steht_als_property_im_paket(self):
        produkt, control = self.baue()
        block = self._property_block(control)

        # Die Namen ohne .exe - Get-Process erwartet den blossen Namen.
        self.assertIn('default = ["OUTLOOK", "WINWORD"]', block)
        # Auch unter values, sonst liesse sich die Vorgabe in configed
        # nicht wieder herstellen, wenn sie einmal abgewaehlt ist.
        self.assertIn('values = ["OUTLOOK", "WINWORD"]', block)
        self.assertIn('multivalue = true', block)
        self.assertIn('Set $DefaultRebootBlockingProcesses$ = "OUTLOOK,WINWORD"',
                      produkt)

    def test_property_defaults_sticht_das_paket(self):
        _produkt, control = self.baue(
            '\n[property_defaults]\n'
            'reboot_blocking_processes = ["EXCEL"]\n')
        block = self._property_block(control)

        self.assertIn('default = ["EXCEL"]', block)

    def test_client_liest_die_property_und_normalisiert(self):
        wurzel = os.path.join(os.path.dirname(__file__), '..', 'common', 'CLIENT_DATA')
        with open(os.path.join(wurzel, 'ofw-core.opsiinc'), encoding='utf-8') as handle:
            kern = handle.read()

        self.assertIn('Set $RebootBlockingProcesses$ = GetProductProperty('
                      '"reboot_blocking_processes", $DefaultRebootBlockingProcesses$)',
                      kern)
        block = kern[kern.index('[Sub_ofw_normalize_reboot_blocking]'):]
        block = block[:block.index('[Sub_ofw_normalize_tasks]')]
        # Aus configed getippt: "OUTLOOK.EXE" faende Get-Process nicht.
        self.assertIn('lower($RebootBlockingProcesses$)', block)
        self.assertIn('stringReplace($RebootBlockingProcesses$, ".exe", "")', block)


class BildmasseTest(unittest.TestCase):
    """
    Die Masse kommen aus dem Dateikopf, ohne Bibliothek - das Projekt
    hat bis heute keine einzige Fremdabhaengigkeit, und fuer eine
    Groessenangabe soll das so bleiben.

    Gelesen werden nur die ersten 32 Byte. Eine gueltige Bilddatei
    braucht es dafuer nicht, was diese Tests angenehm klein macht.
    """

    import struct as _struct

    def _png(self, breite, hoehe):
        return (b'\x89PNG\r\n\x1a\n' + self._struct.pack('>I', 13) + b'IHDR'
                + self._struct.pack('>II', breite, hoehe))

    def _bmp(self, breite, hoehe):
        return (b'BM' + b'\x00' * 16
                + breite.to_bytes(4, 'little')
                + hoehe.to_bytes(4, 'little') + b'\x00' * 8)

    def _mit(self, inhalt, name='x'):
        pfad = os.path.join(self.ordner.name, name)
        with open(pfad, 'wb') as handle:
            handle.write(inhalt)
        return pfad

    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.ordner.cleanup()

    def test_png(self):
        self.assertEqual(GEN.bildmasse(self._mit(self._png(512, 512))),
                         (512, 512))

    def test_bmp(self):
        self.assertEqual(GEN.bildmasse(self._mit(self._bmp(160, 160))),
                         (160, 160))

    def test_bmp_mit_negativer_hoehe(self):
        """Bei einem BMP von oben nach unten ist die Hoehe negativ."""
        kopf = (b'BM' + b'\x00' * 16 + (160).to_bytes(4, 'little')
                + (-160).to_bytes(4, 'little', signed=True) + b'\x00' * 8)

        self.assertEqual(GEN.bildmasse(self._mit(kopf)), (160, 160))

    def test_unbekanntes_format_liefert_null(self):
        self.assertEqual(GEN.bildmasse(self._mit(b'\xff\xd8\xff' * 12)), (0, 0))

    def test_fehlende_datei_liefert_null(self):
        self.assertEqual(GEN.bildmasse('/gibt/es/nicht.png'), (0, 0))

    def test_warnung_nur_bei_abweichender_groesse(self):
        self.assertEqual(
            GEN.pruefe_bildgroesse(self._mit(self._png(160, 160), 'a.png')), [])
        meldungen = GEN.pruefe_bildgroesse(
            self._mit(self._png(512, 512), 'b.png'))

        self.assertEqual(len(meldungen), 1)
        self.assertIn('512x512', meldungen[0])
        self.assertIn('160x160', meldungen[0])

    def test_unlesbares_bild_meldet_nichts(self):
        """Keine Groesse, keine Aussage - und schon gar kein Abbruch."""
        self.assertEqual(
            GEN.pruefe_bildgroesse(self._mit(b'kein Bild', 'c.jpg')), [])


if __name__ == '__main__':
    unittest.main()
