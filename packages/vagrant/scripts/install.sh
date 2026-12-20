#!/usr/bin/env bash
set -euo pipefail

if ! LC_ALL=C apt-cache policy vagrant | grep -E "Candidate: [0-9]" >/dev/null; then
    . /etc/os-release
    if [[ -e /etc/apt/sources.list.d/hashicorp.list || -e /etc/apt/sources.list.d/hashicorp.sources ]]; then
        echo 'Check the existing HashiCorp source and refresh APT before retrying.' >&2
        exit 1
    fi
    key=/etc/apt/keyrings/hashicorp.gpg
    tmp=$(mktemp -d)
    trap 'rm -f "$tmp/hashicorp.gpg"; rmdir "$tmp"' EXIT
    curl -fsSL https://apt.releases.hashicorp.com/gpg | gpg --dearmor > "$tmp/hashicorp.gpg"
    sudo install -D -m 0644 "$tmp/hashicorp.gpg" "$key"
    echo "deb [arch=$(dpkg --print-architecture) signed-by=$key] https://apt.releases.hashicorp.com $VERSION_CODENAME main" \
        | sudo tee /etc/apt/sources.list.d/hashicorp.list >/dev/null
    sudo apt-get update
fi
sudo apt-get install --no-remove -y vagrant
