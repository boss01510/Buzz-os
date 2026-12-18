"""TUF-modeled signed catalog and local AppStream search for buzz-pkg (Rev 3 §5.10, Rev 4 §8)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from state_machine import BuzzTxError


@dataclass(frozen=True)
class RuntimeArtifact:
    runtime: str  # linux | windows | android | vm
    source: str
    ref_or_url: str
    sha256: str = ""
    size_mb: int = 50
    min_ram_mb: int = 512
    default_network: str = "none"
    allowed_hosts: tuple[str, ...] = ()
    prefer: bool = True


@dataclass(frozen=True)
class CatalogEntry:
    app_id: str
    name: str
    summary: str
    developer: str
    trust: str  # official | verified | community
    category: str
    compatibility_tier: str  # Verified | Expected | Limited | Unsupported
    runtimes: dict[str, RuntimeArtifact] = field(default_factory=dict)


def parse_catalog_entry(raw: dict[str, Any]) -> CatalogEntry:
    """Parse a catalog entry JSON dict into a CatalogEntry record."""
    runtimes: dict[str, RuntimeArtifact] = {}
    for rt_name, spec in raw.get("runtimes", {}).items():
        runtimes[rt_name] = RuntimeArtifact(
            runtime=rt_name,
            source=spec["source"],
            ref_or_url=spec["ref_or_url"],
            sha256=spec.get("sha256", ""),
            size_mb=int(spec.get("size_mb", 50)),
            min_ram_mb=int(spec.get("min_ram_mb", 512)),
            default_network=spec.get("default_network", "none"),
            allowed_hosts=tuple(spec.get("allowed_hosts", ())),
            prefer=bool(spec.get("prefer", True)),
        )
    return CatalogEntry(
        app_id=raw["app_id"],
        name=raw["name"],
        summary=raw.get("summary", ""),
        developer=raw.get("developer", ""),
        trust=raw["trust"],
        category=raw.get("category", "Utility"),
        compatibility_tier=raw["compatibility_tier"],
        runtimes=runtimes,
    )


def canonical_json(obj: Any) -> bytes:
    """Deterministic JSON encoding for TUF metadata signing & verification."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_tuf_role(payload: dict[str, Any], key_secret: bytes, key_id: str) -> dict[str, Any]:
    """Sign a TUF role payload (detached test/prototype signer; mirrors python-tuf schema)."""
    body = {k: v for k, v in payload.items() if k != "signatures"}
    digest = hmac.new(key_secret, canonical_json(body), hashlib.sha256).hexdigest()
    signed = dict(body)
    signed["signatures"] = [{"keyid": key_id, "sig": digest}]
    return signed


def verify_tuf_role(
    signed_doc: dict[str, Any],
    trusted_keys: dict[str, bytes],
    threshold: int = 1,
) -> None:
    """Verify that at least ``threshold`` distinct trusted keys signed the role."""
    sigs = signed_doc.get("signatures") or []
    body = {k: v for k, v in signed_doc.items() if k != "signatures"}
    encoded = canonical_json(body)
    valid_keyids: set[str] = set()
    for sig in sigs:
        key_id = sig.get("keyid", "")
        secret = trusted_keys.get(key_id)
        if secret is None or key_id in valid_keyids:
            continue
        expected = hmac.new(secret, encoded, hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, sig.get("sig", "")):
            valid_keyids.add(key_id)
            if len(valid_keyids) >= max(1, threshold):
                return
    raise BuzzTxError(
        "signature_invalid",
        f"Invalid or insufficient signatures on role {signed_doc.get('role')} "
        f"({len(valid_keyids)}/{max(1, threshold)} valid)",
    )


def _check_not_expired(doc: dict[str, Any], now: datetime) -> None:
    expires_raw = doc.get("expires", "")
    try:
        expires = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BuzzTxError("metadata_stale", "Malformed expiry timestamp") from exc
    if now >= expires:
        raise BuzzTxError(
            "metadata_stale",
            f"Role {doc.get('role')} expired at {expires_raw}",
        )


