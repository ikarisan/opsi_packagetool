"""
Der Installer steckt in einem ZIP-Archiv: archive.py, und was fetch.py
und newproduct.py daraus machen.

    python -m unittest tests.test_archive
"""

import importlib.util
import io
import os
import shutil
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(ROOT, 'bin', 'win', filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ARCHIVE = _load('archive', 'archive.py')


def make_zip(path, members):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as handle:
        for name, content in members.items():
            handle.writestr(name, content)
    return path


class ChooseTest(unittest.TestCase):
    """Welche Datei aus dem Archiv der Installer ist - ohne zu raten."""

    def test_die_einzige_mit_der_endung(self):
        names = ["readme.txt", "sub/paint.net.5.1.12.winmsi.x64.msi"]
        self.assertEqual(ARCHIVE.choose(names, (".msi",)),
                         "sub/paint.net.5.1.12.winmsi.x64.msi")

    def test_endung_ohne_ruecksicht_auf_grossschreibung(self):
        self.assertEqual(ARCHIVE.choose(["Setup.MSI"], (".msi",)), "Setup.MSI")

    def test_mehrere_nennt_alle_und_urlunpack(self):
        with self.assertRaises(ARCHIVE.ArchiveError) as caught:
            ARCHIVE.choose(["a-x64.msi", "a-arm64.msi"], (".msi",))
        text = str(caught.exception)
        self.assertIn("a-x64.msi", text)
        self.assertIn("a-arm64.msi", text)
        self.assertIn("urlUnpack", text)

    def test_ausdruck_waehlt(self):
        self.assertEqual(
            ARCHIVE.choose(["a-x64.msi", "a-arm64.msi"], (".msi",), r"x64\.msi$"),
            "a-x64.msi")

    def test_ausdruck_gilt_vor_der_endung(self):
        # Mit urlUnpack zaehlt nur der Ausdruck - auch fuer eine Datei, die
        # nicht die Endung des Ziels traegt.
        self.assertEqual(ARCHIVE.choose(["a.msi", "tool.exe"], (".msi",), "TOOL"),
                         "tool.exe")

    def test_keine_passende_zeigt_den_inhalt(self):
        with self.assertRaises(ARCHIVE.ArchiveError) as caught:
            ARCHIVE.choose(["readme.txt", "setup.exe"], (".msi",))
        self.assertIn("setup.exe", str(caught.exception))

    def test_kaputter_ausdruck(self):
        with self.assertRaises(ARCHIVE.ArchiveError) as caught:
            ARCHIVE.choose(["a.msi"], (".msi",), "([")
        self.assertIn("kein gueltiger Ausdruck", str(caught.exception))

    def test_gescheiterte_auswertung_heisst_nicht_ungueltiger_ausdruck(self):
        # Startet der Arbeiter nicht oder laeuft er in die Zeitgrenze, ist
        # der Ausdruck deswegen nicht falsch - die Meldung darf den
        # Benutzer nicht auf die falsche Spur setzen.
        def broken(*_a, **_k):
            raise ARCHIVE.regexworker.RegexError("konnte nicht gestartet werden")
        old = ARCHIVE.regexworker.select
        ARCHIVE.regexworker.select = broken
        try:
            with self.assertRaises(ARCHIVE.ArchiveError) as caught:
                ARCHIVE.choose(["a.msi"], (".msi",), "a")
        finally:
            ARCHIVE.regexworker.select = old
        self.assertIn("konnte nicht gestartet werden", str(caught.exception))
        self.assertNotIn("kein gueltiger Ausdruck", str(caught.exception))

    def test_ohne_endung_gilt_jeder_installer(self):
        # newproduct.py kennt die Endung noch nicht.
        self.assertEqual(ARCHIVE.choose(["liesmich.txt", "setup.exe"]), "setup.exe")
        with self.assertRaises(ARCHIVE.ArchiveError):
            ARCHIVE.choose(["setup.exe", "paket.msi"])


class ZipFileTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_blankes_zip_ja_entpacker_nein(self):
        plain = make_zip(os.path.join(self.tmp, "a.zip"), {"a.msi": b"msi"})
        self.assertTrue(ARCHIVE.is_plain_zip(plain))
        # Eine EXE mit angehaengtem Archiv (WinZip Self-Extractor) ist fuer
        # zipfile ein Archiv - sie kann aber ein richtiger Installer sein.
        sfx = os.path.join(self.tmp, "sfx.exe")
        with open(sfx, "wb") as handle, open(plain, "rb") as source:
            handle.write(b"MZ" + b"\0" * 200 + source.read())
        self.assertTrue(zipfile.is_zipfile(sfx))
        self.assertFalse(ARCHIVE.is_plain_zip(sfx))
        self.assertFalse(ARCHIVE.is_plain_zip(os.path.join(self.tmp, "fehlt")))

    def test_auspacken_schreibt_genau_ans_ziel(self):
        # Der Pfad im Archiv spielt keine Rolle - auch kein boeswilliger.
        packed = make_zip(os.path.join(self.tmp, "a.zip"),
                          {"../../raus.msi": b"inhalt", "ordner/": b""})
        self.assertEqual(ARCHIVE.member_names(packed), ["../../raus.msi"])
        dest = os.path.join(self.tmp, "ziel", "x.msi")
        os.makedirs(os.path.dirname(dest))
        ARCHIVE.extract(packed, "../../raus.msi", dest)
        with open(dest, "rb") as handle:
            self.assertEqual(handle.read(), b"inhalt")
        self.assertEqual(os.listdir(os.path.dirname(dest)), ["x.msi"])
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.tmp), "raus.msi")))

    def test_groessengrenze(self):
        # Ein Archiv, das sich zu mehr entfaltet als erlaubt: abbrechen,
        # nichts liegen lassen, das Ziel nicht anfassen.
        packed = make_zip(os.path.join(self.tmp, "a.zip"), {"gross.msi": b"0" * 5000})
        dest = os.path.join(self.tmp, "x.msi")
        with open(dest, "wb") as handle:
            handle.write(b"alt")
        old = ARCHIVE.MAX_MEMBER_BYTES
        ARCHIVE.MAX_MEMBER_BYTES = 1000
        try:
            with self.assertRaises(ARCHIVE.ArchiveError) as caught:
                ARCHIVE.extract(packed, "gross.msi", dest)
        finally:
            ARCHIVE.MAX_MEMBER_BYTES = old
        self.assertIn("kein Installer", str(caught.exception))
        with open(dest, "rb") as handle:
            self.assertEqual(handle.read(), b"alt")
        self.assertFalse(os.path.exists(dest + ".part"))

    def test_kaputtes_archiv(self):
        broken = os.path.join(self.tmp, "b.zip")
        with open(broken, "wb") as handle:
            handle.write(b"PK\x03\x04 kein archiv")
        with self.assertRaises(ARCHIVE.ArchiveError):
            ARCHIVE.member_names(broken)

    def test_kaputtes_deflate_laesst_keine_part_datei(self):
        packed = make_zip(os.path.join(self.tmp, "broken.zip"), {"a.msi": b"installer"})
        with open(packed, "r+b") as handle:
            handle.seek(30 + len("a.msi"))
            handle.write(b"\x07")
        dest = os.path.join(self.tmp, "old.msi")
        with open(dest, "wb") as handle:
            handle.write(b"old")
        with self.assertRaises(ARCHIVE.ArchiveError):
            ARCHIVE.extract(packed, "a.msi", dest)
        with open(dest, "rb") as handle:
            self.assertEqual(handle.read(), b"old")
        self.assertFalse(os.path.exists(dest + ".part"))


