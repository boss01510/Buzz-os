# Buzz OS Fortress Edition

**An immutable Ubuntu 26.04 LTS desktop OS with verified A/B boot, hardware-sealed state, and isolated Linux, Windows, Android, and VM application domains.**

Buzz OS pairs a read-only `EROFS` + `dm-verity` root filesystem with `buzzd`, a unified D-Bus package and containment broker that runs every application inside its own isolated Domain with snapshot rollback, `nftables` egress control, and sub-2-second threat freeze.

Boot the live ISO in QEMU/KVM (2048 MB Feather RAM floor):

```sh
cd buzz-os
./scripts/run-qemu.sh --ram 2048 --no-disk
```

![Buzz OS Fortress Edition](docs/assets/buzz-os-banner.svg)

## Key features

### Domain isolation

Ordinary desktop Linux gives every installed program access to your home folder, shared libraries, and network interface. Buzz OS treats applications across all runtimes as isolated Domains:

- **Four application worlds, one broker.** Native Linux (Flatpak, AppImage, curated `.deb`), Windows (`Wine` inside `bubblewrap`), Android (`Waydroid` + F-Droid over `binderfs`), and full Windows VMs (`QEMU/KVM` + `OVMF` Secure Boot + `swtpm` TPM 2.0) are orchestrated uniformly by `buzzd` (`org.buzzos.pkg`) and the `buzz` CLI.
- **Offline by default for Windows & Android.** Wine launches under `bwrap --unshare-net` confined by the `bwrap-buzz` AppArmor profile (which explicitly denies `/home/**` and `/root/**`), Waydroid bridge traffic drops by default (`iifname "waydroid0" drop`), and Windows VMs attach `-nic none` unless explicitly permitted.
- **Kernel watchpoints (`< 2 s` freeze).** CO-RE `eBPF` tracepoints (`sched_process_exec`, `sys_enter_ptrace`, `sys_enter_renameat2`) and a Linux `fanotify` watchpoint listener detect suspicious payload drops or cross-domain ptrace attempts and trigger an immediate freeze, stopping the unit, cutting `nftables` egress, and revoking devices.
- **Forensic quarantine and rollback.** Compromised Domains are diffed against their clean read-only Btrfs snapshot into quarantine, inspected via CLI or `QuarantineDiffDialog.qml`, and rolled back cleanly or unfrozen untouched on false alarm.
- **Zero-telemetry local store.** `BuzzStore.qml` binds to `org.buzzos.pkg` via `store_dbus_bridge.py` and searches an on-device catalog verified with `TUF v1.0` (`Ed25519` + `python-tuf 6.0`), threshold quorums, anti-rollback watermarks, and strict publisher host allowlists.

### Operating system

- **Immutable verified base** - read-only `EROFS` root with `dm-verity` (`oncorruption=panic`); both the installed root (`/dev/mapper/root` via `buzz-verity-root`) and the live ISO (`casper` initramfs hook) refuse corrupted blocks before pivot.
- **Signed UKI & A/B fallback** - MOK-signed Unified Kernel Images booted through `shim -> systemd-boot`; boot-attempt counters automatically fall back to the healthy A/B slot when a new update fails to confirm boot (`buzz-boot-good.service`).
- **Encrypted state & TPM 2.0 auto-unlock** - `LUKS2` `buzz-state` partition hosting Btrfs subvolumes (`@var`, `@home`, `@domains`, `@snapshots`), sealed to TPM2 PCRs `4+7+14` and managed with `Snapper` atomic snapshots.
- **Feather 2 GB RAM floor** - tuned Plasma 6.6 Wayland session (with `labwc` fallback) and `40M` daemon memory cap running cleanly at `2048 MB` RAM; heavy Windows VMs are gated on `>= 4096 MB` host RAM.
- **Deterministic builds & packaging** - `make reproducible` runs two clean builds from scratch and compares ISO, `roothash`, and rootfs manifest digests; all `10` native Debian packages and a `CycloneDX 1.5` SBOM build cleanly from source.
- **Sleek Modern Dark UI** - unified `WCAG 2.2 AA` token system (`#14161B` / `#FFB300`) and KWin Security Aura window borders distinguishing Linux, offline Wine, online Wine, Android, and ephemeral burner Domains.

## Measured verification

Every mechanism is tested continuously by the `release-gate` harness (`tests/drill_sim.py`, `tests/fuzz_harness.py`) and live QEMU/KVM OVMF hardware runs:

| Check | Result | Measured Output |
|---|---|---|
| Live ISO `dm-verity` tamper check | Boot refused | 1-byte flip in `filesystem.squashfs` -> `Kernel panic - not syncing: dm-verity device corrupted` |
| Signed UKI + Secure Boot A/B fallback | Auto-fallback | Unenrolled MOK rejected (`0x1A`); MokManager enroll -> Slot B countdown -> Slot A boot |
| Dual clean ISO reproducibility (`make reproducible`) | Byte-identical | Matched `ISO` (`1936 MiB`), `roothash`, and `rootfs.manifest` across two clean builds |
| End-to-end F4 install (OVMF + `swtpm` TPM2) | Auto-unlocked | Enrolled PCRs `4+7+14`, restored `Snapper` snapshot, booted with zero passphrase |
| Chaos drill (`F-CONTAIN` / `F-TX-FAULT`) | `< 1 ms` sim | `freeze=0.05ms`, `total=0.82ms`, journal recovery verified across all intermediate states |
| Local catalog search (`PERF-SEARCH`) | `< 1 s` | `50,000`-entry search offline on device; `500`-iteration TUF/D-Bus fuzz (`crashes=0`) |
| Wine GUI domain (`verify-f5-worlds.sh`) | Isolated Xvfb | `"Untitled - Notepad"` mapped in `bwrap` (`2048 MB` VM); `--unshare-net` blocked egress |

