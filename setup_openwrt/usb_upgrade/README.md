# USB candidate with OpenClash and extroot

This workflow builds a separate BIOS/x86-64 system. The USB flashing phase never upgrades or reboots
the production SSD. The separate trial installer adds a backed-up GRUB entry
and a copy of the new kernel to the SSD boot partition; its original kernel,
OS partition and Docker data remain unchanged. Firmware images and workspaces **contain credentials** and
must remain outside Git, in directories with mode 0700.

Pinned public inputs:

- ImmortalWrt 25.12.2 x86/64 ImageBuilder from
  https://downloads.immortalwrt.org/releases/25.12.2/targets/x86/64/
- OpenClash 0.48.002 APK from its official GitHub release.
- The currently installed Mihomo core and saved subscriptions from the router.
- The official firmware signing key `467a35c14d7fbc5c`, from the ImmortalWrt
  keyring commit `14e1f88b521f6466dfcc06b055646cfa25e8e02f`.

`build.sh` checks pinned artifact hashes. APK verifies distribution package
signatures during assembly. Record the resulting package manifest because the
release's package repositories receive updates after the firmware release.
The custom image has its own checksum; it is not an untouched vendor image.

## Scope and disk layout

The USB contains the BIOS boot partition, a 1 GiB squashfs system partition,
and an ext4 third partition using the remaining space (minus a trailing safety
margin). The third partition is mounted at `/overlay` by UUID. `block-mount`,
USB storage drivers, ext4 support, OpenClash and its dependencies are all in the
base image. No package download is required to mount extroot or start the proxy.

Migration retains WAN/LAN/WireGuard configuration, DHCP reservations, the saved
subscriptions, fallback/service policy hooks, custom rules, core and geodata.
The kill switch remains OFF. The saved DNS protection state is retained.
Legacy fw3 includes are removed; the service ingress guard uses native nftables.
IPv6 remains disabled. The candidate never imports the SSD's old fstab or mounts
its Docker partition. The distribution's automatic disk-mount package is excluded;
only the configured extroot and the temporary GRUB state mount are used. Docker/subconverter and the Home SOCKS listener are restored after acceptance
with `restore_upgrade_services.py`; saved proxy subscriptions do not require them
to boot. Docker uses `/overlay/docker`, never the old SSD Docker partition. The
converter keeps image `xwzliang/subconverter-custom:0.0.2` and the existing config
mount and port 15051. Home keeps its original authenticated port 7789 using
microsocks, protected by the native ingress guard; the unavailable PassWall LuCI
server UI is not migrated. Other PassWall server types are explicitly refused.
The old fw3 kill-switch installer must not be used to enable protection on fw4.

Root password hashes and private SSH host keys are excluded from the snapshot.
The candidate gets a new root password in `state/usb-root-password.txt` (0600),
retains authorized public keys, and generates fresh SSH host keys on first boot.
Use a distinct SSH host-key alias so the original router's known-host entry stays
intact. Retain the password file privately for LuCI login.

## Private inputs and reusable phases

Use a Linux build machine with Docker. The VM harness uses software emulation,
so nested KVM is not required when the build machine is itself virtualized.
The default builder is SSH alias `daily`. Create a private workspace containing:

- `imagebuilder.tar.zst`, the pinned official ImageBuilder archive;
- `luci-app-openclash-0.48.002.apk`;
- `current-config.tar.gz`, an explicitly authorized snapshot of `/etc/config`,
  `/etc/openclash`, `/etc/dropbear/authorized_keys`, `/etc/openclash-killswitch`,
  `/usr/sbin/router-service-guard`, `/etc/firewall.user` and `/etc/sysctl.d`.

Do not copy `/etc/shadow` or private Dropbear host keys into that snapshot.
Download and verify the official `sha256sums` and `sha256sums.sig` before building.
The signing key is available independently through the official GitHub keyring.

From the repository root:

```sh
./setup run openwrt --recipe usb-upgrade-build --apply
./setup run openwrt --recipe usb-upgrade-layout --apply -- --disk-bytes 31457280000
./setup run openwrt --recipe usb-upgrade-vm --apply
```

Override `--builder` and `--workspace` as needed. The current VM harness models
this router's two ports, their MAC addresses and LAN 192.168.5.1; adapt `vm.sh`
before testing a different router. All VM ports bind to the container's loopback; no host ports are published,
and neither virtual NIC is bridged to the household LAN.

