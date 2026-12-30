"""Exercise the media-launch recipe without touching live hosts or Home Assistant."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import call, patch

from packages.homeassistant.media import configure, mac, media_launch


class MediaLaunchTests(unittest.TestCase):
    def test_load_media_config_validates_fields_and_events(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg_path = Path(directory) / "media.json"
            cfg_path.write_text(json.dumps({
                "series": {"name": "神烦", "event": "play_series"},
                "game": {"name": "gtave", "event": "start_game"},
            }), encoding="utf-8")
            cfg = configure.load_media_config(cfg_path)
            self.assertEqual(cfg["series"]["name"], "神烦")
            self.assertEqual(cfg["game"]["name"], "gtave")

            # Duplicate event names rejected.
            cfg_path.write_text(json.dumps({
                "series": {"name": "神烦", "event": "same"},
                "game": {"name": "gtave", "event": "same"},
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "different"):
                configure.load_media_config(cfg_path)

            # Unsafe game alias rejected.
            cfg_path.write_text(json.dumps({
                "series": {"name": "神烦", "event": "play_series"},
                "game": {"name": "gtave; calc", "event": "start_game"},
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "game.name"):
                configure.load_media_config(cfg_path)

    def test_render_media_yaml_matches_virtual_events_and_offline_tts(self):
        import yaml

        cfg = {
            "series": {"name": "神烦", "event": "play_series"},
            "game": {"name": "gtave", "event": "start_game"},
        }
        text = configure.render_media_yaml(cfg)
        parsed = yaml.safe_load(text)
        self.assertEqual(set(parsed["shell_command"]), {"media_play_series", "media_start_game"})
        self.assertEqual(set(parsed["script"]), {"media_play_series", "media_start_game"})
        self.assertEqual([a["id"] for a in parsed["automation"]], ["media_play_series", "media_start_game"])
        self.assertIn("event.xiaomi_cn_1180424385_hub1_virtual_event_e_4_1", text)
        self.assertIn('- "play_series"', text)
        self.assertIn('- "start_game"', text)
        self.assertIn("attribute: 事件名称", text)
        self.assertIn("action: script.media_play_series", text)
        self.assertIn("action: script.media_start_game", text)
        self.assertIn("shell_command.stereo_ensure_macminim2", text)
        self.assertIn("shell_command.stereo_ensure_win", text)
        self.assertIn("notify.xiaomi_cn_795725149_lx06_play_text_a_5_1", text)

    def test_mac_helper_validates_command_and_decodes_utf8(self):
        self.assertEqual(mac.run_command("ping"), "ok")
        for bad in ("", "rm -rf /", "play bad\nname"):
            with self.assertRaises(ValueError):
                mac.run_command(bad)
        ok = subprocess.CompletedProcess(["plezy"], 0, "Playing: 神烦警探", "")
        with patch.object(mac, "PLEZY", Path("/fake/plezy")), patch.object(
                Path, "exists", return_value=True), patch.object(
                mac.subprocess, "run", return_value=ok) as run:
            self.assertEqual(mac.run_command("play 神烦"), "Playing: 神烦警探")
            self.assertEqual(run.call_args.args[0], ["/fake/plezy", "play", "神烦"])

    def test_media_launch_checks_online_before_running(self):
        cfg = {
            "series": {"name": "神烦", "event": "play_series", "host": "macminim2"},
            "game": {"name": "gtave", "event": "start_game", "host": "win"},
        }
        with patch.object(media_launch, "load_config", return_value=cfg), patch.object(
                media_launch, "ssh_run", side_effect=["ok", "Playing"]) as run:
            self.assertEqual(media_launch.launch("series"), "Playing")
            self.assertEqual(run.call_args_list, [
                call("macminim2", "ping", timeout=10),
                call("macminim2", "play 神烦", timeout=50),
            ])
        with patch.object(media_launch, "load_config", return_value=cfg), patch.object(
                media_launch, "ssh_run", side_effect=["ok", "started gtave"]) as run:
            self.assertEqual(media_launch.launch("game"), "started gtave")
            self.assertEqual(run.call_args_list, [
                call("win", "ping", timeout=10),
                call("win", "start gtave", timeout=50),
            ])

    def test_media_launch_offline_raises_offline_error(self):
        failed = subprocess.CompletedProcess(["ssh"], 255, "", "No route to host")
        with patch.object(media_launch.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(media_launch.OfflineError, "win is offline"):
                media_launch.ssh_run("win", "ping", timeout=10)