class FetchArchiveTest(unittest.TestCase):
    """"Von URL laden", wenn hinter der Adresse ein ZIP-Archiv liegt."""

    def setUp(self):
        self.fetch = _load('fetch', 'fetch.py')
        self.tmp = tempfile.mkdtemp()
        self.old_root = self.fetch.ROOT
        self.fetch.ROOT = self.tmp
        self.files = os.path.join(self.tmp, "products", "paint", "files")
        os.makedirs(self.files)
        self.old = (self.fetch.ofwhttp.download, self.fetch.probe.remember_vendor_filename)
        self.members = {"paint.net.5.1.12.winmsi.x64.msi": b"die msi"}
        self.payload = None
        self.remembered = []

        def download(url, dest, **_k):
            if self.payload is not None:
                with open(dest, "wb") as handle:
                    handle.write(self.payload)
            else:
                make_zip(dest, self.members)
            return dest, os.path.basename(url)
        self.fetch.ofwhttp.download = download
        self.fetch.probe.remember_vendor_filename = lambda *a: self.remembered.append(a)
        self.log = []

    def tearDown(self):
        self.fetch.ofwhttp.download, self.fetch.probe.remember_vendor_filename = self.old
        self.fetch.ROOT = self.old_root
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_toml(self, extra="", installer="files/paint-x64.msi"):
        with io.open(os.path.join(self.tmp, "products", "paint", "product.toml"),
                     "w", encoding="utf-8", newline="\n") as handle:
            handle.write('[source]\ninstaller = "' + installer + '"\n'
                         'url = "https://example.org/dl/paint.net.5.1.12.winmsi.x64.zip"\n'
                         + extra)

    def content(self, name="paint-x64.msi"):
        with open(os.path.join(self.files, name), "rb") as handle:
            return handle.read()

    def test_die_msi_wird_ausgepackt(self):
        self.write_toml()
        self.fetch.fetch_product("paint", log=self.log.append)
        self.assertEqual(self.content(), b"die msi")
        self.assertEqual(os.listdir(self.files), ["paint-x64.msi"])
        self.assertIn("ZIP-Archiv", " ".join(self.log))
        # Gemerkt wird der Name der Datei im Archiv - darin steht die Version.
        self.assertEqual(self.remembered[0][1], "paint.net.5.1.12.winmsi.x64.msi")
        self.assertEqual(self.remembered[0][2], len(b"die msi"))

    def test_mehrere_kandidaten_lassen_die_alte_datei_stehen(self):
        self.write_toml()
        with open(os.path.join(self.files, "paint-x64.msi"), "wb") as handle:
            handle.write(b"alt")
        self.members = {"a.x64.msi": b"x64", "a.arm64.msi": b"arm"}
        with self.assertRaises(self.fetch.FetchError) as caught:
            self.fetch.fetch_product("paint", log=self.log.append)
        self.assertIn("urlUnpack", str(caught.exception))
        self.assertEqual(self.content(), b"alt")
        self.assertEqual(os.listdir(self.files), ["paint-x64.msi"])

    def test_urlunpack_waehlt(self):
        self.write_toml("urlUnpack = 'x64\\.msi$'\n")
        self.members = {"a.x64.msi": b"x64", "a.arm64.msi": b"arm"}
        self.fetch.fetch_product("paint", log=self.log.append)
        self.assertEqual(self.content(), b"x64")

    def test_leeres_zip_laesst_die_alte_datei_stehen(self):
        self.write_toml()
        self.members = {}
        with open(os.path.join(self.files, "paint-x64.msi"), "wb") as handle:
            handle.write(b"old")
        with self.assertRaises(self.fetch.FetchError):
            self.fetch.fetch_product("paint", log=self.log.append)
        self.assertEqual(self.content(), b"old")
        self.assertEqual(os.listdir(self.files), ["paint-x64.msi"])

    def test_urlunpack_ohne_archiv_ist_ein_fehler(self):
        self.write_toml("urlUnpack = 'x64'\n")
        self.payload = b"\xd0\xcf\x11\xe0 eine msi"
        with self.assertRaises(self.fetch.FetchError) as caught:
            self.fetch.fetch_product("paint", log=self.log.append)
        self.assertIn("kein ZIP-Archiv", str(caught.exception))
        self.assertEqual(os.listdir(self.files), [])

    def test_gewoehnlicher_installer_bleibt_wie_er_ist(self):
        self.write_toml()
        self.payload = b"\xd0\xcf\x11\xe0 eine msi"
        self.fetch.fetch_product("paint", log=self.log.append)
        self.assertEqual(self.content(), self.payload)
        self.assertEqual(os.listdir(self.files), ["paint-x64.msi"])
        self.assertEqual(self.remembered[0][1], "paint.net.5.1.12.winmsi.x64.zip")

    def test_ein_ziel_das_ein_archiv_sein_soll_bleibt_eines(self):
        self.write_toml(installer="files/daten.zip")
        self.fetch.fetch_product("paint", log=self.log.append)
        self.assertTrue(zipfile.is_zipfile(os.path.join(self.files, "daten.zip")))
        self.assertNotIn("ZIP-Archiv", " ".join(self.log))


