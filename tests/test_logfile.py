"""
Tests fuer bin/win/logfile.py - das Protokoll als Syslog-Datei.

Geprueft wird vor allem, dass jeder erzeugte Satz der Grammatik aus
RFC 5424 genuegt. Ein Protokoll, das ein Sammler nicht liest, waere die
Muehe nicht wert, und ein Formatfehler faellt sonst erst dort auf.
"""

import datetime
import importlib.util
import os
import re
import sys
import tempfile
import threading
import unittest


def _load(name, file):
    """
    Modul laden und in sys.modules eintragen.

    Der Eintrag ist wichtig: panel_runner holt sich logfile per import.
    Ohne ihn entstuende dabei eine ZWEITE Ausgabe des Moduls mit eigener
    Sitzung, und die Pruefung saehe von dem, was der Runner schreibt,
    nichts.
    """
    if name in sys.modules:
        return sys.modules[name]
    path = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', file)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


LOGFILE = _load('logfile', 'logfile.py')
RUNNER = _load('panel_runner', 'panel_runner.py')


# Die Grammatik aus RFC 5424, Abschnitt 6, soweit sie hier gebraucht wird:
#
#   SYSLOG-MSG = HEADER SP STRUCTURED-DATA [SP MSG]
#   HEADER     = PRI VERSION SP TIMESTAMP SP HOSTNAME SP APP-NAME SP
#                PROCID SP MSGID
#
# PRINTUSASCII ist 33-126; MSG darf alles enthalten, nur keinen Umbruch.
PRINTUSASCII = r'[!-~]'
RECORD = re.compile(
    r'^<(?P<pri>\d{1,3})>1 '
    r'(?P<stamp>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}'
    r'(?:Z|[+-]\d{2}:\d{2})) '
    r'(?P<host>' + PRINTUSASCII + r'{1,255}) '
    r'(?P<app>' + PRINTUSASCII + r'{1,48}) '
    r'(?P<pid>' + PRINTUSASCII + r'{1,128}) '
    r'(?P<msgid>' + PRINTUSASCII + r'{1,32}) '
    r'(?P<data>-|\[.*\])'
    r'(?: (?P<msg>.*))?$'
)

WHEN = datetime.datetime(
    2026, 9, 19, 21, 47, 0, 123000,
    tzinfo=datetime.timezone(datetime.timedelta(hours=2)))


def satz(line, msgid='-', **rest):
    return LOGFILE.format_record(line, msgid, when=WHEN, hostname='WS-SHINJI',
                                 pid=4712, **rest)


class FormatTest(unittest.TestCase):
    def test_der_satz_sieht_aus_wie_vorgesehen(self):
        self.assertEqual(
            satz('--- Serverstand abrufen', 'serverstatus'),
            '<133>1 2026-09-19T21:47:00.123+02:00 WS-SHINJI opsi-panel 4712 '
            'serverstatus - --- Serverstand abrufen')

    def test_jeder_satz_genuegt_der_grammatik(self):
        for line in ('Fertig nach 12 s', '', '  intern_7zip   26.03.00.0-4',
                     'FEHLER: Verbindung abgelehnt', '=' * 67,
                     'Bestätigung für „Prüfadresse"', '\tmit Tabulator'):
            with self.subTest(line=line):
                self.assertRegex(satz(line, 'build'), RECORD)

    def test_ohne_zeitvorgabe_bleibt_es_regelkonform(self):
        self.assertRegex(LOGFILE.format_record('Fertig', 'probe'), RECORD)

    def test_die_felder_stehen_an_ihrem_platz(self):
        found = RECORD.match(satz('Fertig', 'retrieve'))
        self.assertEqual(found.group('host'), 'WS-SHINJI')
        self.assertEqual(found.group('app'), 'opsi-panel')
        self.assertEqual(found.group('pid'), '4712')
        self.assertEqual(found.group('msgid'), 'retrieve')
        self.assertEqual(found.group('data'), '-')
        self.assertEqual(found.group('msg'), 'Fertig')

    def test_strukturierte_daten_nur_wo_verlangt(self):
        found = RECORD.match(
            satz('Start', 'session', structured='[origin software="opsi-panel"]'))
        self.assertEqual(found.group('data'), '[origin software="opsi-panel"]')


