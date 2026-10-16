import io
import os
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from test_review import REVIEW
from test_msuimport import MSU, MSU_NAME


class ReviewSafetyTest(unittest.TestCase):
    def test_unsupported_layout_is_rejected_without_modifying_original(self):
        text = 'product.name = "Alt"\n'
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "product.toml")
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
            with self.assertRaises(REVIEW.ReviewError):
                REVIEW.set_value(path, "product", "name", "Neu")
            with open(path, encoding="utf-8", newline="") as handle:
                self.assertEqual(handle.read(), text)

    def test_unsupported_removal_cannot_report_success_without_removing_key(self):
        for text in ('product.name = "Alt"\n', 'product = {name = "Alt"}\n'):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "product.toml")
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
                with self.assertRaises(REVIEW.ReviewError):
                    REVIEW.set_value(path, "product", "name", "", "ganzzahl")
                with open(path, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), text)

    def test_replace_failure_preserves_original(self):
        text = '[product]\nname = "Alt"\n'
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "product.toml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            with patch.object(REVIEW.os, "replace", side_effect=PermissionError("denied")):
                with self.assertRaises(PermissionError):
                    REVIEW.set_value(path, "product", "name", "Neu")
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text)

    def update(self, text, section, key, value, kind="text"):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "product.toml")
            with io.open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
            REVIEW.set_value(path, section, key, value, kind)
            with io.open(path, encoding="utf-8", newline="") as handle:
                result = handle.read()
        return result, tomllib.loads(result)

    def test_commented_sections_and_quoted_keys(self):
        text = '[source] # Quelle\n"type" = "msi"\n[other] # Rest\ntype = "alt"\n'
        _, data = self.update(text, "source", "type", "generic")
        self.assertEqual(data, {"source": {"type": "generic"}, "other": {"type": "alt"}})

    def test_does_not_write_key_inside_foreign_multiline_string(self):
        text = '[product]\nadvice = \'\'\'\n[source]\ntype = "Beispiel"\n\'\'\'\n[source]\ntype = "msi"\n'
        _, data = self.update(text, "source", "type", "generic")
        self.assertEqual(data["source"]["type"], "generic")
        self.assertEqual(data["product"]["advice"], tomllib.loads(text)["product"]["advice"])

    def test_multiline_array_is_replaced_completely(self):
        _, data = self.update('[cleanup]\npaths = [\n "alt",\n]\n', "cleanup", "paths", ["neu"], "zeilen")
        self.assertEqual(data["cleanup"]["paths"], ["neu"])

    def test_escaped_multiline_quote_does_not_end_value(self):
        text = '[product]\nadvice = """Text \\"""\nname = "Beispiel"\nEnde"""\nname = "Alt"\n'
        _, data = self.update(text, "product", "name", "Neu")
        self.assertEqual(data["product"]["name"], "Neu")
        self.assertEqual(data["product"]["advice"], tomllib.loads(text)["product"]["advice"])

    def test_text_escapes_controls(self):
        value = "A\nB\bC\x7f"
        _, data = self.update('[product]\nname = "Alt"\n', "product", "name", value)
        self.assertEqual(data["product"]["name"], value)

    def test_preserves_crlf_and_missing_final_newline(self):
        result, _ = self.update('[product]\r\nname = "Alt"\r\nid = "x"', "product", "name", "Neu")
        self.assertEqual(result, '[product]\r\nname = "Neu"\r\nid = "x"')

    def test_cleanup_paths_preserve_commas(self):
        field = REVIEW.catalog_field("cleanup.paths")
        value = ["C:\\Vendor, Inc\\App", "C:\\Other"]
        self.assertEqual(REVIEW.from_text(field["kind"], REVIEW.as_text(field["kind"], value)), value)

    def test_multiline_text_roundtrips_leading_newline_and_controls(self):
        value = '\nText\r\n"Zitat"\b\x7f\\n'
        _, data = self.update('[product]\nadvice = "alt"\n',
                              "product", "advice", value, "mehrzeilig")
        self.assertEqual(data["product"]["advice"], value)

    def test_unrelated_change_during_preparation_is_not_overwritten(self):
        text = '[product]\nname = "Alt"\n'
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "product.toml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)

            def change_before_commit(source, target):
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text + 'description = "zwischenzeitlich"\n')

            with patch.object(REVIEW.shutil, "copymode", side_effect=change_before_commit):
                with self.assertRaisesRegex(REVIEW.ReviewError, "zwischenzeitlich"):
                    REVIEW.set_value(path, "product", "name", "Neu")
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text + 'description = "zwischenzeitlich"\n')
            self.assertEqual(os.listdir(folder), ["product.toml"])

    def test_staging_write_failure_preserves_original_and_removes_temporary_file(self):
        text = '[product]\nname = "Alt"\n'
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "product.toml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            original_open = REVIEW.io.open

            def fail_write(file, mode="r", *args, **kwargs):
                if mode == "w":
                    raise OSError("disk full")
                return original_open(file, mode, *args, **kwargs)

            with patch.object(REVIEW.io, "open", side_effect=fail_write):
                with self.assertRaisesRegex(OSError, "disk full"):
                    REVIEW.set_value(path, "product", "name", "Neu")
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text)
            self.assertEqual(os.listdir(folder), ["product.toml"])


class TableWriteSafetyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.path = os.path.join(self.root, "products", "demo", "product.toml")
        os.makedirs(os.path.dirname(self.path))
        root = patch.object(REVIEW, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)

    def put(self, text):
        with io.open(self.path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def text(self):
        with io.open(self.path, encoding="utf-8", newline="") as handle:
            return handle.read()

    def dependencies(self, targets):
        return REVIEW.set_dependencies("demo", targets, log=lambda _: None)

    def test_dependencies_do_not_remove_embedded_example(self):
        text = ("[product]\nadvice = '''\n[[dependency]]\n"
                'requiredProduct = "example"\n\'\'\'\n'
                '[package]\nversion = 1\n')
        self.put(text)
        self.dependencies(["needed"])
        data = tomllib.loads(self.text())
        self.assertEqual(data["product"], tomllib.loads(text)["product"])
        self.assertEqual([d["requiredProduct"] for d in data["dependency"]], ["needed"])

    def test_dependencies_commented_header_is_replaced_not_duplicated(self):
        self.put('[[dependency]] # bestehend\nrequiredProduct = "old"\n'
                 '[package]\nversion = 1\n')
        self.dependencies(["new"])
        data = tomllib.loads(self.text())
        self.assertEqual([d["requiredProduct"] for d in data["dependency"]], ["new"])
        self.assertEqual(data["package"], {"version": 1})

    def test_dependencies_escape_values(self):
        self.put('[product]\nid = "demo"\n')
        target = 'special"\\\nname'
        self.dependencies([target])
        self.assertEqual(tomllib.loads(self.text())["dependency"][0]["requiredProduct"],
                         target)

    def test_dependencies_reject_complex_or_unknown_fields_without_changes(self):
        for extra in ('requirementType = "after"', 'requiredAction = "setup"',
                      'custom = "nicht verlieren"'):
            with self.subTest(extra=extra):
                text = '[[dependency]]\nrequiredProduct = "old"\n' + extra + '\n'
                self.put(text)
                with self.assertRaises(REVIEW.ReviewError):
                    self.dependencies(["new"])
                self.assertEqual(self.text(), text)

    def test_dependencies_unsupported_layout_is_rejected_without_changes(self):
        text = 'dependency = [{requiredProduct = "old"}]\n'
        self.put(text)
        with self.assertRaises(REVIEW.ReviewError):
            self.dependencies(["new"])
        self.assertEqual(self.text(), text)

    def test_dependencies_quoted_foreign_header_cannot_be_swallowed(self):
        text = ('[[dependency]]\nrequiredProduct = "old"\n'
                '["package"]\nversion = 4\n')
        self.put(text)
        with self.assertRaises(REVIEW.ReviewError):
            self.dependencies(["new"])
        self.assertEqual(self.text(), text)

    def test_dependencies_remove_all_but_preserve_remaining_configuration(self):
        text = ('[product]\nid = "demo"\n[[dependency]]\nrequiredProduct = "one"\n'
                '[[dependency]]\nrequiredProduct = "two"\n[package]\nversion = 4\n')
        self.put(text)
        self.dependencies([])
        self.assertEqual(tomllib.loads(self.text()), {
            "product": {"id": "demo"}, "package": {"version": 4}})

    def test_dependencies_append_without_adding_final_newline(self):
        self.put('[product]\r\nid = "demo"')
        self.dependencies(["new"])
        result = self.text()
        self.assertFalse(result.endswith("\n"))
        self.assertNotIn("\n", result.replace("\r\n", ""))
        self.assertEqual(tomllib.loads(result)["dependency"][0]["requiredProduct"], "new")

    def test_dependencies_invalid_targets_are_rejected_before_writing(self):
        for targets in ([None], [""], ["  "]):
            with self.subTest(targets=targets):
                text = '[product]\nid = "demo"\n'
                self.put(text)
                with self.assertRaises(REVIEW.ReviewError):
                    self.dependencies(targets)
                self.assertEqual(self.text(), text)

    def test_unknown_dependency_fields_disable_simple_editor(self):
        self.put('[[dependency]]\nrequiredProduct = "old"\ncustom = "erhalten"\n')
        self.assertEqual(REVIEW.dependency_simple("demo"), (False, []))

    def test_explicit_empty_required_action_remains_editable(self):
        self.put('[[dependency]]\nrequiredProduct = "old"\nrequiredAction = ""\n')
        self.assertEqual(REVIEW.dependency_simple("demo"), (True, ["old"]))
        self.dependencies(["new"])
        self.assertEqual(tomllib.loads(self.text())["dependency"][0]["requiredProduct"], "new")

    def test_dependencies_noop_preserves_original_bytes(self):
        text = '[[dependency]] # nicht umformatieren\r\nrequiredProduct = "same"'
        self.put(text)
        self.assertFalse(self.dependencies(["same"]))
        self.assertEqual(self.text(), text)

    def test_dependencies_preserve_crlf_missing_eof_and_foreign_types(self):
        text = ('[[dependency]]\r\nrequiredProduct = "old"\r\n'
                '[package]\r\nversion = 1\r\n[other]\r\ndate = 2026-10-16')
        self.put(text)
        self.dependencies(["new"])
        result = self.text()
        self.assertNotIn("\n", result.replace("\r\n", ""))
        self.assertTrue(result.endswith('[other]\r\ndate = 2026-10-16'))
        self.assertEqual(tomllib.loads(result)["other"], tomllib.loads(text)["other"])

    def test_dependencies_replace_failure_preserves_original(self):
        text = '[product]\nid = "demo"\n'
        self.put(text)
        with patch.object(REVIEW.os, "replace", side_effect=PermissionError("denied")):
            with self.assertRaises(PermissionError):
                self.dependencies(["new"])
        self.assertEqual(self.text(), text)
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["product.toml"])

    def test_blocks_replace_failure_preserves_original(self):
        text = '[[payload]]\nfrom = "old"\nto = "target"\n'
        self.put(text)
        with patch.object(REVIEW.os, "replace", side_effect=PermissionError("denied")):
            with self.assertRaises(PermissionError):
                REVIEW.set_blocks("demo", "payload", [{"from": "new", "to": "target"}])
        self.assertEqual(self.text(), text)

    def test_blocks_preserve_crlf_and_missing_final_newline(self):
        self.put('[[payload]]\r\nfrom = "old"\r\nto = "target"\r\n'
                 '[other]\r\nvalue = "erhalten"')
        REVIEW.set_blocks("demo", "payload", [{"from": "new", "to": "target"}])
        result = self.text()
        self.assertNotIn("\n", result.replace("\r\n", ""))
        self.assertTrue(result.endswith('[other]\r\nvalue = "erhalten"'))

    def test_block_strings_roundtrip_controls_and_both_triple_quotes(self):
        for value in ('A\bB\x7f', "\nZeile\r\n''' \"\"\"Ende\"", 'Ende\t'):
            with self.subTest(value=value):
                self.put('[product]\nid = "demo"\n')
                REVIEW.set_blocks("demo", "post.command", [
                    {"name": "Test", "powershell": value}])
                self.assertEqual(tomllib.loads(self.text())["post"]["command"][0]["powershell"],
                                 value)

    def test_blocks_embedded_example_is_not_changed(self):
        text = ('[product]\nadvice = \'\'\'\n[[payload]]\nfrom = "example"\n\'\'\'\n'
                '[[payload]] # echt\nfrom = "old"\nto = "target"\n')
        self.put(text)
        REVIEW.set_blocks("demo", "payload", [{"from": "new", "to": "target"}],
                          log=lambda _: None)
        data = tomllib.loads(self.text())
        self.assertEqual(data["product"], tomllib.loads(text)["product"])
        self.assertEqual(data["payload"], [{"from": "new", "to": "target"}])

    def test_shared_bump_accepts_integer_string_but_not_boolean_or_fraction(self):
        for value, expected in (('"4"', 5), ("4", 5), ("true", None),
                                ("1.5", None), ('"\u00b2"', None)):
            with self.subTest(value=value):
                text = '[package]\nversion = ' + value + '\n'
                self.put(text)
                self.assertEqual(REVIEW.bump_package_version(self.path, log=lambda _: None),
                                 expected)
                if expected is None:
                    self.assertEqual(self.text(), text)
                else:
                    self.assertEqual(tomllib.loads(self.text())["package"]["version"], expected)


class MsuTemplateSafetyTest(unittest.TestCase):
    def test_creation_preserves_quotes_backslashes_newlines_and_description(self):
        with tempfile.TemporaryDirectory() as root, patch.object(MSU, "ROOT", root):
            source = os.path.join(root, MSU_NAME)
            with open(source, "wb") as handle:
                handle.write(b"tiny-msu")
            name = 'Update "A"\\Pfad\nFolgezeile'
            description = 'Beschreibung "original"\r\nC:\\Updates\\neu\b'
            MSU.apply("demo", [{"name": MSU_NAME, "source": source, "target": True}],
                      {"version": "2026.10.16", "build": "26200.1",
                       "kb": "KB5094126", "name": name, "description": description},
                      log=lambda _: None)
            with open(os.path.join(root, "products", "demo", "product.toml"), "rb") as handle:
                data = tomllib.load(handle)
            self.assertEqual(data["product"]["name"], name)
            self.assertEqual(data["product"]["description"], description)
