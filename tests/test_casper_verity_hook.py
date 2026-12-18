"""Tests for the live ISO casper dm-verity initramfs-tools hook."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "config" / "initramfs-tools" / "hooks" / "buzz-verity"

CASPER_ANCHOR = (
    '                    mount -t "${fstype}" -o ro,noatime "${backdev}" '
    '"${croot}${imagename}" || panic "Can not mount $backdev ($image) on '
    '${croot}${imagename}" && rofsstring="${croot}${imagename}=${roopt}:'
    '${rofsstring}" && rofslist="${croot}${imagename} ${rofslist}"'
)


def _setup_mock_initramfs_env(tmp: Path, casper_body: str | None) -> tuple[Path, dict[str, str]]:
    """Create a minimal mock initramfs-tools tree + hook-functions stub."""
    hook_funcs = tmp / "usr" / "share" / "initramfs-tools" / "hook-functions"
    hook_funcs.parent.mkdir(parents=True, exist_ok=True)
    hook_funcs.write_text(
        "manual_add_modules() { :; }\ncopy_exec() { :; }\n",
        encoding="utf-8",
    )

    destdir = tmp / "dest"
    (destdir / "scripts").mkdir(parents=True, exist_ok=True)
    if casper_body is not None:
        (destdir / "scripts" / "casper").write_text(casper_body, encoding="utf-8")

    # Copy hook into temp root and point hook-functions to our mock.
    hook_copy = tmp / "buzz-verity"
    hook_src = HOOK.read_text(encoding="utf-8").replace(
        "/usr/share/initramfs-tools/hook-functions",
        str(hook_funcs),
    ).replace(
        "copy_exec /usr/bin/mount",
        "copy_exec /bin/sh",
    ).replace(
        "/usr/sbin/veritysetup",
        "/nonexistent-veritysetup",
    )
    hook_copy.write_text(hook_src, encoding="utf-8")
    hook_copy.chmod(0o755)

    env = os.environ.copy()
    env["DESTDIR"] = str(destdir)
    return hook_copy, env


class TestCasperVerityHook(unittest.TestCase):
    def test_hook_patches_casper_mount_when_anchor_present(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            casper_body = (
                "setup_overlay() {\n"
                "                elif [ -f \"${image}\" ]; then\n"
                "                    backdev=$(get_backing_device \"$image\")\n"
                f"{CASPER_ANCHOR}\n"
                "                fi\n"
                "}\n"
            )
            hook_copy, env = _setup_mock_initramfs_env(tmp, casper_body)
            res = subprocess.run([str(hook_copy)], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, msg=res.stderr)

            patched = (tmp / "dest" / "scripts" / "casper").read_text(encoding="utf-8")
            self.assertNotIn(CASPER_ANCHOR, patched)
            self.assertIn('/usr/bin/mount -t "${fstype}"', patched)
            self.assertIn("verity.hashdevice=${buzz_hashdev}", patched)
            self.assertIn("verity.roothash=${buzz_roothash}", patched)
            self.assertIn("verity.oncorruption=panic", patched)
            self.assertIn("Buzz OS dm-verity requires roothash= kernel parameter", patched)

    def test_hook_fails_build_when_anchor_line_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            hook_copy, env = _setup_mock_initramfs_env(
                tmp, "setup_overlay() {\n  mount -t squashfs /dev/loop0 /rofs\n}\n"
            )
            res = subprocess.run([str(hook_copy)], env=env, capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("anchor line not found", res.stderr)

    def test_hook_fails_build_when_casper_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            hook_copy, env = _setup_mock_initramfs_env(tmp, None)
            res = subprocess.run([str(hook_copy)], env=env, capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("not found", res.stderr)

    def test_build_scripts_wire_hook_and_roothash_cmdline(self) -> None:
        customize = (ROOT / "scripts" / "02-customize.sh").read_text(encoding="utf-8")
        self.assertIn("config/initramfs-tools/hooks/buzz-verity", customize)
        self.assertIn("update-initramfs -u", customize)

        build_iso = (ROOT / "scripts" / "03-build-iso.sh").read_text(encoding="utf-8")
        self.assertIn("roothash=${ROOT_HASH}", build_iso)
        self.assertIn("veritysetup format", build_iso)


if __name__ == "__main__":
    unittest.main()
