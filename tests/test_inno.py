"""
Tests fuer bin/win/inno.py - das Auslesen von Komponenten, Aufgaben und
Setup-Typen aus einem Inno-Setup.

Die Testdateien entstehen hier im Speicher: eine Offsettabelle, ein
LZMA-komprimierter Header im Aufbau von Inno 6.1. Damit liegt keine
Binaerdatei im Repository, und jeder Sonderfall laesst sich gezielt
herstellen. Liegen echte Installer unter products/, werden sie
zusaetzlich gelesen.
"""

import importlib.util
import io
import json
import lzma
import os
import struct
import unittest
import zlib


WURZEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
MODULE_PATH = os.path.join(WURZEL, 'bin', 'win', 'inno.py')
SPEC = importlib.util.spec_from_file_location('inno', MODULE_PATH)
INNO = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INNO)


def u16(text):
    roh = text.encode('utf-16-le')
    return struct.pack('<I', len(roh)) + roh


def blob(roh):
    return struct.pack('<I', len(roh)) + roh


def version(major, minor, build=0):
    """TSetupVersionData: WinVersion, NTVersion, NTServicePack."""
    return struct.pack('<IIH', 0, (major << 24) | (minor << 16) | build, 0)


WIN7 = version(6, 1, 7600)
KEINE = b'\0' * 10


def setup_datei(typen=(), komponenten=(), aufgaben=(), kennung='6.1.0) (u',
                code=b'IFPS', header_fest=103, verfaelsche_crc=False):
    """
    typen:        (name, beschreibung, custom)
    komponenten:  (name, beschreibung, typen, ebene, fixed, min, unter)
    aufgaben:     (name, beschreibung, gruppe, komponenten, unchecked, min, unter)
    """
    texte = [''] * 30
    texte[0], texte[1], texte[2] = 'Beispiel', 'Beispiel 1.0', '{{ABC}'
    texte[9], texte[16] = '1.0', 'BeispielMutex'
    kopf = b''.join(u16(t) for t in texte)
    kopf += blob(b'') + blob(b'') + blob(b'') + blob(code)
    anzahlen = [1, 3, 0, len(typen), len(komponenten), len(aufgaben)] + [0] * 10
    kopf += struct.pack('<16i', *anzahlen)
    kopf += b'\0' * header_fest

    # eine Sprache
    kopf += u16('english') + u16('English') + u16('Tahoma') + u16('Arial')
    kopf += u16('Verdana') + u16('Arial')
    kopf += blob(b'Inno Setup Messages') + blob(b'') + blob(b'') + blob(b'')
    kopf += b'\0' * 21
    # Meldungen
    for name, wert, sprache in (('Comp_Main', 'Main program', -1),
                                ('Task_Icon', 'Create a &desktop icon', 0),
                                ('Group_Icons', 'Additional icons:', 0)):
        kopf += u16(name) + u16(wert) + struct.pack('<i', sprache)

    for name, beschreibung, custom in typen:
        kopf += u16(name) + u16(beschreibung) + u16('') + u16('')
        kopf += WIN7 + KEINE + bytes([1 if custom else 0, 0]) + b'\0' * 8
    for name, beschreibung, typ_liste, ebene, fest, min_v, unter_v in komponenten:
        kopf += u16(name) + u16(beschreibung) + u16(typ_liste) + u16('') + u16('')
        kopf += (b'\0' * 8 + struct.pack('<i', ebene) + b'\x01' + min_v + unter_v
                 + bytes([1 if fest else 0]) + b'\0' * 8)
    for name, beschreibung, gruppe, abh, unchecked, min_v, unter_v in aufgaben:
        kopf += (u16(name) + u16(beschreibung) + u16(gruppe) + u16(abh)
                 + u16('') + u16(''))
        kopf += (struct.pack('<i', 0) + b'\x01' + min_v + unter_v
                 + bytes([2 if unchecked else 0]))
    kopf += b'\0' * 64                     # Rest: Verzeichnisse, Dateien ...

    packer = lzma.LZMACompressor(lzma.FORMAT_RAW, filters=[
        {'id': lzma.FILTER_LZMA1, 'lc': 3, 'lp': 0, 'pb': 2, 'dict_size': 1 << 16}])
    gepackt = packer.compress(kopf) + packer.flush()
    roh = bytes([3 + 9 * (0 + 5 * 2)]) + struct.pack('<I', 1 << 16) + gepackt

    stuecke = b''
    for stelle in range(0, len(roh), 4096):
        teil = roh[stelle:stelle + 4096]
        crc = zlib.crc32(teil) ^ (1 if verfaelsche_crc else 0)
        stuecke += struct.pack('<I', crc) + teil

    lader = b'MZ' + b'\0' * 510
    offset0 = len(lader) + 44 + 100
    tabelle = INNO.MAGIC + struct.pack('<7I', 1, 0, 0, 0, 0, offset0, 0) + b'\0' * 4
    block = struct.pack('<IB', len(stuecke), 1)
    daten = (lader + tabelle + b'\0' * 100
             + ('Inno Setup Setup Data (' + kennung + ')').encode('latin1').ljust(64, b'\0')
             + struct.pack('<I', zlib.crc32(block)) + block + stuecke)
    return io.BytesIO(daten)


