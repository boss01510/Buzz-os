#!/usr/bin/env bash
set -euo pipefail
# QEMU/KVM Windows VM fallback launcher (enforces FD6 >= 4 GB host RAM, 1800 MB cap on 4 GB tier)

DRY_RUN=0
ALLOW_NET=0
UEFI=0
SECURE_BOOT=0
GUEST_RAM_MB=""
ISO_PATH=""
VIRTIO_ISO=""
TPM_SOCK=""
DISPLAY_BACKEND="sdl"
OVMF_CODE="${BUZZ_OVMF_CODE:-/usr/share/OVMF/OVMF_CODE_4M.fd}"
OVMF_VARS_TEMPLATE="${BUZZ_OVMF_VARS:-/usr/share/OVMF/OVMF_VARS_4M.fd}"
OVMF_SB_CODE="${BUZZ_OVMF_SB_CODE:-/usr/share/OVMF/OVMF_CODE_4M.secboot.fd}"
OVMF_SB_VARS="${BUZZ_OVMF_SB_VARS:-/usr/share/OVMF/OVMF_VARS_4M.ms.fd}"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --allow-net)
            ALLOW_NET=1
            shift
            ;;
        --uefi)
            UEFI=1
            shift
            ;;
        --secure-boot)
            UEFI=1
            SECURE_BOOT=1
            shift
            ;;
        --ram)
            GUEST_RAM_MB="${2:?--ram requires MB}"
            shift 2
            ;;
        --iso)
            ISO_PATH="${2:?--iso requires path}"
            shift 2
            ;;
        --virtio-iso)
            VIRTIO_ISO="${2:?--virtio-iso requires path}"
            shift 2
            ;;
        --tpm-sock)
            TPM_SOCK="${2:?--tpm-sock requires socket path}"
            shift 2
            ;;
        --display)
            DISPLAY_BACKEND="${2:?--display requires backend}"
            shift 2
            ;;
        -*)
            echo "[ERROR] Unknown option: $1" >&2
            exit 2
            ;;
        *)
            break
            ;;
    esac
done

DISK_IMG="${1:?Usage: win-vm-launch.sh [--ram MB] [--iso PATH] [--allow-net] [--dry-run] <qcow2_disk>}"
HOST_RAM_MB="${BUZZ_HOST_RAM_MB:-$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)}"

if (( HOST_RAM_MB < 3800 )); then
    echo "[ERROR] Windows VM requires >= 4 GB host RAM (detected ${HOST_RAM_MB} MB; disabled on 2 GB floor, FD6)." >&2
    exit 1
fi

if [[ -z "${GUEST_RAM_MB}" ]]; then
    if (( HOST_RAM_MB >= 7500 )); then
        GUEST_RAM_MB=4096
    else
        GUEST_RAM_MB=1800
    fi
fi

if (( GUEST_RAM_MB > HOST_RAM_MB / 2 )); then
    echo "[ERROR] Guest RAM ${GUEST_RAM_MB} MB exceeds safe half-host limit (${HOST_RAM_MB} MB total)." >&2
    exit 1
fi

KVM_NODE="${BUZZ_KVM_DEV:-/dev/kvm}"
if (( DRY_RUN == 0 )) && [[ ! -r "${KVM_NODE}" || ! -w "${KVM_NODE}" ]]; then
    echo "[ERROR] Hardware virtualization (${KVM_NODE}) is unavailable for Windows VM." >&2
    exit 1
fi

CMD=(
    qemu-system-x86_64
    -machine "q35,accel=kvm"
    -cpu host
    -smp 2
    -m "${GUEST_RAM_MB}"
    -device "virtio-vga,xres=1280,yres=720"
    -display "${DISPLAY_BACKEND}"
    -drive "file=${DISK_IMG},if=virtio,format=qcow2"
)

# FD3: no guest network at all unless explicitly requested. (QEMU's
# "restrict=on" only isolates the guest from the host; it still reaches the
# internet, so it is not an offline mode.)
if (( ALLOW_NET == 1 )); then
    CMD+=(-netdev "user,id=net0" -device "virtio-net-pci,netdev=net0")
else
    CMD+=(-nic none)
fi

if [[ -n "${ISO_PATH}" ]]; then
    echo "[win-vm-launch] NOTICE: Installing Windows requires a valid Microsoft Windows license." >&2
    CMD+=(-drive "file=${ISO_PATH},media=cdrom,index=0,readonly=on")
fi

if [[ -n "${VIRTIO_ISO}" ]]; then
    CMD+=(-drive "file=${VIRTIO_ISO},media=cdrom,index=1,readonly=on")
fi

if [[ -n "${TPM_SOCK}" ]]; then
    CMD+=(-chardev "socket,id=chrtpm,path=${TPM_SOCK}" -tpmdev "emulator,id=tpm0,chardev=chrtpm" -device "tpm-tis,tpmdev=tpm0")
fi

OVMF_VARS=""
if (( UEFI == 1 )); then
    CODE_FILE="${OVMF_CODE}"
    VARS_TEMPLATE="${OVMF_VARS_TEMPLATE}"
    if (( SECURE_BOOT == 1 )); then
        CODE_FILE="${OVMF_SB_CODE}"
        VARS_TEMPLATE="${OVMF_SB_VARS}"
    fi
    if (( DRY_RUN == 1 )); then
        OVMF_VARS="/tmp/buzz-vm-ovmf-vars.fd"
    else
        if [[ ! -f "${CODE_FILE}" || ! -f "${VARS_TEMPLATE}" ]]; then
            echo "[ERROR] OVMF firmware not found (${CODE_FILE} / ${VARS_TEMPLATE})." >&2
            exit 1
        fi
        OVMF_VARS="$(mktemp /tmp/buzz-vm-ovmf.XXXXXX.fd)"
        cp -f "${VARS_TEMPLATE}" "${OVMF_VARS}"
    fi
    CMD+=(
        -drive "if=pflash,format=raw,readonly=on,file=${CODE_FILE}"
        -drive "if=pflash,format=raw,file=${OVMF_VARS}"
    )
fi

if (( DRY_RUN == 1 )); then
    printf '%q ' "${CMD[@]}"
    printf '\n'
    exit 0
fi

if [[ ! -f "${DISK_IMG}" ]]; then
    echo "[ERROR] Disk image not found: ${DISK_IMG}" >&2
    exit 1
fi

status=0
"${CMD[@]}" || status=$?
[[ -n "${OVMF_VARS}" ]] && rm -f "${OVMF_VARS}"
exit "${status}"
