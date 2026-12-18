#!/usr/bin/env python3
"""Buzz OS Fortress local chaos drill harness (F-CONTAIN, F-ESCAPE-POLICY, F-TX-FAULT, F-RAM)."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from containment import ContainmentManager, ContainmentState  # noqa: E402
from domain_gen import DomainSpec, render_nftables_ruleset, render_systemd_unit  # noqa: E402
from release_ops import (  # noqa: E402
    CanaryController,
    CanaryReport,
    KeyringCustodian,
    audit_privilege_surface,
    parse_manifest_section,
)
from state_machine import BuzzTxError, TransactionEngine, TxRecord, TxState  # noqa: E402

sys.path.insert(0, str(ROOT / "tests"))
from fuzz_harness import run_all_fuzz  # noqa: E402


def drill_f_contain() -> tuple[bool, str]:
    """Plant ELF payload in APP-WINE domain, freeze <2s, diagnose, restore clean snapshot."""
    with tempfile.TemporaryDirectory() as tmp:
        mgr = ContainmentManager(Path(tmp))
        mgr.register_domain("vlc", world="wine", network="off")
        mgr.register_domain("notes", world="linux", network="none")

        live_vlc = mgr.store.domain_dir("vlc")
        (live_vlc / "clean.cfg").write_text("volume=80\n", encoding="utf-8")
        mgr.store.take_snapshot("vlc", "14")
        reg = mgr._load_registry()
        reg["vlc"].latest_snapshot = "14"
        mgr._save_registry(reg)

        # Plant hostile ELF + tamper config inside vlc domain
        evil = live_vlc / "payload.bin"
        evil.write_bytes(b"\x7fELF\x02\x01\x01\x00evil")
        evil.chmod(0o755)
        (live_vlc / "clean.cfg").write_text("volume=0;pwn=1\n", encoding="utf-8")

        t0 = time.monotonic()
        _, freeze_ms = mgr.freeze("vlc", reason="watchpoint:EXE-IN-DATA")
        diff = mgr.diagnose("vlc")
        mgr.restore("vlc", snapshot_id="14")
        resumed = mgr.resume("vlc", quiet_seconds=0)
        total_ms = (time.monotonic() - t0) * 1000.0

        ok = (
            freeze_ms < 2000.0
            and total_ms < 300000.0
            and "payload.bin" in diff.created_executables
            and not evil.exists()
            and (live_vlc / "clean.cfg").read_text(encoding="utf-8") == "volume=80\n"
            and resumed.state == ContainmentState.NORMAL
            and mgr.status("notes").state == ContainmentState.NORMAL
        )
        return ok, f"freeze={freeze_ms:.2f}ms total={total_ms:.2f}ms diff={diff.total_changed}"


def drill_f_escape_policy() -> tuple[bool, str]:
    """Verify generated systemd + nftables policies block cross-domain & offline Wine egress."""
    wine_spec = DomainSpec(name="vlc", world="wine", network_class="none")
    web_spec = DomainSpec(name="firefox", world="linux", network_class="web")
    unit = render_systemd_unit(wine_spec)
    rules = render_nftables_ruleset([wine_spec, web_spec])
    ok = (
        "PrivateNetwork=yes" in unit
        and "DevicePolicy=closed" in unit
        and "ProtectHome=yes" in unit
        and "NoNewPrivileges=yes" in unit
        and "ReadWritePaths=/var/lib/buzz/domains/wine/vlc" in unit
        and "policy drop;" in rules
        and "# dom.wine-vlc: offline (no host egress rule)" in rules
        and 'socket cgroupv2 level 2 "buzz.slice/app-linux-firefox.service"' in rules
        and 'cgroup2 "dom.' not in rules
    )
    return ok, "unit+nftables default-deny verified"


def drill_f_tx_fault() -> tuple[bool, str]:
    """Simulate power loss in Applying state and verify write-ahead journal rollback."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eng = TransactionEngine(root / "journal", root / "lock")
        rec = TxRecord(tx_id="tx-drill", app_id="org.test.app", runtime="apt", system_level=True, snapshot_id="9")
        eng.write_ahead(rec, TxState.APPLYING)

        rolled_back: list[str] = []
        recovered = eng.recover_incomplete(lambda r: rolled_back.append(r.snapshot_id or ""))
        ok = (
            len(recovered) == 1
            and recovered[0].state == TxState.FAILED
            and rolled_back == ["9"]
        )
        return ok, f"recovered={len(recovered)} rollback_snap={rolled_back}"