BEISPIEL = dict(
    typen=(('full', 'Full installation', False), ('custom', 'Custom', True)),
    komponenten=(('main', '{cm:Comp_Main}', 'full,custom', 0, True, WIN7, KEINE),
                 ('help', 'Help files', 'full', 0, False, WIN7, KEINE),
                 ('help\\de', 'German help', 'full,custom', 1, False, WIN7, KEINE)),
    aufgaben=(('desktopicon', '{cm:Task_Icon}', '{cm:Group_Icons}', '', False, WIN7, KEINE),
              ('quicklaunch', 'Quick Launch', '{cm:Group_Icons}', 'help', True,
               WIN7, version(6, 0))),
)


class LesenTest(unittest.TestCase):
    def setUp(self):
        self.daten = INNO.lies(setup_datei(**BEISPIEL))

    def test_kopfdaten(self):
        self.assertEqual(self.daten['inno_version'], '6.1.0')
        self.assertEqual(self.daten['app_id'], '{ABC}')
        self.assertEqual(self.daten['uninstall_display_name'], 'Beispiel 1.0')
        self.assertEqual(self.daten['app_mutex'], 'BeispielMutex')
        self.assertTrue(self.daten['has_code'])

    def test_komponenten(self):
        namen = [k['name'] for k in self.daten['features']]
        self.assertEqual(namen, ['main', 'help', 'help\\de'])
        main, _help, de = self.daten['features']
        self.assertTrue(main['fixed'])
        self.assertEqual(main['title'], 'Main program', 'ueber {cm:} aufgeloest')
        self.assertEqual(main['types'], ['full', 'custom'])
        self.assertEqual(de['depth'], 1)
        self.assertTrue(de['applies_win11'])

    def test_aufgaben(self):
        icon, quick = self.daten['tasks']
        self.assertEqual(icon['title'], 'Create a desktop icon', '& entfernt')
        self.assertEqual(icon['group'], 'Additional icons')
        self.assertFalse(icon['unchecked'])
        self.assertTrue(quick['unchecked'])
        self.assertEqual(quick['components'], 'help')
        self.assertFalse(quick['applies_win11'], 'OnlyBelowVersion 6.0')

    def test_typen_mit_ihren_komponenten(self):
        full, custom = self.daten['setup_types']
        self.assertEqual(full['components'], ['main', 'help', 'help\\de'])
        self.assertFalse(full['custom'])
        self.assertTrue(custom['custom'])
        self.assertEqual(custom['components'], ['main', 'help\\de'])

    def test_fester_headerteil_anderer_laenge(self):
        """6.4 hat einen laengeren festen Teil als 6.1 - er wird bestimmt, nicht geraten."""
        daten = INNO.lies(setup_datei(header_fest=113, **BEISPIEL))
        self.assertEqual(len(daten['features']), 3)


