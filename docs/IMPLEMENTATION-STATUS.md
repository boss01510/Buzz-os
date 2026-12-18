# Buzz OS Fortress Edition — Implementation & Verification Status

Last updated: 2026-12-18

## Priority Queue Status

| Item | Phase | Description | Status | Evidence / Verification |
| :--- | :--- | :--- | :--- | :--- |
| 1 | F1 | Live ISO `dm-verity` enforcement in casper initramfs (`verity.hashdevice`, `verity.roothash`, `verity.oncorruption=panic`, fail-closed anchor check) | **Verified** | `config/initramfs-tools/hooks/buzz-verity`, `scripts/02-customize.sh`, `scripts/03-build-iso.sh`; `tests/test_casper_verity_hook.py` (4/4 pass); QEMU/KVM OVMF boot of clean ISO reached `buzzos login:`; 1-byte tampered ISO (`filesystem.squashfs` +4096) triggered kernel panic (`dm-verity device corrupted`) |
| 2 | F1 | Signed UKI + `shim` -> `systemd-boot` (MOK) Secure Boot + MOK enrollment + A/B slot switch & automatic fallback | **Verified** | `scripts/build-uki-ab.sh` (`--sign`, `--prepare-esp`), `scripts/verify-secboot-ab.sh`, `buzz-pkg/buzzd/slot_manager.py` (`bless_esp_uki`), `tests/test_uki_secboot.py` (3/3 pass); QEMU OVMF Secure Boot rejected untrusted MOK (`0x1A Security Violation`), enrolled `BUZZ-MOK.der` via MokManager, booted Slot B (`26.04.2+2-0` -> `+1-1` -> `+0-2`), then automatically fell back to Slot A (`26.04.1`); re-run 2026-12-18, log at `build/secboot-verify.log` |
| 3 | F1 | `make reproducible` runs two clean builds and compares | **Verified** | `scripts/verify-reproducible.sh`, deterministic `veritysetup --salt --uuid` + deterministic `grub-mkrescue` (`det-xorriso`, `mkfs.vfat --invariant`, fixed `.uuid` stem, `SOURCE_DATE_EPOCH`); `make reproducible` ran 2 clean builds producing byte-identical `rootfs.manifest`, `filesystem.roothash` (`d3664533cf74033b...`), and `buzz-os-26.04-fortress-amd64.iso` (`f2ab11d88e1dec8c...`, `1936 MiB`), plus `dm-verity` verify and 1-byte tamper refusal |
| 4 | F4 | End-to-end QEMU UEFI+Secure Boot install (LUKS2 state, A/B verified root slots, ESP UKI, Btrfs subvolumes, TPM2 enrollment, Snapper restore) | **Verified** (automated headless installer) | `scripts/install-fortress-disk.sh`, `scripts/buzz-calamares-fortress.sh`, `config/initramfs-tools/scripts/local-top/buzz-verity-root`, `packages/buzz-os-installer-settings/calamares/modules/shellprocess.conf`, `scripts/verify-f4-install.sh`; verified in QEMU OVMF Secure Boot + `swtpm` TPM2: installed 32 GiB GPT layout (`BUZZ_ESP`, `buzz-root-a/b`, `buzz-verity-a/b`, LUKS2 `buzz-state` w/ recovery key + Btrfs `@var/@home/@domains/@snapshots`), enrolled MOK, verified `ro` `dm-verity` EROFS `/dev/mapper/root` + Btrfs subvolumes, enrolled TPM2 PCRs `4+7+14` (updated ADR/`os.env` after observing `systemd 259` `systemd-pcrnvdone`/`systemd-pcrphase` mutate PCRs 9/11 mid-boot), created & restored Snapper snapshot, confirmed Boot 2 TPM2 auto-unlock without passphrase. Interactive Calamares Qt GUI click-through was not run; re-run 2026-12-18 passed, log at `build/f4-verify.log` |
| 5a | F5 | Real Wine GUI app in `bwrap` domain + `--unshare-net` zero egress | **Verified** | `runtimes/wine-wrapper.sh`, `scripts/02-customize.sh` (disables colliding stock `bwrap-userns-restrict` profile so `bwrap-buzz` owns `/usr/bin/bwrap`), `scripts/verify-f5-worlds.sh`; inside QEMU/KVM Ubuntu 26.04 (`kernel 7.0.0-14-generic`, 2048 MB RAM), launched `wine-wrapper.sh /var/lib/buzz/domains/app-wine-notepad notepad.exe` on `Xvfb :99`, `xwininfo` observed mapped window `0x600003 "Untitled - Notepad" ("notepad.exe" "notepad.exe") 676x479+4+30`, and `bwrap --unshare-net curl -sf http://1.1.1.1` exited non-zero |
| 5b | F5 | Waydroid container (`binder`, `repo.waydro.id`, F-Droid / `VANILLA`) | **Partial** (network-bandwidth blocked on 1.04 GB OTA images) | `runtimes/waydroid-setup.sh` (updated to load `binder_linux`, mount `binderfs`, and recognize `/dev/binderfs/binder-control`), `tests/test_phase5_runtimes.py` & `test_waydroid_repo.py`; in QEMU Ubuntu 26.04, installed `waydroid 1.6.3` + `python3-gbinder 1.3.1` + `lxc 6.0.6` from signed `repo.waydro.id` (`resolute`), loaded `binder_linux` + mounted `binderfs`, and started `waydroid init -s VANILLA -f` (`ota.waydro.id` downloaded `197.39 MB / 847.45 MB` at `0.52 MB/s` before the 420 s guest command timeout; full `847.45 MB` `system.zip` + `189.82 MB` `vendor.zip` download, `waydroid container start`, and F-Droid APK launch were not completed under the ~4 Mbps uplink) |
| 5c | F5 | Windows VM with VirtIO drivers and TPM 2.0 | **Partial** (hardware attach verified; OS install blocked) | `runtimes/win-vm-launch.sh` (`--secure-boot`, `--tpm-sock`, `--virtio-iso`, `tests/test_phase5_runtimes.py` 5/5 pass); live QEMU/KVM test with `OVMF_CODE_4M.secboot.fd`, `OVMF_VARS_4M.ms.fd`, `swtpm` TPM 2.0 (`912` log lines + `tpm2-00.permall` initialized), VirtIO `qcow2`, and dual CD-ROMs ran cleanly and emitted Microsoft license notice. Actual Windows setup + `virtio-win` driver installation is blocked on user-supplied Windows & `virtio-win.iso` media |
| 6a | F6 | Real eBPF watchpoints (`ebpf_watchpoint.c` + `ebpf_monitor.py`) & kernel `fanotify` listener (`fanotify_watch.py`) | **Verified** (CO-RE ELF build & listener decode; live `CAP_BPF`/`CAP_SYS_ADMIN` kernel load tested in privileged VM only when root) | `buzz-pkg/buzzd/ebpf_watchpoint.c` (`buzz_events` `BPF_MAP_TYPE_RINGBUF`, `watched_cgroups`, `buzz_stats`, 3 tracepoints `sched_process_exec`/`sys_enter_ptrace`/`sys_enter_renameat2`), `buzz-pkg/buzzd/ebpf_monitor.py`, `buzz-pkg/buzzd/fanotify_watch.py` (`FanotifyWatchListener` using libc `fanotify_init`/`fanotify_mark`); compiled cleanly with `clang -O2 -g -target bpf -Werror` in `localhost/buzz-rootfs-ready` (`test_ebpf_watchpoint_compiles_if_clang_available`, `test_ebpf_ringbuf_decoder_and_controller_freeze_domain`, `test_fanotify_listener_processes_kernel_event_struct_and_freezes` pass) |
| 6b | F6 | Real Ed25519 TUF via `python-tuf` (`tuf.api.metadata`) | **Verified** | `buzz-pkg/buzzd/tuf_ed25519.py` + `buzz-pkg/buzzd/catalog.py` (`Ed25519CatalogVerifier`, OpenSSL 3 `libcrypto.so.3` Ed25519 keys/sigs + `python-tuf 6.0.0` `Metadata.from_dict` strict schema check); `tests/test_tuf_hardening.py` passes on host & inside `localhost/buzz-rootfs-ready` (enforces M-of-N thresholds, snapshot/targets SHA-256 + length pinning, 1-field tamper rejection, anti-rollback). Existing `CatalogVerifier` keeps legacy `bytes`-secret unit test API separated from Ed25519 |
| 6c | F6 | QML Store bound to `org.buzzos.pkg` D-Bus API | **Verified** (D-Bus binding & `dbus-run-session` live RPC; standalone `qmllint` absent on host) | `buzz-pkg/buzzd/dbus_service.py` (`StoreRows`, `ListDomains`, `UnfreezeDomain`, `RestoreDomain`, `load_default_catalog`), `config/dbus-1/org.buzzos.pkg.conf`, `buzz-pkg/store-gui/store_dbus_bridge.py`, `buzz-pkg/store-gui/{BuzzStore.qml,FortressHudPill.qml,QuarantineDiffDialog.qml}`; `test_dbus_and_watch.py::test_live_gio_session_dbus_end_to_end` verified live `org.buzzos.pkg` D-Bus calls under `dbus-run-session` |
| 6d | F7 | Complete Debian packaging (`packages/`, 10 source packages) | **Verified** | Complete `debian/{control,changelog,rules,copyright[,install]}` across all 10 packages (`buzz-os-branding`, `buzz-os-desktop`, `buzz-os-desktop-settings`, `buzz-os-installer-settings`, `buzz-os-keyring`, `buzz-os-livecfg`, `buzz-os-runtime-setup`, `buzz-pkg`, `buzz-store`, `buzz-welcome`) + `scripts/build-debs.sh`; built & inspected all 10 `.deb` packages (`dpkg-deb -I`), verified in `tests/test_packaging_and_sbom.py` |
| 6e | F8 | SBOM, `LICENSE`, `SECURITY.md`, key ceremony, external audit, legal/IPR | **Implemented (tooling/docs); Human-Gated for GA** | `scripts/generate-sbom.py` (deterministic CycloneDX 1.5 JSON), `LICENSE` (MIT + GPL-2.0-only for eBPF), `SECURITY.md`, `catalog/keys/README.md` (public keys only); `tests/test_packaging_and_sbom.py` passes. External penetration audit, hardware-token M-of-N offline key ceremony, and formal `ID_LIKE`/trademark legal review remain blocked on human/external sign-off |

