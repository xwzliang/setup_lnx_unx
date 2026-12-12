#!/usr/bin/env python3
"""Render a private 25.12 candidate from an explicitly authorized router backup.

Never restore the old /etc wholesale. No password hashes or SSH host keys are
imported. Output and firmware contain credentials: keep them outside Git.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import shlex
import subprocess
import tarfile
import uuid


def parse_uci(text):
    sections = []
    for line in text.splitlines():
        tokens = shlex.split(line, comments=True)
        if not tokens:
            continue
        if tokens[0] == 'config' and len(tokens) in (2, 3):
            sections.append([tokens, []])
        elif tokens[0] in ('option', 'list') and len(tokens) == 3 and sections:
            sections[-1][1].append(tokens)
        else:
            raise ValueError('Unsupported UCI syntax; inspect private source')
    return sections


def dump_uci(sections):
    return '\n\n'.join(' '.join(map(shlex.quote, head)) + '\n' + '\n'.join(
        '\t' + ' '.join(map(shlex.quote, option)) for option in options)
        for head, options in sections) + '\n'


def set_option(section, key, value):
    section[1][:] = [x for x in section[1] if x[1] != key]
    section[1].append(['option', key, str(value)])


def render(archive, out, state):
    os.umask(0o077)
    out.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    def write(name, data, mode=0o600):
        dest = out / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data if isinstance(data, bytes) else data.encode())
        dest.chmod(mode)
    with tarfile.open(archive) as tar:
        members = {m.name.lstrip('./'): m for m in tar.getmembers()}
        def read(name):
            return tar.extractfile(members[name]).read()
        # Carry only the service's data, core and policy hooks, not old OS files.
        for name, member in members.items():
            if '..' in Path(name).parts or Path(name).is_absolute():
                raise ValueError('Unsafe archive member')
            if name.startswith(('etc/openclash/', 'etc/openclash-killswitch/')):
                if member.isfile():
                    write(name, read(name), 0o700 if member.mode & 0o111 else 0o600)
                elif member.issym():
                    # Recreate the required core link explicitly below. Ignore
                    # cached /tmp links so no external paths are followed.
                    continue
        for name in ['network', 'dhcp', 'openclash', 'system']:
            sections = parse_uci(read('etc/config/' + name).decode())
            if name == 'dhcp':
                for section in sections:
                    if section[0][1] == 'dnsmasq':
                        # Bootstrap DNS until OpenClash performs its own hijack.
                        set_option(section, 'noresolv', '0')
                        set_option(section, 'resolvfile', '/tmp/resolv.conf.d/resolv.conf.auto')
                        section[1][:] = [x for x in section[1] if x[1] != 'server']
            if name == 'openclash':
                config = next(s for s in sections if s[0] == ['config', 'openclash', 'config'])
                for key, value in {'enable': 1, 'core_type': 'Meta', 'small_flash_memory': 0,
                                   'auto_update': 0, 'servers_update': 0}.items():
                    set_option(config, key, value)
            write('etc/config/' + name, dump_uci(sections))
        firewall = parse_uci(read('etc/config/firewall').decode())
        firewall = [s for s in firewall if s[0][1] != 'include']
        for section in firewall:
            if section[0][1] == 'defaults':
                section[1][:] = [x for x in section[1] if x[1] not in ('fullcone', 'flow_offloading', 'flow_offloading_hw')]
                set_option(section, 'flow_offloading', 0)
                set_option(section, 'flow_offloading_hw', 0)
        write('etc/config/firewall', dump_uci(firewall))
        write('etc/dropbear/authorized_keys', read('etc/dropbear/authorized_keys'))
    plan_path = state / 'plan.json'
    plan = json.loads(plan_path.read_text()) if plan_path.exists() else {}
    plan.update(version='25.12.2', openclash='0.48.002')
    plan.setdefault('extroot_uuid', str(uuid.uuid4()))
    plan_path.write_text(json.dumps(plan, indent=2) + '\n')
    signature = plan.get('rollback_disk_signature')
    if not signature or len(signature) != 8 or any(c not in '0123456789abcdef' for c in signature):
        raise ValueError('Record the original rollback disk signature before building')
    write('etc/usb-trial.yaml', 'rollback_disk_signature: "' + signature + '"\n')
    scripts = Path(__file__).resolve().parent
    for source, target in [('trial-boot.sh', 'usb-trial-boot'),
                           ('trial-health.rb', 'usb-trial-health'),
                           ('trial-rearm.rb', 'usb-trial-rearm')]:
        write('usr/sbin/' + target, (scripts / source).read_bytes(), 0o700)
    write('etc/init.d/usb-trial', '''#!/bin/sh /etc/rc.common
START=19
USE_PROCD=1
start_service() {
    procd_open_instance
    procd_set_param command /usr/sbin/usb-trial-boot
    procd_close_instance
}
''', 0o700)
    access_path = state / 'usb-root-password.txt'
    if not access_path.exists():
        access_path.write_text(secrets.token_urlsafe(24) + '\n')
        access_path.chmod(0o600)
    hashed = subprocess.check_output(['openssl', 'passwd', '-6', '-stdin'], input=access_path.read_bytes()).decode().strip()
    # This is a NEW credential, never a copy of the original router's hash.
    write('etc/shadow', f'root:{hashed}:20000:0:99999:7:::\n' +
          'daemon:*:0:0:99999:7:::\nftp:*:0:0:99999:7:::\nnetwork:*:0:0:99999:7:::\n' +
          'nobody:*:0:0:99999:7:::\nntp:*:0:0:99999:7:::\nlogd:*:0:0:99999:7:::\n' +
          'ubus:*:0:0:99999:7:::\ndnsmasq:*:0:0:99999:7:::\nrpc:*:0:0:99999:7:::\n')
    write('etc/config/dropbear', "config dropbear\n option Port '22'\n option PasswordAuth 'on'\n option RootPasswordAuth 'on'\n")
    write('etc/config/fstab', f"""config global
 option anon_swap '0'
 option anon_mount '0'
 option auto_swap '0'
 option auto_mount '0'
 option delay_root '10'
 option check_fs '1'
