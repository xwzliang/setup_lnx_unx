#!/bin/sh
# Run inside the tooling container with a private workspace mounted at /work.
set -eu
umask 077
cd /work
echo 'b9b290f5ef60a22bccd5bdca9c1e7523b8fc84e60462afbf550e20db94acf2c6  imagebuilder.tar.zst' | sha256sum -c -
echo 'f7ebbd43f9be15c5e6df26e5d0c03d50d0bb8f7fa4cc0d2c2bf048b08c0b155b  luci-app-openclash-0.48.002.apk' | sha256sum -c -
builder=immortalwrt-imagebuilder-25.12.2-x86-64.Linux-x86_64
test -d "$builder" || tar --zstd -xf imagebuilder.tar.zst
python3 automation/render.py current-config.tar.gz files state
cp luci-app-openclash-0.48.002.apk "$builder/packages/"
cd "$builder"
# Only the required squashfs disk image: avoid materializing many large VM
# formats and an ext4 duplicate on a small or virtualized build machine.
sed -i -E '/^CONFIG_(ISO|QCOW2|VDI|VMDK|VHDX)_IMAGES=y$/s/=y/=n/; /^CONFIG_TARGET_ROOTFS_EXT4FS=y$/s/=y/=n/' .config
# ImageBuilder requires 022; the workspace itself remains private (0700).
umask 022
make image PROFILE=generic ROOTFS_PARTSIZE=1024 FILES=/work/files \
    PACKAGES='-dnsmasq -automount dnsmasq-full luci-app-openclash bash curl ca-bundle ip-full ruby ruby-yaml ruby-digest kmod-tun kmod-inet-diag unzip kmod-nft-tproxy luci-compat luci luci-base block-mount kmod-fs-ext4 kmod-usb-storage kmod-usb-storage-uas e2fsprogs kmod-wireguard wireguard-tools luci-proto-wireguard openssh-sftp-server'
umask 077
cp bin/targets/x86/64/immortalwrt-25.12.2-x86-64-generic-squashfs-combined.img.gz /work/candidate-base.img.gz
sha256sum /work/candidate-base.img.gz > /work/candidate-base.sha256
