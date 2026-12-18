"""Write-ahead transaction state machine and error taxonomy for buzzd (Rev 3 §5.11-5.12)."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from enum import Enum
import fcntl
import json
import os
from pathlib import Path
from typing import Callable, Iterator


class TxState(str, Enum):
    RESOLVING = "Resolving"
    DOWNLOADING = "Downloading"
    VERIFYING = "Verifying"
    SNAPSHOTTING = "Snapshotting"
    APPLYING = "Applying"
    DONE = "Done"
    ROLLING_BACK = "Rolling back"
    FAILED = "Failed"


INTERMEDIATE_STATES = frozenset(
    {
        TxState.RESOLVING,
        TxState.DOWNLOADING,
        TxState.VERIFYING,
        TxState.SNAPSHOTTING,
        TxState.APPLYING,
        TxState.ROLLING_BACK,
    }
)


@dataclass(frozen=True)
class ErrorPolicy:
    code: str
    retried: str
    user_message: str


ERROR_TAXONOMY: dict[str, ErrorPolicy] = {
    "no_candidate": ErrorPolicy(
        "no_candidate", "no", "No compatible runtime entry works on this machine."
    ),
    "metadata_stale": ErrorPolicy(
        "metadata_stale", "once_online", "The catalog metadata is out of date."
    ),
    "signature_invalid": ErrorPolicy(
        "signature_invalid", "never", "Verification failed and nothing was installed."
    ),
    "hash_mismatch": ErrorPolicy(
        "hash_mismatch", "once_then_sig_fail", "Download corrupted; retrying."
    ),
    "network": ErrorPolicy(
        "network", "backoff_mirror", "Network issue; download will retry automatically."
    ),
    "insufficient_disk": ErrorPolicy(
        "insufficient_disk", "no", "Not enough disk space including snapshot reserve."
    ),
    "snapshot_failed": ErrorPolicy(
        "snapshot_failed", "no", "Snapper could not create pre-install snapshot; nothing changed."
    ),
    "backend_error": ErrorPolicy(
        "backend_error", "depends", "The runtime backend encountered an error."
    ),
    "permission_denied": ErrorPolicy(
        "permission_denied", "no", "Administrator approval was not given."
    ),
    "cancelled": ErrorPolicy(
        "cancelled", "no", "Cancelled; partial download kept."
    ),
    "unsupported_runtime": ErrorPolicy(
        "unsupported_runtime", "no", "This application has no entry for the requested runtime."
    ),
}


class BuzzTxError(RuntimeError):
    """Structured error carrying a standardized taxonomy code."""

    def __init__(self, code: str, detail: str = "") -> None:
        if code not in ERROR_TAXONOMY:
            raise ValueError(f"Unknown buzz-pkg error code: {code!r}")
        self.code = code
        self.policy = ERROR_TAXONOMY[code]
        self.detail = detail
        super().__init__(f"{code}: {detail or self.policy.user_message}")


@dataclass
class TxRecord:
    tx_id: str
    app_id: str
    runtime: str
    system_level: bool
    state: TxState = TxState.RESOLVING
    snapshot_id: str | None = None
    created_files: list[str] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None


class TransactionEngine:
    """Single-writer transactional runner with write-ahead crash journal."""

    def __init__(self, journal_dir: Path, lock_file: Path) -> None:
        self.journal_dir = journal_dir
        self.lock_file = lock_file
        self.journal_dir.mkdir(parents=True, exist_ok=True)
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def writer_lock(self) -> Iterator[None]:
        """Acquire exclusive writer lock without blocking read-only catalog searches."""
        with self.lock_file.open("a+", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def _journal_path(self, tx_id: str) -> Path:
        return self.journal_dir / f"{tx_id}.json"

    def write_ahead(self, record: TxRecord, next_state: TxState) -> None:
        """Persist the upcoming state synchronously before executing it."""
        record.state = next_state
        payload = asdict(record)
        payload["state"] = next_state.value
        target = self._journal_path(record.tx_id)
        tmp = self.journal_dir / f".{record.tx_id}.tmp"
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        with tmp.open("r", encoding="utf-8") as fh:
            os.fsync(fh.fileno())
        tmp.replace(target)
        # The rename itself must be durable too, otherwise a power loss can lose
        # the journal entry the rollback logic depends on.
        dir_fd = os.open(self.journal_dir, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)

    def load_journal(self, tx_id: str) -> TxRecord:
        data = json.loads(self._journal_path(tx_id).read_text(encoding="utf-8"))
        data["state"] = TxState(data["state"])
        return TxRecord(**data)

    def run_transaction(
        self,
        record: TxRecord,
        steps: dict[TxState, Callable[[TxRecord], None]],
        rollback_fn: Callable[[TxRecord], None],
    ) -> TxRecord:
        """Execute Resolving -> Applying -> Done with guaranteed rollback on error."""
        ordered = [
            TxState.RESOLVING,
            TxState.DOWNLOADING,
            TxState.VERIFYING,
            TxState.SNAPSHOTTING,
            TxState.APPLYING,
        ]
        with self.writer_lock():
            try:
                for step_state in ordered:
                    if step_state == TxState.SNAPSHOTTING and not record.system_level:
                        continue
                    self.write_ahead(record, step_state)
                    fn = steps.get(step_state)
                    if fn is not None:
                        fn(record)
                self.write_ahead(record, TxState.DONE)
                return record
            except BuzzTxError as exc:
                record.error_code = exc.code
                record.error_message = exc.detail or exc.policy.user_message
            except Exception as exc:  # noqa: BLE001
                record.error_code = "backend_error"
                record.error_message = str(exc)

            self._execute_rollback(record, rollback_fn)
            return record

    def recover_incomplete(self, rollback_fn: Callable[[TxRecord], None]) -> list[TxRecord]:
        """Recover any interrupted journal entries found on daemon startup."""
        recovered: list[TxRecord] = []
        with self.writer_lock():
            for path in sorted(self.journal_dir.glob("*.json")):
                record = self.load_journal(path.stem)
                if record.state in INTERMEDIATE_STATES:
                    if not record.error_code:
                        record.error_code = "backend_error"
                        record.error_message = f"Recovered from crash in state {record.state.value}"
                    self._execute_rollback(record, rollback_fn)
                    recovered.append(record)
        return recovered

    def _execute_rollback(
        self, record: TxRecord, rollback_fn: Callable[[TxRecord], None]
    ) -> None:
        self.write_ahead(record, TxState.ROLLING_BACK)
        rollback_fn(record)
        self.write_ahead(record, TxState.FAILED)
