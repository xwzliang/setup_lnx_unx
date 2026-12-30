"""Run with automation_remote helpers inside the Home Assistant SSH app."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

os.umask(0o077)
worker, files = json.load(sys.stdin)
with tempfile.TemporaryDirectory() as directory:
    (Path(directory) / "automation_remote.py").write_text(worker)
    sys.path.insert(0, directory)
    from automation_remote import CONFIG, check_layout, check_core, reload_domain, replace
    sys.path.pop(0)

check_layout()
expected = {".ssh/media.conf", ".ssh/media_hosts", "media_config.json", "media_launch.py", "packages/media.yaml"}
if set(files) != expected:
    sys.exit("Unexpected media configuration files")
domains = ["shell_command", "script", "automation"]
directory = CONFIG / ".automation-deploy-backups"
directory.mkdir(mode=0o700, exist_ok=True)
if directory.is_symlink() or directory.stat().st_mode & 0o077:
    sys.exit("Expected a private backup directory")
with (directory / "deploy.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    backups = {}
    backup = None
    reloading = False
    try:
        for name, text in files.items():
            path = CONFIG / name
            if path.is_symlink():
                sys.exit(f"Refusing to replace symlink {name}")
            if path.exists() and path.read_text(encoding="utf-8") == text:
                continue
            if backup is None:
                backup = Path(tempfile.mkdtemp(prefix="media-", dir=directory))
            if path.exists():
                previous = backup / name
                previous.parent.mkdir(exist_ok=True)
                shutil.copy2(path, previous)
                backups[path] = previous
            else:
                backups[path] = None
            replace(path, text, (CONFIG / ".ssh/media_ed25519").stat())
        check_core()
        if not backups:
            print("Media launch configuration unchanged. Core check passed.")
        else:
            reloading = True
            for domain in domains:
                reload_domain(domain)
            print(f"Media launch controls loaded. Previous files saved in {backup}")
    except BaseException:
        for path, previous in backups.items():
            if path.is_file() and path.read_text(encoding="utf-8") == files[str(path.relative_to(CONFIG))]:
                if previous is None:
                    path.unlink()
                else:
                    replace(path, previous.read_text(encoding="utf-8"), previous.stat())
        if reloading:
            for domain in domains:
                reload_domain(domain)
        raise
