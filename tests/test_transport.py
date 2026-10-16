"""Tests fuer die sichere Befehlsbildung von bin/win/transport.py."""

import importlib.util
import json
import os
import shlex
import types
import unittest
from unittest.mock import Mock, patch


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win',
                           'transport.py')
SPEC = importlib.util.spec_from_file_location('transport', MODULE_PATH)
TRANSPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSPORT)


class ProductRemoveCallTest(unittest.TestCase):
    def test_produktname_bleibt_ein_einziges_shell_argument(self):
        remote = '/srv/opsi repo'
        depot = '/var/lib/opsi/depot mit leerzeichen'
        product = 'x"; touch /tmp/unerwuenscht; #'
        server = TRANSPORT.Server({
            'server': {'host': 'server', 'user': 'opsi',
                       'remote_path': remote},
        }, mode='scp')

        command = server._product_remove_call(
            '--remove', depot, 'intern_', [product], ('files',), force=True)

        self.assertEqual(shlex.split(command), [
            'cd', remote, '&&', 'python3', 'bin/build/product-remove.py',
            '--remove', remote, depot, 'intern_', product, '--files', '--force',
        ])


class WslSourceIpTest(unittest.TestCase):
    def server(self, **options):
        return TRANSPORT.Server({"server": {
            "host": "server", "user": "opsi", "remote_path": "/repo",
            **options,
        }}, mode="rsync")

    def addresses(self, address="192.168.201.2"):
        return types.SimpleNamespace(
            returncode=0, stderr="",
            stdout=json.dumps([{"ifname": "eth1", "addr_info": [
                {"family": "inet6" if ":" in address else "inet", "local": address},
            ]}]))

    def test_invalid_source_ip_is_rejected_without_processes(self):
        for value in (True, 123, [], None, "host.example", "192.168.201.999",
                      "192.168.201.2 -o ProxyCommand=bad"):
            with self.subTest(value=value), patch.object(TRANSPORT.subprocess, "run") as run:
                with self.assertRaisesRegex(TRANSPORT.TransportError, "wsl_source_ip"):
                    self.server(wsl_source_ip=value)
                run.assert_not_called()

    def test_source_ip_must_match_explicit_address_family(self):
        for address, family in (("192.168.201.2", "ipv6"), ("2001:db8::2", "ipv4")):
            with self.subTest(address=address), self.assertRaisesRegex(
                    TRANSPORT.TransportError, "address_family"):
                self.server(wsl_source_ip=address, address_family=family)

    def test_missing_and_empty_source_keep_existing_ssh_arguments(self):
        for options in ({}, {"wsl_source_ip": ""}, {"wsl_source_ip": "  "}):
            with self.subTest(options=options):
                server = self.server(**options)
                with patch.object(server, "_wsl_identity", return_value="/home/key"), \
                        patch.object(TRANSPORT.subprocess, "run") as run:
                    self.assertEqual(server._wsl_ssh_base(Mock()),
                                     ["ssh", *TRANSPORT.SSH_OPTIONS, "-i", "/home/key"])
                    run.assert_not_called()

    def test_source_is_added_once_and_checked_against_local_wsl_addresses(self):
        server = self.server(wsl_source_ip="192.168.201.2")
        with patch.object(server, "_wsl_identity", return_value="/home/key") as identity, \
                patch.object(TRANSPORT.subprocess, "run", return_value=self.addresses()) as run:
            args = server._wsl_ssh_base(Mock())
        self.assertEqual(args.count("-b"), 1)
        self.assertEqual(args[args.index("-b") + 1], "192.168.201.2")
        self.assertEqual(run.call_args.args[0][:5], ["wsl", "-e", "ip", "-j", "address"])
        identity.assert_called_once()

    def test_ipv6_addresses_are_compared_in_normalized_form(self):
        server = self.server(wsl_source_ip="2001:db8:0:0::2", address_family="ipv6")
        with patch.object(server, "_wsl_identity", return_value=None), \
                patch.object(TRANSPORT.subprocess, "run",
                             return_value=self.addresses("2001:db8::2")):
            args = server._wsl_ssh_base(Mock())
        self.assertIn("-6", args)
        self.assertEqual(args[args.index("-b") + 1], "2001:db8::2")

    def test_unavailable_source_fails_before_key_preparation(self):
        server = self.server(wsl_source_ip="192.168.201.2")
        with patch.object(server, "_wsl_identity") as identity, \
                patch.object(TRANSPORT.subprocess, "run", return_value=self.addresses("10.10.0.2")):
            with self.assertRaisesRegex(TRANSPORT.TransportError, "192.168.201.2"):
                server._wsl_ssh_base(Mock())
        identity.assert_not_called()

    def test_failed_or_malformed_address_query_is_reported(self):
        responses = [
            types.SimpleNamespace(returncode=1, stdout="", stderr="ip missing"),
            types.SimpleNamespace(returncode=0, stdout="not json", stderr=""),
            types.SimpleNamespace(returncode=0, stdout="{}", stderr=""),
            types.SimpleNamespace(returncode=0, stdout='[{"addr_info": {}}]', stderr=""),
            types.SimpleNamespace(returncode=0, stdout='[{"addr_info": [null]}]', stderr=""),
        ]
        for response in responses:
            with self.subTest(response=response):
                server = self.server(wsl_source_ip="192.168.201.2")
                with patch.object(TRANSPORT.subprocess, "run", return_value=response), \
                        self.assertRaises(TRANSPORT.TransportError):
                    server._wsl_ssh_base(Mock())

    def test_address_query_process_errors_are_reported(self):
        for error in (FileNotFoundError("wsl"), TRANSPORT.subprocess.TimeoutExpired("ip", 25)):
            with self.subTest(error=error):
                server = self.server(wsl_source_ip="192.168.201.2")
                with patch.object(TRANSPORT.subprocess, "run", side_effect=error), \
                        self.assertRaises(TRANSPORT.TransportError):
                    server._wsl_ssh_base(Mock())

    def test_native_commands_are_not_bound_or_dependent_on_wsl(self):
        server = self.server(wsl_source_ip="192.168.201.2")
        with patch.object(TRANSPORT.os.path, "isfile", return_value=False), \
                patch.object(TRANSPORT.subprocess, "run") as run:
            self.assertEqual(server.ssh_base(), ["ssh", *TRANSPORT.SSH_OPTIONS, "opsi@server"])
            self.assertEqual(server.scp_base(), ["scp", *TRANSPORT.SSH_OPTIONS])
        run.assert_not_called()

    def test_sync_uses_bound_ssh_and_quotes_key_path(self):
        server = self.server(wsl_source_ip="192.168.201.2")
        with patch.object(server, "_wsl_identity", return_value="/home/user/key with spaces"), \
                patch.object(TRANSPORT.subprocess, "run", return_value=self.addresses()), \
                patch.object(TRANSPORT, "to_wsl_path", side_effect=lambda path: "/mapped"), \
                patch.object(TRANSPORT, "run") as run:
            server._sync_up_rsync(Mock(), {})
        command = run.call_args.args[0]
        args = shlex.split(command[command.index("-e", 2) + 1])
        self.assertEqual(args.count("-b"), 1)
        self.assertEqual(args[args.index("-b") + 1], "192.168.201.2")
        self.assertEqual(args[args.index("-i") + 1], "/home/user/key with spaces")


