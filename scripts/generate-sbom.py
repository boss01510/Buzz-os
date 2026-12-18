#!/usr/bin/env python3
"""Generate a deterministic CycloneDX 1.5 JSON SBOM for Buzz OS Fortress Edition."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import uuid


def parse_packages_list(path: Path) -> list[str]:
    """Extract declared Debian package names from config/packages.list."""
    packages: list[str] = []
    in_pkgs = True
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_pkgs = line in ("[packages]", "[desktop]", "[fortress]", "[security]")
            continue
        if in_pkgs and not line.startswith("/"):
            packages.append(line.split()[0])
    return sorted(set(packages))


def read_dpkg_status(status_file: Path) -> list[tuple[str, str, str]]:
    """Parse /var/lib/dpkg/status into sorted (name, version, arch) tuples."""
    if not status_file.is_file():
        return []
    records: list[tuple[str, str, str]] = []
    cur: dict[str, str] = {}
    for line in status_file.read_text(encoding="utf-8", errors="replace").splitlines() + [""]:
        if not line.strip():
            status = cur.get("Status", "")
            if "installed" in status and "Package" in cur and "Version" in cur:
                records.append((cur["Package"], cur["Version"], cur.get("Architecture", "amd64")))
            cur = {}
            continue
        if not line[0].isspace() and ":" in line:
            key, val = line.split(":", 1)
            cur[key.strip()] = val.strip()
    return sorted(set(records))


def read_buzz_packages(packages_dir: Path) -> list[tuple[str, str]]:
    """Discover native Buzz OS Debian source packages under packages/*/debian/control."""
    found: list[tuple[str, str]] = []
    for ctrl in sorted(packages_dir.glob("*/debian/control")):
        pkg = ctrl.parent.parent.name
        ver = "26.04.0-1"
        changelog = ctrl.with_name("changelog")
        if changelog.is_file():
            first = changelog.read_text(encoding="utf-8").splitlines()[0]
            if "(" in first and ")" in first:
                ver = first.split("(", 1)[1].split(")", 1)[0]
        found.append((pkg, ver))
    return found


def build_cyclonedx_sbom(
    root_dir: Path,
    dpkg_status: Path | None = None,
    version: str = "26.04-fortress",
    timestamp: str | None = None,
) -> dict[str, object]:
    components: list[dict[str, object]] = []

    for pkg, ver in read_buzz_packages(root_dir / "packages"):
        components.append(
            {
                "type": "application",
                "bom-ref": f"pkg:deb/buzzos/{pkg}@{ver}",
                "name": pkg,
                "version": ver,
                "purl": f"pkg:deb/buzzos/{pkg}@{ver}?distro=ubuntu-26.04",
            }
        )

    installed = read_dpkg_status(dpkg_status) if dpkg_status else []
    if installed:
        for pkg, ver, arch in installed:
            components.append(
                {
                    "type": "operating-system",
                    "bom-ref": f"pkg:deb/ubuntu/{pkg}@{ver}?arch={arch}",
                    "name": pkg,
                    "version": ver,
                    "purl": f"pkg:deb/ubuntu/{pkg}@{ver}?arch={arch}",
                }
            )
    else:
        for pkg in parse_packages_list(root_dir / "config" / "packages.list"):
            components.append(
                {
                    "type": "operating-system",
                    "bom-ref": f"pkg:deb/ubuntu/{pkg}?distro=resolute",
                    "name": pkg,
                    "version": "pinned-resolute",
                    "purl": f"pkg:deb/ubuntu/{pkg}?distro=resolute",
                }
            )

    digest = hashlib.sha256(json.dumps(components, sort_keys=True).encode()).hexdigest()
    serial_uuid = str(uuid.UUID(digest[:32]))
    ts = timestamp or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{serial_uuid}",
        "version": 1,
        "metadata": {
            "timestamp": ts,
            "component": {
                "type": "operating-system",
                "name": "buzz-os-fortress",
                "version": version,
            },
        },
        "components": components,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--dpkg-status", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--timestamp", default="2026-12-16T00:00:00Z")
    args = parser.parse_args()

    out = args.output or (args.root / "build" / "buzz-os-sbom.cdx.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    sbom = build_cyclonedx_sbom(args.root, args.dpkg_status, timestamp=args.timestamp)
    out.write_text(json.dumps(sbom, indent=2) + "\n", encoding="utf-8")
    print(f"[sbom] Wrote {len(sbom['components'])} CycloneDX components to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
