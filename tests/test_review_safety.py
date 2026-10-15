import io
import os
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from test_review import REVIEW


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
