"""Static validation of repart.d slot layout and sysupdate transfer definitions."""

from __future__ import annotations

import configparser
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _read_ini(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    with path.open(encoding="utf-8") as fh:
        parser.read_file(fh)
    return parser


class TestImageLayout(unittest.TestCase):
    def test_sysupdate_transfers_are_valid_partition_targets(self) -> None:
        files = sorted((ROOT / "config" / "sysupdate.d").glob("*.transfer"))
        self.assertGreaterEqual(len(files), 3)
        for path in files:
            cfg = _read_ini(path)
            self.assertIn("Transfer", cfg, path.name)
            self.assertIn("Source", cfg, path.name)
            self.assertIn("Target", cfg, path.name)
            self.assertIn("@v", cfg["Source"]["MatchPattern"], path.name)
            self.assertIn("@v", cfg["Target"]["MatchPattern"], path.name)
            target = cfg["Target"]
            if target["Type"] == "partition":
                # Type=partition must point at a whole disk or "auto"; a
                # partition node (e.g. /dev/gpt-auto-root) is invalid.
                self.assertEqual(target["Path"], "auto", path.name)
                self.assertGreaterEqual(int(target.get("InstancesMax", "2")), 2, path.name)

    def test_repart_has_ab_slots_verity_and_encrypted_state(self) -> None:
        parts: dict[str, dict[str, str]] = {}
        for path in sorted((ROOT / "config" / "repart.d").glob("*.conf")):
            parts[path.name] = dict(_read_ini(path)["Partition"])

        labels = {p.get("Label") for p in parts.values()}
        for expected in (
            "buzz-root-a",
            "buzz-root-b",
            "buzz-verity-a",
            "buzz-verity-b",
            "buzz-state",
        ):
            self.assertIn(expected, labels)

        self.assertTrue(any(p.get("Type") == "esp" for p in parts.values()))

        for name, part in parts.items():
            if part.get("Label", "").startswith("buzz-root-"):
                self.assertEqual(part.get("ReadOnly"), "yes", name)

        state = next(p for p in parts.values() if p.get("Label") == "buzz-state")
        self.assertEqual(state.get("Encrypt"), "tpm2")
        self.assertIn("@home", state.get("Subvolumes", ""))

    def test_labwc_fallback_is_available(self) -> None:
        session = ROOT / "config" / "wayland-sessions" / "labwc.desktop"
        self.assertTrue(session.is_file())
        self.assertIn("Exec=labwc", session.read_text(encoding="utf-8"))
        packages = (ROOT / "config" / "packages.list").read_text(encoding="utf-8")
        self.assertIn("[desktop-fallback]", packages)
        self.assertIn("labwc", packages)
        bootstrap = (ROOT / "scripts" / "01-bootstrap.sh").read_text(encoding="utf-8")
        self.assertIn('read_section_pkgs "desktop-fallback"', bootstrap)
        customize = (ROOT / "scripts" / "02-customize.sh").read_text(encoding="utf-8")
        self.assertIn("wayland-sessions", customize)


if __name__ == "__main__":
    unittest.main()
