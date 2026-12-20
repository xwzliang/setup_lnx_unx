#!/usr/bin/env bash
set -euo pipefail

. /etc/os-release
if [[ $(dpkg --print-architecture) != amd64 ]]; then
    echo 'This Azure Functions Core Tools recipe requires Ubuntu amd64.' >&2
    exit 1
fi

tmp=$(mktemp -d)
trap 'rm -f "$tmp/packages-microsoft-prod.deb"; rmdir "$tmp"' EXIT
wget -qO "$tmp/packages-microsoft-prod.deb" \
    "https://packages.microsoft.com/config/ubuntu/${VERSION_ID}/packages-microsoft-prod.deb"
sudo dpkg -i "$tmp/packages-microsoft-prod.deb"
sudo apt-get update
sudo apt-get install azure-functions-core-tools-4
