"""
Tests fuer das Buendeln der SSH-Verbindungen in bin/win/transport.py:
je Phase eine Verbindung statt einer je Produkt und Schritt.

Ein echter Server ist dafuer nicht noetig - geprueft wird, was ueber die
Leitung gehen soll: die Archive fuer das Hochladen, der rsync-Aufruf und
das Auspacken beim Abholen.
"""

import importlib.util
import contextlib
import gzip
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', 'transport.py')
SPEC = importlib.util.spec_from_file_location('transport_bundle', PATH)
TRANSPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSPORT)
RECEIVER_PATH = os.path.join(os.path.dirname(PATH), '..', 'build', 'archive_sync.py')
RECEIVER_SPEC = importlib.util.spec_from_file_location('archive_sync', RECEIVER_PATH)
RECEIVER = importlib.util.module_from_spec(RECEIVER_SPEC)
RECEIVER_SPEC.loader.exec_module(RECEIVER)


def _write(root, rel_path, content='x'):
    path = os.path.join(root, *rel_path.split('/'))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(content)


class StagingLastTest(unittest.TestCase):
    """
    Der Merkzettel reist im Archiv mit, als LETZTER Eintrag: tar packt der
    Reihe nach aus, bei einem Abbruch fehlt er also. Frueher schrieb eine
    eigene Verbindung ihn hinterher.
    """

    MANIFEST = {'bin/build/generate.py': 'abc123'}

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.root = os.path.join(self._folder.name, 'repo')
        for rel_path in ('bin/build/generate.py', 'bin/win/config.toml',
                        'common/CLIENT_DATA/setup.opsiscript', 'framework.toml',
                        'products/a/product.toml', 'products/a/files/setup.msi',
                        'products/b/product.toml', 'products/b/files/setup.msi',
                        'build/a/alt.opsi', 'dist/a.opsi',
                        'logs/panel-2026-09-19_214700.log'):
            _write(self.root, rel_path)
        self.archive = os.path.join(self._folder.name, 'archiv.tar.gz')

    def tearDown(self):
        self._folder.cleanup()

    def names_and_staging(self):
        with tarfile.open(self.archive) as tar:
            names = tar.getnames()
            staging = json.loads(tar.extractfile(TRANSPORT.TOOL_STAMP).read())
        return names, staging

    def test_repository(self):
        TRANSPORT.pack_repository(self.archive, ['a'], self.MANIFEST, root=self.root)
        names, staging = self.names_and_staging()

        self.assertEqual(names[-1], TRANSPORT.TOOL_STAMP)
        self.assertEqual(staging, self.MANIFEST)
        self.assertIn('products/a/files/setup.msi', names)
        self.assertNotIn('products/b/files/setup.msi', names)
        self.assertNotIn('products/b/product.toml', names)
        for excluded in ('bin/win/config.toml', 'build/a/alt.opsi', 'dist/a.opsi',
                         'logs/panel-2026-09-19_214700.log'):
            self.assertNotIn(excluded, names)

    def test_werkzeuge(self):
        TRANSPORT.pack_tools(self.archive, self.MANIFEST, root=self.root)
        names, staging = self.names_and_staging()

        self.assertEqual(names[-1], TRANSPORT.TOOL_STAMP)
        self.assertEqual(staging, self.MANIFEST)
        self.assertIn('bin/build/generate.py', names)
        self.assertFalse([n for n in names if n.startswith('products')])
        self.assertNotIn('bin/win/config.toml', names)

    def test_neue_konfiguration_bleibt_lokal(self):
        _write(self.root, 'conf/config.toml', 'secret')
        _write(self.root, 'conf/framework.toml', 'framework')
        _write(self.root, 'conf/framework.local.toml', 'local')
        manifest = TRANSPORT.tool_manifest(self.root)
        self.assertIn('conf/framework.toml', manifest)
        self.assertIn('conf/framework.local.toml', manifest)
        self.assertNotIn('conf/config.toml', manifest)
        for pack in (lambda: TRANSPORT.pack_tools(self.archive, manifest, root=self.root),
                     lambda: TRANSPORT.pack_repository(self.archive, ['a'], manifest, root=self.root)):
            pack()
            names, _ = self.names_and_staging()
            self.assertIn('conf/framework.toml', names)
            self.assertNotIn('conf/config.toml', names)
        self.assertIn('/conf/config.toml', TRANSPORT.rsync_command(
            '/source', '/stage', 'user@host', '/target', 'ssh'))

    def test_empfaenger_weist_neue_zugangsdaten_zurueck(self):
        with self.assertRaises(RECEIVER.SyncError):
            RECEIVER.safe_path('conf/config.toml')


