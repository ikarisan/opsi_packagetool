"""
Der Werkzeugabgleich beim ersten Zugriff auf den Server.

Die Skripte auf dem Server (bin/, common/, framework.toml) werden nicht mehr
beim Start des Panels abgeglichen, sondern erst, wenn der Runner den Server
zum ersten Mal braucht - der Server kann in einem anderen Netz liegen, und wer
nur Versionen prueft und Installer laedt, soll ihn nie anrufen.

Kein Test beruehrt ein Netz: Der Server ist eine Attrappe, die ihre Aufrufe
aufschreibt.

    python -m unittest tests.test_toolsync
"""

import importlib.util
import os
import sys
import unittest
from unittest import mock


def _load(name, file):
    """Laedt ein Werkzeug aus bin/win/ unter seinem Namen (wie die uebrigen Tests)."""
    if name in sys.modules:
        return sys.modules[name]
    path = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', file)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


RUNNER = _load('panel_runner', 'panel_runner.py')
TRANSPORT = RUNNER.transport

LOCAL = {'bin/build/generate.py': 'a' * 64, 'framework.toml': 'b' * 64}


class FakeServer:
    """Schreibt auf, was der Runner von ihm will."""

    target = 'opsi@server'
    remote = '/home/opsi/paketbau'
    mode = 'scp'

    def __init__(self, stamp=None, read_error=None, sync_error=None):
        self.stamp = {} if stamp is None else stamp
        self.read_error = read_error
        self.sync_error = sync_error
        self.calls = []

    def read_tool_manifest(self, log=None):
        self.calls.append('read')
        if self.read_error:
            raise self.read_error
        return self.stamp

    def sync_tools(self, log=print, manifest=None):
        self.calls.append('sync')
        if self.sync_error:
            raise self.sync_error
        return True

    def sync_up(self, log=print, products=None):
        self.calls.append('sync_up')
        return True


class ToolSyncBase(unittest.TestCase):

    def setUp(self):
        RUNNER._TOOLS_CURRENT.clear()
        self.addCleanup(RUNNER._TOOLS_CURRENT.clear)
        patcher = mock.patch.object(RUNNER.transport, 'tool_manifest',
                                    lambda root=None: dict(LOCAL))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.lines = []

    def runner(self, server, tool_sync=True):
        runner = RUNNER.Runner(log=self.lines.append, tool_sync=tool_sync)
        runner._server = server
        return runner


class OnFirstAccessTest(ToolSyncBase):

    def test_without_tool_sync_nothing_is_contacted(self):
        server = FakeServer()
        self.runner(server, tool_sync=False).server()
        self.assertEqual(server.calls, [])

    def test_explicit_opt_out_for_connection_test_and_key_display(self):
        server = FakeServer()
        self.runner(server).server(tool_sync=False)
        self.assertEqual(server.calls, [])

    def test_first_access_transfers_and_reports(self):
        server = FakeServer()
        self.assertIs(self.runner(server).server(), server)
        self.assertEqual(server.calls, ['read', 'sync'])
        self.assertTrue([line for line in self.lines if 'erstmalig' in line])

    def test_update_names_the_files(self):
        stamp = dict(LOCAL, **{'bin/build/generate.py': '0' * 64})
        stamp['bin/build/alt.py'] = '1' * 64
        del stamp['framework.toml']
        server = FakeServer(stamp)
        self.runner(server).server()
        text = '\n'.join(self.lines)
        self.assertIn('geaendert: bin/build/generate.py', text)
        self.assertIn('neu      : framework.toml', text)
        self.assertIn('entfaellt: bin/build/alt.py', text)

    def test_only_once_per_session_and_target(self):
        server = FakeServer()
        self.runner(server).server()
        # Jeder Knopfdruck legt einen neuen Runner an.
        self.runner(server).server()
        self.runner(server).server()
        self.assertEqual(server.calls, ['read', 'sync'])

    def test_another_target_is_synced_on_its_own(self):
        first = FakeServer()
        second = FakeServer()
        second.remote = '/srv/anders'
        self.runner(first).server()
        self.runner(second).server()
        self.assertEqual(second.calls, ['read', 'sync'])

    def test_same_state_transfers_and_reports_nothing(self):
        server = FakeServer(dict(LOCAL))
        runner = self.runner(server)
        runner.server()
        runner.server()
        self.assertEqual(server.calls, ['read'])
        self.assertEqual(self.lines, [])

    def test_action_of_the_caller_is_restored(self):
        previous = RUNNER.logfile.set_action('build')
        self.addCleanup(RUNNER.logfile.set_action, previous)
        self.runner(FakeServer()).server()
        self.assertEqual(RUNNER.logfile.current_action(), 'build')

    def test_stop_before_the_transfer(self):
        server = FakeServer()
        runner = self.runner(server)
        runner.stop_flag.set()
        with self.assertRaises(RUNNER.Stopped):
            runner.server()
        self.assertEqual(server.calls, [])


class FailureTest(ToolSyncBase):

    def test_unreachable_server_raises_instead_of_working_with_old_scripts(self):
        server = FakeServer(read_error=TRANSPORT.TransportError('Keine SSH-Verbindung'))
        with self.assertRaises(TRANSPORT.TransportError) as caught:
            self.runner(server).server()
        self.assertIn('Keine SSH-Verbindung', str(caught.exception))
        self.assertIn('Werkzeuge', str(caught.exception))

    def test_half_finished_transfer_raises(self):
        server = FakeServer(sync_error=TRANSPORT.TransportError('Rueckgabewert 1'))
        with self.assertRaises(TRANSPORT.TransportError):
            self.runner(server).server()
        self.assertEqual([line for line in self.lines if 'uebertragen' in line], [])

    def test_failure_is_not_remembered(self):
        server = FakeServer(read_error=TRANSPORT.TransportError('weg'))
        runner = self.runner(server)
        with self.assertRaises(TRANSPORT.TransportError):
            runner.server()
        server.read_error = None
        runner.server()
        self.assertEqual(server.calls, ['read', 'read', 'sync'])

    def test_key_problem_keeps_its_own_message(self):
        server = FakeServer(read_error=TRANSPORT.KeyProblem('Schluessel fehlt'))
        with self.assertRaises(TRANSPORT.KeyProblem) as caught:
            self.runner(server).server()
        self.assertEqual(str(caught.exception), 'Schluessel fehlt')


class UploadStepTest(ToolSyncBase):

    def test_upload_counts_as_tool_sync(self):
        # Hochladen schickt die Werkzeuge ohnehin mit: kein zweiter Abgleich.
        server = FakeServer()
        runner = self.runner(server)
        runner.step_sync()
        self.assertEqual(server.calls, ['sync_up'])
        runner.server()
        self.assertEqual(server.calls, ['sync_up'])

    def test_failed_upload_does_not_count(self):
        server = FakeServer()
        server.sync_up = mock.Mock(side_effect=TRANSPORT.TransportError('weg'))
        runner = self.runner(server)
        with self.assertRaises(TRANSPORT.TransportError):
            runner.step_sync()
        runner.server()
        self.assertEqual(server.calls, ['read', 'sync'])


if __name__ == '__main__':
    unittest.main()
