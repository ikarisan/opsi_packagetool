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
        key = ["-i", server.identity]
        with patch.object(server, "require_usable_key"), \
                patch.object(TRANSPORT.subprocess, "run") as run:
            self.assertEqual(server.ssh_base(), ["ssh", *TRANSPORT.SSH_OPTIONS, *key, "opsi@server"])
            self.assertEqual(server.scp_base(), ["scp", *TRANSPORT.SSH_OPTIONS, *key])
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


# Meldungen von ssh-keygen -y -P "" -f <schluessel>, wie sie OpenSSH
# tatsaechlich ausgibt: OpenSSH fuer Windows 9.5 (Rechte per ACL) und
# OpenSSH unter Linux (Rechte als Oktalwert).
WINDOWS_TOO_OPEN = (
    "Bad permissions. Try removing permissions for user: "
    "VORDEFINIERT\\\\Benutzer (S-1-5-32-545) on file C:/Users/u/.ssh/k.\n"
    "@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@\n"
    "@         WARNING: UNPROTECTED PRIVATE KEY FILE!          @\n"
    "@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@\n"
    "Permissions for 'C:\\\\Users\\\\u\\\\.ssh\\\\k' are too open.\n"
    "It is required that your private key files are NOT accessible by others.\n"
    "This private key will be ignored.\n"
    'Load key "C:\\\\Users\\\\u\\\\.ssh\\\\k": bad permissions')
LINUX_TOO_OPEN = (
    "Permissions 0744 for 'opsi_paketbau' are too open.\n"
    "It is recommended that your private key files are NOT accessible by others.\n"
    "This private key will be ignored.\n"
    "bad permissions: ignore key: opsi_paketbau")
WITH_PASSPHRASE = ('Load key "C:\\\\Users\\\\u\\\\.ssh\\\\k": incorrect passphrase '
                   'supplied to decrypt private key')


