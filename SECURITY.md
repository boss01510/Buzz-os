# Buzz OS Fortress Edition — Security & Release Governance Policy

## Architecture & Fail-Closed Guarantees
- **Immutable OS Base**: Root filesystem uses read-only EROFS + `dm-verity` (`oncorruption=panic`). Live ISO media enforces `dm-verity` in initramfs `casper` before pivot. On the default live ISO the root hash is carried in the unsigned GRUB boot configuration, so live-media verification provides integrity but not authenticity. Authenticated live boot is available opt-in via `scripts/03-build-iso.sh --secure-boot [--mok-key K --mok-cert C]`, which embeds `shim -> systemd-boot (MOK) -> signed live UKI` (root hash inside the signed cmdline) in the UEFI boot image; release builds should use this path with a real MOK key.
- **Verified Boot**: UKI signed with owner MOK / Secure Boot keys, `shim -> systemd-boot`, and TPM2 LUKS2 auto-unlock bound to PCRs `4+7+14`.
- **Isolated Domains**: User apps run inside dedicated `buzz-pkg` domains (`app-linux-*`, `app-wine-*`, `app-android-*`, `app-vm-*`) confined with systemd hardening, nftables egress filtering, AppArmor profiles, and `<2s` containment freeze (`fanotify` + eBPF tracepoints).
- **Signed Catalog**: Repository metadata follows TUF v1.0 with Ed25519 signatures, anti-rollback version watermarks, threshold root verification, and per-publisher host allowlists.

## Reporting Vulnerabilities
Do not open public issues for unpatched security vulnerabilities or bypasses. Report privately to `security@buzz-os.example` with reproduction steps, affected component/version, and impact assessment.

## Release Readiness Gates (Human-Gated Items Before Public GA)
1. **Offline Key Ceremony**: Production MOK, UKI, APT archive, and TUF M-of-N Root keys MUST be generated offline on hardware security tokens (HSM / YubiKey) by quorum custodians before publishing official builds. No private keys are stored in git.
2. **External Penetration Audit**: Commission an independent third-party audit covering initramfs verity, `bwrap-buzz` confinement, `buzzd` D-Bus / Polkit surfaces, and TUF rollback handling.
3. **Legal / IPR Review**: Complete trademark and redistribution review for `ID_LIKE=ubuntu debian`, upstream fonts/icons (`licenses/`), and optional Windows/Android runtime setup notices (requiring user-supplied licensed media).
