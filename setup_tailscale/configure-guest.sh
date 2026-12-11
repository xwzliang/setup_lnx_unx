#!/bin/sh
set -eu
subnet=${1:-192.168.5.0/24}
. /etc/os-release
[ "$ID:$VERSION_CODENAME" = debian:bookworm ]
cloud-init status --wait >/dev/null
export DEBIAN_FRONTEND=noninteractive
if ! command -v tailscale >/dev/null; then
    apt-get -o Acquire::Retries=2 update
    apt-get install -y ca-certificates curl
    repo=https://pkgs.tailscale.com/stable/debian
    curl -fsSL "$repo/bookworm.noarmor.gpg" -o /usr/share/keyrings/tailscale-archive-keyring.gpg
    curl -fsSL "$repo/bookworm.tailscale-keyring.list" -o /etc/apt/sources.list.d/tailscale.list
    apt-get update
    apt-get install -y tailscale
fi
cat >/etc/sysctl.d/99-tailscale-router.conf <<'SYSCTL'
net.ipv4.ip_forward=1
net.ipv6.conf.all.forwarding=1
SYSCTL
sysctl -p /etc/sysctl.d/99-tailscale-router.conf
systemctl enable --now tailscaled
tailscale set --advertise-routes="$subnet" --advertise-exit-node --accept-dns=false
tailscale up --advertise-routes="$subnet" --advertise-exit-node --accept-dns=false
