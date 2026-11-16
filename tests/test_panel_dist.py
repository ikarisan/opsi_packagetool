import importlib
import os
import sys
import tempfile
import unittest
from unittest.mock import patch


BIN = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bin', 'win'))
if BIN not in sys.path:
    sys.path.insert(0, BIN)


class DistCleanupTest(unittest.TestCase):
    def setUp(self):
        self.module = importlib.import_module('panel_dist')
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.dist = self.directory.name

    def put(self, name, content=b'abc'):
        with open(os.path.join(self.dist, name), 'wb') as handle:
            handle.write(content)

    def test_preview_finds_old_packages_and_sidecars_for_all_products(self):
        for name in ('prefix_foo_1.9-3.opsi', 'prefix_foo_2.0-1.opsi',
                     'prefix_foo_2.0-1.opsi.md5', 'prefix_foo_2.0-1.opsi.zsync',
                     'prefix_foo_2.0-10.opsi', 'prefix_foo_bar_1.0-1.opsi',
                     'prefix_foo_bar_1.1-1.opsi', 'notes.txt',
                     'prefix_foo_0.9-1.opsi.md5'):
            self.put(name)
        plan = self.module.scan(self.dist)
        self.assertEqual(
            {name for name, size in plan.files},
            {'prefix_foo_1.9-3.opsi', 'prefix_foo_2.0-1.opsi',
             'prefix_foo_2.0-1.opsi.md5', 'prefix_foo_2.0-1.opsi.zsync',
             'prefix_foo_bar_1.0-1.opsi'})
        self.assertEqual(plan.total_bytes, 15)
        self.assertEqual(len(os.listdir(self.dist)), 9)

    def test_cancellation_keeps_everything_and_confirmation_deletes_only_preview(self):
        self.put('foo_1.0-1.opsi')
        self.put('foo_1.0-1.opsi.md5')
        self.put('foo_2.0-1.opsi')
        self.module.run_cleanup(self.dist, lambda plan: False, lambda line: None)
        self.assertEqual(len(os.listdir(self.dist)), 3)
        seen = []
        self.module.run_cleanup(self.dist, lambda plan: seen.extend(plan.files) or True,
                                lambda line: None)
        self.assertEqual({name for name, size in seen},
                         {'foo_1.0-1.opsi', 'foo_1.0-1.opsi.md5'})
        self.assertEqual(os.listdir(self.dist), ['foo_2.0-1.opsi'])

    def test_unorderable_product_and_equal_versions_are_left_alone(self):
        for name in ('foo_1.0-1.opsi', 'foo_2.0-beta.opsi',
                     'bar_1.0-1.opsi', 'bar_1.0-01.opsi'):
            self.put(name)
        plan = self.module.scan(self.dist)
        self.assertEqual(plan.files, ())
        self.assertTrue(any('foo' in warning for warning in plan.warnings))

    def test_changed_directory_after_preview_stops_deletion(self):
        self.put('foo_1.0-1.opsi')
        self.put('foo_2.0-1.opsi')

        def confirm(plan):
            os.remove(os.path.join(self.dist, 'foo_2.0-1.opsi'))
            return True

        with self.assertRaisesRegex(OSError, 'verändert'):
            self.module.run_cleanup(self.dist, confirm, lambda line: None)
        self.assertTrue(os.path.exists(os.path.join(self.dist, 'foo_1.0-1.opsi')))

    def test_delete_error_is_reported_instead_of_success(self):
        self.put('foo_1.0-1.opsi')
        self.put('foo_2.0-1.opsi')
        lines = []
        with patch.object(self.module.os, 'remove', side_effect=PermissionError('gesperrt')):
            with self.assertRaisesRegex(OSError, 'gesperrt'):
                self.module.run_cleanup(self.dist, lambda plan: True, lines.append)
        self.assertTrue(os.path.exists(os.path.join(self.dist, 'foo_1.0-1.opsi')))
        self.assertFalse(any('Fertig' in line for line in lines))

    def test_missing_directory_is_reported(self):
        with self.assertRaises(OSError):
            self.module.scan(os.path.join(self.dist, 'fehlt'))

    def test_linked_package_is_not_deleted_or_used_to_select_a_newest_version(self):
        self.put('foo_1.0-1.opsi')
        target = os.path.join(self.dist, 'target')
        self.put('target')
        try:
            os.symlink(target, os.path.join(self.dist, 'foo_2.0-1.opsi'))
        except OSError as exc:
            self.skipTest('symbolic links unavailable: ' + str(exc))
        plan = self.module.scan(self.dist)
        self.assertEqual(plan.files, ())
        self.assertTrue(plan.warnings)

    def test_preview_lists_files_and_allows_horizontal_scrolling(self):
        try:
            import tkinter as tk
        except ImportError as exc:
            self.skipTest('Tk unavailable: ' + str(exc))
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest('Tk unavailable: ' + str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        self.put('foo_1.0-1.opsi')
        self.put('foo_2.0-1.opsi')
        plan = self.module.scan(self.dist)
        shown = {}

        def inspect():
            window = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            window.withdraw()
            def children(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from children(child)
            widgets = list(children(window))
            text = next(w for w in widgets if isinstance(w, tk.Text))
            shown['text'] = text.get('1.0', 'end')
            shown['xscroll'] = text.cget('xscrollcommand')
            next(w for w in widgets if w.winfo_class() == 'TButton'
                 and w.cget('text') == 'Abbrechen').invoke()

        root.after(30, inspect)
        self.assertFalse(self.module.show_preview(root, plan))
        self.assertIn('foo_1.0-1.opsi', shown['text'])
        self.assertTrue(shown['xscroll'])
        self.assertTrue(os.path.exists(os.path.join(self.dist, 'foo_1.0-1.opsi')))


if __name__ == '__main__':
    unittest.main()
