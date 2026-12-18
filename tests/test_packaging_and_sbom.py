"""Tests for all 10 Debian packages, CycloneDX SBOM generation, LICENSE, and SECURITY.md."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

EXPECTED_PACKAGES = (
    "buzz-os-branding",
    "buzz-os-desktop",
    "buzz-os-desktop-settings",
    "buzz-os-installer-settings",
    "buzz-os-keyring",
    "buzz-os-livecfg",
    "buzz-os-runtime-setup",
    "buzz-pkg",
    "buzz-store",
    "buzz-welcome",
)


class TestPackagingAndSbom(unittest.TestCase):
    def test_all_ten_debian_source_packages_have_complete_metadata(self) -> None:
        for pkg in EXPECTED_PACKAGES:
            deb_dir = ROOT / "packages" / pkg / "debian"
            self.assertTrue((deb_dir / "control").is_file(), f"Missing {pkg}/debian/control")
            self.assertTrue((deb_dir / "changelog").is_file(), f"Missing {pkg}/debian/changelog")
            self.assertTrue((deb_dir / "rules").is_file(), f"Missing {pkg}/debian/rules")
            self.assertTrue((deb_dir / "copyright").is_file(), f"Missing {pkg}/debian/copyright")

    def test_build_debs_produces_all_ten_packages(self) -> None:
        if not shutil.which("dpkg-deb"):
            self.skipTest("dpkg-deb not installed")
        with tempfile.TemporaryDirectory() as tmp:
            res = subprocess.run(
                ["bash", str(ROOT / "scripts" / "build-debs.sh"), tmp],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr or res.stdout)
            debs = sorted(Path(tmp).glob("*.deb"))
            self.assertEqual(len(debs), 10)
            info = subprocess.run(
                ["dpkg-deb", "-I", str(Path(tmp) / "buzz-pkg_26.04.0-1_amd64.deb")],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Package: buzz-pkg", info.stdout)

    def test_generate_sbom_and_release_docs_exist(self) -> None:
        self.assertIn("MIT", (ROOT / "LICENSE").read_text(encoding="utf-8"))
        self.assertIn("GPL-2.0-only", (ROOT / "LICENSE").read_text(encoding="utf-8"))
        self.assertIn("Key Ceremony", (ROOT / "SECURITY.md").read_text(encoding="utf-8"))

        spec = importlib.util.spec_from_file_location("gen_sbom", ROOT / "scripts" / "generate-sbom.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmp:
            fake_status = Path(tmp) / "status"
            fake_status.write_text(
                "Package: dash\nStatus: install ok installed\nVersion: 0.5.12\nArchitecture: amd64\n\n",
                encoding="utf-8",
            )
            sbom = mod.build_cyclonedx_sbom(ROOT, dpkg_status=fake_status, timestamp="2026-12-16T00:00:00Z")
            self.assertEqual(sbom["bomFormat"], "CycloneDX")
            self.assertEqual(sbom["specVersion"], "1.5")
            names = {c["name"] for c in sbom["components"]}
            self.assertIn("dash", names)
            self.assertTrue(set(EXPECTED_PACKAGES).issubset(names))
            # Ensure serialized output is deterministic valid JSON
            json.dumps(sbom)


if __name__ == "__main__":
    unittest.main()
