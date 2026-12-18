#!/usr/bin/env bash
set -euo pipefail

# Stage and build all Buzz OS Debian binary packages (.deb) under build/debs/.
# Uses dpkg-buildpackage if debhelper is available, otherwise builds standard
# dpkg-deb binary archives directly from packages/<pkg>/debian/{control,install}.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
OUT_DIR="${1:-${ROOT_DIR}/build/debs}"
STAGE_DIR="$(mktemp -d "${ROOT_DIR}/build/deb-stage.XXXXXX")"
trap 'rm -rf "${STAGE_DIR}"' EXIT

mkdir -p "${OUT_DIR}"

python3 - "${ROOT_DIR}" "${STAGE_DIR}" "${OUT_DIR}" <<'PY'
import glob
import os
from pathlib import Path
import shutil
import subprocess
import sys

root_dir = Path(sys.argv[1])
stage_root = Path(sys.argv[2])
out_dir = Path(sys.argv[3])
packages_dir = root_dir / "packages"

pkgs = sorted(p.parent.parent for p in packages_dir.glob("*/debian/control"))
if not pkgs:
    raise SystemExit("No Debian packages found under packages/")

for pkg_dir in pkgs:
    name = pkg_dir.name
    ctrl = (pkg_dir / "debian" / "control").read_text(encoding="utf-8")
    changelog = (pkg_dir / "debian" / "changelog").read_text(encoding="utf-8")
    first = changelog.splitlines()[0]
    version = first.split("(", 1)[1].split(")", 1)[0]

    fields = {}
    for line in ctrl.splitlines():
        if ":" in line and not line[0].isspace():
            k, v = line.split(":", 1)
            fields[k.strip()] = v.strip()

    arch = fields.get("Architecture", "all")
    depends = ", ".join(
        d.strip()
        for d in fields.get("Depends", "").split(",")
        if d.strip() and "${" not in d
    )
    desc_lines = []
    in_desc = False
    for line in ctrl.splitlines():
        if line.startswith("Description:"):
            desc_lines.append(line.split(":", 1)[1].strip())
            in_desc = True
        elif in_desc and line.startswith(" "):
            desc_lines.append(line)
        elif in_desc:
            break

    deb_root = stage_root / name
    (deb_root / "DEBIAN").mkdir(parents=True, exist_ok=True)

    install_file = pkg_dir / "debian" / "install"
    if install_file.is_file():
        for raw in install_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            src_glob, dest_rel = line.split(None, 1)
            dest_dir = deb_root / dest_rel.lstrip("/")
            dest_dir.mkdir(parents=True, exist_ok=True)

            matches = sorted(glob.glob(str(pkg_dir / src_glob)))
            if not matches:
                matches = sorted(glob.glob(str(root_dir / src_glob)))
            if not matches:
                raise SystemExit(f"[{name}] Missing install source pattern: {src_glob}")
            for match in matches:
                src = Path(match)
                if src.is_dir():
                    shutil.copytree(src, dest_dir / src.name, dirs_exist_ok=True)
                else:
                    shutil.copy2(src, dest_dir / src.name)

    ctrl_lines = [
        f"Package: {name}",
        f"Version: {version}",
        f"Section: {fields.get('Section', 'misc')}",
        f"Priority: {fields.get('Priority', 'optional')}",
        f"Architecture: {arch}",
        f"Maintainer: {fields.get('Maintainer', 'Buzz OS Project <maintainers@buzz-os.example>')}",
    ]
    if depends:
        ctrl_lines.append(f"Depends: {depends}")
    ctrl_lines.append("Description: " + "\n".join(desc_lines))
    (deb_root / "DEBIAN" / "control").write_text("\n".join(ctrl_lines) + "\n", encoding="utf-8")

    out_deb = out_dir / f"{name}_{version}_{arch}.deb"
    subprocess.run(
        ["dpkg-deb", "--root-owner-group", "--build", str(deb_root), str(out_deb)],
        check=True,
        capture_output=True,
        text=True,
    )
    print(f"[build-debs] Built {out_deb.name}")
PY
