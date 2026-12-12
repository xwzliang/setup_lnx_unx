#!/usr/bin/env python3
"""Prepare a disposable copy of the real SSD bootloader to test one-shot rollback.

Runs in the private builder workspace. Never opens a real block device.
The original OS partition is not exported: its VM menu entry is a non-booting test stub.
"""
from pathlib import Path
import json
import os
import struct
import subprocess
from boot_trial import configuration

os.umask(0o077)
plan = json.loads(Path('state/plan.json').read_text())
original = Path('original-grub.cfg').read_text()
Path('trial-grub.cfg').write_text(configuration(original, plan['root_partuuid']))


def bootfs(image, output):
    with open(image, 'rb') as src, open(output, 'wb') as dst:
        mbr = src.read(512)
        start, sectors = struct.unpack_from('<II', mbr, 454)
        src.seek(start * 512)
        dst.write(src.read(sectors * 512))
    return start, sectors


bootfs('candidate.img', 'candidate-bootfs.img')
subprocess.run(['debugfs', '-R', 'dump /boot/vmlinuz trial-vmlinuz', 'candidate-bootfs.img'], check=True)
assert Path('trial-vmlinuz').stat().st_size > 1024**2
start, sectors = bootfs('original-boot-prefix.img', 'rollback-bootfs.img')
# Preserve the real configuration for installation; alter only the disposable VM.
mock = Path('trial-grub.cfg').read_text().replace(
    'linux /boot/vmlinuz root=PARTUUID=', 'set rollback_selected=1; # root=PARTUUID=')
Path('trial-test-grub.cfg').write_text(mock)
commands = '\n'.join(['mkdir /boot/usb-trial',
                       'write trial-vmlinuz /boot/usb-trial/vmlinuz',
                       'rm /boot/grub/grub.cfg',
                       'write trial-test-grub.cfg /boot/grub/grub.cfg']) + '\n'
Path('trial-debugfs.commands').write_text(commands)
subprocess.run(['debugfs', '-w', '-f', 'trial-debugfs.commands', 'rollback-bootfs.img'], check=True)
subprocess.run(['e2fsck', '-fn', 'rollback-bootfs.img'], check=True)
with open('rollback-test.img', 'wb') as dst:
    dst.write(Path('original-boot-prefix.img').read_bytes())
    dst.seek(start*512)
    dst.write(Path('rollback-bootfs.img').read_bytes())
    # Sparse capacity covers the original MBR's partitions; no original OS data.
    dst.truncate(128 * 1024**3)
print('Disposable SSD bootloader test prepared; original kernel/config retained')
