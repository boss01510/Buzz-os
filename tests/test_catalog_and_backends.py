"""Tests for TUF catalog verification, DownloadEngine, 6 backends, and 50k PERF-SEARCH."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))
sys.path.insert(0, str(ROOT / "buzz-pkg" / "backends"))

from base import MachineFacts  # noqa: E402
from catalog import (  # noqa: E402
    CatalogEntry,
    CatalogVerifier,
    LocalCatalogIndex,
    RuntimeArtifact,
    canonical_json,
    sign_tuf_role,
)
from download import DownloadEngine, DownloadPlan  # noqa: E402
from registry import build_backend_registry  # noqa: E402
from state_machine import BuzzTxError, TransactionEngine, TxRecord, TxState  # noqa: E402


def _build_signed_tuf_bundle(expired_ts: bool = False, ts_version: int = 10):
    now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    future = (now + timedelta(days=30)).isoformat()
    ts_exp = (now - timedelta(minutes=5) if expired_ts else now + timedelta(days=1)).isoformat()

    root_secret = b"root-secret-key"
    online_secret = b"online-secret-key"

    targets = sign_tuf_role(
        {"role": "targets", "version": 5, "expires": future, "targets": {"vlc": "ok"}},
        online_secret,
        "online-1",
    )
    snap = sign_tuf_role(
        {
            "role": "snapshot",
            "version": 8,
            "expires": future,
            "meta": {
                "targets": {
                    "version": 5,
                    "hashes": {"sha256": hashlib.sha256(canonical_json(targets)).hexdigest()},
                }
            },
        },
        online_secret,
        "online-1",
    )
    ts = sign_tuf_role(
        {
            "role": "timestamp",
            "version": ts_version,
            "expires": ts_exp,
            "meta": {
                "snapshot": {
                    "version": 8,
                    "hashes": {"sha256": hashlib.sha256(canonical_json(snap)).hexdigest()},
                }
            },
        },
        online_secret,
        "online-1",
    )
    root = sign_tuf_role(
        {
            "role": "root",
            "version": 1,
            "expires": future,
            "keys": {"online-1": {"hex": online_secret.hex()}},
        },
        root_secret,
        "root-1",
    )
    return now, {"root-1": root_secret}, root, ts, snap, targets


class TestCatalogAndBackends(unittest.TestCase):
    def test_tuf_bundle_verifies_and_blocks_expiry_or_rollback(self) -> None:
        now, root_keys, root, ts, snap, targets = _build_signed_tuf_bundle()
        verifier = CatalogVerifier(root_keys)
        verified = verifier.verify_bundle(root, ts, snap, targets, now=now)
        self.assertEqual(verified["targets"]["vlc"], "ok")

        # Replay older timestamp version
        _, _, r2, ts_old, s2, t2 = _build_signed_tuf_bundle(ts_version=9)
        with self.assertRaises(BuzzTxError) as ctx_replay:
            verifier.verify_bundle(r2, ts_old, s2, t2, now=now)
        self.assertEqual(ctx_replay.exception.code, "signature_invalid")

        # Expired timestamp
        _, _, r3, ts_exp, s3, t3 = _build_signed_tuf_bundle(expired_ts=True, ts_version=11)
        with self.assertRaises(BuzzTxError) as ctx_exp:
            verifier.verify_bundle(r3, ts_exp, s3, t3, now=now)
        self.assertEqual(ctx_exp.exception.code, "metadata_stale")

    def test_download_engine_failover_allowlist_and_offline_cache(self) -> None:
        payload = b"clean-binary-bytes"
        digest = hashlib.sha256(payload).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"

            def fetcher(url: str, _part: Path) -> bytes:
                if "down.example.org" in url:
                    raise OSError("connection timed out")
                return payload

            engine = DownloadEngine(cache, fetcher=fetcher)
            # Source confusion blocked
            bad_plan = DownloadPlan(
                app_id="vlc",
                urls=("https://evil.example.net/vlc.exe",),
                expected_sha256=digest,
                allowed_hosts=("mirror.example.org",),
            )
            with self.assertRaises(BuzzTxError) as ctx:
                engine.fetch_and_verify(bad_plan)
            self.assertEqual(ctx.exception.code, "signature_invalid")

            # Failover succeeds and populates cache
            good_plan = DownloadPlan(
                app_id="vlc",
                urls=("https://down.example.org/vlc.exe", "https://mirror.example.org/vlc.exe"),
                expected_sha256=digest,
                allowed_hosts=("down.example.org", "mirror.example.org"),
            )
            path = engine.fetch_and_verify(good_plan)
            self.assertEqual(path.read_bytes(), payload)

            # Offline cache hit succeeds with no network
            offline_engine = DownloadEngine(cache, fetcher=None)
            cached_path = offline_engine.fetch_and_verify(
                DownloadPlan(app_id="vlc", urls=(), expected_sha256=digest, offline_only=True)
            )
            self.assertEqual(cached_path, path)

    def test_six_backends_and_fortress_policies(self) -> None:
        wine_bytes = b"wine-installer"
        wine_sha = hashlib.sha256(wine_bytes).hexdigest()
        vm_bytes = b"vm-template"
        vm_sha = hashlib.sha256(vm_bytes).hexdigest()

        entry = CatalogEntry(
            app_id="org.example.App",
            name="Example App",
            summary="Cross-world test app",
            developer="Example",
            trust="verified",
            category="Utility",
            compatibility_tier="Verified",
            runtimes={
                "linux": RuntimeArtifact("linux", "apt", "https://repo.example.org/app.deb", wine_sha, 20, 256, "none", ("repo.example.org",)),
                "windows": RuntimeArtifact("windows", "installer", "https://pub.example.org/app.exe", wine_sha, 50, 512, "web", ("pub.example.org",)),
                "android": RuntimeArtifact("android", "fdroid", "https://f.example.org/app.apk", wine_sha, 30, 600, "none", ("f.example.org",)),
                "vm": RuntimeArtifact("vm", "kvm", "https://vm.example.org/win.qcow2", vm_sha, 1000, 4096, "desktop", ("vm.example.org",)),
            },
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dl = DownloadEngine(root / "cache", fetcher=lambda u, _p: vm_bytes if "win.qcow2" in u else wine_bytes)
            backends = build_backend_registry(dl, root / "installed")
            self.assertEqual(set(backends.keys()), {"apt", "flatpak", "appimage", "android", "windows", "vm"})

            # FD6: Windows VM blocked on 2048 MB machine
            with self.assertRaises(BuzzTxError) as ctx_ram:
                backends["vm"].resolve(entry, MachineFacts(ram_mb=2048, hw_virt=True))
            self.assertEqual(ctx_ram.exception.code, "no_candidate")

            # FD6: Allowed on 4096 MB + VT-x
            vm_plan = backends["vm"].resolve(entry, MachineFacts(ram_mb=4096, hw_virt=True))
            self.assertEqual(vm_plan.expected_sha256, vm_sha)

            # FD3: Windows Wine defaults offline even if catalog hints "web"
            wine_be = backends["windows"]
            tx_engine = TransactionEngine(root / "journal", root / "lock")
            plan = wine_be.resolve(entry, MachineFacts(ram_mb=2048))
            local_file = wine_be.download(plan)
            rec = TxRecord(tx_id="tx-wine", app_id=entry.app_id, runtime="windows", system_level=False)
            res_holder = {}
            out = tx_engine.run_transaction(
                rec,
                {
                    TxState.VERIFYING: lambda _r: wine_be.verify(local_file, plan.expected_sha256),
                    TxState.APPLYING: lambda r: res_holder.setdefault(
                        "res", wine_be.install(entry, local_file)
                    ) and None,
                },
                lambda _r: None,
            )
            self.assertEqual(out.state, TxState.DONE)
            self.assertEqual(res_holder["res"].entry.network_class, "none")

    def test_perf_search_50000_entries_under_one_second(self) -> None:
        entries = [
            CatalogEntry(
                app_id=f"org.example.app{i}",
                name=f"App {i}",
                summary="Fast local search entry",
                developer="Dev",
                trust="verified",
                category="Utility",
                compatibility_tier="Verified",
                runtimes={"linux": RuntimeArtifact("linux", "flatpak", f"ref.{i}")},
            )
            for i in range(50000)
        ]
        entries[42424] = CatalogEntry(
            app_id="org.videolan.vlc",
            name="VLC media player",
            summary="Plays audio and video",
            developer="VideoLAN",
            trust="verified",
            category="AudioVideo",
            compatibility_tier="Verified",
            runtimes={"linux": RuntimeArtifact("linux", "flatpak", "org.videolan.VLC")},
        )
        index = LocalCatalogIndex(entries)
        t0 = time.monotonic()
        hits = index.search("videolan", runtime="linux")
        elapsed = time.monotonic() - t0
        self.assertEqual([h.app_id for h in hits], ["org.videolan.vlc"])
        self.assertLess(elapsed, 1.0)


if __name__ == "__main__":
    unittest.main()
