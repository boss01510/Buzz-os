"""Real Ed25519 TUF metadata signing and verification (python-tuf 6.x schema + OpenSSL 3)."""

from __future__ import annotations

import copy
import ctypes
import ctypes.util
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from typing import Any

from state_machine import BuzzTxError

try:
    from tuf.api.metadata import (  # type: ignore[import-untyped]
        Metadata as TufMetadata,
        Root as TufRoot,
        Snapshot as TufSnapshot,
        Targets as TufTargets,
        Timestamp as TufTimestamp,
    )

    HAS_PYTHON_TUF = True
except ImportError:  # pragma: no cover - runtime host/container with python3-tuf enables this
    HAS_PYTHON_TUF = False

_EVP_PKEY_ED25519 = 1087
_LIBCRYPTO: ctypes.CDLL | None = None


def _canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _get_libcrypto() -> ctypes.CDLL:
    global _LIBCRYPTO
    if _LIBCRYPTO is None:
        name = ctypes.util.find_library("crypto") or "libcrypto.so.3"
        lib = ctypes.CDLL(name)
        lib.EVP_PKEY_Q_keygen.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
        lib.EVP_PKEY_Q_keygen.restype = ctypes.c_void_p
        lib.EVP_PKEY_new_raw_private_key.argtypes = [
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        lib.EVP_PKEY_new_raw_private_key.restype = ctypes.c_void_p
        lib.EVP_PKEY_new_raw_public_key.argtypes = [
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        lib.EVP_PKEY_new_raw_public_key.restype = ctypes.c_void_p
        lib.EVP_PKEY_get_raw_public_key.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.EVP_PKEY_get_raw_public_key.restype = ctypes.c_int
        lib.EVP_PKEY_get_raw_private_key.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.EVP_PKEY_get_raw_private_key.restype = ctypes.c_int
        lib.EVP_PKEY_free.argtypes = [ctypes.c_void_p]

        lib.EVP_MD_CTX_new.argtypes = []
        lib.EVP_MD_CTX_new.restype = ctypes.c_void_p
        lib.EVP_MD_CTX_free.argtypes = [ctypes.c_void_p]
        lib.EVP_DigestSignInit.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        lib.EVP_DigestSignInit.restype = ctypes.c_int
        lib.EVP_DigestSign.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.POINTER(ctypes.c_size_t),
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        lib.EVP_DigestSign.restype = ctypes.c_int
        lib.EVP_DigestVerifyInit.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        lib.EVP_DigestVerifyInit.restype = ctypes.c_int
        lib.EVP_DigestVerify.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        lib.EVP_DigestVerify.restype = ctypes.c_int
        _LIBCRYPTO = lib
    return _LIBCRYPTO


def tuf_ed25519_key_dict(public_hex: str) -> dict[str, Any]:
    return {"keytype": "ed25519", "scheme": "ed25519", "keyval": {"public": public_hex}}


def ed25519_keyid(public_hex: str) -> str:
    """Compute canonical TUF SHA-256 keyid for an Ed25519 public key."""
    return hashlib.sha256(_canonical_json(tuf_ed25519_key_dict(public_hex))).hexdigest()


@dataclass(frozen=True)
class Ed25519KeyPair:
    """Ed25519 keypair matching python-tuf ``SSlibKey`` format (keep private_hex offline)."""

    keyid: str
    public_hex: str
    private_hex: str = ""

    def public_key_dict(self) -> dict[str, Any]:
        return tuf_ed25519_key_dict(self.public_hex)


def generate_ed25519_keypair() -> Ed25519KeyPair:
    """Generate a fresh 32-byte Ed25519 keypair via OpenSSL 3 libcrypto."""
    lib = _get_libcrypto()
    pkey = lib.EVP_PKEY_Q_keygen(None, None, b"ED25519")
    if not pkey:
        raise RuntimeError("OpenSSL failed to generate ED25519 keypair")
    try:
        pub_buf = ctypes.create_string_buffer(32)
        pub_len = ctypes.c_size_t(32)
        priv_buf = ctypes.create_string_buffer(32)
        priv_len = ctypes.c_size_t(32)
        if lib.EVP_PKEY_get_raw_public_key(pkey, pub_buf, ctypes.byref(pub_len)) != 1:
            raise RuntimeError("EVP_PKEY_get_raw_public_key failed")
        if lib.EVP_PKEY_get_raw_private_key(pkey, priv_buf, ctypes.byref(priv_len)) != 1:
            raise RuntimeError("EVP_PKEY_get_raw_private_key failed")
        pub_hex = pub_buf.raw[: pub_len.value].hex()
        priv_hex = priv_buf.raw[: priv_len.value].hex()
    finally:
        lib.EVP_PKEY_free(pkey)
    return Ed25519KeyPair(keyid=ed25519_keyid(pub_hex), public_hex=pub_hex, private_hex=priv_hex)


def ed25519_sign(payload: bytes, private_hex: str) -> str:
    """Sign ``payload`` with a 32-byte raw Ed25519 private key, returning 64-byte hex."""
    priv_raw = bytes.fromhex(private_hex)
    if len(priv_raw) != 32:
        raise ValueError("Ed25519 private key must be 32 bytes")
    lib = _get_libcrypto()
    pkey = lib.EVP_PKEY_new_raw_private_key(_EVP_PKEY_ED25519, None, priv_raw, len(priv_raw))
    if not pkey:
        raise ValueError("Invalid Ed25519 private key")
    ctx = lib.EVP_MD_CTX_new()
    if not ctx:
        lib.EVP_PKEY_free(pkey)
        raise RuntimeError("EVP_MD_CTX_new failed")
    try:
        if lib.EVP_DigestSignInit(ctx, None, None, None, pkey) != 1:
            raise RuntimeError("EVP_DigestSignInit failed")
        sig_buf = ctypes.create_string_buffer(64)
        sig_len = ctypes.c_size_t(64)
        if lib.EVP_DigestSign(ctx, sig_buf, ctypes.byref(sig_len), payload, len(payload)) != 1:
            raise RuntimeError("EVP_DigestSign failed")
        return sig_buf.raw[: sig_len.value].hex()
    finally:
        lib.EVP_MD_CTX_free(ctx)
        lib.EVP_PKEY_free(pkey)


def ed25519_verify(payload: bytes, public_hex: str, sig_hex: str) -> bool:
    """Verify a 64-byte Ed25519 signature over ``payload``."""
    try:
        pub_raw = bytes.fromhex(public_hex)
        sig_raw = bytes.fromhex(sig_hex)
    except ValueError:
        return False
    if len(pub_raw) != 32 or len(sig_raw) != 64:
        return False
    lib = _get_libcrypto()
    pkey = lib.EVP_PKEY_new_raw_public_key(_EVP_PKEY_ED25519, None, pub_raw, len(pub_raw))
    if not pkey:
        return False
    ctx = lib.EVP_MD_CTX_new()
    if not ctx:
        lib.EVP_PKEY_free(pkey)
        return False
    try:
        if lib.EVP_DigestVerifyInit(ctx, None, None, None, pkey) != 1:
            return False
        rc = lib.EVP_DigestVerify(ctx, sig_raw, len(sig_raw), payload, len(payload))
        return rc == 1
    finally:
        lib.EVP_MD_CTX_free(ctx)
        lib.EVP_PKEY_free(pkey)


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(raw: str) -> datetime:
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BuzzTxError("metadata_stale", f"Malformed TUF expiry timestamp: {raw!r}") from exc


def sign_tuf_ed25519(signed_body: dict[str, Any], *signers: Ed25519KeyPair) -> dict[str, Any]:
    """Produce a TUF v1.0 ``{"signed": ..., "signatures": [...]}`` document signed with Ed25519."""
    if not signers:
        raise ValueError("At least one Ed25519KeyPair signer is required")
    body = dict(signed_body)
    payload = _canonical_json(body)
    sigs = [
        {"keyid": kp.keyid, "sig": ed25519_sign(payload, kp.private_hex)}
        for kp in signers
    ]
    return {"signed": body, "signatures": sigs}


def verify_tuf_ed25519(
    doc: dict[str, Any],
    trusted_keys: dict[str, str],
    allowed_keyids: set[str] | None = None,
    threshold: int = 1,
    expected_type: str | None = None,
) -> dict[str, Any]:
    """Verify TUF v1.0 schema (via python-tuf when installed) and Ed25519 threshold signatures."""
    if not isinstance(doc, dict) or "signed" not in doc or "signatures" not in doc:
        raise BuzzTxError("signature_invalid", "Malformed TUF metadata envelope")
    signed = doc["signed"]
    if not isinstance(signed, dict):
        raise BuzzTxError("signature_invalid", "Malformed TUF signed payload")
    role_type = signed.get("_type")
    if expected_type and role_type != expected_type:
        raise BuzzTxError("signature_invalid", f"Expected TUF _type={expected_type!r}, got {role_type!r}")

    if HAS_PYTHON_TUF:
        try:
            meta = TufMetadata.from_dict(copy.deepcopy(doc))
        except Exception as exc:  # noqa: BLE001
            raise BuzzTxError("signature_invalid", f"python-tuf schema rejection: {exc}") from exc
        type_map = {
            "root": TufRoot,
            "timestamp": TufTimestamp,
            "snapshot": TufSnapshot,
            "targets": TufTargets,
        }
        if expected_type and expected_type in type_map and not isinstance(meta.signed, type_map[expected_type]):
            raise BuzzTxError("signature_invalid", f"Unexpected TUF signed class for {expected_type}")

    payload = _canonical_json(signed)
    valid_keyids: set[str] = set()
    for entry in doc.get("signatures") or []:
        if not isinstance(entry, dict):
            continue
        kid = entry.get("keyid", "")
        sig_hex = entry.get("sig", "")
        if not kid or kid in valid_keyids:
            continue
        if allowed_keyids is not None and kid not in allowed_keyids:
            continue
        pub_hex = trusted_keys.get(kid)
        if not pub_hex:
            continue
        if ed25519_verify(payload, pub_hex, sig_hex):
            valid_keyids.add(kid)
            if len(valid_keyids) >= max(1, threshold):
                return signed

    raise BuzzTxError(
        "signature_invalid",
        f"Invalid or insufficient Ed25519 signatures on {role_type} "
        f"({len(valid_keyids)}/{max(1, threshold)} valid)",
    )


def build_ed25519_tuf_bundle(
    *,
    root_signers: list[Ed25519KeyPair],
    timestamp_signers: list[Ed25519KeyPair],
    snapshot_signers: list[Ed25519KeyPair],
    targets_signers: list[Ed25519KeyPair],
    targets_map: dict[str, Any],
    root_version: int = 1,
    timestamp_version: int = 1,
    snapshot_version: int = 1,
    targets_version: int = 1,
    root_threshold: int = 1,
    now: datetime | None = None,
    root_keys_override: list[Ed25519KeyPair] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Construct a complete python-tuf 1.0 signed metadata bundle with Ed25519 keys."""
    clock = now or datetime.now(timezone.utc)
    from datetime import timedelta

    exp_long = _format_utc(clock + timedelta(days=30))
    exp_ts = _format_utc(clock + timedelta(days=1))

    targets_doc = sign_tuf_ed25519(
        {
            "_type": "targets",
            "spec_version": "1.0.31",
            "version": targets_version,
            "expires": exp_long,
            "targets": targets_map,
        },
        *targets_signers,
    )
    tgt_bytes = _canonical_json(targets_doc)

    snapshot_doc = sign_tuf_ed25519(
        {
            "_type": "snapshot",
            "spec_version": "1.0.31",
            "version": snapshot_version,
            "expires": exp_long,
            "meta": {
                "targets.json": {
                    "version": targets_version,
                    "length": len(tgt_bytes),
                    "hashes": {"sha256": hashlib.sha256(tgt_bytes).hexdigest()},
                }
            },
        },
        *snapshot_signers,
    )
    snap_bytes = _canonical_json(snapshot_doc)

    timestamp_doc = sign_tuf_ed25519(
        {
            "_type": "timestamp",
            "spec_version": "1.0.31",
            "version": timestamp_version,
            "expires": exp_ts,
            "meta": {
                "snapshot.json": {
                    "version": snapshot_version,
                    "length": len(snap_bytes),
                    "hashes": {"sha256": hashlib.sha256(snap_bytes).hexdigest()},
                }
            },
        },
        *timestamp_signers,
    )

    all_root_keys = root_keys_override if root_keys_override is not None else root_signers
    key_entries = {
        kp.keyid: kp.public_key_dict()
        for kp in (all_root_keys + timestamp_signers + snapshot_signers + targets_signers)
    }
    root_doc = sign_tuf_ed25519(
        {
            "_type": "root",
            "spec_version": "1.0.31",
            "version": root_version,
            "expires": exp_long,
            "consistent_snapshot": False,
            "keys": key_entries,
            "roles": {
                "root": {"keyids": [kp.keyid for kp in all_root_keys], "threshold": root_threshold},
                "timestamp": {"keyids": [kp.keyid for kp in timestamp_signers], "threshold": 1},
                "snapshot": {"keyids": [kp.keyid for kp in snapshot_signers], "threshold": 1},
                "targets": {"keyids": [kp.keyid for kp in targets_signers], "threshold": 1},
            },
        },
        *root_signers,
    )
    return root_doc, timestamp_doc, snapshot_doc, targets_doc


class Ed25519CatalogVerifier:
    """Real TUF v1.0 Ed25519 verifier (python-tuf schema + OpenSSL 3 Ed25519 verification)."""

    def __init__(
        self,
        trusted_root_pubkeys: dict[str, str],
        min_versions: dict[str, int] | None = None,
        root_threshold: int = 1,
    ) -> None:
        self.trusted_root_pubkeys = dict(trusted_root_pubkeys)
        self.min_versions = min_versions or {"root": 1, "timestamp": 1, "snapshot": 1, "targets": 1}
        self.root_threshold = root_threshold

    def _extract_role_pubkeys(self, root_signed: dict[str, Any]) -> dict[str, str]:
        pubkeys: dict[str, str] = {}
        for kid, keyspec in (root_signed.get("keys") or {}).items():
            if not isinstance(keyspec, dict):
                continue
            if keyspec.get("keytype") != "ed25519" or keyspec.get("scheme") != "ed25519":
                continue
            pub_hex = (keyspec.get("keyval") or {}).get("public", "")
            if pub_hex:
                pubkeys[kid] = pub_hex
        return pubkeys

    def verify_bundle(
        self,
        root_doc: dict[str, Any],
        timestamp_doc: dict[str, Any],
        snapshot_doc: dict[str, Any],
        targets_doc: dict[str, Any],
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Verify TUF Ed25519 chain: root -> timestamp -> snapshot -> targets (fail-closed)."""
        clock = now or datetime.now(timezone.utc)

        # 1. Verify Root against current trusted anchor keys & threshold
        root_signed = verify_tuf_ed25519(
            root_doc,
            self.trusted_root_pubkeys,
            allowed_keyids=set(self.trusted_root_pubkeys),
            threshold=max(1, self.root_threshold),
            expected_type="root",
        )
        if clock >= _parse_utc(root_signed["expires"]):
            raise BuzzTxError("metadata_stale", "Root metadata expired")
        root_ver = int(root_signed.get("version", 0))
        if root_ver < self.min_versions.get("root", 1):
            raise BuzzTxError("signature_invalid", "Root rollback detected")

        root_roles = root_signed.get("roles", {})
        role_pubkeys = self._extract_role_pubkeys(root_signed)
        next_root_role = root_roles.get("root", {})
        next_root_ids = set(next_root_role.get("keyids", []))
        next_root_threshold = int(next_root_role.get("threshold", self.root_threshold))

        # On root rotation, verify the new root also satisfies its own newly declared threshold.
        if root_ver > self.min_versions.get("root", 1):
            verify_tuf_ed25519(
                root_doc,
                role_pubkeys,
                allowed_keyids=next_root_ids,
                threshold=max(1, next_root_threshold),
                expected_type="root",
            )
            self.trusted_root_pubkeys = {
                kid: role_pubkeys[kid] for kid in next_root_ids if kid in role_pubkeys
            }
            self.root_threshold = max(1, next_root_threshold)
        self.min_versions["root"] = root_ver

        # 2. Verify Timestamp (first online role)
        ts_role = root_roles.get("timestamp", {})
        ts_signed = verify_tuf_ed25519(
            timestamp_doc,
            role_pubkeys,
            allowed_keyids=set(ts_role.get("keyids", [])),
            threshold=int(ts_role.get("threshold", 1)),
            expected_type="timestamp",
        )
        if clock >= _parse_utc(ts_signed["expires"]):
            raise BuzzTxError("metadata_stale", "Timestamp metadata expired")
        ts_ver = int(ts_signed.get("version", 0))
        if ts_ver < self.min_versions.get("timestamp", 1):
            raise BuzzTxError("signature_invalid", "Timestamp rollback detected")

        # 3. Verify Snapshot pinned by Timestamp
        snap_meta = (ts_signed.get("meta") or {}).get("snapshot.json") or {}
        snap_bytes = _canonical_json(snapshot_doc)
        if hashlib.sha256(snap_bytes).hexdigest() != (snap_meta.get("hashes") or {}).get("sha256"):
            raise BuzzTxError("signature_invalid", "Snapshot hash mismatch vs timestamp")
        if "length" in snap_meta and len(snap_bytes) != int(snap_meta["length"]):
            raise BuzzTxError("signature_invalid", "Snapshot length mismatch vs timestamp")

        snap_role = root_roles.get("snapshot", {})
        snap_signed = verify_tuf_ed25519(
            snapshot_doc,
            role_pubkeys,
            allowed_keyids=set(snap_role.get("keyids", [])),
            threshold=int(snap_role.get("threshold", 1)),
            expected_type="snapshot",
        )
        if clock >= _parse_utc(snap_signed["expires"]):
            raise BuzzTxError("metadata_stale", "Snapshot metadata expired")
        snap_ver = int(snap_signed.get("version", 0))
        if snap_ver < int(snap_meta.get("version", 1)) or snap_ver < self.min_versions.get("snapshot", 1):
            raise BuzzTxError("signature_invalid", "Snapshot rollback detected")

        # 4. Verify Targets pinned by Snapshot
        tgt_meta = (snap_signed.get("meta") or {}).get("targets.json") or {}
        tgt_bytes = _canonical_json(targets_doc)
        if hashlib.sha256(tgt_bytes).hexdigest() != (tgt_meta.get("hashes") or {}).get("sha256"):
            raise BuzzTxError("signature_invalid", "Targets hash mismatch vs snapshot")
        if "length" in tgt_meta and len(tgt_bytes) != int(tgt_meta["length"]):
            raise BuzzTxError("signature_invalid", "Targets length mismatch vs snapshot")

        tgt_role = root_roles.get("targets", {})
        tgt_signed = verify_tuf_ed25519(
            targets_doc,
            role_pubkeys,
            allowed_keyids=set(tgt_role.get("keyids", [])),
            threshold=int(tgt_role.get("threshold", 1)),
            expected_type="targets",
        )
        if clock >= _parse_utc(tgt_signed["expires"]):
            raise BuzzTxError("metadata_stale", "Targets metadata expired")
        tgt_ver = int(tgt_signed.get("version", 0))
        if tgt_ver < int(tgt_meta.get("version", 1)) or tgt_ver < self.min_versions.get("targets", 1):
            raise BuzzTxError("signature_invalid", "Targets rollback detected")

        # Advance anti-rollback watermarks
        self.min_versions["timestamp"] = ts_ver
        self.min_versions["snapshot"] = snap_ver
        self.min_versions["targets"] = tgt_ver
        return tgt_signed
