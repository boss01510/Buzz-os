"""Phase F1/F2 tests for sysupdate A/B configs, catalog schema, and Phase F1 scripts."""

from __future__ import annotations

import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TestPhase1And2Configs(unittest.TestCase):
    def test_sysupdate_ab_transfers_enforce_two_instances(self) -> None:
        root_tx = (ROOT / "config" / "sysupdate.d" / "10-buzz-root.transfer").read_text(encoding="utf-8")
        uki_tx = (ROOT / "config" / "sysupdate.d" / "20-buzz-uki.transfer").read_text(encoding="utf-8")
        self.assertIn("ReadOnly=yes", root_tx)
        self.assertIn("InstancesMax=2", root_tx)
        self.assertIn("TriesLeft=3", uki_tx)
        self.assertIn("InstancesMax=2", uki_tx)

    def test_catalog_entries_match_required_schema_fields(self) -> None:
        schema = json.loads((ROOT / "catalog" / "schema" / "catalog.schema.json").read_text(encoding="utf-8"))
        required = set(schema["required"])
        entries = list((ROOT / "catalog" / "entries").glob("*.json"))
        self.assertGreaterEqual(len(entries), 2)
        for path in entries:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(required.issubset(data.keys()), f"Missing fields in {path.name}")
            self.assertIn(data["trust"], ("official", "verified", "community"))


if __name__ == "__main__":
    unittest.main()