class UnlesbarTest(unittest.TestCase):
    def test_kein_inno(self):
        with self.assertRaises(INNO.InnoFehler):
            INNO.lies(io.BytesIO(b'MZ' + b'\0' * 1000))

    def test_alte_version(self):
        with self.assertRaises(INNO.InnoFehler) as fehler:
            INNO.lies(setup_datei(kennung='5.5.9) (u', **BEISPIEL))
        self.assertIn('nicht unterstuetzt', str(fehler.exception))

    def test_ansi_setup(self):
        with self.assertRaises(INNO.InnoFehler):
            INNO.lies(setup_datei(kennung='6.1.0', **BEISPIEL))

    def test_pruefsumme(self):
        with self.assertRaises(INNO.InnoFehler) as fehler:
            INNO.lies(setup_datei(verfaelsche_crc=True, **BEISPIEL))
        self.assertIn('Pruefsumme', str(fehler.exception))

    def test_abgeschnitten(self):
        voll = setup_datei(**BEISPIEL).getvalue()
        with self.assertRaises(INNO.InnoFehler):
            INNO.lies(io.BytesIO(voll[:len(voll) - 50]))

    def test_unbekannter_typ_in_komponente(self):
        kaputt = dict(BEISPIEL)
        kaputt['komponenten'] = (('main', 'x', 'gibtsnicht', 0, False, WIN7, KEINE),)
        with self.assertRaises(INNO.InnoFehler):
            INNO.lies(setup_datei(**kaputt))


class GreiftUnterWindows11Test(unittest.TestCase):
    def test_regeln(self):
        self.assertTrue(INNO._greift((6, 1, 7600), (0, 0, 0)))
        self.assertFalse(INNO._greift((0, 0, 0), (0, 0, 0)), 'MinVersion 0 = nie')
        self.assertFalse(INNO._greift((6, 1, 0), (6, 0, 0)))
        self.assertFalse(INNO._greift((10, 0, 26200), (0, 0, 0)))


def _echter_installer(produkt):
    try:
        with open(os.path.join(WURZEL, 'products', produkt, 'probe.json'),
                  encoding='utf-8') as handle:
            name = json.load(handle)['installer']
    except (OSError, KeyError, ValueError):
        return None
    pfad = os.path.join(WURZEL, 'products', produkt, 'files', name)
    return pfad if os.path.isfile(pfad) else None


USB = _echter_installer('usb-network-gate-11')
VSCODE = _echter_installer('visualstudio-code')


class EchteInstallerTest(unittest.TestCase):
    """Abgeglichen mit der install_script.iss, die innounp aus dem Setup holt."""

    @unittest.skipUnless(USB, 'Installer von USB Network Gate liegt nicht vor')
    def test_usb_network_gate(self):
        daten = INNO.lies_datei(USB)
        self.assertEqual([k['name'] for k in daten['features']],
                         ['core', 'servergui', 'clientgui', 'isolation'])
        self.assertEqual(daten['features'][1]['types'], ['full', 'custom'])
        self.assertEqual([a['name'] for a in daten['tasks']],
                         ['desktopicon', 'quicklaunchicon'])
        self.assertEqual(daten['tasks'][1]['components'], 'servergui')
        self.assertFalse(daten['tasks'][1]['applies_win11'])

    @unittest.skipUnless(VSCODE, 'Installer von Visual Studio Code liegt nicht vor')
    def test_vscode_6_4(self):
        daten = INNO.lies_datei(VSCODE)
        self.assertTrue(daten['inno_version'].startswith('6.4'))
        self.assertIn('addtopath', [a['name'] for a in daten['tasks']])
        self.assertTrue(daten['tasks'][0]['unchecked'], 'desktopicon: Flags unchecked')


if __name__ == '__main__':
    unittest.main()
