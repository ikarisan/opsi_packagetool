import json
import os
import unittest
from unittest.mock import patch

import test_review
import test_generate
from test_depot_list import STATUS, RUNNER
from test_msuimport import MSU

REVIEW = test_review.REVIEW
GEN = test_generate.GEN


class SharedPreflightTest(test_review.ProductFixture):
    def test_review_accepts_effective_version_command_and_lowercase_kb(self):
        for detect in ('versionCommand = "Write-Output 1"',
                       'kb = "kb5120708"',
                       'mode = "kb"\nkb = "KB5120708"\ntargetBuild = "unbenutzt"'):
            with self.subTest(detect=detect):
                self.create('demo', '[product]\nid = "demo"\n[source]\n'
                            'type = "msu"\nversion = "2026.10.15"\n'
                            '[detect]\n' + detect + '\n')
                errors = self.error('demo', {'version': '1'})
                self.assertFalse(any('Ziel-Buildnummer' in e or 'KB-Nummer' in e
                                     or 'Update schon drauf' in e for e in errors), errors)

    def test_string_booleans_are_rejected_by_shared_rules_and_review(self):
        for section, key in (('product', 'licenseRequired'),
                             ('install', 'overinstall'),
                             ('uninstall', 'possible')):
            with self.subTest(section=section):
                cfg = {'source': {'type': 'msi'}, section: {key: 'false'}}
                errors = GEN.configuration_errors(cfg)
                self.assertTrue(any(key in e for e in errors))
                text = '[source]\ntype = "msi"\n[' + section + ']\n' + key + ' = "false"\n'
                self.create('demo', text)
                self.assertTrue(any(key in e for e in self.error('demo')))

    def test_installer_whitespace_is_not_silently_normalized(self):
        cfg = {'source': {'type': 'msi', 'installer': ' files/setup.msi '}}
        self.assertTrue(any('installer' in e for e in GEN.configuration_errors(cfg)))

    def test_build_fetch_and_probe_use_the_shared_preflight(self):
        self.create('demo', '[product]\nid = "demo"\nlicenseRequired = "false"\n'
                    '[source]\ntype = "msi"\ninstaller = " files/setup.msi "\n'
                    'url = "https://example.invalid/setup.msi"\n')
        with self.assertRaisesRegex(GEN.BuildError, 'licenseRequired'):
            GEN.build(REVIEW.ROOT, 'demo')
        for module, operation, error in (
                (RUNNER.fetch_mod, 'fetch_product', RUNNER.fetch_mod.FetchError),
                (RUNNER.probe_mod, 'probe_product', RUNNER.probe_mod.ProbeError)):
            with self.subTest(operation=operation), patch.object(module, 'ROOT', REVIEW.ROOT):
                with self.assertRaisesRegex(error, 'installer'):
                    getattr(module, operation)('demo')

    def test_invalid_boolean_is_visible_and_cannot_be_silently_removed(self):
        text = REVIEW.as_text('ja_nein_leer', 'false')
        self.assertNotEqual(text, REVIEW.DEFAULT)
        with self.assertRaises(REVIEW.ReviewError):
            REVIEW.from_text('ja_nein_leer', text)

    def test_malformed_tables_are_reported_not_coerced(self):
        self.assertEqual(GEN.configuration_errors({'install': 'false'}),
                         ['[install] muss eine TOML-Tabelle sein.'])

    def test_cli_explicit_kb_overrides_inferred_build(self):
        default = {'product_id': 'demo', 'version': '2026.10.15',
                   'build': '26200.1', 'name': 'Demo', 'kb': ''}
        with patch.object(MSU, 'manifest_path', return_value=''), \
                patch.object(MSU, 'knowledge_about', return_value=default), \
                patch.object(MSU, 'apply') as apply:
            code = MSU.main(['msuimport.py', '--produkt', 'demo', '--kb',
                             'kb5120708', 'update.msu'])
        self.assertEqual(code, 0)
        values = apply.call_args.args[2]
        self.assertEqual(values['kb'], 'KB5120708')
        self.assertEqual(values['build'], '')

    def test_cli_uses_detection_metadata_from_target_not_checkpoint(self):
        metadata = {
            'target.msu': {'kb': 'KB5120708', 'version': '2026.10.15',
                           'build': '', 'name': 'Target', 'product_id': 'demo'},
            'checkpoint.msu': {'kb': 'KB5099999', 'version': '2026.09.01',
                               'build': '26200.1', 'name': 'Checkpoint'},
        }
        with patch.object(MSU, 'manifest_path', return_value=''), \
                patch.object(MSU, 'knowledge_about', side_effect=lambda path, index, **_kw: metadata[path]), \
                patch.object(MSU, 'apply') as apply:
            code = MSU.main(['msuimport.py', '--produkt', 'demo',
                             'target.msu', 'checkpoint.msu'])
        self.assertEqual(code, 0)
        values = apply.call_args.args[2]
        self.assertEqual(values['kb'], 'KB5120708')
        self.assertEqual(values['build'], '')
        self.assertEqual(values['version'], '2026.10.15')

    def test_status_checks_probe_name_and_required_source_version(self):
        self.create('demo', '[source]\ntype = "msu"\ninstaller = "files/new.msu"\n')
        directory = os.path.join(REVIEW.ROOT, 'products', 'demo')
        os.makedirs(os.path.join(directory, 'files'))
        with open(os.path.join(directory, 'files', 'new.msu'), 'wb') as handle:
            handle.write(b'new')
        with open(os.path.join(directory, 'probe.json'), 'w', encoding='utf-8') as handle:
            json.dump({'installer': 'old.msu', 'size': 3, 'version': '1'}, handle)
        with patch.object(STATUS, 'ROOT', REVIEW.ROOT), patch.object(STATUS.versioncheck, 'read', return_value={}):
            info = STATUS.product_status('demo', dist_dir=os.path.join(REVIEW.ROOT, 'dist'))
        self.assertEqual(info['probe'], 'veraltet')
        self.assertEqual(info['version'], '-')
        with patch.object(STATUS, 'ROOT', REVIEW.ROOT), patch.object(
                STATUS.versioncheck, 'read', return_value={'version': '1', 'error': 'Timeout'}):
            failed = STATUS.product_status('demo', dist_dir=os.path.join(REVIEW.ROOT, 'dist'))
        self.assertEqual(failed['vendor'], '1 ?')

    def test_vendor_failures_are_unknown_not_current(self):
        entries = {
            'current': {'version': '1', 'vendor': '1'},
            'stale': {'version': '1', 'vendor': '2'},
            'missing': {'version': '1', 'vendor': ''},
            'failed': {'version': '1', 'vendor': '1', 'vendor_error': 'Timeout'},
        }
        with patch.object(STATUS, 'product_status', side_effect=entries.__getitem__):
            stale, current, unknown = STATUS.vendor_summary(list(entries))
        self.assertEqual(len(stale), 1)
        self.assertEqual(current, ['current'])
        self.assertEqual(unknown, ['missing', 'failed'])

    def test_unknown_vendor_does_not_describe_versioned_url_as_current(self):
        source = {'url': 'https://example.invalid/tool-1.0.0.msi'}
        for check in ({}, {'version': '1.0.0', 'error': 'Timeout'}):
            with self.subTest(check=check):
                _label, _tag, note = STATUS.download_state(source, check, '')
                self.assertIn('unbekannt', note.lower())
                self.assertNotIn('noch aktuell', note.lower())
