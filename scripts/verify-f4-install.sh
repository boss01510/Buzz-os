#!/usr/bin/env bash
set -euo pipefail

# Phase F4 End-to-End Verification in QEMU UEFI + Secure Boot + swtpm TPM2:
#   1. Starts swtpm TPM2 emulator inside podman.
#   2. Prepares signed EROFS root-a, dm-verity verity-a, and shim -> systemd-boot (MOK) -> signed UKI ESP.
#   3. Runs install-fortress-disk.sh inside QEMU (with real kernel, dm-crypt, Btrfs, TPM2)
#      against a 32 GiB buzz-disk-26.04.qcow2.
#   4. Boots the installed 32 GiB disk under UEFI+Secure Boot + swtpm:
#      - Enrolls MOK via MokManager.
#      - Boot 1: unlocks LUKS2 state with passphrase, verifies ro dm-verity EROFS root,
#        verifies Btrfs subvolumes (@var, @home, @domains, @snapshots), enrolls TPM2 PCRs 4+7+14,
#        creates a Snapper snapshot, mutates a file, and restores the Snapper snapshot.
#      - Boot 2: verifies TPM2 PCR 4+7+14 auto-unlocks buzz-state without passphrase prompt!

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

OVMF_CODE="/usr/share/OVMF/OVMF_CODE_4M.secboot.fd"
OVMF_VARS_SRC="/usr/share/OVMF/OVMF_VARS_4M.ms.fd"

for tool in qemu-system-x86_64 qemu-img sfdisk mkfs.vfat mcopy podman python3; do
    if ! command -v "${tool}" >/dev/null 2>&1; then
        echo "[ERROR] Missing ${tool}" >&2
        exit 1
    fi
done
if [[ ! -f "${OVMF_CODE}" || ! -f "${OVMF_VARS_SRC}" ]]; then
    echo "[ERROR] Missing OVMF Secure Boot firmware" >&2
    exit 1
fi

CONTAINER_IMAGE="${BUZZ_BUILDER_IMAGE:-localhost/buzz-rootfs-ready}"
mkdir -p "${ROOT_DIR}/build"
WORK_TMP="$(mktemp -d "${ROOT_DIR}/build/f4-verify.XXXXXX")"
SWTPM_NAME="buzz-f4-swtpm-$$"
cleanup() {
    podman stop -t 2 "${SWTPM_NAME}" >/dev/null 2>&1 || true
    rm -rf "${WORK_TMP}"
}
trap cleanup EXIT

SWTPM_DIR="${WORK_TMP}/swtpm"
mkdir -p "${SWTPM_DIR}" "${WORK_TMP}/payload"

echo "[verify-f4] Starting swtpm TPM2 emulator (${SWTPM_NAME})..."
podman run -d --name "${SWTPM_NAME}" --rm -v "${SWTPM_DIR}:/swtpm" \
    localhost/buzz-os-builder bash -c \
    "apt-get update -qq && apt-get install -y --no-install-recommends swtpm >/dev/null && while true; do swtpm socket --tpmstate dir=/swtpm --ctrl type=unixio,path=/swtpm/swtpm-sock --tpm2; done" >/dev/null

for _ in $(seq 1 600); do
    [[ -S "${SWTPM_DIR}/swtpm-sock" ]] && break
    sleep 0.5
done
if [[ ! -S "${SWTPM_DIR}/swtpm-sock" ]]; then
    echo "[ERROR] swtpm socket did not come up in time." >&2
    exit 1
fi

echo "[verify-f4] Building target rootfs, EROFS + dm-verity, and MOK-signed UKI..."
podman run --rm -v "${ROOT_DIR}:/workspace" -v "${WORK_TMP}:/worktmp" "${CONTAINER_IMAGE}" bash -c '
set -euo pipefail
export BUZZ_WORK_DIR=/tmp/f4_work
export BUZZ_OUT_DIR=/tmp/f4_out
mkdir -p "${BUZZ_WORK_DIR}" "${BUZZ_OUT_DIR}" /tmp/f4_esp
cp -a /tmp/buzz-work/rootfs "${BUZZ_WORK_DIR}/rootfs"

