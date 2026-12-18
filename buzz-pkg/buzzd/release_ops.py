"""Phase F8 release engineering: Canary rollout gate, Key Custody rotation/revocation, and Setuid audit."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from catalog import CatalogVerifier, canonical_json, sign_tuf_role
from state_machine import BuzzTxError


@dataclass(frozen=True)
class CanaryReport:
    slot_version: str
    boot_ok: bool
    net_ok: bool
    app_launch_ok: bool
    error_rate: float
    population_pct: float


@dataclass(frozen=True)
class CanaryDecision:
    action: str  # promote | hold | abort_and_fallback
    reason: str
    max_exposure_pct: float


class CanaryController:
    """Enforces Decision FD7 canary gating (< 1% exposure before promotion)."""

    MAX_CANARY_PCT = 1.0
    MAX_ERROR_RATE = 0.02

    def evaluate(self, report: CanaryReport) -> CanaryDecision:
        if report.population_pct > self.MAX_CANARY_PCT:
            return CanaryDecision(
                action="abort_and_fallback",
                reason=f"canary exposure {report.population_pct:.2f}% exceeds 1.0% gate",
                max_exposure_pct=report.population_pct,
            )
        if not (report.boot_ok and report.net_ok and report.app_launch_ok):
            return CanaryDecision(
                action="abort_and_fallback",
                reason="failed canary health probe (boot/net/app_launch); auto slot fallback",
                max_exposure_pct=report.population_pct,
            )
        if report.error_rate > self.MAX_ERROR_RATE:
            return CanaryDecision(
                action="abort_and_fallback",
                reason=f"canary error rate {report.error_rate:.3f} exceeds {self.MAX_ERROR_RATE:.3f}",
                max_exposure_pct=report.population_pct,
            )
        return CanaryDecision(
            action="promote",
            reason=f"slot {report.slot_version} passed canary gate",
            max_exposure_pct=report.population_pct,
        )


class KeyringCustodian:
    """Models offline M-of-N root custody and stolen intermediate key revocation drill (§8.2)."""

    def __init__(
        self,
        root_key_id: str,
        root_secret: bytes,
        quorum_signers: tuple[str, ...],
        required_quorum: int = 2,
    ) -> None:
        self.root_key_id = root_key_id
        self.root_secret = root_secret
        self.quorum_signers = quorum_signers
        self.required_quorum = required_quorum
        self.root_version = 1
        self.revoked_keys: set[str] = set()
        self.active_intermediates: dict[str, bytes] = {}
        self.ceremony_log: list[str] = []

    def issue_root_bundle(
        self,
        intermediates: dict[str, bytes],
        approvers: tuple[str, ...],
        now: datetime | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        unique_approvers = set(approvers) & set(self.quorum_signers)
        if len(unique_approvers) < self.required_quorum:
            raise BuzzTxError(
                "signature_invalid",
                f"Key ceremony requires {self.required_quorum} hardware token holders",
            )
        self.active_intermediates = {
            k: v for k, v in intermediates.items() if k not in self.revoked_keys
        }
        if not self.active_intermediates:
            raise BuzzTxError("signature_invalid", "No unrevoked intermediate signing keys")

        clock = now or datetime.now(timezone.utc)
        future = (clock + timedelta(days=30)).isoformat()
        signer_id, signer_secret = next(iter(sorted(self.active_intermediates.items())))

        targets = sign_tuf_role(
            {"role": "targets", "version": self.root_version, "expires": future, "targets": {}},
            signer_secret,
            signer_id,
        )
        snapshot = sign_tuf_role(
            {
                "role": "snapshot",
                "version": self.root_version,
                "expires": future,
                "meta": {
                    "targets": {
                        "version": self.root_version,
                        "hashes": {"sha256": __import__("hashlib").sha256(canonical_json(targets)).hexdigest()},
                    }
                },
            },
            signer_secret,
            signer_id,
        )
        timestamp = sign_tuf_role(
            {
                "role": "timestamp",
                "version": self.root_version,
                "expires": (clock + timedelta(days=1)).isoformat(),
                "meta": {
                    "snapshot": {
                        "version": self.root_version,
                        "hashes": {"sha256": __import__("hashlib").sha256(canonical_json(snapshot)).hexdigest()},
                    }
                },
            },
            signer_secret,
            signer_id,
        )
        root = sign_tuf_role(
            {
                "role": "root",
                "version": self.root_version,
                "expires": future,
                "keys": {k: {"hex": v.hex()} for k, v in self.active_intermediates.items()},
                "revoked": sorted(self.revoked_keys),
            },
            self.root_secret,
            self.root_key_id,
        )
        self.ceremony_log.append(
            f"root v{self.root_version} signed by {sorted(unique_approvers)} active={sorted(self.active_intermediates)}"
        )
        return root, timestamp, snapshot, targets

    def revoke_and_rotate(
        self,
        compromised_key_id: str,
        new_key_id: str,
        new_secret: bytes,
        approvers: tuple[str, ...],
        now: datetime | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        self.revoked_keys.add(compromised_key_id)
        self.active_intermediates.pop(compromised_key_id, None)
        self.active_intermediates[new_key_id] = new_secret
        self.root_version += 1
        return self.issue_root_bundle(self.active_intermediates, approvers, now=now)

    def verifier(self) -> CatalogVerifier:
        return CatalogVerifier(
            {self.root_key_id: self.root_secret},
            min_versions={
                "root": self.root_version,
                "timestamp": self.root_version,
                "snapshot": self.root_version,
                "targets": self.root_version,
            },
        )


def parse_manifest_section(packages_list: Path, section_name: str) -> set[str]:
    """Read an INI-like section ([setuid-allowlist], [setgid-allowlist]) from packages.list."""
    entries: set[str] = set()
    active = False
    for raw in packages_list.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            active = line[1:-1] == section_name
            continue
        if active:
            entries.add(line)
    return entries


def audit_privilege_surface(
    observed_setuid: list[str],
    allowlist_setuid: set[str],
    observed_setgid: list[str] | None = None,
    allowlist_setgid: set[str] | None = None,
) -> tuple[bool, list[str]]:
    """Fail closed if any unlisted setuid/setgid binary appears on the built image."""
    unexpected: list[str] = []
    for path in sorted(set(observed_setuid)):
        norm = "/" + path.lstrip("/")
        if norm not in allowlist_setuid:
            unexpected.append(f"setuid:{norm}")
    if observed_setgid is not None and allowlist_setgid is not None:
        for path in sorted(set(observed_setgid)):
            norm = "/" + path.lstrip("/")
            if norm not in allowlist_setgid:
                unexpected.append(f"setgid:{norm}")
    return len(unexpected) == 0, unexpected
