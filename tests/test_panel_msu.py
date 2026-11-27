import ast
import gc
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import tomllib
import types
import unittest
from unittest.mock import Mock, patch

from test_downloadurl import _load
from test_msuimport import MSU


OLD = "windows11.0-kb5129195-x64.msu"
NEW = "windows11.0-kb5127648-x64.msu"
CHECKPOINT = "windows11.0-kb5121003-x64.msu"
OLD_INFO = {
    "kb": "KB5129195", "version": "2026.09.14", "build": "26200.9457",
    "name": "September", "description": "September KB5129195",
}
NEW_INFO = {
    "kb": "KB5127648", "version": "2026.10.13", "build": "26200.9711",
    "name": "October", "description": "October KB5127648",
}
PACKAGE_NAME = "Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1"


class Variable:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class MsuFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.product = self.root / "products" / "demo"
        files = self.product / "files"
        files.mkdir(parents=True)
        (files / OLD).write_bytes(b"September")
        (self.product / "product.toml").write_text(
            '[product]\nid = "demo"\nname = "Demo"\ndescription = ""\n'
            '[source]\ntype = "msu"\ninstaller = "files/' + OLD + '"\n'
            'version = "2026.09.14"\n[detect]\ntargetBuild = "26200.9457"\n',
            encoding="utf-8",
        )
        (self.product / "version.json").write_text(json.dumps({
            "kb": "KB5121003", "releaseDate": "2026-09-14",
            "targetBuild": OLD_INFO["build"], "description": OLD_INFO["description"],
            "files": [{"name": OLD, "target": True}],
        }), encoding="utf-8")
        self.new = self.download(NEW, NEW_INFO)
        self.enterContext(patch.object(MSU, "ROOT", str(self.root)))

    def download(self, name, info):
        folder = self.root / "downloads" / name
        folder.mkdir(parents=True)
        path = folder / name
        path.write_bytes(name.encode("ascii"))
        data = {
            "kb": info.get("kb", ""), "releaseDate": info.get("version", "").replace(".", "-"),
            "targetBuild": info.get("build", ""), "name": info.get("name", ""),
            "description": info.get("description", ""),
            "files": [{"name": name, "sha256": MSU.sha256(str(path)),
                       "size": path.stat().st_size}],
        }
        (folder / "version.json").write_text(json.dumps(data), encoding="utf-8")
        return str(path)


