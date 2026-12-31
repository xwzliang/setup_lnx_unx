"""Install or remove the current Mac user's OMV reconnect agent."""

import argparse
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile


LABEL = "com.setup-lnx-unx.omv-reconnect"


def launchctl(*args, probe=False):
    return subprocess.run(
        ["/bin/launchctl", *args], check=not probe,
        stdout=subprocess.DEVNULL if probe else None,
        stderr=subprocess.DEVNULL if probe else None,
    ).returncode == 0


def configure(remove=False):
    domain = f"gui/{os.getuid()}"
    service = f"{domain}/{LABEL}"
    if os.getuid() == 0 or not launchctl("print", domain, probe=True):
        raise SystemExit("Run as the logged-in desktop user without sudo.")

    library = Path.home() / "Library"
    helper = library / "Application Support" / LABEL / "omv"
    plist = library / "LaunchAgents" / f"{LABEL}.plist"
    log = library / "Logs" / "omv-reconnect.log"
    loaded = launchctl("print", service, probe=True)
    if remove:
        if loaded:
            launchctl("bootout", service)
        plist.unlink(missing_ok=True)
        helper.unlink(missing_ok=True)
        print("Removed OMV reconnect agent. The share and log were left intact.")
        return

    definition = plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [str(helper)],
        "RunAtLoad": True,
        "StartInterval": 60,
        "StandardErrorPath": str(log),
    })
    for path in (helper, plist, log):
        path.parent.mkdir(parents=True, exist_ok=True)
    # Compile before unloading an existing installation. No checkout or Python
    # interpreter is needed at login.
    with tempfile.TemporaryDirectory(dir=helper.parent) as tmp:
        binary = Path(tmp) / "omv"
        subprocess.run([
            "/usr/bin/clang", "-fobjc-arc", "-framework", "Foundation", "-framework",
            "NetFS", str(Path(__file__).with_name("omv.m")), "-o", str(binary),
        ], check=True)
        if loaded:
            launchctl("bootout", service)
        binary.replace(helper)
        plist.write_bytes(definition)
    launchctl("enable", service)
    launchctl("bootstrap", domain, str(plist))
    print(f"OMV reconnect enabled at login and every minute. Log: {log}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "remove"))
    configure(remove=parser.parse_args().action == "remove")
