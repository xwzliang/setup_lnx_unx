"""Install a private OpenCloud with file data on OMV, retaining local credentials."""
import base64
import json
import uuid
import ipaddress
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import subprocess
import time
import urllib.request

ROOT = Path.home() / ".local/share/opencloud"
MOUNT = Path("/mnt/omv")
COMPOSE = ["docker", "compose"]


def run(*cmd, **kwargs):
    subprocess.run(cmd, check=True, **kwargs)


def tls(host, address):
    # The CA private key stays outside both container mounts.
    directory = ROOT / "config/tls"
    directory.mkdir(exist_ok=True)
    ca = directory / "ca.crt"
    key = directory / "server.key"
    cert = directory / "server.crt"
    if not ca.exists():
        if Path("ca.key").exists():
            raise SystemExit("Missing CA certificate. Restore it from backup.")
        run("openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-nodes", "-days", "3650", "-keyout", "ca.key", "-out", ca,
            "-subj", "/CN=OpenCloud private CA", "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    if cert.exists() and key.exists() and subprocess.call(
            ["openssl", "x509", "-noout", "-checkend", "2592000", "-in", cert],
            stdout=subprocess.DEVNULL) == 0:
        return False
    run("openssl", "req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
        "-nodes", "-keyout", key, "-out", "server.csr", "-subj", "/CN=" + host)
    Path("server.ext").write_text(f"subjectAltName=DNS:{host},IP:{address}\n"
                                  "extendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n")
    run("openssl", "x509", "-req", "-days", "365", "-sha256", "-in", "server.csr",
        "-CA", ca, "-CAkey", "ca.key", "-CAcreateserial", "-extfile", "server.ext", "-out", cert)
    return True


def app_token(user, lifetime):
    result = subprocess.check_output(COMPOSE + ["exec", "-T", "opencloud", "opencloud",
                                     "auth-app", "create", "--user-name", user,
                                     "--expiration", lifetime], stderr=subprocess.STDOUT).decode()
    match = re.search(r"^\s*token:\s*(.+)$", result, re.MULTILINE)
    if not match:
        raise SystemExit("Unable to create an app token")
    return match[1].strip()


def api(client, address, host, user, token, path, body=None, method=None):
    auth = base64.b64encode(f"{user}:{token}".encode()).decode()
    req = urllib.request.Request(f"https://{address}:9200{path}", method=method,
        data=json.dumps(body).encode() if body else None,
        headers={"Host": f"{host}:9200", "Content-Type": "application/json",
                 "Authorization": "Basic " + auth, "Depth": "0"})
    with client.open(req, timeout=20) as response:
        return response.read()


def provision(client, address, host):
    admin = app_token("admin", "5m")
    user = "margin-graph"
    password = Path("margin-graph-password")
    if not password.exists():
        value = secrets.token_urlsafe(28) + "1Aa!"
        api(client, address, host, "admin", admin, "/graph/v1.0/users",
            {"displayName": "MarginGraph", "onPremisesSamAccountName": user,
             "mail": "margin-graph@daily.invalid", "accountEnabled": True,
             "passwordProfile": {"password": value}})
        password.write_text(value + "\n")
    token = Path("margin-graph-token")
    if not token.exists():
        token.write_text(app_token(user, "8760h") + "\n")
    volumes = []
    for name, credential in [(user, token.read_text().strip()), ("admin", admin)]:
        me = json.loads(api(client, address, host, name, credential, "/graph/v1.0/me"))
        identifier = str(uuid.UUID(me["id"]))
        api(client, address, host, name, credential, f"/remote.php/dav/files/{name}/", method="PROPFIND")
        relative = f"storage/users/spaces/{identifier[:2]}/{identifier[2:]}/blobs"
        source = MOUNT / "opencloud" / name / "blobs"
        if source.parent.is_symlink() or source.is_symlink():
            raise SystemExit("Refusing symlinked storage")
        source.mkdir(parents=True, exist_ok=True)
        local = Path("data") / relative
        local.mkdir(parents=True, exist_ok=True)
        if any(local.iterdir()):
            raise SystemExit(f"Unexpected local files in {local}. Migrate before binding OMV.")
        volumes.append({"type": "bind", "source": str(source),
                        "target": "/var/lib/opencloud/" + relative,
                        "bind": {"create_host_path": False}})
    Path("compose.override.yaml").write_text(json.dumps({"services": {"opencloud": {"volumes": volumes}}}, indent=2))


