import importlib.util
import os
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from test_msuimport import MSU


class ImportSafetyTest(unittest.TestCase):
    def load_newproduct(self):
        path = os.path.join(os.path.dirname(MSU.__file__), "newproduct.py")
        spec = importlib.util.spec_from_file_location("newproduct_safety", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_newproduct_strings_roundtrip_controls(self):
        mod = self.load_newproduct()
        value = "Name\nmit\bSteuerzeichen\x7f"
        self.assertEqual(tomllib.loads("value = " + mod.t(value))["value"], value)

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = self.folder.name
        self.product = os.path.join(self.root, "products", "demo")
        os.makedirs(os.path.join(self.product, "files"))
        self.old = os.path.join(self.product, "files", "update.msu")
        self.source = os.path.join(self.root, "update.msu")
        for path, data in ((self.old, b"old"), (self.source, b"new")):
            with open(path, "wb") as handle:
                handle.write(data)
        self.toml = os.path.join(self.product, "product.toml")
        with open(self.toml, "w", encoding="utf-8") as handle:
            handle.write('[source]\ninstaller = "files/update.msu"\nversion = "1"\n')
        self.entries = [{"source": self.source, "name": "update.msu", "target": True}]
        self.values = {"version": "2", "build": "26200.10", "kb": "", "name": "Demo"}
        root_patch = patch.object(MSU, "ROOT", self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)

    def test_same_size_source_is_really_replaced(self):
        MSU.apply("demo", self.entries, self.values, log=lambda text: None)
        with open(self.old, "rb") as handle:
            self.assertEqual(handle.read(), b"new")

    def test_copy_failure_keeps_old_files_and_metadata(self):
        self.entries[0]["name"] = "replacement.msu"
        with patch.object(MSU, "copy", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                MSU.apply("demo", self.entries, self.values, log=lambda text: None)
        with open(self.old, "rb") as handle:
            self.assertEqual(handle.read(), b"old")
        with open(self.toml, encoding="utf-8") as handle:
            self.assertEqual(tomllib.loads(handle.read())["source"]["version"], "1")

    def test_metadata_failure_does_not_modify_hardlinked_previous_installer(self):
        with patch.object(MSU, "refresh_toml", side_effect=MSU.MsuError("metadata")):
            with self.assertRaises(MSU.MsuError):
                MSU.apply("demo", self.entries, self.values, log=lambda text: None)
        with open(self.old, "rb") as handle:
            self.assertEqual(handle.read(), b"old")

    def test_failed_commit_restores_previous_product(self):
        replace = os.replace

        def fail_commit(source, target):
            if os.path.basename(source) == "new" and target == self.product:
                raise PermissionError("commit")
            return replace(source, target)

        with patch.object(MSU.os, "replace", side_effect=fail_commit):
            with self.assertRaises(PermissionError):
                MSU.apply("demo", self.entries, self.values, log=lambda text: None)
        with open(self.old, "rb") as handle:
            self.assertEqual(handle.read(), b"old")

    def test_failed_recovery_retains_backup_and_reports_location(self):
        replace = os.replace

        def fail_commit_and_recovery(source, target):
            if target == self.product:
                raise PermissionError("commit or recovery")
            return replace(source, target)

        with patch.object(MSU.os, "replace", side_effect=fail_commit_and_recovery):
            with self.assertRaisesRegex(MSU.MsuError, "bleibt erhalten unter"):
                MSU.apply("demo", self.entries, self.values, log=lambda text: None)
        parent = os.path.dirname(self.product)
        backups = [os.path.join(parent, name) for name in os.listdir(parent) if name.endswith(".previous")]
        self.assertEqual(len(backups), 1)
        with open(os.path.join(backups[0], "files", "update.msu"), "rb") as handle:
            self.assertEqual(handle.read(), b"old")

    def test_refresh_does_not_edit_embedded_example_and_switches_detection(self):
        text = '[product]\nadvice = \'\'\'\n[source]\ninstaller = "example"\nversion = "example"\n\'\'\'\n[source]\ninstaller = "files/update.msu"\nversion = "1"\n[detect]\ntargetBuild = "26200.1"\n'
        with open(self.toml, "w", encoding="utf-8") as handle:
            handle.write(text)
        MSU.refresh_toml(self.toml, {"file": "update.msu", "version": "2",
                                   "build": "", "kb": "KB5123456"}, lambda text: None)
        with open(self.toml, encoding="utf-8") as handle:
            data = tomllib.loads(handle.read())
        self.assertEqual(data["product"]["advice"], tomllib.loads(text)["product"]["advice"])
        self.assertEqual(data["source"]["version"], "2")
        self.assertEqual(data["detect"], {"kb": "KB5123456"})

    def test_newproduct_never_cleans_foreign_directory(self):
        mod = self.load_newproduct()
        with patch.object(mod, "ROOT", self.root), patch.object(mod.os.path, "exists", return_value=False), \
                patch.object(mod.os, "makedirs", side_effect=FileExistsError("other owner")), \
                patch.object(mod.shutil, "rmtree") as remove:
            with self.assertRaises(FileExistsError):
                mod.create("demo", "file", self.source + ".exe", log=lambda text: None)
        remove.assert_not_called()
