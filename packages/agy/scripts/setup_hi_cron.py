#!/usr/bin/env python3
"""Schedule three daily Antigravity greetings in the system timezone."""

import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

BEGIN = b"# BEGIN agy-hi-cron"
END = b"# END agy-hi-cron"
MODEL = "gemini-4-hydrogen-low"


def read_crontab():
    result = subprocess.run(
        ["crontab", "-l"], capture_output=True, env={**os.environ, "LC_ALL": "C"}
    )
    if result.returncode == 0:
        return result.stdout
    error = result.stderr.strip()
    if result.returncode == 1 and error.startswith((b"no crontab for ", b"crontab: no crontab for ")):
        return b""
    raise SystemExit(result.stderr.decode(errors="replace") or "Unable to read crontab.")


def update_block(before, command):
    lines = []
    inside = False
    for line in before.splitlines(keepends=True):
        marker = line.rstrip(b"\r\n")
        if marker == BEGIN and not inside:
            inside = True
        elif marker == END and inside:
            inside = False
        elif marker in (BEGIN, END):
            raise SystemExit("Repair the malformed agy-hi-cron block before installing.")
        elif not inside:
            lines.append(line)
    if inside:
        raise SystemExit("Missing END agy-hi-cron marker.")
    preserved = b"".join(lines)
    if preserved and not preserved.endswith(b"\n"):
        preserved += b"\n"
    jobs = [schedule + b" " + command for schedule in (b"0 5 * * *", b"5 10 * * *", b"10 15 * * *")]
    return preserved + b"\n".join([BEGIN, *jobs, END, b""])


def install():
    os.umask(0o077)
    agy = shutil.which("agy")
    if not agy or not shutil.which("crontab"):
        raise SystemExit("Install the agy CLI and crontab before running setup.")
    agy = os.path.abspath(agy)  # Keep the active launcher, including SSH wrappers.
    directory = Path.home() / ".local/share/agy-hi-cron"
    runner = directory / "run.py"
    command = shlex.join([sys.executable, str(runner), agy, MODEL])
    if any(char in command for char in "%\r\n"):
        raise SystemExit("Cron command paths cannot contain percent signs or newlines.")

    models = subprocess.run([agy, "models"], stdout=subprocess.PIPE, text=True)
    if models.returncode or MODEL not in models.stdout.split():
        raise SystemExit(f"Run agy to sign in, then confirm 'agy models' lists {MODEL}.")

    before = read_crontab()
    after = update_block(before, os.fsencode(command))
    (directory / "work").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        staged = Path(tmp) / "run.py"
        shutil.copyfile(Path(__file__).with_name("hi_runner.py"), staged)
        backup = directory / "crontab.before-first-install"
        if not backup.exists():
            backup.write_bytes(before)
        if read_crontab() != before:
            raise SystemExit("Crontab changed during setup. Rerun to include the latest changes.")
        staged.replace(runner)
        if before != after:
            subprocess.run(["crontab", "-"], input=after, check=True)
        if read_crontab() != after:
            raise SystemExit("Installed crontab differs from the requested schedule. Check crontab -l.")
    print(f"Scheduled {MODEL} daily at 05:00, 10:05, and 15:10 in the system timezone.")
    print(f"Latest run log: {directory / 'latest.log'}")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    install()
