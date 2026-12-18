"""Snapper retention policy generation for Fortress volumes."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from snapshot_policy import (  # noqa: E402
    APP_DOMAINS,
    PKG_STATE,
    VOLUMES,
    render_snapper_config,
    write_snapper_configs,
)


class TestSnapshotPolicy(unittest.TestCase):
    def test_app_domain_retention_matches_plan(self) -> None:
        self.assertEqual(APP_DOMAINS.timeline_hourly, 24)
        self.assertEqual(APP_DOMAINS.timeline_daily, 7)
        self.assertEqual(APP_DOMAINS.timeline_weekly, 4)
        self.assertFalse(PKG_STATE.timeline_enabled)

    def test_rendered_config_is_valid_snapper_ini(self) -> None:
        text = render_snapper_config("/var/lib/buzz/domains", APP_DOMAINS)
        self.assertIn('SUBVOLUME="/var/lib/buzz/domains"', text)
        self.assertIn('FSTYPE="btrfs"', text)
        self.assertIn('TIMELINE_CREATE="yes"', text)
        self.assertIn('TIMELINE_LIMIT_HOURLY="24"', text)
        self.assertIn('TIMELINE_LIMIT_DAILY="7"', text)
        self.assertIn('NUMBER_LIMIT="24"', text)
        pkg = render_snapper_config("/var", PKG_STATE)
        self.assertIn('TIMELINE_CREATE="no"', pkg)

    def test_writes_all_volume_configs_and_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            written = write_snapper_configs(root)
            configs = root / "etc" / "snapper" / "configs"
            self.assertEqual(
                {p.name for p in configs.iterdir()}, set(VOLUMES)
            )
            default = (root / "etc" / "default" / "snapper").read_text(encoding="utf-8")
            for name in VOLUMES:
                self.assertIn(name, default)
            self.assertIn(root / "etc" / "default" / "snapper", written)


if __name__ == "__main__":
    unittest.main()
