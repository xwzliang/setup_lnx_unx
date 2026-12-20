#!/usr/bin/env bash
set -euo pipefail

for package in docker-ce docker.io; do
    if [[ $(dpkg-query -W -f='${Status}' "$package" 2>/dev/null) == 'install ok installed' ]]; then
        echo "Already installed: $package"
        exit 0
    fi
done
sudo apt-get install --no-remove -y docker.io
