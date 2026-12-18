"""Application Worlds compatibility matrix generator (Phase F5, Rev 3 §4 / Rev 4 §7.2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from catalog import CatalogEntry, parse_catalog_entry

TIER_ORDER = {
    "Verified": 0,
    "Expected": 1,
    "Limited": 2,
    "Unsupported": 3,
}


def build_compat_rows(
    entries: list[CatalogEntry], ram_mb: int = 2048, hw_virt: bool = False
) -> list[dict[str, Any]]:
    """Build structured compatibility rows with per-machine eligibility notes."""
    rows: list[dict[str, Any]] = []
    ordered = sorted(entries, key=lambda e: (TIER_ORDER.get(e.compatibility_tier, 99), e.name.lower()))
    for entry in ordered:
        worlds = sorted(entry.runtimes.keys())
        eligible: list[str] = []
        blocked: list[str] = []
        for rt_name, artifact in sorted(entry.runtimes.items()):
            min_ram = max(artifact.min_ram_mb, 4096 if rt_name == "vm" else 0)
            if ram_mb < min_ram:
                blocked.append(f"{rt_name} (needs >= {min_ram} MB RAM)")
            elif rt_name == "vm" and not hw_virt:
                blocked.append("vm (needs VT-x/AMD-V)")
            else:
                eligible.append(rt_name)
        rows.append(
            {
                "app_id": entry.app_id,
                "name": entry.name,
                "tier": entry.compatibility_tier,
                "trust": entry.trust,
                "worlds": worlds,
                "eligible_on_machine": eligible,
                "blocked_on_machine": blocked,
            }
        )
    return rows


def load_catalog_directory(catalog_dir: Path) -> list[CatalogEntry]:
    """Load catalog JSON entries from a directory into CatalogEntry records."""
    entries = [
        parse_catalog_entry(json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(catalog_dir.glob("*.json"))
    ]
    return sorted(entries, key=lambda e: e.app_id)


def render_compat_markdown(rows: list[dict[str, Any]], ram_mb: int, hw_virt: bool) -> str:
    """Render the Application Worlds compatibility matrix as a Markdown table."""
    lines = [
        f"# Buzz OS Application Worlds Compatibility Matrix (RAM={ram_mb} MB, hw_virt={hw_virt})",
        "",
        "| App | App ID | Tier | Worlds | Eligible Now | Notes |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for row in rows:
        notes = "; ".join(row["blocked_on_machine"]) if row["blocked_on_machine"] else "ready"
        lines.append(
            f"| {row['name']} | `{row['app_id']}` | **{row['tier']}** | "
            f"{', '.join(row['worlds'])} | {', '.join(row['eligible_on_machine']) or 'none'} | {notes} |"
        )
    return "\n".join(lines) + "\n"
