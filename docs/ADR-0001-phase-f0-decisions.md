# ADR-0001: Phase F0 Decisions & Workspace Layout (Rev 5 corrections)

**Date:** 2026-12-16
**Status:** Proposed — requires F0 validation before F1 implementation

## 1. Precedence & Workspace
- Merges **Buzz OS Revision 3** and **Revision 4 (Fortress Edition)**; Revision 4 overrides Revision 3 on security domains, verified base, containment protocol, and the Feather memory floor.
- Revision 5 review corrections (see Part 1–3 review) override both where they conflict:
  - Verified boot uses `shim → systemd-boot (MOK-signed) → UKI (MOK-signed)` with the verity root hash and initrd inside the signed UKI. UEFI-only installed system.
  - Read-only verified root means **no runtime system APT**. System changes are signed base updates or verified `systemd-sysext`/`confext`; apps use Flatpak/AppImage/Wine/Android/VM.
  - 2 GB Feather is a Linux-only profile. Fortress minimum is 8 GB; VM profile is 16 GB with an 8 GB host minimum for a 4 GB guest.
  - Snapshots are host-managed outside domain subvolumes; domains get `btrfs qgroup` disk quotas.
- Active Linux development repository scaffolded at `/home/aditya/Documents/buzz-os` (superseding the scratch path in Revision 3 Table 5).

## 2. Decisions (`D1–D10`, `FD1–FD12`)
| ID | Decision | Rev 5 path | Fallback / Gate |
| :--- | :--- | :--- | :--- |
| D1 | Base & Desktop | Ubuntu 26.04 LTS + Kubuntu Plasma (verify 6.6 pin in F0) | Verify installed Plasma version; adjust pin or backport |
| D2 | Snap & Firefox | Flatpak Firefox from Flathub; `snapd` pinned at `-1` | Mozilla APT repo + pin |
| D3 | `buzzd` Language | Python prototype in F6 | Rewrite to Rust/Go if thresholds trip |
| D4 | Android Services | F-Droid default; MicroG opt-in post legal review | No MicroG |
| D5 | Waydroid Source | Upstream repo (verify 26.04 in F0) | Rebuild in Buzz APT repo |
| D6 | Secure Boot | Canonical `shim` → `systemd-boot` (MOK-signed, renamed `grubx64.efi`) → MOK-signed UKI | Document residual initrd/config risk if GRUB is kept |
| D7/FD8 | Disk Encryption | LUKS2 + TPM2 (PCRs `4+7+14` verified on Ubuntu 26.04/systemd 259; `9`/`11` mutate post-cryptsetup via `systemd-pcrnvdone`/`systemd-pcrphase`) + optional PIN + recovery key | Passphrase-only if spike fails |
| D8 | ISO Size Ceiling | `4.5 GiB` (`4608 MiB`) base ISO CI gate; runtimes downloaded separately | Measure in F1; split netinst if needed |
| D9 | X11 Session | Wayland session; XWayland retained for Wine/X11 apps | — |
| D10 | `os-release` IPR | Keep `ID_LIKE="ubuntu debian"` pending F8 counsel | Drop `ubuntu` |
| FD1 | Memory Floor | Feather 2 GB = Linux/Flatpak light only; Fortress 8 GB; Pro 16 GB | `labwc` Wayland fallback if Plasma misses 2 GB gate |
| FD2 | Watchpoints | `fanotify` baseline; eBPF watchpoints opt-in after F0 proves BPF LSM availability | fanotify/inotify only |
| FD3 | Wine Network | Offline by default per prefix (`nftables` and/or netns) | Per-prefix user toggle |
| FD4 | Verified Base | Full-root verity + UKI + A/B via `systemd-sysupdate` | `composefs`/erofs+fs-verity spike; `/usr`-only fallback |
| FD5 | Antivirus | Local diff + watchpoints only (no cloud scanner) | On-demand local ClamAV |
| FD6 | Windows VM | Offered only on `>= 8 GB` host; 4 GB guest | — |
| FD7 | Canary Rollout | Project machines + opt-in testers before wider rollout | More testers / hold update |
| FD9 | Boot Mode | UEFI-only installed system; BIOS only installer/rescue | — |
| FD10 | Snapshots | Host-managed read-only snapshots outside domain subvolumes + qgroup quotas | — |
| FD11 | System Packages | No runtime system APT; signed base/sysext updates only | — |
| FD12 | Waydroid | Documented privileged exception; ship in v1.0, not Feather | Defer if F0/F5 spike fails |

## 3. Linux Host Baseline Findings (2026-12-16)
- Host OS inspected: Kali GNU/Linux Rolling (`ID=kali`, `ID_LIKE=debian`), `Python 3.14.10`, `/dev/kvm` present (`crw-rw----+`), `50 GB` free disk under `/home/aditya/Documents`.
- Host has `nft` (v1.1.6), `systemd-analyze` (v262), `shellcheck`, `podman`, and `qemu-system-x86_64`. `mmdebstrap` and build tooling must be installed on the dev host or run inside `buzz-os-builder` via `scripts/check-host.sh` before Phase F1 ISO builds.
