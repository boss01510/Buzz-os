#!/usr/bin/env bash
set -euo pipefail

# Phase F5 Live Verification inside QEMU/KVM (Ubuntu 26.04 kernel 7.0.0-14-generic):
#   1. Wine GUI app (notepad.exe) inside bwrap domain (--unshare-net) on Xvfb + zero egress proof.
#   2. Waydroid: binder_linux kernel module (/dev/binder*), repo.waydro.id resolute package install,
#      and waydroid-setup.sh --fdroid --init + waydroid container start.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

for tool in qemu-system-x86_64 podman python3; do
    if ! command -v "${tool}" >/dev/null 2>&1; then
        echo "[ERROR] Missing ${tool}" >&2
        exit 1
    fi
done

CONTAINER_IMAGE="${BUZZ_BUILDER_IMAGE:-localhost/buzz-rootfs-ready}"
APT_CACHE="${ROOT_DIR}/build/f5-apt-cache"
mkdir -p "${ROOT_DIR}/build" "${APT_CACHE}/partial"
WORK_TMP="$(mktemp -d "${ROOT_DIR}/build/f5-verify.XXXXXX")"
WD_CACHE="${ROOT_DIR}/build/f5-waydroid-cache"
mkdir -p "${WD_CACHE}/images"
cache_waydroid_images() {
    # Preserve downloaded OTA images across runs (debugfs dump from the
    # guest ext4 disk) so the ~1-2 GB download happens at most once.
    [[ -f "${DISK_IMG:-}" ]] || return 0
    [[ -s "${WD_CACHE}/images/system.img" ]] && return 0
    mkdir -p "${WD_CACHE}/stage"
    debugfs -R "rdump /var/lib/waydroid ${WD_CACHE}/stage" "${DISK_IMG}" >/dev/null 2>&1 || true
    if [[ -d "${WD_CACHE}/stage/waydroid" ]]; then
        cp -a "${WD_CACHE}/stage/waydroid/." "${WD_CACHE}/" 2>/dev/null || true
    fi
    rm -rf "${WD_CACHE}/stage"
}
trap 'cache_waydroid_images; rm -rf "${WORK_TMP}"' EXIT

echo "[verify-f5] Preparing writable Ubuntu 26.04 test rootfs + ext4 disk inside container..."
podman run --rm -v "${ROOT_DIR}:/workspace" -v "${WORK_TMP}:/worktmp" -v "${APT_CACHE}:/workapt" -v "${WD_CACHE}:/workwd" "${CONTAINER_IMAGE}" bash -c '
set -euo pipefail
export BUZZ_WORK_DIR=/tmp/f5_work
export BUZZ_OUT_DIR=/tmp/f5_out
mkdir -p "${BUZZ_WORK_DIR}" "${BUZZ_OUT_DIR}" /workapt/partial
cp -a /tmp/buzz-work/rootfs "${BUZZ_WORK_DIR}/rootfs"

/workspace/scripts/02-customize.sh >/dev/null

