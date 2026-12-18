"""Reproducibility comparison helper (build rule 5)."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from compare_manifests import compare, main  # noqa: E402


class TestCompareManifests(unittest.TestCase):
    def test_identical_manifests_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a").write_text("x\ny\n", encoding="utf-8")
            (root / "b").write_text("x\ny\n", encoding="utf-8")
            self.assertEqual(compare(root / "a", root / "b"), [])

    def test_differences_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a").write_text("x\ny\n", encoding="utf-8")
            (root / "b").write_text("x\nz\n", encoding="utf-8")
            diffs = compare(root / "a", root / "b")
            self.assertIn("only in baseline: y", diffs)
            self.assertIn("only in current: z", diffs)

    def test_main_saves_baseline_then_detects_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            baseline = root / "repro" / "manifest"
            current = root / "manifest"
            current.write_text("a\nb\n", encoding="utf-8")

            self.assertEqual(main(["--baseline", str(baseline), "--current", str(current)]), 0)
            self.assertTrue(baseline.is_file())
            self.assertEqual(main(["--baseline", str(baseline), "--current", str(current)]), 0)

            current.write_text("a\nc\n", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(
                    main(["--baseline", str(baseline), "--current", str(current)]), 1
                )
            self.assertIn("only in current: c", err.getvalue())

    def test_missing_current_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(
                    main(["--baseline", str(root / "b"), "--current", str(root / "missing")]),
                    1,
                )


if __name__ == "__main__":
    unittest.main()
