#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

export SOURCE_DATE_EPOCH

# Optional authenticated live boot: 03-build-iso.sh [--secure-boot]
#   [--mok-key K] [--mok-cert C]   (or BUZZ_ISO_SECURE_BOOT=1)
# Default (no flag) is unchanged: GRUB boots kernel+initrd directly and the
# dm-verity root hash travels in the unsigned grub.cfg (integrity only).
# With --secure-boot the UEFI path becomes shim -> MOK-signed systemd-boot
# -> MOK-signed live UKI, whose signed cmdline carries roothash=, so a
# tampered ISO (squashfs or boot config) is rejected by Secure Boot.
# BIOS boot still uses GRUB. Secure-boot ISOs are intentionally NOT
# bit-reproducible with an ephemeral/local MOK key; release builds must
# pass a real --mok-key/--mok-cert (enforced by build-uki-ab.sh).
SECURE_BOOT="${BUZZ_ISO_SECURE_BOOT:-0}"
MOK_KEY_ARG="${BUZZ_MOK_KEY:-}"
MOK_CERT_ARG="${BUZZ_MOK_CERT:-}"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --secure-boot) SECURE_BOOT="1"; shift ;;
        --mok-key) MOK_KEY_ARG="${2:?--mok-key requires a path}"; SECURE_BOOT="1"; shift 2 ;;
        --mok-cert) MOK_CERT_ARG="${2:?--mok-cert requires a path}"; SECURE_BOOT="1"; shift 2 ;;
        -h|--help)
            echo "Usage: 03-build-iso.sh [--secure-boot] [--mok-key K] [--mok-cert C]"
            echo "  --secure-boot  Embed shim -> systemd-boot -> signed live UKI in the UEFI boot image"
            exit 0
            ;;
        *) echo "[ERROR] Unknown option: $1" >&2; exit 2 ;;
    esac
done
case "${SECURE_BOOT}" in 1|true|yes) SECURE_BOOT="1" ;; *) SECURE_BOOT="0" ;; esac

BUILD_DIR="${BUZZ_WORK_DIR:-${ROOT_DIR}/build}"
OUT_DIR="${BUZZ_OUT_DIR:-${ROOT_DIR}/build}"
ROOTFS_DIR="${BUILD_DIR}/rootfs"
ISO_STAGE="${BUILD_DIR}/iso"
ISO_PATH="${OUT_DIR}/buzz-os-${BUZZ_OS_VERSION}-${BUZZ_OS_EDITION}-amd64.iso"
SQUASH_PATH="${ISO_STAGE}/casper/filesystem.squashfs"

mkdir -p "${OUT_DIR}"

for tool in mksquashfs veritysetup grub-mkrescue xorriso sha256sum; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "[ERROR] Missing ${tool}. Run inside buzz-os-builder container." >&2
        exit 1
    fi
done

if [[ "${SECURE_BOOT}" == "1" ]]; then
    for tool in ukify sbsign sbverify openssl; do
        if ! command -v "$tool" >/dev/null 2>&1; then
            echo "[ERROR] Missing ${tool} required for --secure-boot. Run inside buzz-os-builder container." >&2
            exit 1
        fi
    done
fi

rm -rf "${ISO_STAGE}"
mkdir -p "${ISO_STAGE}/casper" "${ISO_STAGE}/boot/grub"

KERNEL_FILE="$(find "${ROOTFS_DIR}/boot" -maxdepth 1 -name 'vmlinuz-*' | sort -V | tail -n1 || true)"
INITRD_FILE="$(find "${ROOTFS_DIR}/boot" -maxdepth 1 -name 'initrd.img-*' | sort -V | tail -n1 || true)"
if [[ -z "${KERNEL_FILE}" || -z "${INITRD_FILE}" ]]; then
    echo "[ERROR] Kernel or initrd not found in ${ROOTFS_DIR}/boot. Check HWE_KERNEL_PKG in config/os.env." >&2
    exit 1
fi
cp -f "${KERNEL_FILE}" "${ISO_STAGE}/casper/vmlinuz"
cp -f "${INITRD_FILE}" "${ISO_STAGE}/casper/initrd"

echo "[03-build-iso] Packing deterministic squashfs (SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH})..."
mksquashfs "${ROOTFS_DIR}" "${SQUASH_PATH}" \
    -noappend -comp zstd -Xcompression-level 9 -processors 1
printf '%s\n' "$(du -sx --apparent-size --block-size=1 "${ROOTFS_DIR}" | cut -f1)" \
    > "${ISO_STAGE}/casper/filesystem.size"

