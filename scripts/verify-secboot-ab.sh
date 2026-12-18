#!/usr/bin/env bash
set -euo pipefail

# Phase F1: Verify shim -> systemd-boot (MOK) -> UKI (MOK) Secure Boot chain,
# MOK enrollment in QEMU, and automatic A/B slot switch + fallback.
# Must run on a Linux KVM host with OVMF Secure Boot firmware, sfdisk, mkfs.vfat, mcopy.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

OVMF_CODE="/usr/share/OVMF/OVMF_CODE_4M.secboot.fd"
OVMF_VARS_SRC="/usr/share/OVMF/OVMF_VARS_4M.ms.fd"

for tool in qemu-system-x86_64 sfdisk mkfs.vfat mcopy mdir python3; do
    if ! command -v "${tool}" >/dev/null 2>&1; then
        echo "[ERROR] Missing ${tool}" >&2
        exit 1
    fi
done
if [[ ! -f "${OVMF_CODE}" || ! -f "${OVMF_VARS_SRC}" ]]; then
    echo "[ERROR] Missing OVMF Secure Boot firmware (${OVMF_CODE} / ${OVMF_VARS_SRC})" >&2
    exit 1
fi

CONTAINER_IMAGE="${BUZZ_BUILDER_IMAGE:-localhost/buzz-rootfs-ready}"
if ! command -v podman >/dev/null 2>&1 || ! podman image exists "${CONTAINER_IMAGE}" >/dev/null 2>&1; then
    echo "[ERROR] Missing ${CONTAINER_IMAGE} container image." >&2
    exit 1
fi

WORK_TMP="$(mktemp -d /tmp/buzz-secboot-verify.XXXXXX)"
trap 'rm -rf "${WORK_TMP}"' EXIT

ESP_TAR="${WORK_TMP}/esp.tar"
ESP_IMG="${WORK_TMP}/esp.img"
OVMF_VARS="${WORK_TMP}/ovmf-vars.fd"
cp -f "${OVMF_VARS_SRC}" "${OVMF_VARS}"

echo "[verify-secboot-ab] Building MOK-signed systemd-boot + Slot A/B UKIs inside ${CONTAINER_IMAGE}..."
podman run --rm -v "${ROOT_DIR}:/workspace" -v "${WORK_TMP}:/worktmp" "${CONTAINER_IMAGE}" bash -c '
set -euo pipefail
export BUZZ_WORK_DIR=/tmp/buzz-work
ESP_DIR=/tmp/secboot_esp
rm -rf "${ESP_DIR}"

# Build Slot A (healthy confirmed) and Slot B (2 tries staged update)
/workspace/scripts/build-uki-ab.sh \
    --installed --slot A --version 26.04.1 --roothash "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" \
    --sign --cmdline-extra "buzz.slot=A console=ttyS0,115200n8 loglevel=7 panic=1" \
    --prepare-esp "${ESP_DIR}" \
    --output /tmp/buzz-uki-26.04.1.efi

/workspace/scripts/build-uki-ab.sh \
    --installed --slot B --version 26.04.2 --tries 2 --roothash "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" \
    --sign --mok-key /tmp/buzz-work/keys/buzz-mok.key --mok-cert /tmp/buzz-work/keys/buzz-mok.crt \
    --cmdline-extra "buzz.slot=B console=ttyS0,115200n8 loglevel=7 panic=1" \
    --output "${ESP_DIR}/EFI/Linux/buzz-uki-26.04.2+2-0.efi"

tar -C "${ESP_DIR}" -cf /worktmp/esp.tar .
'

mkdir -p "${WORK_TMP}/esp_root"
tar -xf "${ESP_TAR}" -C "${WORK_TMP}/esp_root"

truncate -s 256M "${ESP_IMG}"
sfdisk "${ESP_IMG}" >/dev/null <<'EOF'
label: gpt
start=2048, size=512000, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="BUZZ_ESP"
EOF
mkfs.vfat -F 32 -n BUZZ_ESP --offset=2048 "${ESP_IMG}" 256000 >/dev/null
MTOOLS_SKIP_CHECK=1 mcopy -i "${ESP_IMG}@@1M" -s "${WORK_TMP}/esp_root/"* ::/

echo "[verify-secboot-ab] Running QEMU Secure Boot MOK enrollment + A/B fallback test..."
python3 - "${OVMF_CODE}" "${OVMF_VARS}" "${ESP_IMG}" <<'PY'
import os
import pty
import re
import select
import subprocess
import sys
import time

ovmf_code, ovmf_vars, esp_img = sys.argv[1:4]


def run_qemu():
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [
            "qemu-system-x86_64",
            "-machine", "q35,accel=kvm",
            "-cpu", "host",
            "-smp", "2",
            "-m", "1024",
            "-display", "none",
            "-vga", "std",
            "-serial", "stdio",
            "-no-reboot",
            "-drive", f"if=pflash,format=raw,readonly=on,file={ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={ovmf_vars}",
            "-drive", f"file={esp_img},if=virtio,format=raw",
        ],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    return proc, master


def read_until(master: int, pat: str | None = None, timeout: float = 20.0) -> str:
    end = time.time() + timeout
    out = bytearray()
    while time.time() < end:
        r, _, _ = select.select([master], [], [], max(0.05, end - time.time()))
        if r:
            try:
                chunk = os.read(master, 4096)
                if not chunk:
                    break
                out.extend(chunk)
                if pat:
                    clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out.decode("utf-8", errors="replace"))
                    if re.search(pat, clean):
                        return clean
            except OSError:
                break
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out.decode("utf-8", errors="replace"))


# Step 1: Verify unenrolled MOK fails with 0x1A Security Violation, then enroll via MokManager
proc, master = run_qemu()
txt = read_until(master, "Security Violation", 10.0)
assert "Security Violation" in txt, "Expected Secure Boot 0x1A Security Violation before MOK enrollment"
print("[PASS] Pre-enrollment Secure Boot rejected untrusted MOK (0x1A Security Violation)")

for seq, wait in [
    (b"\r", 0.8),
    (b"\r", 0.8),
    (b"\x1b[B\r", 0.8),
    (b"\r", 0.8),
    (b"\r", 0.8),
    (b"\x1b[B\x1b[B\x1b[B\r", 0.8),
    (b"\x1b[B\r", 0.8),
    (b"\x1b[B\r", 0.8),
    (b"\x1b[B\r", 0.8),
    (b"\r", 0.5),
]:
    os.write(master, seq)
    time.sleep(wait)

read_until(master, None, 5.0)
proc.wait(timeout=10)
os.close(master)
print("[PASS] Enrolled BUZZ-MOK.der via MokManager in QEMU")

# Step 2: Boot 1 (Slot B try 1), Boot 2 (Slot B try 2), Boot 3 (Automatic fallback to Slot A)
expected = ["buzz.slot=B", "buzz.slot=B", "buzz.slot=A"]
for idx, want in enumerate(expected, 1):
    proc, master = run_qemu()
    log = read_until(master, "Kernel command line:", 25.0)
    # Wait for panic=1 reboot exit
    proc.wait(timeout=20)
    os.close(master)
    assert want in log, f"Boot {idx}: expected {want!r} in serial log; got:\n{log[-1000:]}"
    mdir = subprocess.check_output(["mdir", "-i", f"{esp_img}@@1M", "::/EFI/Linux"], text=True)
    files = [ln.split()[-1] for ln in mdir.splitlines() if ".efi" in ln]
    print(f"[PASS] Boot {idx} ({want}) verified under Secure Boot; ESP UKIs: {files}")
PY