# Install F4 target packages into the ephemeral target rootfs
rm -f "${BUZZ_WORK_DIR}/rootfs/etc/resolv.conf"
cp -L /etc/resolv.conf "${BUZZ_WORK_DIR}/rootfs/etc/resolv.conf"
chroot "${BUZZ_WORK_DIR}/rootfs" bash -c "
    apt-get update -qq &&
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        systemd-cryptsetup systemd-repart erofs-utils systemd-boot-tools systemd-boot-efi >/dev/null &&
    apt-get clean
"
ln -sf /run/systemd/resolve/stub-resolv.conf "${BUZZ_WORK_DIR}/rootfs/etc/resolv.conf"

/workspace/scripts/02-customize.sh
/workspace/scripts/buzz-calamares-fortress.sh --root "${BUZZ_WORK_DIR}/rootfs" --fortress-mounts

# Ensure deterministic non-empty machine-id and root shell access for automated F4 serial verification
printf "0123456789abcdef0123456789abcdef\n" > "${BUZZ_WORK_DIR}/rootfs/etc/machine-id"
chroot "${BUZZ_WORK_DIR}/rootfs" bash -c "echo root:buzztest | chpasswd"
mkdir -p "${BUZZ_WORK_DIR}/rootfs/etc/systemd/system/serial-getty@ttyS0.service.d"
cat > "${BUZZ_WORK_DIR}/rootfs/etc/systemd/system/serial-getty@ttyS0.service.d/autologin.conf" <<EOF
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin root --noclear %I 115200,38400,9600 vt220
EOF

# Seed /var into var_seed.tar, then clear /var inside root-a (mounted from buzz-state @var at runtime)
tar -C "${BUZZ_WORK_DIR}/rootfs/var" -cf /worktmp/payload/var_seed.tar .

# Pack read-only EROFS root + dm-verity hash tree
mkfs.erofs -zzstd /worktmp/payload/root-a.erofs "${BUZZ_WORK_DIR}/rootfs" >/dev/null
veritysetup format /worktmp/payload/root-a.erofs /worktmp/payload/verity-a.img \
    > /worktmp/payload/verity-meta.txt
ROOT_HASH="$(awk "/^Root hash:/ {print \$3}" /worktmp/payload/verity-meta.txt)"
echo "${ROOT_HASH}" > /worktmp/payload/roothash.txt

/workspace/scripts/build-uki-ab.sh \
    --installed --slot A --version 26.04.1 --roothash "${ROOT_HASH}" \
    --sign --prepare-esp /tmp/f4_esp \
    --cmdline-extra "console=ttyS0,115200n8 systemd.show_status=1" \
    --output /tmp/f4_uki.efi

tar -C /tmp/f4_esp -cf /worktmp/payload/esp.tar .
cp -f "$(ls "${BUZZ_WORK_DIR}"/rootfs/boot/vmlinuz-* | sort -V | tail -n1)" /worktmp/vmlinuz
cp -f "$(ls "${BUZZ_WORK_DIR}"/rootfs/boot/initrd.img-* | sort -V | tail -n1)" /worktmp/initrd
cp -f "${BUZZ_WORK_DIR}/rootfs/usr/sbin/veritysetup" /worktmp/veritysetup || true
'

echo "[verify-f4] Creating 32 GiB sparse target disk + installer payload disk..."
TARGET_DISK="${WORK_TMP}/buzz-disk-${BUZZ_OS_VERSION}.raw"
PAYLOAD_DISK="${WORK_TMP}/payload.img"
truncate -s "${DISK_FLOOR_GB}G" "${TARGET_DISK}"

