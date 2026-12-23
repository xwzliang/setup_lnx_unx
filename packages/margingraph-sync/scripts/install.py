"""Deploy Apache CouchDB 3 + Garage S3 behind private HTTPS for MarginGraph."""

import base64
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import subprocess
import time
import urllib.error
import urllib.request

ROOT = Path.home() / ".local/share/margingraph-sync"
MOUNT = Path("/mnt/omv")
BUCKET = "margingraph-blobs"
S3_REGION = "garage"
COMPOSE = ["docker", "compose"]


def run(*cmd, **kwargs):
    return subprocess.run(cmd, check=True, **kwargs)


def capture(*cmd, **kwargs):
    return subprocess.check_output(cmd, stderr=subprocess.STDOUT, **kwargs).decode()


def validate_network(host, address, port):
    ip = ipaddress.IPv4Address(address)
    if not ip.is_private or ip.is_unspecified or ip.is_reserved or ip.is_link_local:
        raise ValueError("Use a private LAN address or loopback")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,251}", host):
        raise ValueError("Invalid hostname")
    port_num = int(port)
    if not (1024 <= port_num <= 65535):
        raise ValueError("Port must be between 1024 and 65535")
    return host, str(ip), str(port_num)


def prepare_storage(mount=MOUNT, root=ROOT):
    if not mount.is_mount():
        raise ValueError(f"Mount the OMV share at {mount} before deploying.")
    blobs = mount / "margingraph-sync" / "blobs"
    backups = mount / "margingraph-sync" / "backups"
    for path in (mount, blobs.parent, blobs, backups):
        if path.is_symlink():
            raise ValueError(f"Refusing symlinked storage: {path}")
    blobs.mkdir(parents=True, exist_ok=True)
    backups.mkdir(parents=True, exist_ok=True)
    probe = blobs / f".write-probe-{os.getpid()}-{secrets.token_hex(4)}"
    try:
        probe.write_text("ok")
        probe.unlink()
    except OSError as exc:
        raise ValueError(f"OMV storage {blobs} is not writable: {exc}") from exc
    for rel in ("config/tls", "couchdb/data", "garage/meta"):
        (root / rel).mkdir(parents=True, exist_ok=True)
    return blobs


def render_garage_toml(rpc_secret):
    return (
        "metadata_dir = \"/var/lib/garage/meta\"\n"
        "data_dir = \"/var/lib/garage/data\"\n"
        "db_engine = \"sqlite\"\n"
        "replication_factor = 1\n\n"
        "rpc_bind_addr = \"[::]:3901\"\n"
        "rpc_public_addr = \"127.0.0.1:3901\"\n"
        f"rpc_secret = \"{rpc_secret}\"\n\n"
        "[s3_api]\n"
        f"s3_region = \"{S3_REGION}\"\n"
        "api_bind_addr = \"[::]:3900\"\n"
        "root_domain = \".s3.garage.localhost\"\n\n"
        "[admin]\n"
        "api_bind_addr = \"127.0.0.1:3903\"\n"
    )


def configure_env(root, host_override=None, address_override=None, port_override=None):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    env_path = root / ".env"
    saved = {}
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                saved[key] = value
    elif (root / "couchdb/data").exists() and any((root / "couchdb/data").iterdir()):
        raise ValueError("Existing CouchDB data found without .env. Restore configuration first.")

    host = host_override or saved.get("MG_HOST", "localhost")
    address = address_override or saved.get("MG_ADDRESS", "127.0.0.1")
    port = port_override or saved.get("MG_PORT", "9443")
    host, address, port = validate_network(host, address, port)

    if saved and (
        host != saved.get("MG_HOST")
        or address != saved.get("MG_ADDRESS")
        or port != saved.get("MG_PORT")
    ):
        raise ValueError("Refusing to change the existing MarginGraph Sync URL or binding")

    admin_password = saved.get("COUCHDB_ADMIN_PASSWORD") or secrets.token_urlsafe(32)
    rpc_secret = saved.get("GARAGE_RPC_SECRET") or secrets.token_hex(32)
    uid = str(os.getuid())
    gid = str(os.getgid())

    lines = [
        f"MG_HOST={host}",
        f"MG_ADDRESS={address}",
        f"MG_PORT={port}",
        f"MG_UID={uid}",
        f"MG_GID={gid}",
        f"COUCHDB_ADMIN_PASSWORD={admin_password}",
        f"GARAGE_RPC_SECRET={rpc_secret}",
    ]
    env_path.write_text("\n".join(lines) + "\n")
    os.chmod(env_path, 0o600)

    garage_cfg = root / "config/garage.toml"
    garage_cfg.parent.mkdir(parents=True, exist_ok=True)
    garage_cfg.write_text(render_garage_toml(rpc_secret))
    os.chmod(garage_cfg, 0o600)

    return {
        "host": host,
        "address": address,
        "port": port,
        "admin_password": admin_password,
        "rpc_secret": rpc_secret,
    }


