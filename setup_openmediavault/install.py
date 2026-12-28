#!/usr/bin/env python3
"""Install and configure a fresh OpenMediaVault VM on Proxmox."""

import argparse
import base64
import fcntl
import hashlib
from io import BytesIO
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
STATE = "/var/lib/setup-omv"
TAG = "setup-omv"
PACKAGE_STATUS = (
    f"test -f {STATE}/packages-ready && exit 0; "
    f"test -f {STATE}/packages-failed && exit 2; exit 1"
)
SMB_AIO_HELPER = HERE.parent / "packages/samba/scripts/linux/setup_omv_smb_aio.py"
IMAGE = "debian-13-generic-amd64.qcow2"
MEDIA = Path("/Volumes/DeepLearn/OS/omv")
MIRRORS = ("https://cloud.debian.org/images/cloud/trixie/latest",
           "https://cdimage.debian.org/cdimage/cloud/trixie/latest")
VM_HARDWARE = {
    "settings": {"cpu": "x86-64-v2-AES", "ostype": "l26", "scsihw": "virtio-scsi-single", "startup": "order=1"},
    "boot_slot": "scsi0", "boot_order": "scsi0", "disk_options": "discard=on,iothread=1", "nic": "virtio",
}
DEFAULT_EXISTING_SHARES = [{"name": "omv", "path": "omv"}]
HARDWARE_OPTIONS = {"cpu", "ostype", "scsihw", "startup", "sockets", "numa", "machine", "bios", "vga", "balloon",
                    "affinity"}


class InstallError(Exception):
    pass


def ssh_command(host, *command):
    if host is None:
        return list(command)
    return ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o",
            "ConnectTimeout=8", "-o", "ServerAliveInterval=15", "--", host, shlex.join(command)]


def remote(host, *command, data=None, check=True):
    return subprocess.run(
        ssh_command(host, *command),
        input=data or "", text=True, capture_output=True, check=check,
    )


def authorized_key(selected):
    if selected is not None:
        candidates = [selected]
    else:
        candidates = [Path.home() / ".ssh" / name for name in ("id_ed25519.pub", "id_ecdsa.pub", "id_rsa.pub")]
    for path in candidates:
        if path.is_file():
            key = path.read_text().strip()
            if re.fullmatch(r"(?:ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp256|ecdsa-sha2-nistp384|ecdsa-sha2-nistp521) [A-Za-z0-9+/]+={0,2}(?: [^\r\n]+)?", key):
                return key
            if selected is not None:
                raise InstallError("Use an OpenSSH public key file.")
    raise InstallError("Provide an OpenSSH public key with --ssh-public-key.")


def cloud_config(args):
    identity = {"vmid": args.vmid, "user": args.user, "data_gb": args.data_gb}
    bootstrap = base64.b64encode((HERE / "bootstrap.sh").read_bytes()).decode()
    smb_aio = base64.b64encode(SMB_AIO_HELPER.read_bytes()).decode()
    # JSON scalars are YAML-compatible and keep SSH key comments literal.
    return f"""#cloud-config
hostname: {args.name}
timezone: {json.dumps(args.timezone)}
manage_etc_hosts: true
disable_root: true
ssh_pwauth: false
users:
  - name: {args.user}
    groups: [sudo]
    shell: /bin/bash
    lock_passwd: true
    sudo: ["ALL=(ALL) NOPASSWD:ALL"]
    ssh_authorized_keys:
      - {json.dumps(authorized_key(args.ssh_public_key))}
write_files:
  - path: /etc/setup-omv.json
    permissions: '0600'
    content: {json.dumps(json.dumps(identity))}
  - path: /usr/local/sbin/setup-omv-bootstrap
    permissions: '0700'
    encoding: b64
    content: {bootstrap}
  - path: /usr/local/sbin/setup-omv-smb-aio.py
    permissions: '0700'
    encoding: b64
    content: {smb_aio}
runcmd:
  - [/usr/local/sbin/setup-omv-bootstrap]
"""