echo "[03-build-iso] Generating dm-verity hash tree (${VERIFIED_BASE_MODE})..."
VERITY_SALT="$(printf 'buzz-verity-salt:%s:%s:%s' "${SOURCE_DATE_EPOCH}" "${BUZZ_OS_VERSION}" "${BUZZ_OS_EDITION}" | sha256sum | awk '{print $1}')"
VERITY_UUID="$(printf 'buzz-verity-uuid:%s:%s:%s' "${SOURCE_DATE_EPOCH}" "${BUZZ_OS_VERSION}" "${BUZZ_OS_EDITION}" | sha256sum | awk '{h=$1; printf "%s-%s-4%s-a%s-%s", substr(h,1,8), substr(h,9,4), substr(h,14,3), substr(h,18,3), substr(h,21,12)}')"
veritysetup format --salt="${VERITY_SALT}" --uuid="${VERITY_UUID}" \
    "${SQUASH_PATH}" "${ISO_STAGE}/casper/filesystem.verity" \
    | sed "s|${ISO_STAGE}/||g" > "${ISO_STAGE}/casper/verity-slot-metadata.txt"
ROOT_HASH="$(awk '/^Root hash:/ {print $3}' "${ISO_STAGE}/casper/verity-slot-metadata.txt")"
if [[ -z "${ROOT_HASH}" ]]; then
    echo "[ERROR] Failed to extract dm-verity root hash." >&2
    exit 1
fi
echo "${ROOT_HASH}" > "${ISO_STAGE}/casper/filesystem.roothash"

# Authenticated live boot (opt-in): build the signed live UKI + ESP now that
# the verity root hash exists. build-uki-ab.sh embeds roothash= in the
# signed UKI cmdline, so Secure Boot (not the unsigned grub.cfg) becomes
# the trust anchor for the live medium on UEFI systems.
SECURE_ESP_DIR=""
if [[ "${SECURE_BOOT}" == "1" ]]; then
    # Keep the ESP outside ISO_STAGE so grub-mkrescue does not embed a
    # second copy of the ~100 MB UKI in the ISO filesystem.
    SECURE_ESP_DIR="${BUILD_DIR}/secure-esp-live"
    rm -rf "${SECURE_ESP_DIR}"
    echo "[03-build-iso] Building MOK-signed live UKI + Secure Boot ESP..."
    UKI_BUILD_ARGS=(
        --roothash "${ROOT_HASH}"
        --cmdline-extra "console=ttyS0,115200n8 loglevel=7"
        --prepare-esp "${SECURE_ESP_DIR}"
        --output "${BUILD_DIR}/buzz-uki-live.efi"
    )
    if [[ -n "${MOK_KEY_ARG}" ]]; then
        UKI_BUILD_ARGS+=(--mok-key "${MOK_KEY_ARG}")
    fi
    if [[ -n "${MOK_CERT_ARG}" ]]; then
        UKI_BUILD_ARGS+=(--mok-cert "${MOK_CERT_ARG}")
    fi
    BUZZ_WORK_DIR="${BUILD_DIR}" "${ROOT_DIR}/scripts/build-uki-ab.sh" "${UKI_BUILD_ARGS[@]}"
    find "${SECURE_ESP_DIR}" -exec touch -h -d "@${SOURCE_DATE_EPOCH}" {} +
fi
export BUZZ_SECURE_ESP_DIR="${SECURE_ESP_DIR}"

cat > "${ISO_STAGE}/boot/grub/grub.cfg" <<EOF
insmod all_video
set gfxpayload=keep
set timeout=3
set default=0
menuentry "Buzz OS ${BUZZ_OS_VERSION} (${BUZZ_OS_EDITION}) — Plasma Wayland" {
    linux /casper/vmlinuz boot=casper roothash=${ROOT_HASH} console=ttyS0,115200n8 console=tty0 lockdown=integrity ---
    initrd /casper/initrd
}
EOF

echo "[03-build-iso] Writing hybrid BIOS/UEFI bootable ISO via grub-mkrescue..."
find "${ISO_STAGE}" -exec touch -h -d "@${SOURCE_DATE_EPOCH}" {} +
ISO_DATE="$(date -u -d "@${SOURCE_DATE_EPOCH}" +%Y%m%d%H%M%S00)"
DET_XORRISO="$(mktemp /tmp/buzz-det-xorriso.XXXXXX.sh)"
trap 'rm -f "${DET_XORRISO}"' EXIT
cat > "${DET_XORRISO}" <<'WRAP'
#!/usr/bin/env bash
set -euo pipefail
ISO_DATE="$(date -u -d "@${SOURCE_DATE_EPOCH}" +%Y%m%d%H%M%S00)"
FIXED_UUID_STEM="$(date -u -d "@${SOURCE_DATE_EPOCH}" +%Y-%m-%d-%H-%M-%S)-00.uuid"
args=()
grub_tmp=""
for a in "$@"; do
    if [[ "$a" == /tmp/grub.* && -f "$a/efi.img" ]]; then
        grub_tmp="$a"
    fi
    if [[ "$a" == --modification-date=* ]]; then
        args+=("--modification-date=${ISO_DATE}")
    else
        args+=("$a")
    fi