def tls(root, host, address):
    tls_dir = root / "config/tls"
    tls_dir.mkdir(parents=True, exist_ok=True)
    ca_crt = tls_dir / "ca.crt"
    ca_key = root / "ca.key"
    srv_key = tls_dir / "server.key"
    srv_crt = tls_dir / "server.crt"
    if not ca_crt.exists():
        if ca_key.exists():
            raise SystemExit("Missing CA certificate. Restore it from backup.")
        run(
            "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-nodes", "-days", "3650", "-keyout", str(ca_key), "-out", str(ca_crt),
            "-subj", "/CN=MarginGraph Sync Private CA",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        )
        os.chmod(ca_key, 0o600)
    if srv_crt.exists() and srv_key.exists() and subprocess.call(
        ["openssl", "x509", "-noout", "-checkend", "2592000", "-in", str(srv_crt)],
        stdout=subprocess.DEVNULL,
    ) == 0:
        return False
    csr = root / "server.csr"
    ext = root / "server.ext"
    run(
        "openssl", "req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
        "-nodes", "-keyout", str(srv_key), "-out", str(csr), "-subj", "/CN=" + host,
    )
    os.chmod(srv_key, 0o600)
    ext.write_text(
        f"subjectAltName=DNS:{host},IP:{address}\n"
        "extendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n"
    )
    run(
        "openssl", "x509", "-req", "-days", "365", "-sha256",
        "-in", str(csr), "-CA", str(ca_crt), "-CAkey", str(ca_key),
        "-CAcreateserial", "-extfile", str(ext), "-out", str(srv_crt),
    )
    # Nginx worker runs as non-root inside alpine image; allow group/world read on cert/key inside 0700 root dir.
    os.chmod(srv_crt, 0o644)
    os.chmod(srv_key, 0o644)
    return True


def leaf_fingerprint(cert_path):
    out = capture("openssl", "x509", "-in", str(cert_path), "-noout", "-sha256", "-fingerprint")
    match = re.search(r"Fingerprint=([0-9A-Fa-f:]+)", out)
    if not match:
        raise SystemExit("Unable to read TLS certificate fingerprint")
    return match.group(1).replace(":", "").lower()