class NewProductArchiveTest(unittest.TestCase):
    """"Neues Paket", wenn Adresse oder Datei ein ZIP-Archiv ist."""

    def setUp(self):
        self.new = _load('newproduct', 'newproduct.py')
        self.tmp = tempfile.mkdtemp()
        probe = self.new.probe_mod
        self.old = (self.new.ROOT, probe.ROOT, probe.probe_product,
                    probe.remember_vendor_filename, self.new.ofwhttp.download)
        self.new.ROOT = probe.ROOT = self.tmp
        self.remembered = []
        probe.remember_vendor_filename = lambda *a: self.remembered.append(a)
        # Die Analyse braucht eine echte MSI - hier zaehlt nur, welche Datei
        # ihr vorgelegt wird.
        probe.probe_product = lambda product_id: (
            {"version": "5.1.12", "detected_type": "msi", "product_name": "paint.net"}, "")
        self.packed = make_zip(os.path.join(self.tmp, "paint.net.5.1.12.winmsi.x64.zip"),
                               {"paint.net.5.1.12.winmsi.x64.msi": b"die msi"})

    def tearDown(self):
        probe = self.new.probe_mod
        (self.new.ROOT, probe.ROOT, probe.probe_product,
         probe.remember_vendor_filename, self.new.ofwhttp.download) = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def source(self, path):
        import tomllib
        with open(path, "rb") as handle:
            return tomllib.load(handle)["source"]

    def test_archiv_als_datei(self):
        path = self.new.create("paint", "file", self.packed, log=lambda _l: None)
        files = os.path.join(self.tmp, "products", "paint", "files")
        self.assertEqual(os.listdir(files), ["paint-x64.msi"])
        self.assertEqual(self.source(path)["installer"], "files/paint-x64.msi")
        self.assertEqual(self.remembered[0][1], "paint.net.5.1.12.winmsi.x64.msi")
        # Das Archiv des Benutzers bleibt, wo es ist.
        self.assertTrue(os.path.isfile(self.packed))

    def test_archiv_per_adresse(self):
        def download(url, dest, **_k):
            shutil.copyfile(self.packed, dest)
            return dest, os.path.basename(url)
        self.new.ofwhttp.download = download
        url = "https://example.org/v5.1.12/paint.net.5.1.12.winmsi.x64.zip"
        path = self.new.create("paint", "url", url, cfg={}, log=lambda _l: None)
        product = os.path.dirname(path)
        self.assertEqual(sorted(os.listdir(product)), ["files", "product.toml"])
        self.assertEqual(os.listdir(os.path.join(product, "files")), ["paint-x64.msi"])
        self.assertEqual(self.source(path)["url"], url)
        with io.open(path, encoding="utf-8") as handle:
            self.assertIn("ZIP-Archiv", handle.read())

    def test_mehrere_installer_legen_nichts_an(self):
        packed = make_zip(os.path.join(self.tmp, "viele.zip"),
                          {"setup.exe": b"a", "paket.msi": b"b"})
        with self.assertRaises(self.new.NewProductError) as caught:
            self.new.create("paint", "file", packed, log=lambda _l: None)
        self.assertIn("paket.msi", str(caught.exception))
        self.assertIn("von Hand auspacken", str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "products", "paint")))


if __name__ == '__main__':
    unittest.main()
