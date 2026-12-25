#!/usr/bin/env python3
"""Fail-safe host-driven PWM fan controller for Gigabyte MZ73-LM0 (AST2600 BMC).

Bypasses the AST2600 MegaRAC auto-fan daemon's phantom 100% failsafe spikes
using Gigabyte's native IPMI OEM command (raw 0x2e 0x10 0x0a 0x3c 0 64 ...),
while maintaining smoothed thermal curves across CPU (k10temp + CPU0_TEMP),
DIMMs, M.2, 10GbE LAN, and VRMs.

Always reverts to BMC Auto Mode on exit or repeated sensor read failures.
"""

import collections
import glob
import logging
import os
import re
import signal
import statistics
import subprocess
import sys
import time

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("pve-bmc-fancontrol")

# Gigabyte AST2600 OEM IPMI fan commands (IANA 0x003c0a, subcmd 64)
CMD_AUTO = ["raw", "0x2e", "0x10", "0x0a", "0x3c", "0", "64", "0", "0", "0"]
MIN_SAFE_PWM = 77  # hard floor ~30% (77/255) for safety
HEX_LINE_RE = re.compile(r"^[0-9a-fA-F]{1,2}(?:\s+[0-9a-fA-F]{1,2})*$")


def cmd_manual(pwm_0_255: int) -> list[str]:
    val = max(MIN_SAFE_PWM, min(255, int(pwm_0_255)))
    return ["raw", "0x2e", "0x10", "0x0a", "0x3c", "0", "64", "1", str(val), "0xff"]


# BMC temperature sensor numbers (verified via ipmitool sdr on MZ73-LM0-000)
BMC_TEMP_SENSORS = {
    "CPU0_TEMP": "0x01",
    "DIMMG0": "0x04",
    "DIMMG1": "0x05",
    "M2_AMB": "0x17",
    "OB_LAN": "0x1d",
    "VR_P0": "0x0e",
    "VR_DG0": "0x10",
    "VR_DG1": "0x11",
}

# Thermal curves: list of (temp_c, duty_percent) sorted ascending
CURVES = {
    "CPU": [(72.0, 35.0), (82.0, 60.0), (90.0, 100.0)],
    "DIMM": [(65.0, 35.0), (78.0, 100.0)],
    "M2": [(58.0, 35.0), (75.0, 100.0)],
    "LAN": [(72.0, 35.0), (90.0, 100.0)],
    "VRM": [(85.0, 35.0), (105.0, 100.0)],
}

MIN_DUTY_PCT = 35.0      # PWM 89/255 -> CPU 1200, SYS1/3/4 900, SYS2 600
POLL_INTERVAL_S = 3.0
REFRESH_INTERVAL_S = 30.0
SMOOTH_WINDOW = 4        # 4 samples * 3s = 12s median filter against Zen 4 flash boosts
DOWN_HOLD_CYCLES = 5     # 15s below target before stepping down
MAX_STEP_UP_PCT = 15.0
MAX_STEP_DOWN_PCT = 5.0
INSTANT_CRIT_CPU_C = 90.0
MAX_CONSEC_ERRORS = 5

running = True


def handle_signal(signum, _frame):
    global running
    log.info("Received signal %s, shutting down...", signum)
    running = False


def eval_curve(temp: float, points: list[tuple[float, float]]) -> float:
    if temp <= points[0][0]:
        return points[0][1]
    for i in range(1, len(points)):
        t0, d0 = points[i - 1]
        t1, d1 = points[i]
        if temp <= t1:
            frac = (temp - t0) / (t1 - t0)
            return d0 + frac * (d1 - d0)
    return points[-1][1]


def find_k10temp_files() -> list[str]:
    for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        name_path = os.path.join(hw, "name")
        try:
            with open(name_path, encoding="utf-8") as fh:
                if fh.read().strip() == "k10temp":
                    return sorted(glob.glob(os.path.join(hw, "temp*_input")))
        except OSError:
            continue
    return []


def read_k10temp_max(files: list[str]) -> float | None:
    if not files:
        return None
    vals = []
    for path in files:
        try:
            with open(path, encoding="utf-8") as fh:
                vals.append(int(fh.read().strip()) / 1000.0)
        except (OSError, ValueError):
            pass
    return max(vals) if vals else None


