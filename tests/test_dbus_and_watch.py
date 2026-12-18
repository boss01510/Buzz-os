"""Tests for buzzd D-Bus manager facade and fanotify EXE-IN-DATA detector."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))
sys.path.insert(0, str(ROOT / "buzz-pkg" / "store-gui"))

from catalog import CatalogEntry, LocalCatalogIndex, RuntimeArtifact  # noqa: E402
from containment import ContainmentManager, ContainmentState  # noqa: E402
from dbus_service import BuzzPkgDBusFacade, load_default_catalog  # noqa: E402
from ebpf_monitor import (  # noqa: E402
    BUZZ_EVT_CROSS_PTRACE,
    BUZZ_EVT_EXEC_IN_DATA,
    EVENT_STRUCT,
    REQUIRED_BPF_SECTIONS,
    EbpfWatchpointController,
    compile_watchpoint_bpf,
    decode_ebpf_event,
    inspect_bpf_sections,
)
from fanotify_watch import (  # noqa: E402
    FAN_CLOSE_WRITE,
    FAN_EVENT_METADATA_VERSION,
    FAN_OPEN_EXEC,
    _META_STRUCT,
    FanotifyWatchListener,
    scan_domain_data_path,
)
from state_machine import TransactionEngine  # noqa: E402
from store_dbus_bridge import StoreDBusClient  # noqa: E402


class TestDBusAndWatchpoint(unittest.TestCase):
    def test_dbus_facade_search_info_and_freeze(self) -> None:
        entry = CatalogEntry(
            app_id="org.videolan.vlc",
            name="VLC",
            summary="Media player",
            developer="VideoLAN",
            trust="verified",
            category="AudioVideo",
            compatibility_tier="Verified",
            runtimes={"linux": RuntimeArtifact("linux", "flatpak", "org.videolan.VLC")},
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mgr = ContainmentManager(root / "state")
            mgr.register_domain("vlc", world="wine", network="off")
            facade = BuzzPkgDBusFacade(
                LocalCatalogIndex([entry]),
                TransactionEngine(root / "journal", root / "lock"),
                mgr,
            )
            self.assertEqual(facade.Search("vlc")[0]["app_id"], "org.videolan.vlc")
            self.assertEqual(facade.Info("org.videolan.vlc")["trust"], "verified")
            tx_path, _ = facade.NewTransactionPath("org.videolan.vlc", "linux", False)
            self.assertTrue(tx_path.startswith("/org/buzzos/pkg/transactions/"))
            frozen = facade.FreezeDomain("vlc", "manual")
            self.assertEqual(frozen["state"], "frozen")

    def test_fanotify_watchpoint_freezes_on_elf_in_data_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = ContainmentManager(Path(tmp))
            mgr.register_domain("vlc", world="wine", network="off")
            data_dir = mgr.store.domain_dir("vlc") / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            (data_dir / "notes.txt").write_text("harmless\n", encoding="utf-8")
            self.assertEqual(scan_domain_data_path(mgr, "vlc"), [])
            self.assertEqual(mgr.status("vlc").state, ContainmentState.NORMAL)

            evil = data_dir / "dropper.bin"
            evil.write_bytes(b"\x7fELF\x02\x01\x01\x00bad")
            events = scan_domain_data_path(mgr, "vlc")
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].rule, "watchpoint:EXE-IN-DATA")
            self.assertEqual(mgr.status("vlc").state, ContainmentState.FROZEN)

    def test_fanotify_listener_processes_kernel_event_struct_and_freezes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = ContainmentManager(Path(tmp))
            mgr.register_domain("vlc", world="wine", network="off")
            data_dir = mgr.store.domain_dir("vlc") / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            payload = data_dir / "dropped.elf"
            payload.write_bytes(b"\x7fELF\x02\x01\x01\x00bad")

            r_fd, w_fd = os.pipe()
            try:
                listener = FanotifyWatchListener(
                    mgr,
                    fd_resolver=lambda _fd: payload,
                    notify_fd=r_fd,
                )
                listener.watch_domain("vlc", register_kernel_mark=False)
                raw = _META_STRUCT.pack(
                    _META_STRUCT.size,
                    FAN_EVENT_METADATA_VERSION,
                    0,
                    _META_STRUCT.size,
                    FAN_CLOSE_WRITE | FAN_OPEN_EXEC,
                    42,
                    1234,
                )
                os.write(w_fd, raw)
                events = listener.process_events(timeout_ms=500)
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0].domain, "vlc")
                self.assertEqual(events[0].pid, 1234)
                self.assertEqual(mgr.status("vlc").state, ContainmentState.FROZEN)
            finally:
                os.close(w_fd)
                listener.close()

    def test_ebpf_ringbuf_decoder_and_controller_freeze_domain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = ContainmentManager(Path(tmp))
            mgr.register_domain("vlc", world="wine", network="off")
            ctrl = EbpfWatchpointController(mgr)
            ctrl.register_domain_cgroup(9001, "vlc")

            raw = EVENT_STRUCT.pack(9001, 4321, BUZZ_EVT_CROSS_PTRACE, b"gdb\x00" + b"\x00" * 12)
            decoded = decode_ebpf_event(raw)
            self.assertEqual(decoded.rule, "watchpoint:CROSS-PTRACE")
            self.assertEqual(decoded.comm, "gdb")

            handled = ctrl.handle_ringbuf_record(raw)
            self.assertIsNotNone(handled)
            self.assertEqual(mgr.status("vlc").state, ContainmentState.FROZEN)

            unwatched = EVENT_STRUCT.pack(9999, 111, BUZZ_EVT_EXEC_IN_DATA, b"ok\x00" + b"\x00" * 13)
            self.assertIsNone(ctrl.handle_ringbuf_record(unwatched))

    def test_ebpf_watchpoint_compiles_if_clang_available(self) -> None:
        if not shutil.which("clang"):
            self.skipTest("clang not installed on host (verified inside buzz-rootfs-ready)")
        with tempfile.TemporaryDirectory() as tmp:
            obj = compile_watchpoint_bpf(output_obj=Path(tmp) / "ebpf_watchpoint.o")
            sections = inspect_bpf_sections(obj)
            self.assertTrue(set(REQUIRED_BPF_SECTIONS).issubset(sections))

    def test_store_qml_binds_to_dbus_methods_and_store_rows(self) -> None:
        qml_path = ROOT / "buzz-pkg" / "store-gui" / "BuzzStore.qml"
        qml = qml_path.read_text(encoding="utf-8")
        self.assertIn("buzzStoreBridge", qml)
        self.assertIn("dbusBridge.storeRowsJson()", qml)
        self.assertIn("dbusBridge.installApp", qml)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mgr = ContainmentManager(root / "state")
            mgr.register_domain("vlc", world="wine", network="off")
            facade = BuzzPkgDBusFacade(
                load_default_catalog(ROOT / "catalog" / "entries"),
                TransactionEngine(root / "journal", root / "lock"),
                mgr,
            )
            rows = facade.StoreRows()
            self.assertGreaterEqual(len(rows), 4)
            self.assertEqual(facade.FreezeDomain("vlc", "test")["state"], "frozen")
            self.assertEqual(facade.UnfreezeDomain("vlc")["state"], "running")
            _ = StoreDBusClient(bus_type="session")

    def test_live_gio_session_dbus_end_to_end(self) -> None:
        if not shutil.which("dbus-run-session"):
            self.skipTest("dbus-run-session unavailable")
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest("PyGObject unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            journal = Path(tmp) / "journal"
            lock = Path(tmp) / "lock"
            env = dict(os.environ)
            env.update(
                {
                    "PYTHONPATH": f"{ROOT / 'buzz-pkg' / 'buzzd'}:{ROOT / 'buzz-pkg' / 'store-gui'}",
                    "BUZZD_BUS": "session",
                    "BUZZ_STATE_ROOT": str(state),
                    "BUZZ_JOURNAL_ROOT": str(journal),
                    "BUZZ_LOCK_PATH": str(lock),
                    "BUZZ_CATALOG_DIR": str(ROOT / "catalog" / "entries"),
                }
            )
            client_script = """
