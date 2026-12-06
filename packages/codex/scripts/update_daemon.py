"""Synchronize Codex's daemon, recovering verified legacy Linux servers."""
import ctypes
import fcntl
import json
import os
from pathlib import Path
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile

UNMANAGED_ERROR = 'app server is running but is not managed by codex app-server daemon'
UPDATE = ['app-server', 'daemon', 'update', '--from-cli', '--yes']
STOP_TIMEOUT = 10


class RecoveryError(Exception):
    pass


def command(codex, arguments):
    return subprocess.run([codex, *arguments], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True)


def emit(result):
    print(result.stdout, end='', flush=True)
    print(result.stderr, end='', file=sys.stderr, flush=True)


def probe(codex):
    try:
        result = subprocess.run([codex, 'app-server', 'daemon', 'version'],
                                stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, timeout=10)
        state = json.loads(result.stdout) if result.returncode == 0 else None
        return state if isinstance(state, dict) else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def matches(state):
    return bool(state and state.get('status') == 'running'
                and isinstance(state.get('cliVersion'), str) and state['cliVersion']
                and state.get('appServerVersion') == state['cliVersion'])


def skip(state):
    print(json.dumps(state), flush=True)
    print('Update complete. Running app-server daemon already matches the updated CLI; restart skipped.', flush=True)


def socket_peer(path):
    try:
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(2)
            connection.connect(str(path))
            pid, uid, _ = struct.unpack('3i', connection.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))
            return pid, uid
    except (FileNotFoundError, ConnectionRefusedError):
        return None


def process_info(pid):
    process = Path('/proc') / str(pid)
    first = (process / 'stat').read_text().rsplit(')', 1)[1].split()
    executable = os.readlink(process / 'exe')
    metadata = (process / 'exe').stat()
    result = {
        'pid': pid, 'uid': process.stat().st_uid, 'start': first[19],
        'executable': executable, 'device': metadata.st_dev, 'inode': metadata.st_ino,
        'argv': [os.fsdecode(arg) for arg in (process / 'cmdline').read_bytes().rstrip(b'\0').split(b'\0')],
    }
    last = (process / 'stat').read_text().rsplit(')', 1)[1].split()
    if last[0] == 'Z':
        raise ProcessLookupError('Legacy process has exited')
    if first[19] != last[19]:
        raise RecoveryError('Legacy process identity changed during inspection')
    return result


def startup_options(argv, control_socket):
    """Translate only options supported by daemon start; never guess at flags."""
    options = []
    server = False
    listening = False
    index = 1
    while index < len(argv):
        argument = argv[index]
        if argument in ('-c', '--config', '--enable', '--disable'):
            if index + 1 == len(argv):
                raise RecoveryError('Legacy startup option is missing its value')
            options.extend(argv[index:index + 2])
            index += 2
            continue
        if (argument.startswith(('--config=', '--enable=', '--disable='))
                or argument.startswith('-c') and len(argument) > 2):
            options.append(argument)
        elif argument == 'app-server' and not server:
            server = True
        elif server and (argument == '--listen' or argument.startswith('--listen=')):
            if argument == '--listen':
                index += 1
                if index == len(argv):
                    raise RecoveryError('Legacy listen option is missing its value')
                address = argv[index]
            else:
                address = argument.split('=', 1)[1]
            if address != 'unix://' and address != 'unix://' + str(control_socket):
                raise RecoveryError('Legacy server uses a custom transport; leaving it running')
            listening = True
        elif server and argument == '--analytics-default-enabled':
            # The managed launcher supplies this option itself.
            pass
        else:
            raise RecoveryError('Unsupported legacy startup option; leaving the server running')
        index += 1
    if not server or not listening:
        raise RecoveryError('Socket peer is not a standalone Unix app-server daemon')
    return options


def inspect_legacy(codex):
    if sys.platform != 'linux' or not hasattr(socket, 'SO_PEERCRED'):
        raise RecoveryError('Automatic legacy recovery requires Linux socket/process identity checks')
    home = Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')).expanduser().resolve()
    control_socket = home / 'app-server-control/app-server-control.sock'
    peer = socket_peer(control_socket)
    if peer is None or peer[0] <= 1 or peer[1] != os.getuid() or peer[0] == os.getpid():
        raise RecoveryError('Cannot verify an owned legacy server on the Codex control socket')
    process = process_info(peer[0])
    cli = Path(codex).resolve(strict=True)
    releases = cli.parents[2]
    if releases.name != 'releases' or releases.parent.name != 'standalone':
        raise RecoveryError('Cannot identify the standalone CLI release directory')
    try:
        relative = Path(process['executable']).relative_to(releases)
    except ValueError:
        raise RecoveryError('Socket peer is outside this standalone Codex installation') from None
    if (process['uid'] != os.getuid() or len(relative.parts) != 3
            or relative.parts[1:] != ('bin', 'codex')):
        raise RecoveryError('Socket peer is not an owned standalone Codex executable')
    options = startup_options(process['argv'], control_socket)
    if socket_peer(control_socket) != peer:
        raise RecoveryError('Codex control socket ownership changed during inspection')
    return {'codex': str(cli), 'home': str(home), 'socket': str(control_socket),
            'process': process, 'options': options}


