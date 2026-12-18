"""buzz system subcommands: slots, snapshots, update, tpm2-enroll."""

from __future__ import annotations

import contextlib
from contextlib import contextmanager
import importlib.util
from importlib.machinery import SourceFileLoader
import io
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

_LOADER = SourceFileLoader("buzz_cli_system", str(ROOT / "buzz-pkg" / "buzz"))
_SPEC = importlib.util.spec_from_loader("buzz_cli_system", _LOADER)
assert _SPEC is not None and _SPEC.loader is not None
buzz_cli = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(buzz_cli)

from slot_manager import SlotManager  # noqa: E402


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


def _run(argv: list[str]) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert buzz_cli.main(argv) == 0
    return out.getvalue()


class TestSystemCli(unittest.TestCase):
    def test_slots_lists_partitions_uki_and_root_hash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmdline = root / "cmdline"
            cmdline.write_text("BOOT_IMAGE=/casper/vmlinuz roothash=deadbeefcafe root=x\n", encoding="utf-8")
            uki_dir = root / "EFI" / "Linux"
            uki_dir.mkdir(parents=True)
            (uki_dir / "buzz-uki-26.04.efi").write_text("efi", encoding="utf-8")
            slot_state = root / "slots.json"
            SlotManager.fresh().save(slot_state)

            with _env(
                BUZZ_REPART_DIR=str(ROOT / "config" / "repart.d"),
                BUZZ_PROC_CMDLINE=str(cmdline),
                BUZZ_UKI_DIR=str(uki_dir),
                BUZZ_SLOT_STATE=str(slot_state),
            ):
                output = _run(["system", "slots"])

            self.assertIn("buzz-root-a", output)
            self.assertIn("root-x86-64-verity", output)
            self.assertIn("running roothash: deadbeefcafe...", output)
            self.assertIn("buzz-uki-26.04.efi", output)
            self.assertIn("active slot: A", output)
            self.assertIn("SLOT B", output)

    def test_boot_results_update_slot_state_and_unit_is_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "slots.json"
            SlotManager.fresh().save(path)
            with _env(BUZZ_SLOT_STATE=str(path)):
                _run(["system", "boot-good", "--slot", "B"])
                self.assertEqual(SlotManager.load(path).active, "B")
                for _ in range(3):
                    _run(["system", "boot-bad", "--slot", "B"])
                self.assertEqual(SlotManager.load(path).slots["B"].state.value, "failed")

        unit = (ROOT / "config" / "systemd" / "buzz-boot-good.service").read_text(encoding="utf-8")
        self.assertIn("buzz system boot-good", unit)
        script = (ROOT / "scripts" / "02-customize.sh").read_text(encoding="utf-8")
        self.assertIn("buzz-boot-good.service", script)

    def test_snapshots_lists_configs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            configs = Path(tmp)
            (configs / "domains").write_text(
                'SUBVOLUME="/var/lib/buzz/domains"\nFSTYPE="btrfs"\n', encoding="utf-8"
            )
            with _env(BUZZ_SNAPPER_CONFIGS=str(configs)):
                output = _run(["system", "snapshots"])
            self.assertIn("domains\t/var/lib/buzz/domains", output)

    def test_update_dry_run(self) -> None:
        self.assertIn("systemd-sysupdate update", _run(["system", "update", "--dry-run"]))
        self.assertIn(
            "--component base",
            _run(["system", "update", "--dry-run", "--component", "base"]),
        )

    def test_tpm2_enroll_delegates_to_helper(self) -> None:
        with _env(BUZZ_TPM2_HELPER=str(ROOT / "scripts" / "enroll-tpm2.sh")):
            output = _run(["system", "tpm2-enroll", "--dry-run"])
            self.assertIn("systemd-cryptenroll", output)
            self.assertIn("--tpm2-pcrs=4+7+14", output)
            self.assertIn("--tpm2-with-pin=yes", _run(["system", "tpm2-enroll", "--dry-run", "--pin"]))


if __name__ == "__main__":
    unittest.main()