done
if [[ -n "$grub_tmp" ]]; then
    python3 - "$grub_tmp" "$FIXED_UUID_STEM" <<'PY'
import sys
from pathlib import Path

root = Path(sys.argv[1])
fixed = sys.argv[2].encode("ascii")
for f in root.rglob("*.uuid"):
    old = f.name.encode("ascii")
    if len(old) != len(fixed):
        raise SystemExit(f"Unexpected uuid filename length: {f.name}")
    if old != fixed:
        for p in root.rglob("*"):
            if p.is_file():
                data = p.read_bytes()
                if old in data:
                    p.write_bytes(data.replace(old, fixed))
        f.rename(f.with_name(sys.argv[2]))
PY
    find "$grub_tmp" -exec touch -h -d "@${SOURCE_DATE_EPOCH}" {} +
    rm -f "$grub_tmp/efi.img"
    if [[ -n "${BUZZ_SECURE_ESP_DIR:-}" && -d "${BUZZ_SECURE_ESP_DIR}" ]]; then
        # Overlay shim -> signed systemd-boot -> signed UKI onto GRUB's EFI
        # tree: ESP EFI/BOOT/BOOTX64.EFI (Canonical shim) replaces GRUB,
        # ESP EFI/BOOT/grubx64.efi (MOK-signed systemd-boot) is what shim
        # loads next, and the UKI lands in EFI/Linux. The UKI (kernel +
        # initrd) needs a FAT32 image, not GRUB's tiny FAT12 one.
        cp -a "${BUZZ_SECURE_ESP_DIR}/." "$grub_tmp/efi/"
        # Drop GRUB's own bootx64.efi leftover so firmware cannot pick the
        # bare GRUB binary instead of the shim at the default boot path.
        rm -rf "$grub_tmp/efi/boot"
        find "$grub_tmp/efi" -exec touch -h -d "@${SOURCE_DATE_EPOCH}" {} +
        esp_mb=$(( $(du -sm "$grub_tmp/efi" | cut -f1) + 64 ))
        if (( esp_mb < 256 )); then esp_mb=256; fi
        truncate -s "${esp_mb}M" "$grub_tmp/efi.img"
        mkfs.vfat --invariant -F 32 -n "BUZZ_EFI" -i 20261216 "$grub_tmp/efi.img" >/dev/null
        # Copy the ESP *contents* (EFI/, loader/) to the FAT root: firmware
        # boots \EFI\BOOT\BOOTX64.EFI, so nesting under ::/efi would fail.
        (cd "$grub_tmp/efi" && MTOOLS_SKIP_CHECK=1 mcopy -m -s -i "$grub_tmp/efi.img" * ::/)
    else
        truncate -s 2949120 "$grub_tmp/efi.img"
        mkfs.vfat --invariant -F 12 -n "BUZZ_EFI" -i 20261216 "$grub_tmp/efi.img" >/dev/null
        MTOOLS_SKIP_CHECK=1 mcopy -m -s -i "$grub_tmp/efi.img" "$grub_tmp/efi" ::/
    fi
fi
exec xorriso "${args[@]}"
WRAP
chmod 755 "${DET_XORRISO}"

grub-mkrescue --xorriso="${DET_XORRISO}" -o "${ISO_PATH}" "${ISO_STAGE}" -- \
    -volid "BUZZOS_${BUZZ_OS_VERSION}" \
    -volume_date all_file_dates "=${SOURCE_DATE_EPOCH}" \
    -volume_date uuid "${ISO_DATE}"

iso_mb=$(( $(stat -c%s "${ISO_PATH}") / 1048576 ))
echo "[03-build-iso] ISO size: ${iso_mb} MiB (gate ceiling: ${ISO_MAX_SIZE_MB} MiB)"
if (( iso_mb > ISO_MAX_SIZE_MB )); then
    echo "[FAIL] SIZE-ISO gate violated (${iso_mb} > ${ISO_MAX_SIZE_MB} MiB)" >&2
    exit 1
fi

(cd "${OUT_DIR}" && sha256sum "$(basename "${ISO_PATH}")" > "${ISO_PATH}.sha256")
echo "[03-build-iso] Done: ${ISO_PATH} (+ .sha256)"
if [[ "${SECURE_BOOT}" == "1" ]]; then
    echo "[03-build-iso] Secure Boot UEFI chain embedded (shim -> systemd-boot -> signed live UKI)."
    echo "[03-build-iso] First boot: enroll BUZZ-MOK.der via MokManager, then the signed UKI boots."
fi
