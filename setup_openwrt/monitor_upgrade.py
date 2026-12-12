#!/usr/bin/env python3
"""Monitor the LAN across cutover, independent of Internet connectivity.

Uses SSH key authentication. A newly booted router generates a new host key;
TOFU keys are isolated from the original router's known_hosts entry. Run only
on the trusted local management network used to prepare this upgrade.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--router', default='root@192.168.5.1')
    p.add_argument('--state-dir', type=Path, default=Path.home()/'.local/state/immortalwrt-usb/25.12.2')
    p.add_argument('--timeout', type=int, default=900)
    a = p.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*', a.router):
        p.error('Invalid SSH destination')
    os.umask(0o077)
    a.state_dir.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    previous = None
    with tempfile.TemporaryDirectory(prefix='router-cutover-') as td:
        while time.monotonic() - start < a.timeout:
            keyfile = Path(td)/'probe-known-hosts'
            keyfile.unlink(missing_ok=True)
            command = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                       '-o', 'StrictHostKeyChecking=accept-new', '-o', 'HostKeyAlias=immortalwrt-usb',
                       '-o', f'UserKnownHostsFile={keyfile}', a.router,
                       "ubus call system board | jsonfilter -e '@.release.version'; "
                       "test ! -f /tmp/usb-trial-healthy || echo HEALTHY; "
                       "grep -q setup_usb_trial=1 /proc/cmdline && echo TRIAL; true"]
            try:
                result = subprocess.run(command, capture_output=True, text=True, timeout=12)
                state = result.stdout.strip() if result.returncode == 0 else 'waiting for router'
            except subprocess.TimeoutExpired:
                state = 'waiting for router'
            if state != previous:
                print(time.strftime('%H:%M:%S'), state.replace('\n', ' / '), flush=True)
                previous = state
            if state.startswith('25.12.2') and 'HEALTHY' in state and 'TRIAL' in state:
                (a.state_dir/'router-known-hosts').write_bytes(keyfile.read_bytes())
                print('USB upgrade accepted by the router health checks.', flush=True)
                return
            if state.startswith('21.02.7') and time.monotonic() - start > 60:
                print('Original system is active; inspect logs before attempting another cutover.', flush=True)
                raise SystemExit(2)
            time.sleep(10)
    raise SystemExit('Router did not report successful acceptance; use the local console.')


if __name__ == '__main__':
    main()
