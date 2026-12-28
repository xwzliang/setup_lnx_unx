"""Pin the lab Windows VM's KVM threads and keep its helpers off the guest CCD."""

import os
from pathlib import Path
import re
import sys
import time

PIDFILE = Path("/run/qemu-server/101.pid")
CPU = Path("/sys/devices/system/cpu")
HELPERS = set(range(80, 88))
VCPUS = {f"CPU {i}/KVM": 8 + i for i in range(8)}


def check_topology():
    for start in (8, 80):
        group = f"{start}-{start + 7},{start + 96}-{start + 103}"
        for cpu in range(start, start + 8):
            base = CPU / f"cpu{cpu}"
            if ((base / "cache/index3/shared_cpu_list").read_text().strip() != group or
                    (base / "topology/thread_siblings_list").read_text().strip() != f"{cpu},{cpu + 96}" or
                    (base / "online").read_text().strip() != "1"):
                sys.exit(f"Unexpected CPU topology or offline CPU {cpu}")


def windows_process(proc):
    if (proc / "cgroup").read_text().strip() != "0::/qemu.slice/101.scope":
        return False
    args = (proc / "cmdline").read_bytes().split(b"\0")
    return (args[1:4] == [b"-id", b"101", b"-name"] and
            args[4].split(b",")[0] == b"windows" and
            (proc / "comm").read_text().strip() == "kvm")


def pin_threads(proc):
    if not windows_process(proc):
        return False
    tasks = {}
    for task in (proc / "task").iterdir():
        try:
            tasks[task] = (task / "comm").read_text().strip()
        except FileNotFoundError:
            continue
    # QEMU can publish its PID before the vCPU threads finish starting.
    names = sorted(n for n in tasks.values() if re.fullmatch(r"CPU \d+/KVM", n))
    if names != sorted(VCPUS):
        return False
    for task, name in tasks.items():
        target = {VCPUS[name]} if name in VCPUS else HELPERS
        tid = int(task.name)
        try:
            if os.sched_getaffinity(tid) != target and (task / "comm").read_text().strip() == name:
                os.sched_setaffinity(tid, target)
                if os.sched_getaffinity(tid) != target:
                    raise RuntimeError(f"Affinity for thread {tid} does not match {target}")
        except (FileNotFoundError, ProcessLookupError):
            if name in VCPUS:
                return False
    return True


def watch():
    check_topology()
    pinned = None
    while PIDFILE.exists():
        try:
            pid = PIDFILE.read_text().strip()
            if pid.isdecimal() and pin_threads(Path("/proc") / pid):
                if pinned != pid:
                    print(f"VM 101 PID {pid}: vCPUs 0-7 on 8-15, helpers on 80-87", flush=True)
                    pinned = pid
            else:
                pinned = None
        except (FileNotFoundError, ProcessLookupError):
            pinned = None
        time.sleep(1 if pinned else 0.2)


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        check_topology()
    elif sys.argv[1:]:
        sys.exit("Expected --check or no arguments")
    else:
        watch()
