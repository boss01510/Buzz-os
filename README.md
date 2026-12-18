![Buzz OS Fortress Edition](docs/assets/buzz-os-banner.svg)

<div align="center">

**An immutable, security-first Linux desktop built on Ubuntu 26.04 LTS (`Resolute`) with a Feather Plasma Wayland session, `dm-verity` A/B root slots, hardware-sealed `LUKS2` state, and isolated application domains running in a 2 GB RAM envelope.**

[Quick Start](#-quick-start) · [Architecture](#%EF%B8%8F-architecture) · [Three Worlds](#-three-application-worlds) · [Domain Containment](#%EF%B8%8F-6-stage-domain-containment) · [Verification](#-verification--status)

</div>

---

## Why Buzz OS Fortress?

Traditional desktop Linux mixes every app, dependency, and browser plugin into one mutable root filesystem with shared network and filesystem access. **Buzz OS Fortress Edition** flips that model:

- **Immutable Verified Base** — Read-only `EROFS` root filesystem protected by kernel `dm-verity` (`oncorruption=panic`) across dual A/B root partitions, including fail-closed `casper` `dm-verity` enforcement on live ISO boot.
- **Measured Secure Boot & Auto-Unlock** — MOK-signed Unified Kernel Images (`shim` -> `systemd-boot` -> UKI) with `LUKS2` encrypted state (`@var`, `@home`, `@domains`, `@snapshots`) sealed to TPM2 PCRs `4+7+14` and `Snapper` rollback.
- **Three Worlds, Zero Trust** — Native Linux, offline-by-default Windows (`Wine` inside `bubblewrap` + `AppArmor`), Android (`Waydroid` over `binderfs` + F-Droid), and Windows VM (`QEMU/KVM` + `OVMF` Secure Boot + `TPM 2.0`), managed uniformly through `buzzd` (`org.buzzos.pkg`) and `buzz`.
- **Sub-2s Domain Containment** — `eBPF` tracepoint probes (`sched_process_exec`, `sys_enter_ptrace`, `sys_enter_renameat2`) + Linux `fanotify` watchpoints freeze rogue domains, cut `nftables` cgroup2 egress, snapshot-diff into quarantine, and roll back cleanly.
- **Zero-Telemetry Store** — Signed `TUF v1.0` (`Ed25519` + `python-tuf`) catalog with anti-rollback watermarks, M-of-N root quorum, per-publisher host allowlists, and `100%` on-device substring search (`50k` apps in `< 1s`).
- **Feather 2 GB RAM Floor** — Tuned for `2048 MB` devices while cleanly scaling heavy VM workloads (`>= 4096 MB` gate).

---

## 🛠️ Architecture

```mermaid
flowchart TB
    subgraph Hardware["UEFI Secure Boot + TPM 2.0 Hardware"]
        SHIM["shimx64.efi (UEFI CA)"] --> SDBOOT["systemd-boot (MOK-signed)"]
        SDBOOT --> UKI["Signed Live / A-B UKI (PCR 4+7+14)"]
    end

    subgraph Storage["Immutable A/B Base + Encrypted State"]
        UKI --> VERITY["/dev/mapper/root (RO EROFS + dm-verity panic)"]
        UKI --> LUKS["LUKS2 buzz-state (TPM2 Auto-Unlock -> Btrfs)"]
        LUKS --> SUBVOLS["@var · @home · @domains · @snapshots"]
    end

    subgraph Control["Unified Domain & Package Control Plane"]
        STORE["Buzz Store (Kirigami QML)"] <-->|"org.buzzos.pkg D-Bus"| BUZZD["buzzd Broker + TUF Ed25519"]
        CLI["buzz CLI (app / domain / store / system)"] <--> BUZZD
        WATCH["eBPF Ringbuf + kernel fanotify"] -->|"<2s freeze"| CONTAIN["ContainmentManager + nftables + AppArmor"]
    end

    subgraph Worlds["Isolated Application Domains"]
        LINUX["Linux Domain (Flatpak / AppImage / DEB)"]
        WINE["Windows Domain (Wine + bwrap --unshare-net)"]
        ANDROID["Android Domain (Waydroid + binderfs + F-Droid)"]
        VM["Windows VM (QEMU/KVM + OVMF + VirtIO + swtpm)"]
    end

    BUZZD --> LINUX
    BUZZD --> WINE
    BUZZD --> ANDROID
    BUZZD --> VM
```

---

## 🌍 Three Application Worlds

| World | Runtime Stack | Default Network | Containment & Isolation | Entrypoint |
| :--- | :--- | :--- | :--- | :--- |
| **Linux** | Flatpak, AppImage, curated `.deb` | Per-app nftables grant | Systemd sandboxing, cgroup2 egress filter, Btrfs subvolume | `buzz app install` / `buzzd` |
| **Windows (Wine)** | `wine64` + `DXVK` inside `bwrap` | **Offline (`--unshare-net`)** | Dedicated AppArmor `bwrap-buzz` forbidding `/home/**` & `/root/**` | [`runtimes/wine-wrapper.sh`](runtimes/wine-wrapper.sh) |
| **Android** | `Waydroid` + `binderfs` + `F-Droid` (`VANILLA`) | Controlled bridge (`waydroid0`) | Drop-all default firewall rules; microG opt-in only | [`runtimes/waydroid-setup.sh`](runtimes/waydroid-setup.sh) |
| **Windows VM** | `QEMU/KVM` + `OVMF` Secure Boot + `TPM 2.0` | **No NIC (`-nic none`)** | `VirtIO` disk/VGA, gated on `>= 4096 MB` host RAM (`FD6`) | [`runtimes/win-vm-launch.sh`](runtimes/win-vm-launch.sh) |

---

## 🛡️ 6-Stage Domain Containment

When [`ebpf_watchpoint.c`](buzz-pkg/buzzd/ebpf_watchpoint.c) (`sched_process_exec`, `sys_enter_ptrace`, `sys_enter_renameat2`) or [`fanotify_watch.py`](buzz-pkg/buzzd/fanotify_watch.py) (`FAN_OPEN_EXEC` / ELF drop in `data/`) detects anomalous behavior inside a domain:

```text
  [1. DETECT] ──▶ [2. FREEZE <2s] ──▶ [3. DIAGNOSE] ──▶ [4. RESTORE] ──▶ [5. VERIFY] ──▶ [6. REPORT]
  eBPF / fanotify  Stop unit + cut     Quarantine diff   Btrfs snapshot   Quiet re-check  Journal + HUD
                   nftables + devs     3-pane forensic   or unfreeze on   & resume        Quarantine UX
```

- Every state change is journaled atomically, and recovery survives power loss in any intermediate transaction state.

---

## 🎨 Fortress Visual Design Tokens

Built around the **Sleek Modern Dark** (`WCAG 2.2 AA`) token system in [`branding/tokens.json`](branding/tokens.json):

| Surface / Role | Hex | Contrast Policy | Domain Aura |
| :--- | :--- | :--- | :--- |
| Canvas (`background`) | `#14161B` | Primary `14.51:1` (`#E8E6E1` text) | Obsidian base |
| Card (`surface`) | `#1D2026` | Elevated `13.08:1` | System UI & HUD |
| Accent (`accent`) | `#FFB300` | Dark `#14161B` on Amber (`10.08:1`) | Offline Wine domain |
| Emerald (`success`) | `#81C995` | `7.35:1` on `#262A32` | Android / Verified state |
| Crimson (`error`) | `#F28B82` | `6.02:1` on `#262A32` | Online Wine / Alert state |

---

## 🚀 Quick Start

### Boot the Live ISO in QEMU/KVM

```bash
cd /home/aditya/Documents/buzz-os
./scripts/run-qemu.sh --ram 2048 --no-disk
```

<details>
<summary>More launch options (GTK display, 1080p resolution, attached 32G virtual disk, ISO rebuild)</summary>

```bash
# Launch with GTK display at 1920x1080
./scripts/run-qemu.sh --ram 2048 --no-disk --display gtk --res 1920x1080

# Attach a 32 GiB qcow2 disk to test installation
qemu-img create -f qcow2 build/buzz-disk-26.04.qcow2 32G
./scripts/run-qemu.sh --ram 2048 --disk build/buzz-disk-26.04.qcow2

# Build a fresh container + ISO (+ optional opt-in Secure Boot live UKI)
make check-host
make container
make iso
```

</details>

### Build Packages, SBOM, & Reproducible ISOs

```bash
make release-gate          # Full unit tests + fuzzing + chaos drill + compat matrix + WCAG contrast
make reproducible          # Runs two clean builds and compares SHA-256 of ISO, roothash, and manifest
./scripts/build-debs.sh    # Builds all 10 Debian packages under build/debs/
./scripts/generate-sbom.py # Outputs CycloneDX 1.5 SBOM to build/buzz-os-sbom.cdx.json
```

---

## 📦 Repository Layout

| Path | Purpose |
| :--- | :--- |
| [`buzz-pkg/`](buzz-pkg/) | `buzz` CLI, `buzzd` D-Bus daemon, 6 runtime backends, `ebpf_watchpoint.c`, `fanotify_watch.py`, `tuf_ed25519.py`, QML Store (`store-gui/`) |
| [`scripts/`](scripts/) | `01-bootstrap.sh`, `02-customize.sh`, `03-build-iso.sh` (`--secure-boot`), `build-uki-ab.sh`, `install-fortress-disk.sh`, `enroll-tpm2.sh`, `verify-*.sh` |
| [`runtimes/`](runtimes/) | Hardened wrappers for Wine (`wine-wrapper.sh`), Waydroid (`waydroid-setup.sh`), and Windows VM (`win-vm-launch.sh`) |
| [`config/`](config/) | `os.env`, `packages.list`, `initramfs-tools/` dm-verity hooks, `apparmor/`, `sysctl/`, `repart.d/`, `sysupdate.d/`, `systemd/`, `dbus-1/` |
| [`packages/`](packages/) | All 10 Debian source packages (`buzz-pkg`, `buzz-store`, `buzz-os-desktop`, `buzz-os-branding`, `buzz-os-installer-settings`, etc.) |
| [`catalog/`](catalog/) | Signed TUF schema/entries and public key anchor directory (`catalog/keys/` stores public keys only) |
| [`branding/`](branding/) | `tokens.json`, `generate_themes.py`, and `WCAG 2.2 AA` contrast verifier |
| [`docs/`](docs/) | [`ADR-0001`](docs/ADR-0001-phase-f0-decisions.md), [`PHASE-F0-CHECKLIST.md`](docs/PHASE-F0-CHECKLIST.md), and [`IMPLEMENTATION-STATUS.md`](docs/IMPLEMENTATION-STATUS.md) |
| [`tests/`](tests/) | Unit tests, chaos drill (`drill_sim.py`), and deterministic fuzz harness (`fuzz_harness.py`) |

---

## ✅ Verification & Status

| Check / Gate | Scope & Observed Evidence |
| :--- | :--- |
| **Static & Policy Gates** | `make release-gate`: `119` host unit tests (`118` pass, `1` skipped: `clang` verified in container), `shellcheck` clean, `500`-iter fuzz (`0` crashes), `8/8` Fortress chaos drills |
| **Ubuntu 26.04 Container Suite** | `117` tests run inside `localhost/buzz-rootfs-ready`: compiles `ebpf_watchpoint.c` with `clang -target bpf`, verifies `python-tuf 6.0.0` Ed25519 bundles, builds all `10` `.deb` packages |
| **Live ISO `dm-verity` (F1)** | Clean ISO boots to `buzzos login:`; 1-byte tamper in `filesystem.squashfs` triggers `Kernel panic - not syncing: dm-verity device corrupted`; `--secure-boot` verified via `verify-live-secboot.sh` |
| **Signed UKI & A/B Fallback (F1)** | `verify-secboot-ab.sh`: unenrolled MOK rejected (`0x1A`), MokManager enrollment, Slot B boot countdown -> automatic fallback to Slot A |
| **Reproducible Builds (F1)** | `make reproducible`: dual clean builds match byte-for-byte (`ISO`, `roothash`, `rootfs.manifest`) |
| **Encrypted A/B Install (F4)** | `verify-f4-install.sh`: `LUKS2` state + Btrfs subvolumes + TPM2 `PCR 4+7+14` auto-unlock + `Snapper` restore *(interactive Calamares GUI click-through not run)* |
| **Three Worlds (F5)** | `Wine` (`"Untitled - Notepad"`) in `bwrap --unshare-net` verified live; `Waydroid` + `binderfs` verified up to `ota.waydro.id` image download *(1.04 GB full download & proprietary Windows ISO install remain environment/media-gated)* |
| **Governance & GA Blockers (F8)** | [`LICENSE`](LICENSE), [`SECURITY.md`](SECURITY.md), and `CycloneDX 1.5` SBOM shipped; offline hardware-token key ceremony, external red-team audit, and legal/IPR review gated for public GA |

Full line-by-line verification status and logs are tracked in [`docs/IMPLEMENTATION-STATUS.md`](docs/IMPLEMENTATION-STATUS.md).

---

## 📄 License

Original Buzz OS scripts, configs, and `buzz-pkg` / `buzz-store` tooling are licensed under the **MIT License**; kernel eBPF watchpoint probes in [`buzz-pkg/buzzd/ebpf_watchpoint.c`](buzz-pkg/buzzd/ebpf_watchpoint.c) are licensed under **GPL-2.0-only**. See [`LICENSE`](LICENSE) and [`licenses/README.md`](licenses/README.md) for upstream package attributions.
