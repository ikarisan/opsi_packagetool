"""Tests fuer die sichere Befehlsbildung von bin/win/transport.py."""

import importlib.util
import os
import shlex
import unittest


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win',
                           'transport.py')
SPEC = importlib.util.spec_from_file_location('transport', MODULE_PATH)
TRANSPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSPORT)


class ProduktEntfernenAufrufTest(unittest.TestCase):
    def test_produktname_bleibt_ein_einziges_shell_argument(self):
        remote = '/srv/opsi repo'
        depot = '/var/lib/opsi/depot mit leerzeichen'
        produkt = 'x"; touch /tmp/unerwuenscht; #'
        server = TRANSPORT.Server({
            'server': {'host': 'server', 'user': 'opsi',
                       'remote_path': remote},
        }, mode='scp')

        befehl = server._produkt_entfernen_aufruf(
            '--remove', depot, 'intern_', [produkt], ('files',), force=True)

        self.assertEqual(shlex.split(befehl), [
            'cd', remote, '&&', 'python3', 'bin/build/product-remove.py',
            '--remove', remote, depot, 'intern_', produkt, '--files', '--force',
        ])


if __name__ == '__main__':
    unittest.main()