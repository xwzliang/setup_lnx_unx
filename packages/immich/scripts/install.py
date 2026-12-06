"""Install the Immich Compose project on the host with media on OMV."""

import fcntl
import ipaddress
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryFile


MOUNT = Path("/mnt/omv")
COMPOSE_FILE = Path(__file__).with_name("compose.yaml")
DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]


def prepare_media(mount):
    if mount.is_symlink() or not mount.is_mount():
        raise ValueError(f"Mount the OMV share at {mount} before installing Immich.")
    photos = mount / "photos"
    if photos.is_symlink():
        raise ValueError(f"{photos} must be a directory on the OMV share.")
    photos.mkdir(exist_ok=True)
    with TemporaryFile(dir=photos, prefix=".immich-write-") as probe:
        probe.write(b"Immich storage check\n")
        probe.flush()


def docker(*args, capture_output=False):
    # Compose normally gives shell variables precedence over the private .env.
    env = {
        key: value for key, value in os.environ.items()
        if key not in {"DB_PASSWORD", "IMMICH_BIND_ADDRESS", "DOCKER_CONTEXT"}
        and not key.startswith("COMPOSE_")
    }
    return subprocess.run([*DOCKER, *args], check=True, text=True,
                          capture_output=capture_output, env=env).stdout


def write_config(path, content):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                            delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(content)
            temporary.close()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def configure(state, requested_address):
    env_file = state / ".env"
    settings = {}
    if env_file.exists():
        env_file.chmod(0o600)
        settings = dict(line.split("=", 1) for line in env_file.read_text().splitlines() if line)
        if not settings.get("DB_PASSWORD"):
            raise ValueError(f"Restore the database password in {env_file}.")
    else:
        volumes = docker("volume", "ls", "--format", "{{.Name}}", capture_output=True)
        containers = docker("ps", "-aq", "--filter", "label=com.docker.compose.project=immich",
                            capture_output=True)
        if "immich_postgres" in volumes.splitlines() or containers.strip():
            raise ValueError(f"An Immich project already exists. Restore its configuration at {env_file}.")
        settings["DB_PASSWORD"] = secrets.token_hex(32)

    address = str(ipaddress.IPv4Address(
        requested_address or settings.get("IMMICH_BIND_ADDRESS", "127.0.0.1")
    ))
    settings["IMMICH_BIND_ADDRESS"] = address
    write_config(env_file, "".join(f"{key}={value}\n" for key, value in settings.items()))
    write_config(state / "compose.yaml", COMPOSE_FILE.read_text())
    return address


def main():
    try:
        docker("compose", "version", "--short", capture_output=True)
        prepare_media(MOUNT)
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        state = (config_home / "immich").resolve()
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (state / "install.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            address = configure(state, os.environ.get("SETUP_BIND_ADDRESS"))
            docker("compose", "--project-directory", str(state), "-p", "immich",
                   "-f", str(state / "compose.yaml"), "--env-file", str(state / ".env"),
                   "up", "-d", "--wait", "--wait-timeout", "300")
        print(f"Immich is ready at http://{address}:2283. Create the first admin account there.")
        return 0
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip() if error.stderr else str(error)
        print(f"Immich setup failed. {detail}", file=sys.stderr)
    except (OSError, ValueError) as error:
        print(f"Immich setup failed. {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