def drill_f_ram_budget() -> tuple[bool, str]:
    """Verify 2 GB Feather RAM arithmetic sums to <= 2000 MB of 2048 MB floor."""
    segments = {
        "kernel_systemd": 300,
        "feather_plasma": 650,
        "buzzd_monitors": 50,
        "one_app_domain": 400,
        "free_headroom": 600,
    }
    total = sum(segments.values())
    ok = total <= 2000
    return ok, f"budget={total}MB / 2048MB"


def drill_f_update_canary() -> tuple[bool, str]:
    """Verify failed canary telemetry aborts rollout before >1% and keeps healthy fallback."""
    ctrl = CanaryController()
    failed = ctrl.evaluate(
        CanaryReport("26.04.2", boot_ok=False, net_ok=True, app_launch_ok=True, error_rate=0.0, population_pct=0.5)
    )
    ok_promote = ctrl.evaluate(
        CanaryReport("26.04.2-r1", boot_ok=True, net_ok=True, app_launch_ok=True, error_rate=0.002, population_pct=0.8)
    )
    ok = failed.action == "abort_and_fallback" and ok_promote.action == "promote"
    return ok, f"bad={failed.action}, good={ok_promote.action}"


def drill_f_key_revoke() -> tuple[bool, str]:
    """Rehearse offline M-of-N key ceremony + stolen intermediate key revocation drill."""
    cust = KeyringCustodian("root-1", b"offline-root", quorum_signers=("holder-a", "holder-b"))
    old_bundle = cust.issue_root_bundle({"int-1": b"secret-1"}, ("holder-a", "holder-b"))
    new_bundle = cust.revoke_and_rotate("int-1", "int-2", b"secret-2", ("holder-a", "holder-b"))
    verifier = cust.verifier()
    verifier.verify_bundle(*new_bundle)
    rejected_old = False
    try:
        verifier.verify_bundle(*old_bundle)
    except BuzzTxError:
        rejected_old = True
    return rejected_old and "int-1" in cust.revoked_keys, f"revoked={sorted(cust.revoked_keys)} v={cust.root_version}"


def drill_f_priv_audit() -> tuple[bool, str]:
    """Verify privilege-surface audit allows packages.list entries and catches rogue setuid."""
    suid_allow = parse_manifest_section(ROOT / "config" / "packages.list", "setuid-allowlist")
    clean_ok, _ = audit_privilege_surface(["/usr/bin/sudo.ws", "/usr/bin/bwrap"], suid_allow)
    rogue_ok, bad = audit_privilege_surface(["/usr/bin/sudo.ws", "/tmp/evil-suid"], suid_allow)
    return clean_ok and not rogue_ok and "setuid:/tmp/evil-suid" in bad, f"allowlist={len(suid_allow)} rogue_caught={bad}"


def drill_f_fuzz() -> tuple[bool, str]:
    """Run bounded deterministic fuzzing against catalog parser, TUF verifier, and D-Bus facade."""
    return run_all_fuzz(iterations=150)


def main() -> int:
    drills = [
        ("F-CONTAIN", drill_f_contain),
        ("F-ESCAPE-POLICY", drill_f_escape_policy),
        ("F-TX-FAULT", drill_f_tx_fault),
        ("F-RAM-BUDGET", drill_f_ram_budget),
        ("F-UPDATE-CANARY", drill_f_update_canary),
        ("F-KEY-REVOKE", drill_f_key_revoke),
        ("F-PRIV-AUDIT", drill_f_priv_audit),
        ("F-FUZZ", drill_f_fuzz),
    ]
    print("=== Buzz OS Fortress Chaos Drill Scorecard ===")
    all_ok = True
    for name, fn in drills:
        passed, detail = fn()
        tag = "PASS" if passed else "FAIL"
        print(f"[{tag}] {name:<16} {detail}")
        if not passed:
            all_ok = False
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
