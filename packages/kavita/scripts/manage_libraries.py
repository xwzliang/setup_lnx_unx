"""Idempotently sync Kavita Book libraries using a saved local Auth Key.

Reads the Kavita Auth Key from ~/.local/share/kavita/api.key (mode 0600) or
SETUP_API_KEY_FILE. Never prints the key or JWT. Creates missing Book libraries
matching top-level category directories under BOOKS_DIR (skipping _archive and
dot-prefixed entries) and triggers scans for newly created libraries.
"""

import json
import os
from pathlib import Path
import stat
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path.home() / ".local/share/kavita"
DEFAULT_KEY_FILE = ROOT / "api.key"
DEFAULT_BOOKS_DIR = "/mnt/omv/books"
PLUGIN_NAME = "setup_lnx_unx"
SKIP_DIRS = {"_archive", "_inbox"}
EXCLUDE_PATTERNS = ["._*", ".DS_Store", "_inbox", "_inbox/**", "**/_inbox", "**/_inbox/**"]

LIBRARY_TYPE_BOOK = 2
FOLDER_WATCH_AUTOMATIC = 1
FILE_TYPE_EPUB = 2
FILE_TYPE_PDF = 3
METADATA_PROVIDER_HARDCOVER = 2


def parse_env(env_path):
    saved = {}
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                saved[key.strip()] = value.strip()
    return saved


def read_api_key(key_path):
    path = Path(key_path).expanduser()
    if not path.is_file():
        raise ValueError(
            f"Kavita Auth Key file not found: {path}\n"
            "Create an Auth Key in Kavita (User Settings -> Manage Auth Keys) and save it with mode 0600:\n"
            f"  install -d -m 700 {path.parent}\n"
            f"  bash -c 'umask 077 && read -rsp \"Kavita Auth Key: \" k && printf \"%s\\n\" \"$k\" > {path} && echo'"
        )
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        raise ValueError(f"Refusing to read Auth Key file {path} with insecure mode {oct(mode)}; run: chmod 600 {path}")
    key = path.read_text().strip()
    if not key:
        raise ValueError(f"Kavita Auth Key file is empty: {path}")
    return key


def resolve_url(root=ROOT, url_override=None):
    if url_override:
        return url_override.rstrip("/")
    env = parse_env(root / ".env")
    address = env.get("KAVITA_ADDRESS", "127.0.0.1")
    port = env.get("KAVITA_PORT", "5000")
    return f"http://{address}:{port}"


def discover_libraries(books_dir, config_path=None):
    if config_path and Path(config_path).is_file():
        entries = json.loads(Path(config_path).read_text())
        if not isinstance(entries, list):
            raise ValueError(f"Expected a JSON list in {config_path}")
        return entries

    root = Path(books_dir)
    if not root.is_dir():
        raise ValueError(f"BOOKS_DIR does not exist or is not a directory: {root}")
    libraries = []
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir():
            continue
        if child.name.startswith(".") or child.name in SKIP_DIRS:
            continue
        libraries.append({
            "name": child.name,
            "folder": f"/books/{child.name}",
            "type": LIBRARY_TYPE_BOOK,
        })
    return libraries


def build_create_payload(name, folder, lib_type=LIBRARY_TYPE_BOOK):
    return {
        "id": 0,
        "name": name,
        "type": lib_type,
        "folders": [folder],
        "folderWatchMode": FOLDER_WATCH_AUTOMATIC,
        "includeInDashboard": True,
        "includeInSearch": True,
        "manageCollections": False,
        "manageReadingLists": False,
        "allowScrobbling": False,
        "allowMetadataMatching": False,
        "enableMetadata": True,
        "removePrefixForSortName": True,
        "inheritWebLinksFromFirstChapter": False,
        "defaultLanguage": "",
        "metadataProvider": METADATA_PROVIDER_HARDCOVER,
        "fileGroupTypes": [FILE_TYPE_EPUB, FILE_TYPE_PDF],
        "excludePatterns": list(EXCLUDE_PATTERNS),
    }


