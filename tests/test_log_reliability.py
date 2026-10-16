import datetime
import ast
import errno
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import Mock, patch

from test_logfile import LOGFILE, RUNNER, _load
import test_panel_safety as safety

WIDGETS = _load("panel_widgets", "panel_widgets.py")


class FailingHandle:
    def __init__(self, handle, operation):
        self.handle = handle
        self.operation = operation

    @property
    def closed(self):
        return self.handle.closed

    def write(self, text):
        if self.operation == "write":
            raise OSError("synthetic write failure")
        return self.handle.write(text)

    def flush(self):
        if self.operation == "flush":
            raise OSError("synthetic flush failure")
        return self.handle.flush()

    def close(self):
        self.handle.close()
        if self.operation == "close":
            raise OSError("synthetic close failure")


class LogFailureTest(unittest.TestCase):
    def setUp(self):
        LOGFILE.close()
        LOGFILE.take_notices()
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.addCleanup(LOGFILE.take_notices)
        self.addCleanup(LOGFILE.close)

    def test_first_flush_failure_does_not_return_healthy_session_or_retry(self):
        original = LOGFILE.Session

        def create(path, handle, version):
            return original(path, FailingHandle(handle, "flush"), version)

        with patch.object(LOGFILE, "Session", side_effect=create) as factory:
            self.assertIsNone(LOGFILE.open_session(directory=self.directory))
            self.assertIsNone(LOGFILE.open_session(directory=self.directory))
            factory.assert_called_once()
        notices = LOGFILE.take_notices()
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0].operation, "Flush")
        self.assertEqual(LOGFILE.session().state, "failed")

    def test_open_failure_reports_target_and_reason_exactly_once(self):
        target = Path(self.directory) / "not-a-directory"
        target.write_text("sentinel", encoding="utf-8")
        self.assertIsNone(LOGFILE.open_session(directory=str(target)))
        self.assertIsNone(LOGFILE.open_session(directory=str(target)))
        output = io.StringIO()
        LOGFILE.report_notices(output)
        LOGFILE.report_notices(output)
        self.assertEqual(output.getvalue().count("WARNUNG:"), 1)
        self.assertIn(str(target), output.getvalue())
        self.assertIn("Oeffnen", output.getvalue())
        self.assertIn("Schreibrechte", output.getvalue())

    def test_late_write_flush_and_close_failures_are_observable_without_raising(self):
        for operation in ("write", "flush", "close"):
            with self.subTest(operation=operation):
                session = LOGFILE.open_session(directory=self.directory)
                handle = FailingHandle(session._handle, operation)
                session._handle = handle
                if operation == "close":
                    self.assertFalse(session.close())
                else:
                    self.assertFalse(session.write("first failed message"))
                    self.assertFalse(session.write("second failed message"))
                self.assertEqual(session.state, "failed")
                notices = LOGFILE.take_notices()
                self.assertEqual(len(notices), 1)
                self.assertIn("synthetic", notices[0].reason)
                self.assertEqual(notices[0].path, session.path)
                LOGFILE.close()
                self.assertEqual(LOGFILE.take_notices(), [])

    def test_collision_retries_exclusively_without_overwriting(self):
        existing = Path(self.directory) / "already.log"
        existing.write_text("keep me", encoding="utf-8")
        available = Path(self.directory) / "new.log"
        with patch.object(LOGFILE, "_free_name", side_effect=[str(existing), str(available)]):
            session = LOGFILE.open_session(directory=self.directory)
        self.assertEqual(session.path, str(available))
        self.assertEqual(existing.read_text(encoding="utf-8"), "keep me")

    def test_active_session_is_identified_and_readable(self):
        session = LOGFILE.open_session(directory=self.directory)
        self.assertFalse(LOGFILE._inactive(session.path))
        self.assertIn("Sitzung begonnen", Path(session.path).read_text(encoding="utf-8"))
        session.close()
        self.assertTrue(LOGFILE._inactive(session.path))

    def test_rotation_error_is_visible_without_disabling_healthy_writer(self):
        old = Path(self.directory) / "panel-2020-01-01_000000.log"
        old.write_text("old", encoding="utf-8")
        with patch.object(LOGFILE.os, "remove", side_effect=PermissionError("synthetic rotation")):
            session = LOGFILE.open_session(directory=self.directory, keep=0)
        self.assertEqual(session.state, "active")
        self.assertIsNone(LOGFILE.failure())
        notices = LOGFILE.take_notices()
        self.assertEqual(len(notices), 1)
        self.assertFalse(notices[0].fatal)
        self.assertIn("synthetic rotation", notices[0].reason)

    def test_retention_counts_closed_sessions_not_active_one(self):
        for day in range(1, 5):
            (Path(self.directory) / f"panel-2020-01-0{day}_000000.log").write_text(
                "old", encoding="utf-8")
        unknown = Path(self.directory) / "panel-notes.log"
        unknown.write_text("keep unknown", encoding="utf-8")
        session = LOGFILE.open_session(directory=self.directory, keep=2)
        self.assertEqual(len(list(Path(self.directory).glob("*.log"))), 4)
        self.assertTrue(Path(session.path).exists())
        LOGFILE.close()
        self.assertEqual(len(list(Path(self.directory).glob("*.log"))), 3)
        self.assertEqual(session.state, "closed")
        self.assertTrue(unknown.exists())

    def test_registry_contention_has_bounded_failure_without_creating_a_log(self):
        with patch.object(LOGFILE, "_lock", side_effect=OSError(errno.EACCES, "busy")), \
                patch.object(LOGFILE.time, "monotonic", side_effect=[0, 3]):
            self.assertIsNone(LOGFILE.open_session(directory=self.directory))
        self.assertEqual(list(Path(self.directory).glob("*.log")), [])
        notices = LOGFILE.take_notices()
        self.assertEqual(len(notices), 1)
        self.assertIn("2 Sekunden", notices[0].reason)


