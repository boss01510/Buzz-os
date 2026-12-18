"""Waydroid upstream repository pin (D5)."""

from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TestWaydroidRepo(unittest.TestCase):
    def test_sources_file_matches_pinned_suite(self) -> None:
        env = (ROOT / "config" / "os.env").read_text(encoding="utf-8")
        suite = re.search(r'WAYDROID_REPO_SUITE="([^"]+)"', env).group(1)
        url = re.search(r'WAYDROID_REPO_URL="([^"]+)"', env).group(1)
        sources = (ROOT / "config" / "apt" / "sources.list.d" / "waydroid.sources").read_text(
            encoding="utf-8"
        )
        self.assertIn(f"URIs: {url}", sources)
        self.assertIn(f"Suites: {suite}", sources)
        self.assertIn("Components: main", sources)
        self.assertIn("Signed-By: /usr/share/keyrings/waydroid.gpg", sources)

    def test_public_key_is_present_and_not_html(self) -> None:
        key = (ROOT / "config" / "apt" / "keys" / "waydroid.gpg").read_bytes()
        self.assertGreater(len(key), 100)
        self.assertFalse(key.lstrip().startswith(b"<"))
        # OpenPGP public-key packet header (old or new format).
        self.assertIn(key[0], (0x99, 0xC6))

    def test_customize_installs_repo(self) -> None:
        script = (ROOT / "scripts" / "02-customize.sh").read_text(encoding="utf-8")
        self.assertIn("waydroid.gpg", script)
        self.assertIn("waydroid.sources", script)


if __name__ == "__main__":
    unittest.main()
