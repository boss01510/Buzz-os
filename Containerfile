# Rootless Build Container for Buzz OS Fortress Edition
# F0/F1: pin UBUNTU_BASE_IMAGE by digest for release builds, e.g.
#   --build-arg UBUNTU_BASE_IMAGE=ubuntu:26.04@sha256:<digest>
ARG UBUNTU_BASE_IMAGE=ubuntu:26.04
FROM ${UBUNTU_BASE_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    mmdebstrap \
    dpkg-dev \
    debhelper \
    aptly \
    squashfs-tools \
    cryptsetup-bin \
    xorriso \
    btrfs-progs \
    dosfstools \
    mtools \
    grub-pc-bin \
    grub-efi-amd64-bin \
    grub2-common \
    shim-signed \
    systemd-ukify \
    systemd-boot-efi \
    systemd-boot-tools \
    sbsigntool \
    mokutil \
    tpm2-tools \
    swtpm \
    swtpm-tools \
    erofs-utils \
    nftables \
    qemu-utils \
    ovmf \
    python3 \
    python3-gi \
    python3-tuf \
    python3-apt \
    python3-pytest \
    shellcheck \
    clang \
    llvm \
    bpftool \
    gpg \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
