"""Unit tests for proxmox-bmc-fancontrol daemon logic."""
import importlib.util
import io
from pathlib import Path
import unittest


SCRIPT_PATH = (
    Path(__file__).resolve().parents[1]
    / "packages"
    / "proxmox-bmc-fancontrol"
    / "scripts"
    / "pve-bmc-fancontrol.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location("pve_bmc_fancontrol", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeProc:
    def __init__(self, lines):
        self.stdin = io.StringIO()
        self.stdout = io.StringIO("\n".join(lines) + "\n")

    def poll(self):
        return None

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 0


class ProxmoxBmcFancontrolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def test_eval_curve_clamps_and_interpolates(self):
        curve = [(72.0, 35.0), (82.0, 60.0), (90.0, 100.0)]
        self.assertEqual(self.mod.eval_curve(40.0, curve), 35.0)
        self.assertEqual(self.mod.eval_curve(72.0, curve), 35.0)
        self.assertAlmostEqual(self.mod.eval_curve(77.0, curve), 47.5)
        self.assertEqual(self.mod.eval_curve(82.0, curve), 60.0)
        self.assertAlmostEqual(self.mod.eval_curve(86.0, curve), 80.0)
        self.assertEqual(self.mod.eval_curve(95.0, curve), 100.0)

    def test_cmd_manual_enforces_safety_floor_and_ceiling(self):
        self.assertEqual(
            self.mod.cmd_manual(0),
            ["raw", "0x2e", "0x10", "0x0a", "0x3c", "0", "64", "1", "77", "0xff"],
        )
        self.assertEqual(
            self.mod.cmd_manual(89),
            ["raw", "0x2e", "0x10", "0x0a", "0x3c", "0", "64", "1", "89", "0xff"],
        )
        self.assertEqual(
            self.mod.cmd_manual(300),
            ["raw", "0x2e", "0x10", "0x0a", "0x3c", "0", "64", "1", "255", "0xff"],
        )

    def test_run_raw_ignores_non_hex_async_noise(self):
        client = self.mod.IpmiClient()
        client.proc = FakeProc([
            "ipmitool> raw 0x04 0x2d 0x01",
            "Received a response with unexpected ID 3 vs. 4",
            "28 c0 00",
        ])
        self.assertEqual(client.run_raw(["raw", "0x04", "0x2d", "0x01"]), [0x28, 0xC0, 0x00])

    def test_run_raw_raises_on_ipmi_error(self):
        client = self.mod.IpmiClient()
        client.proc = FakeProc([
            "Unable to send RAW command (channel=0x0 netfn=0x2e lun=0x0 cmd=0x10 rsp=0xc1): Invalid command",
        ])
        with self.assertRaises(RuntimeError):
            client.run_raw(["raw", "0x2e", "0x10"])


if __name__ == "__main__":
    unittest.main()
