"""Use setup's isolated pip to supply PyYAML to the invoking Python."""
import os
from pathlib import Path
import subprocess
import sys


def main():
    python = os.environ["SETUP_CLI_PYTHON"]
    probe = [python, "-c", "from yaml import compose; from yaml.nodes import MappingNode, ScalarNode, SequenceNode"]
    if subprocess.run(probe, capture_output=True).returncode == 0:
        print(f"PyYAML is already available to {python}.")
        return

    install = [sys.executable, "-m", "pip", "install"]
    if python != sys.executable:
        # The runner selected a separate pip environment. Query the original
        # interpreter because its user site may differ from the venv's.
        site = subprocess.run([python, "-m", "site", "--user-site"], capture_output=True, text=True)
        target = site.stdout.strip()
        if site.returncode or not Path(target).is_absolute():
            sys.exit(f"Cannot install PyYAML because the user site is unavailable for {python}.")
        install.extend(["--target", target])
    subprocess.run([*install, "PyYAML"], check=True)
    # A newly created user site only appears on sys.path after Python restarts.
    subprocess.run(probe, check=True)
    print(f"Verified PyYAML with {python}.")


if __name__ == "__main__":
    main()
