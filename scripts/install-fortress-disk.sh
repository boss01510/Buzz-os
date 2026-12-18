#!/usr/bin/env bash
set -euo pipefail

# Phase F4: Install Buzz OS Fortress Edition onto a target block device using
# the repart.d partition layout (ESP + A/B dm-verity EROFS root + LUKS2 Btrfs state)
# and shim -> systemd-boot (MOK) -> signed UKI.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
if [[ -f "${ROOT_DIR}/config/os.env" ]]; then
    # shellcheck source=../config/os.env
    source "${ROOT_DIR}/config/os.env"
fi
SLOT_SIZE_GB="${SLOT_SIZE_GB:-6}"

TARGET_DEV=""
ROOT_IMG=""
VERITY_IMG=""
ESP_TAR=""
VAR_SEED_TAR=""
LUKS_KEY_FILE=""
RECOVERY_KEY_OUT=""
DRY_RUN=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --device) TARGET_DEV="${2:?--device requires a block device}"; shift 2 ;;
        --root-img) ROOT_IMG="${2:?--root-img requires a file}"; shift 2 ;;
        --verity-img) VERITY_IMG="${2:?--verity-img requires a file}"; shift 2 ;;
        --esp-tar) ESP_TAR="${2:?--esp-tar requires a tar}"; shift 2 ;;
        --var-seed) VAR_SEED_TAR="${2:?--var-seed requires a tar}"; shift 2 ;;
        --luks-key-file) LUKS_KEY_FILE="${2:?--luks-key-file requires a file}"; shift 2 ;;
        --recovery-key-out) RECOVERY_KEY_OUT="${2:?--recovery-key-out requires a path}"; shift 2 ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help)
            echo "Usage: $0 --device DEV --root-img EROFS --verity-img VERITY --esp-tar TAR --luks-key-file FILE [--var-seed TAR] [--recovery-key-out PATH] [--dry-run]"
            exit 0
            ;;
        *) echo "[ERROR] Unknown option: $1" >&2; exit 2 ;;
    esac
done

for req in TARGET_DEV ROOT_IMG VERITY_IMG ESP_TAR LUKS_KEY_FILE; do
    if [[ -z "${!req}" ]]; then
        echo "[ERROR] Missing required argument for ${req}" >&2
        exit 2
    fi
done

part_path() {
    local dev="$1" num="$2"
    if [[ "${dev}" =~ [0-9]$ ]]; then
        echo "${dev}p${num}"
    else
        echo "${dev}${num}"
    fi
}

if (( DRY_RUN == 1 )); then
    echo "DRY-RUN: partition ${TARGET_DEV} (BUZZ_ESP=512M, buzz-root-a=${SLOT_SIZE_GB}G, buzz-verity-a=128M, buzz-root-b=${SLOT_SIZE_GB}G, buzz-verity-b=128M, buzz-state=rest)"
    echo "DRY-RUN: dd ${ROOT_IMG} -> $(part_path "${TARGET_DEV}" 2)"
    echo "DRY-RUN: dd ${VERITY_IMG} -> $(part_path "${TARGET_DEV}" 3)"
    echo "DRY-RUN: luksFormat + recovery-key + btrfs subvolumes (@var,@home,@domains,@snapshots) -> $(part_path "${TARGET_DEV}" 6)"
    echo "DRY-RUN: mkfs.vfat + unpack ${ESP_TAR} -> $(part_path "${TARGET_DEV}" 1)"
    exit 0
fi

if [[ "$(id -u)" -ne 0 ]]; then
    echo "[ERROR] Must run as root to partition and format ${TARGET_DEV}." >&2
    exit 1
fi

for tool in sfdisk mkfs.vfat dd cryptsetup systemd-cryptenroll mkfs.btrfs btrfs tar udevadm; do
    if ! command -v "${tool}" >/dev/null 2>&1; then
        echo "[ERROR] Missing required tool: ${tool}" >&2
        exit 1
    fi
done

