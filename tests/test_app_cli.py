"""End-to-end install/list/remove through the buzz CLI and package backends."""

from __future__ import annotations

import hashlib
import importlib.util
from importlib.machinery import SourceFileLoader
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

_LOADER = SourceFileLoader("buzz_cli_app", str(ROOT / "buzz-pkg" / "buzz"))
_SPEC = importlib.util.spec_from_loader("buzz_cli_app", _LOADER)
assert _SPEC is not None and _SPEC.loader is not None
buzz_cli = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(buzz_cli)


class TestAppCli(unittest.TestCase):
    def test_install_list_remove_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = root / "catalog"
            catalog.mkdir()
            state = root / "state"

            payload = b"wine-installer-bytes"
            artifact = root / "app.bin"
            artifact.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            entry = {
                "app_id": "org.test.App",
                "name": "Test App",
                "summary": "CLI roundtrip",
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
                    }
                },
            }
            (catalog / "org.test.app.json").write_text(json.dumps(entry), encoding="utf-8")

            env = {
                "BUZZ_STATE_DIR": str(state),
                "BUZZ_CATALOG_DIR": str(catalog),
                "BUZZ_RUNTIMES_DIR": str(ROOT / "runtimes"),
            }
            old = {key: os.environ.get(key) for key in env}
            os.environ.update(env)
            try:
                self.assertEqual(
                    buzz_cli.main(["app", "install", "org.test.App", "--runtime", "windows"]),
                    0,
                )
                domain = state / "apps" / "windows" / "org-test-app"
                self.assertTrue((domain / "installed.artifact").exists())
                self.assertTrue((domain / "launch.json").exists())

                self.assertEqual(buzz_cli.main(["app", "list"]), 0)
                self.assertEqual(buzz_cli.main(["app", "info", "org.test.App"]), 0)

                # Publish a new artifact + digest, then update in place.
                new_payload = b"wine-installer-bytes-v2"
                artifact.write_bytes(new_payload)
                entry["runtimes"]["windows"]["sha256"] = hashlib.sha256(new_payload).hexdigest()
                (catalog / "org.test.app.json").write_text(json.dumps(entry), encoding="utf-8")
                self.assertEqual(buzz_cli.main(["app", "update", "org.test.App"]), 0)
                self.assertEqual((domain / "installed.artifact").read_bytes(), new_payload)

                self.assertEqual(buzz_cli.main(["app", "remove", "org.test.App"]), 0)
                self.assertFalse(domain.exists())
            finally:
                for key, value in old.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
