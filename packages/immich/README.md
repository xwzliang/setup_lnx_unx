# Install Immich with Docker Compose

On Ubuntu or Debian, use an account that can access the local Docker daemon.
Docker Engine with the Compose v2 plugin must already be installed, and the
OpenMediaVault share must be mounted read-write at `/mnt/omv`.

```sh
./setup install immich --apply
```

The recipe installs [Immich v3.4.2](https://github.com/immich-app/immich/releases/tag/v3.4.2).
It creates `/mnt/omv/photos` on the mounted share and checks it is writable.
Immich stores uploads, thumbnails, transcoded videos, and its scheduled database
dumps there. The live PostgreSQL database uses the local Docker volume
`immich_postgres`. The machine-learning model cache also uses a local volume.

## Create the first admin account

On the Docker host, open `http://127.0.0.1:2283` and choose **Getting Started**.
From another machine, first forward the port over SSH.

```sh
ssh -N -L 2283:127.0.0.1:2283 user@docker-host
```

After creating the admin account, you can publish the port on a specific LAN
address for mobile uploads. Replace the example address with the host's LAN IPv4
address, then use that address on port `2283` in the mobile app.

```sh
./setup install immich --apply --set BIND_ADDRESS=192.168.5.100
```

## Maintenance

The recipe saves `compose.yaml` and the generated database password in `.env`
under `${XDG_CONFIG_HOME:-$HOME/.config}/immich`. Rerunning it keeps the password
and saved bind address. Keep a copy of `.env` with your Immich backups.

Docker caps the server at 8 GiB, machine learning at 5 GiB, and PostgreSQL at
2 GiB. The caps include filesystem cache charged to each container. Each of
these services has zero additional swap allowance. Budget VM memory separately
for Valkey, the guest OS, and any other services.

```sh
cd "${XDG_CONFIG_HOME:-$HOME/.config}/immich"
docker compose ps
docker compose logs --tail=100 immich-server
```

Containers restart with Docker. If the share is unavailable at boot, restore
the mount and rerun `./setup install immich --apply` to bring the stack up.
Before changing the pinned version, read the [upgrade notes](https://docs.immich.app/install/upgrading/)
and back up the database and media. Rerun the recipe to deploy the updated pin.
