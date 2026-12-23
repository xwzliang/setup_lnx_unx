# MarginGraph Sync (Apache CouchDB 3 + Garage S3)

Self-hosted delta sync and content-addressed blob storage for MarginGraph on
Ubuntu or Debian with Docker Compose v2 and a writable OpenMediaVault share
mounted at `/mnt/omv`.

## Deploy

Preview first, then apply:

```sh
export PATH="$HOME/miniconda3/bin:$PATH"
./setup install margingraph-sync --set HOST=daily.local --set BIND_ADDRESS=192.168.5.100
./setup install margingraph-sync --set HOST=daily.local --set BIND_ADDRESS=192.168.5.100 --apply
```

The recipe pins Apache CouchDB `3.4.3`, Garage S3 `v1.1.0`, and Nginx `1.27-alpine`
by digest. It generates a private CA and leaf TLS certificate for `HOST` and
`BIND_ADDRESS`, serves HTTPS on port `9443` (configurable via `PORT`), creates
the `mg_testing` CouchDB database, configures single-node Garage S3 with bucket
`margingraph-blobs`, and saves a ready-to-import `margingraph-connection.json`
under `~/.local/share/margingraph-sync/`.

Rerunning `./setup install margingraph-sync --apply` preserves credentials and
renews the leaf TLS certificate within 30 days of expiry.

## Routing & Security

- `https://<HOST>:<PORT>/health` — health check
- `https://<HOST>:<PORT>/db/` — Apache CouchDB 3 (HTTP Basic auth, longpoll enabled)
- `https://<HOST>:<PORT>/margingraph-blobs/...` — Garage S3 (AWS SigV4, streaming)

Neither CouchDB (`5984`) nor Garage (`3900`) is exposed outside the internal
Docker network. Verify the TLS leaf SHA-256 fingerprint via SSH:

```sh
openssl x509 -in ~/.local/share/margingraph-sync/config/tls/server.crt -noout -sha256 -fingerprint
```

## Storage & Backup

- **Local SSD (`~/.local/share/margingraph-sync/`)**: CouchDB databases, Garage
  SQLite metadata, TLS keys, and `.env`.
- **OMV NAS (`/mnt/omv/margingraph-sync/blobs`)**: Garage S3 immutable PDF, EPUB,
  media, and highlight-image blobs (`create_host_path: false` so a missing mount
  fails safely).

Create a consistent metadata snapshot on OMV:

```sh
./setup run margingraph-sync --recipe backup --apply
```
