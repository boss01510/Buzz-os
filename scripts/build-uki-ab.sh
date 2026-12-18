#!/usr/bin/env bash
set -euo pipefail

# Phase F1: Build (and optionally MOK-sign) Unified Kernel Image (UKI) + Secure Boot ESP (Rev 5 D6/FD4)
#   build-uki-ab.sh [--installed] [--roothash H] [--slot A|B] [--version V]
#                   [--tries N] [--sign] [--mok-key K] [--mok-cert C]
#                   [--prepare-esp DIR] [--output PATH]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

export SOURCE_DATE_EPOCH
BUILD_DIR="${BUZZ_WORK_DIR:-${ROOT_DIR}/build}"
OUT_DIR="${ROOT_DIR}/build"
ROOTFS_DIR="${BUILD_DIR}/rootfs"
ISO_STAGE="${BUILD_DIR}/iso"
SQUASH_PATH="${ISO_STAGE}/casper/filesystem.squashfs"
VERITY_META="${ISO_STAGE}/casper/verity-slot-metadata.txt"

MODE="live"
ROOT_HASH=""
SLOT=""
VERSION="${BUZZ_OS_VERSION}"
TRIES=""
SIGN_MOK=0
MOK_KEY=""
MOK_CERT=""
MOK_KEY_EPHEMERAL=0
PREPARE_ESP=""
OUTPUT_PATH=""
CMDLINE_EXTRA=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --installed) MODE="installed"; shift ;;
        --roothash) ROOT_HASH="${2:?--roothash requires a value}"; shift 2 ;;
        --slot) SLOT="${2:?--slot requires A or B}"; shift 2 ;;
        --version) VERSION="${2:?--version requires a value}"; shift 2 ;;
        --tries) TRIES="${2:?--tries requires a count}"; shift 2 ;;
        --sign) SIGN_MOK=1; shift ;;
        --mok-key) MOK_KEY="${2:?--mok-key requires a path}"; SIGN_MOK=1; shift 2 ;;
        --mok-cert) MOK_CERT="${2:?--mok-cert requires a path}"; SIGN_MOK=1; shift 2 ;;
        --prepare-esp) PREPARE_ESP="${2:?--prepare-esp requires a directory}"; SIGN_MOK=1; shift 2 ;;
        --cmdline-extra) CMDLINE_EXTRA="${2:?--cmdline-extra requires a string}"; shift 2 ;;
        --output) OUTPUT_PATH="${2:?--output requires a path}"; shift 2 ;;
        -h|--help) sed -n '4,8p' "$0"; exit 0 ;;
        *) echo "[ERROR] Unknown option: $1" >&2; exit 2 ;;
    esac
done

if [[ -n "${OUTPUT_PATH}" ]]; then
    UKI_PATH="${OUTPUT_PATH}"
elif [[ "${MODE}" == "installed" ]]; then
    suffix=""
    [[ -n "${TRIES}" ]] && suffix="+${TRIES}-0"
    UKI_PATH="${OUT_DIR}/buzz-uki-${VERSION}${suffix}.efi"
else
    UKI_PATH="${OUT_DIR}/buzz-uki-${BUZZ_OS_VERSION}.efi"
fi

if ! command -v ukify >/dev/null 2>&1; then
    echo "[ERROR] Missing ukify. Run inside buzz-os-builder container." >&2
    exit 1
fi

if [[ -z "${ROOT_HASH}" ]]; then
    if [[ ! -f "${VERITY_META}" ]]; then
        echo "[ERROR] No --roothash given and ${VERITY_META} is missing." >&2
        echo "        Run 03-build-iso.sh first, or pass --roothash for installed mode." >&2
        exit 1
    fi
    ROOT_HASH="$(awk '/^Root hash:/ {print $3}' "${VERITY_META}")"
fi
if [[ -z "${ROOT_HASH}" ]]; then
    echo "[ERROR] Could not determine a dm-verity root hash." >&2
    exit 1
fi

KERNEL_FILE="$(find "${ROOTFS_DIR}/boot" -maxdepth 1 -name 'vmlinuz-*' | sort -V | tail -n1)"
INITRD_FILE="$(find "${ROOTFS_DIR}/boot" -maxdepth 1 -name 'initrd.img-*' | sort -V | tail -n1)"
if [[ -z "${KERNEL_FILE}" || -z "${INITRD_FILE}" ]]; then
    echo "[ERROR] Kernel or initrd not found in ${ROOTFS_DIR}/boot." >&2
    exit 1