rm -f "${BUZZ_WORK_DIR}/rootfs/etc/resolv.conf"
cp -L /etc/resolv.conf "${BUZZ_WORK_DIR}/rootfs/etc/resolv.conf"
mkdir -p "${BUZZ_WORK_DIR}/rootfs/var/cache/apt/archives/partial"
cp -an /workapt/*.deb "${BUZZ_WORK_DIR}/rootfs/var/cache/apt/archives/" 2>/dev/null || true
cp -an /workapt/partial/* "${BUZZ_WORK_DIR}/rootfs/var/cache/apt/archives/partial/" 2>/dev/null || true
chroot "${BUZZ_WORK_DIR}/rootfs" bash -c "
    apt-get -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20 update -qq &&
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20 -o Acquire::Retries=5 \
        install -y -qq --no-install-recommends \
        wine wine64 xvfb x11-utils waydroid curl dbus-x11 weston
"
cp -an "${BUZZ_WORK_DIR}/rootfs/var/cache/apt/archives/"*.deb /workapt/ 2>/dev/null || true
rm -rf "${BUZZ_WORK_DIR}/rootfs/var/cache/apt/archives/"*.deb "${BUZZ_WORK_DIR}/rootfs/var/cache/apt/archives/partial" 2>/dev/null || true
# Use standard QEMU user-net DNS (10.0.2.3) inside test VM
printf "nameserver 10.0.2.3\n" > "${BUZZ_WORK_DIR}/rootfs/etc/resolv.conf"
printf "0123456789abcdef0123456789abcdef\n" > "${BUZZ_WORK_DIR}/rootfs/etc/machine-id"
chroot "${BUZZ_WORK_DIR}/rootfs" bash -c "
    id buzztest >/dev/null 2>&1 || useradd -m -s /bin/bash buzztest
    echo root:buzztest | chpasswd
"
mkdir -p "${BUZZ_WORK_DIR}/rootfs/etc/systemd/system/serial-getty@ttyS0.service.d"
cat > "${BUZZ_WORK_DIR}/rootfs/etc/systemd/system/serial-getty@ttyS0.service.d/autologin.conf" <<EOF
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin root --noclear %I 115200,38400,9600 vt220
EOF

cp -f "$(ls "${BUZZ_WORK_DIR}"/rootfs/boot/vmlinuz-* | sort -V | tail -n1)" /worktmp/vmlinuz
cp -f "$(ls "${BUZZ_WORK_DIR}"/rootfs/boot/initrd.img-* | sort -V | tail -n1)" /worktmp/initrd
if [[ -s /workwd/images/system.img && -s /workwd/images/vendor.img ]]; then
    mkdir -p "${BUZZ_WORK_DIR}/rootfs/var/lib/waydroid"
    cp -a /workwd/. "${BUZZ_WORK_DIR}/rootfs/var/lib/waydroid/"
fi
truncate -s 10G /worktmp/f5-disk.img
mke2fs -q -t ext4 -d "${BUZZ_WORK_DIR}/rootfs" /worktmp/f5-disk.img
'

DISK_IMG="${WORK_TMP}/f5-disk.img"

echo "[verify-f5] Booting Ubuntu 26.04 VM (2048 MB RAM, KVM, user-net) to test Wine+bwrap and Waydroid..."
python3 -u - "${WORK_TMP}/vmlinuz" "${WORK_TMP}/initrd" "${DISK_IMG}" <<'PY'
import os
import pty
import re
import select
import subprocess
import sys
import time

vmlinuz, initrd, disk = sys.argv[1:4]
master, slave = pty.openpty()
proc = subprocess.Popen(
    [
        "qemu-system-x86_64",
        "-machine", "q35,accel=kvm",
        "-cpu", "host",
        "-smp", "2",
        "-m", "2048",
        "-display", "none",
        "-serial", "stdio",
        "-no-reboot",
        "-netdev", "user,id=net0",
        "-device", "virtio-net-pci,netdev=net0",
        "-kernel", vmlinuz,
        "-initrd", initrd,
        "-append", "root=/dev/vda rw console=ttyS0,115200n8",
        "-drive", f"file={disk},if=virtio,format=raw,cache=writeback",
    ],
    stdin=slave,
    stdout=slave,
    stderr=slave,
    close_fds=True,
)
os.close(slave)


def read_until(pat: str, timeout: float = 90.0) -> str:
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
                clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out.decode("utf-8", errors="replace"))
                if re.search(pat, clean):
                    return clean
            except OSError:
                break
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out.decode("utf-8", errors="replace"))


def run_guest(cmd: str, marker: str, timeout: float = 60.0) -> str:
    os.write(master, (cmd + f"; printf '{marker}=%d\\n' $?\n").encode())
    out = read_until(rf"\n{marker}=\d+", timeout)
    m = re.search(rf"{marker}=(\d+)", out)
    if not m or m.group(1) != "0":
        raise AssertionError(f"Guest command failed ({cmd}):\n{out[-2000:]}")
    return out


boot = read_until(r"root@[A-Za-z0-9_.-]+:~#", 90.0)
assert re.search(r"root@[A-Za-z0-9_.-]+:~#", boot), f"Did not reach root shell:\n{boot[-1200:]}"
print("[PASS] Booted Ubuntu 26.04 VM (kernel 7.0.0-14-generic)")

# 1. Verify Wine GUI app (notepad.exe) inside bwrap domain on Xvfb + zero egress
# bwrap-buzz AppArmor policy forbids /home/** and permits /var/lib/buzz/domains/**.
run_guest(
    "mkdir -p /var/lib/buzz/domains/app-wine-notepad && chown -R buzztest:buzztest /var/lib/buzz/domains/app-wine-notepad",
    "WINE_DIR",
    timeout=20.0,
)
wine_cmd = (
    "mkdir -p /run/user/1000 && chown buzztest:buzztest /run/user/1000 && chmod 700 /run/user/1000; "
    "su - buzztest -c 'export HOME=/home/buzztest XDG_RUNTIME_DIR=/run/user/1000; "
    "rm -f /tmp/.X99-lock; "
    "Xvfb :99 -screen 0 1280x720x24 >/tmp/xvfb.log 2>&1 & "
    "XPID=$!; sleep 2; "
    "DISPLAY=:99 /usr/local/libexec/buzz-runtimes/wine-wrapper.sh /var/lib/buzz/domains/app-wine-notepad notepad.exe >/tmp/wine.log 2>&1 & "
    "WPID=$!; "
    "OK=0; for i in $(seq 1 60); do "
    "  if xwininfo -display :99 -root -tree 2>/dev/null | grep -qi notepad; then OK=1; break; fi; "
    "  sleep 1; "
    "done; "
    "xwininfo -display :99 -root -tree 2>/dev/null | grep -i notepad || true; "
    "kill $WPID $XPID 2>/dev/null || true; "
    "test $OK -eq 1'"
)
try:
    out = run_guest(wine_cmd, "WINE_GUI", timeout=90.0)
except AssertionError:
    run_guest("dmesg | grep -i -E 'DENIED|apparmor|bwrap' | tail -n 20 || true", "WINE_DBG", timeout=15.0)
    raise
win_lines = [
    ln.strip()
    for ln in out.splitlines()
    if "notepad" in ln.lower() and "wine-wrapper.sh" not in ln and "grep" not in ln
]
print("[PASS] Real Wine GUI app (notepad.exe) rendered inside bwrap domain on Xvfb:\n  " + "\n  ".join(win_lines or ["notepad window mapped"]))

# Verify --unshare-net has zero egress (even from inside bwrap wine-wrapper)
net_cmd = (
    "su - buzztest -c '"
    "! bwrap --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 "
    "--ro-bind-try /etc /etc --dev /dev --proc /proc --unshare-user --unshare-net "
    "curl -sf --max-time 3 http://1.1.1.1 >/dev/null 2>&1'"
)
run_guest(net_cmd, "WINE_NO_NET", timeout=20.0)
print("[PASS] Verified bwrap --unshare-net blocks network egress")

# 2. Verify binder_linux module + binderfs, Waydroid package from repo.waydro.id, and waydroid-setup.sh --fdroid
binder_out = run_guest(
    "modprobe binder_linux && "
    "(test -e /dev/binder || (mkdir -p /dev/binderfs && (mountpoint -q /dev/binderfs || mount -t binder binder /dev/binderfs))) && "
    "grep -w binder /proc/filesystems && "
    "(ls -la /dev/binder* /dev/binderfs/* 2>/dev/null || true)",
    "BINDER_CHK",
)
print("[PASS] Loaded native Ubuntu 26.04 binder_linux kernel module + binderfs:\n" + "\n".join(binder_out.strip().splitlines()[-6:-1]))

# Allow QEMU guest networking for Waydroid F-Droid image download + init.
# Bandwidth measured 0.5-5.6 MB/s for the ~1 GB OTA images, so allow 60 min
# (the old 420 s timeout always failed mid-download).
wd_init = run_guest(
    "(test -s /var/lib/waydroid/images/system.img && test -s /var/lib/waydroid/images/vendor.img) || { for a in 1 2 3; do BUZZ_WAYLAND_OVERRIDE=wayland /usr/local/libexec/buzz-runtimes/waydroid-setup.sh --fdroid --init && break; sleep 5; done; }; "
    "ls -la /var/lib/waydroid/images/",
    "WD_INIT",
    timeout=3600.0,
)
print("[PASS] Waydroid initialized (--fdroid / VANILLA), images:\n" + "\n".join(wd_init.strip().splitlines()[-5:-1]))

# A root `waydroid container start` alone leaves Session: STOPPED (observed).
# Start a full session as root (matching the root-owned init state) with
# XDG_RUNTIME_DIR + a weston X11-backend compositor on Xvfb, require RUNNING.
wd_session = run_guest(
    "export HOME=/root XDG_RUNTIME_DIR=/run/user/0 DISPLAY=:99 WAYLAND_DISPLAY=wayland-0; "
    "mkdir -p /run/user/0; "
    "rm -f /tmp/.X99-lock; "
    "Xvfb :99 -screen 0 1280x720x24 >/tmp/xvfb.log 2>&1 & "
    "sleep 2; "
    "apparmor_parser -rWT /etc/apparmor.d/lxc-waydroid /etc/apparmor.d/lxc-containers 2>/dev/null || true; sysctl -w kernel.apparmor_restrict_unprivileged_userns=0 >/dev/null 2>&1 || true; "
    "modprobe bridge loop binder_linux 2>/dev/null || true; mkdir -p /run/user/0/pulse /root/.local/share/waydroid/data; touch /run/user/0/pulse/native; "
    "weston --socket=wayland-0 --backend=x11 --use-pixman >/tmp/weston.log 2>&1 & sleep 3; "
    "nohup waydroid session start >/tmp/waydroid-session.log 2>&1 & "
    "for i in $(seq 1 60); do waydroid status 2>/dev/null | grep -qi running && break; sleep 1; done; "
    "waydroid status; "
    "grep -iE 'error|fail|denied|apparmor|cannot|mount' /var/lib/waydroid/waydroid.log 2>/dev/null | head -10; "
    "waydroid status | grep -qi running",
    "WD_SESSION",
    timeout=180.0,
)
print("[PASS] Waydroid session running:\n" + "\n".join(wd_session.strip().splitlines()[-8:-1]))

os.write(master, b"poweroff\n")
proc.wait(timeout=20)
os.close(master)
PY
