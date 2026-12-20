#!/usr/bin/env bash
set -euo pipefail

. /etc/os-release
if [[ ! ${VERSION_ID:-} =~ ^[0-9]+\.[0-9]+$ ]]; then
    echo 'Cannot determine the Ubuntu release from /etc/os-release.' >&2
    exit 1
fi

if dpkg --compare-versions "$VERSION_ID" le 22.04; then
    # The Jammy PPA publishes Emacs 28 only. Use an existing 27 candidate
    # there, but do not add a repository that cannot supply it.
    if dpkg --compare-versions "$VERSION_ID" lt 22.04; then
        sudo add-apt-repository -y ppa:kelleyk/emacs
    fi
    if LC_ALL=C apt-cache policy emacs27 | grep -E 'Candidate: [0-9]' >/dev/null; then
        sudo apt-get install --no-remove -y emacs27
        exit 0
    fi
fi

prefix="$HOME/.local/opt/emacs-27.2"
bindir="$HOME/.local/bin"
for name in emacs emacsclient; do
    link="$bindir/${name}27"
    if [[ -e "$link" || -L "$link" ]] && [[ $(readlink "$link") != "$prefix/bin/$name" ]]; then
        echo "Refusing to replace $link" >&2
        exit 1
    fi
done

if [[ ! -d "$prefix" ]]; then
    sudo apt-get update
    sudo apt-get install -y --no-remove --no-install-recommends \
        build-essential ca-certificates curl xz-utils libgtk-3-dev libgnutls28-dev \
        libncurses-dev libxpm-dev libjpeg-dev libtiff-dev libgif-dev libpng-dev \
        libxml2-dev libjansson-dev libharfbuzz-dev libdbus-1-dev libacl1-dev zlib1g-dev

    mkdir -p "$HOME/.local/opt"
    work=$(mktemp -d "$HOME/.local/opt/.emacs-build.XXXXXXXX")
    trap 'rm -rf -- "$work"' EXIT
    cd "$work"
    curl -fL --retry 3 -o emacs-27.2.tar.xz https://ftp.gnu.org/gnu/emacs/emacs-27.2.tar.xz
    echo 'b4a7cc4e78e63f378624e0919215b910af5bb2a0afc819fad298272e9f40c1b9  emacs-27.2.tar.xz' | sha256sum -c -
    tar -xf emacs-27.2.tar.xz
    cd emacs-27.2

    # glibc 2.34 made SIGSTKSZ dynamic. Use an aligned 64 KiB alternate
    # signal stack as in the Emacs 27.2 build instructions in BLFS 11.1.
    sed -i '/^static unsigned char sigsegv_stack\[SIGSTKSZ\];$/c\static max_align_t sigsegv_stack[65536 / sizeof (max_align_t)];' src/sysdep.c
    ./configure --prefix="$prefix" --with-x-toolkit=gtk3 --with-gnutls
    make -j4
    make install DESTDIR="$work/stage"
    mv -T "$work/stage$prefix" "$prefix"
fi

"$prefix/bin/emacs" -Q --batch --eval '(unless (equal emacs-version "27.2") (kill-emacs 1))'
mkdir -p "$bindir"
for name in emacs emacsclient; do
    link="$bindir/${name}27"
    if [[ ! -L "$link" ]]; then
        ln -s "$prefix/bin/$name" "$link"
    fi
done
echo "Installed Emacs 27.2 as $bindir/emacs27 and $bindir/emacsclient27"
