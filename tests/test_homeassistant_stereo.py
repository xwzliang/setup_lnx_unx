"""Exercise the stereo recipe with no live Macs or Home Assistant required."""
import argparse
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch, call

from packages.homeassistant.stereo import configure, mac, switch


class StereoTests(unittest.TestCase):
    def test_only_address_data_reaches_forced_command(self):
        self.assertEqual(configure.address("aa:00:bb:11:cc:22"), "AA:00:BB:11:CC:22")
        for value in ("", "Audio", 'aa:00:bb:11:cc:22";exit'):
            with self.assertRaises(argparse.ArgumentTypeError):
                configure.address(value)
        with patch.object(mac, "bluetooth") as bluetooth, self.assertRaises(ValueError):
            mac.control("ignored", "connect; whoami")
        bluetooth.assert_not_called()

    def test_only_change_output_when_connected(self):
        with patch.object(mac, "bluetooth") as bluetooth, patch.object(mac, "select_audio") as select:
            bluetooth.return_value = {"paired": True, "connected": True}
            self.assertEqual(mac.control("addr", "connect"), "connected")
            bluetooth.assert_called_once_with("addr", "status")
            select.assert_called_once_with("addr")
            bluetooth.return_value = {"paired": False, "connected": False}
            with self.assertRaisesRegex(RuntimeError, "pairing"):
                mac.control("addr", "connect")
            select.assert_called_once()

    def test_handoff_both_directions(self):
        for target, source in switch.OTHER.items():
            with patch.object(switch, "command", return_value="connected") as cmd:
                switch.switch(target)
                self.assertEqual(cmd.call_args_list, [call(target, "status"), call(source, "status"),
                                                      call(source, "disconnect"), call(target, "connect")])

    def test_unavailable_target_does_not_disconnect_source(self):
        with patch.object(switch, "command", side_effect=RuntimeError("offline")) as cmd:
            with self.assertRaisesRegex(RuntimeError, "offline"):
                switch.switch("macminim4")
            cmd.assert_called_once_with("macminim4", "status")

    def test_target_failure_restores_previous_connection(self):
        replies = ["disconnected", "connected", "disconnected", RuntimeError("timeout"), "connected"]
        with patch.object(switch, "command", side_effect=replies) as cmd:
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                switch.switch("macminim2")
            self.assertEqual(cmd.call_args_list[-1], call("macminim4", "connect"))

    def test_dashboard_actions_match_package(self):
        folder = Path(configure.__file__).parent
        config = json.loads((folder / "dashboard.json").read_text())
        buttons = config["views"][0]["cards"][0]["cards"][1]["cards"]
        self.assertEqual(len(buttons), 2)
        for button, host in zip(buttons, switch.OTHER):
            name = "stereo_to_" + host
            self.assertEqual(button["tap_action"]["perform_action"], "script." + name)
            self.assertIn(f"  {name}:\n", (folder / "stereo.yaml").read_text())

    def test_toggle_between_win_and_macminim2(self):
        # When win is connected, toggle switches to macminim2.
        replies = ["connected", "disconnected", "disconnected", "connected"]
        with patch.object(switch, "command", side_effect=replies) as cmd:
            switch.toggle("win", "macminim2")
            self.assertEqual(cmd.call_args_list, [call("win", "status"), call("macminim2", "status"),
                                                  call("win", "disconnect"), call("macminim2", "connect")])
        # When win is disconnected, toggle switches to win without checking win twice.
        replies = ["disconnected", "connected", "disconnected", "connected"]
        with patch.object(switch, "command", side_effect=replies) as cmd:
            switch.toggle("win", "macminim2")
            self.assertEqual(cmd.call_args_list, [call("win", "status"), call("macminim2", "status"),
                                                  call("macminim2", "disconnect"), call("win", "connect")])

    def test_toggle_restores_source_on_connect_failure(self):
        replies = ["connected", "disconnected", "disconnected", RuntimeError("timeout"), "connected"]
        with patch.object(switch, "command", side_effect=replies) as cmd:
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                switch.toggle("win", "macminim2")
            self.assertEqual(cmd.call_args_list[-1], call("win", "connect"))

    def test_virtual_event_automation_matches_script(self):
        folder = Path(configure.__file__).parent
        text = (folder / "stereo_win.yaml").read_text()
        self.assertIn("event.xiaomi_cn_1180424385_hub1_virtual_event_e_4_1", text)
        self.assertIn("- switch_speaker", text)
        self.assertIn("attribute: 事件名称", text)
        self.assertIn("action: script.stereo_toggle_m2_win", text)
        self.assertIn("notify.xiaomi_cn_795725149_lx06_play_text_a_5_1", text)
        self.assertIn("result.returncode == 2", text)

    def test_ssh_unreachable_and_timeout_raise_offline_error(self):
        failed = subprocess.CompletedProcess(["ssh"], 255, "", "ssh: connect to host win.local: No route to host")
        with patch.object(switch.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(switch.OfflineError, "win is offline"):
                switch.command("win", "status")
        with patch.object(switch.subprocess, "run", side_effect=subprocess.TimeoutExpired(["ssh"], 26)):
            with self.assertRaisesRegex(switch.OfflineError, "macminim2 is offline"):
                switch.command("macminim2", "status")

    def test_ensure_skips_when_connected_and_ignores_offline_peers(self):
        with patch.object(switch, "command", return_value="connected") as cmd:
            switch.ensure("macminim2")
            cmd.assert_called_once_with("macminim2", "status")

        with patch.object(switch, "configured_hosts", return_value=["macminim2", "macminim4", "win"]), \
                patch.object(switch.Path, "exists", return_value=True), \
                patch.object(switch, "command", side_effect=[
                    "disconnected",
                    switch.OfflineError("macminim4 is offline"),
                    "connected",
                    "disconnected",
                    "connected",
                ]) as cmd:
            switch.ensure("macminim2")
            self.assertEqual(cmd.call_args_list, [
                call("macminim2", "status"),
                call("macminim4", "status"),
                call("win", "status"),
                call("win", "disconnect"),
                call("macminim2", "connect"),
            ])
