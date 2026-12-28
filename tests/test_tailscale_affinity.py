import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from setup_tailscale import install


class GatewayAffinityTests(unittest.TestCase):
    def test_affinity_is_optional_when_creating_a_gateway(self):
        for options in ([], ["--affinity", "56-63"]):
            with self.subTest(options=options), patch.object(
                    sys, "argv", ["install", "--public-key", __file__, *options]), patch.object(
                    install, "ssh", side_effect=[SimpleNamespace(stdout=""), SimpleNamespace(stdout="106"),
                                                 None, StopIteration]) as ssh:
                with self.assertRaises(StopIteration):
                    install.main()
                self.assertEqual(ssh.call_args_list[2].args, (
                    "pve", "sh", "-c", install.CREATE, "create", "106", "vmbr0", "local-lvm", *options))

    def test_different_affinity_does_not_start_or_modify_existing_gateway(self):
        inventory = SimpleNamespace(stdout="106 tailscale-gateway stopped")
        config = SimpleNamespace(stdout="ciuser: gateway\nide2: local:cloudinit\naffinity: 0-7")
        with patch.object(sys, "argv", ["install", "--affinity", "56-63"]), patch.object(
                install, "ssh", side_effect=[inventory, config]) as ssh, patch.object(sys, "stderr"):
            with self.assertRaises(SystemExit):
                install.main()
        self.assertEqual(ssh.call_count, 2)
