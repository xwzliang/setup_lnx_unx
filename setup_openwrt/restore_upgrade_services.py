#!/usr/bin/env python3
"""Restore converter Docker and authenticated Home SOCKS after USB acceptance.

Uses the private authorized snapshot. Original SSD data is never mounted.
PassWall's LuCI package is unavailable in the target feed; its existing SOCKS
listener is restored with the same microsocks implementation and credentials.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE/'usb_upgrade'))
from render import parse_uci


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--router', default='root@192.168.5.1')
    p.add_argument('--state-dir', type=Path, default=Path.home()/'.local/state/immortalwrt-usb/25.12.2')
    a = p.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*', a.router):
        p.error('Invalid SSH destination')
    base = ['ssh', '-o', 'BatchMode=yes', '-o', 'HostKeyAlias=immortalwrt-usb',
            '-o', f'UserKnownHostsFile={a.state_dir / "router-known-hosts"}', a.router]
    def remote(command, **kwargs):
        return subprocess.run(base+[command], check=True, **kwargs)
    with tarfile.open(a.state_dir/'current-config.tar.gz') as tar:
        member = next(m for m in tar.getmembers() if m.name.lstrip('./') == 'etc/config/passwall_server')
        socks = tar.extractfile(member).read()
    enabled = []
    for head, values in parse_uci(socks.decode()):
        opts = {k: v for _, k, v in values}
        if head[1] == 'user' and opts.get('enable') == '1':
            if not (opts.get('type') == 'Socks' and opts.get('port') == '7789' and
                    opts.get('auth') == '1' and opts.get('username') and opts.get('password')):
                raise RuntimeError('Snapshot contains an unsupported enabled proxy server; inspect it privately')
            enabled.append(head)
    if len(enabled) != 1:
        raise RuntimeError('Expected exactly one authenticated Home SOCKS listener')
    remote("test -f /tmp/usb-trial-healthy && grep -q setup_usb_trial=1 /proc/cmdline")
    remote('apk update && apk add docker dockerd luci-app-dockerman microsocks')
    remote('''set -eu
if docker info >/dev/null 2>&1 && [ "$(docker info --format '{{.DockerRootDir}}')" != /overlay/docker ] && [ -n "$(docker ps -aq)" ]; then
    echo 'Existing containers use another data root; refusing to hide them' >&2; exit 1
fi
backup=/root/usb-services-backup-$(date +%Y%m%d-%H%M%S)
mkdir -m 700 "$backup"
cp -p /etc/config/dockerd "$backup/dockerd"
test ! -f /etc/config/usb_home_socks || cp -p /etc/config/usb_home_socks "$backup/usb_home_socks"
/etc/init.d/dockerd stop
mkdir -p /etc/docker /overlay/docker
chmod 700 /overlay/docker
''')
    daemon = {'data-root': '/overlay/docker', 'storage-driver': 'overlay2',
              'features': {'containerd-snapshotter': False}, 'ip-forward-no-drop': True,
              'log-driver': 'local', 'log-level': 'warn'}
    remote('umask 077; cat >/etc/docker/usb-upgrade.json', input=json.dumps(daemon).encode())
    remote('''set -eu
dockerd --validate --config-file /etc/docker/usb-upgrade.json
uci set dockerd.globals.data_root=/overlay/docker
uci set dockerd.globals.alt_config_file=/etc/docker/usb-upgrade.json
uci commit dockerd
/etc/init.d/dockerd enable
/etc/init.d/dockerd start
for n in $(seq 1 30); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker info >/dev/null
test "$(docker info --format '{{.DockerRootDir}}')" = /overlay/docker
test "$(iptables -S FORWARD | head -1)" = '-P FORWARD ACCEPT'
''')
    remote('umask 077; cat >/etc/config/usb_home_socks', input=socks)
    remote('umask 077; cat >/etc/init.d/usb-home-socks', input=(HERE/'usb_upgrade/home-socks.init').read_bytes())
    remote('chmod 700 /etc/init.d/usb-home-socks; /etc/init.d/usb-home-socks enable; /etc/init.d/usb-home-socks restart')
    remote('''set -eu
if docker container inspect subconverter >/dev/null 2>&1; then
    test "$(docker inspect --format '{{.Config.Image}}' subconverter)" = xwzliang/subconverter-custom:0.0.2
    docker start subconverter >/dev/null
else
    docker image inspect xwzliang/subconverter-custom:0.0.2 >/dev/null 2>&1 || docker pull xwzliang/subconverter-custom:0.0.2
    docker run -d --name subconverter --restart always --network bridge -p 0.0.0.0:15051:25500 \
      --mount type=bind,src=/etc/openclash/config,dst=/data xwzliang/subconverter-custom:0.0.2 >/dev/null
fi
for n in $(seq 1 30); do curl -fsS --max-time 3 http://127.0.0.1:15051/version >/dev/null && break; sleep 2; done
curl -fsS --max-time 5 http://127.0.0.1:15051/version >/dev/null
pidof microsocks >/dev/null
nft list chain inet fw4 setup_service_guard >/dev/null
echo 'Converter and authenticated Home SOCKS restored; Docker data is on USB extroot'
''')


if __name__ == '__main__':
    main()
