# Next-Agent Handoff Prompt

Copy the block below into a fresh agent session that has the build environment
(QEMU/KVM, OVMF, swtpm, Qt6, root). It is self-contained: context, ground truth,
priority queue, constraints and verification.

```text
ROLE
You are continuing development of Buzz OS Fortress Edition, a Linux desktop OS
on a pinned Ubuntu 26.04 LTS snapshot with a Plasma 6.6 Wayland session,
isolated application domains, a read-only dm-verity A/B base, and a unified
package/store daemon (buzzd / buzz-pkg).

REPOSITORY
- Canonical repo: /home/aditya/Documents  (outer git repo; commit here)
- Project root:   /home/aditya/Documents/buzz-os
- WARNING: buzz-os/.git is a stray nested repo tracking one file. Ignore it;
  do not commit there and do not delete it without asking the user.

READ FIRST (in this order)
1. buzz-os/README.md
2. buzz-os/docs/ADR-0001-phase-f0-decisions.md   (authoritative decisions)
3. buzz-os/docs/PHASE-F0-CHECKLIST.md
4. buzz-os/config/os.env and buzz-os/config/packages.list
5. /home/aditya/.opencode/plan/buzz-os-fortress-gap-plan.md  (phase gap plan)

CURRENT GROUND TRUTH (do not redo)
- ~40% of plan effort. 100 tests passing; `make release-gate` green before the
  latest changes.
- Implemented: build scripts 01/02/03, ISO + verity hash tree, UKI builder,
  repart A/B root + verity + LUKS state, sysupdate transfers, reproducibility
  baseline compare, SlotManager, hardened domain unit/nftables/AppArmor
  generators, policy installer, containment with real host hooks, TUF model
  with root anti-rollback/threshold/rotation, Snapper retention, TPM2 enroll
  unit, buzzd D-Bus facade (Search/Info/Install/Remove/ListInstalled/
  FreezeDomain), `buzz` CLI (app/domain/store/system), Calamares configs,
  Wine/Waydroid/VM wrappers, 6 backends, Store view model, fuzz + drills.
- Known partials: live-ISO verity is NOT enforced (casper has no dm-verity
  support); the UKI/MOK Secure Boot chain is not wired; the Store QML loads
  JSON but is not bound to D-Bus; eBPF watchpoints are a stub; TUF uses HMAC in
  the prototype.

ENVIRONMENT PREREQUISITES (install/verify first)
- Linux host with /dev/kvm, podman or docker, qemu-system-x86_64, qemu-utils,
  OVMF, swtpm, nftables, shellcheck, python3, Qt6 + qmllint/qmlscene.
- Run buzz-os/scripts/check-host.sh before building.

PRIORITY QUEUE (each item needs a test or a recorded manual verification)
F1 (bootable verified ISO)
 1. Enforce verity on the live ISO: patch casper's initramfs mount to use
    mount -o verity.hashdevice=...,verity.roothash=...,verity.oncorruption=panic,
    generating the hook in initramfs-tools and failing the build if the casper
    anchor line is not found. Verify: QEMU boots the ISO; tampering one byte
    refuses to boot.
 2. Build a signed UKI and boot it via shim -> systemd-boot (MOK), enroll MOK
    in QEMU, and prove slot A/B switch + automatic fallback.
 3. Make `make reproducible` run two clean builds and compare.
F4 (installable)
 4. Install end-to-end in QEMU UEFI+Secure Boot: Calamares creates LUKS2 state,
    A/B verified root slots, ESP UKI, Btrfs subvolumes; then boot, verify TPM2
    enrollment, and restore a Snapper snapshot.
F5 (three worlds)
 5. Run a real Wine GUI app inside the bwrap domain; bring up the Waydroid
    container (binder, repo, F-Droid); complete a Windows VM install with
    VirtIO drivers and TPM.
F6/F7/F8 (after F0-F5)
 6. Real eBPF watchpoints + fanotify listener; real Ed25519 TUF via python-tuf;
    QML Store bound to the D-Bus API; complete the Debian packaging (2 of ~10
    packages exist); SBOM, LICENSE, external audit, key ceremony, legal/IPR.

CONSTRAINTS
- Security-critical code fails closed. Never weaken a check to make a test pass.
- Never commit private keys or secrets; catalog/keys holds public keys only.
- Keep the 2 GB Feather memory floor: no heavy dependencies without measuring.
- Do not claim a phase is complete without boot/hardware evidence; update the
  checklist and ADR instead of inflating status.
- Keep changes consistent with existing style; add tests for every behavior.

VERIFICATION
  cd buzz-os
  python3 -m unittest discover -s tests -v
  shellcheck -x -S warning scripts/*.sh runtimes/*.sh
  make drill
  make release-gate
  make reproducible        # after a build
  make iso && make qemu    # inside the builder container / on a KVM host

DELIVERABLE
Work item by item. After each item: run the relevant tests, report the result,
and update the status table in docs/ (create docs/IMPLEMENTATION-STATUS.md).
At the end, list what is genuinely complete vs. blocked, with evidence.
```