class TargetMetadataTest(MsuFixture):
    def test_check_rejects_kb_from_another_file(self):
        values = dict(NEW_INFO, product_id="demo", kb=OLD_INFO["kb"])
        self.assertTrue(MSU.check(values, [self.new], NEW))

    def test_writer_rejects_inconsistent_kb_before_writing(self):
        before = (self.product / "version.json").read_bytes()
        with self.assertRaises(MSU.MsuError):
            MSU.write_version_json(str(self.product),
                                   dict(NEW_INFO, kb=OLD_INFO["kb"]),
                                   [{"name": NEW, "target": True}])
        self.assertEqual((self.product / "version.json").read_bytes(), before)

    def test_checkpoint_does_not_inherit_global_target_metadata(self):
        data = {
            "kb": NEW_INFO["kb"], "releaseDate": "2026-10-13",
            "targetBuild": NEW_INFO["build"],
            "files": [{"name": NEW, "target": True},
                      {"name": OLD, "target": False}],
        }
        (self.product / "version.json").write_text(json.dumps(data), encoding="utf-8")
        info = MSU.read_version_json(str(self.product), OLD)
        self.assertFalse(info.get("build"))
        self.assertFalse(info.get("version"))
        self.assertNotEqual(info.get("kb"), NEW_INFO["kb"])

    def test_unknown_file_does_not_inherit_json_metadata(self):
        self.assertEqual(MSU.read_version_json(str(self.product), NEW), {})

    def test_check_validates_all_known_target_fields(self):
        for field in ("kb", "build", "version", "description"):
            with self.subTest(field=field):
                values = dict(NEW_INFO, product_id="demo")
                values[field] = OLD_INFO[field]
                self.assertTrue(MSU.check(
                    values, [self.new], NEW, target_info=NEW_INFO))

    def test_backend_rejects_mixed_metadata_before_changes(self):
        before = (self.product / "version.json").read_bytes()
        entries = [{"source": self.new, "name": NEW, "target": True,
                    "info": NEW_INFO}]
        with self.assertRaises(MSU.MsuError):
            MSU.apply("demo", entries, dict(NEW_INFO, description="September"))
        self.assertEqual((self.product / "version.json").read_bytes(), before)
        self.assertTrue((self.product / "files" / OLD).exists())
        self.assertFalse((self.product / "files" / NEW).exists())

    def test_backend_derives_missing_kb_for_kb_only_detection(self):
        entries = [{"source": self.new, "name": NEW, "target": True}]
        values = dict(NEW_INFO, build="", kb="")
        MSU.apply("demo", entries, values, log=lambda text: None)
        with (self.product / "product.toml").open("rb") as handle:
            data = tomllib.load(handle)
        stored = json.loads((self.product / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(data["detect"], {"kb": NEW_INFO["kb"]})
        self.assertEqual(stored["kb"], NEW_INFO["kb"])
        self.assertEqual(values, dict(NEW_INFO, build="", kb=""))

    def test_package_identity_is_saved_and_used_for_detection(self):
        package_name = (
            "Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1")
        info = dict(NEW_INFO, build="", package_name=package_name)
        entries = [{"source": self.new, "name": NEW, "target": True,
                    "info": info}]
        values = dict(info, product_id="demo", build="", kb="")

        MSU.apply("demo", entries, values, log=lambda text: None)

        with (self.product / "product.toml").open("rb") as handle:
            config = tomllib.load(handle)
        stored = json.loads((self.product / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(config["detect"], {
            "mode": "package", "packageName": package_name})
        self.assertEqual(stored["packageName"], package_name)
        self.assertEqual(stored["files"][0]["metadata"]["packageName"], package_name)

    def test_package_identity_can_replace_missing_kb(self):
        package_name = (
            "Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1")
        values = dict(NEW_INFO, product_id="demo", build="", kb="",
                      package_name=package_name)

        self.assertEqual(MSU.check(values, [self.new], NEW,
                                   target_info=values), [])

    def test_conflicting_package_identity_blocks_apply(self):
        package_name = (
            "Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1")
        wrong_name = package_name.replace("10.0.9363.1", "10.0.9000.1")
        before = (self.product / "version.json").read_bytes()
        with self.assertRaisesRegex(MSU.MsuError, "Paketidentitaet"):
            MSU.apply(
                "demo",
                [{"source": self.new, "name": NEW, "target": True,
                                    "info": dict(NEW_INFO, build="", package_name=package_name)}],
                dict(NEW_INFO, product_id="demo", build="", kb="",
                     package_name=wrong_name),
                log=lambda text: None)
        self.assertEqual((self.product / "version.json").read_bytes(), before)

    def test_suggestion_never_borrows_values_from_checkpoint(self):
        plain = self.root / "target-kb5000000.msu"
        plain.write_bytes(b"unknown")
        info = MSU.suggestion([str(plain), self.new], {})
        self.assertEqual(info["kb"], "KB5000000")
        for field in ("build", "version", "description"):
            self.assertEqual(info[field], "")

    def test_readme_checkpoint_only_receives_its_own_identity(self):
        folder = self.root / "combined"
        folder.mkdir()
        (folder / "readme.md").write_text(
            "# Update (KB5127648) (26200.9711)\n"
            "| Erscheinungsdatum | 2026-10-13 |\n"
            "| Datei | Groesse | SHA256 | Signatur |\n"
            "| " + NEW + " | 3 | ABC | Valid |\n"
            "| " + OLD + " | 2 | DEF | Valid |\n"
            "## Beschreibung\nOctober\n", encoding="utf-8")
        info = MSU.knowledge_about(str(folder / OLD), {})
        self.assertEqual(info["kb"], OLD_INFO["kb"])
        self.assertEqual(info["sha256"], "DEF")
        self.assertFalse(info.get("build"))
        self.assertFalse(info.get("description"))
        self.assertEqual(MSU.read_readme(str(folder), CHECKPOINT), {})

    def test_invalid_nested_metadata_is_reported(self):
        for metadata in ("invalid", [], 0):
            with self.subTest(metadata=metadata):
                data = {"files": [{"name": NEW, "metadata": metadata}]}
                (self.product / "version.json").write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaisesRegex(MSU.MsuError, "Dateimetadaten"):
                    MSU.read_version_json(str(self.product), NEW)

    def test_cli_carries_target_description_and_metadata(self):
        with patch.object(MSU, "manifest_path", return_value=""), \
                patch.object(MSU, "apply") as apply:
            self.assertEqual(MSU.main(["msuimport.py", "--produkt", "demo", self.new]), 0)
        entries, values = apply.call_args.args[1:3]
        self.assertEqual(values["description"], NEW_INFO["description"])
        self.assertEqual(entries[0]["info"]["kb"], NEW_INFO["kb"])
        self.assertEqual(entries[0]["signature"], "")


class TargetSelectionTest(unittest.TestCase):
    def select(self, builds, current="", added=None):
        files = {name: {"info": {"build": build}} for name, build in builds.items()}
        return MSU.choose_target(files, current, list(builds) if added is None else added)

    def test_single_unknown_file_has_unambiguous_role(self):
        self.assertEqual(self.select({"one": ""}), "one")

    def test_newer_build_wins_regardless_of_kb_number_or_order(self):
        builds = {NEW: NEW_INFO["build"], OLD: OLD_INFO["build"]}
        self.assertEqual(self.select(builds, OLD, [NEW]), NEW)

    def test_older_checkpoint_does_not_replace_target(self):
        self.assertEqual(self.select({"old": "26200.1", "new": "26200.2"},
                                     "new", ["old"]), "new")

    def test_highest_of_multiple_known_candidates_is_selected(self):
        self.assertEqual(self.select({"a": "26200.9", "b": "26200.10",
                                      "c": "26200.8"}), "b")

    def test_equal_highest_build_needs_explicit_choice(self):
        self.assertEqual(self.select({"a": "26200.2", "b": "26200.2"}, "a", ["b"]), "")

    def test_different_build_branches_need_explicit_choice(self):
        self.assertEqual(self.select({"a": "26200.1", "b": "26300.2"}, "a", ["b"]), "")

    def test_unknown_candidate_needs_explicit_choice(self):
        self.assertEqual(self.select({"a": "26200.1", "b": ""}, "a", ["b"]), "")

    def test_size_never_decides_between_unknown_candidates(self):
        files = {"a": {"size": 9, "info": {}}, "b": {"size": 1, "info": {}}}
        self.assertEqual(MSU.choose_target(files, "", ["a", "b"]), "")


class ReaderStub:
    """Statt panel_msu.IdentityReader: antwortet sofort oder erst auf release()."""

    def __init__(self):
        self.results = {}
        self.deferred = False
        self.requests = []
        self.waiting = {}

    def request(self, path, done):
        self.requests.append(path)
        if self.deferred:
            self.waiting[path] = done
        else:
            done(path, self.results.get(os.path.basename(path), ""))

    def release(self, path, found):
        self.waiting.pop(path)(path, found)


class DialogHarness(MsuFixture):
    """Die Rueckrufe aus show_msu() ohne Fenster; selbst ohne Tests."""

    def setUp(self):
        super().setUp()
        source = Path(MSU.__file__).with_name("panel_msu.py")
        tree = ast.parse(source.read_text(encoding="utf-8"))
        show = next(node for node in tree.body
                    if isinstance(node, ast.FunctionDef) and node.name == "show_msu")
        functions = [node for node in show.body if isinstance(node, ast.FunctionDef)]
        self.reader = ReaderStub()
        self.namespace = {
            "os": os, "re": re, "msuimport_mod": MSU, "manifest": {},
            "reader": self.reader, "identity_status_var": Variable(),
            "status": types.SimpleNamespace(
                ROOT=str(self.root), load_installer_name=self.installer_name),
            "files": {}, "target_name": {"value": ""},
            "side_values": {"description": ""}, "field_source": {},
            "silent_substitution": {"active": False},
            "template_var": Variable("demo"), "product_var": Variable("demo"),
            "finding_var": Variable(), "apply_button": Mock(), "items": Mock(),
            "env": types.SimpleNamespace(emit=Mock()),
            **{name + "_var": Variable() for name in ("version", "build", "kb", "package_name", "name")},
        }
        exec(compile(ast.Module(body=functions, type_ignores=[]), str(source), "exec"),
             self.namespace)
        self.namespace["draw_items"] = self.namespace["check_inputs"]
        self.call("load_existing")

    def installer_name(self, product):
        with (self.root / "products" / product / "product.toml").open("rb") as handle:
            return os.path.basename(tomllib.load(handle)["source"]["installer"])

    def call(self, name, *args):
        return self.namespace[name](*args)

    def values(self):
        return self.call("current_values")

    def remove(self, name):
        self.namespace["items"].selection.return_value = (name,)
        self.call("remove")

    def select_target(self, name):
        self.namespace["items"].selection.return_value = (name,)
        self.call("as_target")

    def save(self):
        files = self.namespace["files"]
        target = self.namespace["target_name"]["value"]
        entries = [
            {"name": name, "target": name == target, "source": entry["source"],
             "sha256": entry.get("sha256"), "size": entry.get("size"),
             "signature": entry.get("signature"), "info": entry["info"]}
            for name, entry in files.items()
        ]
        MSU.apply("demo", entries, self.values(), log=lambda text: None)


class MsuDialogLogicTest(DialogHarness):
    def test_loading_repairs_legacy_kb_in_form_without_editing_disk(self):
        self.assertEqual(self.values()["kb"], OLD_INFO["kb"])
        stored = json.loads((self.product / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["kb"], "KB5121003")

    def test_add_then_remove_updates_all_target_fields(self):
        self.call("take_in", [self.new])
        self.remove(OLD)
        values = self.values()
        for field in ("version", "build", "kb", "description"):
            self.assertEqual(values[field], NEW_INFO[field], field)

    def test_import_reads_package_identity_from_msu(self):
        info = dict(NEW_INFO, build="")
        self.reader.results = {NEW: PACKAGE_NAME}
        with patch.object(MSU, "knowledge_about", return_value=info):
            self.call("take_in", [self.new])
        self.select_target(NEW)
        self.assertEqual(self.values()["package_name"], PACKAGE_NAME)
        self.assertEqual(self.namespace["files"][NEW]["info"]["package_name"],
                         PACKAGE_NAME)

    def test_existing_msu_without_saved_identity_is_analyzed(self):
        self.reader.results = {OLD: PACKAGE_NAME}
        self.call("load_existing")
        self.assertEqual(self.values()["package_name"], PACKAGE_NAME)

    def test_selecting_existing_msu_reads_its_identity(self):
        self.namespace["files"][OLD]["info"]["package_name"] = ""
        self.namespace["files"][OLD]["identity"] = None      # noch nicht gelesen
        self.reader.results = {OLD: PACKAGE_NAME}
        self.select_target(OLD)
        self.assertEqual(self.values()["package_name"], PACKAGE_NAME)

    def test_save_reload_preserves_package_detection(self):
        info = dict(NEW_INFO, build="", package_name=PACKAGE_NAME)
        with patch.object(MSU, "knowledge_about", return_value=info):
            self.call("take_in", [self.new])
        self.select_target(NEW)
        self.namespace["build_var"].set("")
        self.call("on_input", "build")
        self.save()
        self.call("load_existing")
        with (self.product / "product.toml").open("rb") as handle:
            config = tomllib.load(handle)
        self.assertEqual(config["detect"], {
            "mode": "package", "packageName": PACKAGE_NAME})
        self.assertEqual(self.values()["package_name"], PACKAGE_NAME)

    def test_older_checkpoint_keeps_current_target_and_metadata(self):
        checkpoint = self.download(CHECKPOINT, {
            "kb": "KB5121003", "version": "2026.09.04", "build": "26200.9168",
        })
        self.call("take_in", [checkpoint])
        self.assertEqual(self.namespace["target_name"]["value"], OLD)
        self.assertEqual(self.values()["build"], OLD_INFO["build"])

    def test_remove_then_add_has_same_target_values(self):
        self.remove(OLD)
        self.call("take_in", [self.new])
        for field in ("version", "build", "kb", "description"):
            self.assertEqual(self.values()[field], NEW_INFO[field])

    def test_second_update_replaces_previous_automatic_suggestions(self):
        self.call("take_in", [self.new])
        info = dict(NEW_INFO, kb="KB5127000", build="26200.9900",
                    version="2026.11.10", description="November")
        path = self.download("windows11.0-kb5127000-x64.msu", info)
        self.call("take_in", [path])
        for field in ("version", "build", "kb", "description"):
            self.assertEqual(self.values()[field], info[field])

    def test_explicit_target_switch_restores_its_own_metadata(self):
        self.call("take_in", [self.new])
        self.select_target(OLD)
        for field in ("version", "build", "kb", "description"):
            self.assertEqual(self.values()[field], OLD_INFO[field])

    def test_removing_target_clears_automatic_values(self):
        self.call("take_in", [self.new])
        self.remove(NEW)
        self.assertEqual(self.namespace["target_name"]["value"], "")
        for field in ("version", "build", "kb", "description"):
            self.assertEqual(self.values()[field], "")
        self.assertTrue(self.call("check_inputs"))

    def test_missing_metadata_cannot_retain_previous_build_or_description(self):
        plain = self.root / "windows11.0-kb5000000-x64.msu"
        plain.write_bytes(b"unknown")
        self.call("take_in", [str(plain)])
        self.assertEqual(self.namespace["target_name"]["value"], "")
        self.select_target(plain.name)
        self.assertEqual(self.values()["kb"], "KB5000000")
        for field in ("version", "build", "description"):
            self.assertEqual(self.values()[field], "")

    def test_manual_values_are_preserved_and_conflicts_block_apply(self):
        for field, value in (("version", "2026.01.01"),
                             ("build", "26200.1"), ("kb", "KB5000000")):
            with self.subTest(field=field):
                self.call("load_existing")
                self.namespace[field + "_var"].set(value)
                self.call("on_input", field)
                self.call("take_in", [self.new])
                self.assertEqual(self.values()[field], value)
                self.assertTrue(self.call("check_inputs"))
                self.assertEqual(self.namespace["apply_button"].configure.call_args.kwargs,
                                 {"state": "disabled"})

    def test_kb_only_target_clears_previous_detection_build(self):
        info = dict(NEW_INFO, build="")
        path = self.download("windows11.0-kb5000001-x64.msu",
                             dict(info, kb="KB5000001"))
        self.call("take_in", [path])
        self.select_target(os.path.basename(path))
        self.assertEqual(self.values()["build"], "")
        self.assertEqual(self.values()["kb"], "KB5000001")
        self.assertEqual(self.call("check_inputs"), [])

    def test_contradictory_sidecar_is_visible_and_blocks_apply(self):
        data_path = Path(self.new).with_name("version.json")
        data = json.loads(data_path.read_text(encoding="utf-8"))
        data["kb"] = "KB5000000"
        data_path.write_text(json.dumps(data), encoding="utf-8")
        self.call("take_in", [self.new])
        errors = self.call("check_inputs")
        self.assertTrue(any("Begleitdaten" in error for error in errors))

    def test_malformed_metadata_reports_error_without_partial_addition(self):
        bad = self.download("windows11.0-kb5000000-x64.msu",
                            dict(NEW_INFO, kb="KB5000000"))
        metadata = Path(bad).with_name("version.json")
        data = json.loads(metadata.read_text(encoding="utf-8"))
        data["files"][0]["metadata"] = "invalid"
        metadata.write_text(json.dumps(data), encoding="utf-8")
        before = self.values()
        self.call("take_in", [self.new, bad])
        self.assertEqual(list(self.namespace["files"]), [OLD])
        self.assertEqual(self.values(), before)
        self.assertIn("FEHLER", self.namespace["env"].emit.call_args.args[0])

    def test_save_reload_and_checkpoint_switch_preserve_file_metadata(self):
        self.call("take_in", [self.new])
        self.save()
        self.call("load_existing")
        for field in ("version", "build", "kb", "description"):
            self.assertEqual(self.values()[field], NEW_INFO[field])
        self.select_target(OLD)
        for field in ("version", "build", "kb", "description"):
            self.assertEqual(self.values()[field], OLD_INFO[field])

    def test_save_after_removal_persists_only_consistent_new_target(self):
        self.call("take_in", [self.new])
        self.remove(OLD)
        self.save()
        self.call("load_existing")
        stored = json.loads((self.product / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["kb"], NEW_INFO["kb"])
        self.assertEqual(stored["targetBuild"], NEW_INFO["build"])
        self.assertEqual(stored["releaseDate"], "2026-10-13")
        self.assertEqual(stored["description"], NEW_INFO["description"])
        self.assertEqual([entry["name"] for entry in stored["files"]], [NEW])
        for field in ("version", "build", "kb", "description"):
            self.assertEqual(self.values()[field], NEW_INFO[field])


class MsuTkTest(MsuFixture):
    def setUp(self):
        gc.collect()
        self.addCleanup(gc.collect)
        super().setUp()
        import tkinter as tk
        from tkinter import ttk
        panel_msu = _load("panel_msu", "panel_msu.py")

        self.tk, self.ttk = tk, ttk
        self.root_widget = tk.Tk()
        self.root_widget.withdraw()
        self.addCleanup(self.root_widget.destroy)
        # Laeuft vor destroy: wartende after()-Rueckrufe des Lesers abarbeiten.
        self.addCleanup(self.settle)
        self.callback_errors = []
        self.root_widget.report_callback_exception = lambda *error: self.callback_errors.append(error)
        self.addCleanup(self.assertEqual, self.callback_errors, [])
        self.env = types.SimpleNamespace(
            root=self.root_widget, emit=Mock(), with_note=lambda widget, note: widget,
            begin=Mock(return_value=object()), start=lambda owner, work: work(),
        )
        self.enterContext(patch.object(panel_msu, "msuimport_mod", MSU))
        self.enterContext(patch.object(MSU, "manifest_path", return_value=""))
        self.enterContext(patch.object(MSU, "manifest_index", return_value={}))
        self.enterContext(patch.object(panel_msu.status, "ROOT", str(self.root)))
        self.enterContext(patch.object(panel_msu.status, "list_products", return_value=["demo"]))
        self.enterContext(patch.object(panel_msu.status, "load_source_installer_type",
                                       return_value="msu"))
        self.enterContext(patch.object(panel_msu.status, "load_installer_name", return_value=OLD))
        self.enterContext(patch.object(panel_msu.probe_mod, "probe_product",
                                       return_value=({"installer": NEW}, "")))
        self.apply_mock = self.enterContext(patch.object(MSU, "apply"))
        # Kein echtes expand.exe: das Lesen im Hintergrund wartet auf release.
        self.release = threading.Event()
        self.release.set()
        self.identity = ""

        def read(_path):
            self.release.wait(10)
            return self.identity

        self.enterContext(patch.object(MSU, "read_package_name", read))
        panel_msu.show_msu(self.env)
        self.window = next(widget for widget in self.root_widget.winfo_children()
                           if isinstance(widget, tk.Toplevel))
        self.tree = next(widget for widget in self.widgets()
                         if isinstance(widget, ttk.Treeview))

    def settle(self):
        release = getattr(self, "release", None)
        if release is not None:
            release.set()
        for _ in range(15):
            self.root_widget.update()
            time.sleep(0.01)

    def widgets(self):
        pending = [self.window]
        while pending:
            widget = pending.pop()
            yield widget
            pending.extend(widget.winfo_children())

    def button(self, text):
        return next(widget for widget in self.widgets()
                    if isinstance(widget, self.ttk.Button) and widget.cget("text") == text)

    def field(self, label):
        widget = next(widget for widget in self.widgets()
                      if isinstance(widget, self.ttk.Label) and widget.cget("text") == label)
        return widget.master.grid_slaves(row=int(widget.grid_info()["row"]), column=1)[0]

    def add(self, path):
        with patch("tkinter.filedialog.askopenfilenames", return_value=(path,)):
            self.button("Hinzuf\u00fcgen ...").invoke()

    def pump_until(self, condition):
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            self.root_widget.update()
            time.sleep(0.01)
        self.assertTrue(condition())

    def test_package_identity_field_is_as_wide_as_the_display_name(self):
        def layout(label):
            widget = self.field(label)
            info = widget.grid_info()
            return (int(info["column"]), int(info["columnspan"]), info["sticky"],
                    str(widget.cget("width")))

        self.assertEqual(layout("CBS-Paketidentität:"), layout("Anzeigename:"))

    def status_label(self):
        return next(widget for widget in self.field("Anzeigename:").master.winfo_children()
                    if isinstance(widget, self.ttk.Label) and str(widget.cget("textvariable")))

    def test_the_status_line_only_exists_while_reading(self):
        # Beim Oeffnen wird erst die Datei des vorhandenen Produkts gelesen.
        self.pump_until(lambda: self.status_label().winfo_manager() == "")
        path = self.download(CHECKPOINT, dict(NEW_INFO, build="", kb="KB5121003"))
        self.release.clear()
        self.add(path)
        self.tree.selection_set(CHECKPOINT)
        self.button("Als Ziel markieren").invoke()
        self.assertEqual(self.status_label().winfo_manager(), "grid")
        self.release.set()
        self.pump_until(lambda: self.status_label().winfo_manager() == "")

    def test_identity_is_read_in_the_background(self):
        path = self.download(CHECKPOINT, dict(NEW_INFO, build="", kb="KB5121003"))
        self.release.clear()
        self.identity = PACKAGE_NAME
        self.add(path)
        self.tree.selection_set(CHECKPOINT)
        self.button("Als Ziel markieren").invoke()
        entry = self.field("Ziel-Buildnummer:")
        entry.delete(0, "end")
        # Das Fenster ist bedienbar, waehrend gelesen wird - und gesperrt, wo es muss.
        self.root_widget.update()
        self.assertEqual(self.field("CBS-Paketidentität:").get(), "")
        self.assertTrue(self.button("Übernehmen").instate(["disabled"]))
        self.release.set()
        self.pump_until(lambda: self.field("CBS-Paketidentität:").get() == PACKAGE_NAME)
        self.assertFalse(self.button("Übernehmen").instate(["disabled"]))

    def test_closing_while_reading_raises_nothing(self):
        self.release.clear()
        self.add(self.new)
        self.button("Abbrechen").invoke()
        self.release.set()
        for _ in range(20):
            self.root_widget.update()
            time.sleep(0.01)
        self.assertFalse(self.window.winfo_exists())

    def test_cbs_package_identity_is_visible_and_read_only(self):
        field = self.field("CBS-Paketidentität:")
        self.assertEqual(str(field.cget("state")), "readonly")

    def test_live_case_updates_fields_and_passes_coherent_description_to_worker(self):
        self.assertEqual(self.field("oder KB-Nummer:").get(), OLD_INFO["kb"])
        self.add(self.new)
        self.assertEqual(self.field("Version (Erscheinungsdatum):").get(), NEW_INFO["version"])
        self.assertEqual(self.field("Ziel-Buildnummer:").get(), NEW_INFO["build"])
        self.assertEqual(self.field("oder KB-Nummer:").get(), NEW_INFO["kb"])
        self.assertEqual(self.tree.item(NEW, "values")[0], "X")
        self.tree.selection_set(OLD)
        self.button("Entfernen").invoke()
        self.assertFalse(self.button("\u00dcbernehmen").instate(["disabled"]))
        self.button("\u00dcbernehmen").invoke()
        values = self.apply_mock.call_args.args[2]
        self.assertEqual(values["description"], NEW_INFO["description"])
        self.assertEqual(values["kb"], NEW_INFO["kb"])
        self.assertFalse(self.window.winfo_exists())

    def test_checkpoint_addition_keeps_target(self):
        path = self.download(CHECKPOINT, {
            "kb": "KB5121003", "version": "2026.09.04", "build": "26200.9168",
        })
        self.add(path)
        self.assertEqual(self.tree.item(OLD, "values")[0], "X")
        self.assertEqual(self.field("Ziel-Buildnummer:").get(), OLD_INFO["build"])

    def test_manual_conflict_blocks_until_corrected(self):
        entry = self.field("Ziel-Buildnummer:")
        entry.delete(0, "end")
        entry.insert(0, "26200.1")
        self.add(self.new)
        self.assertEqual(entry.get(), "26200.1")
        self.assertTrue(self.button("\u00dcbernehmen").instate(["disabled"]))
        self.env.begin.assert_not_called()
        entry.delete(0, "end")
        entry.insert(0, NEW_INFO["build"])
        self.assertFalse(self.button("\u00dcbernehmen").instate(["disabled"]))

    def test_ambiguous_build_requires_explicit_target_choice(self):
        path = self.download("windows11.0-kb5000000-x64.msu",
                             dict(NEW_INFO, kb="KB5000000", build=OLD_INFO["build"]))
        self.add(path)
        self.assertTrue(self.button("\u00dcbernehmen").instate(["disabled"]))
        self.assertEqual(self.field("Ziel-Buildnummer:").get(), "")
        self.tree.selection_set(os.path.basename(path))
        self.button("Als Ziel markieren").invoke()
        self.assertEqual(self.field("oder KB-Nummer:").get(), "KB5000000")
        self.assertFalse(self.button("\u00dcbernehmen").instate(["disabled"]))


class IdentityInBackgroundTest(DialogHarness):
    """Die Paketidentitaet kommt spaeter: was das Fenster so lange tut."""

    def add_dotnet(self):
        """Eine MSU ohne Ziel-Build - nur bei ihr kommt es auf die Identitaet an."""
        self.reader.deferred = True
        self.reader.requests.clear()
        info = dict(NEW_INFO, build="")
        with patch.object(MSU, "knowledge_about", return_value=info) as read:
            self.call("take_in", [self.new])
        self.read_calls = read.call_args_list
        self.select_target(NEW)
        self.namespace["build_var"].set("")
        self.call("on_input", "build")

    def findings(self):
        return self.namespace["finding_var"].get()

    def test_adding_does_not_run_expand_in_the_tk_thread(self):
        self.add_dotnet()
        self.assertEqual([call.kwargs for call in self.read_calls], [{"identity": False}])

    def test_apply_is_blocked_while_reading(self):
        self.add_dotnet()
        self.assertIn("wird noch gelesen", self.findings())
        self.assertEqual(self.namespace["identity_status_var"].get(), "wird gelesen \u2026")
        self.namespace["apply_button"].configure.assert_called_with(state="disabled")

    def test_result_fills_the_field_and_releases_apply(self):
        self.add_dotnet()
        self.reader.release(self.new, PACKAGE_NAME)
        self.assertEqual(self.values()["package_name"], PACKAGE_NAME)
        self.assertEqual(self.namespace["identity_status_var"].get(), "")
        self.assertNotIn("wird noch gelesen", self.findings())

    def test_with_a_target_build_apply_is_not_blocked(self):
        self.add_dotnet()
        self.namespace["build_var"].set("26200.9711")
        self.call("on_input", "build")
        self.assertNotIn("wird noch gelesen", self.findings())

    def test_only_the_target_is_read_and_only_once(self):
        self.add_dotnet()
        self.select_target(NEW)
        self.select_target(NEW)
        self.assertEqual(self.reader.requests, [self.new])
        self.reader.release(self.new, "")
        self.select_target(NEW)
        self.assertEqual(self.reader.requests, [self.new])

    def test_late_result_for_a_former_target_stays_with_its_file(self):
        self.add_dotnet()
        self.reader.deferred = False
        self.select_target(OLD)
        self.reader.release(self.new, PACKAGE_NAME)
        self.assertNotEqual(self.values()["package_name"], PACKAGE_NAME)
        self.assertEqual(self.namespace["files"][NEW]["info"]["package_name"], PACKAGE_NAME)
        self.select_target(NEW)
        self.assertEqual(self.values()["package_name"], PACKAGE_NAME)

    def test_result_for_a_removed_file_is_ignored(self):
        self.add_dotnet()
        self.remove(NEW)
        self.reader.release(self.new, PACKAGE_NAME)
        self.assertNotIn(NEW, self.namespace["files"])
        self.assertNotEqual(self.values()["package_name"], PACKAGE_NAME)

    def test_the_file_beats_the_companion_data(self):
        self.reader.deferred = True
        info = dict(NEW_INFO, build="", package_name="aus~der~Begleitdatei")
        with patch.object(MSU, "knowledge_about", return_value=info):
            self.call("take_in", [self.new])
        self.select_target(NEW)
        self.reader.release(self.new, PACKAGE_NAME)
        self.assertEqual(self.values()["package_name"], PACKAGE_NAME)

    def test_a_failed_read_is_reported_and_tried_again(self):
        self.add_dotnet()
        self.namespace["env"].emit.reset_mock()
        self.reader.release(self.new, None)
        warnings = [call.args[0] for call in self.namespace["env"].emit.call_args_list]
        self.assertTrue([w for w in warnings if "liess sich nicht lesen" in w], warnings)
        self.select_target(NEW)
        self.assertEqual(self.reader.requests, [self.new, self.new])

    def test_no_warning_for_a_wim_file(self):
        with open(self.new, "wb") as handle:
            handle.write(b"MSWIM\0\0\0rest")
        self.add_dotnet()
        self.namespace["env"].emit.reset_mock()
        self.reader.release(self.new, "")
        self.namespace["env"].emit.assert_not_called()


class IdentityReaderTest(unittest.TestCase):
    """panel_msu.IdentityReader: Arbeit im Faden, Ergebnis ueber after()."""

    def setUp(self):
        self.panel = _load("panel_msu", "panel_msu.py")
        self.queued = []
        self.alive = True
        self.got = []
        self.gate = threading.Event()
        self.calls = []

    def reader(self, read):
        return self.panel.IdentityReader(
            lambda _ms, callback: self.queued.append(callback), lambda: self.alive, read)

    def slow(self, path):
        self.calls.append(path)
        self.gate.wait(10)
        return PACKAGE_NAME

    def pump(self):
        deadline = time.monotonic() + 10
        while self.queued and time.monotonic() < deadline:
            self.queued.pop(0)()
            time.sleep(0.001)

    def done(self, path, found):
        self.got.append((path, found))

    def test_request_returns_at_once_and_delivers_later(self):
        reader = self.reader(self.slow)
        reader.request("a.msu", self.done)
        self.assertEqual(self.got, [])
        self.gate.set()
        self.pump()
        self.assertEqual(self.got, [("a.msu", PACKAGE_NAME)])

    def test_the_same_file_is_read_once_while_running(self):
        reader = self.reader(self.slow)
        reader.request("a.msu", self.done)
        reader.request("a.msu", self.done)
        self.gate.set()
        self.pump()
        self.assertEqual(self.calls, ["a.msu"])
        self.assertEqual(len(self.got), 1)

    def test_nothing_is_delivered_after_the_window_closed(self):
        reader = self.reader(self.slow)
        reader.request("a.msu", self.done)
        self.alive = False
        self.gate.set()
        self.pump()
        self.assertEqual(self.got, [])
        self.assertEqual(self.queued, [])

    def test_an_exception_counts_as_not_read(self):
        def broken(_path):
            raise RuntimeError("kaputt")

        self.reader(broken).request("a.msu", self.done)
        self.pump()
        self.assertEqual(self.got, [("a.msu", None)])
