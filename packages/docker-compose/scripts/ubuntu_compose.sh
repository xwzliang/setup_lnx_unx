#!/usr/bin/env bash
set -euo pipefail

if docker compose version >/dev/null 2>&1; then
    echo 'Docker Compose is already available.'
    exit 0
fi
if [[ $(dpkg-query -W -f='${Status}' docker-ce 2>/dev/null) == 'install ok installed' ]]; then
    sudo apt-get install --no-remove -y docker-compose-plugin
else
    sudo apt-get install --no-remove -y docker-compose-v2
fi
