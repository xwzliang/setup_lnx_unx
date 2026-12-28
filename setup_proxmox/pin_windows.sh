#!/usr/bin/env bash
set -euo pipefail
host=${SETUP_PVE_HOST:-pve}
[[ $host =~ ^([a-zA-Z0-9_]+@)?[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || exit 2
remote=$(cat <<'REMOTE'
set -eu
test "$(id -u)" = 0
systemctl is-active --quiet pve-windows-ccd.service
config=$(qm config 101)
for line in 'name: windows' 'cores: 8' 'sockets: 1' 'affinity: 8-15'; do
    echo "$config" | grep -Fqx "$line" || { echo "Expected VM 101 $line" >&2; exit 1; }
done
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
name=pve-pin-windows
cat > "$work/$name.py"
python3 "$work/$name.py" --check
cat > "$work/$name.path" <<'UNIT'
[Unit]
Description=Watch for Windows VM 101 starting
After=pve-windows-ccd.service
Before=pve-guests.service

[Path]
PathExists=/run/qemu-server/101.pid

[Install]
WantedBy=multi-user.target
UNIT
cat > "$work/$name.service" <<'UNIT'
[Unit]
Description=Pin Windows VM 101 vCPUs and QEMU helpers
After=pve-windows-ccd.service

[Service]
ExecStart=/usr/bin/python3 /usr/local/sbin/pve-pin-windows.py
Restart=on-failure
RestartSec=5
UNIT
files="/usr/local/sbin/$name.py /etc/systemd/system/$name.path /etc/systemd/system/$name.service"
for dest in $files; do
    if test -e "$dest" && ! cmp -s "$work/${dest##*/}" "$dest"; then
        echo "Review existing file before replacing $dest" >&2
        exit 1
    fi
done
for dest in $files; do
    install -m 0644 "$work/${dest##*/}" "$dest"
done
systemctl daemon-reload
systemctl enable --now "$name.path"
systemctl is-active "$name.path"
REMOTE
)
ssh -T -o BatchMode=yes -o ConnectTimeout=8 -- "$host" "$remote" < "$(dirname "$0")/pin_windows.py"