fi

PART_SUFFIX="a"
if [[ "${SLOT}" == "B" || "${SLOT}" == "b" ]]; then
    PART_SUFFIX="b"
fi

if [[ "${MODE}" == "installed" ]]; then
    CMDLINE="roothash=${ROOT_HASH}"
    CMDLINE+=" systemd.verity_root_data=PARTLABEL=buzz-root-${PART_SUFFIX}"
    CMDLINE+=" systemd.verity_root_hash=PARTLABEL=buzz-verity-${PART_SUFFIX}"
    CMDLINE+=" systemd.verity_root_options=panic-on-corruption"
    CMDLINE+=" rootfstype=erofs ro lockdown=integrity quiet"
else
    if [[ ! -f "${SQUASH_PATH}" ]]; then
        echo "[ERROR] Run 03-build-iso.sh first so ${SQUASH_PATH} exists." >&2
        exit 1
    fi
    CMDLINE="boot=casper roothash=${ROOT_HASH} lockdown=integrity quiet"
fi
if [[ -n "${CMDLINE_EXTRA}" ]]; then
    CMDLINE+=" ${CMDLINE_EXTRA}"
fi

ensure_mok_keypair() {
    local key_dir="${BUILD_DIR}/keys"
    MOK_KEY="${MOK_KEY:-${key_dir}/buzz-mok.key}"
    MOK_CERT="${MOK_CERT:-${key_dir}/buzz-mok.crt}"
    local mok_der="${MOK_CERT%.*}.der"

    if [[ -f "${MOK_KEY}" && -f "${MOK_CERT}" ]]; then
        if [[ ! -f "${mok_der}" ]]; then
            openssl x509 -in "${MOK_CERT}" -outform DER -out "${mok_der}"
        fi
        return 0
    fi

    if [[ -f "${MOK_KEY}" || -f "${MOK_CERT}" ]]; then
        echo "[ERROR] Partial MOK keypair found (${MOK_KEY} / ${MOK_CERT}); refusing to continue." >&2
        exit 1
    fi

    mkdir -p "$(dirname "${MOK_KEY}")"
    chmod 700 "$(dirname "${MOK_KEY}")"
    MOK_KEY_EPHEMERAL=1
    echo "[build-uki-ab] Generating local ephemeral MOK keypair under ${key_dir} (gitignored)..."
    openssl req -new -x509 -newkey rsa:2048 -nodes \
        -keyout "${MOK_KEY}" -out "${MOK_CERT}" -days 3650 \
        -subj "/CN=Buzz OS Fortress MOK/" >/dev/null 2>&1
    chmod 600 "${MOK_KEY}"
    openssl x509 -in "${MOK_CERT}" -outform DER -out "${mok_der}"
}

ensure_pcr_keypair() {
    local key_dir="${BUILD_DIR}/keys"
    PCR_KEY="${PCR_KEY:-${key_dir}/buzz-pcr.key}"
    PCR_PUB="${PCR_PUB:-${key_dir}/buzz-pcr.pub}"

    if [[ -f "${PCR_KEY}" && -f "${PCR_PUB}" ]]; then
        return 0
    fi
    mkdir -p "$(dirname "${PCR_KEY}")"
    chmod 700 "$(dirname "${PCR_KEY}")"
    openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "${PCR_KEY}" 2>/dev/null
    chmod 600 "${PCR_KEY}"
    openssl rsa -pubout -in "${PCR_KEY}" -out "${PCR_PUB}" 2>/dev/null
}

UKIFY_ARGS=(
    build
    --linux="${KERNEL_FILE}"
    --initrd="${INITRD_FILE}"
    --cmdline="${CMDLINE}"
    --os-release="@${ROOTFS_DIR}/etc/os-release"
    --output="${UKI_PATH}"
)

