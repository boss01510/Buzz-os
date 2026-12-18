"""Tests for Fortress containment protocol and buzz domain CLI."""

from __future__ import annotations

import contextlib
import importlib.util
from importlib.machinery import SourceFileLoader
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from containment import ContainmentManager, ContainmentState  # noqa: E402

_BUZZ_PATH = ROOT / "buzz-pkg" / "buzz"
_LOADER = SourceFileLoader("buzz_cli", str(_BUZZ_PATH))
_SPEC = importlib.util.spec_from_loader("buzz_cli", _LOADER)
assert _SPEC is not None and _SPEC.loader is not None
buzz_cli = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(buzz_cli)


class TestContainmentAndCLI(unittest.TestCase):
    def test_cli_full_containment_and_false_alarm_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("BUZZ_STATE_DIR")
            os.environ["BUZZ_STATE_DIR"] = tmp
            try:
                self.assertEqual(buzz_cli.main(["domain", "init", "vlc", "--world", "wine"]), 0)
                mgr = ContainmentManager(Path(tmp))
                clean_file = mgr.store.domain_dir("vlc") / "prefs.ini"
                clean_file.write_text("safe=1\n", encoding="utf-8")
                mgr.store.take_snapshot("vlc", "1")

                # False alarm path changes nothing
                (mgr.store.domain_dir("vlc") / "unsaved.txt").write_text("work", encoding="utf-8")
                self.assertEqual(buzz_cli.main(["domain", "freeze", "vlc", "--reason", "manual"]), 0)
                self.assertEqual(buzz_cli.main(["domain", "unfreeze", "vlc"]), 0)
                self.assertEqual((mgr.store.domain_dir("vlc") / "unsaved.txt").read_text(encoding="utf-8"), "work")

                # Real detection -> freeze -> diagnose -> restore -> resume
                evil = mgr.store.domain_dir("vlc") / "dropper.sh"
                evil.write_text("#!/bin/sh\necho bad\n", encoding="utf-8")
                evil.chmod(0o755)
                self.assertEqual(buzz_cli.main(["domain", "freeze", "vlc", "--reason", "watchpoint:EXE-IN-DATA"]), 0)
                self.assertEqual(buzz_cli.main(["domain", "diagnose", "vlc"]), 0)
                self.assertTrue((mgr.store.quarantine_dir("vlc", "1") / "dropper.sh").exists())
                self.assertEqual(buzz_cli.main(["domain", "restore", "vlc", "--to", "1"]), 0)
                self.assertEqual(buzz_cli.main(["domain", "resume", "vlc"]), 0)
                self.assertFalse(evil.exists())
                self.assertEqual(mgr.status("vlc").state, ContainmentState.NORMAL)

                # Burner spawn
                self.assertEqual(buzz_cli.main(["domain", "spawn", "--world", "linux"]), 0)
            finally:
                if old is None:
                    os.environ.pop("BUZZ_STATE_DIR", None)
                else:
                    os.environ["BUZZ_STATE_DIR"] = old

    def test_freeze_invokes_host_operations(self) -> None:
        class RecordingOps:
            def __init__(self) -> None:
                self.calls: list[tuple[str, str]] = []

            def stop_domain(self, unit: str) -> None:
                self.calls.append(("stop", unit))

            def cut_network(self, label: str) -> None:
                self.calls.append(("net", label))

            def revoke_devices(self, label: str) -> None:
                self.calls.append(("dev", label))

            def release_bus_names(self, label: str) -> None:
                self.calls.append(("bus", label))

        with tempfile.TemporaryDirectory() as tmp:
            ops = RecordingOps()
            mgr = ContainmentManager(Path(tmp), host_ops=ops)
            mgr.register_domain("vlc", world="wine")
            rec, _ms = mgr.freeze("vlc", "watchpoint:EXE-IN-DATA")
            self.assertEqual(rec.state, ContainmentState.FROZEN)
            self.assertEqual(
                ops.calls,
                [
                    ("stop", "app-wine-vlc.service"),
                    ("net", "dom.wine-vlc"),
                    ("dev", "dom.wine-vlc"),
                    ("bus", "dom.wine-vlc"),
                ],
            )

    def test_domain_destroy_removes_registry_and_storage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("BUZZ_STATE_DIR")
            os.environ["BUZZ_STATE_DIR"] = tmp
            try:
                self.assertEqual(
                    buzz_cli.main(["domain", "init", "notes", "--world", "linux"]), 0
                )
                storage = Path(tmp) / "storage" / "domains" / "notes"
                self.assertTrue(storage.is_dir())
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(buzz_cli.main(["domain", "list"]), 0)
                self.assertIn("notes\tlinux", out.getvalue())
                self.assertEqual(buzz_cli.main(["domain", "destroy", "notes"]), 0)
                self.assertFalse(storage.exists())
                registry = json.loads(
                    (Path(tmp) / "domains.json").read_text(encoding="utf-8")
                )
                self.assertNotIn("notes", registry)
            finally:
                if old is None:
                    os.environ.pop("BUZZ_STATE_DIR", None)
                else:
                    os.environ["BUZZ_STATE_DIR"] = old

    def test_domain_policy_render_formats(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(
                buzz_cli.main(
                    ["domain", "policy", "vlc", "--world", "wine", "--format", "apparmor"]
                ),
                0,
            )
        self.assertIn("profile buzz-dom-wine-vlc", out.getvalue())

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(
                buzz_cli.main(
                    [
                        "domain", "policy", "browser",
                        "--world", "linux", "--network", "web", "--format", "nft",
                    ]
                ),
                0,
            )
        self.assertIn(
            'socket cgroupv2 level 2 "buzz.slice/app-linux-browser.service"',
            out.getvalue(),
        )


if __name__ == "__main__":
    unittest.main()
