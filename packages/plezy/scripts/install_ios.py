#!/usr/bin/env python3
"""Download Plezy's iOS/iPadOS IPA from GitHub Releases and install it on iPhone/iPad via WatchBridge."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

DEFAULT_REPO = "xwzliang/plezy"
DEFAULT_ASSET = "plezy-ios.ipa"
DEFAULT_DEVICE_CLASS = "all"
DEFAULT_CACHE_DIR = pathlib.Path.home() / ".cache" / "plezy-ipa"
DEFAULT_WATCHBRIDGE_PATHS = (
    pathlib.Path.home() / "Applications" / "WatchBridge.app" / "Contents" / "MacOS" / "iloader",
    pathlib.Path("/Applications/WatchBridge.app/Contents/MacOS/iloader"),
    pathlib.Path.home()
    / "git"
    / "WatchBridge"
    / "src-tauri"
    / "target"
    / "release"
    / "bundle"
    / "macos"
    / "WatchBridge.app"
    / "Contents"
    / "MacOS"
    / "iloader",
)


class InstallError(RuntimeError):
    """Actionable error surfaced to the user."""


def env_default(*names: str, fallback: str | None = None) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value is not None and value.strip():
            return value.strip()
    return fallback


def normalize_device_class(raw: str) -> str:
    lowered = raw.strip().lower()
    mapping = {
        "all": "all",
        "ipad": "iPad",
        "iphone": "iPhone",
    }
    if lowered not in mapping:
        raise argparse.ArgumentTypeError(
            f"Unsupported device class '{raw}'. Expected iPad, iPhone, or all."
        )
    return mapping[lowered]


def find_watchbridge_binary(explicit: str | None = None) -> pathlib.Path:
    if explicit:
        path = pathlib.Path(explicit).expanduser()
        if path.is_dir() and path.suffix == ".app":
            path = path / "Contents" / "MacOS" / "iloader"
        if not path.is_file():
            raise InstallError(f"WatchBridge binary not found: {path}")
        return path

    for candidate in DEFAULT_WATCHBRIDGE_PATHS:
        if candidate.is_file():
            return candidate
    raise InstallError(
        "WatchBridge.app was not found in ~/Applications, /Applications, or ~/git/WatchBridge. "
        "Pass --watchbridge-bin or build WatchBridge first."
    )


def github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "setup-lnx-unx-plezy-installer",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"
    return headers


def fetch_release_metadata(repo: str, tag: str) -> dict[str, Any]:
    if tag == "latest":
        url = f"https://api.github.com/repos/{repo}/releases/latest"
    else:
        url = f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
    req = urllib.request.Request(url, headers=github_headers())
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise InstallError(
            f"GitHub API request failed ({exc.code}) for {repo} release '{tag}': {exc.reason}"
        ) from exc
    except urllib.error.URLError as exc:
        raise InstallError(f"Unable to reach GitHub API for {repo}: {exc.reason}") from exc


def select_release_asset(release: dict[str, Any], asset_name: str) -> dict[str, Any]:
    assets = release.get("assets") or []
    for asset in assets:
        if asset.get("name") == asset_name:
            return asset
    available = [a.get("name", "") for a in assets if a.get("name", "").endswith(".ipa")]
    hint = f" Available .ipa assets: {', '.join(available)}" if available else " No .ipa assets found."
    raise InstallError(
        f"Asset '{asset_name}' not found in release '{release.get('tag_name', '?')}'.{hint}"
    )


def sha256_file(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def expected_sha256(asset: dict[str, Any]) -> str | None:
    raw = asset.get("digest")
    if isinstance(raw, str) and raw.startswith("sha256:"):
        value = raw.split(":", 1)[1].strip().lower()
        if len(value) == 64:
            return value
    return None


def download_release_ipa(
    repo: str,
    tag: str,
    asset_name: str,
    cache_dir: pathlib.Path,
    force_download: bool = False,
) -> tuple[pathlib.Path, str]:
    release = fetch_release_metadata(repo, tag)
    resolved_tag = str(release.get("tag_name") or tag)
    asset = select_release_asset(release, asset_name)
    download_url = asset.get("browser_download_url")
    if not download_url:
        raise InstallError(f"Release asset '{asset_name}' has no download URL.")

    want_sha = expected_sha256(asset)
    want_size = asset.get("size")
    safe_repo = repo.replace("/", "_")
    safe_tag = resolved_tag.replace("/", "_")
    target_dir = cache_dir / safe_repo / safe_tag
    target_path = target_dir / asset_name

    if target_path.is_file() and not force_download:
        size_ok = not isinstance(want_size, int) or target_path.stat().st_size == want_size
        sha_ok = want_sha is None or sha256_file(target_path) == want_sha
        if size_ok and sha_ok:
            print(f"Using cached Plezy {resolved_tag} IPA: {target_path}")
            return target_path, resolved_tag

    target_dir.mkdir(parents=True, exist_ok=True)
    print(f"Downloading Plezy {resolved_tag} ({asset_name}) from {repo}...")
    req = urllib.request.Request(
        download_url,
        headers={
            "Accept": "application/octet-stream",
            "User-Agent": "setup-lnx-unx-plezy-installer",
        },
    )
    fd, tmp_name = tempfile.mkstemp(prefix=f".{asset_name}.", suffix=".part", dir=target_dir)
    tmp_path = pathlib.Path(tmp_name)
    try:
        digest = hashlib.sha256()
        with os.fdopen(fd, "wb") as out, urllib.request.urlopen(req, timeout=180) as resp:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
        if want_sha is not None and digest.hexdigest() != want_sha:
            raise InstallError(
                f"Downloaded {asset_name} failed SHA-256 verification "
                f"(expected {want_sha}, got {digest.hexdigest()})."
            )
        os.replace(tmp_path, target_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    print(f"Saved IPA to {target_path}")
    return target_path, resolved_tag


def run_watchbridge_json(binary: pathlib.Path, args: list[str]) -> tuple[int, dict[str, Any]]:
    proc = subprocess.run(
        [str(binary), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    stdout = proc.stdout.strip()
    if not stdout:
        stderr = proc.stderr.strip()
        raise InstallError(
            f"WatchBridge returned no output (exit {proc.returncode})."
            + (f" stderr: {stderr}" if stderr else "")
        )
    last_line = stdout.splitlines()[-1]
    try:
        payload = json.loads(last_line)
    except json.JSONDecodeError as exc:
        raise InstallError(
            f"WatchBridge returned non-JSON output (exit {proc.returncode}): {stdout}"
        ) from exc
    if not isinstance(payload, dict):
        raise InstallError(f"Unexpected WatchBridge JSON payload: {payload!r}")
    return proc.returncode, payload


def format_device(device: dict[str, Any]) -> str:
    name = device.get("name", "<unknown>")
    udid = device.get("udid", "<unknown>")
    conn = device.get("connectionType", "?")
    version = device.get("version")
    product = device.get("productType")
    dev_class = device.get("deviceClass")
    os_label = "iPadOS" if dev_class == "iPad" else "iOS"
    extra = ", ".join(
        part for part in (dev_class, product, f"{os_label} {version}" if version else None, conn) if part
    )
    return f"{name} ({udid}) [{extra}]"


def list_devices(
    binary: pathlib.Path,
    transport: str,
    device_class: str = DEFAULT_DEVICE_CLASS,
) -> list[dict[str, Any]]:
    cmd = ["--list-devices", "--transport", transport]
    if device_class != "all":
        cmd.extend(["--device-class", device_class])
    code, payload = run_watchbridge_json(binary, cmd)
    if code != 0 or not payload.get("ok"):
        blocker = payload.get("blocker", "unknown")
        detail = payload.get("detail") or "Unable to list connected devices."
        raise InstallError(f"WatchBridge device listing failed ({blocker}): {detail}")
    return list(payload.get("devices") or [])


def deduplicate_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one entry per UDID, preferring USB over Network."""
    by_udid: dict[str, dict[str, Any]] = {}
    for device in devices:
        udid = device.get("udid")
        if not udid:
            continue
        existing = by_udid.get(udid)
        if existing is None or (
            existing.get("connectionType") != "USB" and device.get("connectionType") == "USB"
        ):
            by_udid[udid] = device
    return list(by_udid.values())


