"""Install the official Linux Blender build for the current user."""

import hashlib
import os
from pathlib import Path
import platform
import sys
import tarfile
import tempfile
from urllib.request import urlopen


RELEASE = "blender-5.3.0-linux-x64"
URL = f"https://download.blender.org/release/Blender5.3/{RELEASE}.tar.xz"
SHA256 = "dacb8264197a3f7fda6001285a5a506fc97ee943881261c2c3bd63c882f22e05"


def install():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("This Blender installer requires x86-64 Linux.")

    destination = Path.home() / ".local/opt" / RELEASE
    binary = destination / "blender"
    launcher = Path.home() / ".local/bin/blender"

    def launcher_matches():
        return launcher.is_symlink() and launcher.readlink() == binary

    if (launcher.exists() or launcher.is_symlink()) and not launcher_matches():
        raise FileExistsError(f"Blender launcher already exists: {launcher}")

    if not (binary.is_file() and os.access(binary, os.X_OK)):
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f"Blender install directory already exists: {destination}")
        if not hasattr(tarfile, "data_filter"):
            raise ValueError("Blender installation requires Python with tarfile.data_filter.")

        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
            staging = Path(temporary)
            archive = staging / f"{RELEASE}.tar.xz"
            digest = hashlib.sha256()
            print(f"Downloading {URL}", flush=True)
            with urlopen(URL, timeout=120) as response, archive.open("wb") as output:
                while chunk := response.read(1024 * 1024):
                    digest.update(chunk)
                    output.write(chunk)
            if digest.hexdigest() != SHA256:
                raise ValueError(f"SHA-256 mismatch for {archive.name}.")

            with tarfile.open(archive, "r:xz") as bundle:
                bundle.extractall(staging, filter="data")
            unpacked = staging / RELEASE
            executable = unpacked / "blender"
            if not (executable.is_file() and os.access(executable, os.X_OK)):
                raise ValueError(f"{archive.name} does not contain an executable Blender binary.")
            try:
                unpacked.rename(destination)
            except OSError:
                if not (binary.is_file() and os.access(binary, os.X_OK)):
                    raise

    launcher.parent.mkdir(parents=True, exist_ok=True)
    try:
        launcher.symlink_to(binary)
    except FileExistsError:
        if not launcher_matches():
            raise
    print(f"Blender is ready at {launcher}")


if __name__ == "__main__":
    try:
        install()
    except (OSError, ValueError, tarfile.TarError) as exc:
        sys.exit(f"Blender: {exc}")