if (( SIGN_MOK == 1 )); then
    for tool in sbsign sbverify openssl; do
        if ! command -v "${tool}" >/dev/null 2>&1; then
            echo "[ERROR] Missing ${tool} required for MOK signing." >&2
            exit 1
        fi
    done
    ensure_mok_keypair
    if (( MOK_KEY_EPHEMERAL == 1 )); then
        if [[ "${BUZZ_RELEASE_BUILD:-0}" == "1" ]]; then
            echo "[ERROR] Refusing a release build with an ephemeral MOK key; pass --mok-key/--mok-cert." >&2
            exit 1
        fi
        echo "[WARN] Using an ephemeral MOK key. Release builds MUST pass --mok-key/--mok-cert." >&2
    fi
    openssl x509 -in "${MOK_CERT}" -noout -fingerprint -sha256 2>/dev/null | sed 's/^/[build-uki-ab] /' >&2
    UKIFY_ARGS+=(
        --signtool=sbsign
        --secureboot-private-key="${MOK_KEY}"
        --secureboot-certificate="${MOK_CERT}"
        --sign-kernel
    )
    if [[ -x /usr/lib/systemd/systemd-measure ]]; then
        ensure_pcr_keypair
        UKIFY_ARGS+=(
            --pcrpkey="${PCR_PUB}"
            --pcr-private-key="${PCR_KEY}"
            --pcr-public-key="${PCR_PUB}"
        )
    fi
fi

mkdir -p "$(dirname "${UKI_PATH}")"
echo "[build-uki-ab] Building ${MODE} UKI (signed=${SIGN_MOK}) with roothash=${ROOT_HASH:0:16}..."
ukify "${UKIFY_ARGS[@]}"

if (( SIGN_MOK == 1 )); then
    sbverify --cert "${MOK_CERT}" "${UKI_PATH}"
fi

sha256sum "${UKI_PATH}" > "${UKI_PATH}.sha256"
echo "[build-uki-ab] Built ${UKI_PATH} (+ .sha256)"

if [[ -n "${PREPARE_ESP}" ]]; then
    SHIM_BIN="/usr/lib/shim/shimx64.efi.signed"
    MM_BIN="/usr/lib/shim/mmx64.efi"
    SDBOOT_BIN="/usr/lib/systemd/boot/efi/systemd-bootx64.efi"
    for f in "${SHIM_BIN}" "${MM_BIN}" "${SDBOOT_BIN}"; do
        if [[ ! -f "${f}" ]]; then
            echo "[ERROR] Missing EFI binary: ${f}" >&2
            exit 1
        fi
    done

    mkdir -p "${PREPARE_ESP}/EFI/BOOT" "${PREPARE_ESP}/EFI/ubuntu" \
        "${PREPARE_ESP}/EFI/BUZZ" "${PREPARE_ESP}/EFI/Linux" "${PREPARE_ESP}/loader"

    cp -f "${SHIM_BIN}" "${PREPARE_ESP}/EFI/BOOT/BOOTX64.EFI"
    cp -f "${MM_BIN}" "${PREPARE_ESP}/EFI/BOOT/mmx64.efi"
    cp -f "${SHIM_BIN}" "${PREPARE_ESP}/EFI/ubuntu/shimx64.efi"
    cp -f "${MM_BIN}" "${PREPARE_ESP}/EFI/ubuntu/mmx64.efi"

    # Per ADR-0001 D6: MOK-signed systemd-boot renamed to grubx64.efi so Canonical shim loads it.
    sbsign --key "${MOK_KEY}" --cert "${MOK_CERT}" \
        --output "${PREPARE_ESP}/EFI/BOOT/grubx64.efi" "${SDBOOT_BIN}"
    sbverify --cert "${MOK_CERT}" "${PREPARE_ESP}/EFI/BOOT/grubx64.efi"
    cp -f "${PREPARE_ESP}/EFI/BOOT/grubx64.efi" "${PREPARE_ESP}/EFI/ubuntu/grubx64.efi"

    cp -f "${MOK_CERT%.*}.der" "${PREPARE_ESP}/EFI/BUZZ/BUZZ-MOK.der"
    cp -f "${UKI_PATH}" "${PREPARE_ESP}/EFI/Linux/$(basename "${UKI_PATH}")"

    cat > "${PREPARE_ESP}/loader/loader.conf" <<'EOF'
timeout 2
console-mode keep
EOF
    echo "[build-uki-ab] Prepared Secure Boot ESP at ${PREPARE_ESP}"
fi
