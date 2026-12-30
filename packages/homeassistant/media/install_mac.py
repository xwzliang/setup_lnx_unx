"""Install the per-user media helper and restrict HA's media key on macminim2."""
import os
import pathlib
import shlex
import sys

os.umask(0o077)
home = pathlib.Path.home()
helper = home / ".local/share/ha-media/mac.py"
helper.parent.mkdir(parents=True, exist_ok=True)
key = sys.argv[1]
command = shlex.join(["/usr/bin/python3", str(helper)])
entry = f'restrict,command="{command}" {key}'
auth = home / ".ssh/authorized_keys"
auth.parent.mkdir(mode=0o700, exist_ok=True)
existing = auth.read_text() if auth.exists() else ""
if any(key.split()[1] in line.split() and line != entry for line in existing.splitlines()):
    sys.exit("This media key already has a different command. Review authorized_keys.")
source = sys.stdin.read()
if not helper.exists() or helper.read_text() != source:
    helper.write_text(source)
if entry not in existing.splitlines():
    with auth.open("a") as stream:
        if existing and not existing.endswith("\n"):
            stream.write("\n")
        stream.write(entry + "\n")
