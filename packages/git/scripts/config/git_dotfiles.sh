#!/usr/bin/env bash
set -euo pipefail

dotfiles_dir="${SETUP_DOTFILES_DIR:-$HOME/git/dotfiles}"
repo_url="https://github.com/xwzliang/dotfiles.git"
origin_pattern='^(https://github\.com/|git@github\.com:|ssh://git@github\.com/)xwzliang/dotfiles(\.git)?/?$'

if [[ -d "$dotfiles_dir/.git" ]]; then
    origin="$(git -C "$dotfiles_dir" remote get-url origin)"
    if [[ ! "$origin" =~ $origin_pattern ]]; then
        echo "Expected xwzliang/dotfiles as origin for $dotfiles_dir (got: $origin)" >&2
        exit 1
    fi
elif [[ -e "$dotfiles_dir" || -L "$dotfiles_dir" ]]; then
    echo "Existing path is not a Git checkout: $dotfiles_dir" >&2
    exit 1
else
    mkdir -p "$(dirname "$dotfiles_dir")"
    git clone "$repo_url" "$dotfiles_dir"
fi

installer="$dotfiles_dir/install.sh"
if [[ ! -f "$installer" ]]; then
    echo "Missing installer: $installer" >&2
    exit 1
fi

bash "$installer" --git-only
status_output="$(bash "$installer" status --git-only)"
printf '%s\n' "$status_output"
if [[ "$status_output" != *"[OK]"* ]]; then
    echo "Verification failed for $HOME/.gitconfig" >&2
    exit 1
fi
