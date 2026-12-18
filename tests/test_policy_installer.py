"""Domain policy installation: generated unit + AppArmor profile on disk."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from containment import (  # noqa: E402
    ContainmentManager,
    SystemPolicyInstaller,
    normalize_network_class,
)


class TestPolicyInstaller(unittest.TestCase):
    def test_network_aliases(self) -> None:
        self.assertEqual(normalize_network_class("off"), "none")
        self.assertEqual(normalize_network_class("cut"), "none")
        self.assertEqual(normalize_network_class("grant"), "web")
        self.assertEqual(normalize_network_class("updates"), "updates")
        self.assertEqual(normalize_network_class("bogus"), "none")

    def test_register_and_destroy_manage_unit_and_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            calls: list[list[str]] = []
            policy = SystemPolicyInstaller(root=root, runner=calls.append)
            mgr = ContainmentManager(root / "state", policy=policy)

            mgr.register_domain("vlc", world="wine", network="off")
            unit = root / "etc" / "systemd" / "system" / "app-wine-vlc.service"
            profile = root / "etc" / "apparmor.d" / "buzz-dom-wine-vlc"
            self.assertTrue(unit.is_file())
            self.assertTrue(profile.is_file())
            self.assertIn("PrivateNetwork=yes", unit.read_text(encoding="utf-8"))
            self.assertIn("profile buzz-dom-wine-vlc", profile.read_text(encoding="utf-8"))
            self.assertIn(["systemctl", "daemon-reload"], calls)
            self.assertIn(["apparmor_parser", "-r", str(profile)], calls)

            mgr.destroy_domain("vlc")
            self.assertFalse(unit.exists())
            self.assertFalse(profile.exists())


if __name__ == "__main__":
    unittest.main()
