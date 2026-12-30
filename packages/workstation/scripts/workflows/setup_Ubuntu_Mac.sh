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
# Explicit workstation profile; each package uses its canonical manifest.
if [[ ${SETUP_OS:-} == macos ]]; then
    "$SETUP_REPO_ROOT/setup" configure macos-settings --recipe imac-smb --apply
fi
for package in git curl vim python3 tmux zsh; do
    "$SETUP_REPO_ROOT/setup" setup "$package" --apply
done
if [[ ${SETUP_OS:-} == macos ]]; then
    "$SETUP_REPO_ROOT/setup" install pyyaml --apply
fi
"$SETUP_REPO_ROOT/setup" configure directories --apply
