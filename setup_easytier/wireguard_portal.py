#!/usr/bin/env python3
"""Enable an iPhone WireGuard portal on the gateway installed by install.sh."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

CONFIGURE = """
import ipaddress, os, shutil, subprocess, tempfile, time, tomllib
from pathlib import Path

path = Path('/etc/easytier-home/home.toml')
original = path.read_text()
cfg = tomllib.loads(original)
gateway_ip = str(ipaddress.ip_interface(cfg['ipv4']).ip)
portal = {'client_cidr': '10.147.54.0/24', 'wireguard_listen': '0.0.0.0:11013'}
assert cfg['flags']['enable_exit_node'], 'Enable the EasyTier exit gateway first'
if cfg.get('vpn_portal_config', portal) != portal or cfg.get('exit_nodes', [gateway_ip]) != [gateway_ip]:
    raise SystemExit('Existing portal or exit configuration differs; inspect before changing')
new = original
if 'exit_nodes' not in cfg:
    new = f'exit_nodes = ["{gateway_ip}"]\\n' + new
if 'vpn_portal_config' not in cfg:
    new += '\\n[vpn_portal_config]\\nclient_cidr = "10.147.54.0/24"\\nwireguard_listen = "0.0.0.0:11013"\\n'
changed = new != original
if changed:
    tomllib.loads(new)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='before-portal-', delete=False) as backup:
        backup.write(original.encode())
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as candidate:
        candidate.write(new.encode())
    os.replace(candidate.name, path)
try:
    if changed:
        subprocess.run(['systemctl','restart','easytier-home'],check=True)
    for attempt in range(10):
        p = subprocess.run(['easytier-cli','-o','json','vpn-portal'],capture_output=True,text=True)
        if p.returncode == 0 and '[Interface]' in p.stdout:
            print(p.stdout)
            break
        time.sleep(1)
    else:
        raise RuntimeError('Portal did not become ready')
except Exception:
    if changed:
        shutil.copy2(backup.name, path)
        subprocess.run(['systemctl','restart','easytier-home'],check=True)
    raise
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vm', default='gateway@192.168.5.183')
    parser.add_argument('--endpoint', default='192.168.5.183:11013',
                        help='Reachable IPv4 or DNS hostname and UDP port')
    parser.add_argument('--output', type=Path, default=Path.home()/'.local/state/easytier-home/Home-EasyTier.conf')
    args = parser.parse_args()
    host, _, port = args.endpoint.rpartition(':')
    if not re.fullmatch(r'[A-Za-z0-9.-]+', host) or not port.isdigit() or not 1 <= int(port) <= 65535:
        parser.error('Expected hostname:port or IPv4:port')
    data = subprocess.check_output(['ssh','-o','BatchMode=yes','--',args.vm,'sudo python3 -'],
                                   input=CONFIGURE,text=True)
    template = json.loads(data)['client_config']
    values = dict(line.split(' = ', 1) for line in template.splitlines() if ' = ' in line)
    profile = f"""[Interface]
PrivateKey = {values['PrivateKey']}
Address = 10.147.54.2/32, fd42:147:54::2/128
DNS = 192.168.5.1

[Peer]
PublicKey = {values['PublicKey']}
Endpoint = {args.endpoint}
AllowedIPs = 0.0.0.0/0, ::/0
PersistentKeepalive = 25
"""
    args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=args.output.parent, delete=False) as f:
        f.write(profile)
    os.replace(f.name, args.output)
    print(f'Private iPhone profile saved to {args.output}')


if __name__ == '__main__':
    main()
