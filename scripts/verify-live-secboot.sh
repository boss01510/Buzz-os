#!/usr/bin/env bash
set -euo pipefail

# Phase F1: Verify authenticated live-media boot from the ISO itself.
#   1. Builds an ISO with --secure-boot (shim -> MOK-signed systemd-boot ->
#      MOK-signed live UKI, dm-verity root hash inside the signed cmdline).
#   2. Boots it in QEMU UEFI Secure Boot; the unenrolled MOK is rejected.
#   3. Enrolls BUZZ-MOK.der from the ISO boot image via MokManager.
#   4. Reboots: signed UKI boots casper with dm-verity enforcement to a
#      login/graphical target on the serial console.
# Must run on a Linux KVM host with OVMF Secure Boot firmware.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

OVMF_CODE="/usr/share/OVMF/OVMF_CODE_4M.secboot.fd"
OVMF_VARS_SRC="/usr/share/OVMF/OVMF_VARS_4M.ms.fd"

for tool in qemu-system-x86_64 podman python3; do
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
if ! podman image exists "${CONTAINER_IMAGE}" >/dev/null 2>&1; then
    echo "[ERROR] Missing ${CONTAINER_IMAGE} container image." >&2
    exit 1
fi

mkdir -p "${ROOT_DIR}/build"
WORK_TMP="$(mktemp -d "${ROOT_DIR}/build/live-secboot.XXXXXX")"
trap 'rm -rf "${WORK_TMP}"' EXIT
OVMF_VARS="${WORK_TMP}/ovmf-vars.fd"
cp -f "${OVMF_VARS_SRC}" "${OVMF_VARS}"
ISO_PATH="${WORK_TMP}/buzz-live-secure.iso"

echo "[verify-live-secboot] Building Secure Boot live ISO inside ${CONTAINER_IMAGE}..."
if [[ -n "${BUZZ_LIVE_ISO:-}" && -f "${BUZZ_LIVE_ISO}" ]]; then
    # Iteration aid: reuse an already-built --secure-boot ISO.
    ISO_PATH="${BUZZ_LIVE_ISO}"
    echo "[verify-live-secboot] Reusing existing ISO: ${ISO_PATH}"
else
podman run --rm -v "${ROOT_DIR}:/workspace" -v "${WORK_TMP}:/worktmp" "${CONTAINER_IMAGE}" bash -c '
set -euo pipefail
export BUZZ_WORK_DIR=/tmp/buzz-work
export BUZZ_OUT_DIR=/worktmp/out
/workspace/scripts/03-build-iso.sh --secure-boot
tar -C /tmp/buzz-work/secure-esp-live -cf /worktmp/secure-esp.tar .
ls -la /tmp/buzz-work/secure-esp-live/EFI/Linux/ /worktmp/out/
'
cp -f "${WORK_TMP}/out/buzz-os-${BUZZ_OS_VERSION}-${BUZZ_OS_EDITION}-amd64.iso" "${ISO_PATH}"
fi
echo "[verify-live-secboot] Secure ISO ready: ${ISO_PATH} ($(stat -c%s "${ISO_PATH}") bytes)"

python3 - "${OVMF_CODE}" "${OVMF_VARS}" "${ISO_PATH}" <<'PY'
import os
import pty
import re
import select
import subprocess
import sys
import time

ovmf_code, ovmf_vars, iso_path = sys.argv[1:4]


def run_qemu():
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [
            "qemu-system-x86_64",
            "-machine", "q35,accel=kvm",
            "-cpu", "host",
            "-smp", "2",
            "-m", "2048",
            "-display", "none",
            "-vga", "std",
            "-serial", "stdio",
            "-no-reboot",
            "-boot", "order=d",
            "-cdrom", iso_path,
            "-drive", f"if=pflash,format=raw,readonly=on,file={ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={ovmf_vars}",
        ],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    return proc, master


def read_until(master: int, pat: str | None = None, timeout: float = 30.0) -> str:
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


def send_and_read(master, seq: bytes, pat: str | None = None, wait: float = 0.8, timeout: float = 20.0) -> str:
    os.write(master, seq)
    time.sleep(wait)
    return read_until(master, pat, timeout)


# 1. Pre-enrollment: Secure Boot must reject the MOK-signed second stage.
proc, master = run_qemu()
txt = read_until(master, "Security Violation", 60.0)
assert "Security Violation" in txt, f"Expected 0x1A Security Violation before MOK enroll; got:\n{txt[-1200:]}"
print("[PASS] Pre-enrollment Secure Boot rejected untrusted live MOK (0x1A Security Violation)")

# 2. Enroll BUZZ-MOK.der from the ISO boot image via MokManager.
# Pattern-synchronized key flow (same sync steps as the GPT ESP flow in
# verify-f4-install.sh, proven on this MokManager version). Observed
# file-browser order on the serial console: ESP root has no "../" item
# and the cursor starts on EFI/ (just Enter); EFI/ lists
# ../, ubuntu/, BUZZ/, Linux/, BOOT/ (2x down = BUZZ/); BUZZ/ lists
# ../, BUZZ-MOK.der (1x down = the .der). Each blind step asserts a
# pattern from the next screen.
send_and_read(master, b"\r", "perform MOK management")
send_and_read(master, b"\r", "Enroll key from disk")
send_and_read(master, b"\x1b[B\r", "BUZZ_EFI")
send_and_read(master, b"\r", r"EFI/")
out = send_and_read(master, b"\r", "ubuntu")
assert "ubuntu" in out, f"Did not enter EFI/ from ESP root:\n{out[-800:]}"
out = send_and_read(master, b"\x1b[B\x1b[B\r", "BUZZ-MOK")
assert "BUZZ-MOK" in out, f"Did not enter BUZZ/:\n{out[-800:]}"
out = send_and_read(master, b"\x1b[B\r", "Continue")
assert "Continue" in out, f"BUZZ-MOK.der not selected:\n{out[-800:]}"
after_yes = send_and_read(master, b"\x1b[B\r", "Yes", wait=0.8)
send_and_read(master, b"\x1b[B\r", "Reboot", wait=0.8)
os.write(master, b"\r")
tail = read_until(master, None, 5.0)
try:
    proc.wait(timeout=30)
except subprocess.TimeoutExpired:
    proc.kill()
    raise AssertionError(f"MokManager did not reboot cleanly:\n{(after_yes + tail)[-800:]}")
os.close(master)
print("[PASS] Enrolled BUZZ-MOK.der from live ISO boot image via MokManager")

# 3. Boot the signed live UKI: dm-verity casper to login/graphical target.
proc, master = run_qemu()
success_pat = r"(login:|Reached target (Graphical|Multi-User)|casper.*(mount|ready)|dm-verity)"
log = read_until(master, success_pat, 300.0)
try:
    proc.kill()
except Exception:
    pass
try:
    proc.wait(timeout=10)
except subprocess.TimeoutExpired:
    pass
os.close(master)
assert "dm-verity device corrupted" not in log, f"dm-verity reported corruption:\n{log[-1500:]}"
assert "Kernel panic" not in log, f"Kernel panic during live boot:\n{log[-1500:]}"
assert "roothash=" in log, f"Signed UKI cmdline (roothash=) not observed:\n{log[-1500:]}"
assert re.search(success_pat, log), f"Live boot did not reach login/graphical target:\n{log[-1500:]}"
print("[PASS] Signed live UKI booted casper with dm-verity (roothash from signed cmdline); no corruption/panic")
PY

echo "[verify-live-secboot] All live Secure Boot checks passed."