def linux_syscall(number, *arguments):
    # x86_64 and aarch64 use these pidfd syscall numbers (Linux UAPI unistd.h).
    # Some Python/libc builds omit wrappers even on kernels supporting pidfds.
    if sys.platform != 'linux' or os.uname().machine not in ('x86_64', 'aarch64'):
        raise RecoveryError('This system cannot safely signal a legacy server by process handle')
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    result = libc.syscall(ctypes.c_long(number), *arguments)
    if result < 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    return result


def open_pidfd(pid):
    return os.pidfd_open(pid) if hasattr(os, 'pidfd_open') else linux_syscall(434, pid, 0)


def send_pidfd(descriptor, signum):
    if hasattr(signal, 'pidfd_send_signal'):
        signal.pidfd_send_signal(descriptor, signum)
    else:
        linux_syscall(424, descriptor, signum, ctypes.c_void_p(), 0)


def exited(descriptor, timeout):
    poller = select.poll()
    poller.register(descriptor, select.POLLIN)
    return bool(poller.poll(int(timeout * 1000)))


def stop_legacy(snapshot, descriptor):
    expected = snapshot['process']
    peer = expected['pid'], expected['uid']
    if process_info(expected['pid']) != expected or socket_peer(snapshot['socket']) != peer:
        raise RecoveryError('Legacy process or control socket changed; no signal sent')
    print(f"Stopping verified legacy app-server PID {expected['pid']}.", flush=True)
    try:
        send_pidfd(descriptor, signal.SIGTERM)
    except ProcessLookupError:
        # The verified process may have exited between inspection and signaling.
        pass
    if not exited(descriptor, STOP_TIMEOUT):
        if process_info(expected['pid']) != expected or socket_peer(snapshot['socket']) not in (None, peer):
            raise RecoveryError('Legacy process or control socket changed before forced shutdown')
        print('Legacy server did not stop gracefully; forcing that same process to exit.', flush=True)
        try:
            send_pidfd(descriptor, signal.SIGKILL)
        except ProcessLookupError:
            pass
        if not exited(descriptor, 5):
            raise RecoveryError('Legacy server did not exit')
    if socket_peer(snapshot['socket']) is not None:
        raise RecoveryError('Another server appeared on the Codex control socket')


def recover(snapshot):
    codex = snapshot['codex']
    lock = Path(snapshot['home']) / 'app-server-daemon/setup-recovery.lock'
    lock.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with lock.open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        # Another updater may have finished recovery while we waited for the lock.
        state = probe(codex)
        if matches(state):
            skip(state)
            return 0
        descriptor = open_pidfd(snapshot['process']['pid'])
        try:
            if inspect_legacy(codex) != snapshot:
                raise RecoveryError('Legacy server changed before recovery; leaving it untouched')
            stop_legacy(snapshot, descriptor)
        finally:
            os.close(descriptor)
        try:
            update = command(codex, UPDATE)
            emit(update)
        finally:
            # Restore availability even when package replacement fails.
            start = command(codex, [*snapshot['options'], 'app-server', 'daemon', 'start'])
            emit(start)
        if update.returncode or start.returncode:
            return update.returncode or start.returncode
        state = probe(codex)
        if not matches(state) or state.get('managedCodexVersion') != state['cliVersion']:
            raise RecoveryError('Recovered daemon does not report the updated CLI version')
        print(json.dumps(state), flush=True)
        print('Update complete. Legacy app-server recovered as an updated managed daemon.', flush=True)
        return 0


def launch_recovery(snapshot):
    directory = Path(tempfile.mkdtemp(prefix='codex-legacy-recovery-'))
    state_file = directory / 'state.json'
    state_file.write_text(json.dumps(snapshot))
    state_file.chmod(0o600)
    log_file = directory / 'recovery.log'
    print(f"Recovering legacy app-server PID {snapshot['process']['pid']}. Log: {log_file}", flush=True)
    with log_file.open('x') as log:
        log_file.chmod(0o600)
        # Survive a server shutdown that interrupts the calling tool/chat.
        worker = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--recover', str(state_file)],
                                  stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                  start_new_session=True, close_fds=True)
    status = worker.wait()
    print(log_file.read_text(), end='', flush=True)
    return status


def update_daemon(codex):
    state = probe(codex)
    if matches(state):
        skip(state)
        return 0
    result = command(codex, UPDATE)
    if result.returncode and UNMANAGED_ERROR in result.stderr:
        return launch_recovery(inspect_legacy(codex))
    emit(result)
    if result.returncode == 0:
        print('Update complete. Codex CLI and the managed app-server daemon package are synchronized.', flush=True)
    return result.returncode


def main(arguments):
    try:
        if len(arguments) == 2 and arguments[0] == '--recover':
            state_file = Path(arguments[1])
            try:
                return recover(json.loads(state_file.read_text()))
            finally:
                state_file.unlink(missing_ok=True)
        if len(arguments) != 1:
            raise RecoveryError('Usage: update_daemon.py CODEX_PATH')
        return update_daemon(arguments[0])
    except (RecoveryError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'Codex daemon update failed: {error}', file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
