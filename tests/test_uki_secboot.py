"""Tests for MOK-signed UKI builds, Secure Boot ESP layout, and boot-good ESP blessing."""

from __future__ import annotations

import contextlib
from contextlib import contextmanager
import importlib.util
from importlib.machinery import SourceFileLoader
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

_LOADER = SourceFileLoader("buzz_cli_uki", str(ROOT / "buzz-pkg" / "buzz"))
_SPEC = importlib.util.spec_from_loader("buzz_cli_uki", _LOADER)
assert _SPEC is not None and _SPEC.loader is not None
buzz_cli = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(buzz_cli)

from slot_manager import SlotManager, bless_esp_uki  # noqa: E402


@contextmanager
def _env(**values: str):
    old = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class TestUkiSecureBoot(unittest.TestCase):
    def test_bless_esp_uki_renames_boot_counted_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            uki_dir = Path(td)
            (uki_dir / "buzz-uki-26.04.1.efi").write_text("a", encoding="utf-8")
            (uki_dir / "buzz-uki-26.04.2+2-1.efi").write_text("b", encoding="utf-8")

            blessed = bless_esp_uki(uki_dir, version="26.04.2")
            self.assertEqual(blessed, uki_dir / "buzz-uki-26.04.2.efi")
            self.assertTrue((uki_dir / "buzz-uki-26.04.2.efi").is_file())
            self.assertFalse((uki_dir / "buzz-uki-26.04.2+2-1.efi").exists())

    def test_boot_good_blesses_esp_uki_when_efivars_absent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            slot_state = root / "slots.json"
            mgr = SlotManager.fresh()
            mgr.stage_update("26.04.2", "deadbeef")
            mgr.save(slot_state)

            uki_dir = root / "EFI" / "Linux"
            uki_dir.mkdir(parents=True)
            (uki_dir / "buzz-uki-26.04.2+1-2.efi").write_text("uki-b", encoding="utf-8")

            out = io.StringIO()
            with _env(BUZZ_SLOT_STATE=str(slot_state), BUZZ_UKI_DIR=str(uki_dir)):
                with contextlib.redirect_stdout(out):
                    rc = buzz_cli.main(["system", "boot-good", "--slot", "B"])
            self.assertEqual(rc, 0)
            self.assertTrue((uki_dir / "buzz-uki-26.04.2.efi").is_file())
            self.assertFalse((uki_dir / "buzz-uki-26.04.2+1-2.efi").exists())

    def test_build_uki_script_enforces_signing_and_esp_layout(self) -> None:
        script = (ROOT / "scripts" / "build-uki-ab.sh").read_text(encoding="utf-8")
        self.assertIn("--secureboot-private-key", script)
        self.assertIn("--sign-kernel", script)
        self.assertIn("sbverify --cert", script)
        self.assertIn("grubx64.efi", script)
        self.assertIn("shimx64.efi.signed", script)
        self.assertIn("BUZZ-MOK.der", script)

        res = subprocess.run(
            ["bash", str(ROOT / "scripts" / "build-uki-ab.sh"), "--unknown-flag"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 2)

    def test_build_iso_secure_boot_is_opt_in_and_fail_closed(self) -> None:
        script = (ROOT / "scripts" / "03-build-iso.sh").read_text(encoding="utf-8")
        # Opt-in flag, default off so the reproducible baseline ISO is unchanged.
        self.assertIn('--secure-boot) SECURE_BOOT="1"', script)
        self.assertIn('SECURE_BOOT="${BUZZ_ISO_SECURE_BOOT:-0}"', script)
        # Secure path builds the signed live UKI/ESP with the verity hash and
        # overlays it (FAT32) onto GRUB's UEFI image in the xorriso wrapper.
        self.assertIn('"${ROOT_DIR}/scripts/build-uki-ab.sh"', script)
        self.assertIn("--prepare-esp", script)
        self.assertIn('BUZZ_SECURE_ESP_DIR="${SECURE_ESP_DIR}"', script)
        self.assertIn('mkfs.vfat --invariant -F 32', script)
        # ESP contents must land at the FAT root (\EFI\BOOT\BOOTX64.EFI);
        # nesting under ::/efi makes firmware pick GRUB's leftover binary.
        self.assertIn('rm -rf "$grub_tmp/efi/boot"', script)
        self.assertIn('(cd "$grub_tmp/efi" && MTOOLS_SKIP_CHECK=1 mcopy', script)
        # Signing tools are required up front when the flag is on.
        self.assertIn("for tool in ukify sbsign sbverify openssl", script)

        help_res = subprocess.run(
            ["bash", str(ROOT / "scripts" / "03-build-iso.sh"), "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(help_res.returncode, 0)
        self.assertIn("--secure-boot", help_res.stdout)

        bad_res = subprocess.run(
            ["bash", str(ROOT / "scripts" / "03-build-iso.sh"), "--bogus"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad_res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
