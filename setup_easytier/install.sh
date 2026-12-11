#!/bin/sh
# Run from the LAN. Argument: SSH destination for the dedicated Debian x86_64 guest.
set -eu
ssh "${1:-gateway@192.168.5.183}" 'sudo sh -s' <<'GUEST'
set -eu
version=v2.6.4
checksum=61b659eaedba658fa66fe47d17e1426cdd77e5d02fa15fed447bb4357c09dfd6
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
curl -fLsS --retry 2 "https://github.com/EasyTier/EasyTier/releases/download/$version/easytier-linux-x86_64-$version.zip" -o release.zip
echo "$checksum  release.zip" | sha256sum -c -
python3 -m zipfile -e release.zip .
for bin in easytier-core easytier-cli; do
    install -m 755 "$(find . -name "$bin" -type f)" "/usr/local/bin/$bin.new"
    mv "/usr/local/bin/$bin.new" "/usr/local/bin/$bin"
done
install -d -m 700 /etc/easytier-home
cd /etc/easytier-home
umask 077
if [ ! -e home.toml ]; then
    python3 - <<'PY'
import secrets
from pathlib import Path
name = 'home-' + secrets.token_hex(8)
secret = secrets.token_urlsafe(32)
p = Path('home.toml.new')
p.write_text(f'''instance_name = "home"
hostname = "home-gateway"
ipv4 = "10.147.53.1/24"
listeners = ["udp://0.0.0.0:11010", "tcp://0.0.0.0:11010"]
rpc_portal = "127.0.0.1:15888"

[network_identity]
network_name = "{name}"
network_secret = "{secret}"

[[peer]]
uri = "tcp://public.easytier.top:11010"

[[proxy_network]]
cidr = "192.168.5.0/24"

[flags]
enable_exit_node = true
disable_ipv6 = true
relay_network_whitelist = "{name}"
''')
p.replace('home.toml')
PY
fi
python3 - <<'PY'
import os
from pathlib import Path
import tempfile
import tomllib

path = Path('home.toml')
original = path.read_bytes()
relay = 'tcp://easytier-us.slarker.me:11010'
if not any(peer.get('uri') == relay for peer in tomllib.loads(original.decode()).get('peer', [])):
    updated = original + f'\n[[peer]]\nuri = "{relay}"\n'.encode()
    tomllib.loads(updated.decode())
    with tempfile.NamedTemporaryFile(prefix='home.toml.backup.', dir='.', delete=False) as backup:
        backup.write(original)
    print(f'EasyTier configuration backup: {backup.name}')
    with tempfile.NamedTemporaryFile(prefix='home.toml.new.', dir='.', delete=False) as output:
        output.write(updated)
    os.replace(output.name, path)
PY
umask 022
cat >/etc/systemd/system/easytier-home.service <<'UNIT'
[Unit]
Description=EasyTier home LAN and exit gateway
After=network-online.target
Wants=network-online.target
[Service]
ExecStart=/usr/local/bin/easytier-core -c /etc/easytier-home/home.toml
Restart=always
RestartSec=5
UMask=0077
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable easytier-home
systemctl restart easytier-home
GUEST
