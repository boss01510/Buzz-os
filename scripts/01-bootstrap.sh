#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

export SOURCE_DATE_EPOCH
BUILD_DIR="${BUZZ_WORK_DIR:-${ROOT_DIR}/build}"
ROOTFS_DIR="${BUILD_DIR}/rootfs"
PKG_LIST="${ROOT_DIR}/config/packages.list"

if ! command -v mmdebstrap >/dev/null 2>&1; then
    echo "[ERROR] mmdebstrap not found. Run inside buzz-os-builder container (make container)." >&2
    exit 1
fi

read_section_pkgs() {
    local section="$1"
    awk -v sec="[$section]" '
        /^\[/ { in_sec = ($0 == sec); next }
        in_sec && $0 !~ /^[[:space:]]*(#|$)/ { printf "%s,", $1 }
    ' "${PKG_LIST}" | sed 's/,$//'
}

BASE_PKGS="$(read_section_pkgs "base")"
DESKTOP_PKGS="$(read_section_pkgs "desktop-feather")"
FALLBACK_PKGS="$(read_section_pkgs "desktop-fallback")"
INCLUDE_PKGS="${HWE_KERNEL_PKG},${BASE_PKGS},${DESKTOP_PKGS}"
if [[ -n "${FALLBACK_PKGS}" ]]; then
    INCLUDE_PKGS+=",${FALLBACK_PKGS}"
fi

rm -rf "${ROOTFS_DIR}"
mkdir -p "${ROOTFS_DIR}"

SNAPSHOT_STAMP="$(date -u -d "${ARCHIVE_SNAPSHOT_DATE}" +%Y%m%dT%H%M%SZ)"
MIRROR_URL="${BUZZ_APT_MIRROR:-${ARCHIVE_SNAPSHOT_MIRROR}/${SNAPSHOT_STAMP}}"
echo "[01-bootstrap] Bootstrapping ${BASE_SUITE} from ${MIRROR_URL}..."
if [[ "${MIRROR_URL}" == deb\ * ]]; then
    mmdebstrap \
        --variant=minbase \
        --architectures=amd64 \
        --aptopt='APT::Install-Recommends "false"' \
        --setup-hook="mkdir -p \"\$1/etc/apt/preferences.d\" && cp -f \"${ROOT_DIR}/config/apt/preferences\" \"\$1/etc/apt/preferences.d/99buzz-fortress\"" \
        --include="${INCLUDE_PKGS}" \
        --dpkgopt='path-exclude=/usr/share/doc/*' \
        "${MIRROR_URL}" \
        "${ROOTFS_DIR}"
else
    mmdebstrap \
        --variant=minbase \
        --architectures=amd64 \
        --components="main,universe" \
        --aptopt='APT::Install-Recommends "false"' \
        --setup-hook="mkdir -p \"\$1/etc/apt/preferences.d\" && cp -f \"${ROOT_DIR}/config/apt/preferences\" \"\$1/etc/apt/preferences.d/99buzz-fortress\"" \
        --include="${INCLUDE_PKGS}" \
        --dpkgopt='path-exclude=/usr/share/doc/*' \
        "${BASE_SUITE}" \
        "${ROOTFS_DIR}" \
        "${MIRROR_URL}"
fi

cp -f "${ROOT_DIR}/config/apt/preferences" "${ROOTFS_DIR}/etc/apt/preferences.d/99buzz-fortress"
echo "[01-bootstrap] Rootfs created at ${ROOTFS_DIR}"
