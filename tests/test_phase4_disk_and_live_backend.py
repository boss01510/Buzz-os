"""Phase F4/F6 tests for repart.d, Calamares, systemd units, and BtrfsSubvolumeStore."""

from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from containment import BtrfsSubvolumeStore  # noqa: E402

_BUZZ_PATH = ROOT / "buzz-pkg" / "buzz"
_LOADER = SourceFileLoader("buzz_cli_p4", str(_BUZZ_PATH))
_SPEC = importlib.util.spec_from_loader("buzz_cli_p4", _LOADER)
assert _SPEC is not None and _SPEC.loader is not None
buzz_cli = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(buzz_cli)


class TestPhase4And6(unittest.TestCase):
    def test_repart_and_calamares_enforce_luks_tpm2_and_btrfs_layout(self) -> None:
        esp = (ROOT / "config" / "repart.d" / "10-esp.conf").read_text(encoding="utf-8")
        root_a = (ROOT / "config" / "repart.d" / "20-root-a.conf").read_text(encoding="utf-8")
        root_b = (ROOT / "config" / "repart.d" / "30-root-b.conf").read_text(encoding="utf-8")
        state = (ROOT / "config" / "repart.d" / "40-state-luks.conf").read_text(encoding="utf-8")
        calamares = (
            ROOT
            / "packages"
            / "buzz-os-installer-settings"
            / "calamares"
            / "modules"
            / "partition.conf"
        ).read_text(encoding="utf-8")

        self.assertIn("Type=esp", esp)
        self.assertIn("ReadOnly=yes", root_a)
        self.assertIn("ReadOnly=yes", root_b)
        self.assertIn("Encrypt=tpm2", state)
        self.assertIn("Format=btrfs", state)
        self.assertIn("/@domains", state)
        self.assertIn("enableLuksAutomatedPartitioning: true", calamares)
        # Subvolumes are consumed by the mount module, not partition.
        mount_conf = (
            ROOT
            / "packages"
            / "buzz-os-installer-settings"
            / "calamares"
            / "modules"
            / "mount.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("/var/lib/buzz/domains", mount_conf)

        settings = (
            ROOT
            / "packages"
            / "buzz-os-installer-settings"
            / "calamares"
            / "settings.conf"
        ).read_text(encoding="utf-8")
        branding_desc = (
            ROOT
            / "packages"
            / "buzz-os-installer-settings"
            / "calamares"
            / "branding"
            / "buzz-os"
            / "branding.desc"
        ).read_text(encoding="utf-8")
        self.assertIn("branding: buzz-os", settings)
        self.assertIn("componentName:   buzz-os", branding_desc)

    def test_systemd_units_match_fortress_budget_and_hardening(self) -> None:
        buzzd_unit = (ROOT / "config" / "systemd" / "buzzd.service").read_text(encoding="utf-8")
        buzz_slice = (ROOT / "config" / "systemd" / "buzz.slice").read_text(encoding="utf-8")
        self.assertIn("MemoryMax=40M", buzzd_unit)
        self.assertIn("NoNewPrivileges=yes", buzzd_unit)
        self.assertIn("ProtectSystem=strict", buzzd_unit)
        self.assertIn("MemoryAccounting=yes", buzz_slice)

    def test_btrfs_store_issues_readonly_snapshots_when_btrfs_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = BtrfsSubvolumeStore(Path(tmp), use_btrfs=True)
            calls: list[tuple[str, ...]] = []

            def fake_run(*args: str) -> None:
                calls.append(args)
                if args[:2] == ("subvolume", "create"):
                    Path(args[2]).mkdir(parents=True, exist_ok=True)
                elif args[:3] == ("subvolume", "snapshot", "-r"):
                    Path(args[4]).mkdir(parents=True, exist_ok=True)
                elif args[:2] == ("subvolume", "snapshot"):
                    Path(args[3]).mkdir(parents=True, exist_ok=True)

            with patch.object(store, "_run_btrfs", side_effect=fake_run):
                store.take_snapshot("vlc", "1")
                store.rollback_snapshot("vlc", "1")

            self.assertEqual(calls[0][:2], ("subvolume", "create"))
            self.assertEqual(calls[1][:3], ("subvolume", "snapshot", "-r"))
            self.assertEqual(calls[2][:2], ("subvolume", "delete"))
            self.assertEqual(calls[3][:2], ("subvolume", "snapshot"))

    def test_buzz_system_status_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("BUZZ_STATE_DIR")
            os.environ["BUZZ_STATE_DIR"] = tmp
            try:
                self.assertEqual(buzz_cli.main(["system", "status"]), 0)
            finally:
                if old is None:
                    os.environ.pop("BUZZ_STATE_DIR", None)
                else:
                    os.environ["BUZZ_STATE_DIR"] = old


if __name__ == "__main__":
    unittest.main()
