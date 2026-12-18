#!/usr/bin/env python3
"""Configure Proxmox USB Bluetooth passthrough and Home Assistant Bluetooth."""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import time
from typing import Any

USB_ID_RE = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{4}$")
USB_SLOT_RE = re.compile(r"^usb[0-9]+$")
MAC_RE = re.compile(r"\b([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})\b")

PVE_DETECT_USB_SCRIPT = r"""
import glob, json, os

def read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            return fh.read().strip()
    except OSError:
        return ""

devices = []
for dev in sorted(glob.glob("/sys/bus/usb/devices/*")):
    vid = read_text(os.path.join(dev, "idVendor")).lower()
    pid = read_text(os.path.join(dev, "idProduct")).lower()
    if not (vid and pid):
        continue
    dev_cls = (
        read_text(os.path.join(dev, "bDeviceClass")).lower(),
        read_text(os.path.join(dev, "bDeviceSubClass")).lower(),
        read_text(os.path.join(dev, "bDeviceProtocol")).lower(),
    )
    is_bt = dev_cls == ("e0", "01", "01")
    drivers = []
    dev_name = os.path.basename(dev)
    for iface in sorted(glob.glob(os.path.join(dev, f"{dev_name}:*"))):
        if_cls = (
            read_text(os.path.join(iface, "bInterfaceClass")).lower(),
            read_text(os.path.join(iface, "bInterfaceSubClass")).lower(),
            read_text(os.path.join(iface, "bInterfaceProtocol")).lower(),
        )
        driver_link = os.path.join(iface, "driver")
        driver = os.path.basename(os.readlink(driver_link)) if os.path.islink(driver_link) else ""
        if driver:
            drivers.append(driver)
        if if_cls == ("e0", "01", "01") or driver == "btusb":
            is_bt = True
    devices.append({
        "bus_port": dev_name,
        "usb_id": f"{vid}:{pid}",
        "product": read_text(os.path.join(dev, "product")),
        "manufacturer": read_text(os.path.join(dev, "manufacturer")),
        "is_bluetooth": is_bt,
        "drivers": sorted(set(drivers)),
    })

print(json.dumps(devices))
"""

HA_ADAPTERS_SCRIPT = r"""
import glob, json, os, re, subprocess

adapters = []
try:
    proc = subprocess.run(["bluetoothctl", "list"], capture_output=True, text=True, check=False)
    for line in proc.stdout.splitlines():
        match = re.search(r"Controller\s+([0-9A-Fa-f:]{17})\s*(.*)", line)
        if match:
            adapters.append({
                "address": match.group(1).upper(),
                "name": match.group(2).strip(),
                "source": "bluetoothctl",
            })
except FileNotFoundError:
    pass

if not adapters:
    for hci in sorted(glob.glob("/sys/class/bluetooth/hci*")):
        addr_path = os.path.join(hci, "address")
        if os.path.isfile(addr_path):
            addr = open(addr_path, encoding="utf-8").read().strip().upper()
            if addr:
                adapters.append({
                    "address": addr,
                    "name": os.path.basename(hci),
                    "source": "sysfs",
                })

print(json.dumps(adapters))
"""

