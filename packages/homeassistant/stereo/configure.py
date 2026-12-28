"""Install the stereo handoff controls without replacing the automation bundle."""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
KEY = "/config/.ssh/stereo_ed25519"


def execute(host, argv, payload=""):
    cmd = [*SSH, "--", host, shlex.join(argv)] if host else argv
    return subprocess.run(cmd, input=payload, text=True, check=True, stdout=subprocess.PIPE).stdout


def ha_python(host, source, payload=""):
    argv = ["sudo", "-n", "--preserve-env=SUPERVISOR_TOKEN", "python3", "-c", source]
    return execute(host, ["bash", "-lc", "exec " + shlex.join(argv)], payload)


def address(value):
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", value):
        raise argparse.ArgumentTypeError("Expected a colon-separated Bluetooth address")
    return value.upper()


WIN_INSTALL = r"""set -e
umask 077
entry="$1"
key_body="$2"
helper="$HOME/.local/share/ha-stereo/win.ps1"
auth="$HOME/.ssh/authorized_keys"
mkdir -p "$(dirname "$helper")" "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
if [ -f "$auth" ] && ! awk -v body="$key_body" -v entry="$entry" '$0 != entry { for (i=1; i<=NF; i++) if ($i == body) exit 1 }' "$auth"; then
  echo "This stereo key already has a different command. Review authorized_keys." >&2
  exit 1
fi
tmp="$(mktemp)"
cat > "$tmp"
if [ ! -f "$helper" ] || ! cmp -s "$tmp" "$helper"; then
  mv "$tmp" "$helper"
else
  rm -f "$tmp"
fi
if [ ! -f "$auth" ] || ! grep -Fqx -- "$entry" "$auth"; then
  if [ -s "$auth" ] && [ "$(tail -c1 "$auth" | wc -l)" -eq 0 ]; then
    printf '\n' >> "$auth"
  fi
  printf '%s\n' "$entry" >> "$auth"
fi
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ha-host", default="ha")
    for mac in ("m2", "m4"):
        parser.add_argument(f"--{mac}-address", type=address, required=True)
    parser.add_argument("--win-address", type=address)
    parser.add_argument("--win-host", default="win")
    args = parser.parse_args()
    local = execute(None, ["scutil", "--get", "LocalHostName"]).strip().lower()
    key = ha_python(args.ha_host, """
import pathlib, subprocess, os
os.umask(0o077)
key = pathlib.Path('/config/.ssh/stereo_ed25519')
key.parent.mkdir(exist_ok=True)
if not key.exists():
    subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-C','ha-stereo','-f',str(key)],check=True)
print(subprocess.check_output(['ssh-keygen','-y','-f',str(key)],text=True).strip())
""").strip()
    if not re.fullmatch(r"ssh-ed25519 [a-zA-Z0-9+/=]+( ha-stereo)?", key):
        raise SystemExit("Unexpected SSH public key response")
    config = [f"""IdentityFile {KEY}
IdentitiesOnly yes
BatchMode yes
ConnectTimeout 5
StrictHostKeyChecking yes
UserKnownHostsFile /config/.ssh/stereo_hosts
"""]
    hosts = []
    for name, device in [("macminim2", args.m2_address), ("macminim4", args.m4_address)]:
        host = None if local == name else name
        print(f"Preparing {name} …", flush=True)
        if execute(host, ["scutil", "--get", "LocalHostName"]).strip().lower() != name:
            raise SystemExit(f"Unexpected Mac for {name}")
        user = execute(host, ["id", "-un"]).strip()
        if not re.fullmatch(r"[a-zA-Z0-9._-]+", user):
            raise SystemExit("Unexpected Mac account name")
        pin = execute(host, ["cat", "/etc/ssh/ssh_host_ed25519_key.pub"]).split()
        if pin[0] != "ssh-ed25519":
            raise SystemExit("Expected an Ed25519 SSH host key")
        hosts.append(f"{name}.local ssh-ed25519 {pin[1]}\n")
        config.append(f"Host {name}\n  HostName {name}.local\n  User {user}\n")
        execute(host, ["/usr/bin/python3", "-c", (HERE / "install_mac.py").read_text(), device, key],
                (HERE / "mac.py").read_text())
    files = {".ssh/stereo.conf": "", ".ssh/stereo_hosts": "",
             "stereo_switch.py": (HERE / "switch.py").read_text(),
             "packages/stereo.yaml": (HERE / "stereo.yaml").read_text()}
    if args.win_address:
        win_host = args.win_host
        print(f"Preparing {win_host} …", flush=True)
        if execute(win_host, ["hostname"]).strip().lower() != "win":
            raise SystemExit(f"Unexpected Windows host for {win_host}")
        user = execute(win_host, ["id", "-un"]).strip()
        if not re.fullmatch(r"[a-zA-Z0-9._-]+", user):
            raise SystemExit("Unexpected Windows account name")
        win_home = execute(win_host, ["cygpath", "-m", execute(win_host, ["printenv", "HOME"]).strip()]).strip()
        pin = execute(win_host, ["cat", "/c/ProgramData/ssh/ssh_host_ed25519_key.pub"]).split()
        if pin[0] != "ssh-ed25519":
            raise SystemExit("Expected an Ed25519 SSH host key")
        helper_win = f"{win_home}/.local/share/ha-stereo/win.ps1"
        command = (f"powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass "
                   f"-File {shlex.quote(helper_win)} {args.win_address}")
        entry = f'restrict,command="{command}" {key}'
        execute(win_host, ["sh", "-c", WIN_INSTALL, "install-win", entry, key.split()[1]],
                (HERE / "win.ps1").read_text())
        hosts.append(f"win.local ssh-ed25519 {pin[1]}\n")
        config.append(f"Host win\n  HostName win.local\n  User {user}\n  AddressFamily inet\n")
        files["packages/stereo_win.yaml"] = (HERE / "stereo_win.yaml").read_text()
    files[".ssh/stereo.conf"] = "".join(config)
    files[".ssh/stereo_hosts"] = "".join(hosts)
    worker = (HERE.parents[2] / "setup_homeassistant/automation_remote.py").read_text()
    deploy = (HERE / "deploy.py").read_text()
    print(ha_python(args.ha_host, deploy, json.dumps([worker, files])).strip())


if __name__ == "__main__":
    main()
