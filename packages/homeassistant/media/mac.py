"""Forced SSH command running on macminim2 to play a Plezy series."""
import os
from pathlib import Path
import subprocess
import sys

PLEZY = Path.home() / ".local/bin/plezy"


def decode_command(raw):
    # Non-interactive SSH may omit UTF-8 locale variables; recover raw UTF-8 bytes cleanly.
    return os.fsencode(raw).decode("utf-8").strip()


def validate_series(name):
    if not name or len(name) > 120 or any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise ValueError("Expected a single-line series name (1-120 characters).")
    return name


def run_command(command):
    if command == "ping":
        return "ok"
    if not command.startswith("play "):
        raise ValueError("Expected 'ping' or 'play <series>'.")
    series = validate_series(command[5:].strip())
    if not PLEZY.exists():
        raise RuntimeError(f"plezy CLI not found at {PLEZY}.")
    env = dict(os.environ)
    env.setdefault("LC_ALL", "en_US.UTF-8")
    env["PATH"] = f"{Path.home() / '.local/bin'}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
    result = subprocess.run([str(PLEZY), "play", series], env=env, capture_output=True, text=True, timeout=45)
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise RuntimeError(f"plezy play failed: {detail}")
    return result.stdout.strip() or f"playing {series}"


if __name__ == "__main__":
    try:
        print(run_command(decode_command(os.environ.get("SSH_ORIGINAL_COMMAND", ""))))
    except (ValueError, UnicodeDecodeError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