## Independent Verification Caveats (2026-12-18)

- **F1 item 1**: dm-verity is wired and present in the shipped ISO. Independently
  checked: the ISO's `grub.cfg` carries `roothash=`, and the extracted initrd's
  `scripts/casper` mounts with `verity.hashdevice`/`verity.roothash`/
  `verity.oncorruption=panic`. Caveat (default ISO): the root hash is read
  from the unsigned GRUB boot configuration on the same medium, so the
  default live ISO provides integrity, not authenticity. Authenticated live
  boot is available opt-in via `scripts/03-build-iso.sh --secure-boot`
  (shim -> MOK-signed systemd-boot -> MOK-signed live UKI with `roothash=`
  inside the signed cmdline, embedded as a FAT32 UEFI boot image) and was
  verified end-to-end on 2026-12-18 via `scripts/verify-live-secboot.sh`:
  Secure Boot rejected the unenrolled MOK (0x1A), `BUZZ-MOK.der` was
  enrolled from the ISO boot image via MokManager, and the signed UKI
  booted casper with dm-verity enforcement and no corruption/panic.
  Log kept at `build/live-secboot-verify.log`.
- **F1 item 3**: independently re-verified: the current ISO SHA-256 and
  `rootfs.manifest` match the saved baselines.
- **F1 item 2**: re-verified on 2026-12-18 via `scripts/verify-secboot-ab.sh`
  (KVM + OVMF Secure Boot); log kept at `build/secboot-verify.log`.
- **F4 item 4**: re-verified end-to-end on 2026-12-18 via
  `scripts/verify-f4-install.sh` (QEMU UEFI Secure Boot + swtpm TPM2): headless
  install onto a 32 GiB disk, MOK enrollment, Boot 1 dm-verity EROFS root +
  LUKS2 Btrfs subvolumes, TPM2 enrollment (PCRs 4+7+14) with recovery key,
  Snapper snapshot restore, and Boot 2 TPM2 auto-unlock with no passphrase.
  Log kept at `build/f4-verify.log`. (Interactive Calamares clicking is still
  not exercised by this script.)
- **Trust anchors**: pinned Ed25519 TUF public keys for the root (threshold 1)
  and the timestamp/snapshot/targets online roles are now published in
  `catalog/keys/*.pub`; a bundle built from them verifies with
  `Ed25519CatalogVerifier`. Private key material stays under `build/tuf-keys/`
  (gitignored). The full M-of-N offline key ceremony is still human-gated.
- **Signing keys**: `build-uki-ab.sh` refuses an ephemeral MOK key when
  `BUZZ_RELEASE_BUILD=1`, and warns with the certificate fingerprint otherwise.
