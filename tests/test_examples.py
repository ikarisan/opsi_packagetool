"""
Die Beispielprodukte unter examples/: sie muessen selbst bestehen, was das
Framework von einem Produkt verlangt - sonst lehren sie Fehler.

Sie ersetzen auch die echten Produkte als Testdaten: products/ gehoert dem
jeweiligen Benutzer und fehlt in einem frischen Klon.

    python -m unittest tests.test_examples
"""

import os
import shutil
import sys
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
EXAMPLES = os.path.join(REPO, "examples")
for path in (os.path.join(REPO, "bin", "win"), os.path.join(REPO, "bin", "build")):
    if path not in sys.path:
        sys.path.insert(0, path)

import review  # noqa: E402


def example_names():
    return sorted(name for name in os.listdir(EXAMPLES)
                  if os.path.isfile(os.path.join(EXAMPLES, name, "product.toml")))


class ExampleProductTest(unittest.TestCase):

    def test_there_are_examples(self):
        # Eine leere Liste liesse jede Pruefung unten still bestehen.
        self.assertGreaterEqual(len(example_names()), 3)

    def read(self, name):
        path = os.path.join(EXAMPLES, name, "product.toml")
        with open(path, "rb") as handle:
            raw = handle.read()
        return raw, tomllib.loads(raw.decode("utf-8"))

    def test_every_example_is_valid_toml_with_matching_id(self):
        for name in example_names():
            with self.subTest(name):
                _raw, cfg = self.read(name)
                self.assertEqual(cfg["product"]["id"], name)

    def test_every_example_passes_the_configuration_check(self):
        for name in example_names():
            with self.subTest(name):
                self.assertEqual(review.configuration_errors(self.read(name)[1]), [])

    def test_every_example_has_no_findings_from_the_review(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        old_root, review.ROOT = review.ROOT, folder
        self.addCleanup(setattr, review, "ROOT", old_root)
        for name in example_names():
            with self.subTest(name):
                target = os.path.join(folder, "products", name)
                os.makedirs(target)
                shutil.copy(os.path.join(EXAMPLES, name, "product.toml"), target)
                found = review.collect(name, {})["findings"]
                self.assertEqual([item["text"] for item in found], [])

    def test_examples_are_ascii_and_have_no_todo_left(self):
        for name in example_names():
            with self.subTest(name):
                raw, _cfg = self.read(name)
                raw.decode("ascii")
                self.assertNotIn(b"TODO", raw)

    def test_examples_carry_no_installer_or_machine_data(self):
        for name in example_names():
            with self.subTest(name):
                self.assertEqual(sorted(os.listdir(os.path.join(EXAMPLES, name))),
                                 ["product.toml"])

    def test_the_three_installer_families_are_covered(self):
        types = {self.read(name)[1]["source"]["type"] for name in example_names()}
        self.assertTrue({"msi", "inno", "msu"} <= types, types)


if __name__ == "__main__":
    unittest.main()
