"""Root anti-rollback, signature thresholds, and trust-anchor rotation for the TUF model."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from catalog import (  # noqa: E402
    CatalogVerifier,
    Ed25519CatalogVerifier,
    build_ed25519_tuf_bundle,
    canonical_json,
    generate_ed25519_keypair,
)
from tuf_ed25519 import ed25519_keyid  # noqa: E402
from state_machine import BuzzTxError  # noqa: E402

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
FUTURE = (NOW + timedelta(days=30)).isoformat()


def _multi_sign(body: dict, signers: dict[str, bytes]) -> dict:
    signed = dict(body)
    signed["signatures"] = [
        {"keyid": kid, "sig": hmac.new(secret, canonical_json(body), hashlib.sha256).hexdigest()}
        for kid, secret in signers.items()
    ]
    return signed


def _bundle(
    root_signers: dict[str, bytes],
    root_keys: dict[str, bytes],
    online_signers: dict[str, bytes],
    root_version: int = 1,
    root_threshold: int = 1,
) -> tuple[dict, dict, dict, dict]:
    targets = _multi_sign(
        {"role": "targets", "version": 1, "expires": FUTURE, "targets": {}}, online_signers
    )
    snapshot = _multi_sign(
        {
            "role": "snapshot",
            "version": 1,
            "expires": FUTURE,
            "meta": {
                "targets": {
                    "version": 1,
                    "hashes": {"sha256": hashlib.sha256(canonical_json(targets)).hexdigest()},
                }
            },
        },
        online_signers,
    )
    timestamp = _multi_sign(
        {
            "role": "timestamp",
            "version": 1,
            "expires": FUTURE,
            "meta": {
                "snapshot": {
                    "version": 1,
                    "hashes": {"sha256": hashlib.sha256(canonical_json(snapshot)).hexdigest()},
                }
            },
        },
        online_signers,
    )
    root = _multi_sign(
        {
            "role": "root",
            "version": root_version,
            "expires": FUTURE,
            "keys": {k: {"hex": v.hex()} for k, v in root_keys.items()},
            "roles": {"root": {"threshold": root_threshold}},
        },
        root_signers,
    )
    return root, timestamp, snapshot, targets


class TestTufHardening(unittest.TestCase):
    def test_root_rollback_is_rejected(self) -> None:
        root_signer = {"root-1": b"root-secret"}
        online = {"online-1": b"online-secret"}
        root, ts, snap, targets = _bundle(root_signer, online, online, root_version=1)
        verifier = CatalogVerifier(
            {"root-1": b"root-secret"},
            min_versions={"root": 2, "timestamp": 1, "snapshot": 1, "targets": 1},
        )
        with self.assertRaises(BuzzTxError) as ctx:
            verifier.verify_bundle(root, ts, snap, targets, now=NOW)
        self.assertIn("Root rollback", str(ctx.exception))

    def test_root_threshold_requires_multiple_signers(self) -> None:
        online = {"online-1": b"online-secret"}
        trusted = {"root-1": b"root-a", "root-2": b"root-b"}
        single = _bundle({"root-1": b"root-a"}, online, online, root_threshold=2)
        with self.assertRaises(BuzzTxError):
            CatalogVerifier(dict(trusted)).verify_bundle(*single, now=NOW)

        double = _bundle(trusted, online, online, root_threshold=2)
        CatalogVerifier(dict(trusted)).verify_bundle(*double, now=NOW)

    def test_newer_root_rotates_trust_anchor(self) -> None:
        old_root = {"root-1": b"old-root"}
        new_root = {"root-2": b"new-root"}
        old_online = {"online-1": b"old-online"}
        new_online = {"online-2": b"new-online"}

        verifier = CatalogVerifier(dict(old_root))
        rotated = _bundle(old_root, {**new_root, **new_online}, new_online, root_version=2)
        verifier.verify_bundle(*rotated, now=NOW)

        # The old root key no longer signs the trust anchor.
        stale = _bundle(old_root, {**new_root, **new_online}, new_online, root_version=2)
        with self.assertRaises(BuzzTxError):
            verifier.verify_bundle(*stale, now=NOW)

    def test_real_ed25519_tuf_bundle_threshold_and_tamper_rejection(self) -> None:
        r1 = generate_ed25519_keypair()
        r2 = generate_ed25519_keypair()
        ts_k = generate_ed25519_keypair()
        snap_k = generate_ed25519_keypair()
        tgt_k = generate_ed25519_keypair()

        targets_map = {"org.videolan.vlc": {"length": 128, "hashes": {"sha256": "aa" * 32}}}

        # Threshold=2 requires both distinct Ed25519 root signatures.
        insufficient = build_ed25519_tuf_bundle(
            root_signers=[r1],
            root_keys_override=[r1, r2],
            timestamp_signers=[ts_k],
            snapshot_signers=[snap_k],
            targets_signers=[tgt_k],
            targets_map=targets_map,
            root_threshold=2,
            now=NOW,
        )
        verifier = Ed25519CatalogVerifier({r1.keyid: r1.public_hex, r2.keyid: r2.public_hex}, root_threshold=2)
        with self.assertRaises(BuzzTxError):
            verifier.verify_bundle(*insufficient, now=NOW)

        valid = build_ed25519_tuf_bundle(
            root_signers=[r1, r2],
            timestamp_signers=[ts_k],
            snapshot_signers=[snap_k],
            targets_signers=[tgt_k],
            targets_map=targets_map,
            root_threshold=2,
            now=NOW,
        )
        verified_targets = verifier.verify_bundle(*valid, now=NOW)
        self.assertIn("org.videolan.vlc", verified_targets["targets"])

        # Tampering 1 field in signed targets fails Ed25519 + snapshot hash verification.
        bad_root, bad_ts, bad_snap, bad_tgt = build_ed25519_tuf_bundle(
            root_signers=[r1, r2],
            timestamp_signers=[ts_k],
            snapshot_signers=[snap_k],
            targets_signers=[tgt_k],
            targets_map=targets_map,
            root_version=2,
            timestamp_version=2,
            snapshot_version=2,
            targets_version=2,
            root_threshold=2,
            now=NOW,
        )
        bad_tgt["signed"]["targets"]["org.videolan.vlc"]["length"] = 999
        with self.assertRaises(BuzzTxError):
            verifier.verify_bundle(bad_root, bad_ts, bad_snap, bad_tgt, now=NOW)

        # Anti-rollback rejects version downgrade on timestamp.
        downgraded = build_ed25519_tuf_bundle(
            root_signers=[r1, r2],
            timestamp_signers=[ts_k],
            snapshot_signers=[snap_k],
            targets_signers=[tgt_k],
            targets_map=targets_map,
            root_version=1,
            timestamp_version=1,
            snapshot_version=1,
            targets_version=1,
            root_threshold=2,
            now=NOW,
        )
        verifier.min_versions["timestamp"] = 2
        with self.assertRaises(BuzzTxError):
            verifier.verify_bundle(*downgraded, now=NOW)

    def test_published_catalog_keyring_contains_only_valid_ed25519_anchors(self) -> None:
        keys_dir = ROOT / "catalog" / "keys"
        pubs = sorted(keys_dir.glob("*.pub"))
        self.assertEqual(len(pubs), 4, "expected root + timestamp/snapshot/targets public keys")
        for path in pubs:
            pub_hex = path.read_text(encoding="utf-8").strip()
            self.assertRegex(pub_hex, r"^[0-9a-f]{64}$")
            self.assertEqual(path.stem, ed25519_keyid(pub_hex))
        # No private material may ever be checked in under catalog/keys.
        self.assertEqual(list(keys_dir.glob("*.priv")), [])
        self.assertEqual(list(keys_dir.glob("*.key")), [])


if __name__ == "__main__":
    unittest.main()