def wait_ready(client, address):
    for _ in range(60):
        try:
            with client.open(f"https://{address}:9200/status.php", timeout=3) as response:
                if json.load(response).get("installed"):
                    return
        except OSError:
            pass
        time.sleep(2)
    raise SystemExit(f"Readiness check failed. Inspect docker compose logs in {ROOT}")


def main():
    os.umask(0o077)
    run("mountpoint", "-q", MOUNT)
    run(*COMPOSE, "version")
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chdir(ROOT)
    settings = Path(".env")
    saved = dict(line.split("=", 1) for line in settings.read_text().splitlines()) if settings.exists() else {}
    host = os.getenv("SETUP_HOST") or saved.get("OC_HOST", "localhost")
    address = os.getenv("SETUP_BIND_ADDRESS") or saved.get("OC_ADDRESS", "127.0.0.1")
    ip = ipaddress.IPv4Address(address)
    if not ip.is_private or ip.is_unspecified or ip.is_reserved or ip.is_link_local:
        raise SystemExit("Use a private LAN address or loopback")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,251}", host):
        raise SystemExit("Invalid hostname")
    if saved and (host != saved["OC_HOST"] or address != saved["OC_ADDRESS"]):
        raise SystemExit("Refusing to change the existing OpenCloud URL or binding")
    blobs = MOUNT / "opencloud/margin-graph/blobs"
    if any(path.is_symlink() for path in (blobs.parent.parent, blobs.parent, blobs)):
        raise SystemExit("Refusing symlinked storage")
    if not Path("compose.override.yaml").exists() and blobs.exists() and any(blobs.iterdir()):
        raise SystemExit("Existing blobs found. Restore the matching local OpenCloud state.")
    if Path("compose.override.yaml").exists() and not blobs.is_dir():
        raise SystemExit("Missing previously bound OMV storage")
    blobs.mkdir(parents=True, exist_ok=True)
    if not os.access(blobs, os.W_OK):
        raise SystemExit("OMV storage is not writable")
    settings.write_text(f"OC_HOST={host}\nOC_ADDRESS={address}\nOC_UID={os.getuid()}\nOC_GID={os.getgid()}\n")
    shutil.copyfile(Path(__file__).with_name("compose.yaml"), "compose.yaml")
    Path("config").mkdir(exist_ok=True)
    Path("data").mkdir(exist_ok=True)
    renewed = tls(host, address)
    if not Path("config/opencloud.yaml").exists():
        if Path("data/idm").exists():
            raise SystemExit("Restore the missing OpenCloud configuration")
        password = Path("admin-password")
        if not password.exists():
            password.write_text(secrets.token_urlsafe(32) + "\n")
        run(*COMPOSE, "run", "--rm", "-T", "-e", "IDM_ADMIN_PASSWORD",
            "opencloud", "init", "--insecure=false", "--quiet",
            env=dict(os.environ, IDM_ADMIN_PASSWORD=password.read_text().strip()))
    run(*COMPOSE, "up", "-d", *(["--force-recreate"] if renewed else []))
    context = ssl.create_default_context(cafile="config/tls/ca.crt")
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
    wait_ready(client, address)
    if not Path("compose.override.yaml").exists():
        provision(client, address, host)
        run(*COMPOSE, "up", "-d")
        wait_ready(client, address)
        token = Path("margin-graph-token").read_text().strip()
        api(client, address, host, "margin-graph", token, "/remote.php/dav/files/margin-graph/margin-graph/", method="MKCOL")
    print(f"OpenCloud ready at https://{host}:9200. Local configuration: {ROOT}")


if __name__ == "__main__":
    main()
