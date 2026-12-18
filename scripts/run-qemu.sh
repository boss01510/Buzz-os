#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

RAM_MB="${RAM_FLOOR_MB}"
SECURE_BOOT="false"
DRILL="false"
DISK_IMG=""
NO_DISK="false"
QEMU_XRES="${QEMU_XRES:-1280}"
QEMU_YRES="${QEMU_YRES:-720}"
QEMU_DISPLAY="${QEMU_DISPLAY:-sdl}"
FULLSCREEN="false"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --ram) RAM_MB="$2"; shift 2 ;;
        --res) QEMU_XRES="${2%x*}"; QEMU_YRES="${2#*x}"; shift 2 ;;
        --disk) DISK_IMG="$2"; shift 2 ;;
        --no-disk) NO_DISK="true"; shift ;;
        --display) QEMU_DISPLAY="$2"; shift 2 ;;
        --fullscreen) FULLSCREEN="true"; shift ;;
        --secure-boot) SECURE_BOOT="true"; shift ;;
        --drill) DRILL="true"; shift ;;
        *) echo "Unknown arg: $1" >&2; exit 2 ;;
    esac
done

ISO_PATH="${ROOT_DIR}/build/buzz-os-${BUZZ_OS_VERSION}-${BUZZ_OS_EDITION}-amd64.iso"
if [[ "${DRILL}" == "true" ]]; then
    echo "[run-qemu] Running local Fortress simulation drill (F-CONTAIN, F-ESCAPE, F-RAM)..."
    python3 "${ROOT_DIR}/tests/drill_sim.py"
    if [[ ! -f "${ISO_PATH}" ]]; then
        echo "[run-qemu] No ISO present yet; QEMU boot step skipped until Phase F1 build."
        exit 0
    fi
fi

if ! command -v qemu-system-x86_64 >/dev/null 2>&1; then
    echo "[ERROR] qemu-system-x86_64 not found. Install QEMU/KVM on your Linux host." >&2
    exit 1
fi
if [[ ! -f "${ISO_PATH}" ]]; then
    echo "[INFO] ISO not built yet (${ISO_PATH}). Run 'make iso' inside container first."
    exit 1
fi

if [[ -z "${DISPLAY:-}" && -S /tmp/.X11-unix/X0 ]]; then
    export DISPLAY=":0"
    [[ -f "${HOME}/.Xauthority" ]] && export XAUTHORITY="${HOME}/.Xauthority"
fi

DEFAULT_DISK="${ROOT_DIR}/build/buzz-disk-${BUZZ_OS_VERSION}.qcow2"
if [[ "${NO_DISK}" != "true" && -z "${DISK_IMG}" && -f "${DEFAULT_DISK}" ]]; then
    DISK_IMG="${DEFAULT_DISK}"
fi

qemu_args=(
    -machine "q35,accel=kvm"
    -cpu host
    -smp 2
    -m "${RAM_MB}"
    -device "virtio-vga,xres=${QEMU_XRES},yres=${QEMU_YRES}"
    -device qemu-xhci
    -device usb-tablet
    -netdev "user,id=net0"
    -device "virtio-net-pci,netdev=net0"
    -device ich9-intel-hda
    -device hda-duplex
    -cdrom "${ISO_PATH}"
    -serial stdio
    -snapshot
)
if [[ -n "${DISK_IMG}" ]]; then
    qemu_args+=(-drive "file=${DISK_IMG},if=virtio,format=qcow2")
fi
if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
    qemu_args+=(-display "${QEMU_DISPLAY}")
    if [[ "${FULLSCREEN}" == "true" ]]; then
        qemu_args+=(-full-screen)
    fi
fi

OVMF_VARS=""
if [[ "${SECURE_BOOT}" == "true" && -f /usr/share/OVMF/OVMF_CODE_4M.secboot.fd ]]; then
    OVMF_VARS="$(mktemp /tmp/buzz-ovmf-vars.XXXXXX.fd)"
    cp -f /usr/share/OVMF/OVMF_VARS_4M.ms.fd "${OVMF_VARS}"
    qemu_args+=(
        -drive "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.secboot.fd"
        -drive "if=pflash,format=raw,file=${OVMF_VARS}"
    )
elif [[ -f /usr/share/OVMF/OVMF_CODE_4M.fd && -f /usr/share/OVMF/OVMF_VARS_4M.fd ]]; then
    OVMF_VARS="$(mktemp /tmp/buzz-ovmf-vars.XXXXXX.fd)"
    cp -f /usr/share/OVMF/OVMF_VARS_4M.fd "${OVMF_VARS}"
    qemu_args+=(
        -drive "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd"
        -drive "if=pflash,format=raw,file=${OVMF_VARS}"
    )
fi

status=0
qemu-system-x86_64 "${qemu_args[@]}" || status=$?
[[ -n "${OVMF_VARS}" ]] && rm -f "${OVMF_VARS}"
exit "${status}"
