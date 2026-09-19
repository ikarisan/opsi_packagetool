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


ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
MODULE_PATH = os.path.join(ROOT, 'bin', 'win', 'inno.py')
SPEC = importlib.util.spec_from_file_location('inno', MODULE_PATH)
INNO = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INNO)


def u16(text):
    raw = text.encode('utf-16-le')
    return struct.pack('<I', len(raw)) + raw


def blob(raw):
    return struct.pack('<I', len(raw)) + raw


def version(major, minor, build=0):
    """TSetupVersionData: WinVersion, NTVersion, NTServicePack."""
    return struct.pack('<IIH', 0, (major << 24) | (minor << 16) | build, 0)


WIN7 = version(6, 1, 7600)
NONE_CHOSEN = b'\0' * 10


def setup_file(installer_types=(), components=(), tasks=(), tag='6.1.0) (u',
                code=b'IFPS', header_fixed=103, corrupt_crc=False):
    """
    installer_types: (name, beschreibung, custom)
    components:      (name, beschreibung, typen, ebene, fixed, min, unter)
    tasks:           (name, beschreibung, gruppe, komponenten, unchecked, min, unter)
    """
    texts = [''] * 30
    texts[0], texts[1], texts[2] = 'Beispiel', 'Beispiel 1.0', '{{ABC}'
    texts[9], texts[16] = '1.0', 'BeispielMutex'
    header = b''.join(u16(t) for t in texts)
    header += blob(b'') + blob(b'') + blob(b'') + blob(code)
    counts = [1, 3, 0, len(installer_types), len(components), len(tasks)] + [0] * 10
    header += struct.pack('<16i', *counts)
    header += b'\0' * header_fixed

    # eine Sprache
    header += u16('english') + u16('English') + u16('Tahoma') + u16('Arial')
    header += u16('Verdana') + u16('Arial')
    header += blob(b'Inno Setup Messages') + blob(b'') + blob(b'') + blob(b'')
    header += b'\0' * 21
    # Meldungen
    for name, value, language in (('Comp_Main', 'Main program', -1),
                                ('Task_Icon', 'Create a &desktop icon', 0),
                                ('Group_Icons', 'Additional icons:', 0)):
        header += u16(name) + u16(value) + struct.pack('<i', language)

    for name, description, custom in installer_types:
        header += u16(name) + u16(description) + u16('') + u16('')
        header += WIN7 + NONE_CHOSEN + bytes([1 if custom else 0, 0]) + b'\0' * 8
    for name, description, installer_type_items, level, fixed, min_v, below_v in components:
        header += u16(name) + u16(description) + u16(installer_type_items) + u16('') + u16('')
        header += (b'\0' * 8 + struct.pack('<i', level) + b'\x01' + min_v + below_v
                 + bytes([1 if fixed else 0]) + b'\0' * 8)
    for name, description, group, dep_frame, unchecked, min_v, below_v in tasks:
        header += (u16(name) + u16(description) + u16(group) + u16(dep_frame)
                 + u16('') + u16(''))
        header += (struct.pack('<i', 0) + b'\x01' + min_v + below_v
                 + bytes([2 if unchecked else 0]))
    header += b'\0' * 64                     # Rest: Verzeichnisse, Dateien ...

    packer = lzma.LZMACompressor(lzma.FORMAT_RAW, filters=[
        {'id': lzma.FILTER_LZMA1, 'lc': 3, 'lp': 0, 'pb': 2, 'dict_size': 1 << 16}])
    packed = packer.compress(header) + packer.flush()
    raw = bytes([3 + 9 * (0 + 5 * 2)]) + struct.pack('<I', 1 << 16) + packed

    chunks = b''
    for position in range(0, len(raw), 4096):
        part = raw[position:position + 4096]
        crc = zlib.crc32(part) ^ (1 if corrupt_crc else 0)
        chunks += struct.pack('<I', crc) + part

    loader = b'MZ' + b'\0' * 510
    offset0 = len(loader) + 44 + 100
    table = INNO.MAGIC + struct.pack('<7I', 1, 0, 0, 0, 0, offset0, 0) + b'\0' * 4
    block = struct.pack('<IB', len(chunks), 1)
    data = (loader + table + b'\0' * 100
             + ('Inno Setup Setup Data (' + tag + ')').encode('latin1').ljust(64, b'\0')
             + struct.pack('<I', zlib.crc32(block)) + block + chunks)
    return io.BytesIO(data)


EXAMPLE = dict(
    installer_types=(('full', 'Full installation', False), ('custom', 'Custom', True)),
    components=(('main', '{cm:Comp_Main}', 'full,custom', 0, True, WIN7, NONE_CHOSEN),
                 ('help', 'Help files', 'full', 0, False, WIN7, NONE_CHOSEN),
                 ('help\\de', 'German help', 'full,custom', 1, False, WIN7, NONE_CHOSEN)),
    tasks=(('desktopicon', '{cm:Task_Icon}', '{cm:Group_Icons}', '', False, WIN7, NONE_CHOSEN),
              ('quicklaunch', 'Quick Launch', '{cm:Group_Icons}', 'help', True,
               WIN7, version(6, 0))),
)