CHILD = r"""
import datetime, json, os, pathlib, sys, time
sys.path.insert(0, sys.argv[1])
import logfile
directory = pathlib.Path(sys.argv[2])
pid = str(os.getpid())
class Fixed(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 10, 16, 14, 0, 0, tzinfo=tz)
logfile.datetime.datetime = Fixed
def wait(path):
    deadline = time.monotonic() + 15
    while not path.exists():
        if time.monotonic() >= deadline:
            raise TimeoutError(str(path))
        time.sleep(0.01)
(directory / (pid + ".ready")).touch()
wait(directory / "start")
session = logfile.open_session(directory=str(directory), keep=1)
if session is None:
    raise RuntimeError([notice.describe() for notice in logfile.take_notices()])
session.write("ONLY " + pid + " " + "X" * 16000)
(directory / (pid + ".json")).write_text(json.dumps({"path": session.path}), encoding="utf-8")
wait(directory / "release")
session.write("END " + pid)
logfile.close()
logfile.report_notices(sys.stderr)
"""


class LogProcessTest(unittest.TestCase):
    def test_crashed_process_releases_active_log_without_stale_lock_cleanup(self):
        LOGFILE.close()
        LOGFILE.take_notices()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            child = subprocess.Popen(
                [sys.executable, "-B", "-c", CHILD,
                 str(Path(LOGFILE.__file__).parent), directory],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                (root / "start").touch()
                report = root / f"{child.pid}.json"
                deadline = time.monotonic() + 10
                while not report.exists() and child.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(report.exists())
                path = Path(json.loads(report.read_text(encoding="utf-8"))["path"])
                LOGFILE.open_session(directory=directory, keep=0)
                self.assertTrue(path.exists())
                LOGFILE.close()
                child.kill()
                child.communicate(timeout=5)
                LOGFILE.open_session(directory=directory, keep=0)
                self.assertFalse(path.exists())
                LOGFILE.close()
                self.assertEqual(list(root.glob("*.log")), [])
            finally:
                LOGFILE.close()
                LOGFILE.take_notices()
                if child.poll() is None:
                    child.kill()
                child.communicate(timeout=5)

    def test_two_simultaneous_processes_keep_separate_logs_and_survive_rotation(self):
        LOGFILE.close()
        LOGFILE.take_notices()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            children = []
            try:
                for _ in range(2):
                    children.append(subprocess.Popen(
                        [sys.executable, "-B", "-c", CHILD,
                         str(Path(LOGFILE.__file__).parent), directory],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))

                def wait(suffix):
                    deadline = time.monotonic() + 10
                    while not all((root / (str(child.pid) + suffix)).exists() for child in children):
                        if any(child.poll() is not None for child in children):
                            self.fail("Log-Kindprozess vorzeitig beendet")
                        if time.monotonic() >= deadline:
                            self.fail("Log-Kindprozess hat seine Barriere nicht erreicht")
                        time.sleep(0.01)

                wait(".ready")
                (root / "start").touch()
                wait(".json")
                paths = [Path(json.loads((root / f"{child.pid}.json").read_text(
                    encoding="utf-8"))["path"]) for child in children]
                self.assertNotEqual(*paths)
                own = LOGFILE.open_session(directory=directory, keep=0)
                self.assertIsNotNone(own)
                for index, path in enumerate(paths):
                    text = path.read_text(encoding="utf-8")
                    self.assertIn("ONLY " + str(children[index].pid), text)
                    self.assertNotIn("ONLY " + str(children[1 - index].pid), text)
                LOGFILE.close()
                self.assertTrue(all(path.exists() for path in paths))
                (root / "release").touch()
                for child in children:
                    out, error = child.communicate(timeout=10)
                    self.assertEqual(child.returncode, 0, out + error)
                    self.assertEqual(error, "")
                self.assertEqual(len(list(root.glob("*.log"))), 1)
            finally:
                LOGFILE.close()
                LOGFILE.take_notices()
                for child in children:
                    if child.poll() is None:
                        child.kill()
                    child.communicate(timeout=5)


class ReadableLogTest(unittest.TestCase):
    def test_timestamp_level_and_product_context_preserve_multiline_columns(self):
        when = datetime.datetime(2026, 10, 16, 14, 2, 3)
        record = LOGFILE.Entry("first\n  a   b", when, "fetch", "firefox")
        text = LOGFILE.display(record)
        prefix, continuation = text.splitlines()
        self.assertTrue(prefix.startswith("14:02:03  INFO"))
        self.assertIn("[firefox | fetch]", prefix)
        width = prefix.index("first")
        self.assertEqual(continuation, " " * width + "  a   b")

    def test_context_is_scoped_and_explicit_success_is_classified(self):
        with LOGFILE.product("firefox"), LOGFILE.action("fetch"):
            record = LOGFILE.entry("OK: completed")
        self.assertEqual(record.product, "firefox")
        self.assertEqual(record.action, "fetch")
        self.assertEqual(record.tag, "ok")
        self.assertEqual(LOGFILE.entry("outside").product, "")
        self.assertIn("OK", LOGFILE.display(record))
        self.assertEqual(LOGFILE.display(LOGFILE.entry("")), "\n")

    def test_multiline_message_uses_worst_level(self):
        record = LOGFILE.entry("OK: first\nWARNUNG: second\nFEHLER: third")
        self.assertEqual(record.tag, "error")
        self.assertIn("FEHLER", LOGFILE.display(record).splitlines()[0])

    def test_export_names_are_distinct_and_do_not_match_session_logs(self):
        first, second = LOGFILE.export_name(), LOGFILE.export_name()
        self.assertNotEqual(first, second)
        self.assertTrue(first.startswith("panel-export-"))
        self.assertTrue(first.endswith(".txt"))


class LogEntryPointTest(unittest.TestCase):
    functions = safety.PanelSafetyTest.functions

    def setUp(self):
        LOGFILE.close()
        LOGFILE.take_notices()
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.addCleanup(LOGFILE.take_notices)
        self.addCleanup(LOGFILE.close)

    def test_panel_emit_captures_context_and_same_timestamp_for_file_and_queue(self):
        import queue
        session = LOGFILE.open_session(directory=self.directory)
        messages = queue.Queue()
        namespace = self.functions({"emit"}, {"logfile": LOGFILE, "messages": messages})
        fixed = LOGFILE.Entry("synthetic message",
                              datetime.datetime(2001, 1, 2, tzinfo=datetime.timezone.utc),
                              "fetch", "firefox")
        with patch.object(LOGFILE, "entry", return_value=fixed):
            namespace["emit"]("synthetic message")
        record = messages.get_nowait()
        self.assertIs(record, fixed)
        self.assertEqual((record.product, record.action), ("firefox", "fetch"))
        text = Path(session.path).read_text(encoding="utf-8")
        self.assertIn(record.when.isoformat(timespec="milliseconds"), text)
        self.assertTrue(text.rstrip().endswith("synthetic message"))

    def test_panel_emit_still_queues_messages_after_file_failure(self):
        import queue
        session = LOGFILE.open_session(directory=self.directory)
        session._handle = FailingHandle(session._handle, "flush")
        messages = queue.Queue()
        namespace = self.functions({"emit"}, {"logfile": LOGFILE, "messages": messages})
        namespace["emit"]("first")
        namespace["emit"]("second")
        self.assertEqual([messages.get_nowait().text, messages.get_nowait().text],
                         ["first", "second"])
        self.assertEqual(session.state, "failed")
        self.assertEqual(len(LOGFILE.take_notices()), 1)

    def test_cli_open_failure_warns_once_and_still_runs(self):
        original = LOGFILE.open_session
        blocked = Path(self.directory) / "blocked"
        blocked.write_text("sentinel", encoding="utf-8")
        stderr = io.StringIO()
        runner = Mock(return_value=0)
        namespace = self.functions({"main"}, {
            "logfile": LOGFILE, "sys": types.SimpleNamespace(stderr=stderr),
            "runner_mod": types.SimpleNamespace(run_cli=runner), "run_gui": Mock(),
        })
        with patch.object(LOGFILE, "open_session",
                          side_effect=lambda **kw: original(directory=str(blocked), **kw)):
            self.assertEqual(namespace["main"](["panel", "--cli"]), 0)
        runner.assert_called_once()
        self.assertEqual(stderr.getvalue().count("WARNUNG:"), 1)

    def test_cli_reports_close_failure_without_changing_job_result(self):
        original = LOGFILE.open_session
        stderr = io.StringIO()

        def run(args):
            session = LOGFILE.session()
            session._handle = FailingHandle(session._handle, "close")
            return 0

        namespace = self.functions({"main"}, {
            "logfile": LOGFILE, "sys": types.SimpleNamespace(stderr=stderr),
            "runner_mod": types.SimpleNamespace(run_cli=run), "run_gui": Mock(),
        })
        with patch.object(LOGFILE, "open_session",
                          side_effect=lambda **kw: original(directory=self.directory, **kw)):
            self.assertEqual(namespace["main"](["panel", "--cli"]), 0)
        self.assertEqual(stderr.getvalue().count("WARNUNG:"), 1)
        self.assertIn("Schliessen", stderr.getvalue())

    def test_real_cli_report_handles_late_flush_failure(self):
        session = LOGFILE.open_session(directory=self.directory)
        stdout, stderr = io.StringIO(), io.StringIO()

        def construct(log, **kwargs):
            def run(products, steps):
                session._handle = FailingHandle(session._handle, "flush")
                log("first")
                log("second")
                return ["synthetic"], []
            return types.SimpleNamespace(run=run, unprocessed=[], skipped=[])

        with patch.object(RUNNER, "Runner", side_effect=construct), \
                patch.object(sys, "stdout", stdout), patch.object(sys, "stderr", stderr):
            self.assertEqual(RUNNER.run_cli(["--products", "synthetic", "--steps", "probe"]), 0)
        self.assertEqual(stderr.getvalue().count("WARNUNG:"), 1)
        self.assertIn("first", stdout.getvalue())
        self.assertIn("second", stdout.getvalue())

    def test_gui_close_failure_is_shown_before_window_destroy(self):
        session = LOGFILE.open_session(directory=self.directory)
        session._handle = FailingHandle(session._handle, "close")
        root, messagebox = Mock(), Mock()

        def warning(*args, **kwargs):
            root.destroy.assert_not_called()

        messagebox.showwarning.side_effect = warning
        namespace = self.functions({"close_panel"}, {
            "logfile": LOGFILE, "root": root, "messagebox": messagebox,
        })
        namespace["close_panel"]()
        messagebox.showwarning.assert_called_once()
        self.assertIn("synthetic close failure", messagebox.showwarning.call_args.args[1])
        root.destroy.assert_called_once()

    def test_export_failure_never_reports_success(self):
        path = os.path.join(self.directory, "export.txt")
        dialog = types.SimpleNamespace(asksaveasfilename=Mock(return_value=path))
        view = types.SimpleNamespace(export=Mock(side_effect=PermissionError("synthetic export")))
        messagebox, status = Mock(), Mock()
        namespace = self.functions({"save_log"}, {
            "logfile": LOGFILE, "root": Mock(), "filedialog": dialog,
            "log_view": view, "messagebox": messagebox, "status_var": status,
        })
        namespace["save_log"]()
        messagebox.showerror.assert_called_once()
        status.set.assert_not_called()
        self.assertIn(path, messagebox.showerror.call_args.args[1])

    def test_export_dialog_cancel_and_success_have_distinct_results(self):
        for path in ("", os.path.join(self.directory, "export.txt")):
            with self.subTest(path=path):
                view, status, messagebox = Mock(), Mock(), Mock()
                namespace = self.functions({"save_log"}, {
                    "logfile": LOGFILE, "root": Mock(),
                    "filedialog": types.SimpleNamespace(
                        asksaveasfilename=Mock(return_value=path)),
                    "log_view": view, "messagebox": messagebox, "status_var": status,
                })
                namespace["save_log"]()
                if path:
                    view.export.assert_called_once_with(path)
                    status.set.assert_called_once_with("Protokoll gespeichert: " + path)
                else:
                    view.export.assert_not_called()
                    status.set.assert_not_called()
                messagebox.showerror.assert_not_called()

    def test_dialog_context_is_carried_to_worker_and_callback_then_restored(self):
        import queue
        import threading
        completed = queue.Queue()
        root = Mock()
        env = types.SimpleNamespace(
            root=root, begin=Mock(return_value=object()), finish=Mock(), emit=Mock())
        task = WIDGETS.DialogTask(env, Mock(), [], log_action="checkurl", product_id="firefox")

        def work():
            completed.put(LOGFILE.entry("worker"))
            return "value"

        def callback(value):
            completed.put(LOGFILE.entry(value))

        with patch.object(threading, "Thread",
                          side_effect=lambda target, **kw: types.SimpleNamespace(start=target)):
            task.run(work, callback, "Test")
        root.after.call_args.args[1]()
        records = [completed.get_nowait(), completed.get_nowait()]
        self.assertTrue(all((record.action, record.product) == ("checkurl", "firefox")
                            for record in records))
        self.assertEqual(LOGFILE.current_product(), "")
        self.assertEqual(LOGFILE.current_action(), "-")

    def test_background_wrapper_does_not_capture_gui_task(self):
        target = []
        env = types.SimpleNamespace(
            root=Mock(), begin=Mock(return_value=object()), finish=Mock(), emit=Mock())
        task = WIDGETS.DialogTask(env, Mock(), [])
        with patch.object(WIDGETS.threading, "Thread", side_effect=lambda **kwargs:
                          types.SimpleNamespace(start=lambda: target.append(kwargs["target"]))):
            task.run(lambda: "value", Mock(), "Test")
        captures = [cell.cell_contents for cell in target[0].__closure__]
        self.assertFalse(any(value is task or value is env for value in captures))
        target[0]()
        env.root.after.call_args.args[1]()

    def test_starter_error_block_adds_logging_failure_to_visible_crash_report(self):
        LOGFILE.open_session(directory=self.directory)
        LOGFILE.close()
        path = Path(LOGFILE.__file__).with_name("opsi_panel.pyw")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        block = next(node for node in ast.walk(tree) if isinstance(node, ast.Try)
                     and any(isinstance(item, ast.Import)
                             and any(alias.name == "logfile" for alias in item.names)
                             for item in node.body))
        blocked = Path(self.directory) / "blocked"
        blocked.write_text("sentinel", encoding="utf-8")
        original = LOGFILE.open_session
        namespace = {"report": "synthetic traceback"}
        with patch.object(LOGFILE, "open_session",
                          side_effect=lambda **kw: original(directory=str(blocked), **kw)):
            exec(compile(ast.Module(body=[block], type_ignores=[]), str(path), "exec"), namespace)
        self.assertIn("synthetic traceback", namespace["report"])
        self.assertIn("Dateiprotokoll ausgefallen", namespace["report"])

    def test_starter_does_not_retry_an_already_failed_log(self):
        path = Path(LOGFILE.__file__).with_name("opsi_panel.pyw")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        block = next(node for node in ast.walk(tree) if isinstance(node, ast.Try)
                     and any(isinstance(item, ast.Import)
                             and any(alias.name == "logfile" for alias in item.names)
                             for item in node.body))
        blocked = Path(self.directory) / "blocked"
        blocked.write_text("sentinel", encoding="utf-8")
        LOGFILE.open_session(directory=str(blocked))
        namespace = {"report": "synthetic traceback"}
        with patch.object(LOGFILE, "open_session") as open_session:
            exec(compile(ast.Module(body=[block], type_ignores=[]), str(path), "exec"), namespace)
        open_session.assert_not_called()
        self.assertEqual(namespace["report"].count("Dateiprotokoll ausgefallen"), 1)


class LogViewTest(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from tkinter import ttk
        LOGFILE.close()
        LOGFILE.take_notices()
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.addCleanup(LOGFILE.take_notices)
        self.addCleanup(LOGFILE.close)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.widget = tk.Text(self.root, width=80, height=8, wrap="none")
        self.widget.pack(fill="both", expand=True)
        self.indicator = ttk.Label(self.root)
        self.indicator.pack()
        self.view = WIDGETS.LogView(self.widget, self.indicator)
        self.root.update_idletasks()

    def text(self):
        return self.widget.get("1.0", "end-1c")

    def test_readable_multiline_and_error_colors_use_original_severity(self):
        record = LOGFILE.Entry("first\n  FEHLER: detail",
                               datetime.datetime(2026, 10, 16, 14, 2, 3), "probe", "firefox")
        self.view.append(record)
        self.assertEqual(self.text(), LOGFILE.display(record))
        self.assertTrue(self.widget.tag_ranges("error"))

    def test_failed_sink_warns_once_and_status_survives_clearing_display(self):
        session = LOGFILE.open_session(directory=self.directory)
        session.write("preserved on disk")
        self.view.refresh_status()
        self.assertIn("aktiv", self.indicator.cget("text"))
        session._handle = FailingHandle(session._handle, "flush")
        LOGFILE.write("synthetic failed message")
        self.view.refresh_status()
        self.view.refresh_status()
        self.assertEqual(self.text().count("WARNUNG:"), 1)
        self.assertIn("synthetic flush failure", self.indicator.cget("text"))
        self.assertIn(session.path, self.indicator.cget("text"))
        self.view.clear()
        self.view.refresh_status()
        self.assertEqual(self.text(), "")
        self.assertIn("ausgefallen", self.indicator.cget("text"))
        self.assertIn("preserved on disk", Path(session.path).read_text(encoding="utf-8"))
        self.view.append(LOGFILE.entry("continued display"))
        self.assertIn("continued display", self.text())

    def test_export_is_readable_and_never_overwrites_existing_file(self):
        self.view.append(LOGFILE.entry("OK: completed"))
        path = Path(self.directory) / LOGFILE.export_name()
        self.view.export(path)
        text = path.read_text(encoding="utf-8")
        self.assertIn("OK", text)
        self.assertEqual(text, self.text())
        self.view.append(LOGFILE.entry("new entry"))
        with self.assertRaises(FileExistsError):
            self.view.export(path)
        self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_scrolling_up_preserves_position_and_returning_to_bottom_resumes_following(self):
        self.root.attributes("-alpha", 0)
        self.root.geometry("600x240")
        self.root.deiconify()
        self.root.update()
        for index in range(100):
            self.view.append(LOGFILE.entry(f"line {index}"))
        self.root.update()
        self.widget.yview_moveto(0)
        self.root.update()
        before = self.widget.index("@0,0")
        self.view.append(LOGFILE.entry("while reading"))
        self.root.update()
        self.assertEqual(self.widget.index("@0,0"), before)
        self.assertLess(self.widget.yview()[1], 1)
        self.widget.yview_moveto(1)
        self.root.update()
        self.view.append(LOGFILE.entry("new last line"))
        self.root.update()
        self.assertGreaterEqual(self.widget.yview()[1], 0.999)

    def test_one_line_above_bottom_of_large_log_does_not_resume_following(self):
        self.root.attributes("-alpha", 0)
        self.root.geometry("600x240")
        self.root.deiconify()
        self.widget.insert("end", "backlog\n" * 10000)
        self.widget.yview_moveto(1)
        self.root.update()
        self.widget.yview_scroll(-1, "units")
        self.root.update()
        self.assertGreater(self.widget.yview()[1], 0.999)
        self.assertLess(self.widget.yview()[1], 1)
        before = self.widget.index("@0,0")
        self.view.append(LOGFILE.entry("new message"))
        self.root.update()
        self.assertEqual(self.widget.index("@0,0"), before)