# The installer payload (root-a.erofs is ~1.8 GiB) exceeds FAT32's practical
# limits, so ship it on an ext4 image created with mke2fs -d.
cp -f "${ROOT_DIR}/scripts/install-fortress-disk.sh" "${WORK_TMP}/payload/install-fortress-disk.sh"
chmod 755 "${WORK_TMP}/payload/install-fortress-disk.sh"
printf 'buzz-f4-luks-pass' > "${WORK_TMP}/payload/luks.key"

rm -f "${WORK_TMP}/payload.img"
PAYLOAD_MB="$(du -sm "${WORK_TMP}/payload" | awk '{print $1 + 512}')"
truncate -s "${PAYLOAD_MB}M" "${PAYLOAD_DISK}"
/usr/sbin/mke2fs -q -t ext4 -d "${WORK_TMP}/payload" "${PAYLOAD_DISK}"

# Append /f4_init to initrd so QEMU runs install-fortress-disk.sh against /dev/vda under the real kernel.
rm -f "${WORK_TMP}/initrd.f4"
python3 - "${WORK_TMP}" <<'PY'
import gzip, stat, sys
from pathlib import Path

work = Path(sys.argv[1])
# Wrap /init: run normal initramfs setup via init-top/udev, or simply run udevd + install inside a tiny /f4-install-init!
f4_init = b"""#!/bin/sh
set -eu
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
mkdir -p /dev /proc /sys /run /tmp /mnt/pay /mnt/rofs
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
/usr/lib/systemd/systemd-udevd --daemon
modprobe -q virtio_blk ext4 erofs dm-mod dm-crypt dm-verity btrfs || true
udevadm trigger --subsystem-match=block
udevadm settle
for i in $(seq 1 20); do
    [ -b /dev/vda ] && [ -b /dev/vdb ] && break
    sleep 0.5
done
mount -t ext4 -o ro /dev/vdb /mnt/pay
mount -t erofs -o ro /mnt/pay/root-a.erofs /mnt/rofs
mount --bind /dev /mnt/rofs/dev
mount --bind /proc /mnt/rofs/proc
mount --bind /sys /mnt/rofs/sys
mount -t tmpfs tmpfs /mnt/rofs/tmp
mount -t tmpfs tmpfs /mnt/rofs/run
mount --bind /mnt/pay /mnt/rofs/mnt
echo "=== BUZZ_F4_INSTALL_START ==="
chroot /mnt/rofs /mnt/install-fortress-disk.sh \
    --device /dev/vda \
    --root-img /mnt/root-a.erofs \
    --verity-img /mnt/verity-a.img \
    --esp-tar /mnt/esp.tar \
    --var-seed /mnt/var_seed.tar \
    --luks-key-file /mnt/luks.key \
    --recovery-key-out /tmp/recovery.key
echo "RECOVERY_KEY=$(cat /mnt/rofs/tmp/recovery.key)"
sync
umount /mnt/rofs/mnt /mnt/rofs/run /mnt/rofs/tmp /mnt/rofs/sys /mnt/rofs/proc /mnt/rofs/dev /mnt/rofs /mnt/pay || true
sync
echo "=== BUZZ_F4_INSTALL_OK ==="
sleep 0.5
echo 1 > /proc/sys/kernel/sysrq 2>/dev/null || true
echo o > /proc/sysrq-trigger 2>/dev/null || true
while true; do sleep 1; done
"""
buf = bytearray()
for idx, (name, mode, data) in enumerate([("f4_init", stat.S_IFREG | 0o755, f4_init)], 1):
    nb = name.encode() + b"\x00"
    hdr = f"070701{idx:08x}{mode:08x}{0:08x}{0:08x}{1:08x}{0:08x}{len(data):08x}{0:08x}{0:08x}{0:08x}{0:08x}{len(nb):08x}{0:08x}".encode()
    buf.extend(hdr + nb)
    while len(buf) % 4: buf.append(0)
    buf.extend(data)
    while len(buf) % 4: buf.append(0)