## See it

Real screenshots captured from `buzz-os-26.04-fortress-amd64.iso` booting under QEMU/KVM OVMF (`2048 MB` RAM):

### Boot & live Plasma Wayland session (`BreezeLight`)

![GRUB verified boot entry](docs/screenshots/01-grub-boot-menu.png)
![Buzz OS Fortress desktop with white BreezeLight panel](docs/screenshots/02-plasma-desktop.png)
![Buzz OS Live Application Launcher in BreezeLight](docs/screenshots/03-plasma-launcher.png)
![Buzz OS Fortress Konsole running buzz system status and buzz compat](docs/screenshots/04-fortress-console.png)

### Installer

![Buzz OS Fortress Edition installer](docs/screenshots/02-installer-welcome.png)

## Architecture

```
Buzz Store (Kirigami QML)  /  buzz CLI  (app · domain · store · system)
        │
        ▼  org.buzzos.pkg (Gio D-Bus · Polkit · PolicyInstaller)
    buzzd broker   (StateMachine WAL · TUF Ed25519 · Snapshotter · Backends)
        │
        ├──────────────────┬─────────────────────────┐
        ▼                  ▼                         ▼
   Containment        Watchpoints              Three Worlds
   stop unit +     eBPF ringbuf +            Linux · Wine (bwrap)
   Btrfs diff      kernel fanotify           Waydroid · Win VM (KVM)
        │                  │                         │
        └──────────────────┴─────────────────────────┘
                           │
                           ▼
Linux kernel: EROFS · dm-verity · LUKS2 + TPM2 · nftables · AppArmor · Btrfs
```

Every package install, upgrade, and containment action runs through a write-ahead journal (`Resolving -> Downloading -> Verifying -> Snapshotting -> Applying -> Done`, or `Rolling back -> Failed`), recovering incomplete transitions automatically on startup.

## Repository layout

| Path | Contents |
|---|---|
| [`buzz-pkg/`](buzz-pkg/) | `buzz` CLI, `buzzd` D-Bus daemon, 6 runtime backends, `ebpf_watchpoint.c`, `fanotify_watch.py`, `tuf_ed25519.py`, QML Store (`store-gui/`) |
| [`scripts/`](scripts/) | Bootstrap/customize/ISO builders (`01`–`03`), UKI/MOK builder, encrypted disk installer, TPM2 enrollment, `.deb`/SBOM builders, QEMU verifiers |
| [`runtimes/`](runtimes/) | Hardened wrappers for Wine (`wine-wrapper.sh`), Waydroid (`waydroid-setup.sh`), and Windows VM (`win-vm-launch.sh`) |
| [`config/`](config/) | Build pins (`os.env`), package/setuid allowlists (`packages.list`), initramfs `dm-verity` hooks, AppArmor, `sysctl`, `repart.d`, `sysupdate.d`, `systemd`, D-Bus policy |
| [`packages/`](packages/) | Debian source manifests for all `10` native packages (`buzz-pkg`, `buzz-store`, `buzz-os-desktop`, `buzz-os-branding`, etc.) |
| [`catalog/`](catalog/) | Catalog schema, sample app entries, and `keys/` (public keys only — private material stays out of git) |
| [`branding/`](branding/) | `tokens.json` (`Sleek Modern Dark`), theme generator, and `WCAG 2.2 AA` contrast verifier |
| [`tests/`](tests/) | Unit tests (`119` host / `117` container), chaos drill (`drill_sim.py`), and fuzz harness (`fuzz_harness.py`) |
| [`docs/`](docs/) | Decisions (`ADR-0001`), Phase F0 checklist, and full verification status log |

## Build and run

```sh
make check-host            # Verify KVM, podman/docker, QEMU, OVMF, nft, shellcheck, Python, Qt6
make release-gate          # Run unit tests, 500-iter fuzzing, chaos drills, contrast, & compat matrix
make container             # Build the pinned Ubuntu 26.04 builder container
make iso                   # Build live ISO + dm-verity hash tree (opt-in --secure-boot available)
make reproducible          # Build twice from scratch and verify byte-identical ISO & roothash
./scripts/build-debs.sh    # Build all 10 Debian packages under build/debs/
./scripts/generate-sbom.py # Emit CycloneDX 1.5 SBOM to build/buzz-os-sbom.cdx.json
```

## Documentation

- [Architecture decisions (`ADR-0001`)](docs/ADR-0001-phase-f0-decisions.md)
- [Implementation & verification status](docs/IMPLEMENTATION-STATUS.md)
- [Phase F0 checklist](docs/PHASE-F0-CHECKLIST.md)
- [Security & release governance policy](SECURITY.md)

## Status

Phase F0–F8 implementation (`v26.04`): `119` host tests (`118` passed, `1` host-skipped `clang` compiled and verified in the Ubuntu 26.04 container), live ISO `dm-verity`, signed UKI Secure Boot A/B fallback, reproducible builds, headless F4 encrypted install with TPM2 `PCRs 4+7+14`, offline Wine GUI, `Ed25519` `python-tuf` verification, `org.buzzos.pkg` D-Bus store binding, all `10` `.deb` packages, and `CycloneDX 1.5` SBOM are implemented and verified. Full Waydroid `1.04 GB` OTA download (timed out on slow uplink), interactive Calamares Qt click-through, proprietary Windows VM media install, offline hardware-token key ceremony, third-party penetration audit, and formal trademark/IPR review remain open ahead of public GA.

License: MIT (userspace tooling, scripts, and configs); GPL-2.0-only ([`buzz-pkg/buzzd/ebpf_watchpoint.c`](buzz-pkg/buzzd/ebpf_watchpoint.c)). See [`LICENSE`](LICENSE).
