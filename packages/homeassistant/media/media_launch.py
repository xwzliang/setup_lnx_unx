"""Launch a configured series or game over SSH. Executed by HA Core."""
import json
from pathlib import Path
import subprocess
import sys

SSH_CONFIG = Path("/config/.ssh/media.conf")
MEDIA_CONFIG = Path("/config/media_config.json")


class OfflineError(RuntimeError):
    """Raised when the target host cannot be reached over SSH."""


def ssh_run(host, remote_cmd, timeout=50):
    try:
        result = subprocess.run(
            ["ssh", "-F", str(SSH_CONFIG), host, remote_cmd],
            capture_output=True, text=True, encoding="utf-8", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise OfflineError(f"{host} is offline: SSH timed out") from None
    if result.returncode == 255:
        detail = result.stderr.strip() or "no SSH response"
        raise OfflineError(f"{host} is offline: {detail}")
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise RuntimeError(f"{host} command failed: {detail}")
    return result.stdout.strip()


def load_config():
    return json.loads(MEDIA_CONFIG.read_text(encoding="utf-8"))


def launch(kind):
    cfg = load_config()
    if kind == "series":
        host = cfg["series"].get("host", "macminim2")
        name = cfg["series"]["name"]
        remote_cmd = f"play {name}"
    elif kind == "game":
        host = cfg["game"].get("host", "win")
        name = cfg["game"]["name"]
        remote_cmd = f"start {name}"
    else:
        raise ValueError("Expected 'series' or 'game'.")
    ssh_run(host, "ping", timeout=10)
    return ssh_run(host, remote_cmd, timeout=50)


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError("Expected 'series' or 'game'.")
        print(launch(sys.argv[1]))
    except OfflineError as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
    except (ValueError, KeyError, OSError, RuntimeError, json.JSONDecodeError) as exc:
        sys.exit(str(exc))
