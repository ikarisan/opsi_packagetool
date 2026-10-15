import ast
import os
import queue
import sys
import threading
import types
import unittest
from unittest.mock import Mock, patch

from test_review import REVIEW

import ofwhttp


class PanelSafetyTest(unittest.TestCase):
    def functions(self, names, namespace):
        path = os.path.join(os.path.dirname(REVIEW.__file__), "opsi_panel.py")
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        nodes = [node for node in ast.walk(tree)
                 if isinstance(node, ast.FunctionDef) and node.name in names]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), path, "exec"), namespace)
        return namespace

    def test_callback_failure_preserves_polling_and_worker_release(self):
        messages = queue.Queue()
        event = threading.Event()
        messages.put(("review", {}, event, {}))
        root = types.SimpleNamespace(after=Mock(), report_callback_exception=Mock())
        namespace = self.functions({"drain", "drain_messages"}, {
            "queue": queue, "messages": messages, "root": root, "sys": sys,
            "panel_review": types.SimpleNamespace(show_review=Mock(side_effect=ValueError("dialog"))),
        })
        try:
            namespace["drain"]()
        except ValueError:
            pass
        self.assertTrue(event.is_set())
        root.after.assert_called_once_with(120, namespace["drain"])
        root.report_callback_exception.assert_called_once()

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