def build_update_payload(existing_lib):
    current = list(existing_lib.get("excludePatterns") or [])
    merged = list(current)
    for pat in EXCLUDE_PATTERNS:
        if pat not in merged:
            merged.append(pat)
    if merged == current:
        return None
    file_groups = existing_lib.get("libraryFileTypes") or [FILE_TYPE_EPUB, FILE_TYPE_PDF]
    return {
        "id": existing_lib["id"],
        "name": existing_lib["name"],
        "type": existing_lib["type"],
        "folders": existing_lib["folders"],
        "folderWatchMode": existing_lib.get("folderWatchMode", FOLDER_WATCH_AUTOMATIC),
        "includeInDashboard": existing_lib.get("includeInDashboard", True),
        "includeInSearch": existing_lib.get("includeInSearch", True),
        "manageCollections": existing_lib.get("manageCollections", False),
        "manageReadingLists": existing_lib.get("manageReadingLists", False),
        "allowScrobbling": existing_lib.get("allowScrobbling", False),
        "allowMetadataMatching": existing_lib.get("allowMetadataMatching", False),
        "enableMetadata": existing_lib.get("enableMetadata", True),
        "removePrefixForSortName": existing_lib.get("removePrefixForSortName", True),
        "inheritWebLinksFromFirstChapter": existing_lib.get("inheritWebLinksFromFirstChapter", False),
        "defaultLanguage": existing_lib.get("defaultLanguage") or "",
        "metadataProvider": existing_lib.get("metadataProvider") or METADATA_PROVIDER_HARDCOVER,
        "fileGroupTypes": file_groups,
        "excludePatterns": merged,
    }


def api_request(opener, url, method="GET", body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with opener.open(req, timeout=30) as resp:
            raw = resp.read().decode(errors="replace")
            if not raw:
                return resp.status, None
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, raw
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace").strip()
        raise RuntimeError(f"{method} {url} failed with HTTP {exc.code}: {detail[:300]}") from exc


def authenticate(opener, base_url, api_key):
    query = urllib.parse.urlencode({"apiKey": api_key, "pluginName": PLUGIN_NAME})
    status, data = api_request(opener, f"{base_url}/api/Plugin/authenticate?{query}", method="POST")
    if status != 200 or not isinstance(data, dict) or not data.get("token"):
        raise RuntimeError("Kavita authentication failed: unexpected response (no JWT token returned)")
    return data["token"]


def sync_libraries(base_url, api_key, desired, scan_all=False, opener=None):
    if opener is None:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    token = authenticate(opener, base_url, api_key)
    _, existing = api_request(opener, f"{base_url}/api/Library/libraries", token=token)
    by_name = {lib["name"]: lib for lib in (existing or [])}

    created = []
    skipped = []
    updated = []
    scan_ids = []
    scanned = []

    for item in desired:
        name = item["name"]
        folder = item["folder"]
        lib_type = item.get("type", LIBRARY_TYPE_BOOK)
        if name in by_name:
            skipped.append(name)
            update_payload = build_update_payload(by_name[name])
            if update_payload is not None:
                api_request(opener, f"{base_url}/api/Library/update", method="POST", body=update_payload, token=token)
                updated.append(name)
            if scan_all:
                scan_ids.append(by_name[name]["id"])
                scanned.append(name)
            continue

        payload = build_create_payload(name, folder, lib_type=lib_type)
        _, result = api_request(opener, f"{base_url}/api/Library/create", method="POST", body=payload, token=token)
        created.append(name)
        if isinstance(result, dict) and result.get("id") is not None:
            scan_ids.append(result["id"])
            scanned.append(name)

    if len(scan_ids) == 1:
        api_request(opener, f"{base_url}/api/Library/scan?libraryId={scan_ids[0]}", method="POST", token=token)
    elif len(scan_ids) > 1:
        api_request(
            opener,
            f"{base_url}/api/Library/scan-multiple",
            method="POST",
            body={"ids": scan_ids, "force": False},
            token=token,
        )

    return {"created": created, "skipped": skipped, "updated": updated, "scanned": scanned}


def main():
    env = parse_env(ROOT / ".env")
    base_url = resolve_url(ROOT, os.getenv("SETUP_URL"))
    key_file = os.getenv("SETUP_API_KEY_FILE") or str(DEFAULT_KEY_FILE)
    books_dir = os.getenv("SETUP_BOOKS_DIR") or env.get("KAVITA_BOOKS_DIR", DEFAULT_BOOKS_DIR)
    scan_all = os.getenv("SETUP_SCAN_ALL", "false").lower() in ("1", "true", "yes")
    config_path = ROOT / "libraries.json"

    api_key = read_api_key(key_file)
    desired = discover_libraries(books_dir, config_path=config_path)
    summary = sync_libraries(base_url, api_key, desired, scan_all=scan_all)

    print(f"Kavita libraries synced at {base_url}:")
    print(f"  Created ({len(summary['created'])}): {', '.join(summary['created']) or 'none'}")
    print(f"  Already existed ({len(summary['skipped'])}): {', '.join(summary['skipped']) or 'none'}")
    print(f"  Updated excludes ({len(summary['updated'])}): {', '.join(summary['updated']) or 'none'}")
    print(f"  Scan triggered ({len(summary['scanned'])}): {', '.join(summary['scanned']) or 'none'}")


if __name__ == "__main__":
    main()
