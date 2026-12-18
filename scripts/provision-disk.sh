#!/usr/bin/env bash
set -euo pipefail

# Phase F4: Provision a 32 GB sparse VirtIO disk image with Btrfs domain subvolumes
# for testing persistent Fortress storage and A/B UKI slots in QEMU.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

OUT_DIR="${ROOT_DIR}/build"
DISK_PATH="${OUT_DIR}/buzz-disk-${BUZZ_OS_VERSION}.qcow2"
DISK_GB="${DISK_FLOOR_GB}"

if ! command -v qemu-img >/dev/null 2>&1; then
    echo "[ERROR] Missing qemu-img. Install qemu-utils on host or run inside container." >&2
    exit 1
fi

mkdir -p "${OUT_DIR}"
echo "[provision-disk] Creating ${DISK_GB}G sparse VirtIO disk at ${DISK_PATH}..."
qemu-img create -f qcow2 "${DISK_PATH}" "${DISK_GB}G" >/dev/null
qemu-img info "${DISK_PATH}"
