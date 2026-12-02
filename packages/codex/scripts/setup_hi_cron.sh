#!/bin/sh
# Both recipe names use the same Codex schedule and argument handling.
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
exec bash -e -o pipefail "$script_dir/../../codex-cron/scripts/workflows/setup_codex_hi_cron.sh" "$@"
