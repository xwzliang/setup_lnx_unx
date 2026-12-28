"""Switch the paired stereo group. Executed by HA Core, with a 60 s service limit."""
import fcntl
from pathlib import Path
import subprocess
import sys

CONFIG = Path("/config/.ssh/stereo.conf")
OTHER = {"macminim2": "macminim4", "macminim4": "macminim2"}


def command(host, action):
    result = subprocess.run(["ssh", "-F", str(CONFIG), host, action],
                            capture_output=True, text=True, timeout=26)
    state = result.stdout.strip()
    if result.returncode or state not in ("connected", "disconnected"):
        raise RuntimeError(f"{host} {action} failed: {result.stderr.strip() or state}")
    return state


def switch(target):
    source = OTHER[target]
    # Confirm the target is reachable and paired before changing the source.
    command(target, "status")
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
            switch(sys.argv[1])
    except BlockingIOError:
        sys.exit("A stereo switch is already running.")
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
