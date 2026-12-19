"""Install the qualified OpenCode release and enroll one Home GPU client."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit
import zipfile

VERSION = "2.6.4"
# Published archive digests from github.com/anomalyco/opencode/releases/tag/v2.6.4
ARCHIVES = {
    "linux-x64.tar.gz": "df2551f1e95cb7f2a2582643303693faf09d0cda16689d5f9f7b1ff380bdd170",
    "linux-arm64.tar.gz": "14416c34a8b777a9f4f1631eb17b6c4d075c0c7b9a715d45eb7782217437af19",
    "darwin-x64.zip": "f96d1a9c8db1c083edcff77414a8ff401449d66f388a817d3492eca99da63a18",
    "darwin-arm64.zip": "48cf893a28a3df18c03a541a2174dfe35fd0cdb316ceb841544500bcfaafc197",
}
LAUNCHER = b'''#!/bin/sh
# Managed by setup_lnx_unx opencode
set -eu
dir="${XDG_CONFIG_HOME:-$HOME/.config}/opencode/home-gpu"
if [ -r "$dir/api.key" ]; then
    HOME_GPU_API_KEY="$(cat "$dir/api.key")"
    export HOME_GPU_API_KEY
    export NODE_EXTRA_CA_CERTS="$dir/ca.pem"
fi
export OPENCODE_DISABLE_AUTOUPDATE=1
exec "$HOME/.local/lib/setup_lnx_unx/opencode" "$@"
'''


def config_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"


def launcher():
    return Path.home() / ".local/bin/opencode"


def save(path, data, mode=0o600):
    if path.is_symlink():
        raise ValueError(f"Refusing to replace symlink {path}")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_file() and path.read_bytes() == data:
        path.chmod(mode)
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        staged = Path(folder) / "new"
        staged.write_bytes(data)
        staged.chmod(mode)
        staged.replace(path)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def archive_name():
    cpu = {"x86_64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine())
    system = platform.system().lower()
    name = f"{system}-{cpu}" + (".zip" if system == "darwin" else ".tar.gz")
    if name not in ARCHIVES:
        raise ValueError("OpenCode requires a supported x86-64 or ARM64 host")
    return name


def unpack(archive, name, target):
    if digest(archive) != ARCHIVES[name]:
        raise ValueError("OpenCode archive SHA-256 mismatch")
    # Copy only the executable, ignoring archive paths and metadata.
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as bundle, bundle.open("opencode") as src, target.open("xb") as out:
            shutil.copyfileobj(src, out)
    else:
        with tarfile.open(archive, "r:gz") as bundle:
            member = bundle.getmember("opencode")
            if not member.isfile():
                raise ValueError("Expected a regular executable")
            with bundle.extractfile(member) as src, target.open("xb") as out:
                shutil.copyfileobj(src, out)
    target.chmod(0o700)


def install():
    name = archive_name()
    command = launcher()
    if command.is_symlink() or (command.exists() and command.read_bytes() != LAUNCHER):
        raise ValueError(f"Existing launcher at {command}. Move it aside before installing.")
    binary = Path.home() / ".local/lib/setup_lnx_unx/opencode"
    receipt = binary.with_suffix(".sha256")
    binary.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    pin = ARCHIVES[name]
    if not (binary.is_file() and not binary.is_symlink() and receipt.is_file()
            and receipt.read_text().split() == [pin, digest(binary)]):
        with tempfile.TemporaryDirectory(dir=binary.parent) as folder:
            source = os.environ.get("SETUP_OPENCODE_ARCHIVE")
            if source:
                archive = Path(source)
                if not archive.is_absolute():
                    raise ValueError("OPENCODE_ARCHIVE must be absolute")
            else:
                archive = Path(folder) / name
                url = f"https://github.com/anomalyco/opencode/releases/download/v{VERSION}/opencode-{name}"
                print(f"Downloading {url}", flush=True)
                subprocess.run(["curl", "-q", "-fLSs", "--proto", "=https", "--retry", "2",
                                "--max-time", "600", "-o", str(archive), url], check=True)
            staged = Path(folder) / "opencode"
            unpack(archive, name, staged)
            staged.replace(binary)
            save(receipt, f"{pin} {digest(binary)}\n".encode())
    save(command, LAUNCHER, 0o700)
    subprocess.run([str(command), "--version"], check=True, timeout=30)
    print(f"Installed {command}. Put {command.parent} first on PATH.")


def fetch(source, key_file, folder):
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\.key", key_file):
        raise ValueError("KEY_FILE must be a key filename ending in .key")
    files = ["opencode.json", "ca.pem", key_file]
    if Path(source).is_absolute():
        for filename in files:
            shutil.copyfile(Path(source) / filename, folder / filename)
    elif re.fullmatch(r"(?:[\w.][\w.-]*@)?[\w][\w.-]*:/[\w./-]+", source, re.ASCII):
        paths = [source.rstrip("/") + "/" + filename for filename in files]
        subprocess.run(["scp", *paths, str(folder)], check=True)
    else:
        raise ValueError("Use an absolute directory or user@host:/absolute/directory for GPU_SOURCE")
    return json.loads((folder / "opencode.json").read_bytes()), folder / "ca.pem", folder / key_file


def verify(profile, ca, key):
    provider = profile["providers"]["home"]
    settings = provider["settings"]
    url = urlsplit(settings["baseURL"])
    if (provider["package"] != "@opencode/ai/providers/openai-compatible"
            or settings["apiKey"] != "{env:HOME_GPU_API_KEY}" or url.scheme != "https"
            or not url.hostname or url.username is not None or url.path != "/v1" or url.query or url.fragment):
        raise ValueError("Expected a Home GPU HTTPS provider using the device key environment variable")
    token = key.read_text().strip()
    if not re.fullmatch(r"[\w-]{32,128}", token, re.ASCII):
        raise ValueError("Invalid device key file")
    # The original gateway certificates predate key identifier extensions.
    # Use the same private trust store on every supported Python version.
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.hostname_checks_common_name = False
    tls.load_verify_locations(cafile=str(ca))
    # Send the key directly to the configured host, without proxy or redirects.
    conn = http.client.HTTPSConnection(url.hostname, url.port, context=tls, timeout=15)
    try:
        def get(path):
            conn.request("GET", path, headers={"Authorization": "Bearer " + token})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(f"Gateway {path} returned HTTP {response.status}")
            return json.loads(response.read(1024 * 1024))
        if get("/health")["status"] != "ok":
            raise ValueError("Gateway is unhealthy")
        models = set(provider["models"])
        if not models or models != {item["id"] for item in get("/v1/models")["data"]}:
            raise ValueError("Model list changed. Refresh the gateway export.")
    finally:
        conn.close()
    print(f"Authenticated HTTPS and {len(models)} models verified at {url.geturl()}")
    return {"home/" + model for model in models}


def configure():
    directory = config_dir()
    config = directory / "opencode.json"
    private = directory / "home-gpu"
    if config.is_symlink() or private.is_symlink() or (directory / "opencode.jsonc").exists():
        raise ValueError("Resolve the symlink or JSONC configuration before importing Home GPU")
    original = config.read_bytes() if config.exists() else None
    user = json.loads(original) if original is not None else {}
    providers = user.setdefault("providers", {})
    if "home" in providers and providers["home"].get("settings", {}).get("apiKey") != "{env:HOME_GPU_API_KEY}":
        raise ValueError("The home provider name is already used by another configuration")
    with tempfile.TemporaryDirectory() as tmp:
        profile, ca, key = fetch(os.environ["SETUP_GPU_SOURCE"], os.environ["SETUP_KEY_FILE"], Path(tmp))
        if profile["model"] not in verify(profile, ca, key):
            raise ValueError("The exported default model is missing")
        # Do not import unrelated settings or project permissions from the export.
        providers["home"] = profile["providers"]["home"]
        user["model"] = profile["model"]
        updated = (json.dumps(user, indent=2, ensure_ascii=False) + "\n").encode()
        if original is not None and original != updated:
            with tempfile.NamedTemporaryFile(dir=directory, prefix="opencode-backup-", delete=False) as backup:
                backup.write(original)
                print(f"Previous configuration saved at {backup.name}")
        save(private / "ca.pem", ca.read_bytes())
        save(private / "api.key", key.read_bytes())
        save(config, updated)
    print(f"Configured {user['model']} in {config}. Start a fresh OpenCode process.")


def check(chat):
    directory = config_dir()
    profile = json.loads((directory / "opencode.json").read_bytes())
    private = directory / "home-gpu"
    models = verify(profile, private / "ca.pem", private / "api.key")
    with tempfile.TemporaryDirectory() as tmp:
        def run(*args):
            result = subprocess.run([str(launcher()), *args], cwd=tmp, capture_output=True,
                                    text=True, stdin=subprocess.DEVNULL, timeout=420)
            if result.returncode:
                raise ValueError(f"OpenCode {args[0]} failed (exit {result.returncode})")
            return result.stdout
        available = run("models", "--standalone").splitlines()
        if not models.issubset(available):
            raise ValueError("OpenCode is missing one or more Home GPU models")
        print("\n".join(sorted(models)))
        if chat:
            if profile["model"] not in models:
                raise ValueError("Choose a Home GPU default model before the chat test")
            print("Waiting for a real model response. Cold startup can take several minutes.", flush=True)
            events = run("run", "--standalone", "--archived", "--title", "Home GPU check",
                         "--model", profile["model"], "--format", "json",
                         "What does print(6 * 7) output in Python? Answer briefly without using tools.")
            parts = [json.loads(line) for line in events.splitlines()]
            if not any(p.get("type") == "text" and "42" in p["part"]["text"] for p in parts):
                raise ValueError("OpenCode did not return the expected Python result")
            print("OpenCode chat verified. The model answered 42.")


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("install")
    commands.add_parser("configure")
    commands.add_parser("check").add_argument("--chat", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "check":
            check(args.chat)
        elif args.action == "install":
            install()
        else:
            configure()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError,
            tarfile.TarError, zipfile.BadZipFile, http.client.HTTPException) as exc:
        sys.exit(f"OpenCode {args.action} failed: {exc}")


if __name__ == "__main__":
    main()
