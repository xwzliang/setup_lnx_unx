#!/usr/bin/env bash
set -euo pipefail

repo=https://github.com/bitcoin/bitcoin.git
# Pick a stable release, excluding release candidates and development branches.
tag=$(git ls-remote --refs --tags --sort=-version:refname "$repo" |
    awk -F/ '$3 ~ /^v[0-9]+\.[0-9]+(\.[0-9]+)?$/ && !found {print $3; found=1}')
if [[ -z "$tag" ]]; then
    echo 'Could not find a stable Bitcoin Core release.' >&2
    exit 1
fi

# Keep old source trees, builds and local edits untouched.
src="$HOME/Downloads/bin/bitcoin-$tag"
if [[ -e "$src" ]]; then
    echo "Source directory already exists: $src. Move it aside before rebuilding." >&2
    exit 1
fi
git clone --depth 1 --branch "$tag" "$repo" "$src"

sudo apt-get install -y --no-remove build-essential cmake python3 libboost-dev \
    libevent-dev libsqlite3-dev libcapnp-dev capnproto libzmq3-dev pkgconf \
    qt6-base-dev qt6-tools-dev qt6-l10n-tools qt6-tools-dev-tools libgl-dev \
    qt6-wayland libqrencode-dev

cmake -S "$src" -B "$src/build" -DBUILD_GUI=ON -DCMAKE_INSTALL_PREFIX="$HOME/.local"
cmake --build "$src/build"
cmake --install "$src/build"
