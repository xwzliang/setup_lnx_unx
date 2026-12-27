#!/usr/bin/env bash
set -euo pipefail

if [[ "${SETUP_OS:-}" != "macos" && "$(uname -s)" != "Darwin" ]]; then
    echo "This recipe only supports macOS." >&2
    exit 1
fi

is_remote_login_enabled() {
    local disabled_state=""
    local status=""

    disabled_state="$(launchctl print-disabled system 2>/dev/null || true)"
    if printf '%s\n' "$disabled_state" | grep -Eq '"com\.openssh\.sshd"[[:space:]]*=>[[:space:]]*enabled' \
        && launchctl print system/com.openssh.sshd >/dev/null 2>&1; then
        return 0
    fi

    status="$(sudo systemsetup -getremotelogin 2>&1 || true)"
    case "$status" in
        *"Remote Login: On"*)
            return 0
            ;;
    esac
    return 1
}

if is_remote_login_enabled; then
    echo "macOS Remote Login (built-in sshd) is already enabled."
    echo "Note: Homebrew OpenSSH (if installed) is not used by Remote Login."
    exit 0
fi

echo "Enabling macOS Remote Login (built-in sshd)..."
set_rc=0
set_output="$(sudo systemsetup -setremotelogin on 2>&1)" || set_rc=$?
if [[ -n "$set_output" ]]; then
    printf '%s\n' "$set_output"
fi

if [[ "$set_rc" -eq 0 ]] && is_remote_login_enabled; then
    echo "macOS Remote Login (built-in sshd) is enabled."
    echo "Note: Homebrew OpenSSH (if installed) is not used by Remote Login."
    exit 0
fi

case "$set_output" in
    *"Full Disk Access"*)
        cat >&2 <<'EOF'
Unable to enable Remote Login from this terminal because macOS requires Full Disk Access.
Enable it in System Settings > General > Sharing > Remote Login, or grant Full Disk Access
to your terminal app in System Settings > Privacy & Security > Full Disk Access and rerun.
EOF
        ;;
    *)
        echo "Failed to enable macOS Remote Login (exit code ${set_rc})." >&2
        echo "You can enable it manually in System Settings > General > Sharing > Remote Login." >&2
        ;;
esac
exit 1
