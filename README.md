![Buzz OS Fortress Edition](docs/assets/buzz-os-banner.svg)

<div align="center">

**A tamper-proof, privacy-first Linux desktop built on Ubuntu 26.04 LTS (`Resolute`) where the operating system checks itself before booting, personal files stay encrypted behind your hardware security chip, every application lives inside its own locked room, and the entire desktop fits comfortably inside 2 GB of RAM.**

[Why Buzz OS](#-why-buzz-os-fortress-exists) · [Boot & Storage](#%EF%B8%8F-verified-boot-ab-updates--encrypted-vault) · [Three Worlds](#-three-application-worlds) · [Instant Freeze](#%EF%B8%8F-instant-sub-2-second-containment) · [Quick Start](#-quick-start--everyday-commands) · [Verification](#-verification--honest-status)

</div>

---

## Why Buzz OS Fortress Exists

Most computers still run on implicit trust. Whenever you install a package or run an app, it shares the same writable system directories, your personal home folder, and unrestricted internet access. A single compromised installer, malicious Windows binary, or broken update can read private documents, leak telemetry in the background, or leave your machine unable to boot.

**Buzz OS Fortress Edition** replaces that shared environment with clear, enforceable boundaries built directly into the platform:

1. **System files cannot be silently altered.** The operating system lives on a read-only compressed `EROFS` root filesystem verified block-by-block through kernel `dm-verity` (`oncorruption=panic`). Both installed systems and the live ISO (`casper` initramfs hook) refuse to run corrupted or tampered system blocks.
2. **Updates cannot brick your computer.** Buzz OS maintains two alternating root partitions (**Slot A** and **Slot B**). Updates write exclusively to the inactive partition, while `systemd-boot` tracks boot health counters across signed Unified Kernel Images (`shim -> systemd-boot -> UKI`). If an updated slot fails to boot cleanly, the firmware automatically falls back to the last working slot.
3. **Personal files stay sealed in a hardware-backed vault.** User files, installed apps, and domain storage live on a `LUKS2` encrypted Btrfs volume (`buzz-state`, split across `@var`, `@home`, `@domains`, and `@snapshots`). Your `TPM 2.0` chip auto-unlocks it when measured boot (`PCRs 4+7+14`) is intact, while `Snapper` keeps restore points.
4. **Every app gets its own sealed room.** Native Linux apps, Windows programs, Android apps, and full virtual machines run in isolated containment domains managed by the `buzzd` broker (`org.buzzos.pkg`) and `buzz` CLI. Each room receives dedicated storage, firewall policy, and confinement so no app can inspect your files or another app's state.
5. **Searching software leaks zero telemetry.** Searching the Buzz Store runs completely locally against a cached catalog verified with The Update Framework (`TUF v1.0`) using `Ed25519` signatures, threshold quorums, anti-rollback counters, and strict per-publisher download host allowlists.
6. **Lightweight 2 GB Feather RAM floor.** System daemons, desktop defaults, and packaging budgets stay lean enough for `2048 MB` devices, while heavy workloads such as full hardware Windows virtual machines are cleanly gated behind `>= 4096 MB` host RAM.

---

## Architecture Overview

```mermaid
flowchart TB
    Start["1. UEFI Secure Boot (shim -> MOK systemd-boot -> signed UKI)"] --> Verify{"2. Check OS Fingerprint"}
    Verify -->|"Tampered"| Panic["Halt boot / Auto-fallback to healthy A or B slot"]
    Verify -->|"Verified"| Vault["3. TPM 2.0 (PCRs 4+7+14) unlocks LUKS2 Btrfs state"]
    Vault --> Session["4. Feather Plasma Wayland Session (2048 MB RAM floor)"]

    Session --> Broker["buzzd D-Bus Broker (org.buzzos.pkg) & buzz CLI"]
    Store["Buzz Store (Kirigami QML)"] <-->|"Local Search + Install RPC"| Broker
    Sensors["eBPF Tracepoints + Kernel fanotify"] -->|"< 2s Domain Freeze"| Contain["ContainmentManager + nftables + AppArmor"]

    Broker --> W1["Linux Domain (Flatpak / AppImage / DEB)"]
    Broker --> W2["Windows Domain (Wine + bwrap --unshare-net)"]
    Broker --> W3["Android Domain (Waydroid + binderfs + F-Droid)"]
    Broker --> W4["Windows VM (QEMU/KVM + OVMF + VirtIO + swtpm)"]
```

---

## Verified Boot, A/B Updates & Encrypted Vault

Both live USB boots and installed drives enforce end-to-end hardware-to-filesystem integrity:

- **Partition Layout**: GPT layout pairing a FAT32 EFI System Partition (`BUZZ_ESP`) with dual immutable OS slots (`buzz-root-a` / `buzz-root-b`), paired `dm-verity` hash partitions (`buzz-verity-a` / `buzz-verity-b`), and the encrypted writable `buzz-state` partition.
- **Btrfs State Subvolumes**: Mounted cleanly from `LUKS2` (`@var`, `@home`, `@domains`, `@snapshots`) separating user data and app rooms from the immutable OS base with `Snapper` undo.
- **Authenticated Live Media**: Default `make iso` builds enforce `dm-verity` in `casper` before pivot (preventing modified SquashFS blocks from loading). Opt-in `scripts/03-build-iso.sh --secure-boot` goes further by embedding `shim -> systemd-boot (MOK) -> signed live UKI` with the `roothash=` sealed inside the signed kernel command line.
- **Measured Auto-Unlock (`PCRs 4+7+14`)**: Tested against Ubuntu 26.04 (`systemd 259`), TPM2 sealing uses PCRs `4+7+14` (UEFI boot measurements, Secure Boot policy, and MokList state) because systemd's `pcrnvdone` and `pcrphase` units extend PCRs 9 and 11 after early-boot LUKS unlock.

---

## Three Application Worlds

Buzz OS unifies software discovery and isolation across four execution backends under a single store and CLI (`buzz app`, `buzz store`, `buzz compat`):

| Runtime World | Backing Stack | Default Network | Isolation & Guardrails | Entrypoint |
| :--- | :--- | :--- | :--- | :--- |
| **Linux Native** | Flatpak, AppImage, curated `.deb` | Per-app allowlist | Systemd hardening, `nftables` cgroup2 filter, Btrfs subvolume | [`buzz`](buzz-pkg/buzz) / `buzzd` |
| **Windows (`Wine`)** | `wine64` + `DXVK` in `bubblewrap` | **Offline (`--unshare-net`)** | `bwrap-buzz` AppArmor forbids `/home/**` & `/root/**` | [`wine-wrapper.sh`](runtimes/wine-wrapper.sh) |
| **Android (`Waydroid`)** | Lineage `VANILLA` + `F-Droid` + `binderfs` | Isolated bridge (`waydroid0`) | Drop-all default firewall; MicroG strictly opt-in | [`waydroid-setup.sh`](runtimes/waydroid-setup.sh) |
| **Windows VM** | `QEMU/KVM` + `OVMF` Secure Boot + `TPM 2.0` | **No NIC (`-nic none`)** | `VirtIO` disk/VGA; requires `>= 4 GB` host RAM | [`win-vm-launch.sh`](runtimes/win-vm-launch.sh) |

Online network grants, microphone/camera access, and removable media stay off until explicitly approved per domain. Even when online, Windows and Android sandboxes use dedicated firewall classes and visual warning borders so users always recognize when an app can reach the network.

---

## Instant Sub-2-Second Containment

When an app behaves suspiciously — dropping an unexpected ELF binary or executable script into a data-only folder (`EXE-IN-DATA`), attempting cross-domain debugging (`CROSS-PTRACE`), or issuing rapid rename bursts (`RENAME-BURST`) — kernel watchpoints freeze the domain immediately:

```text
  1. Detect      ──▶  2. Freeze (< 2s)   ──▶  3. Diagnose      ──▶  4. Restore / Resume
  eBPF tracepoints    Stop systemd unit,      Diff live dir        Rollback Btrfs snapshot
  & kernel fanotify   cut nftables egress,    into quarantine      OR unfreeze untouched
                      revoke devices          for 3-pane review    on false alarm
```

1. **Kernel Sensors**: [`ebpf_watchpoint.c`](buzz-pkg/buzzd/ebpf_watchpoint.c) compiles to CO-RE BPF tracepoints (`sched_process_exec`, `sys_enter_ptrace`, `sys_enter_renameat2`) feeding a `BPF_MAP_TYPE_RINGBUF`, paired with a native Linux `fanotify` listener in [`fanotify_watch.py`](buzz-pkg/buzzd/fanotify_watch.py).
2. **Quarantine Forensics**: `ContainmentManager.diagnose` separates flagged executables, modified configs, and deleted files into a quarantine folder displayed in [`QuarantineDiffDialog.qml`](buzz-pkg/store-gui/QuarantineDiffDialog.qml).
3. **Crash-Safe Transactions**: Every package install and containment step runs through an atomic state machine (`Resolving -> Downloading -> Verifying -> Snapshotting -> Applying -> Done`, or `Rolling back -> Failed`) backed by a durable write-ahead journal so power loss in any state recovers safely on daemon startup.

---

## Signed Zero-Telemetry Catalog & Control Plane

- **Pure Local Search**: [`catalog.py`](buzz-pkg/buzzd/catalog.py) indexes catalog metadata in memory, searching `50,000` entries in under one second without sending a single packet off-device.
- **Cryptographic Verification (`Ed25519 TUF`)**: [`tuf_ed25519.py`](buzz-pkg/buzzd/tuf_ed25519.py) verifies the strict TUF chain (`root -> timestamp -> snapshot -> targets`) against OpenSSL 3 `libcrypto` `Ed25519` keys and `python-tuf 6.0` metadata schemas, rejecting expired roles, hash mismatches, version downgrades, insufficient quorum thresholds, and unapproved download mirrors.
- **D-Bus & Kirigami Store**: [`dbus_service.py`](buzz-pkg/buzzd/dbus_service.py) exposes `org.buzzos.pkg.Manager` (`Search`, `Info`, `Install`, `Remove`, `ListInstalled`, `StoreRows`, `ListDomains`, `FreezeDomain`, `UnfreezeDomain`, `RestoreDomain`) via Gio D-Bus (`config/dbus-1/org.buzzos.pkg.conf`), consumed directly by [`store_dbus_bridge.py`](buzz-pkg/store-gui/store_dbus_bridge.py) and [`BuzzStore.qml`](buzz-pkg/store-gui/BuzzStore.qml).

---

## Quick Start & Everyday Commands

Try Buzz OS in a window on any Linux KVM host without modifying your disk:

```bash
cd /home/aditya/Documents/buzz-os

# Boot the live ISO in QEMU/KVM (2048 MB Feather floor, SDL display)
./scripts/run-qemu.sh --ram 2048 --no-disk

# Optional: GTK 1080p window or attach a 32 GiB virtual install disk
./scripts/run-qemu.sh --ram 2048 --no-disk --display gtk --res 1920x1080
qemu-img create -f qcow2 build/buzz-disk-26.04.qcow2 32G
./scripts/run-qemu.sh --ram 2048 --disk build/buzz-disk-26.04.qcow2
```

### Unified `buzz` CLI Examples

```bash
buzz store --ram 2048                    # Browse signed offline catalog (zero telemetry)
buzz compat --ram 4096 --hw-virt         # Generate world compatibility matrix for target hardware
buzz app install org.videolan.vlc        # Install an app into its isolated domain
buzz app list                            # List installed runtime domains
buzz domain freeze vlc --reason manual   # Emergency freeze (< 2 s) + cut egress
buzz domain diagnose vlc                 # Copy changed files to quarantine for inspection
buzz domain restore vlc                  # Roll back domain subvolume to clean snapshot
buzz system slots                        # Inspect A/B partitions, UKIs, and verity root hash
buzz system snapshots                    # View Snapper configs on encrypted state
```

### Build, Test & Release Gates

```bash
make check-host            # Verify KVM, podman/docker, QEMU, OVMF, nft, shellcheck, Python, Qt6
make lint                  # Run shellcheck across build/runtime scripts
make check-policy          # Verify generated systemd units & nftables domain policies
make drill                 # Run local Fortress chaos drills (containment, RAM, canary, key revocation)
make fuzz                  # Run deterministic TUF/D-Bus fuzz harness (zero crashes)
make release-gate          # Full static checks, unit tests, fuzzing, chaos drills, contrast, compat
make container             # Build the Ubuntu 26.04 builder container image
make iso                   # Build live ISO + dm-verity hash tree (opt-in --secure-boot)
make reproducible          # Run two clean builds and compare ISO/roothash/manifest SHA-256
./scripts/build-debs.sh    # Stage and build all 10 Debian packages under build/debs/
./scripts/generate-sbom.py # Emit deterministic CycloneDX 1.5 SBOM under build/buzz-os-sbom.cdx.json
```

---

## Visual System & Security Auras

Buzz OS uses the **Sleek Modern Dark** tokens in [`branding/tokens.json`](branding/tokens.json), checked automatically against `WCAG 2.2 AA` contrast ratios (`14.51:1` `#E8E6E1` text on `#14161B` background, `10.08:1` dark text on `#FFB300` amber buttons). KWin window rules tint each domain border by risk level: muted slate (`#717782`) for Linux domains, amber (`#FFB300`) for offline Wine, crimson (`#F28B82`) for online Wine, emerald (`#81C995`) for Android, and gold (`#FFD54F`) for throwaway burner domains. The minimalist [`FortressHudPill.qml`](buzz-pkg/store-gui/FortressHudPill.qml) top-bar pill displays active domain counts, RAM budget (`2000 MB`), and a one-click freeze button.

---

## Repository Map

| Directory | Contents |
| :--- | :--- |
| [`buzz-pkg/`](buzz-pkg/) | `buzz` CLI, `buzzd` D-Bus service, 6 runtime backends, `ebpf_watchpoint.c`, `ebpf_monitor.py`, `fanotify_watch.py`, `tuf_ed25519.py`, QML Store (`store-gui/`) |
| [`scripts/`](scripts/) | ISO/UKI builders (`01`–`03`, `build-uki-ab.sh`), encrypted disk installer, TPM2 enrollment, `.deb`/SBOM generators, live QEMU verifiers |
| [`runtimes/`](runtimes/) | Hardened wrappers for Wine (`wine-wrapper.sh`), Waydroid (`waydroid-setup.sh`), and Windows VM (`win-vm-launch.sh`) |
| [`config/`](config/) | Build pins (`os.env`), `packages.list`, initramfs `dm-verity` hooks, AppArmor, `sysctl`, `repart.d`, `sysupdate.d`, `systemd`, D-Bus policy |
| [`packages/`](packages/) | Complete Debian source packaging for all `10` Buzz OS packages (`buzz-os-branding`, `buzz-os-desktop-settings`, `buzz-os-installer-settings`, `buzz-os-livecfg`, `buzz-os-keyring`, `buzz-welcome`, `buzz-os-runtime-setup`, `buzz-pkg`, `buzz-store`, `buzz-os-desktop`) |
| [`catalog/`](catalog/) | Sample catalog entries, schema, and `keys/` directory (public keys only — no private secrets ever stored in git) |
| [`branding/`](branding/) | `tokens.json`, theme generator (`generate_themes.py`), and `WCAG 2.2 AA` contrast checker |
| [`docs/`](docs/) | [`ADR-0001`](docs/ADR-0001-phase-f0-decisions.md), [`PHASE-F0-CHECKLIST.md`](docs/PHASE-F0-CHECKLIST.md), [`IMPLEMENTATION-STATUS.md`](docs/IMPLEMENTATION-STATUS.md) |
| [`tests/`](tests/) | Comprehensive unit test suite, chaos drill (`drill_sim.py`), and deterministic fuzz harness (`fuzz_harness.py`) |

---

## Verification & Honest Status

Buzz OS distinguishes implemented code from live hardware/QEMU evidence inside [`docs/IMPLEMENTATION-STATUS.md`](docs/IMPLEMENTATION-STATUS.md):

- **Verified End-to-End**: Live ISO `dm-verity` clean boot (`buzzos login:`) and 1-byte tamper kernel panic; opt-in signed live UKI Secure Boot via `shim -> systemd-boot` (`verify-live-secboot.sh`); A/B MOK UKI slot switching + automatic Slot B to Slot A fallback (`verify-secboot-ab.sh`); byte-identical dual clean builds (`make reproducible`); headless QEMU Secure Boot encrypted install with `LUKS2` state, `TPM 2.0` (`PCRs 4+7+14`) passphrase-free unlock, and `Snapper` snapshot restore (`verify-f4-install.sh`); Wine GUI (`notepad.exe`) inside `bwrap --unshare-net`; `ebpf_watchpoint.c` compilation (`clang -target bpf`); `python-tuf 6.0` `Ed25519` signature verification; live `org.buzzos.pkg` Gio D-Bus RPCs; all `10` `.deb` package builds; `CycloneDX 1.5` SBOM; and `119` host unit tests (`118` passed, `1` host-skipped `clang` verified in the Ubuntu 26.04 container).
- **Partial / Human-Gated**: Full Waydroid `~1.04 GB` image download timed out on a slow `0.52 MB/s` link (`3600 s` timeout added in `verify-f5-worlds.sh`); interactive Calamares Qt GUI click-through was not run; full Windows VM guest installation requires user-supplied Windows and `virtio-win.iso` media; and public release governance requires a human-run offline M-of-N hardware key ceremony, third-party penetration audit, and formal `ID_LIKE`/trademark legal sign-off ([`SECURITY.md`](SECURITY.md)).

---

## License

Original Buzz OS scripts, configs, and `buzz-pkg` / `buzz-store` userspace tools use the **MIT License**. Kernel eBPF probes in [`ebpf_watchpoint.c`](buzz-pkg/buzzd/ebpf_watchpoint.c) use **GPL-2.0-only**. See [`LICENSE`](LICENSE) and [`licenses/README.md`](licenses/README.md) for upstream attributions.
