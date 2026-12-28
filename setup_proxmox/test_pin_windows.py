"""Check the lab VM thread policy without touching real processes."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pin_windows as pin


class PinWindowsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.proc = Path(temp.name)
        (self.proc / "cgroup").write_text("0::/qemu.slice/101.scope\n")
        (self.proc / "comm").write_text("kvm\n")
        (self.proc / "cmdline").write_bytes(b"/usr/bin/kvm\0-id\x00101\0-name\0windows,debug-threads=on\0")
        for index in range(8):
            self.thread(100 + index, f"CPU {index}/KVM")
        self.thread(90, "kvm")
        self.thread(91, "vhost-90")
        self.masks = {}
        get = patch.object(pin.os, "sched_getaffinity", create=True,
                           side_effect=lambda tid: self.masks.get(tid, set(range(8, 16))))
        put = patch.object(pin.os, "sched_setaffinity", create=True, side_effect=self.masks.__setitem__)
        get.start()
        self.put = put.start()
        self.addCleanup(get.stop)
        self.addCleanup(put.stop)

    def thread(self, tid, name):
        task = self.proc / "task" / str(tid)
        task.mkdir(parents=True)
        (task / "comm").write_text(name + "\n")

    def test_individual_vcpus_and_late_workers(self):
        self.assertTrue(pin.pin_threads(self.proc))
        for n in range(8):
            self.assertEqual(self.masks[100 + n], {8 + n})
        for tid in (90, 91):
            self.assertEqual(self.masks[tid], set(range(80, 88)))
        self.put.reset_mock()
        self.thread(201, "iou-wrk-90")
        self.assertTrue(pin.pin_threads(self.proc))
        self.put.assert_called_once_with(201, set(range(80, 88)))

    def test_reject_incomplete_or_extra_vcpus(self):
        last = self.proc / "task/107/comm"
        last.write_text("kvm")
        self.assertFalse(pin.pin_threads(self.proc))
        last.write_text("CPU 7/KVM")
        self.thread(108, "CPU 8/KVM")
        self.assertFalse(pin.pin_threads(self.proc))
        self.put.assert_not_called()

    def test_reject_reused_pid_or_different_guest(self):
        for file, value in (("cgroup", "0::/qemu.slice/102.scope"), ("comm", "other"),
                            ("cmdline", "/usr/bin/kvm\0-id\x00101\0-name\0other\0")):
            path = self.proc / file
            original = path.read_bytes()
            path.write_text(value)
            self.assertFalse(pin.pin_threads(self.proc))
            path.write_bytes(original)
        self.put.assert_not_called()

    def test_ephemeral_worker_exit_is_harmless(self):
        def change(tid, mask):
            if tid == 91:
                raise ProcessLookupError
            self.masks[tid] = mask

        self.put.side_effect = change
        self.assertTrue(pin.pin_threads(self.proc))
        self.assertEqual(self.masks[107], {15})
