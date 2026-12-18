#!/usr/bin/env bash
set -euo pipefail

echo "=== Buzz OS Fortress — Linux Dev Host Pre-Flight ==="

missing=0
required_cmds=(podman qemu-system-x86_64 qemu-img make git python3 shellcheck nft systemd-analyze)
for cmd in "${required_cmds[@]}"; do
    if [[ "$cmd" == "podman" ]] && command -v docker >/dev/null 2>&1; then
        echo "[OK] docker (container runtime)"
        continue
    fi
    if command -v "$cmd" >/dev/null 2>&1; then
        echo "[OK] $cmd ($(command -v "$cmd"))"
    else
        echo "[MISSING] $cmd"
        missing=1
    fi
done

if [[ -r /dev/kvm && -w /dev/kvm ]]; then
    echo "[OK] /dev/kvm readable and writable"
elif [[ -e /dev/kvm ]]; then
    echo "[MISSING] /dev/kvm exists but is not readable/writable by $(id -un); add user to 'kvm' group"
    missing=1
else
    echo "[MISSING] /dev/kvm not present (enable virtualization in firmware/VM)"
    missing=1
fi

if [[ -d /usr/share/OVMF || -d /usr/share/ovmf ]]; then
    echo "[OK] OVMF UEFI firmware found"
else
    echo "[MISSING] OVMF firmware (/usr/share/OVMF or /usr/share/ovmf)"
    missing=1
fi

avail_gb=$(df -BG --output=avail "$(dirname "$0")/.." | tail -n1 | tr -dc '0-9')
echo "[INFO] Available disk space: ${avail_gb}G (minimum 40G free recommended for ISO build)"
if (( avail_gb < 40 )); then
    echo "[FAIL] Less than 40G free disk space"
    missing=1
fi

if (( missing != 0 )); then
    echo ""
    echo "Install missing tools on Debian/Ubuntu/Kali:"
    echo "  sudo apt update && sudo apt install -y podman qemu-system-x86 qemu-utils ovmf nftables systemd make git shellcheck python3-pytest"
    exit 1
fi

echo "Host ready for Phase F1 container builds."
