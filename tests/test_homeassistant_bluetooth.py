"""Unit tests for Home Assistant Bluetooth setup automation."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "setup_homeassistant"))

import configure_bluetooth as bt  # noqa: E402
from test_setup import invoke  # noqa: E402


QM_LIST_SAMPLE = """\
      VMID NAME                 STATUS     MEM(MB)    BOOTDISK(GB) PID
       101 windows              stopped    204800           340.00 0
       105 ha                   running    4096              32.00 3625421
"""

USB_DEVICES_SAMPLE = [
    {"bus_port": "1-1.3", "usb_id": "0bda:8153", "product": "USB LAN", "is_bluetooth": False, "drivers": ["r8152"]},
    {"bus_port": "1-2", "usb_id": "33fa:0010", "product": "USB2.0-BT", "is_bluetooth": True, "drivers": ["btusb"]},
]


def _completed(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["ssh"], returncode=returncode, stdout=stdout, stderr=stderr)


class BluetoothHelperTests(unittest.TestCase):
    def test_parse_qm_list_and_resolve_vm(self):
        vms = bt.parse_qm_list(QM_LIST_SAMPLE)
        self.assertEqual(len(vms), 2)
        self.assertEqual(bt.resolve_target_vm(vms, None, "ha")["vmid"], 105)
        self.assertEqual(bt.resolve_target_vm(vms, 101, "ha")["name"], "windows")
        with self.assertRaises(bt.BluetoothSetupError):
            bt.resolve_target_vm(vms, 999, "ha")
        with self.assertRaises(bt.BluetoothSetupError):
            bt.resolve_target_vm(vms, None, "missing")

    def test_select_bluetooth_usb_auto_and_explicit(self):
        selected = bt.select_bluetooth_usb(USB_DEVICES_SAMPLE, None)
        self.assertEqual(selected["usb_id"], "33fa:0010")
        self.assertEqual(bt.select_bluetooth_usb(USB_DEVICES_SAMPLE, "33FA:0010")["usb_id"], "33fa:0010")

        with self.assertRaises(bt.BluetoothSetupError):
            bt.select_bluetooth_usb([], None)
        with self.assertRaises(bt.BluetoothSetupError):
            bt.select_bluetooth_usb([*USB_DEVICES_SAMPLE, {"bus_port": "1-3", "usb_id": "10d7:b012", "is_bluetooth": True}], None)
        with self.assertRaises(bt.BluetoothSetupError):
            bt.select_bluetooth_usb(USB_DEVICES_SAMPLE, "not-a-usb-id")
        with self.assertRaises(bt.BluetoothSetupError):
            bt.select_bluetooth_usb(USB_DEVICES_SAMPLE, "10d7:b012")

    def test_parse_usb_conflicts(self):
        vms = {vm["vmid"]: vm for vm in bt.parse_qm_list(QM_LIST_SAMPLE)}
        grep_out = (
            "/etc/pve/qemu-server/101.conf:usb2: host=33fa:0010,usb3=1\n"
            "/etc/pve/qemu-server/105.conf:usb0: host=33fa:0010\n"
        )
        conflicts = bt.parse_usb_conflicts(grep_out, 105, "33fa:0010", vms)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["vmid"], 101)
        self.assertEqual(conflicts[0]["status"], "stopped")


class BluetoothWorkflowTests(unittest.TestCase):
    def test_dry_run_plans_passthrough_without_mutating(self):
        calls = []

        def fake_ssh(host, remote_cmd, *, input_text=None, check=True):
            calls.append((host, remote_cmd))
            if remote_cmd == ["qm", "list"]:
                return _completed(QM_LIST_SAMPLE)
            if host == "pve" and remote_cmd == ["python3", "-"]:
                return _completed(json.dumps(USB_DEVICES_SAMPLE))
            if host == "pve" and remote_cmd == ["python3", "-", "dry-run"]:
                return _completed("would:write /etc/modprobe.d/blacklist-btusb.conf,unload btusb\n")
            if remote_cmd[0] == "sh":
                return _completed("/etc/pve/qemu-server/101.conf:usb2: host=33fa:0010,usb3=1\n")
            if remote_cmd == ["qm", "config", "105"]:
                return _completed("name: ha\nusb0: host=10d7:b012\n")
            if host == "ha" and remote_cmd == ["python3", "-"]:
                return _completed("[]")
            raise AssertionError(f"Unexpected SSH call: {host} {remote_cmd}")

        buf = io.StringIO()
        with patch.object(bt, "run_ssh", side_effect=fake_ssh), contextlib.redirect_stdout(buf):
            code = bt.main(["--dry-run"])
        self.assertEqual(code, 0)
        out = buf.getvalue()
        self.assertIn("Would configure Proxmox host btusb: write /etc/modprobe.d/", out)
        self.assertIn("Would update Proxmox VM 105 usb0: host=10d7:b012 -> host=33fa:0010", out)
        self.assertIn("Warning: stopped VM 101 (windows) also references 33fa:0010", out)
        self.assertFalse(any(cmd[:2] == ["qm", "set"] for _, cmd in calls))

    def test_apply_updates_proxmox_and_reconciles_home_assistant(self):
        calls = []

        def fake_ssh(host, remote_cmd, *, input_text=None, check=True):
            calls.append((host, remote_cmd, input_text))
            if remote_cmd == ["qm", "list"]:
                return _completed(QM_LIST_SAMPLE)
            if host == "pve" and remote_cmd == ["python3", "-"]:
                return _completed(json.dumps(USB_DEVICES_SAMPLE))
            if host == "pve" and remote_cmd == ["python3", "-", "apply"]:
                return _completed("changed:wrote /etc/modprobe.d/blacklist-btusb.conf,unloaded btusb\n")
            if remote_cmd[0] == "sh":
                return _completed("")
            if remote_cmd == ["qm", "config", "105"]:
                return _completed("name: ha\nusb0: host=10d7:b012\n")
            if remote_cmd == ["qm", "set", "105", "--usb0", "host=33fa:0010"]:
                return _completed("update VM 105: -usb0 host=33fa:0010\n")
            if host == "ha" and remote_cmd == ["python3", "-"]:
                return _completed(json.dumps([{"address": "04:7F:0E:00:27:91", "name": "homeassistant"}]))
            if host == "ha" and remote_cmd[:3] == ["sudo", "-n", "python3"]:
                payload = json.loads(input_text)
                self.assertTrue(payload["apply"])
                self.assertEqual(payload["active_macs"], ["04:7F:0E:00:27:91"])
                return _completed(json.dumps({
                    "actions": [
                        "configured:Barrot Technology Co.,LTD USB2.0-BT (04:7F:0E:00:27:91)",
                        "deleted_stale:01K2GSX4TW95PA3MWPSSE13YDE:Actions general adapter (F4:4E:FC:D2:02:B4)",
                    ],
                    "entries": [{
                        "entry_id": "01MA4WXTYW0PYK992F4PN1ZRX2",
                        "title": "Barrot Technology Co.,LTD USB2.0-BT (04:7F:0E:00:27:91)",
                        "state": "loaded",
                        "reason": None,
                    }],
                }))
            raise AssertionError(f"Unexpected SSH call: {host} {remote_cmd}")

        buf = io.StringIO()
        with patch.object(bt, "run_ssh", side_effect=fake_ssh), contextlib.redirect_stdout(buf):
            code = bt.main(["--apply"])
        self.assertEqual(code, 0)
        out = buf.getvalue()
        self.assertIn("Proxmox host btusb: wrote /etc/modprobe.d/", out)
        self.assertIn("Updating Proxmox VM 105: qm set 105 --usb0 host=33fa:0010", out)
        self.assertIn("configured:Barrot Technology Co.,LTD USB2.0-BT", out)
        self.assertIn("deleted_stale:01K2GSX4TW95PA3MWPSSE13YDE", out)

    def test_running_vm_conflict_aborts_before_mutation(self):
        running_vms = QM_LIST_SAMPLE.replace("stopped", "running")

        def fake_ssh(host, remote_cmd, *, input_text=None, check=True):
            if remote_cmd == ["qm", "list"]:
                return _completed(running_vms)
            if host == "pve" and remote_cmd == ["python3", "-"]:
                return _completed(json.dumps(USB_DEVICES_SAMPLE))
            if remote_cmd[0] == "sh":
                return _completed("/etc/pve/qemu-server/101.conf:usb2: host=33fa:0010,usb3=1\n")
            raise AssertionError(f"Unexpected SSH call: {host} {remote_cmd}")

        with patch.object(bt, "run_ssh", side_effect=fake_ssh):
            with self.assertRaises(bt.BluetoothSetupError) as ctx:
                bt.main(["--apply"])
        self.assertIn("running VM 101", str(ctx.exception))

    def test_local_proxmox_skip_ha_runs_without_ssh(self):
        calls = []

        def fake_run(cmd, *, input=None, capture_output=False, text=False, check=False):
            calls.append(cmd)
            if cmd == ["qm", "list"]:
                return _completed(QM_LIST_SAMPLE)
            if cmd == ["python3", "-"]:
                return _completed(json.dumps(USB_DEVICES_SAMPLE))
            if cmd == ["python3", "-", "apply"]:
                return _completed("unchanged\n")
            if cmd[0] == "sh":
                return _completed("")
            if cmd == ["qm", "config", "105"]:
                return _completed("name: ha\n")
            if cmd == ["qm", "set", "105", "--usb0", "host=33fa:0010"]:
                return _completed("")
            raise AssertionError(f"Unexpected local command: {cmd}")

        buf = io.StringIO()
        with patch.object(bt.subprocess, "run", side_effect=fake_run), contextlib.redirect_stdout(buf):
            code = bt.main(["--local-proxmox", "--skip-ha", "--apply", "--vmid", "105"])
        self.assertEqual(code, 0)
        self.assertIn(["qm", "set", "105", "--usb0", "host=33fa:0010"], calls)
        self.assertFalse(any(cmd[0] == "ssh" for cmd in calls))

    def test_setup_cli_previews_configure_bluetooth_recipe(self):
        with patch("subprocess.run", side_effect=AssertionError("preview executed a process")):
            code, output, error = invoke("configure", "homeassistant", "--recipe", "configure-bluetooth", "--os", "macos")
        self.assertEqual(code, 0, error)
        self.assertIn("configure_bluetooth.py --apply", output)
        self.assertIn("Nothing executed", output)


if __name__ == "__main__":
    unittest.main()