class CatalogVerifier:
    """Verifies TUF role chain in strict order: root -> timestamp -> snapshot -> targets."""

    def __init__(self, trusted_root_keys: dict[str, bytes], min_versions: dict[str, int] | None = None) -> None:
        self.trusted_root_keys = trusted_root_keys
        self.min_versions = min_versions or {"root": 1, "timestamp": 1, "snapshot": 1, "targets": 1}

    def verify_bundle(
        self,
        root_doc: dict[str, Any],
        timestamp_doc: dict[str, Any],
        snapshot_doc: dict[str, Any],
        targets_doc: dict[str, Any],
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Verify metadata chain, freshness, anti-rollback versions, and target hashes."""
        clock = now or datetime.now(timezone.utc)

        roles = root_doc.get("roles", {})
        # Threshold cannot exceed the number of keys we currently trust.
        root_threshold = min(
            int(roles.get("root", {}).get("threshold", 1)), len(self.trusted_root_keys)
        )
        verify_tuf_role(root_doc, self.trusted_root_keys, threshold=max(1, root_threshold))
        _check_not_expired(root_doc, clock)
        if int(root_doc.get("version", 0)) < self.min_versions.get("root", 1):
            raise BuzzTxError("signature_invalid", "Root rollback detected")
        role_keys: dict[str, bytes] = {
            k: bytes.fromhex(v["hex"]) for k, v in root_doc.get("keys", {}).items()
        }
        # A newer, validly signed root rotates the trust anchor for later bundles.
        if int(root_doc.get("version", 0)) > self.min_versions.get("root", 1):
            self.trusted_root_keys = role_keys
        self.min_versions["root"] = int(root_doc.get("version", 1))

        ts_threshold = int(roles.get("timestamp", {}).get("threshold", 1))
        snap_threshold = int(roles.get("snapshot", {}).get("threshold", 1))
        tgt_threshold = int(roles.get("targets", {}).get("threshold", 1))

        # 1. Timestamp fetched & checked first (prevents freeze/replay attacks)
        verify_tuf_role(timestamp_doc, role_keys, threshold=ts_threshold)
        _check_not_expired(timestamp_doc, clock)
        if timestamp_doc.get("version", 0) < self.min_versions.get("timestamp", 1):
            raise BuzzTxError("signature_invalid", "Timestamp rollback detected")

        # 2. Snapshot hash must match timestamp
        snap_meta = timestamp_doc["meta"]["snapshot"]
        snap_bytes = canonical_json(snapshot_doc)
        if hashlib.sha256(snap_bytes).hexdigest() != snap_meta["hashes"]["sha256"]:
            raise BuzzTxError("signature_invalid", "Snapshot hash mismatch vs timestamp")
        verify_tuf_role(snapshot_doc, role_keys, threshold=snap_threshold)
        _check_not_expired(snapshot_doc, clock)
        if snapshot_doc.get("version", 0) < snap_meta["version"]:
            raise BuzzTxError("signature_invalid", "Snapshot version rollback")

        # 3. Targets hash must match snapshot
        tgt_meta = snapshot_doc["meta"]["targets"]
        tgt_bytes = canonical_json(targets_doc)
        if hashlib.sha256(tgt_bytes).hexdigest() != tgt_meta["hashes"]["sha256"]:
            raise BuzzTxError("signature_invalid", "Targets hash mismatch vs snapshot")
        verify_tuf_role(targets_doc, role_keys, threshold=tgt_threshold)
        _check_not_expired(targets_doc, clock)
        if targets_doc.get("version", 0) < self.min_versions.get("targets", 1):
            raise BuzzTxError("signature_invalid", "Targets rollback detected")

        # Advance anti-rollback watermarks
        self.min_versions["timestamp"] = int(timestamp_doc["version"])
        self.min_versions["snapshot"] = int(snapshot_doc["version"])
        self.min_versions["targets"] = int(targets_doc["version"])
        return targets_doc


class LocalCatalogIndex:
    """In-memory local catalog search index (zero search telemetry)."""

    def __init__(self, entries: list[CatalogEntry] | None = None) -> None:
        self._entries: dict[str, CatalogEntry] = {}
        self._search_rows: list[tuple[str, str, CatalogEntry]] = []
        if entries:
            self.load_entries(entries)

    def load_entries(self, entries: list[CatalogEntry]) -> None:
        self._entries = {e.app_id: e for e in entries}
        self._search_rows = [
            (e.app_id.lower(), f"{e.name} {e.summary} {e.developer}".lower(), e)
            for e in entries
        ]

    def get(self, app_id: str) -> CatalogEntry:
        if app_id not in self._entries:
            raise BuzzTxError("no_candidate", f"Unknown app id: {app_id}")
        return self._entries[app_id]

    def search(
        self,
        query: str,
        runtime: str | None = None,
        category: str | None = None,
        trust: str | None = None,
        limit: int = 50,
    ) -> list[CatalogEntry]:
        """Run purely local substring search across cached entries (<1s for 50k apps)."""
        q = query.strip().lower()
        matches: list[CatalogEntry] = []
        for app_id_l, blob, entry in self._search_rows:
            if q and q not in app_id_l and q not in blob:
                continue
            if runtime and runtime not in entry.runtimes:
                continue
            if category and entry.category != category:
                continue
            if trust and entry.trust != trust:
                continue
            matches.append(entry)
            if len(matches) >= limit:
                break
        return matches


def validate_artifact_host(url: str, allowed_hosts: tuple[str, ...]) -> None:
    """Enforce per-app publisher host allowlist to stop source confusion (Rev 3 Table 17)."""
    parsed = urlparse(url)
    # Non-network references (Flatpak app IDs, Waydroid package IDs, local paths)
    # have no host to check.
    if parsed.scheme not in ("http", "https"):
        return
    host = (parsed.hostname or "").lower()
    if not allowed_hosts:
        # Fail closed: a network artifact with no declared publisher host could
        # be fetched from anywhere (source confusion).
        raise BuzzTxError(
            "signature_invalid",
            f"Refusing network artifact from {host!r} with no publisher host allowlist",
        )
    if host not in {h.lower() for h in allowed_hosts}:
        raise BuzzTxError(
            "signature_invalid",
            f"Blocked unapproved publisher host {host!r} (allowed: {allowed_hosts})",
        )


from tuf_ed25519 import (  # noqa: E402, F401
    Ed25519CatalogVerifier,
    Ed25519KeyPair,
    build_ed25519_tuf_bundle,
    ed25519_keyid,
    ed25519_sign,
    ed25519_verify,
    generate_ed25519_keypair,
    sign_tuf_ed25519,
    verify_tuf_ed25519,
)
