"""Run headless Blender Python jobs or verify the local installation."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def find_blender():
    command = shutil.which("blender")
    if command:
        return command
    if sys.platform == "darwin":
        bundle = "Blender.app/Contents/MacOS/Blender"
        candidates = (Path("/Applications") / bundle, Path.home() / "Applications" / bundle)
    else:
        candidates = (Path.home() / ".local/bin/blender",)
    for executable in candidates:
        if executable.is_file() and os.access(executable, os.X_OK):
            return str(executable)
    raise FileNotFoundError("Blender was not found. Run ./setup setup blender --apply.")


def run_python(blender, script, script_args, blend=None):
    script = script.expanduser().resolve(strict=True)
    command = [
        blender, "--background", "--factory-startup", "--disable-autoexec",
        "--python-exit-code", "1",
    ]
    if blend is not None:
        command.append(str(blend.expanduser().resolve(strict=True)))
    command.extend(["--python", str(script), "--", *script_args])
    environment = os.environ.copy()
    if sys.platform == "linux":
        # OpenAL's PulseAudio probe can hang even in Blender's background mode.
        environment.setdefault("ALSOFT_DRIVERS", "null")
    return subprocess.run(command, cwd=script.parent, env=environment).returncode


def verify(blender):
    scene_script = Path(__file__).with_name("verify_scene.py")
    with tempfile.TemporaryDirectory(prefix="blender-agent-") as directory:
        scene = Path(directory) / "test.blend"
        image = Path(directory) / "test.png"
        status = run_python(blender, scene_script, ["create", str(scene)])
        if status:
            return status
        status = run_python(blender, scene_script, ["render", str(image)], scene)
        if status:
            return status
        with image.open("rb") as render:
            if render.read(8) != b"\x89PNG\r\n\x1a\n":
                raise ValueError("Blender did not produce a PNG render.")
    print("Blender agent check passed (created, reopened, and rendered a scene).")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blend", type=Path, help="Open an existing .blend file before running the script.")
    parser.add_argument("script", type=Path, nargs="?", help="Python script to run. Omit to verify Blender.")
    parser.add_argument("script_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.blend is not None and args.script is None:
        parser.error("--blend requires a Python script")
    try:
        blender = find_blender()
        if args.script is None:
            return verify(blender)
        return run_python(blender, args.script, args.script_args, args.blend)
    except (OSError, ValueError) as exc:
        print(f"Blender: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
