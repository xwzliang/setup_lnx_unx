#!/usr/bin/env bash
set -euo pipefail
if [[ -z ${SETUP_REPO_ROOT:-} ]]; then
    setup_location=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
    while [[ ! -d "$setup_location/setup_tool" ]]; do
        [[ "$setup_location" != / ]] || { echo "Cannot locate setup repository" >&2; exit 1; }
        setup_location=$(dirname "$setup_location")
    done
    SETUP_REPO_ROOT=$setup_location
fi
"${SETUP_PYTHON:-python3}" - "$SETUP_REPO_ROOT" <<'PYPROFILE'
import sys
sys.path.insert(0, sys.argv[1])
from setup_tool import managers
from setup_tool.catalog import SetupError, load_catalog, detect_os
from setup_tool.cli import main
names = ['apt-mirror-updater', 'black', 'coursera-dl', 'docker-compose', 'flake8', 'isort', 'jedi', 'lastversion', 'matplotlib', 'numpy', 'pandas', 'pipenv', 'pulsemixer', 'pyright', 'python-lsp-server', 'rerun', 'rope', 'scikit-learn', 'trepan3k', 'virtualenv']
items, target = load_catalog(), detect_os()
packages = []
for name in names:
    method = items[name].get("install", {}).get(target)
    if not method:
        print(f"Skipping {name}: no managed method on {target}")
        continue
    if managers.macos_python38(target):
        if name == "docker-compose":
            print("Skipping legacy docker-compose on macOS Python 3.8: incompatible Docker SDK. Use docker compose.", flush=True)
            continue
        if method["manager"] != "pip":
            raise SystemExit(f"Expected a pip method for {name}")
        packages.append(method["package"])
        continue
    status = main(["install", name, "--os", target, "--apply"])
    if status:
        raise SystemExit(status)
if packages:
    try:
        managers.require("pip")
        managers.run_commands("pip", managers.pip_upgrade_commands(packages))
    except SetupError as exc:
        raise SystemExit(str(exc))
PYPROFILE
