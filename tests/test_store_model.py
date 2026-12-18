"""Buzz Store view-model generation consumed by the QML frontend."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from compat import load_catalog_directory  # noqa: E402
from store_model import build_store_rows, load_store_catalog, write_store_catalog  # noqa: E402

ENTRIES = load_catalog_directory(ROOT / "catalog" / "entries")
QML_FIELDS = (
    "appId",
    "name",
    "runtime",
    "trustTier",
    "compatTier",
    "netDefault",
    "minRamMb",
    "installed",
    "eligible",
    "blocked",
)


class TestStoreModel(unittest.TestCase):
    def test_rows_expose_qml_fields_and_installed_flag(self) -> None:
        rows = build_store_rows(ENTRIES, {"org-mozilla-firefox"}, ram_mb=4096, hw_virt=True)
        for row in rows:
            for key in QML_FIELDS:
                self.assertIn(key, row, row["appId"])
        firefox = next(r for r in rows if r["appId"] == "org.mozilla.firefox")
        vlc = next(r for r in rows if r["appId"] == "org.videolan.vlc")
        self.assertTrue(firefox["installed"])
        self.assertFalse(vlc["installed"])

    def test_low_ram_marks_vm_apps_blocked(self) -> None:
        rows = build_store_rows(ENTRIES, ram_mb=2048, hw_virt=False)
        valorant = next(r for r in rows if r["appId"] == "com.riotgames.valorant")
        self.assertFalse(valorant["eligible"])
        self.assertIn("4096", valorant["blocked"])

    def test_catalog_json_roundtrip(self) -> None:
        rows = build_store_rows(ENTRIES)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.json"
            write_store_catalog(path, rows)
            self.assertEqual(load_store_catalog(path), rows)


if __name__ == "__main__":
    unittest.main()