class ReadTest(unittest.TestCase):
    def setUp(self):
        self.data = INNO.read(setup_file(**EXAMPLE))

    def test_kopfdaten(self):
        self.assertEqual(self.data['inno_version'], '6.1.0')
        self.assertEqual(self.data['app_id'], '{ABC}')
        self.assertEqual(self.data['uninstall_display_name'], 'Beispiel 1.0')
        self.assertEqual(self.data['app_mutex'], 'BeispielMutex')
        self.assertTrue(self.data['has_code'])

    def test_komponenten(self):
        names = [k['name'] for k in self.data['features']]
        self.assertEqual(names, ['main', 'help', 'help\\de'])
        main, _help, de = self.data['features']
        self.assertTrue(main['fixed'])
        self.assertEqual(main['title'], 'Main program', 'ueber {cm:} aufgeloest')
        self.assertEqual(main['types'], ['full', 'custom'])
        self.assertEqual(de['depth'], 1)
        self.assertTrue(de['applies_win11'])

    def test_aufgaben(self):
        icon, quick = self.data['tasks']
        self.assertEqual(icon['title'], 'Create a desktop icon', '& entfernt')
        self.assertEqual(icon['group'], 'Additional icons')
        self.assertFalse(icon['unchecked'])
        self.assertTrue(quick['unchecked'])
        self.assertEqual(quick['components'], 'help')
        self.assertFalse(quick['applies_win11'], 'OnlyBelowVersion 6.0')

    def test_typen_mit_ihren_komponenten(self):
        full, custom = self.data['setup_types']
        self.assertEqual(full['components'], ['main', 'help', 'help\\de'])
        self.assertFalse(full['custom'])
        self.assertTrue(custom['custom'])
        self.assertEqual(custom['components'], ['main', 'help\\de'])

    def test_fester_headerteil_anderer_laenge(self):
        """6.4 hat einen laengeren festen Teil als 6.1 - er wird bestimmt, nicht geraten."""
        data = INNO.read(setup_file(header_fixed=113, **EXAMPLE))
        self.assertEqual(len(data['features']), 3)


class UnreadableTest(unittest.TestCase):
    def test_kein_inno(self):
        with self.assertRaises(INNO.InnoError):
            INNO.read(io.BytesIO(b'MZ' + b'\0' * 1000))

    def test_alte_version(self):
        with self.assertRaises(INNO.InnoError) as error:
            INNO.read(setup_file(tag='5.5.9) (u', **EXAMPLE))
        self.assertIn('nicht unterstuetzt', str(error.exception))

    def test_ansi_setup(self):
        with self.assertRaises(INNO.InnoError):
            INNO.read(setup_file(tag='6.1.0', **EXAMPLE))

    def test_pruefsumme(self):
        with self.assertRaises(INNO.InnoError) as error:
            INNO.read(setup_file(corrupt_crc=True, **EXAMPLE))
        self.assertIn('Pruefsumme', str(error.exception))

    def test_abgeschnitten(self):
        full = setup_file(**EXAMPLE).getvalue()
        with self.assertRaises(INNO.InnoError):
            INNO.read(io.BytesIO(full[:len(full) - 50]))

    def test_unbekannter_typ_in_komponente(self):
        broken = dict(EXAMPLE)
        broken['components'] = (('main', 'x', 'gibtsnicht', 0, False, WIN7, NONE_CHOSEN),)
        with self.assertRaises(INNO.InnoError):
            INNO.read(setup_file(**broken))


class AppliesBelowWindows11Test(unittest.TestCase):
    def test_regeln(self):
        self.assertTrue(INNO._applies((6, 1, 7600), (0, 0, 0)))
        self.assertFalse(INNO._applies((0, 0, 0), (0, 0, 0)), 'MinVersion 0 = nie')
        self.assertFalse(INNO._applies((6, 1, 0), (6, 0, 0)))
        self.assertFalse(INNO._applies((10, 0, 26200), (0, 0, 0)))


def _real_installer(product):
    try:
        with open(os.path.join(ROOT, 'products', product, 'probe.json'),
                  encoding='utf-8') as handle:
            name = json.load(handle)['installer']
    except (OSError, KeyError, ValueError):
        return None
    path = os.path.join(ROOT, 'products', product, 'files', name)
    return path if os.path.isfile(path) else None


USB = _real_installer('usb-network-gate-11')
VSCODE = _real_installer('visualstudio-code')


class RealInstallerTest(unittest.TestCase):
    """Abgeglichen mit der install_script.iss, die innounp aus dem Setup holt."""

    @unittest.skipUnless(USB, 'Installer von USB Network Gate liegt nicht vor')
    def test_usb_network_gate(self):
        data = INNO.read_file(USB)
        self.assertEqual([k['name'] for k in data['features']],
                         ['core', 'servergui', 'clientgui', 'isolation'])
        self.assertEqual(data['features'][1]['types'], ['full', 'custom'])
        self.assertEqual([a['name'] for a in data['tasks']],
                         ['desktopicon', 'quicklaunchicon'])
        self.assertEqual(data['tasks'][1]['components'], 'servergui')
        self.assertFalse(data['tasks'][1]['applies_win11'])

    @unittest.skipUnless(VSCODE, 'Installer von Visual Studio Code liegt nicht vor')
    def test_vscode_6_4(self):
        data = INNO.read_file(VSCODE)
        self.assertTrue(data['inno_version'].startswith('6.4'))
        self.assertIn('addtopath', [a['name'] for a in data['tasks']])
        self.assertTrue(data['tasks'][0]['unchecked'], 'desktopicon: Flags unchecked')


if __name__ == '__main__':
    unittest.main()