def sha512(path):
    digest = hashlib.sha512()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url, path, seconds):
    return subprocess.run(["curl", "-fsSL", "--retry", "2", "--retry-all-errors", "--connect-timeout",
                           "12", "--max-time", str(seconds), "-o", str(path), url]).returncode == 0


def manifest_digest(manifest):
    for line in manifest.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[1] in (IMAGE, "*" + IMAGE) and re.fullmatch(r"[a-f0-9]{128}", fields[0]):
            return fields[0]
    return None


def cached_image(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    image = directory / IMAGE
    checksum = directory / (IMAGE + ".sha512")
    with (directory / ".setup-omv-image.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        existing = sha512(image) if image.is_file() else None
        if existing and checksum.is_file() and checksum.read_text().strip() == existing:
            print(f"Using the verified Debian image at {image}.", flush=True)
            return image, existing
        with tempfile.TemporaryDirectory(prefix=".setup-omv-image-", dir=directory) as stage:
            manifest = Path(stage) / "SHA512SUMS"
            pending = Path(stage) / IMAGE
            for mirror in MIRRORS:
                if not download(f"{mirror}/SHA512SUMS", manifest, 60):
                    continue
                digest = manifest_digest(manifest.read_text())
                if not digest:
                    continue
                if digest != existing:
                    print(f"Downloading Debian 13 to {directory}.", flush=True)
                    if not download(f"{mirror}/{IMAGE}", pending, 900) or sha512(pending) != digest:
                        continue
                    if image.exists():
                        previous = directory / f"{IMAGE}.previous-{time.time_ns()}"
                        image.rename(previous)
                    pending.replace(image)
                manifest.write_text(digest + "\n")
                manifest.replace(checksum)
                return image, digest
    raise InstallError("The Debian image could not be downloaded and verified.")


def add_text(archive, name, text):
    source = BytesIO(text.encode())
    item = tarfile.TarInfo(name)
    item.size = source.getbuffer().nbytes
    archive.addfile(item, source)


def vm_hardware(raw):
    overrides = json.loads(raw) if raw is not None else {}
    if not isinstance(overrides, dict) or overrides.keys() - VM_HARDWARE.keys():
        raise InstallError("Invalid OpenMediaVault VM hardware fields.")
    hardware = {**VM_HARDWARE, **overrides}
    settings = hardware["settings"]
    if not isinstance(settings, dict) or settings.keys() - HARDWARE_OPTIONS or any(
            type(value) not in (int, str) or not re.fullmatch(r"[a-zA-Z0-9_.,=+:-]+", str(value))
            for value in settings.values()):
        raise InstallError("Invalid OpenMediaVault Proxmox hardware setting.")
    if settings.get("bios", "seabios") != "seabios":
        raise InstallError("The OpenMediaVault installer requires SeaBIOS.")
    slot = hardware["boot_slot"]
    if slot not in ("scsi0", "sata0"):
        raise InstallError("The OpenMediaVault boot slot must be scsi0 or sata0.")
    order = hardware["boot_order"]
    if not isinstance(order, str) or order.split(";")[0] != slot or set(order.split(";")) - {slot, "ide2", "net0"}:
        raise InstallError("Invalid OpenMediaVault VM boot order.")
    options = hardware["disk_options"]
    if not isinstance(options, str) or (options and any(
            not re.fullmatch(r"(?:cache|discard|iothread|ssd)=[a-zA-Z0-9_-]+", option)
            for option in options.split(","))):
        raise InstallError("Invalid OpenMediaVault boot disk options.")
    if hardware["nic"] not in ("virtio", "e1000", "vmxnet3", "rtl8139"):
        raise InstallError("Invalid OpenMediaVault network adapter model.")
    return hardware


def provision(args):
    hardware = vm_hardware(getattr(args, "vm_hardware", None))
    seed = cloud_config(args)
    remote(args.proxmox, "pvesh", "get", "/cluster/nextid", "--vmid", str(args.vmid))
    members = remote(args.proxmox, "pvesh", "get", "/cluster/resources", "--type", "vm", "--output-format", "json")
    if any((member.get("name") or "").casefold() == args.name for member in json.loads(members.stdout)):
        raise InstallError("Another Proxmox guest has this name. Choose a distinct --name.")
    destination = credentials_path(args)
    if destination.exists() or destination.is_symlink():
        raise InstallError("The credentials destination already exists. Choose another --credentials-file.")
    directory = args.image_dir or (MEDIA if MEDIA.is_dir() else Path.home() / ".cache/setup-openmediavault/images")
    image, checksum = cached_image(directory)
    script = (HERE / "provision.sh").read_text()
    qm_options = [item for key, value in hardware["settings"].items() for item in (f"--{key}", str(value))]
    command = ssh_command(args.proxmox, "bash", "-c", script, "setup-omv", str(args.vmid), args.name,
                          args.storage, args.iso_storage, args.bridge, str(args.memory), str(args.cores),
                          str(args.boot_gb), str(args.data_gb), "0" if args.no_onboot else "1",
                          getattr(args, "provision_tag", None) or "", hardware["boot_slot"],
                          hardware["boot_order"], hardware["disk_options"], hardware["nic"],
                          "1" if args.provision_only else "0", *qm_options)
    print("Transferring the verified image and cloud-init seed to Proxmox.", flush=True)
    with subprocess.Popen(command, stdin=subprocess.PIPE) as process:
        try:
            with process.stdin, tarfile.open(fileobj=process.stdin, mode="w|") as archive:
                add_text(archive, "checksum", checksum)
                add_text(archive, "user-data", seed)
                with image.open("rb") as source:
                    item = tarfile.TarInfo("image.qcow2")
                    item.size = os.fstat(source.fileno()).st_size
                    archive.addfile(item, source)
        except BrokenPipeError:
            pass
        if process.wait():
            raise InstallError(f"Proxmox provisioning failed with exit status {process.returncode}.")


def guest(args, *command, data=None, timeout=30):
    options = ["--timeout", str(timeout)]
    if data is not None:
        options += ["--pass-stdin", "1"]
    result = remote(args.proxmox, "qm", "guest", "exec", str(args.vmid), *options, "--", *command,
                    data=data, check=False)
    if result.returncode:
        raise InstallError(result.stderr.strip() or "The Proxmox guest agent did not respond.")
    reply = json.loads(result.stdout)
    if not reply.get("exited"):
        raise InstallError("The guest command is still running. Check the guest before retrying.")
    return reply


def wait_for_packages(args):
    print("Waiting for Debian first boot and OpenMediaVault packages.", flush=True)
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        try:
            packages = guest(args, "/bin/sh", "-c", PACKAGE_STATUS).get("exitcode")
            if packages == 0:
                return
            state = None
            if packages != 2:
                report = guest(args, "/usr/bin/cloud-init", "status", "--format", "json")
                state = json.loads(report.get("out-data") or "{}").get("status")
        except (ValueError, InstallError):
            pass
        else:
            if packages == 2 or state in ("done", "error"):
                # Bootstrap may have finished between the agent calls.
                ready = guest(args, "/usr/bin/test", "-f", f"{STATE}/packages-ready")
                if ready.get("exitcode") == 0:
                    return
                raise InstallError("First boot failed. Inspect /var/log/cloud-init-output.log on the VM.")
        time.sleep(5)
    raise InstallError("Timed out waiting for first boot. Check the VM console or run configure again.")


def credentials_path(args):
    return args.credentials_file or (
        Path.home() / ".local/state/setup-openmediavault" / f"{args.proxmox or 'local'}-{args.vmid}.txt"
    )


def save_credentials(args, credentials):
    destination = credentials_path(args)
    destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        with os.fdopen(os.open(destination, flags, 0o600), "w") as output:
            output.write(credentials)
    except FileExistsError:
        if destination.is_symlink() or not destination.is_file() or destination.stat().st_mode & 0o077:
            raise InstallError("The credentials destination already exists. Choose another --credentials-file.")
        previous = destination.read_text()
        if previous != credentials:
            added = credentials[len(previous):]
            if (not getattr(args, "reuse_sata1", False) or not credentials.startswith(previous)
                    or "SMB password:" in previous
                    or not re.fullmatch(r"SMB username: [^\n]+\nSMB password: [^\n]+\n", added)):
                raise InstallError("The credentials destination already exists. Choose another --credentials-file.")
            with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
                pending = Path(temporary) / destination.name
                with os.fdopen(os.open(pending, flags, 0o600), "w") as output:
                    output.write(credentials)
                pending.replace(destination)
    return destination


def sata1_disk_identity(host, config):
    drive = re.search(r"^sata1: (.*)$", config, re.MULTILINE)
    if drive is None:
        raise InstallError("Attach the existing physical data partition to sata1 first.")
    volume, *fields = drive[1].split(",")
    path = volume
    for prefix in ("file=", "volume="):
        if path.startswith(prefix):
            path = path[len(prefix):]
    options = dict(field.split("=", 1) for field in fields if "=" in field)
    if (not re.fullmatch(r"/dev/disk/by-partuuid/[A-Fa-f0-9-]+", path)
            or options.get("format", "raw") != "raw" or options.get("media", "disk") != "disk"
            or options.get("ro", "0") not in ("0", "off") or options.get("snapshot", "0") not in ("0", "off")):
        raise InstallError("sata1 must be a writable raw partition attached by its PARTUUID.")
    remote(host, "test", "-b", path)
    probe = remote(host, "blkid", "-p", "-o", "export", "--", path).stdout
    tags = dict(line.split("=", 1) for line in probe.splitlines() if "=" in line)
    uuid_format = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
    filesystem_uuid = tags.get("UUID", "").lower()
    table_uuid = tags.get("PTUUID", "").lower()
    if tags.get("TYPE") == "ext4" and not tags.get("PTTYPE") and re.fullmatch(uuid_format, filesystem_uuid):
        return {"uuid": filesystem_uuid}
    if tags.get("PTTYPE") == "gpt" and not tags.get("TYPE") and re.fullmatch(uuid_format, table_uuid):
        return {"ptuuid": table_uuid}
    raise InstallError("sata1 must contain an existing ext4 filesystem or an identifiable GPT partition table.")


def configure(args):
    config = remote(args.proxmox, "qm", "config", str(args.vmid), "--current").stdout
    tags = re.search(r"^tags: (.*)$", config, re.MULTILINE)
    if not tags or TAG not in re.split("[;,]", tags[1]):
        raise InstallError("This VM was not created by setup_openmediavault.")
    command = ["/usr/bin/python3", "-", str(args.vmid)]
    if getattr(args, "reuse_sata1", False):
        layout = args.existing_shares if args.existing_shares is not None else DEFAULT_EXISTING_SHARES
        command.append(json.dumps({**sata1_disk_identity(args.proxmox, config), "shares": layout}))
    wait_for_packages(args)
    code = (HERE / "configure_guest.py").read_text()
    result = guest(args, *command, timeout=300, data=code)
    if result.get("exitcode") != 0:
        raise InstallError(result.get("err-data", "OpenMediaVault guest configuration failed.").strip())
    if result.get("out-truncated"):
        raise InstallError("OpenMediaVault guest returned incomplete verification data.")
    summary = json.loads(result["out-data"])
    credentials = guest(args, "/usr/bin/cat", f"{STATE}/credentials")
    if credentials.get("exitcode") != 0 or credentials.get("out-truncated") or not credentials.get("out-data"):
        raise InstallError("Could not retrieve the guest credentials.")
    destination = save_credentials(args, credentials["out-data"])
    address = ipaddress.IPv4Address(summary["address"])
    print(f"OpenMediaVault {summary['version']}: http://{address}")
    print(f"SSH: ssh {summary['user']}@{address}")
    for name in summary["shares"]:
        print(f"SMB: smb://{address}/{quote(name, safe='')}")
    print(f"Credentials saved at {destination}")


def between(minimum, maximum):
    def parse(value):
        if not re.fullmatch(r"[0-9]+", value) or not minimum <= int(value) <= maximum:
            raise argparse.ArgumentTypeError(f"Enter a number between {minimum} and {maximum}.")
        return int(value)
    return parse


def valid_timezone(name):
    try:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    except ImportError:
        # Python 3.8 has no zoneinfo. Check the system's compiled IANA data.
        if any(part in ("", ".", "..") for part in name.split("/")):
            return False
        path = Path("/usr/share/zoneinfo") / name
        try:
            with path.open("rb") as zone:
                return zone.read(4) == b"TZif"
        except OSError:
            return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    for operation in ("install", "configure"):
        command = commands.add_parser(operation)
        command.add_argument("--vmid", type=between(100, 999999999), required=True)
        transport = command.add_mutually_exclusive_group()
        transport.add_argument("--proxmox", default="pve", help="root SSH target (default pve)")
        transport.add_argument("--local-proxmox", action="store_true", help="run on the Proxmox node as root")
        command.add_argument("--timeout", type=between(10, 7200), default=1800, help="first boot wait in seconds")
        command.add_argument("--credentials-file", type=Path, help="new private file for generated passwords")
        if operation == "configure":
            command.add_argument("--reuse-sata1", action="store_true", help="mount the existing ext4 filesystem on sata1")
            command.add_argument("--existing-shares", type=json.loads, help="JSON list of shares on the existing disk")
        if operation == "install":
            command.add_argument("--name", default="omv")
            command.add_argument("--storage", default="local-lvm")
            command.add_argument("--iso-storage", default="local")
            command.add_argument("--image-dir", type=Path, help="local Debian image cache directory")
            command.add_argument("--bridge", default="vmbr0")
            command.add_argument("--memory", type=between(2048, 262144), default=16384, help="RAM in MiB")
            command.add_argument("--cores", type=between(1, 128), default=4)
            command.add_argument("--boot-gb", type=between(16, 16384), default=32)
            command.add_argument("--data-gb", type=between(0, 65536), default=32, help="new share disk in GiB, or 0 to skip")
            command.add_argument("--user", default="omvadmin", help="SSH and SMB user")
            command.add_argument("--timezone", default="Asia/Singapore")
            command.add_argument("--ssh-public-key", type=Path)
            command.add_argument("--no-onboot", action="store_true")
            command.add_argument("--provision-only", action="store_true", help="leave the VM stopped and autostart disabled")
            command.add_argument("--provision-tag", help="add a VM ownership tag")
            command.add_argument("--vm-hardware", help="JSON virtual hardware from the Proxmox VM profile")
    args = parser.parse_args()
    if args.local_proxmox:
        args.proxmox = None
    elif not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*(?:@[a-zA-Z0-9][a-zA-Z0-9._-]*)?", args.proxmox):
        parser.error("Invalid Proxmox SSH target.")
    if args.operation == "configure" and args.existing_shares is not None and not args.reuse_sata1:
        parser.error("--existing-shares requires --reuse-sata1.")
    if args.operation == "install":
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,14}", args.name) or args.name.endswith("-"):
            parser.error("Use a lowercase hostname of at most 15 characters for Samba.")
        if args.user in ("root", "admin", "debian", "nobody") or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", args.user):
            parser.error("Use a new local username for --user.")
        for label in ("storage", "iso_storage", "bridge"):
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", getattr(args, label)):
                parser.error(f"Invalid {label.replace('_', ' ')}.")
        if 0 < args.data_gb < 8:
            parser.error("The mergerfs data disk must be at least 8 GiB, or 0 to skip it.")
        if args.provision_tag is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.provision_tag):
            parser.error("Invalid --provision-tag.")
        if not valid_timezone(args.timezone):
            parser.error("Use an IANA time zone such as Asia/Singapore.")
    return args


def main():
    args = arguments()
    try:
        if args.operation == "install":
            provision(args)
            if args.provision_only:
                return
        configure(args)
    except (InstallError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError):
            detail = (error.stderr or "").strip() or f"Proxmox returned exit status {error.returncode}."
        else:
            detail = str(error)
        sys.exit(f"Error: {detail}")


if __name__ == "__main__":
    main()
