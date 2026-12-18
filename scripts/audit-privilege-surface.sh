#!/usr/bin/env bash
set -euo pipefail
# Phase F8 Privilege Surface Audit (Rev 4 §5.3): fail release if any unlisted setuid/setgid exists

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PACKAGES_LIST="${ROOT_DIR}/config/packages.list"
TARGET_ROOT="${1:-/tmp/buzz-work/rootfs}"

if [[ ! -d "${TARGET_ROOT}" ]]; then
    echo "[ERROR] Target rootfs directory does not exist: ${TARGET_ROOT}" >&2
    exit 1
fi

mapfile -t FOUND_SUID < <(find "${TARGET_ROOT}" -xdev -type f -perm -4000 2>/dev/null | sed "s|^${TARGET_ROOT}||" | sort)
mapfile -t FOUND_SGID < <(find "${TARGET_ROOT}" -xdev -type f -perm -2000 2>/dev/null | sed "s|^${TARGET_ROOT}||" | sort)

PYTHONPATH="${ROOT_DIR}/buzz-pkg/buzzd" python3 - "${PACKAGES_LIST}" "${FOUND_SUID[*]:-}" "${FOUND_SGID[*]:-}" <<'PY'
from pathlib import Path
import sys

from release_ops import audit_privilege_surface, parse_manifest_section

pkg_list = Path(sys.argv[1])
suid_obs = [p for p in sys.argv[2].split() if p]
sgid_obs = [p for p in sys.argv[3].split() if p]

ok, unexpected = audit_privilege_surface(
    suid_obs,
    parse_manifest_section(pkg_list, "setuid-allowlist"),
    sgid_obs,
    parse_manifest_section(pkg_list, "setgid-allowlist"),
)
print(f"[F-PRIV-AUDIT] checked {len(suid_obs)} setuid + {len(sgid_obs)} setgid binaries")
if not ok:
    print(f"[FAIL] Unlisted privileged binaries found: {unexpected}", file=sys.stderr)
    sys.exit(1)
print("[PASS] Privilege surface matches packages.list allowlist.")
PY
