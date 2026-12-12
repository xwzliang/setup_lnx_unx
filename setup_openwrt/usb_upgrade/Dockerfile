FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential ca-certificates curl file gawk gettext git libncurses-dev \
    libssl-dev python3 python3-yaml rsync unzip wget xsltproc zlib1g-dev zstd \
    e2fsprogs fdisk qemu-system-x86 qemu-utils openssh-client socat \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /work
