"""Dry-run behavior of the first-boot TPM2 enrollment helper."""

from __future__ import annotations

from pathlib import Path
import shlex
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "enroll-tpm2.sh"


def _run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", *args],
        capture_output=True,
        text=True,
        check=check,
    )


class TestTpm2Enroll(unittest.TestCase):
    def test_default_command_uses_state_partition_and_pcrs(self) -> None:
        tokens = shlex.split(_run().stdout)
        self.assertEqual(tokens[0], "systemd-cryptenroll")
        self.assertIn("--tpm2-device=auto", tokens)
        self.assertIn("--tpm2-pcrs=4+7+14", tokens)
        self.assertIn("/dev/disk/by-partlabel/buzz-state", tokens)
        self.assertNotIn("--tpm2-with-pin=yes", tokens)

    def test_pin_and_overrides(self) -> None:
        tokens = shlex.split(
            _run("--pin", "--device", "/dev/sda1", "--pcr", "0+7").stdout
        )
        self.assertIn("--tpm2-with-pin=yes", tokens)
        self.assertIn("--tpm2-pcrs=0+7", tokens)
        self.assertIn("/dev/sda1", tokens)

    def test_unknown_option_is_usage_error(self) -> None:
        result = _run("--bogus", check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Unknown option", result.stderr)


if __name__ == "__main__":
    unittest.main()