class WslConnectionTest(unittest.TestCase):
    def server(self):
        return TRANSPORT.Server({"server": {
            "host": "server", "user": "opsi", "remote_path": "/repo",
        }}, mode="rsync")

    def test_connection_uses_wsl_without_preparing_or_copying_key(self):
        server = self.server()
        with patch.object(server, "_wsl_ssh_base", return_value=["ssh", "-b", "192.168.201.2"]) as base, \
                patch.object(TRANSPORT, "run") as run:
            self.assertTrue(server.test_wsl(log=Mock()))
        self.assertFalse(base.call_args.kwargs["prepare_identity"])
        command = run.call_args.args[0]
        self.assertEqual(command[:5], ["wsl", "-e", "ssh", "-b", "192.168.201.2"])
        self.assertEqual(command[-2], "opsi@server")
        self.assertIn("command -v rsync", command[-1])
        self.assertNotIn("mkdir", command[-1])
        self.assertEqual(run.call_args_list[0].args[0], ["wsl", "-e", "rsync", "--version"])

    def test_missing_local_rsync_prevents_connection_attempt(self):
        server = self.server()
        with patch.object(server, "_wsl_ssh_base") as base, \
                patch.object(TRANSPORT, "run", side_effect=TRANSPORT.TransportError("rsync missing")):
            with self.assertRaises(TRANSPORT.TransportError):
                server.test_wsl(log=Mock())
        base.assert_not_called()

    def test_disabled_key_copy_keeps_existing_mounted_key_behavior(self):
        server = self.server()
        server.wsl_key_copy = False
        with patch.object(TRANSPORT.os.path, "isfile", return_value=True), \
                patch.object(TRANSPORT, "to_wsl_path", return_value="/mounted/key") as convert, \
                patch.object(TRANSPORT.subprocess, "run") as run:
            self.assertEqual(server._wsl_identity(Mock(), prepare=False), "/mounted/key")
        convert.assert_called_once_with(server.identity)
        run.assert_not_called()

    def test_connection_failure_is_not_reported_as_success(self):
        server = self.server()
        with patch.object(server, "_wsl_ssh_base", return_value=["ssh"]), \
                patch.object(TRANSPORT, "run", side_effect=TRANSPORT.TransportError("route")):
            with self.assertRaises(TRANSPORT.TransportError):
                server.test_wsl(log=Mock())

    def test_failed_wsl_ssh_or_missing_remote_rsync_is_reported(self):
        server = self.server()
        with patch.object(server, "_wsl_ssh_base", return_value=["ssh"]), \
                patch.object(TRANSPORT, "run", side_effect=[
                    (0, "local rsync"), TRANSPORT.TransportError("remote failed")]):
            with self.assertRaisesRegex(TRANSPORT.TransportError, "remote failed"):
                server.test_wsl(log=Mock())

    def test_existing_wsl_key_is_used_without_reading_or_copying_it(self):
        server = self.server()
        responses = [
            types.SimpleNamespace(returncode=0, stdout="/home/user\n", stderr=""),
            types.SimpleNamespace(returncode=0, stdout="", stderr=""),
        ]
        with patch.object(TRANSPORT.os.path, "isfile", return_value=True), \
                patch.object(TRANSPORT.subprocess, "run", side_effect=responses) as run, \
                patch("builtins.open") as opened:
            path = server._wsl_identity(Mock(), prepare=False)
        self.assertEqual(path, "/home/user/.ssh/opsi-framework-" + os.path.basename(server.identity))
        self.assertEqual(run.call_args.args[0], ["wsl", "-e", "test", "-r", path])
        opened.assert_not_called()

    def test_missing_wsl_key_is_reported_without_copying_it(self):
        server = self.server()
        responses = [
            types.SimpleNamespace(returncode=0, stdout="/home/user\n", stderr=""),
            types.SimpleNamespace(returncode=1, stdout="", stderr=""),
        ]
        with patch.object(TRANSPORT.os.path, "isfile", return_value=True), \
                patch.object(TRANSPORT.subprocess, "run", side_effect=responses), \
                patch("builtins.open") as opened:
            with self.assertRaisesRegex(TRANSPORT.TransportError, "WSL"):
                server._wsl_identity(Mock(), prepare=False)
        opened.assert_not_called()


if __name__ == '__main__':
    unittest.main()