trailer = b"TRAILER!!!\x00"
buf.extend(f"070701{999:08x}{0:08x}{0:08x}{0:08x}{1:08x}{0:08x}{0:08x}{0:08x}{0:08x}{0:08x}{0:08x}{len(trailer):08x}{0:08x}".encode() + trailer)
while len(buf) % 512: buf.append(0)
extra = gzip.compress(bytes(buf))
(work / "initrd.f4").write_bytes((work / "initrd").read_bytes() + extra)
PY

echo "[verify-f4] Installing Fortress layout onto 32 GiB disk inside QEMU..."
python3 - "${WORK_TMP}" "${TARGET_DISK}" "${PAYLOAD_DISK}" <<'PY'
import re, subprocess, sys, time
from pathlib import Path

work, target_disk, payload_disk = sys.argv[1:4]
log_path = Path(work) / "install.log"
log_path.write_text("", encoding="utf-8")
proc = subprocess.Popen([
    "qemu-system-x86_64",
    "-machine", "q35,accel=kvm", "-cpu", "host", "-smp", "2", "-m", "2048",
    "-display", "none", "-serial", f"file:{log_path}", "-no-reboot",
    "-kernel", f"{work}/vmlinuz",
    "-initrd", f"{work}/initrd.f4",
    "-append", "rdinit=/f4_init console=ttyS0,115200n8 panic=1",
    "-drive", f"file={target_disk},if=virtio,format=raw,cache=writeback",
    "-drive", f"file={payload_disk},if=virtio,format=raw,readonly=on",
])
deadline = time.time() + 180.0
ok = False
while time.time() < deadline:
    txt = log_path.read_text(errors="replace")
    if "BUZZ_F4_INSTALL_OK" in txt:
        ok = True
        break
    if proc.poll() is not None:
        break
    time.sleep(1.0)
if ok and proc.poll() is None:
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.terminate()
elif proc.poll() is None:
    proc.terminate()
if proc.poll() is None:
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
if not ok:
    print("[FAIL] Installer did not complete; tail of install.log:", file=sys.stderr)
    print(log_path.read_text(errors="replace")[-3000:], file=sys.stderr)
    sys.exit(1)
PY
echo "[PASS] Installed LUKS2 state, A/B verified root slots, ESP UKI, and Btrfs subvolumes to 32 GiB disk."
/usr/sbin/sfdisk -l "${TARGET_DISK}" | head -n 20
mdir -i "${TARGET_DISK}@@1M" ::/EFI/BOOT ::/EFI/Linux || { tail -n 50 "${WORK_TMP}/install.log"; exit 1; }

# Now boot the installed 32 GiB disk under UEFI + Secure Boot + swtpm TPM2!
OVMF_VARS="${WORK_TMP}/ovmf-vars.fd"
cp -f "${OVMF_VARS_SRC}" "${OVMF_VARS}"

python3 - "${OVMF_CODE}" "${OVMF_VARS}" "${TARGET_DISK}" "${SWTPM_DIR}/swtpm-sock" <<'PY'
import os
import pty
import re
import select
import subprocess
import sys
import time

ovmf_code, ovmf_vars, target_disk, swtpm_sock = sys.argv[1:5]


def run_installed_qemu():
    for _ in range(40):
        if os.path.exists(swtpm_sock):
            break
        time.sleep(0.1)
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
            "-chardev", f"socket,id=chrtpm,path={swtpm_sock}",
            "-tpmdev", "emulator,id=tpm0,chardev=chrtpm",
            "-device", "tpm-tis,tpmdev=tpm0",
            "-drive", f"if=pflash,format=raw,readonly=on,file={ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={ovmf_vars}",
            "-drive", f"file={target_disk},if=virtio,format=raw,cache=writeback",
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


# 1. Enroll MOK via MokManager
proc, master = run_installed_qemu()
txt = read_until(master, "Security Violation", 30.0)
assert "Security Violation" in txt, f"Expected 0x1A Security Violation before MOK enroll; got:\n{txt[-1200:]}"