def couch_api(client, address, port, host, user, password, path, body=None, method="GET"):
    auth = base64.b64encode(f"{user}:{password}".encode()).decode()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"https://{address}:{port}/db{path}",
        data=data,
        method=method,
        headers={
            "Host": f"{host}:{port}",
            "Authorization": "Basic " + auth,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with client.open(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode(errors="replace")
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            parsed = {"raw": payload}
        return exc.code, parsed


def wait_ready(client, address, port, host, admin_password):
    for _ in range(60):
        try:
            status, body = couch_api(client, address, port, host, "admin", admin_password, "/_up")
            if status == 200 and body.get("status") == "ok":
                return
        except OSError:
            pass
        time.sleep(1.5)
    raise SystemExit(f"CouchDB readiness check failed. Inspect docker compose logs in {ROOT}")


def provision_couchdb(client, address, port, host, admin_password):
    for db_name in ("_users", "_replicator", "_global_changes", "mg_testing"):
        status, body = couch_api(client, address, port, host, "admin", admin_password, f"/{db_name}", method="PUT")
        if status not in (200, 201, 202, 412):
            raise SystemExit(f"Failed creating CouchDB database {db_name}: {status} {body}")


def parse_garage_node_id(status_output):
    for line in status_output.splitlines():
        match = re.match(r"^\s*([0-9a-f]{16,64})\s+", line)
        if match:
            return match.group(1)
    raise ValueError(f"Could not parse Garage node ID from:\n{status_output}")


def parse_garage_key(output):
    key_id = re.search(r"Key ID:\s*(\S+)", output)
    secret = re.search(r"Secret key:\s*(\S+)", output)
    if not key_id or not secret:
        raise ValueError(f"Could not parse Garage key from:\n{output}")
    return key_id.group(1), secret.group(1)


def garage_exec(*args):
    return capture(*COMPOSE, "exec", "-T", "garage", "/garage", *args)


def provision_garage(root):
    status_out = ""
    for _ in range(30):
        try:
            status_out = garage_exec("status")
            if "HEALTHY NODES" in status_out:
                break
        except subprocess.CalledProcessError:
            pass
        time.sleep(1.5)
    node_id = parse_garage_node_id(status_out)
    layout_out = garage_exec("layout", "show")
    if "No nodes currently have a role" in layout_out or node_id[:16] not in layout_out:
        garage_exec("layout", "assign", "-z", "dc1", "-c", "2T", node_id)
        match = re.search(r"Current cluster layout version:\s*(\d+)", layout_out)
        next_version = str((int(match.group(1)) if match else 0) + 1)
        garage_exec("layout", "apply", "--version", next_version)

    buckets_out = garage_exec("bucket", "list")
    if BUCKET not in buckets_out:
        garage_exec("bucket", "create", BUCKET)

    cred_path = root / "garage-s3-credentials.json"
    if cred_path.exists():
        creds = json.loads(cred_path.read_text())
        key_id = creds["accessKeyId"]
        secret_key = creds["secretAccessKey"]
    else:
        keys_out = garage_exec("key", "list")
        if "margingraph" in keys_out:
            info_out = garage_exec("key", "info", "--show-secret", "margingraph")
            key_id, secret_key = parse_garage_key(info_out)
        else:
            created = garage_exec("key", "create", "margingraph")
            key_id, secret_key = parse_garage_key(created)
        cred_path.write_text(json.dumps({
            "accessKeyId": key_id,
            "secretAccessKey": secret_key,
            "bucket": BUCKET,
            "region": S3_REGION,
        }, indent=2) + "\n")
        os.chmod(cred_path, 0o600)

    garage_exec("bucket", "allow", "--read", "--write", "--owner", BUCKET, "--key", key_id)
    return key_id, secret_key


def main():
    os.umask(0o077)
    run("mountpoint", "-q", str(MOUNT))
    run(*COMPOSE, "version")
    prepare_storage(MOUNT, ROOT)
    cfg = configure_env(
        ROOT,
        host_override=os.getenv("SETUP_HOST"),
        address_override=os.getenv("SETUP_BIND_ADDRESS"),
        port_override=os.getenv("SETUP_PORT"),
    )
    script_dir = Path(__file__).resolve().parent
    shutil.copyfile(script_dir / "compose.yaml", ROOT / "compose.yaml")
    shutil.copyfile(script_dir / "nginx.conf", ROOT / "config/nginx.conf")
    shutil.copyfile(script_dir / "couchdb-local.ini", ROOT / "config/couchdb-local.ini")
    os.chmod(ROOT / "config/nginx.conf", 0o644)
    os.chmod(ROOT / "config/couchdb-local.ini", 0o644)

    os.chdir(ROOT)
    renewed = tls(ROOT, cfg["host"], cfg["address"])
    run(*COMPOSE, "up", "-d", *(["--force-recreate"] if renewed else []))

    ctx = ssl.create_default_context(cafile=str(ROOT / "config/tls/ca.crt"))
    client = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ctx),
    )
    wait_ready(client, cfg["address"], cfg["port"], cfg["host"], cfg["admin_password"])
    provision_couchdb(client, cfg["address"], cfg["port"], cfg["host"], cfg["admin_password"])
    s3_key, s3_secret = provision_garage(ROOT)
    fingerprint = leaf_fingerprint(ROOT / "config/tls/server.crt")

    connection = {
        "backend": "couchS3",
        "folder": f"https://{cfg['host']}:{cfg['port']}",
        "username": "admin",
        "token": cfg["admin_password"],
        "s3AccessKey": s3_key,
        "s3SecretKey": s3_secret,
        "s3Bucket": BUCKET,
        "s3Region": S3_REGION,
        "fingerprint": fingerprint,
    }
    conn_path = ROOT / "margingraph-connection.json"
    conn_path.write_text(json.dumps(connection, indent=2) + "\n")
    os.chmod(conn_path, 0o600)

    print(
        f"MarginGraph Sync ready at https://{cfg['host']}:{cfg['port']} "
        f"(CouchDB + Garage S3). Connection file: {conn_path}"
    )


if __name__ == "__main__":
    main()
