"""A/B slot selection and Automatic Boot Assessment behavior."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from slot_manager import SlotManager, SlotState  # noqa: E402


class TestSlotManager(unittest.TestCase):
    def test_fresh_system_boots_a(self) -> None:
        manager = SlotManager.fresh()
        self.assertEqual(manager.select_boot().name, "A")
        self.assertEqual(manager.slots["B"].state, SlotState.EMPTY)

    def test_update_targets_inactive_slot_and_promotes_on_success(self) -> None:
        manager = SlotManager.fresh()
        staged = manager.stage_update("2", root_hash="abc")
        self.assertEqual(staged.name, "B")
        self.assertEqual(staged.state, SlotState.BOOTING)
        self.assertEqual(staged.tries_left, 3)

        manager.begin_boot("B")
        self.assertEqual(manager.slots["B"].tries_left, 2)
        manager.confirm_success("B")
        self.assertEqual(manager.active, "B")
        self.assertEqual(manager.slots["B"].state, SlotState.HEALTHY)
        self.assertEqual(manager.slots["B"].tries_left, 3)

    def test_exhausted_slot_falls_back_to_healthy_one(self) -> None:
        manager = SlotManager.fresh()
        manager.stage_update("2")
        for _ in range(3):
            manager.begin_boot("B")
            manager.report_failure("B")
        self.assertEqual(manager.slots["B"].state, SlotState.FAILED)
        self.assertEqual(manager.select_boot().name, "A")
        self.assertEqual(manager.active, "A")

    def test_no_bootable_slot_raises(self) -> None:
        manager = SlotManager.fresh()
        manager.slots["A"].state = SlotState.FAILED
        manager.slots["A"].tries_left = 0
        with self.assertRaises(RuntimeError):
            manager.select_boot()

    def test_update_never_targets_active_slot(self) -> None:
        manager = SlotManager.fresh()
        manager.confirm_success("B")
        self.assertEqual(manager.update_slot().name, "A")

    def test_json_roundtrip(self) -> None:
        manager = SlotManager.fresh()
        manager.stage_update("2", root_hash="deadbeef")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "slots.json"
            manager.save(path)
            restored = SlotManager.load(path)
        self.assertEqual(restored.to_dict(), manager.to_dict())
        self.assertEqual(restored.slots["B"].root_hash, "deadbeef")


if __name__ == "__main__":
    unittest.main()