def send_and_read(seq: bytes, pat: str | None = None, wait: float = 0.8, timeout: float = 6.0) -> str:
    os.write(master, seq)
    time.sleep(wait)
    return read_until(master, pat, timeout)

def parse_menu_items(text: str) -> list[str]:
    raw = re.findall(r"│\s*([^│\n]+?)\s*│", text)
    items: list[str] = []
    for item in raw:
        item = item.strip()
        if not item or item in ("ERROR", "OK"):
            continue
        if item == "../":
            items = ["../"]
        elif item not in items:
            items.append(item)
    return items

def select_item(menu_text: str, target: str, next_pat: str | None = None) -> str:
    items = parse_menu_items(menu_text)
    assert target in items, f"Could not find {target!r} in MokManager menu {items}\n{menu_text[-600:]}"
    idx = items.index(target)
    for _ in range(idx):
        os.write(master, b"\x1b[B")
        time.sleep(0.1)
    return send_and_read(b"\r", next_pat, wait=1.0)

send_and_read(b"\r", "perform MOK management")
send_and_read(b"\r", "Enroll key from disk")
send_and_read(b"\x1b[B\r", "BUZZ_ESP")
root_menu = send_and_read(b"\r", r"EFI/")
efi_menu = select_item(root_menu, "EFI/", r"BUZZ/")
buzz_menu = select_item(efi_menu, "BUZZ/", "BUZZ-MOK")
select_item(buzz_menu, "BUZZ-MOK.der", "Continue")
send_and_read(b"\x1b[B\r", "Yes", wait=0.8)
after_yes = send_and_read(b"\x1b[B\r", "Reboot", wait=0.8)
os.write(master, b"\r")
tail = read_until(master, None, 5.0)
try:
    proc.wait(timeout=15)
except subprocess.TimeoutExpired:
    proc.kill()
    raise AssertionError(f"MokManager did not reboot cleanly:\n{(after_yes + tail)[-800:]}")
os.close(master)
print("[PASS] Enrolled MOK on installed UEFI Secure Boot disk")

# 2. Boot 1: unlock LUKS2 state with passphrase, enroll TPM2, verify mounts, test Snapper restore
proc, master = run_installed_qemu()
boot1 = read_until(master, r"passphrase.*buzz-state|Please enter passphrase|root@[A-Za-z0-9_.-]+:~#|Enter root password for system maintenance", 75.0)
if "Enter root password for system maintenance" in boot1:
    os.write(master, b"buzztest\r")
    time.sleep(0.5)
    os.write(master, b"systemctl --failed --no-pager; journalctl -b -p err --no-pager | tail -n 30\n")
    diag = read_until(master, "____END____", 5.0)
    raise AssertionError(f"Entered emergency mode on Boot 1:\n{(boot1 + diag)[-2000:]}")
if "passphrase" in boot1.lower() or "enter" in boot1.lower():
    os.write(master, b"buzz-f4-luks-pass\r")
    boot1 += read_until(master, r"root@[A-Za-z0-9_.-]+:~#|Enter root password for system maintenance", 75.0)
if "Enter root password for system maintenance" in boot1:
    os.write(master, b"buzztest\r")
    time.sleep(0.5)
    os.write(master, b"systemctl --failed --no-pager; journalctl -b -p err --no-pager | tail -n 30\n")
    diag = read_until(master, "____END____", 5.0)
    raise AssertionError(f"Entered emergency mode after passphrase on Boot 1:\n{(boot1 + diag)[-2000:]}")
assert re.search(r"root@[A-Za-z0-9_.-]+:~#", boot1), f"Did not reach root shell on Boot 1:\n{boot1[-1200:]}"
print("[PASS] Boot 1 reached installed shell under UEFI Secure Boot + dm-verity root")

def run_guest(cmd: str, marker: str, timeout: float = 20.0) -> str:
    os.write(master, (cmd + f"; echo {marker}=$?\n").encode())
    out = read_until(master, rf"{marker}=\d+", timeout)
    assert f"{marker}=0" in out, f"Guest command failed ({cmd}):\n{out[-1200:]}"
    return out

