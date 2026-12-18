#!/usr/bin/env bash
set -euo pipefail

# Phase F1 F-BOOT & Reproducibility Verification
# Runs two clean builds in isolated directories and verifies that:
#   1. Both builds produce identical rootfs manifests, verity root hashes, and ISO SHA-256 digests.
#   2. dm-verity verification passes on the clean squashfs and rejects a 1-byte tampered copy.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

OUT_DIR="${BUZZ_OUT_DIR:-${ROOT_DIR}/build}"
CONTAINER_IMAGE="${BUZZ_BUILDER_IMAGE:-localhost/buzz-rootfs-ready}"
ISO_NAME="buzz-os-${BUZZ_OS_VERSION}-${BUZZ_OS_EDITION}-amd64.iso"

# If host lacks veritysetup/grub-mkrescue (e.g. Kali host), re-exec inside builder container.
if [[ -z "${BUZZ_IN_CONTAINER:-}" ]] && ! command -v veritysetup >/dev/null 2>&1; then
    if command -v podman >/dev/null 2>&1 && podman image exists "${CONTAINER_IMAGE}" >/dev/null 2>&1; then
        echo "[reproducible] Running two clean builds inside ${CONTAINER_IMAGE}..."
        exec podman run --rm -e BUZZ_IN_CONTAINER=1 \
            -e "BUZZ_REPRO_BOOTSTRAP=${BUZZ_REPRO_BOOTSTRAP:-0}" \
            -v "${ROOT_DIR}:/workspace" "${CONTAINER_IMAGE}" \
            bash -c "/workspace/scripts/verify-reproducible.sh"
    fi
    echo "[ERROR] veritysetup not found and ${CONTAINER_IMAGE} container unavailable." >&2
    exit 1
fi

for tool in veritysetup mksquashfs grub-mkrescue xorriso mkfs.vfat mcopy sha256sum python3; do
    if ! command -v "${tool}" >/dev/null 2>&1; then
        echo "[ERROR] Missing ${tool}. Run inside buzz-os-builder container." >&2
        exit 1
    fi
done

REPRO_WORK="$(mktemp -d /tmp/buzz-repro.XXXXXX)"
trap 'rm -rf "${REPRO_WORK}"' EXIT

run_clean_build() {
    local idx="$1"
    local work="${REPRO_WORK}/work-${idx}"
    local out="${REPRO_WORK}/out-${idx}"
    mkdir -p "${work}" "${out}"

    echo "[reproducible] === Clean Build ${idx}/2 ==="
    if [[ "${BUZZ_REPRO_BOOTSTRAP:-0}" == "1" || ! -d "/tmp/buzz-work/rootfs/etc" ]]; then
        if [[ -f /tmp/local-apt/Packages.gz && -z "${BUZZ_APT_MIRROR:-}" ]]; then
            export BUZZ_APT_MIRROR="deb [trusted=yes] file:///tmp/local-apt ./"
        fi
        BUZZ_WORK_DIR="${work}" BUZZ_OUT_DIR="${out}" "${ROOT_DIR}/scripts/01-bootstrap.sh"
    else
        cp -a /tmp/buzz-work/rootfs "${work}/rootfs"
    fi

    BUZZ_WORK_DIR="${work}" BUZZ_OUT_DIR="${out}" "${ROOT_DIR}/scripts/02-customize.sh"
    BUZZ_WORK_DIR="${work}" BUZZ_OUT_DIR="${out}" "${ROOT_DIR}/scripts/03-build-iso.sh"
}

run_clean_build 1
run_clean_build 2

SQUASH_1="${REPRO_WORK}/work-1/iso/casper/filesystem.squashfs"
VERITY_1="${REPRO_WORK}/work-1/iso/casper/filesystem.verity"
META_1="${REPRO_WORK}/work-1/iso/casper/verity-slot-metadata.txt"
ROOT_HASH_1="$(awk '/^Root hash:/ {print $3}' "${META_1}")"

echo "[F-BOOT] Verifying clean dm-verity root image (${ROOT_HASH_1:0:16}...)..."
veritysetup verify "${SQUASH_1}" "${VERITY_1}" "${ROOT_HASH_1}"
echo "[PASS] Clean dm-verity verification succeeded."

TMP_TAMPER="${REPRO_WORK}/tampered.squashfs"
cp -f "${SQUASH_1}" "${TMP_TAMPER}"
printf '\xff' | dd of="${TMP_TAMPER}" bs=1 seek=4096 count=1 conv=notrunc status=none
if veritysetup verify "${TMP_TAMPER}" "${VERITY_1}" "${ROOT_HASH_1}" >/dev/null 2>&1; then
    echo "[FAIL] F-BOOT: Tampered image was NOT rejected!" >&2
    exit 1
fi
echo "[PASS] F-BOOT: 1-byte tampered root image refused by dm-verity."

python3 "${ROOT_DIR}/scripts/compare_manifests.py" \
    --baseline "${REPRO_WORK}/out-1/rootfs.manifest" \
    --current "${REPRO_WORK}/out-2/rootfs.manifest"

python3 "${ROOT_DIR}/scripts/compare_manifests.py" \
    --baseline "${REPRO_WORK}/work-1/iso/casper/filesystem.roothash" \
    --current "${REPRO_WORK}/work-2/iso/casper/filesystem.roothash"

python3 "${ROOT_DIR}/scripts/compare_manifests.py" \
    --baseline "${REPRO_WORK}/out-1/${ISO_NAME}.sha256" \
    --current "${REPRO_WORK}/out-2/${ISO_NAME}.sha256"

# Persist the verified deterministic artifacts into build/
mkdir -p "${OUT_DIR}/reproducible"
cp -f "${REPRO_WORK}/out-2/rootfs.manifest" "${OUT_DIR}/rootfs.manifest"
cp -f "${REPRO_WORK}/out-2/rootfs.manifest" "${OUT_DIR}/reproducible/rootfs.manifest"
cp -f "${REPRO_WORK}/out-2/${ISO_NAME}.sha256" "${OUT_DIR}/${ISO_NAME}.sha256"
cp -f "${REPRO_WORK}/out-2/${ISO_NAME}.sha256" "${OUT_DIR}/reproducible/iso.sha256"
cp -f "${REPRO_WORK}/out-2/${ISO_NAME}" "${OUT_DIR}/${ISO_NAME}"
echo "[PASS] Two clean builds produced byte-identical ISO, verity roothash, and rootfs manifest."
