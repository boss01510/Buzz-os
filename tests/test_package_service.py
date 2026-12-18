"""Shared install pipeline and the buzzd D-Bus facade package methods."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from package_service import build_backends, install_app  # noqa: E402

from base import MachineFacts  # noqa: E402
from catalog import LocalCatalogIndex, parse_catalog_entry  # noqa: E402
from containment import ContainmentManager  # noqa: E402
from dbus_service import BuzzPkgDBusFacade  # noqa: E402
from state_machine import BuzzTxError, TransactionEngine, TxState  # noqa: E402


def _fixture(root: Path):
    payload = b"windows-installer"
    artifact = root / "app.bin"
    artifact.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    entry = parse_catalog_entry(
        {
            "app_id": "org.test.app",
            "name": "Test App",
            "summary": "Package service test",
            "developer": "Test",
            "trust": "verified",
            "category": "Utility",
            "compatibility_tier": "Verified",
            "runtimes": {
                "windows": {
                    "source": "proton",
                    "ref_or_url": artifact.as_uri(),
                    "sha256": digest,
                    "min_ram_mb": 64,
                },
                "linux": {
                    "source": "apt",
                    "ref_or_url": artifact.as_uri(),
                    "sha256": digest,
                    "min_ram_mb": 64,
                },
            },
        }
    )
    index = LocalCatalogIndex([entry])
    backends = build_backends(root / "state")
    tx = TransactionEngine(root / "state" / "journal", root / "state" / "lock")
    containment = ContainmentManager(root / "state" / "domains")
    return index, backends, tx, containment


def _facade(root: Path) -> BuzzPkgDBusFacade:
    index, backends, tx, containment = _fixture(root)
    return BuzzPkgDBusFacade(
        index,
        tx,
        containment,
        backends=backends,
        facts=MachineFacts(ram_mb=4096, free_disk_mb=100000, hw_virt=True),
    )


class TestPackageService(unittest.TestCase):
    def test_install_list_remove_via_facade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            facade = _facade(Path(tmp))
            result = json.loads(facade.Install("org.test.app", "windows", "{}"))
            self.assertEqual(result["state"], "Done")
            self.assertIsNone(result["error_code"])
            self.assertIn("windows:org-test-app", facade.ListInstalled())

            self.assertTrue(facade.Remove("org.test.app"))
            self.assertEqual(facade.ListInstalled(), [])
            self.assertFalse(facade.Remove("org.test.app"))

    def test_unknown_app_and_bad_grants_fail_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            facade = _facade(Path(tmp))
            with self.assertRaises(BuzzTxError):
                facade.Install("org.missing.app", "windows", "{}")
            with self.assertRaises(BuzzTxError):
                facade.Install("org.test.app", "windows", "{not-json")

    def test_failed_install_rolls_back_new_domain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            facade = _facade(Path(tmp))
            backend = facade.backends["windows"]
            domain = backend.install_root / "org-test-app"

            def boom(_entry, _artifact, _grants=None):
                domain.mkdir(parents=True, exist_ok=True)
                (domain / "partial.file").write_text("half-written", encoding="utf-8")
                raise RuntimeError("disk full")

            backend.install = boom  # type: ignore[method-assign]
            result = json.loads(facade.Install("org.test.app", "windows", "{}"))
            self.assertEqual(result["state"], "Failed")
            self.assertEqual(result["error_code"], "backend_error")
            self.assertFalse(domain.exists())

    def test_system_install_snapshots_and_rolls_back(self) -> None:
        class RecordingSnapshotter:
            def __init__(self) -> None:
                self.created: list[tuple[str, str]] = []
                self.rolled: list[str] = []

            def create(self, description: str, tx_id: str) -> str:
                self.created.append((description, tx_id))
                return "42"

            def rollback(self, snapshot_id: str) -> None:
                self.rolled.append(snapshot_id)

        facts = MachineFacts(ram_mb=4096, free_disk_mb=100000)

        with tempfile.TemporaryDirectory() as tmp:
            index, backends, tx, _containment = _fixture(Path(tmp))
            snap = RecordingSnapshotter()
            record = install_app(
                index, backends, tx, "org.test.app", "linux", facts, snapshotter=snap
            )
            self.assertEqual(record.state, TxState.DONE)
            self.assertEqual(record.snapshot_id, "42")
            self.assertEqual(len(snap.created), 1)
            self.assertEqual(snap.rolled, [])

        with tempfile.TemporaryDirectory() as tmp:
            index, backends, tx, _containment = _fixture(Path(tmp))
            snap = RecordingSnapshotter()

            def boom(*_args, **_kwargs):
                raise RuntimeError("install failed")

            backends["apt"].install = boom  # type: ignore[method-assign]
            record = install_app(
                index, backends, tx, "org.test.app", "linux", facts, snapshotter=snap
            )
            self.assertEqual(record.state, TxState.FAILED)
            self.assertEqual(snap.rolled, ["42"])

    def test_facade_without_backends_is_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index, _backends, tx, containment = _fixture(root)
            facade = BuzzPkgDBusFacade(index, tx, containment)
            self.assertEqual(facade.ListInstalled(), [])
            self.assertFalse(facade.Remove("org.test.app"))
            with self.assertRaises(BuzzTxError):
                facade.Install("org.test.app", "windows", "{}")


if __name__ == "__main__":
    unittest.main()
