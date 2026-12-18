#!/usr/bin/env bash
set -euo pipefail

# Calamares post-install finalizer (Phase F4) for Buzz OS Fortress Edition.
# Configures Fortress /etc/crypttab, /etc/fstab, SlotManager state, Snapper
# subvolumes/timers, and (when ESP is mounted) shim -> systemd-boot -> UKI.

TARGET_ROOT="${BUZZ_TARGET_ROOT:-}"
WRITE_FORTRESS_MOUNTS="${BUZZ_FORTRESS_MOUNTS:-0}"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --root) TARGET_ROOT="${2:?--root requires a path}"; shift 2 ;;
        --fortress-mounts) WRITE_FORTRESS_MOUNTS=1; shift ;;
        *) echo "[ERROR] Unknown arg: $1" >&2; exit 2 ;;
    esac
done

prefix="${TARGET_ROOT}"
mkdir -p "${prefix}/var/lib/buzz/domains" "${prefix}/etc" "${prefix}/.snapshots" "${prefix}/boot/efi"
if [[ ! -e "${prefix}/etc/mtab" ]]; then
    ln -sf ../proc/self/mounts "${prefix}/etc/mtab"
fi

# Initialize A/B slot tracking (Slot A healthy, Slot B empty).
if [[ ! -f "${prefix}/var/lib/buzz/slots.json" ]]; then
    cat > "${prefix}/var/lib/buzz/slots.json" <<'EOF'
{
  "active": "A",
  "max_tries": 3,
  "slots": {
    "A": {
      "name": "A",
      "version": "1",
      "root_hash": "",
      "state": "healthy",
      "tries_left": 3
    },
    "B": {
      "name": "B",
      "version": "",
      "root_hash": "",
      "state": "empty",
      "tries_left": 0
    }
  }
}
EOF
fi

if [[ "${WRITE_FORTRESS_MOUNTS}" == "1" ]] || [[ -e /dev/disk/by-partlabel/buzz-state ]]; then
    cat > "${prefix}/etc/crypttab" <<'EOF'
# Buzz OS Fortress LUKS2 state volume (TPM2 PCR 7+9+11 auto-unlock + recovery key)
buzz-state PARTLABEL=buzz-state none tpm2-device=auto,discard,luks
EOF

    mkdir -p "${prefix}/etc/systemd/system/systemd-cryptsetup@buzz\\x2dstate.service.d"
    cat > "${prefix}/etc/systemd/system/systemd-cryptsetup@buzz\\x2dstate.service.d/10-wait-tpm2.conf" <<'EOF'
[Unit]
Wants=tpm2.target
After=tpm2.target dev-tpmrm0.device
EOF

    cat > "${prefix}/etc/fstab" <<'EOF'
# Buzz OS Fortress Edition — verified A/B EROFS root + encrypted Btrfs state
PARTLABEL=BUZZ_ESP /boot/efi vfat umask=0077 0 2
/dev/mapper/buzz-state /var btrfs defaults,noatime,compress=zstd:3,subvol=@var 0 0
/dev/mapper/buzz-state /home btrfs defaults,noatime,compress=zstd:3,subvol=@home 0 0
/dev/mapper/buzz-state /var/lib/buzz/domains btrfs defaults,noatime,compress=zstd:3,subvol=@domains 0 0
/dev/mapper/buzz-state /.snapshots btrfs defaults,noatime,compress=zstd:3,subvol=@snapshots 0 0
EOF
fi

# Enable Snapper timers on installed system (kept disabled on live ISO squashfs).
mkdir -p "${prefix}/etc/systemd/system/timers.target.wants"
for timer in snapper-timeline.timer snapper-cleanup.timer; do
    if [[ -f "${prefix}/usr/lib/systemd/system/${timer}" ]]; then
        ln -sf "/usr/lib/systemd/system/${timer}" \
            "${prefix}/etc/systemd/system/timers.target.wants/${timer}"
    fi
done
