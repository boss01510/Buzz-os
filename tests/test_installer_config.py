"""Consistency checks for the Calamares installer configuration."""

from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CALAMARES = ROOT / "packages" / "buzz-os-installer-settings" / "calamares"


def _read(rel: str) -> str:
    return (CALAMARES / rel).read_text(encoding="utf-8")


def _value(text: str, key: str) -> str | None:
    match = re.search(rf"^\s*{re.escape(key)}:\s*(\S+)", text, re.MULTILINE)
    return match.group(1).strip('"') if match else None


def _list_after(text: str, key: str) -> list[str]:
    match = re.search(rf"^\s*{key}:\s*\n((?:\s*-\s*\S+\s*\n?)+)", text, re.MULTILINE)
    if not match:
        return []
    return re.findall(r"-\s*(\S+)", match.group(1))


class TestInstallerConfig(unittest.TestCase):
    def test_welcome_requirements_match_disk_and_ram_floors(self) -> None:
        text = _read("modules/welcome.conf")
        floor_gb = int(
            re.search(r'DISK_FLOOR_GB="(\d+)"', (ROOT / "config" / "os.env").read_text()).group(1)
        )
        self.assertGreaterEqual(int(_value(text, "requiredStorage")), floor_gb)
        self.assertGreaterEqual(float(_value(text, "requiredRam")), 2.0)
        self.assertIn("storage", _list_after(text, "required"))
        self.assertIn("ram", _list_after(text, "required"))

    def test_encrypted_btrfs_install_layout(self) -> None:
        partition = _read("modules/partition.conf")
        self.assertEqual(_value(partition, "luksGeneration"), "luks2")
        self.assertEqual(_value(partition, "enableLuksAutomatedPartitioning"), "true")
        self.assertEqual(_value(partition, "initialSwapChoice"), "none")
        # Subvolumes belong to mount.conf only.
        self.assertNotIn("btrfsSubvolumes", partition)

        mount = _read("modules/mount.conf")
        for subvolume in ("/@", "/@var", "/@home", "/@domains", "/@snapshots"):
            self.assertIn(f'subvolume: "{subvolume}"', mount)

    def test_user_password_policy_is_not_weak(self) -> None:
        users = _read("modules/users.conf")
        self.assertGreaterEqual(int(_value(users, "minLength")), 8)
        self.assertEqual(_value(users, "allowWeakPasswords"), "false")
        self.assertEqual(_value(users, "allowWeakPasswordsDefault"), "false")

    def test_live_unpack_source_and_branding(self) -> None:
        unpack = _read("modules/unpackfs.conf")
        self.assertIn("/cdrom/casper/filesystem.squashfs", unpack)
        settings = _read("settings.conf")
        self.assertIn("branding: buzz-os", settings)
        self.assertTrue((CALAMARES / "branding" / "buzz-os" / "branding.desc").is_file())

    def test_exec_sequence_rebuilds_boot_artifacts(self) -> None:
        settings = _read("settings.conf")
        exec_block = settings.split("- exec:", 1)[1].split("- show:", 1)[0]
        order = re.findall(r"^\s*-\s*(\w+)", exec_block, re.MULTILINE)
        for module in ("bootloader", "luksbootkeyfile", "initramfs", "shellprocess", "umount"):
            self.assertIn(module, order)
        self.assertLess(order.index("bootloader"), order.index("luksbootkeyfile"))
        self.assertLess(order.index("luksbootkeyfile"), order.index("initramfs"))
        self.assertLess(order.index("initramfs"), order.index("shellprocess"))
        self.assertLess(order.index("shellprocess"), order.index("umount"))
        shellproc = _read("modules/shellprocess.conf")
        self.assertIn("buzz-calamares-fortress", shellproc)

    def test_fstab_uses_btrfs_compression(self) -> None:
        fstab = _read("modules/fstab.conf")
        self.assertIn("compress=zstd", fstab)

    def test_fortress_disk_installer_dry_run_and_calamares_finalizer(self) -> None:
        import subprocess
        import tempfile

        res = subprocess.run(
            [
                "bash",
                str(ROOT / "scripts" / "install-fortress-disk.sh"),
                "--device", "/dev/vda",
                "--root-img", "/tmp/root.erofs",
                "--verity-img", "/tmp/verity.img",
                "--esp-tar", "/tmp/esp.tar",
                "--luks-key-file", "/tmp/luks.key",
                "--dry-run",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertIn("buzz-root-a=6G", res.stdout)
        self.assertIn("buzz-state=rest", res.stdout)

        with tempfile.TemporaryDirectory() as td:
            target = Path(td)
            fin = subprocess.run(
                [
                    "bash",
                    str(ROOT / "scripts" / "buzz-calamares-fortress.sh"),
                    "--root", str(target),
                    "--fortress-mounts",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(fin.returncode, 0, msg=fin.stderr)
            self.assertIn("PARTLABEL=buzz-state", (target / "etc" / "crypttab").read_text(encoding="utf-8"))
            self.assertIn("subvol=@domains", (target / "etc" / "fstab").read_text(encoding="utf-8"))
            self.assertTrue((target / "var" / "lib" / "buzz" / "slots.json").is_file())
            self.assertTrue((target / ".snapshots").is_dir())
            self.assertTrue((target / "boot" / "efi").is_dir())


if __name__ == "__main__":
    unittest.main()