class KeyProblemTest(unittest.TestCase):
    def server(self):
        return TRANSPORT.Server({"server": {
            "host": "server", "user": "opsi", "remote_path": "/repo",
            "identity_file": __file__}}, mode="scp")

    def check(self, returncode, stderr):
        result = types.SimpleNamespace(returncode=returncode,
                                       stderr=stderr.encode("utf-8"))
        with patch.object(TRANSPORT.subprocess, "run", return_value=result):
            return self.server().key_problem_hint()

    def test_zu_offene_rechte_sind_keine_passphrase(self):
        for output in (WINDOWS_TOO_OPEN, LINUX_TOO_OPEN):
            with self.subTest(output=output[:30]):
                self.assertEqual(TRANSPORT.classify_key_check(255, output),
                                 TRANSPORT.KEY_PERMISSIONS)
                hint = self.check(255, output)
                self.assertIn("zu offene Rechte", hint)
                self.assertNotIn("Passphrase geschuetzt", hint)

    def test_windows_meldung_nennt_das_konto_und_icacls(self):
        with patch.object(TRANSPORT.sys, "platform", "win32"):
            hint = self.check(255, WINDOWS_TOO_OPEN)
        self.assertIn("S-1-5-32-545", hint)
        self.assertIn("/inheritance:r /grant:r", hint)

    def test_passphrase_wird_weiter_erkannt(self):
        self.assertEqual(TRANSPORT.classify_key_check(255, WITH_PASSPHRASE),
                         TRANSPORT.KEY_ENCRYPTED)
        self.assertIn("Passphrase geschuetzt", self.check(255, WITH_PASSPHRASE))

    def test_lesbarer_schluessel_ohne_meldung(self):
        self.assertEqual(TRANSPORT.classify_key_check(0, ""), TRANSPORT.KEY_OK)
        self.assertEqual(self.check(0, ""), "")

    def test_sonstiger_fehler_zeigt_die_meldung_statt_passphrase(self):
        output = 'Load key "k": invalid format'
        self.assertEqual(TRANSPORT.classify_key_check(255, output),
                         TRANSPORT.KEY_UNREADABLE)
        hint = self.check(255, output)
        self.assertIn("invalid format", hint)
        self.assertNotIn("Passphrase geschuetzt", hint)

    def test_verbindungstest_bricht_mit_rechtehinweis_ab(self):
        result = types.SimpleNamespace(returncode=255,
                                       stderr=LINUX_TOO_OPEN.encode("utf-8"))
        with patch.object(TRANSPORT.subprocess, "run", return_value=result), \
                patch.object(TRANSPORT, "run") as ssh_call:
            with self.assertRaisesRegex(TRANSPORT.TransportError, "zu offene Rechte"):
                self.server().test(log=lambda _line: None)
        ssh_call.assert_not_called()

    def test_jede_ssh_aktion_prueft_den_schluessel_vorher(self):
        bad = types.SimpleNamespace(returncode=255,
                                    stderr=WINDOWS_TOO_OPEN.encode("utf-8"))
        for build in ("ssh_base", "scp_base"):
            with self.subTest(build=build), \
                    patch.object(TRANSPORT.subprocess, "run", return_value=bad):
                with self.assertRaisesRegex(TRANSPORT.TransportError, "zu offene Rechte"):
                    getattr(self.server(), build)()

    def test_erfolg_wird_gemerkt_fehler_nicht(self):
        bad = types.SimpleNamespace(returncode=255,
                                    stderr=LINUX_TOO_OPEN.encode("utf-8"))
        good = types.SimpleNamespace(returncode=0, stderr=b"")
        server = self.server()
        with patch.object(TRANSPORT.subprocess, "run", side_effect=[bad, good]) as keygen:
            with self.assertRaises(TRANSPORT.TransportError):
                server.ssh_base()
            server.ssh_base()       # Rechte inzwischen behoben
            server.scp_base()       # ohne erneuten Aufruf von ssh-keygen
        self.assertEqual(keygen.call_count, 2)

    def test_fehlende_schluesseldatei_ist_ein_fehler_statt_ssh_ohne_i(self):
        server = TRANSPORT.Server({"server": {
            "host": "server", "user": "opsi", "remote_path": "/repo",
            "identity_file": __file__ + ".gibt-es-nicht"}}, mode="scp")
        for build in ("ssh_base", "scp_base"):
            with self.subTest(build=build), \
                    patch.object(TRANSPORT.subprocess, "run") as keygen:
                with self.assertRaisesRegex(TRANSPORT.KeyProblem, "identity_file"):
                    getattr(server, build)()
                keygen.assert_not_called()

    def test_fehlermeldung_nennt_die_letzte_ausgabe(self):
        proc = Mock(returncode=255, stdout=iter(
            ["Authorized users only.\n", "adminuser@host: Permission denied (publickey).\n"]))
        with patch.object(TRANSPORT.subprocess, "Popen", return_value=proc):
            with self.assertRaisesRegex(TRANSPORT.TransportError,
                                        r"255(.|\n)*Permission denied \(publickey\)"):
                TRANSPORT.run(["ssh", "x"], log=lambda _line: None)

    def test_schluesselbefehl_erzeugt_ecdsa_521(self):
        command, note = self.server().keygen_hint().splitlines()
        self.assertIn("-t ecdsa -a 1000 -b 521", command)
        # Windows PowerShell 5.1 - und der Hinweis fuer PowerShell 7, wo
        # dieselbe Schreibweise still die Passphrase "" setzen wuerde.
        self.assertTrue(command.endswith("-N '\"\"'"))
        self.assertIn('PowerShell 7 und cmd -N ""', note)


class ReadToolManifestTest(unittest.TestCase):
    """Server.read_tool_manifest: was ein Fehler von ssh von "kein Merkzettel" trennt."""

    def server(self):
        return TRANSPORT.Server({"server": {
            "host": "server", "user": "opsi", "remote_path": "/repo"}}, mode="scp")

    def read(self, code, output):
        server = self.server()
        with patch.object(server, "ssh", return_value=(code, output)):
            return server.read_tool_manifest()

    def test_liest_die_json_zeile_trotz_anmeldemeldung(self):
        self.assertEqual(self.read(0, 'Willkommen\n{"bin/a.py": "1"}'),
                         {"bin/a.py": "1"})

    def test_fehlende_datei_heisst_leer(self):
        # cat endet mit 1: der Server ist da, nur ohne Merkzettel.
        self.assertEqual(self.read(1, ""), {})

    def test_gescheitertes_ssh_ist_ein_fehler_und_kein_leerer_merkzettel(self):
        # Sonst folgte eine zweite Verbindung, bei einem nicht erreichbaren
        # Server noch einmal der ConnectTimeout.
        with self.assertRaisesRegex(
                TRANSPORT.TransportError,
                r"Keine SSH-Verbindung zu opsi@server(.|\n)*No route to host"):
            self.read(255, "ssh: connect to host server port 22: No route to host")


if __name__ == '__main__':
    unittest.main()