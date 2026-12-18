"""Shared download engine with mirror failover, host allowlist, cache, and SHA-256 checks."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
from typing import Callable

from catalog import validate_artifact_host
from state_machine import BuzzTxError


@dataclass(frozen=True)
class DownloadPlan:
    app_id: str
    urls: tuple[str, ...]
    expected_sha256: str
    allowed_hosts: tuple[str, ...] = ()
    offline_only: bool = False


Fetcher = Callable[[str, Path], bytes]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Hash a file incrementally so multi-GB artifacts never load into RAM."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


class DownloadEngine:
    """Single download, mirror-failover, cache, and verification pipeline for all backends."""

    def __init__(self, cache_dir: Path, fetcher: Fetcher | None = None) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.fetcher = fetcher

    def _cache_path(self, expected_sha256: str) -> Path:
        return self.cache_dir / f"{expected_sha256}.artifact"

    def fetch_and_verify(self, plan: DownloadPlan) -> Path:
        """Return verified local artifact path from cache or mirrors."""
        if not plan.expected_sha256:
            raise BuzzTxError("signature_invalid", "Artifact digest missing from catalog")

        cached = self._cache_path(plan.expected_sha256)
        if cached.exists() and _sha256_file(cached) == plan.expected_sha256:
            return cached

        if plan.offline_only:
            raise BuzzTxError("network", "Offline mode active and artifact is not cached")
        if not plan.urls or self.fetcher is None:
            raise BuzzTxError("network", "No mirror URLs or fetcher available")

        last_err: BuzzTxError | None = None
        for url in plan.urls:
            validate_artifact_host(url, plan.allowed_hosts)
            part = self.cache_dir / f".{plan.expected_sha256}.part"
            try:
                payload = self.fetcher(url, part)
            except OSError as exc:
                part.unlink(missing_ok=True)
                last_err = BuzzTxError("network", f"Mirror failed ({url}): {exc}")
                continue

            digest = _sha256_bytes(payload)
            if digest != plan.expected_sha256:
                # Rev 3 Table 16: hash_mismatch retried once, then treated as signature failure
                try:
                    retry_payload = self.fetcher(url, part)
                except OSError as exc:
                    part.unlink(missing_ok=True)
                    last_err = BuzzTxError("network", f"Retry failed ({url}): {exc}")
                    continue
                if _sha256_bytes(retry_payload) != plan.expected_sha256:
                    part.unlink(missing_ok=True)
                    raise BuzzTxError(
                        "signature_invalid",
                        f"Repeated hash mismatch from {url}",
                    )
                payload = retry_payload

            # Promote the verified payload atomically; never leave a partial file
            # behind under the cache key.
            if part.exists() and _sha256_file(part) == plan.expected_sha256:
                os.replace(part, cached)
            else:
                tmp = self.cache_dir / f".{plan.expected_sha256}.tmp"
                tmp.write_bytes(payload)
                os.replace(tmp, cached)
                part.unlink(missing_ok=True)
            return cached

        raise last_err or BuzzTxError("network", "All mirrors exhausted")
