#!/usr/bin/env python3
"""Install or remove three daily Antigravity greetings in the system timezone."""

import argparse
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile

from hi_runner import account_environment

BEGIN = b"# BEGIN agy-hi-cron"
END = b"# END agy-hi-cron"
MODEL = "gemini-4-hydrogen-low"
INSTALL_URL = "https://antigravity.google/cli/install.sh"
SCHEDULE = ((5, 0), (10, 5), (15, 10))
LABEL = "local.agy-hi-cron"


def find_or_install_agy():
    user_bin = Path.home() / ".local/bin"
    search_path = os.pathsep.join([os.environ.get("PATH", os.defpath), str(user_bin)])
    agy = shutil.which("agy", path=search_path)
    if agy:
        return os.path.abspath(agy)  # Preserve the active launcher, including wrappers.

    if not shutil.which("curl") or not shutil.which("bash"):
        raise SystemExit("Installing the Antigravity CLI requires curl and bash.")
    print("Installing the Antigravity CLI with Google's installer...", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        installer = Path(tmp) / "install.sh"
        subprocess.run(["curl", "-fsSL", "-o", installer, INSTALL_URL], check=True)
        subprocess.run(["bash", installer, "-d", user_bin], check=True)
    agy = shutil.which("agy", path=search_path)
    if not agy:
        raise SystemExit(f"The installer finished but agy was not found on PATH or in {user_bin}.")
    return os.path.abspath(agy)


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


def without_greeting_block(before):
    lines = []
    inside = False
    for line in before.splitlines(keepends=True):
        marker = line.rstrip(b"\r\n")
        if marker == BEGIN and not inside:
            inside = True
        elif marker == END and inside:
            inside = False
        elif marker in (BEGIN, END) or (inside and marker.startswith((b"# BEGIN ", b"# END "))):
            raise SystemExit("Repair the malformed agy-hi-cron block before changing the schedule.")
        elif not inside:
            lines.append(line)
    if inside:
        raise SystemExit("Missing END agy-hi-cron marker.")
    return b"".join(lines)


def update_block(before, command):
    preserved = without_greeting_block(before)
    if preserved and not preserved.endswith(b"\n"):
        preserved += b"\n"
    jobs = [f"{minute} {hour} * * * ".encode() + command for hour, minute in SCHEDULE]
    return preserved + b"\n".join([BEGIN, *jobs, END, b""])


def write_crontab(before, after):
    if read_crontab() != before:
        raise SystemExit("Crontab changed during setup. Rerun to include the latest changes.")
    if before != after:
        subprocess.run(["crontab", "-"], input=after, check=True)
        if read_crontab() != after:
            raise SystemExit("Installed crontab differs from the requested schedule. Check crontab -l.")


def configure_launch_agent(arguments=None):
    domain = f"gui/{os.getuid()}"
    service = f"{domain}/{LABEL}"
    plist = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    probe = subprocess.run(["launchctl", "print", service], capture_output=True)
    if probe.returncode not in (0, 113, 125):  # Service or GUI domain may be absent.
        raise SystemExit(probe.stderr.decode(errors="replace"))
    loaded = probe.returncode == 0
    if arguments is None:
        if loaded:
            subprocess.run(["launchctl", "bootout", service], check=True)
        plist.unlink(missing_ok=True)
        return

    subprocess.run(["launchctl", "print", domain], stdout=subprocess.DEVNULL, check=True)
    definition = plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": arguments,
        "StartCalendarInterval": [{"Hour": hour, "Minute": minute} for hour, minute in SCHEDULE],
    })
    previous = plist.read_bytes() if plist.exists() else None
    subprocess.run(["launchctl", "enable", service], check=True)
    if loaded and previous == definition:
        return
    plist.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=plist.parent) as tmp:
        staged = Path(tmp) / "agent.plist"
        staged.write_bytes(definition)
        if loaded:
            subprocess.run(["launchctl", "bootout", service], check=True)
        staged.replace(plist)
        try:
            subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)
        except subprocess.CalledProcessError:
            if previous is None:
                plist.unlink()
            else:
                staged.write_bytes(previous)
                staged.replace(plist)
                if loaded:
                    subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)
            raise


def remove(macos):
    before = read_crontab()
    after = without_greeting_block(before)
    if macos:
        configure_launch_agent()
    write_crontab(before, after)
    print("No Antigravity greetings scheduled.")


def check_account(agy):
    def models():
        return subprocess.run([agy, "models"], env=account_environment(), capture_output=True,
                              text=True, stdin=subprocess.DEVNULL)

    result = models()
    if result.returncode == 0 and MODEL in result.stdout.split():
        return
    message = (result.stdout + result.stderr).lower()
    needs_login = any(word in message for word in ("sign in", "log in", "not logged in", "unauthenticated"))
    if needs_login and sys.stdin.isatty() and sys.stdout.isatty():
        print("Sign in to Antigravity, then exit agy to finish scheduling.", flush=True)
        subprocess.run([agy], check=True)
        result = models()
        if result.returncode == 0 and MODEL in result.stdout.split():
            return
    cli = shlex.quote(agy)
    raise SystemExit(f"Could not verify {MODEL} with the saved account. Unlock your keyring or run "
                     f"{cli} to sign in, check {cli} models, then rerun setup.")


def install(macos):
    os.umask(0o077)
    agy = find_or_install_agy()
    directory = Path.home() / ".local/share/agy-hi-cron"
    runner = directory / "run.py"
    arguments = [sys.executable, str(runner), agy, MODEL]
    command = shlex.join(arguments)
    if not macos and any(char in command for char in "%\r\n"):
        raise SystemExit("Cron command paths cannot contain percent signs or newlines.")

    check_account(agy)

    before = read_crontab()
    after = without_greeting_block(before) if macos else update_block(before, os.fsencode(command))
    (directory / "work").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        staged = Path(tmp) / "run.py"
        shutil.copyfile(Path(__file__).with_name("hi_runner.py"), staged)
        backup = directory / "crontab.before-first-install"
        if not backup.exists():
            backup.write_bytes(before)
        staged.replace(runner)
        if macos:
            configure_launch_agent(arguments)
        write_crontab(before, after)
    print(f"Scheduled {MODEL} daily at 05:00, 10:05, and 15:10 in the system timezone.")
    print(f"Latest run log: {directory / 'latest.log'}")


def main(macos):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remove", action="store_true", help="Remove the Antigravity greeting schedule.")
    args = parser.parse_args()
    if not shutil.which("crontab"):
        raise SystemExit("Install crontab before running setup.")
    if args.remove:
        remove(macos)
    else:
        install(macos)


if __name__ == "__main__":
    main(sys.platform == "darwin")
