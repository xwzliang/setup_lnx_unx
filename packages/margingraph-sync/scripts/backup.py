"""Create a consistent backup snapshot of CouchDB data and Garage metadata on OMV."""

from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import tarfile

ROOT = Path.home() / ".local/share/margingraph-sync"
MOUNT = Path("/mnt/omv")
BACKUPS = MOUNT / "margingraph-sync/backups"
COMPOSE = ["docker", "compose"]


def main():
    os.umask(0o077)
    subprocess.run(["mountpoint", "-q", str(MOUNT)], check=True)
    if not (ROOT / "compose.yaml").exists():
        raise SystemExit(f"MarginGraph Sync is not installed in {ROOT}")
    BACKUPS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive = BACKUPS / f"margingraph-sync-meta-{stamp}.tar.gz"
    os.chdir(ROOT)
    subprocess.run(COMPOSE + ["stop", "couchdb", "garage"], check=True)
    try:
        with tarfile.open(archive, "w:gz") as tar:
            for name in ("couchdb/data", "garage/meta", "config", ".env", "garage-s3-credentials.json", "margingraph-connection.json"):
                target = ROOT / name
                if target.exists():
                    tar.add(target, arcname=name)
    finally:
        subprocess.run(COMPOSE + ["start", "couchdb", "garage"], check=True)
    print(f"Backed up metadata snapshot to {archive}")


if __name__ == "__main__":
    main()
