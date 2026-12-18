# Buzz OS Fortress Edition

A Linux desktop OS under development on a pinned Ubuntu 26.04 LTS base with a
Plasma Wayland session, isolated application domains, verified base-image boot,
and a unified package/store daemon (`buzz-pkg` / `buzzd`).

## Current status

Phase F0 scaffold and Rev 5 design corrections are in place. Boot/installer
scripts (`01-bootstrap.sh`, `03-build-iso.sh`) are early prototypes; the F0
checklist in `docs/PHASE-F0-CHECKLIST.md` must be completed before Phase F1.

## Quick start

```bash
make check-host       # verify host tooling (podman/docker, QEMU, KVM, nft, OVMF, disk)
make contrast         # WCAG 2.2 AA token contrast check
make lint             # shellcheck scripts/
make check-policy     # domain unit + nftables policy tests
make test             # all unit/contrast/fault-injection tests
make drill            # local Fortress drill simulator (F-CONTAIN, F-RAM, ...)
```

The authoritative decision record is `docs/ADR-0001-phase-f0-decisions.md`.
Build pins live in `config/os.env`; packages and allowlists live in
`config/packages.list`.
# Buzz-os
# Buzz-os
