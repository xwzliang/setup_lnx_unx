#!/usr/bin/env bash
set -euo pipefail

host=${SETUP_PVE_HOST:-pve}
[[ $host =~ ^([a-zA-Z0-9_]+@)?[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || exit 2
remote=$(cat <<'REMOTE'
set -eu
test "$(id -u)" = 0
test -f /boot/grub/grub.cfg
test ! -e /etc/kernel/proxmox-boot-uuids
test -f /etc/pve/qemu-server/101.conf
qm config 101 | grep -qx 'affinity: 8-15'
qm config 101 | grep -qx 'name: windows'
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cat > "$work/host_affinity.py"
python3 "$work/host_affinity.py" --check

service=pve-windows-ccd.service
helper=/usr/local/sbin/pve-windows-ccd.py
unit=/etc/systemd/system/$service
grub=/etc/default/grub.d/90-pve-windows-ccd.cfg
cat > "$work/$service" <<'UNIT'
[Unit]
Description=Keep Proxmox host work off the Windows CCD
Wants=user.slice
After=network.target pve-cluster.service user.slice
Before=pve-guests.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /usr/local/sbin/pve-windows-ccd.py
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
UNIT
cat > "$work/grub" <<'GRUB'
# Keep scheduler load balancing available inside the VM CPU sets.
GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT nohz_full=8-15,104-111 isolcpus=managed_irq,8-15,104-111 irqaffinity=0-7,16-103,112-191"
GRUB
for pair in "$helper:host_affinity.py" "$unit:$service" "$grub:grub"; do
    dest=${pair%:*}
    if test -e "$dest" && ! cmp -s "$work/${pair#*:}" "$dest"; then
        echo "Review existing file before replacing $dest" >&2
        exit 1
    fi
done
if ! test -e "$grub"; then
    if grep -Eq '^[[:space:]]*linux[[:space:]].*(isolcpus|nohz_full|irqaffinity|rcu_nocbs)=' /boot/grub/grub.cfg; then
        echo "Review existing CPU isolation settings in GRUB." >&2
        exit 1
    fi
    install -m 0644 "$work/grub" "$grub"
    if ! (grub-mkconfig -o "$work/grub.cfg" &&
          grub-script-check "$work/grub.cfg" &&
          grep -Eq "^[[:space:]]*linux[[:space:]].*vmlinuz-$(uname -r) .*nohz_full=8-15,104-111 " "$work/grub.cfg"); then
        rm -f "$grub"
        exit 1
    fi
    update-grub
fi
grub-script-check /boot/grub/grub.cfg
grep -Eq '^[[:space:]]*linux[[:space:]].*isolcpus=managed_irq,8-15,104-111 ' /boot/grub/grub.cfg
install -m 0644 "$work/host_affinity.py" "$helper"
install -m 0644 "$work/$service" "$unit"
systemctl daemon-reload
systemctl enable "$service"
systemctl restart "$service"
systemctl is-active "$service"
echo "Host affinity applied. Kernel boot parameters take effect at the next host boot."
REMOTE
)
ssh -T -o BatchMode=yes -o ConnectTimeout=8 -- "$host" "$remote" < "$(dirname "$0")/host_affinity.py"
