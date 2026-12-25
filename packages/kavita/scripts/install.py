"""Deploy Kareadita/Kavita reading server with Docker Compose."""

import ipaddress
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request

ROOT = Path.home() / ".local/share/kavita"
DEFAULT_BOOKS_DIR = "/mnt/omv/books"
OMV_MOUNT = Path("/mnt/omv")
COMPOSE = ["docker", "compose"]


def run(*cmd, **kwargs):
    return subprocess.run(cmd, check=True, **kwargs)


def detect_timezone():
    tz_file = Path("/etc/timezone")
    if tz_file.is_file():
        value = tz_file.read_text().strip()
        if re.fullmatch(r"[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*", value):
            return value
    localtime = Path("/etc/localtime")
    if localtime.is_symlink():
        target = str(localtime.resolve())
        marker = "/zoneinfo/"
        if marker in target:
            return target.split(marker, 1)[1]
    return "UTC"


def validate_network(address, port):
    ip = ipaddress.IPv4Address(address)
    if not ip.is_private or ip.is_unspecified or ip.is_reserved or ip.is_link_local:
        raise ValueError("Use a private LAN IPv4 address or loopback")
    try:
        port_num = int(port)
    except ValueError as exc:
        raise ValueError("Port must be an integer between 1024 and 65535") from exc
    if not (1024 <= port_num <= 65535):
        raise ValueError("Port must be between 1024 and 65535")
    return str(ip), str(port_num)


def validate_timezone(tz):
    if not re.fullmatch(r"[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*", tz):
        raise ValueError(f"Invalid timezone: {tz}")
    return tz


def validate_books_dir(books_dir, omv_mount=OMV_MOUNT):
    path = Path(books_dir)
    if not path.is_absolute():
        raise ValueError(f"BOOKS_DIR must be an absolute path: {books_dir}")
    if path.is_symlink():
        raise ValueError(f"Refusing symlinked BOOKS_DIR: {path}")
    resolved = path.resolve()
    if omv_mount == resolved or omv_mount in resolved.parents:
        if not omv_mount.is_mount():
            raise ValueError(f"Mount the OMV share at {omv_mount} before deploying.")
    if not path.is_dir():
        raise ValueError(f"BOOKS_DIR does not exist or is not a directory: {path}")
    if not os.access(path, os.R_OK | os.X_OK):
        raise ValueError(f"BOOKS_DIR is not readable: {path}")
    return str(path)


def parse_env(env_path):
    saved = {}
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                saved[key.strip()] = value.strip()
    return saved


def configure_env(
    root,
    address_override=None,
    port_override=None,
    books_dir_override=None,
    tz_override=None,
    omv_mount=OMV_MOUNT,
):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    (root / "config").mkdir(parents=True, exist_ok=True)

    env_path = root / ".env"
    saved = parse_env(env_path)
    if not saved and (root / "config").exists() and any((root / "config").iterdir()):
        raise ValueError("Existing Kavita config found without .env. Restore configuration first.")

    address = address_override or saved.get("KAVITA_ADDRESS", "127.0.0.1")
    port = port_override or saved.get("KAVITA_PORT", "5000")
    books_dir = books_dir_override or saved.get("KAVITA_BOOKS_DIR", DEFAULT_BOOKS_DIR)
    tz = tz_override or saved.get("KAVITA_TZ") or detect_timezone()

    address, port = validate_network(address, port)
    tz = validate_timezone(tz)
    books_dir = validate_books_dir(books_dir, omv_mount=omv_mount)

    if saved and (
        address != saved.get("KAVITA_ADDRESS")
        or port != saved.get("KAVITA_PORT")
        or books_dir != saved.get("KAVITA_BOOKS_DIR")
    ):
        raise ValueError("Refusing to change the existing Kavita URL, binding, or books directory")

    lines = [
        f"KAVITA_ADDRESS={address}",
        f"KAVITA_PORT={port}",
        f"KAVITA_BOOKS_DIR={books_dir}",
        f"KAVITA_TZ={tz}",
    ]
    env_path.write_text("\n".join(lines) + "\n")
    os.chmod(env_path, 0o600)

    return {
        "address": address,
        "port": port,
        "books_dir": books_dir,
        "tz": tz,
    }


def wait_ready(address, port, timeout_seconds=90):
    url = f"http://{address}:{port}/"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with opener.open(url, timeout=5) as resp:
                if 200 <= resp.status < 400:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(2)
    raise SystemExit(f"Kavita readiness check failed at {url}. Inspect docker compose logs in {ROOT}")


def main():
    os.umask(0o077)
    run(*COMPOSE, "version")
    cfg = configure_env(
        ROOT,
        address_override=os.getenv("SETUP_BIND_ADDRESS"),
        port_override=os.getenv("SETUP_PORT"),
        books_dir_override=os.getenv("SETUP_BOOKS_DIR"),
        tz_override=os.getenv("SETUP_TZ"),
    )
    script_dir = Path(__file__).resolve().parent
    shutil.copyfile(script_dir / "compose.yaml", ROOT / "compose.yaml")
    os.chmod(ROOT / "compose.yaml", 0o644)

    os.chdir(ROOT)
    run(*COMPOSE, "up", "-d")
    wait_ready(cfg["address"], cfg["port"])

    print(
        f"Kavita is running at http://{cfg['address']}:{cfg['port']} "
        f"(books mounted read-only from {cfg['books_dir']} at /books)."
    )


if __name__ == "__main__":
    main()
