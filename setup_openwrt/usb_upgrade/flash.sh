#!/bin/sh
# Destructive only to the explicitly identified, unmounted removable USB.
# Run from a private /tmp stage containing firmware.img and plan arguments.
set -eu
disk=$1 serial=$2 bytes=$3 prefix_bytes=$4 digest=$5 uuid=$6
case "$disk" in sd[a-z]) :;; *) echo 'Expected whole sdX USB disk' >&2; exit 1;; esac
case "$serial" in ''|*[!a-zA-Z0-9_-]*) exit 1;; esac
case "$bytes:$prefix_bytes" in *[!0-9:]*) exit 1;; esac
case "$digest" in *[!a-f0-9]*|'') exit 1;; esac
case "$uuid" in *[!a-f0-9-]*|'') exit 1;; esac
dev=/dev/$disk
identity() {
    test "$(cat /sys/block/$disk/removable)" = 1
    test "$(( $(cat /sys/block/$disk/size) * 512 ))" = "$bytes"
    path=$(readlink -f "/sys/block/$disk/device")
    case "$path" in */usb*/*) :;; *) echo 'Target is not USB' >&2; exit 1;; esac
    found=
    while [ "$path" != / ]; do
        if [ -f "$path/serial" ]; then found=$(cat "$path/serial"); break; fi
        path=${path%/*}; test -n "$path" || path=/
    done
    test "$found" = "$serial" || { echo 'USB serial changed' >&2; exit 1; }
}
guard() {
    identity
    for entry in /sys/block/$disk /sys/block/$disk/$disk*; do
        test -f "$entry/dev" || continue
        major_minor=$(cat "$entry/dev")
        if awk -v device="$major_minor" '$3 == device {found=1} END {exit !found}' /proc/self/mountinfo; then
            echo 'Target or a partition is mounted; refusing' >&2; exit 1
        fi
        test -z "$(ls "$entry/holders")" || { echo 'Target has device-mapper/RAID holders' >&2; exit 1; }
    done
    if grep -q "^$dev" /proc/swaps; then echo 'Target contains active swap' >&2; exit 1; fi
}
test "$(id -u)" = 0
identity
# Old vendor hotplug scripts mount even a kernel-labelled partition. Suppress
# only this explicitly authorized USB during preparation, restoring on exit.
mkdir /tmp/usb-upgrade-flash.lock || { echo 'Another USB preparation is active' >&2; exit 1; }
restore_hooks() {
    for name in 10-mount 15-automount; do
        test ! -f "hotplug-$name.original" || cp -p "hotplug-$name.original" "/etc/hotplug.d/block/$name"
    done
    rmdir /tmp/usb-upgrade-flash.lock
}
trap restore_hooks EXIT
trap 'exit 1' HUP INT TERM
for name in 10-mount 15-automount; do
    hook=/etc/hotplug.d/block/$name
    test -f "$hook" || continue
    cp -p "$hook" "hotplug-$name.original"
    { printf '#!/bin/sh\nif [ -d /tmp/usb-upgrade-flash.lock ]; then\ncase "${DEVPATH##*/}" in %s|%s[0-9]*) exit 0;; esac\nfi\n' "$disk" "$disk"; cat "hotplug-$name.original"; } >"$hook"
done
# Unmount only the vendor's /mnt/sdXN automounts. Never unmount a live root,
# overlay, /boot, Docker or an arbitrary user mount, even on the target USB.
for entry in /sys/block/$disk /sys/block/$disk/$disk*; do
    test -f "$entry/dev" || continue
    major_minor=$(cat "$entry/dev")
    for point in $(awk -v device="$major_minor" '$3 == device {print $5}' /proc/self/mountinfo); do
        case "$point" in /mnt/"$disk"[0-9]*) umount "$point";;
            *) echo 'Target has a non-automount mount; refusing' >&2; exit 1;; esac
    done
done
guard
test "$(wc -c <firmware.img | tr -d ' ')" = "$prefix_bytes"
test "$(sha256sum firmware.img | awk '{print $1}')" = "$digest"
echo 'Writing verified firmware prefix to the identified USB only'
dd if=firmware.img of="$dev" bs=1048576 conv=fsync
dd if=/dev/zero of="$dev" bs=512 seek="$((bytes / 512 - 33))" count=33 conv=fsync
sync
test "$(dd if="$dev" bs=512 count="$((prefix_bytes / 512))" 2>/dev/null | sha256sum | awk '{print $1}')" = "$digest"
ruby -e 'File.open(ARGV[0], "r+") { |f| f.ioctl(0x125f, 0) }' "$dev"
sleep 2
guard
test -b "${dev}3"
echo 'Creating the USB extroot filesystem'
mkfs.ext4 -F -m 0 -U "$uuid" -L usb_extroot -E lazy_itable_init=0,lazy_journal_init=0 "${dev}3"
e2fsck -fn "${dev}3"
sync
block info "${dev}3" | grep -F "UUID=\"$uuid\""
echo 'USB prefix read-back and extroot filesystem checks passed; no reboot performed'
