import ast
import os
import queue
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import Mock, patch

from test_review import REVIEW

import ofwhttp
import panel_widgets
import panel_table
import panel_dist
from test_depot_list import RUNNER


class PanelSafetyTest(unittest.TestCase):
    def functions(self, names, namespace, filename="opsi_panel.py"):
        path = os.path.join(os.path.dirname(REVIEW.__file__), filename)
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        nodes = [node for node in ast.walk(tree)
                 if isinstance(node, ast.FunctionDef) and node.name in names]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), path, "exec"), namespace)
        return namespace

    def test_only_owner_can_finish_and_new_task_cannot_replace_owner(self):
        busy = Mock()
        namespace = self.functions({"begin_task", "finish_task"}, {
            "state": {"busy": False, "owner": None},
            "busy": busy, "emit": Mock(), "refresh_tree": Mock(),
            "refresh_buttons": Mock(),
        })
        owner = namespace["begin_task"]("Test")
        self.assertIsNotNone(owner)
        self.assertIsNone(namespace["begin_task"]("Anderer Auftrag"))
        self.assertFalse(namespace["finish_task"](object(), "Fremd"))
        self.assertIs(namespace["state"]["owner"], owner)
        self.assertTrue(namespace["finish_task"](owner, "Fertig"))
        next_owner = namespace["begin_task"]("Naechster Auftrag")
        self.assertFalse(namespace["finish_task"](owner, "Spaet"))
        self.assertIs(namespace["state"]["owner"], next_owner)
        namespace["refresh_tree"].assert_called_once()

    def test_done_message_passes_owner_not_just_status_text(self):
        messages = queue.Queue()
        owner = object()
        messages.put(("done", owner, "Fertig"))
        messages.put(("done", "Ohne Kennung"))
        finish = Mock()
        namespace = self.functions({"drain_messages"}, {
            "queue": queue, "messages": messages, "finish_task": finish,
            "emit": Mock(),
        })
        namespace["drain_messages"]()
        finish.assert_called_once_with(owner, "Fertig")
        namespace["emit"].assert_called_once()

    def test_failed_or_cancelled_server_job_refreshes_or_invalidates_cache(self):
        for cancelled in (False, True):
            with self.subTest(cancelled=cancelled):
                runner = types.SimpleNamespace(
                    stop_flag=threading.Event(), server_may_have_changed=True,
                    run=Mock(return_value=([], ["demo"])))
                if cancelled:
                    runner.stop_flag.set()
                namespace = self.functions({"start"}, {
                    "state": {"busy": False, "worker": None},
                    "messagebox": Mock(), "runner_mod": types.SimpleNamespace(
                        Runner=Mock(return_value=runner),
                        display_step_label=RUNNER.display_step_label,
                        server_sync_needed=RUNNER.server_sync_needed),
                    "bump_var": Mock(), "prop_var": Mock(), "stop_var": Mock(),
                    "begin_task": Mock(return_value=object()), "emit": Mock(),
                    "review_request": Mock(), "logfile": Mock(),
                    "env": types.SimpleNamespace(start=lambda owner, work: work()),
                    "fetch_server_status": Mock(), "mark_server_unknown": Mock(),
                })
                namespace["start"](["publish"], products=["demo"])
                if cancelled:
                    namespace["mark_server_unknown"].assert_called_once()
                    namespace["fetch_server_status"].assert_not_called()
                else:
                    namespace["fetch_server_status"].assert_called_once()
                    namespace["mark_server_unknown"].assert_not_called()

    def test_closed_download_dialog_keeps_owner_until_result_is_consumed(self):
        owner = object()
        env = types.SimpleNamespace(begin=Mock(return_value=owner), finish=Mock(),
                                    emit=Mock(), root=Mock())
        state = {"timer": None, "pending": False}
        task = panel_widgets.DialogTask(env, Mock(), [])
        window = Mock()
        namespace = self.functions({"close"}, {
            "task": task, "env": env,
            "task_state": state, "window": window,
        }, filename="panel_downloadurl.py")
        with patch.object(threading, "Thread", side_effect=lambda target, **kw:
                          types.SimpleNamespace(start=target)):
            task.run(lambda: "result", Mock(), "Test")
        poll = env.root.after.call_args.args[1]
        namespace["close"]()
        env.finish.assert_not_called()
        env.root.after_cancel.assert_not_called()
        poll()
        env.finish.assert_called_once_with(owner)

    def test_worker_failure_and_start_failure_release_exact_owner(self):
        for start_failure in (False, True):
            with self.subTest(start_failure=start_failure):
                messages = queue.Queue()
                finish = Mock()
                env = panel_widgets.Env(None, Mock(), Mock(), finish, messages,
                                        Mock(), Mock(), Mock(), Mock())
                owner = object()
                work = Mock(side_effect=ValueError("Arbeit fehlgeschlagen"))
                if start_failure:
                    with patch.object(threading.Thread, "start", side_effect=RuntimeError("Thread")):
                        with self.assertRaises(RuntimeError):
                            env.start(owner, work)
                    finish.assert_called_once_with(owner, "Bereit.")
                    work.assert_not_called()
                else:
                    thread = env.start(owner, work)
                    thread.join(5)
                    self.assertFalse(thread.is_alive())
                    self.assertEqual(messages.get_nowait(), ("done", owner, "Bereit."))
                    env.emit.assert_called_once()

    def test_failed_refresh_preserves_ids_but_invalidates_old_versions(self):
        table = panel_table.ProductTable.__new__(panel_table.ProductTable)
        table.server = {"demo": {"id": "demo", "version": "1", "package_version": "2"}}
        table.home = {"demo": {"id": "demo", "version": "3", "built": "3-1"}}
        table.queried = True
        table.invalidate_server_status()
        self.assertEqual(table.server["demo"]["version"], "")
        self.assertEqual(table.home["demo"]["version"], "")
        self.assertIsNone(table.home["demo"]["built"])
        self.assertFalse(table.queried)

    def test_callback_failure_preserves_polling_and_worker_release(self):
        messages = queue.Queue()
        event = threading.Event()
        box = {}
        messages.put(("review", {}, event, box))
        root = types.SimpleNamespace(after=Mock(), report_callback_exception=Mock())
        namespace = self.functions({"drain", "drain_messages"}, {
            "queue": queue, "messages": messages, "root": root, "sys": sys,
            "panel_review": types.SimpleNamespace(show_review=Mock(side_effect=ValueError("dialog"))),
            "log_view": Mock(),
        })
        try:
            namespace["drain"]()
        except ValueError:
            pass
        self.assertTrue(event.is_set())
        self.assertIsInstance(box.get("error"), ValueError)
        root.after.assert_called_once_with(120, namespace["drain"])
        root.report_callback_exception.assert_called_once()

    def test_review_request_propagates_dialog_error_instead_of_skipping(self):
        error = ValueError("dialog")
        event = Mock()

        def answer(message):
            message[3]["error"] = error

        namespace = self.functions({"review_request"}, {
            "threading": types.SimpleNamespace(Event=Mock(return_value=event)),
            "messages": types.SimpleNamespace(put=Mock(side_effect=answer)),
        })
        with self.assertRaisesRegex(ValueError, "dialog"):
            namespace["review_request"]({})
        event.wait.assert_called_once()

    def test_address_dialogs_do_not_start_while_busy(self):
        for name, module_name, method in (
                ("do_check_url", "panel_checkurl", "show_check_url"),
                ("do_download_url", "panel_downloadurl", "show_download_url")):
            with self.subTest(name=name):
                dialog = Mock()
                namespace = self.functions({name}, {
                    "state": {"busy": True}, "env": object(), "emit": Mock(),
                    module_name: types.SimpleNamespace(**{method: dialog}),
                })
                namespace[name]()
                dialog.assert_not_called()

    def test_dist_cleanup_uses_configured_directory_and_respects_preview(self):
        for confirmed in (False, True):
            with self.subTest(confirmed=confirmed), tempfile.TemporaryDirectory() as dist:
                for name in ("foo_1.0-1.opsi", "foo_2.0-1.opsi"):
                    with open(os.path.join(dist, name), "wb") as handle:
                        handle.write(b"package")
                previews = []
                namespace = self.functions({"do_dist_cleanup"}, {
                    "begin_task": Mock(return_value=object()),
                    "state": {"cancelled": False},
                    "env": types.SimpleNamespace(start=lambda owner, work: work()),
                    "logfile": Mock(), "emit": Mock(),
                    "ofwhttp": types.SimpleNamespace(load_config=lambda: {
                        "local": {"dist_dir": dist}}),
                    "status": types.SimpleNamespace(dist_directory=lambda cfg:
                                                    cfg["local"]["dist_dir"]),
                    "panel_dist": panel_dist,
                    "dist_request": lambda plan: previews.append(plan) or confirmed,
                })
                namespace["do_dist_cleanup"]()
                self.assertEqual(len(previews), 1)
                self.assertEqual(os.path.exists(os.path.join(dist, "foo_1.0-1.opsi")),
                                 not confirmed)
                self.assertTrue(os.path.exists(os.path.join(dist, "foo_2.0-1.opsi")))

    def test_dist_preview_failure_releases_worker_and_is_propagated(self):
        messages = queue.Queue()
        event = threading.Event()
        box = {}
        messages.put(("dist_preview", object(), event, box))
        namespace = self.functions({"drain_messages"}, {
            "queue": queue, "messages": messages, "root": Mock(),
            "panel_dist": types.SimpleNamespace(
                show_preview=Mock(side_effect=ValueError("Vorschau"))),
        })
        with self.assertRaisesRegex(ValueError, "Vorschau"):
            namespace["drain_messages"]()
        self.assertTrue(event.is_set())
        self.assertIsInstance(box.get("error"), ValueError)

    def connection_test(self, mode, native_error=None, wsl_error=None, cancelled=False,
                        config=None):
        server = types.SimpleNamespace(
            mode=mode, target="opsi@server",
            test=Mock(side_effect=native_error), test_wsl=Mock(side_effect=wsl_error))
        http = types.SimpleNamespace(
            load_config=Mock(return_value={} if config is None else config),
            resolve_proxy=Mock(return_value="direct"),
            resolve_final_url=Mock())
        emit = Mock()
        owner = object()
        env = types.SimpleNamespace(start=Mock(side_effect=lambda owner, work: work()))
        namespace = self.functions({"do_test"}, {
            "begin_task": Mock(return_value=owner), "state": {"cancelled": cancelled},
            "env": env, "emit": emit, "logfile": Mock(), "ofwhttp": http,
            "runner_mod": types.SimpleNamespace(Runner=Mock(
                return_value=types.SimpleNamespace(server=Mock(return_value=server)))),
        })
        namespace["do_test"]()
        return server, http, [call.args[0] for call in emit.call_args_list]

    INTERNET_ON = {"proxy": {"internet_test": True}}

    def test_connection_checks_wsl_separately_for_rsync(self):
        server, http, lines = self.connection_test("rsync", config=self.INTERNET_ON)
        server.test.assert_called_once()
        server.test_wsl.assert_called_once()
        http.resolve_final_url.assert_called_once()
        self.assertTrue(any("[2/3]" in line and "WSL" in line for line in lines))
        self.assertTrue(any("[3/3]" in line for line in lines))

    def test_connection_does_not_require_wsl_for_archive_mode(self):
        server, http, lines = self.connection_test("scp", config=self.INTERNET_ON)
        server.test.assert_called_once()
        server.test_wsl.assert_not_called()
        http.resolve_final_url.assert_called_once()
        self.assertFalse(any("WSL" in line for line in lines))
        self.assertTrue(any("[2/2] Internetzugang" in line for line in lines))

    def test_internet_test_is_off_by_default(self):
        for mode, steps in (("scp", "[1/1]"), ("rsync", "[2/2]")):
            with self.subTest(mode=mode):
                server, http, lines = self.connection_test(mode)
                server.test.assert_called_once()
                http.resolve_final_url.assert_not_called()
                self.assertFalse(any("Internet" in line for line in lines))
                self.assertTrue(any(steps in line for line in lines))

    def test_internet_test_needs_a_real_boolean(self):
        _server, http, lines = self.connection_test(
            "scp", config={"proxy": {"internet_test": "true"}})
        http.resolve_final_url.assert_not_called()
        self.assertTrue(any("internet_test muss true oder false" in line for line in lines))

    def test_wsl_connection_failure_is_visible_and_does_not_hide_native_result(self):
        server, http, lines = self.connection_test("rsync", wsl_error=ValueError("source unavailable"),
                                                  config=self.INTERNET_ON)
        server.test.assert_called_once()
        self.assertTrue(any("WSL" in line and "FEHLER" in line for line in lines))
        self.assertFalse(any("WSL-SSH/rsync: in Ordnung" in line for line in lines))
        http.resolve_final_url.assert_called_once()

    def test_native_failure_does_not_skip_independent_wsl_check(self):
        server, _, _ = self.connection_test("rsync", native_error=ValueError("native failed"))
        server.test_wsl.assert_called_once()

    def test_cancelled_connection_check_does_not_start_wsl_or_internet(self):
        server, http, _ = self.connection_test("rsync", cancelled=True,
                                                config=self.INTERNET_ON)
        server.test_wsl.assert_not_called()
        http.resolve_final_url.assert_not_called()


class ConfigProxySafetyTest(unittest.TestCase):
    def test_configured_no_proxy_without_environment_mutation_or_network(self):
        cfg = {"proxy": {"https": "http://proxy.example.invalid:8080",
                         "no_proxy": "internal.example.invalid"}}
        for host, expected in (("internal.example.invalid", "internal.example.invalid"),
                               ("external.example.invalid", "proxy.example.invalid:8080")):
            with self.subTest(host=host), patch.object(ofwhttp.urllib.request, "proxy_bypass", return_value=False):
                before = dict(os.environ)
                handler = ofwhttp.resolve_proxy(cfg).handlers[0]
                request = ofwhttp.urllib.request.Request("https://" + host + "/")
                handler.https_open(request)
                self.assertEqual(request.host, expected)
                self.assertEqual(dict(os.environ), before)
