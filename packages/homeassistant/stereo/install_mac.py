"""Install the per-user Bluetooth app and restrict HA's key to one device."""
import os
import pathlib
import plistlib
import shlex
import shutil
import subprocess
import sys

home = pathlib.Path.home()
app = home / 'Applications' / 'Stereo Bluetooth.app'
binary = app / 'Contents/MacOS/blueutil'
src = pathlib.Path('/opt/homebrew/bin/blueutil')
for tool in ('blueutil', 'switchaudio-osx'):
    exe = src if tool == 'blueutil' else pathlib.Path('/opt/homebrew/bin/SwitchAudioSource')
    if not exe.is_file():
        subprocess.run(['/opt/homebrew/bin/brew', 'install', tool], check=True, stdout=sys.stderr)
if not app.exists():
    binary.parent.mkdir(parents=True)
    shutil.copy2(src, binary)
    info = dict(CFBundleExecutable='blueutil', CFBundleName='Stereo Bluetooth',
                CFBundleIdentifier='local.homeassistant.stereo-bluetooth',
                CFBundlePackageType='APPL', CFBundleVersion='1', LSUIElement=True,
                NSBluetoothAlwaysUsageDescription='Check and switch the paired stereo speakers from Home Assistant.',
                NSBluetoothPeripheralUsageDescription='Connect to the paired stereo speakers.')
    (app / 'Contents/Info.plist').write_bytes(plistlib.dumps(info))
    subprocess.run(['codesign', '--force', '--sign', '-', str(app)], check=True)
subprocess.run(['codesign', '--verify', '--strict', str(app)], check=True)
if plistlib.loads((app / 'Contents/Info.plist').read_bytes())['CFBundleIdentifier'] != 'local.homeassistant.stereo-bluetooth':
    sys.exit('Unexpected existing Stereo Bluetooth app')

os.umask(0o077)
helper = home / '.local/share/ha-stereo/mac.py'
helper.parent.mkdir(parents=True, exist_ok=True)
address, key = sys.argv[1:]
command = shlex.join(['/usr/bin/python3', str(helper), address])
entry = f'restrict,command="{command}" {key}'
auth = home / '.ssh/authorized_keys'
auth.parent.mkdir(mode=0o700, exist_ok=True)
existing = auth.read_text() if auth.exists() else ''
if any(key.split()[1] in line.split() and line != entry for line in existing.splitlines()):
    sys.exit('This stereo key already has a different command. Review authorized_keys.')
source = sys.stdin.read()
if not helper.exists() or helper.read_text() != source:
    helper.write_text(source)
if entry not in existing.splitlines():
    with auth.open('a') as stream:
        if existing and not existing.endswith('\n'):
            stream.write('\n')
        stream.write(entry + '\n')
