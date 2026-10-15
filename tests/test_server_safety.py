import contextlib
import io
import json
import os
import tempfile
import tarfile
import types
import unittest
from unittest.mock import patch

from test_depot_list import MODULE as DEPOT
from test_depot_list import RUNNER
from test_product_remove import PR
import test_transport_bundle as bundles

TRANSPORT = bundles.TRANSPORT


class ServerSafetyTest(unittest.TestCase):
    def test_unpack_rejects_windows_path_components_before_open(self):
        stream = bundles.PackagesUnpackTest.stream([
            ("build/demo/..\\outside.opsi", "x"),
            ("build/demo/C:outside.opsi", "x"),
        ])
        with patch("builtins.open") as opened:
            self.assertEqual(TRANSPORT.unpack_packages(stream, "fake-destination"), {})
        opened.assert_not_called()

    def test_work_and_recovery_directories_are_not_uploaded(self):
        filter_ = TRANSPORT._repo_filter(set())
        for prefix in TRANSPORT.WORK_PREFIXES:
            self.assertIsNone(filter_(tarfile.TarInfo("products/" + prefix + "example.previous/product.toml")))
        self.assertIsNotNone(filter_(tarfile.TarInfo(TRANSPORT.TOOL_STAMP)))
        args = TRANSPORT.rsync_command("/source", "/stamp", "u@h", "/repo", "ssh")
        for prefix in TRANSPORT.WORK_PREFIXES:
            self.assertIn(prefix + "*", args)

    def test_rsync_excludes_secret_configuration(self):
        args = TRANSPORT.rsync_command("/source", "/stamp", "u@h", "/repo", "ssh")
        self.assertIn("/bin/win/config.toml", args)

    def test_cleanup_rejects_invalid_id_before_server_call(self):
        for value in ("../products", "..", "-option", "a/b", "a\\b"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                RUNNER.server_cleanup_command(value, "/srv/repo")

    def test_cleanup_does_not_force_success_and_quotes_paths(self):
        with patch.object(RUNNER.status, "product_prefix", return_value="pre_"):
            command = RUNNER.server_cleanup_command("paint.net", "/srv/opsi $data")
        self.assertNotIn("done; true", command)
        self.assertIn("'/srv/opsi $data/build/paint.net'", command)

    def test_remove_accepts_regular_ids(self):
        for value in ("paint.net", "a_b", "a-b"):
            self.assertTrue(PR.is_valid_product_id(value), value)

    def test_client_error_object_is_not_zero_clients(self):
        result = types.SimpleNamespace(returncode=0, stdout='{"error":{"message":"failed"}}', stderr="")
        with patch.object(PR.shutil, "which", return_value="fake-cli"), \
                patch.object(PR.subprocess, "run", return_value=result):
            _, _, problem = PR.clients_with_product("pre_demo")
        self.assertTrue(problem)

    def test_remove_permission_failure_is_reported(self):
        finding = {"product": "demo", "opsi_id": "pre_demo", "in_depot": False,
                   "entries": [{"kind": "quelle", "path": "fake-product"}]}
        output = io.StringIO()
        with patch.object(PR, "inventory", return_value=finding), \
                patch.object(PR, "clients_with_product", return_value=(0, [], "")), \
                patch.object(PR.os.path, "isdir", return_value=True), \
                patch.object(PR.os.path, "islink", return_value=False), \
                patch.object(PR.shutil, "rmtree", side_effect=PermissionError("denied")), \
                contextlib.redirect_stdout(output):
            code = PR.main(["remove", "--remove", "fake-repo", "fake-depot", "pre_", "demo", "--files"])
        self.assertNotEqual(code, 0)
        self.assertTrue(json.loads(output.getvalue()).get("error"))

    def test_empty_depot_is_success(self):
        output = io.StringIO()
        with patch.object(DEPOT, "read_opsi_cli_package_list", return_value=([], "")), \
                patch.object(DEPOT, "fill_package_times", side_effect=lambda data, path: data), \
                patch.object(DEPOT, "read_home", return_value=[]), contextlib.redirect_stdout(output):
            code = DEPOT.main(["depot-list", "/depot", "pre_"])
        self.assertEqual(code, 0)
        self.assertNotIn("error", json.loads(output.getvalue()))

    def test_only_configured_depot_is_scanned(self):
        result = types.SimpleNamespace(
            returncode=0, stdout='[{"id":"pre_demo","productVersion":"1","packageVersion":"1"}]',
            stderr="")
        output, scanned = io.StringIO(), []
        with patch.object(DEPOT.shutil, "which", return_value="fake-cli"), \
                patch.object(DEPOT.subprocess, "run", return_value=result), \
                patch.object(DEPOT, "fill_package_times", side_effect=lambda data, path: scanned.append(path) or data), \
                patch.object(DEPOT, "read_home", return_value=[]), contextlib.redirect_stdout(output):
            self.assertEqual(DEPOT.main(["depot-list", "/custom-depot", "pre_"]), 0)
        self.assertEqual(scanned, ["/custom-depot"])

    def test_timestamp_failure_is_warning_not_loss_of_versions(self):
        output = io.StringIO()
        with patch.object(DEPOT, "read_opsi_cli_package_list", return_value=([{"id": "pre_demo"}], "")), \
                patch.object(DEPOT, "fill_package_times", side_effect=PermissionError("denied")), \
                patch.object(DEPOT, "read_home", return_value=[]), contextlib.redirect_stdout(output):
            self.assertEqual(DEPOT.main(["depot-list", "/depot", "pre_"]), 0)
        data = json.loads(output.getvalue())
        self.assertEqual(data["products"], [{"id": "pre_demo"}])
        self.assertTrue(data["warnings"])

    def test_json_without_error_does_not_hide_failed_server_exit(self):
        server = TRANSPORT.Server.__new__(TRANSPORT.Server)
        with self.assertRaises(TRANSPORT.TransportError):
            server._remove_response('{"products":[]}', 23)

    def test_failed_ssh_retrieval_preserves_previous_package(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "pre_demo_1.0-1.opsi")
            with open(path, "wb") as handle:
                handle.write(b"old")
            proc = types.SimpleNamespace(
                stdout=bundles.PackagesUnpackTest.stream([("build/demo/pre_demo_1.0-1.opsi", "new")]),
                returncode=23, wait=lambda: 23, kill=lambda: None)
            server = TRANSPORT.Server.__new__(TRANSPORT.Server)
            server.remote = "/repo"
            server.ssh_base = lambda: ["fake-ssh"]
            with patch.object(TRANSPORT.subprocess, "Popen", return_value=proc):
                with self.assertRaises(TRANSPORT.TransportError):
                    server.fetch_packages_many(["demo"], folder, log=lambda text: None)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), b"old")

    def test_retrieval_commit_and_recovery_failures_keep_previous_data(self):
        for recovery_fails in (False, True):
            with self.subTest(recovery_fails=recovery_fails), tempfile.TemporaryDirectory() as folder:
                name = "pre_demo_1.0-1.opsi"
                path = os.path.join(folder, name)
                with open(path, "wb") as handle:
                    handle.write(b"old")
                proc = types.SimpleNamespace(
                    stdout=bundles.PackagesUnpackTest.stream([("build/demo/" + name, "new")]),
                    returncode=0, wait=lambda: 0, kill=lambda: None)
                server = TRANSPORT.Server.__new__(TRANSPORT.Server)
                server.remote = "/repo"
                server.ssh_base = lambda: ["fake-ssh"]
                replace = os.replace

                def fail_replace(source, target):
                    restoring = os.path.dirname(source).endswith(".previous")
                    if target == path and (not restoring or recovery_fails):
                        raise PermissionError("commit or recovery")
                    return replace(source, target)

                expected = TRANSPORT.TransportError if recovery_fails else PermissionError
                with patch.object(TRANSPORT.subprocess, "Popen", return_value=proc), \
                        patch.object(TRANSPORT.os, "replace", side_effect=fail_replace):
                    with self.assertRaises(expected):
                        server.fetch_packages_many(["demo"], folder, log=lambda text: None)
                if recovery_fails:
                    backups = [os.path.join(folder, entry) for entry in os.listdir(folder)
                               if entry.endswith(".previous")]
                    self.assertEqual(len(backups), 1)
                    path = os.path.join(backups[0], name)
                with open(path, "rb") as handle:
                    self.assertEqual(handle.read(), b"old")

    def test_retrieve_requires_opsi_not_just_checksum(self):
        runner = RUNNER.Runner(log=lambda text: None)
        runner._config = {}
        runner._server = types.SimpleNamespace(fetch_packages_many=lambda *args, **kw: {"demo": ["a.opsi.md5"]})
        self.assertEqual(runner.step_retrieve(["demo"]), [])
