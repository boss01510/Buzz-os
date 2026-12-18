"""Build the Buzz Store view model from the catalog and installed domains."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from catalog import CatalogEntry
from compat import build_compat_rows

_RUNTIME_ORDER = ("linux", "windows", "android", "vm")
_RUNTIME_LABELS = {
    "linux": "Linux",
    "windows": "Windows",
    "android": "Android",
    "vm": "Windows VM",
}


def _safe_id(app_id: str) -> str:
    return app_id.lower().replace(".", "-")


def _runtime_label(worlds: Iterable[str]) -> str:
    return " · ".join(_RUNTIME_LABELS.get(world, world) for world in worlds) or "none"


def build_store_rows(
    entries: list[CatalogEntry],
    installed_domains: Iterable[str] = (),
    ram_mb: int = 2048,
    hw_virt: bool = False,
) -> list[dict[str, Any]]:
    """Return rows shaped for the QML store delegate (camelCase fields)."""
    installed = {domain.lower() for domain in installed_domains}
    by_id = {entry.app_id: entry for entry in entries}
    rows: list[dict[str, Any]] = []
    for compat in build_compat_rows(entries, ram_mb=ram_mb, hw_virt=hw_virt):
        entry = by_id[compat["app_id"]]
        primary = next(
            (runtime for runtime in _RUNTIME_ORDER if runtime in entry.runtimes),
            next(iter(entry.runtimes), ""),
        )
        artifact = entry.runtimes.get(primary)
        rows.append(
            {
                "appId": entry.app_id,
                "name": entry.name,
                "summary": entry.summary,
                "developer": entry.developer,
                "runtime": _runtime_label(sorted(entry.runtimes)),
                "primaryRuntime": primary,
                "trustTier": entry.trust.capitalize(),
                "compatTier": entry.compatibility_tier,
                "netDefault": artifact.default_network if artifact else "none",
                "minRamMb": max(
                    (runtime.min_ram_mb for runtime in entry.runtimes.values()), default=0
                ),
                "installed": _safe_id(entry.app_id) in installed,
                "eligible": bool(compat["eligible_on_machine"]),
                "blocked": "; ".join(compat["blocked_on_machine"]),
            }
        )
    return rows


def write_store_catalog(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def load_store_catalog(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))