echo "[install-fortress-disk] Partitioning ${TARGET_DEV} per config/repart.d layout..."
# GPT partition types follow Discoverable Partitions Specification (x86-64 root/verity).
sfdisk --wipe always --wipe-partitions always "${TARGET_DEV}" <<EOF
label: gpt
size=512M, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="BUZZ_ESP"
size=${SLOT_SIZE_GB}G, type=4F68BCE3-E8CD-4DB1-96E7-FBCAF984B709, name="buzz-root-a", attrs="60"
size=128M, type=2C7357ED-EBD2-46D9-AEC1-23D437EC2BF5, name="buzz-verity-a", attrs="60"
size=${SLOT_SIZE_GB}G, type=4F68BCE3-E8CD-4DB1-96E7-FBCAF984B709, name="buzz-root-b", attrs="60"
size=128M, type=2C7357ED-EBD2-46D9-AEC1-23D437EC2BF5, name="buzz-verity-b", attrs="60"
type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="buzz-state"
EOF

if command -v partprobe >/dev/null 2>&1; then
    partprobe "${TARGET_DEV}" >/dev/null 2>&1 || true
elif command -v blockdev >/dev/null 2>&1; then
    blockdev --rereadpt "${TARGET_DEV}" >/dev/null 2>&1 || true
fi
udevadm trigger --subsystem-match=block >/dev/null 2>&1 || true
udevadm settle --timeout=10

P_ESP="$(part_path "${TARGET_DEV}" 1)"
P_ROOT_A="$(part_path "${TARGET_DEV}" 2)"
P_VERITY_A="$(part_path "${TARGET_DEV}" 3)"
P_STATE="$(part_path "${TARGET_DEV}" 6)"

echo "[install-fortress-disk] Formatting ESP (${P_ESP}) and extracting signed UKI chain..."
mkfs.vfat -F 32 -n BUZZ_ESP "${P_ESP}" >/dev/null
MNT_ESP="$(mktemp -d /tmp/buzz-esp.XXXXXX)"
mount "${P_ESP}" "${MNT_ESP}"
tar -xf "${ESP_TAR}" -C "${MNT_ESP}"
umount "${MNT_ESP}"
rmdir "${MNT_ESP}"

echo "[install-fortress-disk] Writing verified EROFS root (${P_ROOT_A}) + dm-verity (${P_VERITY_A})..."
dd if="${ROOT_IMG}" of="${P_ROOT_A}" bs=4M conv=fsync status=none
dd if="${VERITY_IMG}" of="${P_VERITY_A}" bs=4M conv=fsync status=none

echo "[install-fortress-disk] Formatting LUKS2 state volume (${P_STATE})..."
cryptsetup luksFormat --type luks2 --batch-mode --pbkdf argon2id \
    --label buzz-state "${P_STATE}" "${LUKS_KEY_FILE}"

# Mandatory offline recovery key slot before TPM2 enrollment (FD8).
REC_KEY="$(systemd-cryptenroll --recovery-key --unlock-key-file="${LUKS_KEY_FILE}" "${P_STATE}")"
if [[ -n "${RECOVERY_KEY_OUT}" ]]; then
    printf '%s\n' "${REC_KEY}" > "${RECOVERY_KEY_OUT}"
    chmod 600 "${RECOVERY_KEY_OUT}"
fi

cryptsetup open --key-file "${LUKS_KEY_FILE}" "${P_STATE}" buzz-state-install
mkfs.btrfs -f -L buzz-state /dev/mapper/buzz-state-install >/dev/null

MNT_STATE="$(mktemp -d /tmp/buzz-state.XXXXXX)"
mount /dev/mapper/buzz-state-install "${MNT_STATE}"
for subvol in @var @home @domains @snapshots; do
    btrfs subvolume create "${MNT_STATE}/${subvol}" >/dev/null
done
mkdir -p "${MNT_STATE}/@var/lib/buzz/domains" "${MNT_STATE}/@var/lib/buzz/session"
btrfs subvolume create "${MNT_STATE}/@var/.snapshots" >/dev/null
btrfs subvolume create "${MNT_STATE}/@home/.snapshots" >/dev/null
btrfs subvolume create "${MNT_STATE}/@domains/.snapshots" >/dev/null
chmod 750 "${MNT_STATE}/@var/.snapshots" "${MNT_STATE}/@home/.snapshots" "${MNT_STATE}/@domains/.snapshots"

if [[ -n "${VAR_SEED_TAR}" && -f "${VAR_SEED_TAR}" ]]; then
    tar -xf "${VAR_SEED_TAR}" -C "${MNT_STATE}/@var"
fi

umount "${MNT_STATE}"
rmdir "${MNT_STATE}"
cryptsetup close buzz-state-install
sync
echo "[install-fortress-disk] Installation complete on ${TARGET_DEV}."
