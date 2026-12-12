#!/usr/bin/env python3
"""Restore the previous password and SSH identity on-device after USB migration.

The recovery SSD is mounted read-only. Password hashes and private host keys
never leave the router. Its original public identity must already be trusted.
"""
import argparse
from pathlib import Path
import re
import subprocess


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--router', default='root@192.168.5.1')
    p.add_argument('--state-dir', type=Path, default=Path.home()/'.local/state/immortalwrt-usb/25.12.2')
    p.add_argument('--original-known-host', help='Original hostname/IP in ~/.ssh/known_hosts')
    a = p.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*', a.router):
        p.error('Invalid SSH destination')
    original = a.original_known_host or a.router.rsplit('@', 1)[-1]
    result = subprocess.run(['ssh-keygen', '-F', original], check=True, capture_output=True, text=True)
    trusted = []
    for line in result.stdout.splitlines():
        if line.startswith('#'):
            continue
        fields = line.split()
        if len(fields) >= 3:
            trusted.append('immortalwrt-usb ' + fields[1] + ' ' + fields[2])
    if not trusted:
        raise RuntimeError('No original trusted public host key found; do not reset trust blindly')
    keys = a.state_dir/'router-known-hosts'
    base = ['ssh', '-o', 'BatchMode=yes', '-o', 'HostKeyAlias=immortalwrt-usb',
            '-o', f'UserKnownHostsFile={keys}', a.router]
    subprocess.run(base+['apk add losetup kmod-fs-f2fs'], check=True)
    source = Path(__file__).resolve().parent/'usb_upgrade/restore-access.rb'
    subprocess.run(base+['ruby'], input=source.read_bytes(), check=True)
    # Dropbear reads the restored keys for new connections; update only the
    # migration alias using the already-trusted original public keys.
    keys.with_name('router-known-hosts.initial').write_bytes(keys.read_bytes())
    keys.write_text('\n'.join(trusted) + '\n')
    keys.chmod(0o600)
    subprocess.run(base+['echo Original SSH identity verified'], check=True)
    print('Previous router password restored; use it for LuCI and SSH.')


if __name__ == '__main__':
    main()
