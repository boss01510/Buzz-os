# Phase F0 Checklist — Decisions, Host Checks & Security Spike

## A. Host Build Tools (Linux Dev Machine)
- [x] Verify `/dev/kvm` and >= 40 GB free disk (`46 GB` free + `/dev/kvm` confirmed)
- [x] Install host tooling (`podman`, `qemu-system-x86_64`, `qemu-img`, `ovmf`, `make`, `git`, `shellcheck`, `nft`, `systemd-analyze`) — `./scripts/check-host.sh` passes

## B. Ubuntu 26.04 (`resolute`) Archive Checks (Verified 2026-12-16/17)
- [x] Kernel package confirmed: `linux-image-generic` / `linux-generic-hwe-26.04` (`7.0.0-14.14` in `resolute`, `7.0.0-48.48` in `resolute-updates`)
- [x] `binder` IPC module confirmed **natively present** in stock 26.04 kernel: `/lib/modules/7.0.0-14-generic/kernel/drivers/android/binder_linux.ko.zst` (DKMS/MOK fallback not required for stock kernel)
- [x] Plasma 6.6 package versions confirmed: `plasma-desktop`, `kwin-wayland`, `sddm`, `xwayland`, `konsole` (`4:6.6.4` in `resolute`, `4:6.6.7` in `resolute-updates`), `Baloo` disabled via `/etc/xdg/baloofilerc`
- [x] Package name corrections applied: `polkitd` (`127-2ubuntu1`) replaces `policykit-1`; `systemd-zram-generator` (`1.2.1-2`) replaces `zram-generator`
- [x] `snapd` blocked at `Pin-Priority: -1` in `config/apt/preferences` (not installed in `1,075`-package rootfs)
- [x] Confirm Waydroid upstream repository release slug for `resolute` — `https://repo.waydro.id resolute main` (verified 2026-12-17; not in Ubuntu 26.04 universe)
- [ ] Record 26.04 `kernel.apparmor_restrict_unprivileged_userns` sysctl inside live VM (expected default `1`; image pins `1` in `config/sysctl/90-buzz-hardening.conf`)

## C. Phase F0 Security Spike Results
- [x] Built deterministic `filesystem.squashfs` (`1629.24 MiB`) + `dm-verity` hash tree (`filesystem.verity`) inside `1747 MiB` hybrid ISO (`<= 4608 MiB` gate)
- [x] Booted real **Feather Plasma 6.6 Wayland** (`sddm` → `startplasma-wayland` → `kwin_wayland` + `Xwayland` + `plasmashell`) on **2048 MB QEMU/KVM** (`1962 MiB` usable): measured **`870 MiB` used / `1092 MiB` available + `980 MiB` zram swap** (`<= 2000 MiB` gate PASSED)
- [x] Prototyped `fanotify` watchpoint (`EXE-IN-DATA`) + eBPF tracepoint skeleton (`buzz-pkg/buzzd/`) and verified `< 2 s` freeze + rollback in `make drill`
- [x] Spike `shim → systemd-boot (MOK) → UKI (MOK)` live slot switch & TPM2 enrollment in Phase F1/F4 (QEMU Secure Boot MOK enrollment + Slot B -> Slot B -> automatic fallback to Slot A verified via `scripts/verify-secboot-ab.sh`; QEMU F4 install + TPM2 PCR `4+7+14` enrollment/auto-unlock + Snapper restore verified via `scripts/verify-f4-install.sh`)
- [ ] Run trademark search for "Buzz OS" and resolve `ID_LIKE="ubuntu"` IPR counsel review (Phase F8)