config mount 'usb_overlay'
 option target '/overlay'
 option uuid '{plan['extroot_uuid']}'
 option fstype 'ext4'
 option options 'rw,noatime'
 option enabled '1'
""")
    write('etc/sysctl.d/90-disable-ipv6.conf', 'net.ipv6.conf.all.disable_ipv6=1\nnet.ipv6.conf.default.disable_ipv6=1\n')
    write('etc/nftables.d/20-setup-service-guard.nft', """chain setup_service_guard {
 type filter hook prerouting priority -310; policy accept;
 iifname { "lo", "br-lan", "wireguard", "docker0", "utun" } return
 fib daddr type != local return
 tcp dport { 22, 80, 81, 443, 444, 7681, 7788, 7789, 7874, 7890, 7892, 7893, 7895, 9090, 15051, 60000 } counter drop
 udp dport { 7788, 7789, 7874, 7892, 7893, 7895 } counter drop
}
""")
    # Native fw4 manages interception. Never install fw3 kill-switch init/hotplug.
    write('etc/openclash-killswitch/enabled', '0\n')
    write('etc/uci-defaults/99-setup-usb', """#!/bin/sh
chmod 700 /etc/openclash/core/clash_meta
ln -sf /etc/openclash/core/clash_meta /etc/openclash/clash
/etc/init.d/openclash enable
/etc/init.d/usb-trial enable
exit 0
""", 0o700)
    # These directories are merged into the OS, not just private build storage.
    for directory in out.rglob('*'):
        if directory.is_dir():
            directory.chmod(0o755)
    (out / 'etc/dropbear').chmod(0o700)
    print('Private candidate files rendered; no original root password or SSH host keys imported')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('state', type=Path)
    args = parser.parse_args()
    render(args.archive, args.output, args.state)