# Verify dm-verity root + LUKS2 Btrfs subvolumes + TPM2 device
out = run_guest("for p in / /var /home /var/lib/buzz/domains /.snapshots; do findmnt -n -o TARGET,SOURCE,FSTYPE,OPTIONS \"$p\" || exit 1; done", "MNT_CHK")
assert "/dev/mapper/root" in out and "erofs" in out and "ro," in out, out
assert "/dev/mapper/buzz-state" in out and "@var" in out and "@home" in out and "@domains" in out and "@snapshots" in out, out
print("[PASS] Verified dm-verity EROFS ro root + LUKS2 Btrfs subvolumes (@var/@home/@domains/@snapshots)")

out = run_guest("ls -la /sys/class/tpm/tpm0 /run/systemd/tpm2* 2>&1; tpm2_pcrread sha256:4,7,9,11,14; printf 'buzz-f4-luks-pass' > /tmp/k && chmod 600 /tmp/k && /usr/local/libexec/buzz-enroll-tpm2 --device /dev/disk/by-partlabel/buzz-state --unlock-key-file /tmp/k && rm -f /tmp/k && cryptsetup luksDump /dev/disk/by-partlabel/buzz-state | grep -A 15 -iE 'systemd-tpm2|recovery'", "TPM_CHK")
print("[INFO] Boot 1 TPM2 details:\n" + out)
assert "systemd-tpm2" in out.lower() and "recovery" in out.lower(), out
print("[PASS] Enrolled LUKS2 buzz-state in TPM2 (PCRs 4+7+14) with recovery key verified")

# Verify Snapper snapshot creation and restore on /home
out = run_guest(
    "echo 'original-fortress-data' > /home/snapper-test.txt && "
    "S1=$(snapper --no-dbus -c home create -p -d 'f4-baseline') && "
    "echo 'corrupted-data' > /home/snapper-test.txt && "
    "snapper --no-dbus -c home undochange \"${S1}..0\" /home/snapper-test.txt && "
    "cat /home/snapper-test.txt",
    "SNAP_CHK",
)
assert "original-fortress-data" in out, out
print("[PASS] Snapper snapshot created and restored original file content")

os.write(master, b"sync && poweroff\n")
proc.wait(timeout=20)
os.close(master)

# 3. Boot 2: verify TPM2 auto-unlocks buzz-state without any passphrase input!
proc, master = run_installed_qemu()
boot2 = read_until(master, r"root@[A-Za-z0-9_.-]+:~#|Please enter passphrase|Enter root password for system maintenance", 75.0)
if "passphrase" in boot2.lower():
    os.write(master, b"buzz-f4-luks-pass\r")
    boot2_diag = read_until(master, r"root@[A-Za-z0-9_.-]+:~#", 40.0)
    os.write(master, b"SYSTEMD_PAGER=cat journalctl -b -u 'systemd-cryptsetup@*' -u 'systemd-pcr*' --no-pager; ls -la /run/systemd/tpm2* 2>&1; tpm2_pcrread sha256:7,9,11; printf 'DIAG_%s\\n' 'OK'\n")
    boot2_diag += read_until(master, r"\nDIAG_OK", 15.0)
    raise AssertionError(f"Boot 2 prompted for passphrase despite TPM2 enrollment!\n{boot2_diag[-3000:]}")
assert re.search(r"root@[A-Za-z0-9_.-]+:~#", boot2), f"Boot 2 did not auto-unlock via TPM2:\n{boot2[-1200:]}"
os.write(master, b"findmnt -n -o SOURCE /home && poweroff\n")
out2 = read_until(master, r"/dev/mapper/buzz-state", 10.0)
assert "/dev/mapper/buzz-state" in out2
proc.wait(timeout=20)
os.close(master)
print("[PASS] Boot 2 auto-unlocked LUKS2 buzz-state via swtpm TPM2 (PCRs 4+7+14) with zero passphrase!")
PY
