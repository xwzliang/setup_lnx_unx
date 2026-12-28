"""Forced SSH command running in the paired Mac user's session."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

APP = Path.home() / "Applications/Stereo Bluetooth.app"
AUDIO = "/opt/homebrew/bin/SwitchAudioSource"


def bluetooth(address, action):
    # SSH sessions can see an empty Bluetooth registry. Launch the app as
    # the GUI user and read its reply even when open -W would miss its exit.
    args = ["--format", "json"]
    if action != "status":
        args.extend(["--" + action, address, "--wait-" + action, address, "8"])
    with tempfile.TemporaryDirectory() as tmp:
        out, err = Path(tmp) / "out", Path(tmp) / "err"
        subprocess.run(["/usr/bin/open", "-g", "-n", "--stdout", out, "--stderr", err,
                        APP, "--args", *args, "--info", address], check=True, timeout=5)
        for _ in range(40 if action == "status" else 150):
            if out.exists() and out.stat().st_size:
                try:
                    return json.loads(out.read_bytes())
                except json.JSONDecodeError:
                    pass
            time.sleep(0.1)
        raise RuntimeError(err.read_text().strip() if err.exists() and err.stat().st_size
                           else "No Bluetooth response. Check the logged-in session and permission.")


def select_audio(address):
    uid = address.replace(":", "-").upper() + ":output"
    for _ in range(16):
        current = json.loads(subprocess.check_output([AUDIO, "-c", "-f", "json"], timeout=3))
        if current["uid"] == uid:
            return
        subprocess.run([AUDIO, "-t", "output", "-u", uid], capture_output=True, timeout=3)
        time.sleep(0.4)
    raise RuntimeError("The stereo output did not become the default audio device.")


def control(address, action):
    if action not in {"status", "connect", "disconnect"}:
        raise ValueError("Expected status, connect or disconnect")
    state = bluetooth(address, "status")
    if not state["paired"]:
        raise RuntimeError("Check speaker pairing and Stereo Bluetooth permission on this Mac.")
    if action == "status":
        return "connected" if state["connected"] else "disconnected"
    want = action == "connect"
    if state["connected"] != want:
        state = bluetooth(address, action)
        if state["connected"] != want:
            raise RuntimeError("Bluetooth did not " + action)
    if want:
        select_audio(address)
    return "connected" if want else "disconnected"


if __name__ == "__main__":
    try:
        print(control(sys.argv[1], os.environ.get("SSH_ORIGINAL_COMMAND", "")))
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