def install_ipa_with_watchbridge(
    binary: pathlib.Path,
    ipa_path: pathlib.Path,
    *,
    device_udid: str | None,
    device_name: str | None,
    device_class: str | None,
    transport: str,
    app_data: str | None,
    account: str | None,
    team: str | None,
    close_running: bool,
) -> dict[str, Any]:
    cmd = [
        "--install-ipa",
        str(ipa_path),
        "--transport",
        transport,
    ]
    if device_class and device_class != "all":
        cmd.extend(["--device-class", device_class])
    if device_udid:
        cmd.extend(["--device", device_udid])
    if device_name:
        cmd.extend(["--device-name", device_name])
    if app_data:
        cmd.extend(["--app-data", app_data])
    if account:
        cmd.extend(["--account", account])
    if team:
        cmd.extend(["--team", team])
    if not close_running:
        cmd.append("--no-close-running")

    code, payload = run_watchbridge_json(binary, cmd)
    if code != 0 or not payload.get("installed"):
        blocker = payload.get("blocker", "unknown")
        detail = payload.get("detail") or "WatchBridge installation failed."
        lines = [f"WatchBridge install failed ({blocker}): {detail}"]
        candidates = payload.get("candidates")
        if isinstance(candidates, list) and candidates:
            lines.append("Matching devices:")
            for item in candidates:
                lines.append(f"  - {format_device(item)}")
            lines.append("Re-run with --device <udid>, --device-name <name>, or --device-class iPad|iPhone|all.")
        if payload.get("connectionProblem"):
            lines.append(f"Connection problem: {payload['connectionProblem']}")
        raise InstallError("\n".join(lines))
    return payload


