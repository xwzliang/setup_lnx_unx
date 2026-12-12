#!/bin/sh
# Isolated physical-USB-style BIOS boot. Only loopback SSH/proxy ports exposed.
# Production PPPoE configuration stays in the base image. For Internet tests,
# change WAN to DHCP and disable WireGuard inside this disposable VM only.
set -eu
cd /work
test -f candidate.img
test ! -e vm.qcow2 || { echo 'Archive the previous test overlay first' >&2; exit 1; }
qemu-img create -f qcow2 -F raw -b /work/candidate.img /work/vm.qcow2
set --
if [ "${TRIAL_BOOT:-0}" = 1 ]; then
    test -f rollback-test.img
    set -- -drive file=/work/rollback-test.img,if=none,id=rollback,format=raw \
        -device ide-hd,drive=rollback,bootindex=1
fi
# Default to software emulation: the builder may itself be a VM, and boot
# verification does not need nested hardware virtualization.
exec qemu-system-x86_64 -accel tcg,thread=multi -cpu max -m 1536 -smp 2 \
    -display none -serial file:/work/vm.serial \
    -monitor unix:/work/vm.monitor,server=on,wait=off \
    -device ich9-usb-ehci1,id=ehci \
    -drive if=none,id=stick,file=/work/vm.qcow2,format=qcow2 \
    -device usb-storage,bus=ehci.0,drive=stick,bootindex=2 "$@" \
    -netdev user,id=lan,net=192.168.5.0/24,hostfwd=tcp:127.0.0.1:2222-192.168.5.1:22,hostfwd=tcp:127.0.0.1:17890-192.168.5.1:7890 \
    -device e1000,netdev=lan,mac=00:e2:69:3c:90:f4 \
    -netdev user,id=wan,net=10.0.2.0/24 \
    -device e1000,netdev=wan,mac=00:e2:69:3c:90:f5