class MessageTest(unittest.TestCase):
    def test_leerzeile_hat_gar_kein_msg(self):
        # MSG ist optional; ohne Inhalt endet der Satz nach den
        # strukturierten Daten, und zwar ohne das Leerzeichen davor.
        record = satz('')
        self.assertTrue(record.endswith(' -'))
        self.assertRegex(record, RECORD)
        self.assertIsNone(RECORD.match(record).group('msg'))

    def test_einrueckung_bleibt_zeichengenau(self):
        found = RECORD.match(satz('  intern_7zip   26.03.00.0-4'))
        self.assertEqual(found.group('msg'), '  intern_7zip   26.03.00.0-4')

    def test_umlaut_bekommt_das_bom(self):
        self.assertEqual(RECORD.match(satz('Bestätigung')).group('msg'),
                         '﻿Bestätigung')

    def test_ohne_umlaut_kein_bom(self):
        self.assertEqual(RECORD.match(satz('Fertig')).group('msg'), 'Fertig')

    def test_lange_zeilen_werden_nicht_gekuerzt(self):
        # Fuer MSG nennt RFC 5424 keine Grenze; die bekannten 2048 Oktett
        # stammen aus der Abbildung auf UDP, die hier niemand benutzt.
        line = 'x' * 5000
        self.assertEqual(RECORD.match(satz(line)).group('msg'), line)

    def test_steuerzeichen_fallen_heraus_tabulator_bleibt(self):
        self.assertEqual(RECORD.match(satz('a\x07b\tc')).group('msg'), 'ab\tc')

    def test_zu_langes_msgid_wird_beschnitten(self):
        found = RECORD.match(satz('Fertig', 'x' * 40))
        self.assertEqual(len(found.group('msgid')), 32)

    def test_leeres_msgid_wird_zum_nilvalue(self):
        self.assertEqual(RECORD.match(satz('Fertig', '')).group('msgid'), '-')


class ClassifyTest(unittest.TestCase):
    FAELLE = (
        ('FEHLER: Verbindung abgelehnt', 'error', 131),
        ('Fehler beim Lesen', 'error', 131),
        ('Traceback (most recent call last):', 'error', 131),
        ('  SSH FEHLER: kein Schluessel', 'error', 131),
        ('WARNUNG: Version weicht ab', 'warn', 132),
        ('--- Serverstand abrufen', 'head', 133),
        ('# 7zip   (lokal)', 'head', 133),
        ('=' * 67, 'head', 133),
        ('26 Produkt(e) gefunden', '', 134),
        ('  intern_7zip   26.03.00.0-4', '', 134),
        ('', '', 134),
    )

    def test_einstufung_und_schweregrad(self):
        for line, tag, priority in self.FAELLE:
            with self.subTest(line=line):
                self.assertEqual(LOGFILE.classify(line), tag)
                self.assertEqual(
                    RECORD.match(satz(line)).group('pri'), str(priority))

    def test_eingerueckte_abschnittszeile_ist_keine(self):
        # Die Pruefung laeuft auf der rohen Zeile - das ist Absicht, sonst
        # wuerde jede eingerueckte Aufzaehlung zur Kopfzeile.
        self.assertEqual(LOGFILE.classify('   --- kein Kopf'), '')

    def test_das_fenster_benutzt_dieselbe_regel(self):
        # Sonst driften Farbe im Fenster und Schweregrad in der Datei nach
        # der naechsten Aenderung auseinander.
        panel = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win',
                             'opsi_panel.py')
        with open(panel, encoding='utf-8') as handle:
            source = handle.read()
        self.assertIn('logfile.classify(line)', source)
        self.assertNotIn('lowered.startswith("fehler")', source)