The VM boots the candidate as USB mass storage through BIOS, using a disposable
qcow2 overlay. SSH is reachable only through `docker exec -i immortalwrt-usb-test socat STDIO TCP:127.0.0.1:2222` over the existing builder SSH connection. Disable WireGuard and change
the VM-only WAN to DHCP before Internet tests; the production candidate retains
the original PPPoE settings. Validate extroot, SSH, LuCI, firewall4, core startup,
provider priorities and Internet access without Claude/Anthropic requests.
Record successful checks in `state/vm-verified.json`, including the exact
`prefix_sha256` and `extroot_uuid` from `state/plan.json`. Do not record success
merely because QEMU starts. Stop the test container after verification.

Only then write the explicitly identified USB:

```sh
./setup run openwrt --recipe usb-upgrade-flash --apply -- --usb-device sdb --erase-serial FC224D421AB9C
```

Never reuse that serial/device example for another stick. Inspect its sysfs USB
identity first. `flash.sh` checks the serial, exact capacity, USB ancestry,
removable flag, mount/swap usage, holders, payload length and hash before writing.
Vendor hotplug automount hooks are suppressed only for that disk during flashing
and restored on exit. Only its `/mnt/sdXN` automounts may be unmounted; live
root, overlay, boot, Docker and arbitrary mounts always cause refusal.
It reads the firmware prefix back, formats only partition 3, verifies extroot,
and performs no reboot. Flashing is a logical erase, not secure data sanitization.
Do not remove the USB during writing. If interrupted, inspect it and rerun the
explicit flash phase; the production SSD remains the recovery system.

## One-shot cutover and automatic rollback

`install_upgrade_trial.py --reboot` arms a trial entry in the existing SSD's
GRUB and reboots. Keep BIOS boot order SSD-first. The SSD loads a copy of the
new kernel, which mounts the USB system by PARTUUID; no BIOS USB-first setting
is needed. The early Linux trial service restores the SSD as the default before
waiting
for networking. A subsequent reboot returns to the SSD unless the candidate
passes its health checks. The installed minimal GRUB lacks environment-write
commands; this deliberately does not depend on `load_env`/`save_env`.
The installer backs up GRUB, retains both original menu entries and validates
physical USB read-back and the tested kernel before arming the trial.

The candidate allows ten minutes for LAN management, extroot, firewall guard,
OpenClash, provider/service groups, and authenticated example.com/Baidu checks.
Three consecutive passes rearm the USB entry for the next boot. Failure reboots
into the original SSD. No Claude/Anthropic requests are used. This is a boot-time
acceptance check, not a permanent Internet watchdog. Provider preference can
still be changed manually after migration.

This cannot automatically recover a firmware/bootloader freeze, failure before
the early service disarms USB, or a hard kernel hang when no hardware watchdog
is available. Keep a local screen/keyboard and
wired management computer ready. Selecting the original ImmortalWrt menu entry
boots the SSD. From that system, restore `/boot/grub/grub.cfg.pre-usb` to
`/boot/grub/grub.cfg`. A USB started
independently from BIOS without `setup_usb_trial=1` has no SSD rollback timer.

The one-shot VM test uses `prepare_trial_test.py` with a private copy of the
original boot prefix, not the original OS/data partition. The old menu is a
non-booting stub; the console must show it selected after the failure reboot. Test actual health-failure reboot,
then healthy startup and rearming; record `one_shot_rollback_tested: true` and
`kernel_sha256` along with the image identity in `state/vm-verified.json`.
After privately saving `original-grub.cfg` and `original-boot-prefix.img`
(the MBR through the end of partition 1), run `prepare_upgrade_usb.py vm --trial`.
Archive the previous `vm.qcow2` and remove the stopped test container first.
The trial harness uses `TRIAL_BOOT=1` and the same resource-limited software VM.
Current migration assumptions: BIOS MBR partition 1 boot / partition 2 system,
LAN 192.168.5.1, and the saved Antigravity service policy. Adapt and retest these
for a different router; the scripts refuse unexpected bootloader layouts.

Use `ssh -o HostKeyAlias=immortalwrt-usb root@192.168.5.1` for the new system.
Before accepting it, confirm the version, `/overlay` UUID and capacity, correct
USB boot disk, WAN connectivity, local access and OpenClash provider routing.
There will be an Internet interruption during the physical reboot. Run
`monitor_upgrade.py` on the management Mac to watch the LAN independently of
Internet access; it reports either health acceptance or the original system.
The new host key is saved privately as `router-known-hosts` in its state folder.

After the monitor reports acceptance, run:

```sh
./setup run openwrt --recipe restore-upgrade-services --apply
```

It uses the private snapshot and new known-host file in the same state directory.
Verify converter `/version`, authenticated/unauthenticated SOCKS behavior, WAN
ingress restrictions and ordinary LAN routing after service restoration.

Tests: `python3 -m unittest discover -s setup_openwrt -p test_usb_upgrade.py -v`
from the repository root, plus the isolated VM and USB read-back checks.
