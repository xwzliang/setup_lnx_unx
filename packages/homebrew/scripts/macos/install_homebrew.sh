#!/usr/bin/env bash
set -euo pipefail

if [[ "${SETUP_OS:-}" != "macos" && "$(uname -s)" != "Darwin" ]]; then
    echo "This recipe only supports macOS." >&2
    exit 1
fi

INSTALL_URL="https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"

find_brew() {
    if command -v brew >/dev/null 2>&1; then
        command -v brew
        return 0
    fi
    local candidate
    for candidate in /opt/homebrew/bin/brew /usr/local/bin/brew; do
        if [[ -x "$candidate" ]]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

print_shellenv_hint() {
    local brew_bin="$1"
    if ! command -v brew >/dev/null 2>&1; then
        echo "Homebrew is installed at ${brew_bin}, but 'brew' is not yet on PATH."
        echo "To enable it in your shell, run:"
        echo "  eval \"\$(${brew_bin} shellenv)\""
    fi
}

if existing_brew="$(find_brew)"; then
    echo "Homebrew is already installed: ${existing_brew}"
    print_shellenv_hint "$existing_brew"
    exit 0
fi

installer="$(mktemp "${TMPDIR:-/tmp}/homebrew-install.XXXXXX")"
trap 'rm -f "$installer"' EXIT

echo "Downloading official Homebrew installer..."
curl -fsSL "$INSTALL_URL" -o "$installer"

echo "Running official Homebrew installer..."
/bin/bash "$installer"

if installed_brew="$(find_brew)"; then
    echo "Homebrew installation complete: ${installed_brew}"
    print_shellenv_hint "$installed_brew"
else
    echo "Homebrew installer finished, but 'brew' was not found on PATH or in /opt/homebrew/bin or /usr/local/bin." >&2
    exit 1
fi
