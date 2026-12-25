# Install Kavita with Docker Compose

Deploy [Kareadita/Kavita](https://github.com/Kareadita/Kavita) as a self-hosted
EPUB and PDF reading server on Ubuntu or Debian using Docker Engine with Compose
v2.

## Deploy

Preview first, then apply:

```sh
./setup install kavita --set BIND_ADDRESS=192.168.5.100 --set BOOKS_DIR=/mnt/omv/books
./setup install kavita --set BIND_ADDRESS=192.168.5.100 --set BOOKS_DIR=/mnt/omv/books --apply
```

Defaults on first install:

- `BIND_ADDRESS`: `127.0.0.1` (must be a private IPv4 address or loopback)
- `PORT`: `5000`
- `BOOKS_DIR`: `/mnt/omv/books` (mounted read-only at `/books` with `create_host_path: false`)
- `TZ`: detected host timezone (falls back to `UTC`)

Configuration and Kavita data (SQLite database, covers, caches, backups) live
under `~/.local/share/kavita/`. Rerunning the recipe preserves the saved `.env`
values and refuses to silently change the bind address, port, or books
directory.

The recipe pins `ghcr.io/kareadita/kavita:0.9.2` by digest.

## Prerequisites

- Ubuntu or Debian with Docker Engine and Docker Compose v2
- `mountpoint` utility (checked when `BOOKS_DIR` is inside `/mnt/omv`)
- Writable config directory at `~/.local/share/kavita` and readable `BOOKS_DIR`
- When `BOOKS_DIR` is under `/mnt/omv`, the OMV share must be mounted first

## First-Run Onboarding & Libraries

1. Open `http://<BIND_ADDRESS>:<PORT>` in a browser and register the admin
   account.
2. Under **Admin Settings → Libraries**, create **Book** libraries pointing to
   the category folders inside `/books` (never add loose files directly at a
   library root):

   | Library | Container folder |
   | --- | --- |
   | Creativity | `/books/Creativity` |
   | Health | `/books/Health` |
   | Papers | `/books/Papers` |
   | Self-Development | `/books/Self-Development` |
   | Social Science | `/books/Social Science` |
   | Story | `/books/Story` |
   | Trading | `/books/Trading` |

   Keep all non-identical formats and alternate editions together inside
   `<Library>/<Title>/` using the naming convention
   `<Title> - <Author> (<Year>).<ext>` (omitting `(<Year>)` when unavailable).
   Kavita displays an `EPUB`/`PDF` format badge on each card and supports
   filtering by format (reading progress is tracked separately per format).
   Byte-identical duplicates are skipped during inbox triage.

## Persistent Library Management (API Key)

To manage Kavita libraries repeatedly without sharing your password or storing
secrets in Git, save a Kavita **Auth Key** (**User Settings → Manage Auth Keys**)
to `~/.local/share/kavita/api.key` with mode `0600`:

```sh
install -d -m 700 ~/.local/share/kavita
bash -c 'umask 077 && read -rsp "Kavita Auth Key: " k && printf "%s\n" "$k" > ~/.local/share/kavita/api.key && echo'
```

Then preview and run `sync-libraries` to create any missing **Book** libraries
matching top-level folders under `BOOKS_DIR` (skipping `_archive` and
dot-prefixed entries) and trigger initial scans:

```sh
./setup run kavita --recipe sync-libraries
./setup run kavita --recipe sync-libraries --apply
```

Add `--set SCAN_ALL=true` to also rescan libraries that already exist. Create
`~/.local/share/kavita/libraries.json` if you want to override auto-discovery
with an explicit list of `{"name", "folder", "type"}` entries.

## Inbox Workflow

Drop unsorted new books into the root inbox or into a specific library's inbox:

- `/mnt/omv/books/_inbox/` — unsorted books (choose the library during triage)
- `/mnt/omv/books/<Library>/_inbox/` — books already assigned to `<Library>`

`sync-libraries` excludes `_inbox`, `_inbox/**`, `**/_inbox`, and `**/_inbox/**`
(plus `._*` and `.DS_Store`) on every Kavita library so unorganized files are
ignored until they are placed.

Create missing `_inbox/` folders or generate a read-only triage report:

```sh
./setup run kavita --recipe inbox --set MODE=init --apply
./setup run kavita --recipe inbox --set MODE=list --apply
./setup run kavita --recipe inbox --set MODE=list --set FORMAT=json --apply
```

## Clean macOS Sidecar Files

Preview and remove `._*` AppleDouble and `.DS_Store` files written by macOS
Finder over SMB:

```sh
./setup run kavita --recipe clean-junk --set BOOKS_DIR=/mnt/omv/books
./setup run kavita --recipe clean-junk --set BOOKS_DIR=/mnt/omv/books --apply
```

## Maintenance

```sh
cd ~/.local/share/kavita
docker compose ps
docker compose logs --tail=100 kavita
```

Before upgrading the pinned image tag and digest in
`packages/kavita/scripts/compose.yaml`, back up `~/.local/share/kavita/config`
and review the [Kavita release notes](https://github.com/Kareadita/Kavita/releases).
Rerun `./setup install kavita --apply` to deploy the updated pin.