class IpmiClient:
    def __init__(self):
        self.proc = None

    def _ensure(self):
        if self.proc is not None and self.proc.poll() is None:
            return
        self.close()
        self.proc = subprocess.Popen(
            ["ipmitool", "shell"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

    def close(self):
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None

    def run_raw(self, args: list[str]) -> list[int]:
        self._ensure()
        cmd_str = " ".join(args)
        self.proc.stdin.write(cmd_str + "\n")
        self.proc.stdin.flush()
        deadline = time.time() + 5.0
        while time.time() < deadline:
            line = self.proc.stdout.readline()
            if not line:
                self.close()
                raise RuntimeError("ipmitool shell closed unexpectedly")
            clean = line.replace("ipmitool>", "").strip()
            if not clean or clean.startswith("raw "):
                continue
            if "Unable to send RAW" in clean or "Error" in clean:
                raise RuntimeError(clean)
            if not HEX_LINE_RE.match(clean):
                log.debug("Ignoring non-hex ipmitool shell output: %s", clean)
                continue
            return [int(x, 16) for x in clean.split()]
        raise TimeoutError(f"Timeout waiting for response to {cmd_str}")

    def read_bmc_temps(self) -> dict[str, float]:
        temps = {}
        for name, sid in BMC_TEMP_SENSORS.items():
            parts = self.run_raw(["raw", "0x04", "0x2d", sid])
            if len(parts) < 2 or (parts[1] & 0x20):
                raise RuntimeError(f"Sensor {name} ({sid}) unavailable: {parts}")
            temps[name] = float(parts[0])
        return temps

    def set_manual_pwm(self, pwm: int):
        resp = self.run_raw(cmd_manual(pwm))
        if resp[:3] != [0x0A, 0x3C, 0x00]:
            raise RuntimeError(f"Unexpected ACK for manual PWM {pwm}: {resp}")

    def restore_auto(self):
        try:
            subprocess.run(
                ["ipmitool"] + CMD_AUTO,
                check=False,
                timeout=5,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass


def main():
    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    k10_files = find_k10temp_files()
    log.info("Starting pve-bmc-fancontrol (k10temp sensors: %d)", len(k10_files))

    ipmi = IpmiClient()
    cpu_hist = collections.deque(maxlen=SMOOTH_WINDOW)
    current_duty = MIN_DUTY_PCT
    applied_pwm = -1
    last_refresh = 0.0
    last_summary = 0.0
    down_hold = 0
    consec_errors = 0

    try:
        while running:
            loop_t0 = time.time()
            try:
                bmc_temps = ipmi.read_bmc_temps()
                k10_max = read_k10temp_max(k10_files)
                inst_cpu = max(bmc_temps["CPU0_TEMP"], k10_max if k10_max is not None else 0.0)
                cpu_hist.append(inst_cpu)
                smooth_cpu = statistics.median(cpu_hist)

                # Evaluate all thermal zones
                d_cpu = eval_curve(smooth_cpu, CURVES["CPU"])
                if inst_cpu >= INSTANT_CRIT_CPU_C:
                    d_cpu = 100.0
                d_dimm = eval_curve(max(bmc_temps["DIMMG0"], bmc_temps["DIMMG1"]), CURVES["DIMM"])
                d_m2 = eval_curve(bmc_temps["M2_AMB"], CURVES["M2"])
                d_lan = eval_curve(bmc_temps["OB_LAN"], CURVES["LAN"])
                d_vrm = eval_curve(
                    max(bmc_temps["VR_P0"], bmc_temps["VR_DG0"], bmc_temps["VR_DG1"]),
                    CURVES["VRM"],
                )

                target_duty = max(MIN_DUTY_PCT, d_cpu, d_dimm, d_m2, d_lan, d_vrm)

                # Apply hysteresis / rate limiting
                if target_duty >= 99.0:
                    next_duty = 100.0
                    down_hold = 0
                elif target_duty > current_duty + 0.5:
                    next_duty = min(target_duty, current_duty + MAX_STEP_UP_PCT)
                    down_hold = 0
                elif target_duty < current_duty - 0.5:
                    down_hold += 1
                    if down_hold >= DOWN_HOLD_CYCLES:
                        next_duty = max(target_duty, current_duty - MAX_STEP_DOWN_PCT)
                    else:
                        next_duty = current_duty
                else:
                    next_duty = current_duty
                    down_hold = 0

                pwm = int(round(next_duty * 255.0 / 100.0))
                now = time.time()
                if pwm != applied_pwm or (now - last_refresh) >= REFRESH_INTERVAL_S:
                    ipmi.set_manual_pwm(pwm)
                    if pwm != applied_pwm:
                        log.info(
                            "PWM updated: %d/255 (%.0f%%) | cpu_smooth=%.1fC cpu_inst=%.1fC dimm=%.0fC m2=%.0fC lan=%.0fC vrm=%.0fC",
                            pwm,
                            next_duty,
                            smooth_cpu,
                            inst_cpu,
                            max(bmc_temps["DIMMG0"], bmc_temps["DIMMG1"]),
                            bmc_temps["M2_AMB"],
                            bmc_temps["OB_LAN"],
                            max(bmc_temps["VR_P0"], bmc_temps["VR_DG0"], bmc_temps["VR_DG1"]),
                        )
                    applied_pwm = pwm
                    last_refresh = now

                current_duty = next_duty
                consec_errors = 0

                if (now - last_summary) >= 3600.0:
                    log.info(
                        "Hourly health: pwm=%d/255 (%.0f%%) cpu=%.1fC dimm=%.0fC m2=%.0fC lan=%.0fC vrm=%.0fC",
                        applied_pwm,
                        current_duty,
                        smooth_cpu,
                        max(bmc_temps["DIMMG0"], bmc_temps["DIMMG1"]),
                        bmc_temps["M2_AMB"],
                        bmc_temps["OB_LAN"],
                        max(bmc_temps["VR_P0"], bmc_temps["VR_DG0"], bmc_temps["VR_DG1"]),
                    )
                    last_summary = now

            except Exception as exc:
                consec_errors += 1
                log.warning("Sensor/IPMI error (%d/%d): %s", consec_errors, MAX_CONSEC_ERRORS, exc)
                ipmi.close()
                if consec_errors >= MAX_CONSEC_ERRORS:
                    log.error("Too many consecutive IPMI errors; failing safe to BMC Auto Mode")
                    ipmi.restore_auto()
                    applied_pwm = -1

            elapsed = time.time() - loop_t0
            sleep_s = max(0.2, POLL_INTERVAL_S - elapsed)
            end_sleep = time.time() + sleep_s
            while running and time.time() < end_sleep:
                time.sleep(min(0.5, end_sleep - time.time()))
    finally:
        log.info("Restoring BMC Auto fan control mode on exit...")
        ipmi.close()
        ipmi.restore_auto()


if __name__ == "__main__":
    main()
