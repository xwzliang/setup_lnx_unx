"""Exercise CPU and IRQ selection with a fake sysfs and procfs."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import host_affinity as affinity


class HostAffinityTests(unittest.TestCase):
    def test_host_mask_excludes_the_entire_ccd(self):
        host = affinity.cpus(affinity.HOST)
        self.assertEqual(host, set(range(192)) - set(range(8, 16)) - set(range(104, 112)))
        self.assertEqual(affinity.hex_mask(host), "ffffffff,ffffffff,ffff00ff,ffffffff,ffffffff,ffff00ff")

    def test_mismatched_cache_topology_stops_before_changes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "online").write_text("0-191")
            for cpu in affinity.cpus(affinity.CCD):
                cache = root / f"cpu{cpu}/cache/index3/shared_cpu_list"
                cache.parent.mkdir(parents=True)
                cache.write_text("0-15" if cpu == 104 else affinity.CCD)
            with patch.object(affinity, "CPU", root), patch.object(affinity.subprocess, "run") as run:
                with self.assertRaisesRegex(SystemExit, "one L3"):
                    affinity.apply()
                run.assert_not_called()

    def test_irq_masks_preserve_unrelated_queues_and_report_remaining_targets(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            irq = root / "proc/irq"
            for number, mask in enumerate(["8", "104", "7-9,103-105", "32-39", "0-191"]):
                queue = irq / str(number)
                queue.mkdir(parents=True)
                (queue / "smp_affinity_list").write_text(mask)
            (irq / "2/effective_affinity_list").write_text("105")
            output = StringIO()
            with patch.object(affinity, "Path", side_effect=lambda name: root / name.lstrip("/")), redirect_stdout(output):
                affinity.steer_irqs()
            self.assertEqual([(irq / str(n) / "smp_affinity_list").read_text().strip() for n in range(5)],
                             ["64", "160", "7,103", "32-39", affinity.HOST])
            self.assertIn("IRQ 2 still targets [105]", output.getvalue())

    def test_only_host_units_are_constrained(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            units = ["system.slice", "user.slice", "init.scope"]
            for unit in units:
                (root / unit).mkdir()
                (root / unit / "cpuset.cpus.effective").write_text(affinity.HOST)
            with patch.object(affinity, "CGROUP", root), patch.object(affinity, "check_host"), \
                    patch.object(affinity.subprocess, "run") as run, patch.object(affinity, "Path"), \
                    patch.object(affinity, "steer_irqs"), patch.object(affinity, "steer_kernel_threads"):
                affinity.apply()
            self.assertEqual([call.args[0][3] for call in run.call_args_list], units)
