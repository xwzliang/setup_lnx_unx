# OpenCloud for MarginGraph

Use Ubuntu or Debian, Python 3.9+, OpenSSL, Docker with Compose v2, and a
writable share mounted at `/mnt/omv`. Run as the regular Docker user. Ensure
that the private IPv4 address is reserved and the hostname resolves on client
devices. The default installation listens on localhost. For daily, run from
the repository root with the existing Miniconda Python on PATH.

```sh
export PATH="$HOME/miniconda3/bin:$PATH"
./setup install opencloud --set HOST=daily.local --set BIND_ADDRESS=192.168.5.100
./setup install opencloud --set HOST=daily.local --set BIND_ADDRESS=192.168.5.100 --apply
```

The recipe pins OpenCloud rolling 9.3.0 by digest. It initializes a private
CA, serves HTTPS on port 9200, creates a regular `margin-graph` account and
generates Compose mounts for that account and admin. The account UUID determines
the two-level space directory in this release. Check these paths before updating.
An existing installation preserves credentials and binding on rerun.
Use `./setup install opencloud --apply` to recheck and renew the server
certificate within 30 days of expiry. Update any client certificate pins on renewal.

## Access

On daily the URL is `https://daily.local:9200`. The private directory
`~/.local/share/opencloud` contains `admin-password`, `margin-graph-password`
and `margin-graph-token` (initial one-year WebDAV token). Use the regular
account and issue separate app tokens in the web UI for additional devices.
Use `config/tls/ca.crt` to verify the service or verify the leaf SHA-256
fingerprint via SSH with
`openssl x509 -in ~/.local/share/opencloud/config/tls/server.crt -noout -sha256 -fingerprint`.
Never distribute the private keys. The DAV folder is
`/remote.php/dav/files/margin-graph/margin-graph/`.

## Storage and recovery

The files are stored as OpenCloud blobs under
`/mnt/omv/opencloud/margin-graph/blobs` and `/mnt/omv/opencloud/admin/blobs`.
Access them through WebDAV. Do not rearrange the blobs or edit them over SMB.
Additional accounts and project spaces need their own mounts before use.
Metadata, indexes, identity data, temporary uploads, TLS and the generated
Compose override stay on local Linux storage. CIFS cannot be assumed to
support the metadata operations. Keep the OMV mount available before Docker
starts. Compose refuses to create missing bind sources. After a mount outage,
restore the share, then rerun the installation recipe.

Stop the service before backing up or restoring both storage trees together.
Keep private state protected and use a consistent backup of both trees.
An OMV-only backup lacks the metadata needed to recover original filenames.
