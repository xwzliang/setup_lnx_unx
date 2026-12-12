#!/bin/sh
# Booted by the SSD's one-shot GRUB entry; failure reboots to that SSD.
set -eu
grep -q 'setup_usb_trial=1' /proc/cmdline || exit 0
exec >>/tmp/usb-trial.log 2>&1
# Disarm first, before waiting for networking. If this fails, never reboot-loop.
/usr/sbin/usb-trial-rearm disarm || {
    logger -t usb-trial 'Cannot disarm USB boot; local intervention required'
    exit 1
}
echo 'SSD fallback armed; USB trial health deadline: 10 minutes'
start=$(cut -d. -f1 /proc/uptime)
good=0
while [ "$(( $(cut -d. -f1 /proc/uptime) - start ))" -lt 600 ]; do
    if ! grep -q 'setup_usb_fail=1' /proc/cmdline &&
       ip -4 addr show br-lan | grep -q '192.168.5.1/24' &&
       test -n "$(pidof dropbear)" && test -n "$(pidof uhttpd)" &&
       nft list chain inet fw4 setup_service_guard >/dev/null 2>&1 &&
       /usr/sbin/usb-trial-health; then
        good=$((good + 1))
        if [ "$good" -ge 3 ]; then
            # Only touch the original SSD's dedicated GRUB environment file.
            if /usr/sbin/usb-trial-rearm; then
                touch /tmp/usb-trial-healthy
                logger -t usb-trial 'USB accepted; next boot rearmed, SSD remains fallback'
                exit 0
            fi
        fi
    else
        good=0
    fi
    sleep 15
done
logger -t usb-trial 'Health deadline failed; rebooting into original SSD'
sync
reboot