HA_RECONCILE_SCRIPT = r"""
import json, os, re, sys, urllib.error, urllib.request

payload = json.loads(sys.stdin.read())
base_url = payload["ha_url"].rstrip("/")
token_file = payload["token_file"]
active_macs = [m.upper() for m in payload["active_macs"]]
apply_changes = bool(payload["apply"])
keep_stale = bool(payload["keep_stale"])

if not os.path.isfile(token_file):
    raise SystemExit(f"Home Assistant token file not found: {token_file}")
token = open(token_file, encoding="utf-8").read().strip()
if not token:
    raise SystemExit(f"Home Assistant token file is empty: {token_file}")

headers = {
    "Authorization": f"Bearer {token}",
    "Content-Type": "application/json",
}
mac_re = re.compile(r"\b([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})\b")

def api(method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base_url + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}

def storage_unique_ids():
    path = "/config/.storage/core.config_entries"
    if not os.path.isfile(path):
        return {}
    try:
        data = json.loads(open(path, encoding="utf-8").read())
        return {
            e["entry_id"]: (e.get("unique_id") or "").upper()
            for e in data.get("data", {}).get("entries", [])
            if e.get("domain") == "bluetooth" and e.get("entry_id")
        }
    except Exception:
        return {}

def entry_mac(entry, uid_map):
    uid = uid_map.get(entry.get("entry_id", ""), "")
    match = mac_re.search(uid) or mac_re.search(entry.get("title", "")) or mac_re.search(entry.get("reason") or "")
    return match.group(1).upper() if match else ""

entries = api("GET", "/api/config/config_entries/entry?domain=bluetooth")
uid_map = storage_unique_ids()
actions = []

matched_active = set()
entries_to_reload = []
stale_entries = []

for entry in entries:
    mac = entry_mac(entry, uid_map)
    state = entry.get("state")
    if mac and mac in active_macs:
        matched_active.add(mac)
        if state != "loaded":
            entries_to_reload.append((entry, mac))
    elif state != "loaded" and (not mac or mac not in active_macs):
        stale_entries.append((entry, mac))

missing_active = [mac for mac in active_macs if mac not in matched_active]

for entry, mac in entries_to_reload:
    eid = entry["entry_id"]
    if apply_changes:
        api("POST", f"/api/config/config_entries/entry/{eid}/reload", {})
        actions.append(f"reloaded:{eid}:{mac}")
    else:
        actions.append(f"would_reload:{eid}:{mac}")

for mac in missing_active:
    if not apply_changes:
        actions.append(f"would_configure:{mac}")
        continue
    flow = api("POST", "/api/config/config_entries/flow", {"handler": "bluetooth"})
    flow_type = flow.get("type")
    flow_id = flow.get("flow_id")
    if flow_type == "abort":
        reason = flow.get("reason")
        if reason in ("already_configured", "no_adapters"):
            actions.append(f"flow_abort:{reason}:{mac}")
            continue
        raise SystemExit(f"Bluetooth config flow aborted unexpectedly: {reason}")
    if flow_type == "form":
        step_id = flow.get("step_id")
        if step_id == "single_adapter":
            result = api("POST", f"/api/config/config_entries/flow/{flow_id}", {})
            actions.append(f"configured:{result.get('title', mac)}")
        elif step_id == "multiple_adapters":
            chosen = None
            for field in flow.get("data_schema", []):
                options = field.get("options") or []
                if isinstance(options, dict):
                    for key, label in options.items():
                        if mac in str(key).upper() or mac in str(label).upper():
                            chosen = key
                            break
                elif isinstance(options, list):
                    for opt in options:
                        if isinstance(opt, (list, tuple)) and len(opt) >= 2:
                            if mac in str(opt[0]).upper() or mac in str(opt[1]).upper():
                                chosen = opt[0]
                                break
                        elif mac in str(opt).upper():
                            chosen = opt
                            break
                if chosen is not None:
                    break
            if chosen is None:
                api("DELETE", f"/api/config/config_entries/flow/{flow_id}")
                raise SystemExit(f"Adapter {mac} not offered in Bluetooth multiple_adapters flow.")
            result = api("POST", f"/api/config/config_entries/flow/{flow_id}", {"address": chosen})
            actions.append(f"configured:{result.get('title', mac)}")
        else:
            api("DELETE", f"/api/config/config_entries/flow/{flow_id}")
            raise SystemExit(f"Unsupported Bluetooth config flow step: {step_id}")

if not keep_stale:
    for entry, mac in stale_entries:
        eid = entry["entry_id"]
        title = entry.get("title", eid)
        if apply_changes:
            api("DELETE", f"/api/config/config_entries/entry/{eid}")
            actions.append(f"deleted_stale:{eid}:{title}")
        else:
            actions.append(f"would_delete_stale:{eid}:{title}")

final_entries = api("GET", "/api/config/config_entries/entry?domain=bluetooth") if apply_changes else entries
print(json.dumps({
    "actions": actions,
    "entries": [
        {
            "entry_id": e.get("entry_id"),
            "title": e.get("title"),
            "state": e.get("state"),
            "reason": e.get("reason"),
        }
        for e in final_entries
    ],
}))
"""


PVE_BLACKLIST_BTUSB_SCRIPT = r"""
import os, subprocess, sys

apply_changes = sys.argv[1] == "apply"
path = "/etc/modprobe.d/blacklist-btusb.conf"
desired = "blacklist btusb\n"
existing = open(path, encoding="utf-8").read() if os.path.isfile(path) else ""
needs_file = "blacklist btusb" not in existing.splitlines()
loaded = os.path.isdir("/sys/module/btusb")

if not needs_file and not loaded:
    print("unchanged")
    raise SystemExit(0)

if not apply_changes:
    parts = []
    if needs_file:
        parts.append(f"write {path}")
    if loaded:
        parts.append("unload btusb")
    print("would:" + ",".join(parts))
    raise SystemExit(0)

actions = []
if needs_file:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        if existing and not existing.endswith("\n"):
            fh.write("\n")
        fh.write(desired)
    actions.append(f"wrote {path}")
if loaded:
    subprocess.run(["modprobe", "-r", "btusb"], check=True)
    actions.append("unloaded btusb")
print("changed:" + ",".join(actions))
"""


