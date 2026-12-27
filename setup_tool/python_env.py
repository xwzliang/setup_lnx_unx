"""Select an isolated Python for pip without activating it in the user's shell."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .catalog import SetupError


def active():
    return sys.prefix != sys.base_prefix


def directory():
    if active():
        return Path(sys.prefix)
    major, minor = sys.version_info[:2]
    return Path.home() / ".venvs" / f"setup{major}{minor}"


def executable():
    # Resolving the bin/python3 symlink would lose the virtual environment.
    return sys.executable if active() else str(directory() / "bin/python3")


def description():
    action = "Use active" if active() else "Create or reuse"
    return f"{action} Python virtual environment: {directory()}"


def environment():
    root = directory()
    env = os.environ.copy()
    env.pop("PYTHONHOME", None)
    env["VIRTUAL_ENV"] = str(root)
    bin_dir = str(root / "bin")
    path = env.get("PATH", os.defpath)
    if path.partition(os.pathsep)[0] != bin_dir:
        env["PATH"] = bin_dir + os.pathsep + path
    return env


def check_destination():
    """Reject conflicting paths during preflight, without writing anything."""
    root = directory()
    if not active() and (root.is_symlink() or (root.exists() and not (root / "pyvenv.cfg").is_file())):
        raise SetupError(f"Refusing to overwrite existing virtual environment path: {root}")


def prepare():
    """Create only a missing setup environment, then verify the interpreter and pip."""
    check_destination()
    root = directory()
    if not active() and not root.exists():
        root.mkdir(mode=0o700, parents=True)
        try:
            subprocess.run([sys.executable, "-m", "venv", str(root)], check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            # Only this invocation's newly created directory can be incomplete.
            shutil.rmtree(root, ignore_errors=True)
            raise SetupError(f"Could not create {root}. Check that {sys.executable} supports venv "
                             "and ensurepip. On Ubuntu try ./setup install python3-venv --apply.") from exc

    # A stale symlink after a Python upgrade can silently select a different
    # interpreter. Never let a broken environment fall back to system pip.
    probe = """
import os, sys
if (sys.prefix == sys.base_prefix or not os.path.samefile(sys.prefix, sys.argv[1])
        or sys.version_info[:2] != tuple(map(int, sys.argv[2:]))):
    sys.exit('wrong virtual environment or Python version')
import pip
"""
    try:
        result = subprocess.run([executable(), "-I", "-c", probe, str(root), *map(str, sys.version_info[:2])],
                                text=True, capture_output=True, check=False)
    except OSError as exc:
        raise SetupError(f"Cannot run Python in virtual environment {root}: {exc}") from exc
    if result.returncode:
        raise SetupError(f"Cannot use virtual environment {root}: {result.stderr.strip()}")
