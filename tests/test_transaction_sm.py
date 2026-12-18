"""L5 fault-injection tests for buzzd TransactionEngine and crash recovery."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from state_machine import (  # noqa: E402
    BuzzTxError,
    ERROR_TAXONOMY,
    INTERMEDIATE_STATES,
    TransactionEngine,
    TxRecord,
    TxState,
)


class TestTransactionStateMachine(unittest.TestCase):
    def test_error_taxonomy_has_all_eleven_codes(self) -> None:
        self.assertEqual(len(ERROR_TAXONOMY), 11)
        with self.assertRaises(ValueError):
            BuzzTxError("unknown_error")

    def test_happy_path_system_transaction_hits_all_states(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            eng = TransactionEngine(root / "journal", root / "lock")
            seen: list[TxState] = []
            rec = TxRecord(tx_id="tx1", app_id="vlc", runtime="apt", system_level=True)

            def mk_step(st: TxState):
                def _run(r: TxRecord) -> None:
                    seen.append(st)
                    if st == TxState.SNAPSHOTTING:
                        r.snapshot_id = "42"
                return _run

            steps = {s: mk_step(s) for s in (
                TxState.RESOLVING,
                TxState.DOWNLOADING,
                TxState.VERIFYING,
                TxState.SNAPSHOTTING,
                TxState.APPLYING,
            )}
            out = eng.run_transaction(rec, steps, lambda r: None)
            self.assertEqual(out.state, TxState.DONE)
            self.assertEqual(len(seen), 5)
            self.assertEqual(eng.load_journal("tx1").snapshot_id, "42")

    def test_user_transaction_skips_snapshotting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            eng = TransactionEngine(root / "journal", root / "lock")
            seen: list[TxState] = []
            rec = TxRecord(tx_id="tx-user", app_id="org.videolan.VLC", runtime="flatpak", system_level=False)
            steps = {
                s: (lambda st: (lambda r: seen.append(st)))(s)
                for s in (TxState.RESOLVING, TxState.DOWNLOADING, TxState.VERIFYING, TxState.SNAPSHOTTING, TxState.APPLYING)
            }
            out = eng.run_transaction(rec, steps, lambda r: None)
            self.assertEqual(out.state, TxState.DONE)
            self.assertNotIn(TxState.SNAPSHOTTING, seen)

    def test_signature_failure_triggers_rollback_and_preserves_error_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            eng = TransactionEngine(root / "journal", root / "lock")
            rolled_back = []
            rec = TxRecord(tx_id="tx-sig", app_id="bad", runtime="windows", system_level=False)

            def fail_verify(_: TxRecord) -> None:
                raise BuzzTxError("signature_invalid", "bad minisig")

            out = eng.run_transaction(rec, {TxState.VERIFYING: fail_verify}, lambda r: rolled_back.append(r.tx_id))
            self.assertEqual(out.state, TxState.FAILED)
            self.assertEqual(out.error_code, "signature_invalid")
            self.assertEqual(rolled_back, ["tx-sig"])

    def test_power_loss_recovery_in_every_intermediate_state(self) -> None:
        for crash_state in INTERMEDIATE_STATES:
            with self.subTest(crash_state=crash_state), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                eng = TransactionEngine(root / "journal", root / "lock")
                rec = TxRecord(tx_id="tx-crash", app_id="app", runtime="apt", system_level=True, snapshot_id="7")
                eng.write_ahead(rec, crash_state)

                reverted: list[str] = []
                recovered = eng.recover_incomplete(lambda r: reverted.append(r.tx_id))
                self.assertEqual(len(recovered), 1)
                self.assertEqual(recovered[0].state, TxState.FAILED)
                self.assertEqual(reverted, ["tx-crash"])

    def test_done_transaction_is_never_rolled_back_on_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            eng = TransactionEngine(root / "journal", root / "lock")
            rec = TxRecord(tx_id="tx-done", app_id="app", runtime="apt", system_level=True)
            eng.write_ahead(rec, TxState.DONE)
            reverted: list[str] = []
            recovered = eng.recover_incomplete(lambda r: reverted.append(r.tx_id))
            self.assertEqual(recovered, [])
            self.assertEqual(reverted, [])


if __name__ == "__main__":
    unittest.main()
