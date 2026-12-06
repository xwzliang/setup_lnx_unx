#!/usr/bin/env bash
# Standalone Codex updater: https://learn.chatgpt.com/docs/cli
set -euo pipefail
if [[ $# -gt 0 ]]; then
    echo 'Usage: update.sh (updates an existing standalone Codex installation)' >&2
    exit 2
fi
codex_path=$(command -v codex) || { echo 'Codex is not on PATH; install it separately first.' >&2; exit 1; }
# Follow links without requiring GNU readlink (also works on macOS).
resolved=$codex_path
while [[ -L "$resolved" ]]; do
    target=$(readlink "$resolved")
    if [[ "$target" == /* ]]; then resolved=$target; else resolved="$(dirname "$resolved")/$target"; fi
done
case "$resolved" in
    */packages/standalone/*/bin/codex) ;;
    *) echo 'This updater requires a standalone Codex installation. For npm use: npm install -g @openai/codex@latest; for Homebrew use: brew upgrade --cask codex' >&2; exit 1 ;;
esac
command -v curl >/dev/null || { echo 'curl is required.' >&2; exit 1; }
command -v python3 >/dev/null || { echo 'python3 is required.' >&2; exit 1; }
"$codex_path" --version
installer=$(mktemp)
trap 'rm -f "$installer"' EXIT
curl --fail --silent --show-error --location https://chatgpt.com/codex/install.sh --output "$installer"
CODEX_NON_INTERACTIVE=1 sh "$installer"
"$codex_path" --version
# Only skip replacement when the updated CLI confirms a matching running server.
# A stopped daemon or an unavailable version probe still needs the update path.
if daemon_version=$("$codex_path" app-server daemon version 2>/dev/null) &&
    python3 - "$daemon_version" <<'PY'
import json
import sys

try:
    version = json.loads(sys.argv[1])
except ValueError:
    sys.exit(1)
if not isinstance(version, dict):
    sys.exit(1)
cli_version = version.get("cliVersion")
sys.exit(0 if (
    version.get("status") == "running"
    and isinstance(cli_version, str) and cli_version
    and version.get("appServerVersion") == cli_version
) else 1)
PY
then
    printf '%s\n' "$daemon_version"
    echo 'Update complete. Running app-server daemon already matches the updated CLI; restart skipped.'
    exit 0
fi
# The daemon owns a separate package; restarting alone can still run an old build.
# This copies the updated CLI package and restarts an existing managed daemon.
"$codex_path" app-server daemon update --from-cli --yes
echo 'Update complete. Codex CLI and the managed app-server daemon package are synchronized.'
