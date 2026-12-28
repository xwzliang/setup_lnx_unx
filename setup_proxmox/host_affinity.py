"""Keep the lab Proxmox host off VM 101's CCD. Run as a systemd oneshot."""

import errno
import os
from pathlib import Path
import subprocess
import sys

CCD = "8-15,104-111"
HOST = "0-7,16-103,112-191"
CPU = Path("/sys/devices/system/cpu")
CGROUP = Path("/sys/fs/cgroup")
PF_KTHREAD = 0x00200000


def cpus(text):
    result = set()
    for part in text.strip().split(","):
        if part:
            ends = part.split("-")
            result.update(range(int(ends[0]), int(ends[-1]) + 1))
    return result


def hex_mask(selected):
    mask = sum(1 << cpu for cpu in selected)
    return ",".join(f"{(mask >> shift) & 0xffffffff:08x}" for shift in range(160, -1, -32))


def check_host():
    if (CPU / "online").read_text().strip() != "0-191" or any(
        (CPU / f"cpu{cpu}/cache/index3/shared_cpu_list").read_text().strip() != CCD
        for cpu in cpus(CCD)
    ):
        sys.exit("Expected 192 online CPUs with one L3 shared by " + CCD)
    if not (CGROUP / "cgroup.controllers").exists() or not Path("/etc/pve").is_dir():
        sys.exit("Expected Proxmox with cgroup v2.")
    if subprocess.run(["systemctl", "is-active", "--quiet", "irqbalance.service"]).returncode == 0:
        sys.exit("Active irqbalance would override IRQ routing.")


def steer_irqs():
    host = cpus(HOST)
    Path("/proc/irq/default_smp_affinity").write_text(hex_mask(host) + "\n")
    for path in Path("/proc/irq").glob("[0-9]*/smp_affinity_list"):
        try:
            allowed = cpus(path.read_text())
            if not allowed or allowed <= host:
                continue
            # Spread queues bound solely to the reserved CCD onto other cores.
            remaining = allowed & host
            if not remaining:
                remaining = {min(allowed) + 56}
            value = HOST if remaining == host else ",".join(map(str, sorted(remaining)))
            path.write_text(value + "\n")
        except OSError as exc:
            # Managed or fixed IRQs reject writes. Report their effective targets below.
            if exc.errno not in (errno.EIO, errno.EINVAL, errno.EPERM, errno.EACCES, errno.ENOENT):
                raise
    for path in Path("/proc/irq").glob("[0-9]*/effective_affinity_list"):
        try:
            effective = cpus(path.read_text())
        except FileNotFoundError:
            continue
        if effective - host:
            print(f"IRQ {path.parent.name} still targets {sorted(effective - host)}", flush=True)


def steer_kernel_threads():
    host = cpus(HOST)
    # Only unrestricted kernel threads in the root cgroup. Per-CPU threads
    # stay bound to their CPUs. The global workqueue mask handles kworkers.
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            pid = int(proc.name)
            if os.sched_getaffinity(pid) != set(range(192)):
                continue
            if (proc / "cgroup").read_text().strip() != "0::/":
                continue
            flags = int((proc / "stat").read_text().rsplit(")", 1)[1].split()[6])
            if flags & PF_KTHREAD and not (proc / "comm").read_text().startswith("kworker/"):
                os.sched_setaffinity(pid, host)
        except (FileNotFoundError, ProcessLookupError):
            continue
        except OSError as exc:
            if exc.errno != errno.EINVAL:
                raise
            print(f"Kernel thread {pid} rejected affinity", flush=True)


def apply():
    check_host()
    for unit in ("system.slice", "user.slice", "init.scope"):
        subprocess.run(["systemctl", "set-property", "--runtime", unit, "AllowedCPUs=" + HOST], check=True)
        if cpus((CGROUP / unit / "cpuset.cpus.effective").read_text()) != cpus(HOST):
            sys.exit(f"Unexpected effective CPU set for {unit}")
    Path("/sys/devices/virtual/workqueue/cpumask").write_text(hex_mask(cpus(HOST)) + "\n")
    Path("/proc/sys/kernel/watchdog_cpumask").write_text(HOST + "\n")
    steer_irqs()
    steer_kernel_threads()


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        check_host()
    elif sys.argv[1:]:
        sys.exit("Expected --check or no arguments")
    else:
        apply()
