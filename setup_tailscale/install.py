#!/usr/bin/env python3
"""Provision a Debian Tailscale gateway on Proxmox and configure the guest."""
import argparse
import ipaddress
from pathlib import Path
import re
import shlex
import subprocess
import time


def ssh(host, *command, **kwargs):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                           "--", host, shlex.join(command)], check=True, text=True, **kwargs)


CREATE = """set -eu
vmid=$1
bridge=$2
storage=$3
shift 3
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
cat >admin.pub
base=https://cloud.debian.org/images/cloud/bookworm/latest
img=debian-12-genericcloud-amd64.qcow2
curl -fsSL --retry 2 "$base/$img" -o "$img"
curl -fsSL "$base/SHA512SUMS" | grep -F " $img" >checksum
sha512sum -c checksum
qm create "$vmid" --name tailscale-gateway --ostype l26 --cores 1 --memory 1024 \
  --net0 "virtio,bridge=$bridge" --scsihw virtio-scsi-pci \
  --scsi0 "$storage:0,import-from=$work/$img" --ide2 "$storage:cloudinit" \
  --boot order=scsi0 --ipconfig0 ip=dhcp --ciuser gateway --sshkeys "$work/admin.pub" \
  --serial0 socket --vga serial0 --onboot 1 "$@"
qm resize "$vmid" scsi0 8G
qm start "$vmid"
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pve", default="pve")
    p.add_argument("--router", default="root@192.168.5.1", help="DHCP lease lookup via SSH")
    p.add_argument("--storage", default="local-lvm")
    p.add_argument("--bridge", default="vmbr0")
    p.add_argument("--affinity", help="Proxmox host CPU list for a new gateway VM, e.g. 56-63")
    p.add_argument("--subnet", type=ipaddress.IPv4Network, default="192.168.5.0/24")
    p.add_argument("--public-key", type=Path, default=Path.home()/".ssh/id_ed25519.pub")
    a = p.parse_args()
    inventory = ssh(a.pve, "qm", "list", capture_output=True).stdout.splitlines()
    matches = [r.split() for r in inventory if len(r.split()) >= 3 and r.split()[1] == "tailscale-gateway"]
    if len(matches) > 1:
        p.error("Multiple VMs named tailscale-gateway")
    if matches:
        vmid, _, state = matches[0][:3]
        cfg = ssh(a.pve, "qm", "config", vmid, capture_output=True).stdout
        if "ciuser: gateway" not in cfg.splitlines() or "cloudinit" not in cfg:
            p.error("Existing VM has an unexpected cloud-init configuration")
        if a.affinity is not None and f"affinity: {a.affinity}" not in cfg.splitlines():
            p.error("Existing gateway has different CPU affinity. Review its Proxmox configuration.")
        if state == "stopped":
            ssh(a.pve, "qm", "start", vmid)
    else:
        options = []
        if a.affinity is not None:
            if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?(?:,[0-9]+(?:-[0-9]+)?)*", a.affinity):
                p.error("Invalid CPU affinity list")
            options = ["--affinity", a.affinity]
        vmid = ssh(a.pve, "pvesh", "get", "/cluster/nextid", capture_output=True).stdout.strip()
        ssh(a.pve, "sh", "-c", CREATE, "create", vmid, a.bridge, a.storage, *options,
            input=a.public_key.read_text())
    cfg = ssh(a.pve, "qm", "config", vmid, capture_output=True).stdout
    mac = re.search(r"^net0: virtio=([0-9a-f:]{17}),", cfg, re.M | re.I)
    if not mac:
        p.error("Cannot identify the guest NIC")
    for _ in range(40):
        leases = ssh(a.router, "cat", "/tmp/dhcp.leases", capture_output=True).stdout.splitlines()
        ips = [r.split()[2] for r in leases if len(r.split()) >= 3 and r.split()[1].lower() == mac[1].lower()]
        if ips:
            addr = ipaddress.IPv4Address(ips[0])
            if addr not in a.subnet:
                p.error("Guest DHCP address outside the advertised LAN")
            dest = f"gateway@{addr}"
            opts = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o",
                    "StrictHostKeyChecking=accept-new", dest]
            if subprocess.run(opts + ["true"], check=False).returncode == 0:
                break
        time.sleep(3)
    else:
        p.error("Guest SSH unavailable. Rerun after DHCP and cloud-init finish.")
    print(f"Configuring VM {vmid} at {addr}", flush=True)
    with Path(__file__).with_name("configure-guest.sh").open() as script:
        subprocess.run(opts + [f"sudo sh -s -- {a.subnet}"], stdin=script, check=True)


if __name__ == "__main__":
    main()
