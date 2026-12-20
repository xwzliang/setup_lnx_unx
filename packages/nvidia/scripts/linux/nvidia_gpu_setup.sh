#!/usr/bin/env bash
set -euo pipefail

# A broken driver may just need a reboot after a kernel upgrade.
if command -v nvidia-smi >/dev/null; then
    if ! nvidia-smi -L; then
        echo 'Check the installed driver and reboot if needed before retrying.' >&2
        exit 1
    fi
else
    sudo ubuntu-drivers install --recommended
fi

# Prefer the existing host toolkit, including NVIDIA's versioned installation.
compiler=/usr/local/cuda/bin/nvcc
if [[ ! -x "$compiler" ]]; then
    if ! command -v nvcc >/dev/null; then
        sudo apt-get install -y --no-remove nvidia-cuda-toolkit
    fi
    compiler=nvcc
fi
version=$("$compiler" --version)
if [[ "$version" =~ release[[:space:]]+([0-9]+)\. ]]; then
    cudnn="libcudnn9-cuda-${BASH_REMATCH[1]}"
    if LC_ALL=C apt-cache policy "$cudnn" | grep -E 'Candidate: [0-9]' >/dev/null; then
        sudo apt-get install -y --no-remove "$cudnn"
    else
        echo "Skipping $cudnn. Enable NVIDIA's CUDA repository for this release to install it." >&2
    fi
else
    echo 'Cannot determine the CUDA release from nvcc.' >&2
    exit 1
fi

if ! command -v nvidia-ctk >/dev/null; then
    key=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
    base=https://nvidia.github.io/libnvidia-container
    tmp=$(mktemp -d)
    trap 'rm -f "$tmp/key.gpg"; rmdir "$tmp"' EXIT
    curl -fsSL "$base/gpgkey" | gpg --dearmor > "$tmp/key.gpg"
    sudo install -m 0644 "$tmp/key.gpg" "$key"
    echo "deb [signed-by=$key] $base/stable/deb/\$(ARCH) /" \
        | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list >/dev/null
    sudo apt-get update
    sudo apt-get install -y --no-remove nvidia-container-toolkit
fi

runtime=$(sudo docker info --format '{{if index .Runtimes "nvidia"}}enabled{{end}}')
if [[ "$runtime" != enabled ]]; then
    sudo nvidia-ctk runtime configure --runtime=docker
    sudo systemctl restart docker
fi
