# Proxmox BMC Fan Control (Gigabyte MZ73-LM0 / AST2600)

Fail-safe host-driven PWM fan controller that bypasses the ASPEED AST2600
MegaRAC auto-fan daemon's intermittent 2-second 100% phantom ramp spikes on
Giga Computing `MZ73-LM0-000` hosts (observed even on BMC firmware `13.06.31`
with all temperature sensors flat around 20–44 °C).

It drives all fan headers via Gigabyte's native IPMI OEM command
(`raw 0x2e 0x10 0x0a 0x3c 0 64 1 <0-255> 0xff`, with `0 64 0 0 0` reverting to
BMC Auto Mode) while enforcing smoothed thermal curves across CPU, DIMMs, M.2,
10GbE LAN, and VRMs.

## Supported OS & Prerequisites

- **OS:** Debian (Proxmox VE) or Ubuntu running directly on the physical host
- **Privileges:** Root (`/dev/ipmi0` access; Proxmox VE runs as root by default)
- **Tools:** `python3`, `ipmitool`, `systemctl`
- **Hardware:** Verified on `MZ73-LM0-000` (AST2600 BMC, firmware `13.06.12` and `13.06.31`). The installer verifies the OEM ACK (`0a 3c 00`) before enabling the service.

## Usage

Preview first, then apply:

```sh
./setup configure proxmox-bmc-fancontrol
./setup configure proxmox-bmc-fancontrol --apply
```

Remove the daemon and revert to stock BMC Auto Mode:

```sh
./setup remove proxmox-bmc-fancontrol --recipe uninstall
./setup remove proxmox-bmc-fancontrol --recipe uninstall --apply
```

## Thermal Curves & Fail-Safe Behavior

| Zone | Sensor(s) | Curve (`°C → %`) | Notes |
| --- | --- | --- | --- |
| CPU | `k10temp` + `CPU0_TEMP` (`0x01`) | `72 → 35%`, `82 → 60%`, `90 → 100%` | 12 s median filter; instant `100%` at `≥ 90 °C` |
| DIMM | `DIMMG0` (`0x04`), `DIMMG1` (`0x05`) | `65 → 35%`, `78 → 100%` | Highest active DIMM group |
| M.2 | `M2_AMB` (`0x17`) | `58 → 35%`, `75 → 100%` | Ambient M.2 sensor |
| LAN | `OB_LAN` (`0x1d`) | `72 → 35%`, `90 → 100%` | Onboard 10GbE NIC |
| VRM | `VR_P0` (`0x0e`), `VR_DG0` (`0x10`), `VR_DG1` (`0x11`) | `85 → 35%`, `105 → 100%` | CPU & memory VRMs |

- **Idle floor:** `35%` (`89/255`), hard safety floor `77/255` (`~30%`).
- **Keep-alive:** Refreshes manual PWM every `30 s` and logs hourly health.
- **Step smoothing:** Steps up by at most `15%` per 3 s cycle (`100%` immediate if target `≥ 99%`) and waits `15 s` before stepping down by `5%`.
- **Automatic fail-safe:** Restores BMC Auto Mode on `SIGTERM`/`SIGINT`, after 5 consecutive IPMI errors, and unconditionally via systemd `ExecStopPost`.
- **Transient noise handling:** Non-hex `ipmitool shell` chatter (such as `Received ...` lines) is ignored within the 5 s response deadline rather than triggering false sensor failures.

## Verification

```sh
systemctl status pve-bmc-fancontrol.service
journalctl -u pve-bmc-fancontrol -n 20 --no-pager
ipmitool sensor reading CPU0_TEMP CPU0_FAN SYS_FAN1 SYS_FAN2 SYS_FAN3 SYS_FAN4
```