class ActionTest(unittest.TestCase):
    def test_ohne_angabe_gilt_das_nilvalue(self):
        self.assertEqual(LOGFILE.current_action(), '-')

    def test_block_setzt_und_stellt_zurueck(self):
        with LOGFILE.action('build'):
            self.assertEqual(LOGFILE.current_action(), 'build')
            with LOGFILE.action('probe'):
                self.assertEqual(LOGFILE.current_action(), 'probe')
            self.assertEqual(LOGFILE.current_action(), 'build')
        self.assertEqual(LOGFILE.current_action(), '-')

    def test_auch_nach_einer_ausnahme_zurueckgestellt(self):
        try:
            with LOGFILE.action('sync'):
                raise RuntimeError('Abbruch')
        except RuntimeError:
            pass
        self.assertEqual(LOGFILE.current_action(), '-')

    def test_jeder_faden_fuer_sich(self):
        # Der Werkzeugabgleich laeuft beim Start neben dem uebrigen
        # Betrieb; global gefuehrt wuerde er dessen Kennung ueberschreiben.
        gesehen = {}

        def lauf(name):
            with LOGFILE.action(name):
                threading.Event().wait(0.01)
                gesehen[name] = LOGFILE.current_action()

        faeden = [threading.Thread(target=lauf, args=(n,))
                  for n in ('toolsync', 'build', 'cli')]
        for faden in faeden:
            faden.start()
        for faden in faeden:
            faden.join()

        self.assertEqual(gesehen, {'toolsync': 'toolsync', 'build': 'build',
                                   'cli': 'cli'})
        self.assertEqual(LOGFILE.current_action(), '-')


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.addCleanup(LOGFILE.close)
        LOGFILE.close()

    def zeilen(self, session):
        with open(session.path, encoding='utf-8') as handle:
            return [z for z in handle.read().split('\n') if z]

    def test_datei_entsteht_mit_erster_zeile(self):
        session = LOGFILE.open_session(directory=self.ordner.name)
        self.assertTrue(os.path.isfile(session.path))
        erste = self.zeilen(session)[0]
        self.assertRegex(erste, RECORD)
        self.assertEqual(RECORD.match(erste).group('msgid'), 'session')
        self.assertTrue(RECORD.match(erste).group('data').startswith('[origin '))

    def test_geschriebenes_steht_drin(self):
        session = LOGFILE.open_session(directory=self.ordner.name)
        session.write('--- Serverstand abrufen', msgid='serverstatus')
        letzte = self.zeilen(session)[-1]
        self.assertEqual(RECORD.match(letzte).group('msg'),
                         '--- Serverstand abrufen')
        self.assertEqual(RECORD.match(letzte).group('msgid'), 'serverstatus')

    def test_mehrzeiliges_bleibt_ein_satz(self):
        # Ein Aufruf, ein Satz - die Folgezeilen stehen roh darunter.
        session = LOGFILE.open_session(directory=self.ordner.name)
        vorher = len(self.zeilen(session))
        session.write('erste\nzweite\ndritte')
        neue = self.zeilen(session)[vorher:]
        self.assertEqual(neue[1:], ['zweite', 'dritte'])
        self.assertEqual(RECORD.match(neue[0]).group('msg'), 'erste')

    def test_die_laufende_aktion_landet_im_satz(self):
        session = LOGFILE.open_session(directory=self.ordner.name)
        with LOGFILE.action('retrieve'):
            LOGFILE.write('Paket abgeholt')
        self.assertEqual(RECORD.match(self.zeilen(session)[-1]).group('msgid'),
                         'retrieve')

    def test_zweites_oeffnen_liefert_dieselbe_sitzung(self):
        # opsi_panel.pyw traegt im Fehlerfall in die schon offene Datei nach.
        erste = LOGFILE.open_session(directory=self.ordner.name)
        zweite = LOGFILE.open_session(directory=self.ordner.name)
        self.assertIs(erste, zweite)
        self.assertEqual(
            len([n for n in os.listdir(self.ordner.name) if n.endswith('.log')]), 1)

    def test_ohne_sitzung_schreibt_niemand(self):
        LOGFILE.close()
        LOGFILE.write('geht ins Leere')     # darf nicht werfen
        self.assertIsNone(LOGFILE.session())

    def test_unbeschreibbares_verzeichnis_gibt_none(self):
        # Eine Datei als "Ordner": makedirs scheitert mit OSError.
        belegt = os.path.join(self.ordner.name, 'keinordner')
        with open(belegt, 'w', encoding='utf-8') as handle:
            handle.write('x')
        self.assertIsNone(LOGFILE.open_session(directory=belegt))

    def test_alle_faeden_schreiben_ganze_zeilen(self):
        session = LOGFILE.open_session(directory=self.ordner.name)
        vorher = len(self.zeilen(session))

        def lauf(name):
            with LOGFILE.action(name):
                for nummer in range(50):
                    session.write('%s %d' % (name, nummer))

        namen = ('fetch', 'probe', 'build', 'publish')
        faeden = [threading.Thread(target=lauf, args=(n,)) for n in namen]
        for faden in faeden:
            faden.start()
        for faden in faeden:
            faden.join()

        neue = self.zeilen(session)[vorher:]
        self.assertEqual(len(neue), 4 * 50)
        for zeile in neue:
            with self.subTest(zeile=zeile):
                found = RECORD.match(zeile)
                self.assertIsNotNone(found)
                # Kennung und Inhalt gehoeren zusammen - sonst hat sich
                # eine Zeile in eine andere hineingeschrieben.
                self.assertTrue(found.group('msg').startswith(found.group('msgid')))