class BluetoothSetupError(Exception):
    """Raised when Bluetooth setup cannot proceed safely."""


def run_ssh(
    host: str,
    remote_cmd: list[str],
    *,
    input_text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    cmd = ["ssh", "-o", "BatchMode=yes", host, shlex.join(remote_cmd)]
    proc = subprocess.run(
        cmd,
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
    )
    if check and proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit status {proc.returncode}"
        raise BluetoothSetupError(f"SSH command on '{host}' failed: {detail}")
    return proc


def run_pve(
    host: str | None,
    remote_cmd: list[str],
    *,
    input_text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    if host is None:
        proc = subprocess.run(
            remote_cmd,
            input=input_text,
            capture_output=True,
            text=True,
            check=False,
        )
        if check and proc.returncode != 0:
            detail = proc.stderr.strip() or proc.stdout.strip() or f"exit status {proc.returncode}"
            raise BluetoothSetupError(f"Local Proxmox command failed: {detail}")
        return proc
    return run_ssh(host, remote_cmd, input_text=input_text, check=check)


def parse_qm_list(output: str) -> list[dict[str, Any]]:
    vms: list[dict[str, Any]] = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0].isdigit():
            vms.append({"vmid": int(parts[0]), "name": parts[1], "status": parts[2]})
    return vms


def parse_qm_config(output: str) -> dict[str, str]:
    config: dict[str, str] = {}
    for line in output.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            config[key.strip()] = value.strip()
    return config


def parse_usb_conflicts(grep_output: str, target_vmid: int, usb_id: str, vms_by_id: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    pattern = re.compile(r"/(\d+)\.conf:([^:]+):\s*(.+)$")
    for line in grep_output.splitlines():
        match = pattern.search(line.strip())
        if not match:
            continue
        vmid = int(match.group(1))
        if vmid == target_vmid:
            continue
        slot = match.group(2).strip()
        value = match.group(3).strip()
        if f"host={usb_id}" in value.lower():
            vm = vms_by_id.get(vmid, {"vmid": vmid, "name": str(vmid), "status": "unknown"})
            conflicts.append({"vmid": vmid, "name": vm["name"], "status": vm["status"], "slot": slot, "value": value})
    return conflicts


def resolve_target_vm(vms: list[dict[str, Any]], vmid: int | None, vm_name: str) -> dict[str, Any]:
    if vmid is not None:
        for vm in vms:
            if vm["vmid"] == vmid:
                return vm
        raise BluetoothSetupError(f"Proxmox VM {vmid} not found in 'qm list'.")
    matches = [vm for vm in vms if vm["name"] == vm_name]
    if not matches:
        available = ", ".join(f"{vm['vmid']}:{vm['name']}" for vm in vms) or "none"
        raise BluetoothSetupError(f"No Proxmox VM named '{vm_name}' found (available: {available}).")
    if len(matches) > 1:
        ids = ", ".join(str(vm["vmid"]) for vm in matches)
        raise BluetoothSetupError(f"Multiple Proxmox VMs named '{vm_name}' ({ids}); specify --vmid.")
    return matches[0]


def select_bluetooth_usb(devices: list[dict[str, Any]], requested_usb_id: str | None) -> dict[str, Any]:
    if requested_usb_id:
        usb_id = requested_usb_id.lower()
        if not USB_ID_RE.match(usb_id):
            raise BluetoothSetupError(f"Invalid --usb-id '{requested_usb_id}'; expected VID:PID like 33fa:0010.")
        for dev in devices:
            if dev.get("usb_id", "").lower() == usb_id:
                return dev
        bt_list = ", ".join(f"{d['usb_id']} ({d.get('product') or 'unknown'})" for d in devices if d.get("is_bluetooth"))
        raise BluetoothSetupError(
            f"Requested USB device {usb_id} not found on Proxmox. "
            f"Detected Bluetooth adapters: {bt_list or 'none'}."
        )

    bt_devices = [d for d in devices if d.get("is_bluetooth")]
    if not bt_devices:
        raise BluetoothSetupError("No USB Bluetooth adapter detected on Proxmox. Pass --usb-id VID:PID to override.")
    if len(bt_devices) > 1:
        summary = ", ".join(f"{d['usb_id']} ({d.get('product') or d.get('bus_port')})" for d in bt_devices)
        raise BluetoothSetupError(
            f"Multiple USB Bluetooth adapters detected on Proxmox ({summary}); pass --usb-id VID:PID to choose one."
        )
    return bt_devices[0]


def build_usb_passthrough_value(usb_id: str, *, usb3: bool = False) -> str:
    value = f"host={usb_id.lower()}"
    if usb3:
        value += ",usb3=1"
    return value


def poll_ha_adapters(ha_host: str, *, wait_seconds: float, interval: float = 2.0) -> list[dict[str, Any]]:
    deadline = time.monotonic() + max(wait_seconds, 0.0)
    while True:
        proc = run_ssh(ha_host, ["python3", "-"], input_text=HA_ADAPTERS_SCRIPT)
        adapters = json.loads(proc.stdout or "[]")
        if adapters or time.monotonic() >= deadline:
            return adapters
        time.sleep(min(interval, max(0.1, deadline - time.monotonic())))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Configure Proxmox USB Bluetooth passthrough and Home Assistant Bluetooth integration."
    )
    parser.add_argument("--pve-host", default="pve", help="Proxmox SSH host alias (default: pve)")
    parser.add_argument("--local-proxmox", action="store_true", help="Run Proxmox commands directly on the local node")
    parser.add_argument("--ha-host", default="ha", help="Home Assistant OS SSH host alias (default: ha)")
    parser.add_argument("--vmid", type=int, help="Proxmox VM ID for Home Assistant (auto-detected by --vm-name if omitted)")
    parser.add_argument("--vm-name", default="ha", help="Proxmox VM name to match when --vmid is omitted (default: ha)")
    parser.add_argument("--usb-slot", default="usb0", help="Proxmox VM USB passthrough slot (default: usb0)")
    parser.add_argument("--usb-id", help="Explicit USB VID:PID to pass through (auto-detects Bluetooth adapter if omitted)")
    parser.add_argument("--usb3", action="store_true", help="Enable usb3=1 on the Proxmox USB passthrough line")
    parser.add_argument("--ha-url", default="http://127.0.0.1:8123", help="Home Assistant API URL on the HA host")
    parser.add_argument(
        "--token-file",
        default="/config/.home-assistant/token",
        help="Path to the Home Assistant admin token file on the HA host",
    )
    parser.add_argument("--wait-seconds", type=float, default=20.0, help="Seconds to wait for hci0 after attaching USB")
    parser.add_argument("--keep-stale", action="store_true", help="Do not delete stale broken Bluetooth config entries")
    parser.add_argument("--keep-host-btusb", action="store_true", help="Do not blacklist/unload btusb on the Proxmox host")
    parser.add_argument("--skip-ha", action="store_true", help="Only configure Proxmox USB passthrough; skip HA API steps")
    parser.add_argument("--apply", action="store_true", help="Apply changes on Proxmox and Home Assistant")
    parser.add_argument("--dry-run", action="store_true", help="Inspect and print planned changes without modifying anything")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not USB_SLOT_RE.match(args.usb_slot):
        raise BluetoothSetupError(f"Invalid --usb-slot '{args.usb_slot}'; expected usb0, usb1, etc.")

    apply_changes = bool(args.apply and not args.dry_run)
    pve_host = None if args.local_proxmox else args.pve_host
    pve_label = "local Proxmox node" if pve_host is None else f"Proxmox host '{pve_host}'"
    mode = "APPLY" if apply_changes else "DRY-RUN"
    print(f"[{mode}] Checking {pve_label}...")

    qm_list_out = run_pve(pve_host, ["qm", "list"]).stdout
    vms = parse_qm_list(qm_list_out)
    vms_by_id = {vm["vmid"]: vm for vm in vms}
    target_vm = resolve_target_vm(vms, args.vmid, args.vm_name)
    vmid = target_vm["vmid"]

    usb_devices = json.loads(run_pve(pve_host, ["python3", "-"], input_text=PVE_DETECT_USB_SCRIPT).stdout or "[]")
    adapter = select_bluetooth_usb(usb_devices, args.usb_id)
    usb_id = adapter["usb_id"]
    desired_usb_value = build_usb_passthrough_value(usb_id, usb3=args.usb3)

    print(
        f"Target VM: {vmid} ({target_vm['name']}, {target_vm['status']}); "
        f"Bluetooth USB adapter: {usb_id} ({adapter.get('product') or adapter.get('bus_port')})"
    )

    grep_proc = run_pve(
        pve_host,
        ["sh", "-c", "grep -H '^usb[0-9]*:' /etc/pve/qemu-server/*.conf 2>/dev/null || true"],
    )
    conflicts = parse_usb_conflicts(grep_proc.stdout, vmid, usb_id, vms_by_id)
    for conflict in conflicts:
        if conflict["status"] == "running":
            raise BluetoothSetupError(
                f"USB device {usb_id} is currently assigned to running VM {conflict['vmid']} "
                f"({conflict['name']}, {conflict['slot']}: {conflict['value']})."
            )
        print(
            f"Warning: stopped VM {conflict['vmid']} ({conflict['name']}) also references "
            f"{usb_id} in {conflict['slot']}. Do not start it concurrently with VM {vmid}."
        )

    if not args.keep_host_btusb:
        btusb_status = run_pve(
            pve_host,
            ["python3", "-", "apply" if apply_changes else "dry-run"],
            input_text=PVE_BLACKLIST_BTUSB_SCRIPT,
        ).stdout.strip()
        if btusb_status.startswith("changed:"):
            print(f"Proxmox host btusb: {btusb_status.removeprefix('changed:')}.")
        elif btusb_status.startswith("would:"):
            print(f"Would configure Proxmox host btusb: {btusb_status.removeprefix('would:')}.")

    vm_config = parse_qm_config(run_pve(pve_host, ["qm", "config", str(vmid)]).stdout)
    current_usb_value = vm_config.get(args.usb_slot)
    pve_changed = False

    if current_usb_value == desired_usb_value:
        print(f"Proxmox VM {vmid} already has {args.usb_slot}: {desired_usb_value}.")
    elif apply_changes:
        print(f"Updating Proxmox VM {vmid}: qm set {vmid} --{args.usb_slot} {desired_usb_value}")
        run_pve(pve_host, ["qm", "set", str(vmid), f"--{args.usb_slot}", desired_usb_value])
        pve_changed = True
    else:
        print(
            f"Would update Proxmox VM {vmid} {args.usb_slot}: "
            f"{current_usb_value or '<unset>'} -> {desired_usb_value}"
        )

    if args.skip_ha:
        return 0

    if target_vm["status"] != "running":
        print(f"VM {vmid} is {target_vm['status']}; skipping Home Assistant verification and configuration.")
        return 0

    wait_budget = args.wait_seconds if pve_changed else 0.0
    adapters = poll_ha_adapters(args.ha_host, wait_seconds=wait_budget)
    if not adapters:
        if not apply_changes and current_usb_value != desired_usb_value:
            print(
                f"No Bluetooth controller currently visible on '{args.ha_host}' "
                f"(expected after applying Proxmox passthrough {desired_usb_value})."
            )
            return 0
        raise BluetoothSetupError(
            f"No Bluetooth controller detected on '{args.ha_host}' after waiting {wait_budget:.0f}s."
        )

    active_macs = [a["address"] for a in adapters]
    print(f"Active Bluetooth adapter(s) on '{args.ha_host}': {', '.join(active_macs)}")

    reconcile_input = json.dumps({
        "ha_url": args.ha_url,
        "token_file": args.token_file,
        "active_macs": active_macs,
        "apply": apply_changes,
        "keep_stale": args.keep_stale,
    })
    reconcile_proc = run_ssh(
        args.ha_host,
        ["sudo", "-n", "python3", "-c", HA_RECONCILE_SCRIPT],
        input_text=reconcile_input,
    )
    result = json.loads(reconcile_proc.stdout)
    actions = result.get("actions", [])
    entries = result.get("entries", [])

    if actions:
        for action in actions:
            print(f"Home Assistant: {action}")
    else:
        print("Home Assistant Bluetooth integration is already configured and healthy.")

    for entry in entries:
        reason = f" ({entry['reason']})" if entry.get("reason") else ""
        print(f"  Entry {entry['entry_id']}: {entry['title']} [{entry['state']}]{reason}")

    if apply_changes and not any(e.get("state") == "loaded" for e in entries):
        raise BluetoothSetupError("No Bluetooth config entry reached 'loaded' state in Home Assistant.")

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BluetoothSetupError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1)
