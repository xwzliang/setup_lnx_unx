#!/usr/bin/env python3
"""Build/test a private USB candidate, or flash an already verified candidate.

See usb_upgrade/README.md for prerequisite artifacts and the staged workflow.
This never reboots the production router. Firmware and state contain credentials.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent / 'usb_upgrade'


def ssh(host, command, **kwargs):
    return subprocess.run(['ssh', '-o', 'BatchMode=yes', host, command], check=True, **kwargs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase', choices=['build', 'layout', 'vm', 'flash'])
    p.add_argument('--builder', default='daily')
    p.add_argument('--workspace', default='/home/broliang/.local/state/immortalwrt-usb/25.12.2')
    p.add_argument('--router', default='root@192.168.5.1')
    p.add_argument('--disk-bytes', type=int)
    p.add_argument('--usb-device', help='Whole USB disk, e.g. sdb; never inferred')
    p.add_argument('--erase-serial', help='Explicit authorization to erase this USB serial')
    p.add_argument('--trial', action='store_true', help='Test the copied SSD bootloader and timed USB rollback (vm phase)')
    args = p.parse_args()
    for host in [args.builder, args.router]:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*', host):
            p.error('Invalid SSH destination')
    if not re.fullmatch(r'/[A-Za-z0-9_./-]+', args.workspace) or '..' in Path(args.workspace).parts:
        p.error('Use a safe absolute private workspace path')
    ws = args.workspace
    for name in ['Dockerfile', 'render.py', 'build.sh', 'layout.py', 'vm.sh',
                 'trial-boot.sh', 'trial-health.rb', 'trial-rearm.rb',
                 'boot_trial.py', 'prepare_trial_test.py']:
        ssh(args.builder, f'umask 077; mkdir -p {ws}/automation; cat >{ws}/automation/{name}', input=(HERE/name).read_bytes())
    docker = ['docker', 'run', '--rm', '--memory', '4g', '--cpus', '2',
              '--user', '1000:1000', '-v', ws+':/work',
              'setup-immortalwrt-builder:25.12.2']
    if args.phase == 'build':
        if ssh(args.builder, 'docker ps -q --filter ancestor=setup-immortalwrt-builder:25.12.2', capture_output=True).stdout.strip():
            raise RuntimeError('Stop the isolated VM or other build before rebuilding its backing image')
        cmdline = ssh(args.router, 'cat /proc/cmdline', capture_output=True).stdout.decode()
        match = re.search(r'\broot=PARTUUID=([0-9a-f]{8})-02\b', cmdline)
        if not match:
            raise RuntimeError('Expected original BIOS router root on MBR partition 2')
        code = ('import json,pathlib; p=pathlib.Path(' + repr(ws+'/state/plan.json') + '); '
                'p.parent.mkdir(parents=True,exist_ok=True); '
                's=json.loads(p.read_text()) if p.exists() else {}; '
                's["rollback_disk_signature"]=' + repr(match[1]) + '; '
                'p.write_text(json.dumps(s))')
        ssh(args.builder, 'umask 077; python3 -c ' + shlex.quote(code))
        ssh(args.builder, shlex.join(['docker', 'build', '-t', 'setup-immortalwrt-builder:25.12.2', ws+'/automation']))
        ssh(args.builder, shlex.join(docker + ['sh', 'automation/build.sh']) + f' >{ws}/image-build.log 2>&1')
    elif args.phase == 'layout':
        if not args.disk_bytes:
            p.error('--disk-bytes must match the target USB')
        ssh(args.builder, shlex.join(docker + ['python3', 'automation/layout.py', 'candidate-base.img.gz',
                                              str(args.disk_bytes), 'state/plan.json', 'candidate.img']))
    elif args.phase == 'vm':
        running = ssh(args.builder, 'docker ps -q --filter ancestor=setup-immortalwrt-builder:25.12.2', capture_output=True).stdout.strip()
        if running:
            raise RuntimeError('Wait for other firmware build/test containers to finish before starting the VM')
        available = ssh(args.builder, "awk '/^MemAvailable:/ {print $2}' /proc/meminfo", capture_output=True).stdout
        if int(available) < 3 * 1024**2:
            raise RuntimeError('VM test requires at least 3 GiB available memory on the builder')
        if args.trial:
            ssh(args.builder, shlex.join(docker + ['python3', 'automation/prepare_trial_test.py']))
        command = ['docker', 'run', '-d', '--name', 'immortalwrt-usb-test',
                   '--memory', '2g', '--cpus', '2', '--pids-limit', '128',
                   '-e', 'TRIAL_BOOT=' + ('1' if args.trial else '0'),
                   '-v', ws+':/work', 'setup-immortalwrt-builder:25.12.2', 'sh', 'automation/vm.sh']
        ssh(args.builder, shlex.join(command))
        print('VM SSH on container loopback port 2222; use docker exec socat through SSH. No host ports published.')
    else:
        if not args.usb_device or not args.erase_serial:
            p.error('flash requires --usb-device and --erase-serial')
        if not re.fullmatch(r'sd[a-z]', args.usb_device) or not re.fullmatch(r'[A-Za-z0-9_-]+', args.erase_serial):
            p.error('Invalid disk/serial')
        plan = json.loads(ssh(args.builder, f'cat {ws}/state/plan.json', capture_output=True).stdout)
        verified = json.loads(ssh(args.builder, f'cat {ws}/state/vm-verified.json', capture_output=True).stdout)
        if verified.get('prefix_sha256') != plan['prefix_sha256'] or verified.get('extroot_uuid') != plan['extroot_uuid']:
            raise RuntimeError('Candidate does not match the recorded VM validation')
        with tempfile.TemporaryDirectory(prefix='immortalwrt-usb-') as td:
            archive = Path(td)/'prefix.gz'
            with archive.open('wb') as out:
                ssh(args.builder, f'cat {ws}/candidate.prefix.gz', stdout=out)
            digest = hashlib.sha256()
            length = 0
            with gzip.open(archive) as source:
                while chunk := source.read(1024**2):
                    digest.update(chunk)
                    length += len(chunk)
            if digest.hexdigest() != plan['prefix_sha256'] or length != plan['prefix_bytes']:
                raise RuntimeError('Downloaded prefix checksum/size mismatch')
            stage = ssh(args.router, 'umask 077; mktemp -d /tmp/immortalwrt-usb.XXXXXX', capture_output=True).stdout.decode().strip()
            if not re.fullmatch(r'/tmp/immortalwrt-usb\.[A-Za-z0-9]+', stage):
                raise RuntimeError('Unexpected router staging path')
            with archive.open('rb') as src:
                ssh(args.router, f'umask 077; cat >{stage}/prefix.gz', stdin=src)
            ssh(args.router, f'umask 077; cat >{stage}/flash.sh', input=(HERE/'flash.sh').read_bytes())
            command = shlex.join(['sh', 'flash.sh', args.usb_device, args.erase_serial,
                                  str(plan['disk_bytes']), str(plan['prefix_bytes']),
                                  plan['prefix_sha256'], plan['extroot_uuid']])
            ssh(args.router, f'cd {stage}; gzip -dc prefix.gz >firmware.img && {command}')
            print('Prepared USB; production router was not rebooted. Router stage: '+stage)


if __name__ == '__main__':
    main()
