"""Switch the paired stereo group. Executed by HA Core, with a 60 s service limit."""
import fcntl
from pathlib import Path
import re
import subprocess
import sys

CONFIG = Path("/config/.ssh/stereo.conf")
OTHER = {"macminim2": "macminim4", "macminim4": "macminim2"}


class OfflineError(RuntimeError):
    """Raised when the target host cannot be reached over SSH."""


def configured_hosts():
    if not CONFIG.exists():
        return list(OTHER)
    return re.findall(r"^Host\s+(\S+)\s*$", CONFIG.read_text(), flags=re.MULTILINE)


def command(host, action):
    try:
        result = subprocess.run(["ssh", "-F", str(CONFIG), host, action],
                                capture_output=True, text=True, timeout=26)
    except subprocess.TimeoutExpired:
        raise OfflineError(f"{host} is offline: SSH timed out") from None
    state = result.stdout.strip()
    if result.returncode == 255:
        detail = result.stderr.strip() or "no SSH response"
        raise OfflineError(f"{host} is offline: {detail}")
    if result.returncode or state not in ("connected", "disconnected"):
        raise RuntimeError(f"{host} {action} failed: {result.stderr.strip() or state}")
    return state


def _handoff(target, sources):
    # Confirm the target is reachable and paired before changing any source.
    command(target, "status")
    active = [source for source in sources if command(source, "status") == "connected"]
    for source in active:
        command(source, "disconnect")
    try:
        command(target, "connect")
    except (RuntimeError, subprocess.TimeoutExpired):
        for source in active:
            command(source, "connect")
        raise


def switch(target):
    hosts = configured_hosts()
    if CONFIG.exists() and target in hosts:
        sources = [host for host in hosts if host != target]
    else:
        sources = [OTHER[target]]
    _handoff(target, sources)


def ensure(target):
    # Return immediately when target already holds the speakers.
    if command(target, "status") == "connected":
        return
    hosts = configured_hosts()
    if CONFIG.exists() and target in hosts:
        sources = [host for host in hosts if host != target]
    else:
        sources = [OTHER[target]]
    active = []
    for source in sources:
        try:
            if command(source, "status") == "connected":
                active.append(source)
        except OfflineError:
            # An offline peer cannot be holding the Bluetooth speakers.
            continue
    for source in active:
        command(source, "disconnect")
    try:
        command(target, "connect")
    except (RuntimeError, subprocess.TimeoutExpired):
        for source in active:
            command(source, "connect")
        raise


def toggle(first, second):
    first_state = command(first, "status")
    if first_state == "connected":
        target, source, active = second, first, True
        command(target, "status")
    else:
        target, source = first, second
        active = command(source, "status") == "connected"
    if active:
        command(source, "disconnect")
    try:
        command(target, "connect")
    except (RuntimeError, subprocess.TimeoutExpired):
        if active:
            command(source, "connect")
        raise


if __name__ == "__main__":
    try:
        with CONFIG.open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if len(sys.argv) == 4 and sys.argv[1] == "toggle":
                toggle(sys.argv[2], sys.argv[3])
            elif len(sys.argv) == 3 and sys.argv[1] == "ensure":
                ensure(sys.argv[2])
            elif len(sys.argv) == 2:
                switch(sys.argv[1])
            else:
                raise RuntimeError("Expected TARGET, ensure TARGET, or toggle HOST_A HOST_B")
    except OfflineError as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
    except BlockingIOError:
        sys.exit("A stereo switch is already running.")
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
