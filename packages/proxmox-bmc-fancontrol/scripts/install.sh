#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DAEMON_SRC="${SCRIPT_DIR}/pve-bmc-fancontrol.py"
SERVICE_SRC="${SCRIPT_DIR}/pve-bmc-fancontrol.service"
DAEMON_DST="/usr/local/sbin/pve-bmc-fancontrol.py"
SERVICE_DST="/etc/systemd/system/pve-bmc-fancontrol.service"
SERVICE_NAME="pve-bmc-fancontrol.service"

ACTION="${1:-install}"

usage() {
    cat << 'EOF'
Usage:
  install.sh [install|uninstall]

Commands:
  install     Verify IPMI OEM support, install pve-bmc-fancontrol.py and systemd unit, and start it
  uninstall   Stop/disable the service, remove installed files, and restore BMC Auto fan control
EOF
}

require_root() {
    if [[ "$(id -u)" -ne 0 ]]; then
        echo "Error: Run as root (Proxmox VE hosts typically run directly as root)." >&2
        exit 1
    fi
}

case "${ACTION}" in
    -h|--help)
        usage
        exit 0
        ;;
    install)
        require_root
        if [[ ! -e /dev/ipmi0 ]]; then
            echo "Error: /dev/ipmi0 not found. Load ipmi_si/ipmi_devintf on a physical BMC host." >&2
            exit 1
        fi
        if ! command -v ipmitool >/dev/null 2>&1; then
            echo "Error: ipmitool is required (install via apt-get install ipmitool)." >&2
            exit 1
        fi
        if [[ ! -f "${DAEMON_SRC}" || ! -f "${SERVICE_SRC}" ]]; then
            echo "Error: Missing daemon or service file next to install.sh." >&2
            exit 1
        fi

        echo "==> Verifying Gigabyte AST2600 OEM fan command support..."
        resp="$(ipmitool raw 0x2e 0x10 0x0a 0x3c 0 64 0 0 0 2>&1)" || {
            echo "Error: BMC rejected Gigabyte OEM fan command (0x2e 0x10 0x0a 0x3c 0 64 0 0 0): ${resp}" >&2
            exit 1
        }
        if [[ ! "${resp}" =~ 0a[[:space:]]+3c[[:space:]]+00 ]]; then
            echo "Error: Unexpected BMC OEM response: ${resp}" >&2
            exit 1
        fi
        echo "[OK] BMC supports Gigabyte OEM fan control."

        install -m 0755 "${DAEMON_SRC}" "${DAEMON_DST}"
        install -m 0644 "${SERVICE_SRC}" "${SERVICE_DST}"
        systemctl daemon-reload
        systemctl enable "${SERVICE_NAME}"
        systemctl restart "${SERVICE_NAME}"

        echo "[OK] Installed and started ${SERVICE_NAME}."
        systemctl status "${SERVICE_NAME}" --no-pager || true
        ;;
    uninstall)
        require_root
        if systemctl list-unit-files "${SERVICE_NAME}" >/dev/null 2>&1; then
            systemctl disable --now "${SERVICE_NAME}" 2>/dev/null || true
        fi
        rm -f "${SERVICE_DST}" "${DAEMON_DST}"
        systemctl daemon-reload
        if command -v ipmitool >/dev/null 2>&1 && [[ -e /dev/ipmi0 ]]; then
            ipmitool raw 0x2e 0x10 0x0a 0x3c 0 64 0 0 0 >/dev/null 2>&1 || true
        fi
        echo "[OK] Removed ${SERVICE_NAME} and restored BMC Auto fan control mode."
        ;;
    *)
        echo "Error: Unknown command '${ACTION}'" >&2
        usage >&2
        exit 1
        ;;
esac