import subprocess, sys, time
from pathlib import Path
from store_dbus_bridge import StoreDBusClient
from containment import ContainmentManager
import os

mgr = ContainmentManager(Path(os.environ["BUZZ_STATE_ROOT"]))
mgr.register_domain("vlc", world="wine", network="off")

daemon = subprocess.Popen([sys.executable, "-m", "dbus_service"])
try:
    client = StoreDBusClient(bus_type="session")
    rows = None
    for _ in range(50):
        try:
            rows = client.store_rows()
            break
        except Exception:
            time.sleep(0.1)
    assert rows and len(rows) >= 4, rows
    hits = client.search("vlc")
    assert hits and hits[0]["app_id"] == "org.videolan.vlc", hits
    domains = client.list_domains()
    assert domains and domains[0]["name"] == "vlc", domains
    frozen = client.freeze_domain("vlc", "dbus-e2e")
    assert frozen["state"] == "frozen", frozen
    resumed = client.unfreeze_domain("vlc")
    assert resumed["state"] == "running", resumed
finally:
    daemon.terminate()
    daemon.wait(timeout=5)
"""
            res = subprocess.run(
                ["dbus-run-session", "--", sys.executable, "-c", client_script],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr or res.stdout)


if __name__ == "__main__":
    unittest.main()
