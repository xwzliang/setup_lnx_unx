"""Installed by setup_hi_cron.py. Run one greeting and record the result."""

from datetime import datetime
import fcntl
import os
from pathlib import Path
import subprocess
import sys


def account_environment():
    # Use agy's local keyring lookup even when setup was started over SSH.
    env = os.environ.copy()
    for key in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"):
        env.pop(key, None)
    if sys.platform.startswith("linux"):
        bus = Path(f"/run/user/{os.getuid()}/bus")
        if bus.is_socket():
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
    return env


def run(agy, model):
    os.umask(0o077)
    directory = Path(__file__).resolve().parent
    with (directory / "last-slot").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        slot = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %z")
        lock.seek(0)
        if lock.read() == slot:
            return 0
        lock.truncate(0)
        lock.write(slot)
        lock.flush()

        with (directory / "latest.log").open("w") as log:
            print(f"Scheduled run: {slot}", file=log, flush=True)
            try:
                result = subprocess.run(
                    [agy, "--model", model, "--print-timeout", "5m", "-p",
                     "Reply only hi. Do not use tools."],
                    cwd=directory / "work", stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT,
                    env={**account_environment(), "PATH": os.pathsep.join(
                        [os.path.dirname(agy), "/usr/local/bin", "/opt/homebrew/bin", os.defpath]
                    )},
                )
                status = result.returncode
            except OSError as exc:
                print(exc, file=log)
                status = 1
            print(f"\nExit status: {status}", file=log)
            return status


if __name__ == "__main__":
    sys.exit(run(*sys.argv[1:]))