class RsyncCommandTest(unittest.TestCase):
    def command(self):
        return TRANSPORT.rsync_command('/mnt/e/repo', '/tmp/merkzettel', 'u@h',
                                      '/srv/repo', 'ssh -o BatchMode=yes')

    def test_merkzettel_als_zweite_quelle(self):
        self.assertEqual(self.command()[-3:],
                         ['/mnt/e/repo/', '/tmp/merkzettel/', 'u@h:/srv/repo/'])

    def test_erst_am_ende_an_ihren_platz(self):
        """Sonst kaeme der Merkzettel vor den Werkzeugen an, die er beschreibt."""
        self.assertIn('--delay-updates', self.command())

    def test_keine_ausnahme_mehr_fuer_den_merkzettel(self):
        self.assertNotIn('/' + TRANSPORT.TOOL_STAMP, self.command())

    def test_archive_receiver_bootstraps_without_deployed_server_code(self):
        server = TRANSPORT.Server.__new__(TRANSPORT.Server)
        server.remote = "/srv/repo with ' quotes"
        server.ssh_base = lambda: ["ssh", "user@host"]
        command = server._unpack_from_stdin()
        self.assertEqual(shlex.split(command[-1]),
                         ["python3", "-B", "-c", TRANSPORT.ARCHIVE_BOOTSTRAP, server.remote])


class ArchiveSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.base = Path(self.folder.name)
        self.source, self.target = self.base / "source", self.base / "server repo"
        self.archive = self.base / "upload.tar.gz"
        for name, text in (
                ("bin/build/generate.py", "new generator"),
                ("common/setup.opsiscript", "new script"),
                ("framework.toml", 'version = "new"'),
                ("products/a/product.toml", '[source]\ninstaller = "files/new.msu"\n'),
                ("products/a/files/new.msu", "new a"),
                ("products/b/product.toml", "new b metadata"),
                ("products/b/files/new.msu", "new b"),
                ("docs/readme.txt", "new doc")):
            self.write(self.source, name, text)
        for name, text in (
                ("bin/build/generate.py", "old generator"),
                ("bin/obsolete.py", "old owned tool"),
                ("products/a/product.toml", "old a metadata"),
                ("products/a/files/old.msu", "old a"),
                ("products/b/product.toml", "old b metadata"),
                ("products/b/files/old.msu", "old b"),
                ("build/a/package.opsi", "old build"),
                ("dist/package.opsi", "old dist"),
                ("logs/session.log", "old log"),
                ("bin/win/config.toml", "synthetic server secret")):
            self.write(self.target, name, text)
        self.write(self.target, TRANSPORT.TOOL_STAMP,
                   json.dumps(TRANSPORT.tool_manifest(str(self.target))))
        self.write(self.target, "bin/custom.py", "unknown tool")

    def write(self, root, name, text):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def snapshot(self, root=None):
        root = root or self.target
        return {p.relative_to(root).as_posix(): p.read_bytes()
                for p in root.rglob("*") if p.is_file()}

    def pack(self, products=("a",), tools=False, manifest=None):
        manifest = manifest if manifest is not None else TRANSPORT.tool_manifest(str(self.source))
        if tools:
            TRANSPORT.pack_tools(str(self.archive), manifest, root=str(self.source))
        else:
            TRANSPORT.pack_repository(str(self.archive), products, manifest, root=str(self.source))

    def receive(self):
        with gzip.open(self.archive, "rb") as stream, \
                tarfile.open(fileobj=stream, mode="r|") as archive, \
                contextlib.redirect_stdout(io.StringIO()):
            first = archive.next()
            self.assertEqual(first.name, TRANSPORT.ARCHIVE_RECEIVER)
            archive.extractfile(first).read()
            return RECEIVER.receive(archive, str(self.target))

    def test_selected_source_is_complete_and_unselected_source_is_unchanged(self):
        before = self.snapshot()
        self.pack()
        result = self.receive()
        after = self.snapshot()
        self.assertEqual(result["products"], ["a"])
        self.assertEqual(after["products/a/files/new.msu"], b"new a")
        self.assertEqual(after["docs/readme.txt"], b"new doc")
        self.assertNotIn("products/a/files/old.msu", after)
        self.assertEqual({p: data for p, data in after.items() if p.startswith("products/b/")},
                         {p: data for p, data in before.items() if p.startswith("products/b/")})
        for name in ("build/a/package.opsi", "dist/package.opsi", "logs/session.log",
                     "bin/win/config.toml", "bin/custom.py"):
            self.assertEqual(after[name], before[name])
        self.assertNotIn("bin/obsolete.py", after)
        self.assertEqual(json.loads(after[TRANSPORT.TOOL_STAMP]),
                         TRANSPORT.tool_manifest(str(self.source)))

    def test_full_sync_preserves_and_reports_server_only_products(self):
        self.write(self.target, "products/server-only/product.toml", "owned elsewhere")
        self.pack(products=None)
        result = self.receive()
        self.assertEqual(result["products"], ["a", "b"])
        self.assertEqual(result["preserved_products"], ["server-only"])
        self.assertEqual((self.target / "products/server-only/product.toml").read_text(),
                         "owned elsewhere")
        self.assertTrue(any("server-only" in warning for warning in result["warnings"]))
        self.assertFalse((self.target / "products/b/files/old.msu").exists())

    def test_tools_sync_brings_and_removes_the_local_framework_file(self):
        # framework.local.toml ist nicht versioniert, gehoert aber zu den
        # Werkzeugen: gebaut wird auf dem Server, und dort zaehlt das Praefix.
        self.write(self.source, "framework.local.toml", '[products]\nprefix = "firma_"\n')
        self.pack(tools=True)
        self.receive()
        self.assertEqual((self.target / "framework.local.toml").read_text(encoding="utf-8"),
                         '[products]\nprefix = "firma_"\n')
        stamp = json.loads((self.target / TRANSPORT.TOOL_STAMP).read_text(encoding="utf-8"))
        self.assertIn("framework.local.toml", stamp)
        # Lokal entfernt: beim naechsten Abgleich faellt sie auf dem Server
        # ebenfalls weg, sonst baute er weiter mit dem alten Praefix.
        (self.source / "framework.local.toml").unlink()
        self.pack(tools=True)
        self.receive()
        self.assertFalse((self.target / "framework.local.toml").exists())

    def test_repository_sync_brings_the_local_framework_file(self):
        self.write(self.source, "framework.local.toml", '[products]\nprefix = "firma_"\n')
        self.pack()
        self.receive()
        self.assertTrue((self.target / "framework.local.toml").is_file())

    def test_tools_sync_migrates_previously_managed_framework(self):
        self.write(self.target, "framework.toml", 'version = "old"')
        self.write(self.target, "framework.local.toml", '[products]\nprefix = "old_"\n')
        self.write(self.target, TRANSPORT.TOOL_STAMP,
                   json.dumps(TRANSPORT.tool_manifest(str(self.target))))
        (self.source / "framework.toml").unlink()
        self.write(self.source, "conf/framework.toml", 'version = "new"')
        self.write(self.source, "conf/framework.local.toml", '[products]\nprefix = "new_"\n')
        self.write(self.source, "conf/config.toml", "private")
        self.pack(tools=True)
        self.receive()
        self.assertFalse((self.target / "framework.toml").exists())
        self.assertFalse((self.target / "framework.local.toml").exists())
        self.assertEqual((self.target / "conf/framework.toml").read_text(), 'version = "new"')
        self.assertTrue((self.target / "conf/framework.local.toml").is_file())
        self.assertFalse((self.target / "conf/config.toml").exists())

    def test_tools_sync_removes_owned_tools_but_leaves_all_products(self):
        before = self.snapshot()
        self.pack(tools=True)
        result = self.receive()
        after = self.snapshot()
        self.assertEqual({p: data for p, data in before.items() if p.startswith("products/")},
                         {p: data for p, data in after.items() if p.startswith("products/")})
        self.assertEqual(result["removed_tools"], ["bin/obsolete.py"])
        self.assertEqual(after["bin/custom.py"], b"unknown tool")

    def test_modified_dropped_tool_is_preserved_and_reported(self):
        self.write(self.target, "bin/obsolete.py", "server modification")
        self.pack(tools=True)
        result = self.receive()
        self.assertEqual((self.target / "bin/obsolete.py").read_text(), "server modification")
        self.assertTrue(any("bin/obsolete.py" in warning for warning in result["warnings"]))

    def test_tool_changed_after_preflight_is_not_deleted(self):
        self.pack()
        before = self.snapshot()
        replace = os.replace

        def change_before_backup(source, target):
            if Path(source) == self.target / "bin/obsolete.py" and "previous" in Path(target).parts:
                Path(source).write_text("concurrent edit", encoding="utf-8")
            return replace(source, target)

        with patch.object(RECEIVER.os, "replace", side_effect=change_before_backup):
            with self.assertRaisesRegex(RECEIVER.SyncError, "veraendert"):
                self.receive()
        before["bin/obsolete.py"] = b"concurrent edit"
        self.assertEqual(self.snapshot(), before)

    def test_missing_previous_manifest_does_not_authorize_deletion(self):
        (self.target / TRANSPORT.TOOL_STAMP).unlink()
        self.pack(tools=True)
        result = self.receive()
        self.assertTrue((self.target / "bin/obsolete.py").exists())
        self.assertEqual(result["removed_tools"], [])
        self.assertTrue(result["warnings"])

    def test_invalid_previous_manifest_blocks_before_any_change(self):
        for data in ({"../outside": "0" * 64}, {"bin/obsolete.py": "invalid"}, []):
            with self.subTest(data=data):
                self.write(self.target, TRANSPORT.TOOL_STAMP, json.dumps(data))
                before = self.snapshot()
                self.pack()
                with self.assertRaises(RECEIVER.SyncError):
                    self.receive()
                self.assertEqual(self.snapshot(), before)

    def test_incomplete_or_wrong_new_manifest_keeps_previous_source(self):
        before = self.snapshot()
        self.pack(manifest={"bin/build/generate.py": "0" * 64})
        with self.assertRaises(RECEIVER.SyncError):
            self.receive()
        self.assertEqual(self.snapshot(), before)

    def rewrite_with(self, member, content=b"x"):
        with tarfile.open(self.archive, "r:gz") as archive:
            entries = [(info, archive.extractfile(info).read() if info.isfile() else None)
                       for info in archive.getmembers()]
        with tarfile.open(self.archive, "w:gz") as archive:
            for info, data in entries:
                archive.addfile(info, io.BytesIO(data) if data is not None else None)
            if member.isfile():
                member.size = len(content)
            archive.addfile(member, io.BytesIO(content) if member.isfile() else None)

    def test_unsafe_or_unselected_entries_do_not_mutate_existing_source(self):
        for name in ("../outside", "bin/win/config.toml", "products/b/product.toml",
                     "products/a/files/new.msu", "build/a/package.opsi"):
            with self.subTest(name=name):
                before = self.snapshot()
                self.pack()
                self.rewrite_with(tarfile.TarInfo(name))
                with self.assertRaises(RECEIVER.SyncError):
                    self.receive()
                self.assertEqual(self.snapshot(), before)
        self.pack()
        link = tarfile.TarInfo("bin/link")
        link.type, link.linkname = tarfile.SYMTYPE, "../outside"
        self.rewrite_with(link)
        before = self.snapshot()
        with self.assertRaises(RECEIVER.SyncError):
            self.receive()
        self.assertEqual(self.snapshot(), before)

    def test_commit_failure_restores_all_files_and_manifest(self):
        self.pack()
        before = self.snapshot()
        replace = os.replace

        def fail(source, target):
            if "stage" in Path(source).parts and Path(target) == self.target / "bin/build/generate.py":
                raise PermissionError("synthetic commit failure")
            return replace(source, target)

        with patch.object(RECEIVER.os, "replace", side_effect=fail):
            with self.assertRaises(PermissionError):
                self.receive()
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(list(self.target.glob(".ofw-sync-*")))

    def test_staging_write_failure_keeps_old_state_and_allows_retry(self):
        self.pack()
        before = self.snapshot()
        with patch.object(RECEIVER.shutil, "copyfileobj", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.receive()
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(list(self.target.glob(".ofw-sync-*")))
        self.receive()
        self.assertTrue((self.target / "products/a/files/new.msu").is_file())

    def test_file_directory_conflict_is_rejected_before_commit(self):
        path = self.target / "bin/build/generate.py"
        path.unlink()
        path.mkdir()
        self.write(self.target, "bin/build/generate.py/foreign.txt", "keep")
        before = self.snapshot()
        self.pack()
        with self.assertRaisesRegex(RECEIVER.SyncError, "Datei-/Verzeichniswechsel"):
            self.receive()
        self.assertEqual(self.snapshot(), before)

    def test_failed_recovery_retains_the_only_previous_copy(self):
        self.pack()
        replace = os.replace

        def fail(source, target):
            source, target = Path(source), Path(target)
            if ("stage" in source.parts and target == self.target / "bin/build/generate.py"
                    or "previous" in source.parts and target == self.target / "products/a"):
                raise PermissionError("synthetic commit/recovery failure")
            return replace(source, target)

        with patch.object(RECEIVER.os, "replace", side_effect=fail):
            with self.assertRaisesRegex(RECEIVER.SyncError, "Sicherung behalten"):
                self.receive()
        backups = list(self.target.glob(".ofw-sync-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "previous/products/a/files/old.msu").read_text(), "old a")

    def test_existing_lock_is_not_removed_by_losing_call(self):
        lock = self.target / ".ofw-sync-lock"
        lock.mkdir()
        self.pack()
        before = self.snapshot()
        with self.assertRaisesRegex(RECEIVER.SyncError, "gesperrt"):
            self.receive()
        self.assertTrue(lock.is_dir())
        self.assertEqual(self.snapshot(), before)

    def test_real_bootstrap_checks_gzip_trailer_before_commit(self):
        self.pack()
        before = self.snapshot()
        result = subprocess.run(
            [sys.executable, "-B", "-c", TRANSPORT.ARCHIVE_BOOTSTRAP, str(self.target)],
            input=self.archive.read_bytes()[:-8], capture_output=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"EOFError", result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(list(self.target.glob(".ofw-sync-*")))

    def test_existing_repository_needs_no_write_access_to_its_parent(self):
        self.pack()
        self.base.chmod(0o555)
        try:
            self.receive()
        finally:
            self.base.chmod(0o755)
        self.assertTrue((self.target / "products/a/files/new.msu").exists())

    def test_real_bootstrap_can_initialize_a_new_repository(self):
        self.pack()
        target = self.base / "new repository"
        result = subprocess.run(
            [sys.executable, "-B", "-c", TRANSPORT.ARCHIVE_BOOTSTRAP, str(target)],
            input=self.archive.read_bytes(), capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertTrue((target / "products/a/files/new.msu").is_file())
        self.assertFalse((target / "products/b").exists())


class PackagesUnpackTest(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.target = self._folder.name

    def tearDown(self):
        self._folder.cleanup()

    @staticmethod
    def stream(files):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w') as tar:
            for name, content in files:
                data = content.encode('utf-8')
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        buffer.seek(0)
        return buffer

    def test_legt_pakete_flach_ab_und_ordnet_sie_zu(self):
        fetched = TRANSPORT.unpack_packages(self.stream([
            ('build/a/intern_a_1.0-1.opsi', 'opsi'),
            ('build/a/intern_a_1.0-1.opsi.md5', 'md5'),
            ('build/b/intern_b_2.0-3.opsi', 'opsi'),
        ]), self.target)

        self.assertEqual(fetched, {'a': ['intern_a_1.0-1.opsi', 'intern_a_1.0-1.opsi.md5'],
                                  'b': ['intern_b_2.0-3.opsi']})
        self.assertTrue(os.path.isfile(os.path.join(self.target, 'intern_b_2.0-3.opsi')))

    def test_uebergeht_fremde_und_gefaehrliche_namen(self):
        fetched = TRANSPORT.unpack_packages(self.stream([
            ('build/a/../../boese.opsi', 'x'),
            ('build/../x.opsi', 'x'),
            ('etc/passwd', 'x'),
            ('build/a/notizen.txt', 'x'),
        ]), self.target)

        self.assertEqual(fetched, {})
        self.assertEqual(os.listdir(self.target), [])

    def test_leerer_strom_heisst_nichts_zu_holen(self):
        self.assertEqual(TRANSPORT.unpack_packages(io.BytesIO(b''), self.target), {})
        self.assertEqual(TRANSPORT.unpack_packages(self.stream([]), self.target), {})


if __name__ == '__main__':
    unittest.main()
