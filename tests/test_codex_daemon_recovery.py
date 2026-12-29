"""Legacy recovery tests use mocks and private fixture servers, never real Codex."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HELPER = Path(__file__).resolve().parents[1] / 'packages/codex/scripts/update_daemon.py'
spec = importlib.util.spec_from_file_location('codex_update_daemon', HELPER)
daemon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daemon)

OLD = {'status': 'running', 'cliVersion': 'new', 'appServerVersion': 'old'}
NEW = {'status': 'running', 'cliVersion': 'new', 'appServerVersion': 'new',
       'managedCodexVersion': 'new'}


def completed(status=0, stderr=''):
    return subprocess.CompletedProcess([], status, stdout='', stderr=stderr)


@contextlib.contextmanager
def linux_peer_credentials():
    # socket_peer is mocked separately. Model its Linux prerequisite even
    # when the host Python doesn't expose SO_PEERCRED.
    with patch.object(daemon.sys, 'platform', 'linux'), \
         patch.object(daemon, 'socket', spec=['SO_PEERCRED']):
        yield


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # inspect_legacy resolves both paths, including macOS's /var symlink.
        self.root = Path(temporary.name).resolve()
        self.home = self.root / '.codex'
        self.control = self.home / 'app-server-control/app-server-control.sock'
        self.cli = self.home / 'packages/standalone/releases/new/bin/codex'
        self.cli.parent.mkdir(parents=True)
        self.cli.touch()
        self.old_exe = self.home / 'packages/standalone/releases/old/bin/codex'
        self.process = {
            'pid': 42, 'uid': os.getuid(), 'start': '100', 'device': 1, 'inode': 2,
            'executable': str(self.old_exe),
            'argv': ['codex', '-c', 'features.code_mode_host=true', 'app-server', '--listen', 'unix://'],
        }
        self.snapshot = {
            'codex': str(self.cli), 'home': str(self.home), 'socket': str(self.control),
            'process': self.process, 'options': ['-c', 'features.code_mode_host=true'],
        }
        environment = patch.dict(os.environ, CODEX_HOME=str(self.home))
        environment.start()
        self.addCleanup(environment.stop)
        for destination in ('stdout', 'stderr'):
            redirect = getattr(contextlib, 'redirect_' + destination)(io.StringIO())
            redirect.__enter__()
            self.addCleanup(redirect.__exit__, None, None, None)

    def test_preserves_configuration_arguments_literally(self):
        value = 'features.example="spaces; $(touch NEVER)"'
        argv = ['codex', '--config', value, '--enable=one', 'app-server',
                '--listen=unix://', '-cother=true', '--disable', 'two',
                '--analytics-default-enabled']
        self.assertEqual(daemon.startup_options(argv, self.control), [
            '--config', value, '--enable=one', '-cother=true', '--disable', 'two',
        ])

    def test_rejects_custom_or_unpreservable_startup_options(self):
        for tail in ([], ['--stdio'], ['--listen', 'ws://127.0.0.1:1234'],
                     ['--listen', 'unix:///another/socket'], ['--listen'],
                     ['--listen', 'unix://', '--unknown'], ['--listen', 'unix://', '-c']):
            with self.subTest(tail=tail), self.assertRaises(daemon.RecoveryError):
                daemon.startup_options(['codex', 'app-server', *tail], self.control)

    def test_inspects_only_the_owned_socket_peer_in_this_installation(self):
        with linux_peer_credentials(), \
             patch.object(daemon, 'socket_peer', return_value=(42, os.getuid())), \
             patch.object(daemon, 'process_info', return_value=self.process):
            self.assertEqual(daemon.inspect_legacy(str(self.cli)), self.snapshot)

    def test_refuses_foreign_or_unrelated_processes(self):
        cases = [
            ((42, os.getuid() + 1), self.process),
            ((42, os.getuid()), dict(self.process, uid=os.getuid() + 1)),
            ((42, os.getuid()), dict(self.process, executable='/usr/bin/python3')),
            ((42, os.getuid()), dict(self.process, executable=str(self.old_exe.parent / 'other'))),
            ((42, os.getuid()), dict(self.process, argv=['codex', 'exec', 'job'])),
            (None, self.process),
        ]
        for peer, process in cases:
            with self.subTest(peer=peer, executable=process['executable']), \
                 linux_peer_credentials(), \
                 patch.object(daemon, 'socket_peer', return_value=peer) as lookup, \
                 patch.object(daemon, 'process_info', return_value=process), \
                 patch.object(daemon, 'send_pidfd') as send, \
                 self.assertRaises(daemon.RecoveryError):
                daemon.inspect_legacy(str(self.cli))
            lookup.assert_called_once_with(self.control)
            send.assert_not_called()

    def test_refuses_socket_replacement_during_inspection(self):
        with linux_peer_credentials(), \
             patch.object(daemon, 'socket_peer', side_effect=[(42, os.getuid()), (43, os.getuid())]), \
             patch.object(daemon, 'process_info', return_value=self.process), \
             self.assertRaisesRegex(daemon.RecoveryError, 'socket ownership changed'):
            daemon.inspect_legacy(str(self.cli))

    def test_unsupported_platform_does_not_attempt_process_discovery(self):
        for platform, capabilities in [('darwin', ['SO_PEERCRED']), ('linux', [])]:
            with self.subTest(platform=platform), \
                 patch.object(daemon.sys, 'platform', platform), \
                 patch.object(daemon, 'socket', spec=capabilities), \
                 patch.object(daemon, 'socket_peer') as peer, \
                 self.assertRaisesRegex(daemon.RecoveryError, 'requires Linux'):
                daemon.inspect_legacy(str(self.cli))
            peer.assert_not_called()

    def test_stops_gracefully_without_sending_sigkill(self):
        with patch.object(daemon, 'process_info', return_value=self.process), \
             patch.object(daemon, 'socket_peer', side_effect=[(42, os.getuid()), None]), \
             patch.object(daemon, 'send_pidfd') as send, \
             patch.object(daemon, 'exited', return_value=True):
            daemon.stop_legacy(self.snapshot, 99)
        send.assert_called_once_with(99, signal.SIGTERM)

    def test_forces_only_the_same_process_handle_after_timeout(self):
        with patch.object(daemon, 'process_info', return_value=self.process), \
             patch.object(daemon, 'socket_peer', side_effect=[(42, os.getuid()), (42, os.getuid()), None]), \
             patch.object(daemon, 'send_pidfd') as send, \
             patch.object(daemon, 'exited', side_effect=[False, True]):
            daemon.stop_legacy(self.snapshot, 99)
        self.assertEqual([call.args for call in send.call_args_list], [
            (99, signal.SIGTERM), (99, signal.SIGKILL),
        ])

    def test_exit_between_inspection_and_sigterm_still_completes_shutdown(self):
        with patch.object(daemon, 'process_info', return_value=self.process), \
             patch.object(daemon, 'socket_peer', side_effect=[(42, os.getuid()), None]), \
             patch.object(daemon, 'send_pidfd', side_effect=ProcessLookupError), \
             patch.object(daemon, 'exited', return_value=True):
            daemon.stop_legacy(self.snapshot, 99)

    def test_process_reuse_before_stop_sends_no_signal(self):
        with patch.object(daemon, 'process_info', return_value=dict(self.process, start='200')), \
             patch.object(daemon, 'send_pidfd') as send, \
             self.assertRaises(daemon.RecoveryError):
            daemon.stop_legacy(self.snapshot, 99)
        send.assert_not_called()

    def test_changed_process_or_socket_after_sigterm_prevents_sigkill(self):
        for changed_process, changed_peer in ((dict(self.process, start='200'), (42, os.getuid())),
                                               (self.process, (43, os.getuid()))):
            with self.subTest(peer=changed_peer, start=changed_process['start']), \
                 patch.object(daemon, 'process_info', side_effect=[self.process, changed_process]), \
                 patch.object(daemon, 'socket_peer', side_effect=[(42, os.getuid()), changed_peer]), \
                 patch.object(daemon, 'send_pidfd') as send, \
                 patch.object(daemon, 'exited', return_value=False), \
                 self.assertRaises(daemon.RecoveryError):
                daemon.stop_legacy(self.snapshot, 99)
            send.assert_called_once_with(99, signal.SIGTERM)

    def run_recovery(self, results, final=NEW):
        descriptor = os.open(os.devnull, os.O_RDONLY)
        with patch.object(daemon, 'open_pidfd', return_value=descriptor), \
             patch.object(daemon, 'inspect_legacy', return_value=self.snapshot), \
             patch.object(daemon, 'stop_legacy') as stop, \
             patch.object(daemon, 'command', side_effect=results) as command, \
             patch.object(daemon, 'probe', side_effect=[OLD, final]):
            status = daemon.recover(self.snapshot)
        stop.assert_called_once_with(self.snapshot, descriptor)
        self.assertEqual([call.args for call in command.call_args_list], [
            (str(self.cli), daemon.UPDATE),
            (str(self.cli), ['-c', 'features.code_mode_host=true', 'app-server', 'daemon', 'start']),
        ])
        return status

    def test_recovery_updates_restarts_and_verifies_versions(self):
        self.assertEqual(self.run_recovery([completed(), completed()]), 0)

    def test_update_failure_still_restores_service_and_reports_failure(self):
        self.assertEqual(self.run_recovery([completed(24), completed()]), 24)

    def test_update_execution_error_still_attempts_to_restore_service(self):
        descriptor = os.open(os.devnull, os.O_RDONLY)
        with patch.object(daemon, 'open_pidfd', return_value=descriptor), \
             patch.object(daemon, 'inspect_legacy', return_value=self.snapshot), \
             patch.object(daemon, 'stop_legacy'), \
             patch.object(daemon, 'probe', return_value=OLD), \
             patch.object(daemon, 'command', side_effect=[OSError('fixture update error'), completed()]) as command, \
             self.assertRaises(OSError):
            daemon.recover(self.snapshot)
        self.assertEqual(command.call_count, 2)
        self.assertEqual(command.call_args.args[1][-3:], ['app-server', 'daemon', 'start'])

    def test_start_failure_is_reported(self):
        self.assertEqual(self.run_recovery([completed(), completed(25)]), 25)

    def test_recovery_rejects_wrong_replacement_version(self):
        with self.assertRaises(daemon.RecoveryError):
            self.run_recovery([completed(), completed()], final=OLD)

    def test_no_second_restart_if_another_updater_already_recovered(self):
        with patch.object(daemon, 'probe', return_value=NEW), \
             patch.object(daemon, 'open_pidfd') as handle, \
             patch.object(daemon, 'command') as command:
            self.assertEqual(daemon.recover(self.snapshot), 0)
        handle.assert_not_called()
        command.assert_not_called()

    def test_only_the_specific_unmanaged_error_triggers_recovery(self):
        for error, should_recover in ((daemon.UNMANAGED_ERROR, True), ('permission denied', False)):
            with self.subTest(error=error), \
                 patch.object(daemon, 'probe', return_value=OLD), \
                 patch.object(daemon, 'command', return_value=completed(24, error)), \
                 patch.object(daemon, 'inspect_legacy', return_value=self.snapshot) as inspect, \
                 patch.object(daemon, 'launch_recovery', return_value=0) as launch:
                self.assertEqual(daemon.update_daemon(str(self.cli)), 0 if should_recover else 24)
                self.assertEqual(inspect.called, should_recover)
                self.assertEqual(launch.called, should_recover)

    def test_worker_is_detached_with_private_state_and_log(self):
        directory = self.root / 'recovery'
        directory.mkdir(mode=0o700)
        with patch.object(daemon.tempfile, 'mkdtemp', return_value=str(directory)), \
             patch.object(daemon.subprocess, 'Popen') as spawn:
            spawn.return_value.wait.return_value = 0
            self.assertEqual(daemon.launch_recovery(self.snapshot), 0)
        self.assertTrue(spawn.call_args.kwargs['start_new_session'])
        self.assertEqual(spawn.call_args.kwargs['stdin'], subprocess.DEVNULL)
        for name in ('state.json', 'recovery.log'):
            self.assertEqual(stat.S_IMODE((directory / name).stat().st_mode), 0o600)
        self.assertEqual(json.loads((directory / 'state.json').read_text()), self.snapshot)

    def test_worker_removes_saved_startup_arguments_after_failure(self):
        saved = self.root / 'state.json'
        saved.write_text(json.dumps(self.snapshot))
        with patch.object(daemon, 'recover', side_effect=daemon.RecoveryError('fixture')):
            self.assertEqual(daemon.main(['--recover', str(saved)]), 1)
        self.assertFalse(saved.exists())


@unittest.skipUnless(sys.platform == 'linux' and hasattr(socket, 'SO_PEERCRED'), 'Linux identity APIs')
class LinuxRecoveryIntegrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='codex-recovery-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / 'home'
        self.control = self.home / 'app-server-control/app-server-control.sock'
        self.control.parent.mkdir(parents=True)
        self.old_exe = self.home / 'packages/standalone/releases/old/bin/codex'
        self.old_exe.parent.mkdir(parents=True)
        shutil.copy2(Path(sys.executable).resolve(), self.old_exe)
        self.environment = dict(
            os.environ, CODEX_HOME=str(self.home), FIXTURE_ROOT=str(self.root),
            PYTHONHOME=sys.prefix,
            LD_LIBRARY_PATH=str(Path(sys.prefix) / 'lib') + ':' + os.environ.get('LD_LIBRARY_PATH', ''),
        )

    def server(self, ignore_term=False):
        program = '''import os, signal, socket
from pathlib import Path
if os.environ.get('IGNORE_TERM') == '1':
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
path = Path(os.environ['CODEX_HOME']) / 'app-server-control/app-server-control.sock'
with socket.socket(socket.AF_UNIX) as listener:
    listener.bind(str(path))
    listener.listen()
    while True:
        connection, _ = listener.accept()
        connection.close()
'''
        arguments = [str(self.old_exe), '-c', program, 'app-server', '--listen', 'unix://',
                     '-c', 'features.code_mode_host=true', '--disable', 'fixture_feature']
        process = subprocess.Popen(arguments, env=dict(self.environment, IGNORE_TERM='1' if ignore_term else '0'),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        def cleanup():
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            process.stderr.close()
        self.addCleanup(cleanup)
        for _ in range(200):
            if self.control.exists():
                return process, arguments
            if process.poll() is not None:
                self.fail(process.stderr.read().decode())
            time.sleep(0.01)
        self.fail('Fixture socket did not appear')

    def test_socket_credentials_and_pidfd_force_stop_use_the_exact_fixture_process(self):
        process, _ = self.server(ignore_term=True)
        self.assertEqual(daemon.socket_peer(self.control), (process.pid, os.getuid()))
        snapshot = {'socket': str(self.control), 'process': daemon.process_info(process.pid)}
        descriptor = daemon.open_pidfd(process.pid)
        try:
            with patch.object(daemon, 'STOP_TIMEOUT', 0.02), contextlib.redirect_stdout(io.StringIO()):
                daemon.stop_legacy(snapshot, descriptor)
        finally:
            os.close(descriptor)
        self.assertEqual(process.wait(timeout=5), -signal.SIGKILL)
        self.assertIsNone(daemon.socket_peer(self.control))

    def test_detached_worker_recovers_a_real_private_legacy_listener(self):
        process, arguments = self.server()
        cli = self.home / 'packages/standalone/releases/new/bin/codex'
        cli.parent.mkdir(parents=True)
        cli.write_text('#!' + sys.executable + '\n' + '''import json, os, socket, sys
from pathlib import Path
root = Path(os.environ['FIXTURE_ROOT'])
with (root / 'events').open('a') as log:
    log.write(json.dumps(sys.argv[1:]) + '\\n')
args = sys.argv[1:]
state = {'status':'running', 'cliVersion':'new', 'managedCodexVersion':'new',
         'appServerVersion':'new' if (root / 'started').exists() else 'old'}
if args == ['app-server', 'daemon', 'version']:
    print(json.dumps(state))
elif args == ['app-server', 'daemon', 'update', '--from-cli', '--yes']:
    try:
        with socket.socket(socket.AF_UNIX) as connection:
            connection.connect(str(Path(os.environ['CODEX_HOME']) / 'app-server-control/app-server-control.sock'))
    except (FileNotFoundError, ConnectionRefusedError):
        (root / 'updated').touch()
    else:
        print('Error: app server is running but is not managed by codex app-server daemon', file=sys.stderr)
        sys.exit(1)
elif args[-3:] == ['app-server', 'daemon', 'start']:
    if not (root / 'updated').exists():
        sys.exit(92)
    (root / 'started').touch()
else:
    sys.exit(93)
''')
        cli.chmod(0o755)
        result = subprocess.run([sys.executable, str(HELPER), str(cli)], env=self.environment,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(process.wait(timeout=5), -signal.SIGTERM)
        self.assertIn('Legacy app-server recovered', result.stdout)
        events = [json.loads(line) for line in (self.root / 'events').read_text().splitlines()]
        self.assertEqual(events[-2], [*arguments[1:3], *arguments[-4:], 'app-server', 'daemon', 'start'])
        self.assertEqual(events.count(daemon.UPDATE), 2)
        self.assertTrue((self.root / 'started').exists())
        log = Path(result.stdout.split('Log: ', 1)[1].splitlines()[0])
        self.addCleanup(shutil.rmtree, log.parent)
        self.assertTrue(log.is_file())
        self.assertFalse((log.parent / 'state.json').exists())