class BlockTest(unittest.TestCase):
    """
    Zusammengehoerende Zeilen werden EIN Satz.

    Die Grammatik laesst das zu (MSG-ANY = *OCTET), und fuer eine Datei
    gibt es ohnehin keine genormte Abgrenzung. Wer sie einliest, erkennt
    einen neuen Satz an ^<[0-9]{1,3}>1 - genau das wird hier geprueft.
    """

    ANFANG = re.compile(r'^<\d{1,3}>1 ')

    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.addCleanup(LOGFILE.close)
        LOGFILE.close()
        self.session = LOGFILE.open_session(directory=self.ordner.name)
        self.vorher = len(self.zeilen())

    def zeilen(self):
        with open(self.session.path, encoding='utf-8') as handle:
            return [z for z in handle.read().split('\n') if z]

    def neu(self):
        return self.zeilen()[self.vorher:]

    def test_aus_vielen_zeilen_wird_ein_satz(self):
        with LOGFILE.action('serverstatus'), LOGFILE.block():
            LOGFILE.write('26 Produkt(e) auf dem Depot gefunden.')
            for name in ('7zip', 'filezilla', 'putty'):
                LOGFILE.write('  intern_%-20s 1.0-1' % name)

        neu = self.neu()
        self.assertEqual(len(neu), 4)
        self.assertRegex(neu[0], RECORD)
        self.assertEqual(RECORD.match(neu[0]).group('msgid'), 'serverstatus')
        for folge in neu[1:]:
            self.assertFalse(self.ANFANG.match(folge))
            self.assertTrue(folge.startswith('  intern_'))

    def test_einrueckung_der_folgezeilen_bleibt(self):
        with LOGFILE.block():
            LOGFILE.write('Kopf')
            LOGFILE.write('  eingerueckt')
        self.assertEqual(self.neu()[1], '  eingerueckt')

    def test_der_schwerste_grad_gilt_fuer_den_block(self):
        # Ein Block, in dem ein FEHLER steht, IST ein Fehler.
        with LOGFILE.block():
            LOGFILE.write('26 Produkt(e) gefunden.')
            LOGFILE.write('  FEHLER: Zugriff verweigert')
        self.assertEqual(RECORD.match(self.neu()[0]).group('pri'), '131')

    def test_folgezeile_kann_keinen_satz_vortaeuschen(self):
        # Sonst zerrisse eine Zeile aus einer Unterprozessausgabe die
        # Zuordnung beim Einlesen.
        with LOGFILE.block():
            LOGFILE.write('Kopf')
            LOGFILE.write('<134>1 2026-01-01T00:00:00.000+02:00 x y 1 - - getarnt')
        folge = self.neu()[1]
        self.assertFalse(self.ANFANG.match(folge))
        self.assertTrue(folge.startswith(' <134>1'))

    def test_geschachtelt_bleibt_es_ein_satz(self):
        # Erst der aeusserste Block schreibt - ein innerer darin darf
        # ihn nicht vorzeitig aufloesen.
        with LOGFILE.block():
            LOGFILE.write('aussen')
            with LOGFILE.block():
                LOGFILE.write('innen')
            LOGFILE.write('wieder aussen')

        neu = self.neu()
        self.assertEqual(len(neu), 3)
        self.assertEqual(RECORD.match(neu[0]).group('msg'), 'aussen')
        self.assertEqual(neu[1:], ['innen', 'wieder aussen'])

    def test_leerer_block_schreibt_nichts(self):
        with LOGFILE.block():
            pass
        self.assertEqual(self.neu(), [])

    def test_nach_dem_block_wieder_einzeln(self):
        with LOGFILE.block():
            LOGFILE.write('im Block')
        LOGFILE.write('danach')
        neu = self.neu()
        self.assertRegex(neu[-1], RECORD)
        self.assertEqual(RECORD.match(neu[-1]).group('msg'), 'danach')

    def test_ein_block_je_faden(self):
        # Zwei Faeden sammeln gleichzeitig; nichts darf sich vermischen.
        def lauf(name):
            with LOGFILE.block():
                for nummer in range(20):
                    LOGFILE.write('%s %d' % (name, nummer))

        faeden = [threading.Thread(target=lauf, args=(n,))
                  for n in ('toolsync', 'serverstatus')]
        for faden in faeden:
            faden.start()
        for faden in faeden:
            faden.join()

        neu = self.neu()
        koepfe = [z for z in neu if self.ANFANG.match(z)]
        self.assertEqual(len(koepfe), 2)
        for kopf in koepfe:
            name = RECORD.match(kopf).group('msg').split(' ')[0]
            beginn = neu.index(kopf)
            for folge in neu[beginn + 1:beginn + 20]:
                self.assertTrue(folge.startswith(name))