def print_install_summary(resolved_tag: str, result: dict[str, Any]) -> None:
    device_name = result.get("deviceName", "device")
    device_udid = result.get("deviceUdid", "?")
    transport = result.get("transport", "?")
    signed_id = result.get("signedBundleId") or result.get("bundleId") or "?"
    expiry = result.get("profileExpiry")
    expiry_str = ""
    if isinstance(expiry, int):
        dt = datetime.fromtimestamp(expiry, tz=timezone.utc).astimezone()
        expiry_str = f", profile expires {dt.strftime('%Y-%m-%d %H:%M %Z')}"
    print(
        f"Installed Plezy ({resolved_tag}) as {signed_id} on {device_name} "
        f"({device_udid}) via {transport}{expiry_str}."
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download Plezy's IPA from GitHub Releases and install it on iPhone/iPad using WatchBridge."
    )
    parser.add_argument(
        "--repo",
        default=env_default("SETUP_PLEZY_REPO", fallback=DEFAULT_REPO),
        help=f"GitHub repository in owner/name form (default: {DEFAULT_REPO}).",
    )
    parser.add_argument(
        "--tag",
        default=env_default("SETUP_PLEZY_TAG", fallback="latest"),
        help="GitHub release tag or 'latest' (default: latest).",
    )
    parser.add_argument(
        "--asset",
        default=env_default("SETUP_PLEZY_ASSET", fallback=DEFAULT_ASSET),
        help=f"Release asset filename to download (default: {DEFAULT_ASSET}).",
    )
    parser.add_argument(
        "--ipa",
        default=env_default("SETUP_PLEZY_IPA"),
        help="Install an existing local .ipa file instead of downloading from GitHub.",
    )
    parser.add_argument(
        "--cache-dir",
        default=env_default("SETUP_PLEZY_CACHE_DIR", fallback=str(DEFAULT_CACHE_DIR)),
        help=f"Directory to cache downloaded IPAs (default: {DEFAULT_CACHE_DIR}).",
    )
    parser.add_argument(
        "--force-download",
        action="store_true",
        help="Re-download the release IPA even if it already exists in the cache.",
    )
    parser.add_argument(
        "--device-class",
        type=normalize_device_class,
        default=normalize_device_class(
            env_default("SETUP_DEVICE_CLASS", fallback=DEFAULT_DEVICE_CLASS) or DEFAULT_DEVICE_CLASS
        ),
        help="Target device class: iPad, iPhone, or all connected devices (default: all).",
    )
    parser.add_argument(
        "--device",
        default=env_default("SETUP_DEVICE_UDID", "SETUP_IPAD_UDID"),
        help="Target device UDID. Overrides --device-class=all to install on one device.",
    )
    parser.add_argument(
        "--device-name",
        default=env_default("SETUP_DEVICE_NAME", "SETUP_IPAD_NAME"),
        help="Target device name (case-insensitive, apostrophes normalized).",
    )
    parser.add_argument(
        "--transport",
        choices=("auto", "usb", "wifi"),
        default=env_default("SETUP_WATCHBRIDGE_TRANSPORT", fallback="auto"),
        help="Device transport preference (default: auto, prefers USB then Wi-Fi).",
    )
    parser.add_argument(
        "--watchbridge-bin",
        default=env_default("SETUP_WATCHBRIDGE_BIN"),
        help="Path to WatchBridge.app or its iloader binary.",
    )
    parser.add_argument(
        "--app-data",
        default=env_default("SETUP_WATCHBRIDGE_APP_DATA"),
        help="Override WatchBridge app data directory.",
    )
    parser.add_argument(
        "--account",
        default=env_default("SETUP_WATCHBRIDGE_ACCOUNT"),
        help="Apple ID email saved in WatchBridge (optional when one account is saved).",
    )
    parser.add_argument(
        "--team",
        default=env_default("SETUP_WATCHBRIDGE_TEAM"),
        help="Apple Developer team ID (optional when the account has one team).",
    )
    parser.add_argument(
        "--no-close-running",
        action="store_true",
        help="Do not attempt to terminate a running Plezy instance before installing.",
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="List connected iOS/iPadOS devices discovered by WatchBridge and exit.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Resolve the release and target device(s) without downloading or installing.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        binary = find_watchbridge_binary(args.watchbridge_bin)

        if args.list_devices:
            devices = list_devices(binary, args.transport, args.device_class)
            if not devices:
                label = "devices" if args.device_class == "all" else f"{args.device_class} devices"
                print(f"No connected {label} found via WatchBridge.")
                return 1
            print("Connected devices:")
            for device in devices:
                print(f"  - {format_device(device)}")
            return 0

        if args.dry_run:
            devices = list_devices(binary, args.transport, args.device_class)
            if args.ipa:
                ipa_desc = str(pathlib.Path(args.ipa).expanduser())
                tag_desc = "local"
            else:
                release = fetch_release_metadata(args.repo, args.tag)
                tag_desc = str(release.get("tag_name") or args.tag)
                asset = select_release_asset(release, args.asset)
                ipa_desc = asset.get("browser_download_url", args.asset)
            print(f"WatchBridge binary: {binary}")
            print(f"Plezy release: {tag_desc} ({ipa_desc})")
            print(f"Target class: {args.device_class}")
            if devices:
                print("Connected devices:")
                for device in devices:
                    print(f"  - {format_device(device)}")
            else:
                print("Connected devices: none currently detected")
            return 0

        if args.ipa:
            ipa_path = pathlib.Path(args.ipa).expanduser()
            if not ipa_path.is_file():
                raise InstallError(f"Local IPA file not found: {ipa_path}")
            resolved_tag = "local"
        else:
            ipa_path, resolved_tag = download_release_ipa(
                args.repo,
                args.tag,
                args.asset,
                pathlib.Path(args.cache_dir).expanduser(),
                force_download=args.force_download,
            )

        if args.device_class == "all" and not args.device and not args.device_name:
            discovered = deduplicate_devices(list_devices(binary, args.transport, "all"))
            if not discovered:
                raise InstallError("No connected iOS/iPadOS devices found via WatchBridge.")
            failures: list[str] = []
            for device in discovered:
                udid = device["udid"]
                name = device.get("name", udid)
                print(f"Installing Plezy ({resolved_tag}) onto {name} ({udid}) via WatchBridge...")
                try:
                    result = install_ipa_with_watchbridge(
                        binary,
                        ipa_path,
                        device_udid=udid,
                        device_name=None,
                        device_class=device.get("deviceClass"),
                        transport=args.transport,
                        app_data=args.app_data,
                        account=args.account,
                        team=args.team,
                        close_running=not args.no_close_running,
                    )
                    print_install_summary(resolved_tag, result)
                except InstallError as exc:
                    failures.append(f"{name} ({udid}): {exc}")
            if failures:
                raise InstallError("One or more device installations failed:\n" + "\n".join(failures))
            return 0

        target_label = args.device_name or args.device or args.device_class
        print(f"Installing Plezy ({resolved_tag}) onto {target_label} via WatchBridge...")
        result = install_ipa_with_watchbridge(
            binary,
            ipa_path,
            device_udid=args.device,
            device_name=args.device_name,
            device_class=args.device_class,
            transport=args.transport,
            app_data=args.app_data,
            account=args.account,
            team=args.team,
            close_running=not args.no_close_running,
        )
        print_install_summary(resolved_tag, result)
        return 0
    except InstallError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
