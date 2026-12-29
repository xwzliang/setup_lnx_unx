# Install OpenMediaVault on Proxmox

Run the installer from macOS or Linux with Python 3.8+, OpenSSH, and a
public key for this workstation. The Proxmox SSH alias must resolve to root
on the target x86-64 node. The workstation needs internet access for an
image download. The guest needs internet access for packages and DHCP
on its bridge. Use a trusted LAN during first boot. Python 3.8 checks the
requested time zone against the system files in `/usr/share/zoneinfo`.

```sh
./setup install openmediavault --apply -- --vmid 106 --name omv-new
```

Choose an unused VM ID and a distinct hostname of up to 15 characters
for Samba. The installer checks both VM and container IDs, reuses a verified
Debian 13 cloud image or downloads it if needed, verifies SHA-512 again
on Proxmox, and installs the supported OpenMediaVault 8 release with the
[OMV-Extras installer](https://github.com/OpenMediaVault-Plugin-Developers/installScript).

The installer uses `/Volumes/DeepLearn/OS/omv` as its image cache when
available, otherwise `~/.cache/setup-openmediavault/images`. Set
`--image-dir` to use a different local directory. It retains the image and
its SHA-512 checksum for later runs. The existing
[OpenMediaVault 7 ISO](https://docs.openmediavault.org/en/stable/releases.html)
can be kept alongside the cloud image for recovery.

Defaults are `pve`, `local-lvm` for VM disks, `local` for the cloud-init
ISO, `vmbr0`, 4 cores, 16 GiB RAM, and a 32 GiB boot disk. Use
`--storage`, `--iso-storage`, `--bridge`, `--cores`, `--memory`, or
`--boot-gb` to override them. DHCP assigns the IP address. Proxmox starts
the VM at host boot unless you pass `--no-onboot`. The default guest
time zone is `Asia/Singapore`. Override it with `--timezone`.

## Data disk and Samba

The default profile creates a separate 32 GiB virtual data disk. The guest
formats only the blank disk with the serial and size assigned by the
installer, mounts it as ext4 through OMV, and makes it the first member of
the `omv` mergerfs pool. The pool starts with the same create policy
(`epmfs`), minimum free space (4 GiB), and file cache setting as the original
NAS. OMV exports a writable SMB2+ share named `omv` for the new local user.
`--data-gb` changes the disk size. Use `--data-gb 0` to omit the data disk
and share.

The installer applies the existing
[Samba memory fix](../packages/samba/scripts/linux/setup_omv_smb_aio.py) and
verifies the generated share has `aio write size = 0`. It also checks that
Samba accepts an authenticated connection to the share.

For both new and reused disks, Samba setup stores `OMV_SAMBA_ZEROCONF_NAME=%h`
in OMV and redeploys Avahi. Finder’s **Network** view shows the guest hostname
(for example, `omv-new`). This avoids the [slash in the older SMB/CIFS
service name](https://github.com/openmediavault/openmediavault/issues/2176)
that Finder can mistake for a path separator. Share names stay unchanged.
Setup checks the generated service name and verifies that Avahi is running.

## Reuse the filesystem on sata1

For an installer-created VM provisioned with `--data-gb 0`, attach the
physical partition to `sata1` by its PARTUUID. Run this after the VM has
started with the disk attached.

```sh
./setup configure openmediavault --recipe configure-vm --apply -- --vmid 102 --reuse-sata1
```

The installer identifies the filesystem by UUID. If `sata1` contains a
GPT partition table, it matches that table's UUID inside the VM and
selects its single ext4 partition. It checks that the filesystem is clean
before persisting the mount in OMV. Ambiguous disks and partitions stop
setup. The installer registers existing directories as Samba shares while
preserving their contents, ownership, modes, and ACLs. Each share uses
the installer SMB account and retains the disk's existing Unix
permissions. The SMB credentials are added to the installation file
when needed.

By default, the share named `omv` uses the existing `omv` directory.
Pass `--existing-shares` with the saved layout to use other share names
or paths. Paths are relative to the filesystem root. Use `"."` explicitly
if a share covered the whole filesystem. The optional `readonly` and
`browseable` flags default to `false` and `true`.

```sh
./setup configure openmediavault --recipe configure-vm --apply -- --vmid 102 --reuse-sata1 \
  --existing-shares '[{"name":"omv","path":"."},{"name":"Media","path":"Media","readonly":true}]'
```

The Proxmox first-boot job runs this mode automatically when it attaches
the saved physical partition. Set `vm_setup.omv_shares` in the private
Proxmox machine profile to include the same layout in the installer ISO.
Missing directories and conflicting mounts or shares cause setup to stop.

## Export the existing Samba layout

Run the exporter on your workstation while the original OMV VM is
available. The defaults use the `omv` SSH alias and look up VM 102's
`sata1` filesystem through the root SSH alias `pve`. The OMV SSH user
needs passwordless sudo for the metadata reads. Use `--omv`,
`--proxmox`, and `--vmid` to select other sources, or pass
`--filesystem-uuid` to skip the Proxmox lookup.

```sh
./setup run openmediavault --recipe export-samba-shares --apply
./setup run openmediavault --recipe export-samba-shares --apply -- --profile "$HOME/proxmox-profile.json"
```

The first command prints a JSON fragment. The second updates only
`vm_setup.omv_shares` in the existing local profile. The exporter uses
read-only commands on the old hosts. Build the fresh Proxmox ISO with the
updated profile. The saved layout then works with the disk attached to the
new VM while the old VM is offline.

The export includes enabled OMV-managed share names, paths relative to
the disk, and the read-only and browseable settings. Shares on another
filesystem are reported separately. For a mergerfs share, the exporter
maps a single branch on the disk to its underlying directory and refuses
an ambiguous pool. The fresh installer uses its own SMB account and
settings for access policies and extra Samba options.

## Access and reruns

The installer prints the DHCP address and saves the generated web and SMB
passwords in a local file with mode 0600. The default file is
`~/.local/state/setup-openmediavault/<proxmox-alias>-<vmid>.txt`. Use
`--credentials-file` to choose another path. The web user is `admin`.
The SSH and SMB user is `omvadmin` by default. SSH uses the local public
key or the key passed with `--ssh-public-key`. Pass `--user` to set a
different account name. Password and root SSH logins are disabled.

If the installer was interrupted after the VM started, verify that first
boot completed in the Proxmox console or read
`/var/log/cloud-init-output.log` in the guest, then run:

```sh
./setup configure openmediavault --recipe configure-vm --apply -- --vmid 106
```

`configure` accepts the same `--proxmox` and `--credentials-file` options
and checks the installer identity before making guest changes. After setup
completes, rerunning it verifies the services and retrieves the original
credentials. If you rotate a password, use the current credentials instead
of the installation file. If a package download failed during first boot,
rerun `/usr/local/sbin/setup-omv-bootstrap` as root on the guest after
fixing connectivity, then run `configure` again. The small
`setup-omv-*.iso` on the ISO storage
contains the cloud-init seed and public key. If you later remove the VM,
you can remove its seed ISO separately.
