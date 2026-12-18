"""Phase F8 release engineering, canary, key-custody revocation, setuid audit, and fuzz tests."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))
sys.path.insert(0, str(ROOT / "tests"))

from fuzz_harness import run_all_fuzz  # noqa: E402
from release_ops import (  # noqa: E402
    CanaryController,
    CanaryReport,
    KeyringCustodian,
    audit_privilege_surface,
    parse_manifest_section,
)
from state_machine import BuzzTxError  # noqa: E402


class TestPhase8Release(unittest.TestCase):
    def test_canary_aborts_on_failure_or_excess_exposure(self) -> None:
        ctrl = CanaryController()
        bad_boot = ctrl.evaluate(
            CanaryReport("26.04.2", boot_ok=False, net_ok=True, app_launch_ok=True, error_rate=0.0, population_pct=0.5)
        )
        self.assertEqual(bad_boot.action, "abort_and_fallback")

        too_wide = ctrl.evaluate(
            CanaryReport("26.04.2", boot_ok=True, net_ok=True, app_launch_ok=True, error_rate=0.0, population_pct=1.5)
        )
        self.assertEqual(too_wide.action, "abort_and_fallback")

        healthy = ctrl.evaluate(
            CanaryReport("26.04.2", boot_ok=True, net_ok=True, app_launch_ok=True, error_rate=0.005, population_pct=0.9)
        )
        self.assertEqual(healthy.action, "promote")

    def test_key_ceremony_quorum_and_stolen_key_revocation(self) -> None:
        now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
        cust = KeyringCustodian("root-1", b"hw-root-secret", quorum_signers=("alice", "bob"), required_quorum=2)

        with self.assertRaises(BuzzTxError):
            cust.issue_root_bundle({"int-1": b"k1"}, approvers=("alice",), now=now)

        bundle_v1 = cust.issue_root_bundle({"int-1": b"k1"}, approvers=("alice", "bob"), now=now)
        bundle_v2 = cust.revoke_and_rotate("int-1", "int-2", b"k2", approvers=("alice", "bob"), now=now)
        verifier = cust.verifier()
        verifier.verify_bundle(*bundle_v2, now=now)

        with self.assertRaises(BuzzTxError):
            verifier.verify_bundle(*bundle_v1, now=now)

    def test_privilege_surface_audit_script_and_manifest(self) -> None:
        script = ROOT / "scripts" / "audit-privilege-surface.sh"
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            sudo_bin = fake_root / "usr" / "bin" / "sudo.ws"
            sudo_bin.parent.mkdir(parents=True, exist_ok=True)
            sudo_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            sudo_bin.chmod(0o4755)

            clean_run = subprocess.run(
                ["bash", str(script), str(fake_root)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(clean_run.returncode, 0, clean_run.stderr)

            rogue = fake_root / "usr" / "bin" / "unlisted-suid"
            rogue.write_text("#!/bin/sh\n", encoding="utf-8")
            rogue.chmod(0o4755)
            rogue_run = subprocess.run(
                ["bash", str(script), str(fake_root)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(rogue_run.returncode, 0)
            self.assertIn("/usr/bin/unlisted-suid", rogue_run.stderr)

    def test_deterministic_fuzz_harness_runs_clean(self) -> None:
        ok, summary = run_all_fuzz(iterations=200)
        self.assertTrue(ok)
        self.assertIn("crashes=0", summary)


if __name__ == "__main__":
    unittest.main()
