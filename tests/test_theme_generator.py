"""Tests for branding/generate_themes.py single-source token compiler."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "branding"))

from generate_themes import generate_all  # noqa: E402


class TestThemeGenerator(unittest.TestCase):
    def test_generates_all_surface_themes_and_kwin_aura_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            written = generate_all(ROOT / "branding" / "tokens.json", out_dir)
            self.assertEqual(len(written), 11)

            sleek = (out_dir / "plasma" / "BuzzSleekDark.colors").read_text(encoding="utf-8")
            # Selection foreground must use dark background #14161B (20,22,27) on amber
            self.assertIn("[Colors:Selection]", sleek)
            self.assertIn("BackgroundNormal=255,179,0", sleek)
            self.assertIn("ForegroundNormal=20,22,27", sleek)

            kwin = (out_dir / "kwin" / "buzz-domain-aura.kwinrules").read_text(encoding="utf-8")
            self.assertIn("app-wine-offline-*", kwin)
            self.assertIn("#FFB300", kwin)
            self.assertIn("app-burner-*", kwin)

            svg = (out_dir / "wallpaper" / "buzz-fortress-dark.svg").read_text(encoding="utf-8")
            self.assertIn("BUZZ OS FORTRESS", svg)
            self.assertIn("#FFB300", svg)
            kwinrc = (out_dir / "xdg" / "kwinrc").read_text(encoding="utf-8")
            self.assertIn("blurEnabled=false", kwinrc)
            self.assertIn("AnimationDurationFactor=0.5", kwinrc)


if __name__ == "__main__":
    unittest.main()