class StepActionTest(unittest.TestCase):
    """
    Der Schrittname landet als Kennung im Satz.

    Gesetzt wird er in Runner._execute, nicht an den rund 60 Stellen, die
    dort eine Zeile schreiben - deshalb ist genau das hier zu pruefen.
    """

    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.addCleanup(LOGFILE.close)
        LOGFILE.close()
        self.session = LOGFILE.open_session(directory=self.ordner.name)

    def kennungen(self):
        with open(self.session.path, encoding='utf-8') as handle:
            return [(RECORD.match(z).group('msgid'), RECORD.match(z).group('msg'))
                    for z in handle.read().split('\n') if z]

    def test_jeder_schritt_traegt_seinen_namen(self):
        runner = RUNNER.Runner(log=LOGFILE.write)
        for step in ('fetch', 'probe', 'edit'):
            setattr(runner, 'step_' + step,
                    lambda _product, name=step: runner.log('in ' + name))

        runner._execute('a', ['fetch', 'probe', 'edit'])

        gesehen = [(msgid, msg) for msgid, msg in self.kennungen()
                   if msg and msg.startswith('in ')]
        self.assertEqual(gesehen, [('fetch', 'in fetch'), ('probe', 'in probe'),
                                   ('edit', 'in edit')])

    def test_danach_gilt_wieder_das_nilvalue(self):
        runner = RUNNER.Runner(log=LOGFILE.write)
        runner.step_probe = lambda _product: None
        runner._execute('a', ['probe'])

        LOGFILE.write('danach')
        self.assertEqual(self.kennungen()[-1], ('-', 'danach'))


class CleanUpTest(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.addCleanup(LOGFILE.close)
        LOGFILE.close()

    def dateien(self):
        return sorted(os.listdir(self.ordner.name))

    def test_nur_die_juengsten_bleiben(self):
        for tag in range(1, 11):
            name = 'panel-2026-09-%02d_120000.log' % tag
            with open(os.path.join(self.ordner.name, name), 'w',
                      encoding='utf-8') as handle:
                handle.write('alt\n')

        session = LOGFILE.open_session(directory=self.ordner.name, keep=5)

        blieb = [n for n in self.dateien() if n.endswith('.log')]
        self.assertEqual(len(blieb), 5)
        self.assertIn(os.path.basename(session.path), blieb)
        self.assertNotIn('panel-2026-09-01_120000.log', blieb)
        self.assertIn('panel-2026-09-10_120000.log', blieb)

    def test_fremde_dateien_bleiben_unangetastet(self):
        for name in ('notizen.txt', 'panel-log.txt', 'cli-2020-01-01_000000.log'):
            with open(os.path.join(self.ordner.name, name), 'w',
                      encoding='utf-8') as handle:
                handle.write('x\n')

        LOGFILE.open_session(directory=self.ordner.name, keep=1)

        # keep=1 laesst nur die neue panel-Datei stehen; alles, was nicht
        # auf das eigene Muster passt, ist nicht einmal Kandidat.
        self.assertIn('notizen.txt', self.dateien())
        self.assertIn('panel-log.txt', self.dateien())
        self.assertIn('cli-2020-01-01_000000.log', self.dateien())


if __name__ == '__main__':
    unittest.main()
