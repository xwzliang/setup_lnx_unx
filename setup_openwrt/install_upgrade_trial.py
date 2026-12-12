#!/usr/bin/env python3
"""Arm a VM-tested USB trial through the existing SSD bootloader.

The old kernel and original menu entries remain. --reboot performs cutover.
Private artifacts must be generated and validated by the USB workflow first.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import tempfile


def ssh(host, command, **kwargs):
    return subprocess.run(['ssh', '-o', 'BatchMode=yes', host, command], check=True, **kwargs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--router', default='root@192.168.5.1')
    p.add_argument('--builder', default='daily')
    p.add_argument('--workspace', default='/home/broliang/.local/state/immortalwrt-usb/25.12.2')
    p.add_argument('--reboot', action='store_true')
    a = p.parse_args()
    for host in (a.router, a.builder):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*', host):
            p.error('Invalid SSH destination')
    if not re.fullmatch(r'/[A-Za-z0-9_./-]+', a.workspace) or '..' in Path(a.workspace).parts:
        p.error('Invalid private workspace')
    plan = json.loads(ssh(a.builder, f'cat {a.workspace}/state/plan.json', capture_output=True).stdout)
    verified = json.loads(ssh(a.builder, f'cat {a.workspace}/state/vm-verified.json', capture_output=True).stdout)
    if verified.get('prefix_sha256') != plan['prefix_sha256'] or not verified.get('one_shot_rollback_tested'):
        raise RuntimeError('Exact image and one-shot rollback must pass VM tests first')
    with tempfile.TemporaryDirectory(prefix='router-boot-trial-') as td:
        files = {}
        for name in ['trial-vmlinuz', 'trial-grub.cfg', 'original-grub.cfg']:
            files[name] = ssh(a.builder, f'cat {a.workspace}/{name}', capture_output=True).stdout
            (Path(td)/name).write_bytes(files[name])
        # Render again locally: uploaded GRUB must preserve the recorded old menu.
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent / 'usb_upgrade'))
        from boot_trial import configuration
        expected = configuration(files['original-grub.cfg'].decode(), plan['root_partuuid']).encode()
        if files['trial-grub.cfg'] != expected:
            raise RuntimeError('Unexpected trial boot configuration')
        if hashlib.sha256(files['trial-vmlinuz']).hexdigest() != verified.get('kernel_sha256'):
            raise RuntimeError('Kernel differs from the tested trial')
        signature = plan['root_partuuid'][:8]
        code = 'puts Dir.glob("/sys/class/block/sd?").filter_map { |p| d="/dev/"+File.basename(p); d if File.open(d,"rb") { |f| f.seek(440); "%08x" % f.read(4).unpack1("V") } == ' + repr(signature) + ' }'
        disk = ssh(a.router, 'ruby -e ' + shlex.quote(code), capture_output=True).stdout.decode().strip()
        if not re.fullmatch('/dev/sd[a-z]', disk):
            raise RuntimeError('USB disk identity is missing or ambiguous')
        command = ('case "$(readlink -f /sys/class/block/' + disk[5:] + '/device)" in */usb*/*) ;; *) exit 1;; esac; ' +
                   f'dd if={disk} bs=512 count={plan["prefix_bytes"]//512} 2>/dev/null | sha256sum')
        actual = ssh(a.router, command, capture_output=True).stdout.decode().split()[0]
        if actual != plan['prefix_sha256']:
            raise RuntimeError('Physical USB differs from the tested image')
        current = ssh(a.router, 'cat /boot/grub/grub.cfg', capture_output=True).stdout
        if current != files['original-grub.cfg']:
            raise RuntimeError('Live boot configuration changed; do not overwrite it')
        stage = ssh(a.router, 'umask 077; mktemp -d /tmp/usb-boot-trial.XXXXXX', capture_output=True).stdout.decode().strip()
        if not re.fullmatch(r'/tmp/usb-boot-trial\.[A-Za-z0-9]+', stage):
            raise RuntimeError('Unexpected staging path')
        for name, data in files.items():
            ssh(a.router, f'umask 077; cat >{stage}/{name}', input=data)
        checks = '\n'.join(f'test "$(sha256sum {stage}/{n} | cut -d" " -f1)" = {hashlib.sha256(d).hexdigest()}' for n, d in files.items())
        original_hash = hashlib.sha256(files['original-grub.cfg']).hexdigest()
        command = f'''set -eu
{checks}
test "$(sha256sum /boot/grub/grub.cfg | cut -d' ' -f1)" = {original_hash}
test ! -e /boot/usb-trial
test "$(df -Pk /boot | awk 'END {{print $4}}')" -gt {len(files['trial-vmlinuz'])//1024 + 512}
backup=/root/usb-upgrade-boot-backup-$(date +%Y%m%d-%H%M%S)
mkdir -m 700 "$backup"
cp -p /boot/grub/grub.cfg "$backup/grub.cfg"
cp -p /boot/grub/grub.cfg /boot/grub/grub.cfg.pre-usb
mkdir /boot/usb-trial
cp {stage}/trial-vmlinuz /boot/usb-trial/vmlinuz
test "$(sha256sum /boot/usb-trial/vmlinuz | cut -d' ' -f1)" = {hashlib.sha256(files['trial-vmlinuz']).hexdigest()}
cp {stage}/trial-grub.cfg /boot/grub/grub.cfg.new
sync
mv /boot/grub/grub.cfg.new /boot/grub/grub.cfg
sync
echo "USB trial armed; original GRUB backup: $backup/grub.cfg"
'''
        ssh(a.router, command)
    if a.reboot:
        print('Reboot requested. Allow up to 10 minutes for health acceptance or SSD rollback.', flush=True)
        ssh(a.router, "nohup sh -c 'sleep 3; reboot' >/tmp/usb-trial-reboot.log 2>&1 </dev/null &")


if __name__ == '__main__':
    main()
