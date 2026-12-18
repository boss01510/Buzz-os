"""Phase F5 tests for Three Application Worlds (Wine, Waydroid, Windows VM) and compat matrix."""

from __future__ import annotations

import hashlib
import importlib.util
from importlib.machinery import SourceFileLoader
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))
sys.path.insert(0, str(ROOT / "buzz-pkg" / "backends"))

from base import MachineFacts  # noqa: E402
from catalog import CatalogEntry, RuntimeArtifact  # noqa: E402
from compat import build_compat_rows, load_catalog_directory, render_compat_markdown  # noqa: E402
from download import DownloadEngine  # noqa: E402
from registry import build_backend_registry  # noqa: E402
from state_machine import BuzzTxError  # noqa: E402

_BUZZ_PATH = ROOT / "buzz-pkg" / "buzz"
_LOADER = SourceFileLoader("buzz_cli_p5", str(_BUZZ_PATH))
_SPEC = importlib.util.spec_from_loader("buzz_cli_p5", _LOADER)
assert _SPEC is not None and _SPEC.loader is not None
buzz_cli = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(buzz_cli)


class TestPhase5Runtimes(unittest.TestCase):
    def test_wine_wrapper_offline_default_dxvk_and_allow_net(self) -> None:
        wrapper = ROOT / "runtimes" / "wine-wrapper.sh"
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "pfx"
            runtime_dir = Path(tmp) / "runtime"
            runtime_dir.mkdir()
            offline = subprocess.run(
                ["bash", str(wrapper), "--dry-run", "--dxvk", str(prefix), "/app/vlc.exe"],
                env={
                    **os.environ,
                    "XDG_RUNTIME_DIR": str(runtime_dir),
                    "WAYLAND_DISPLAY": "wayland-0",
                },
                capture_output=True,
                text=True,
                check=True,
            )
            offline_tokens = shlex.split(offline.stdout)
            self.assertIn("--unshare-net", offline_tokens)
            self.assertIn("usr/bin", offline_tokens)
            # GUI/audio sockets are reachable inside the sandbox.
            self.assertIn("--bind", offline_tokens)
            self.assertIn(str(runtime_dir), offline_tokens)
            self.assertIn("WAYLAND_DISPLAY=wayland-0", offline_tokens)
            self.assertIn(f"HOME={prefix}", offline_tokens)
            self.assertTrue(any("wineboot" in tok for tok in offline_tokens))
            self.assertTrue(any("dxgi,d3d9,d3d10core,d3d11" in tok for tok in offline_tokens))
            self.assertIn(f"WINEPREFIX={prefix}", offline_tokens)

            online = subprocess.run(
                ["bash", str(wrapper), "--dry-run", "--allow-net", str(prefix), "/app/steam.exe"],
                capture_output=True,
                text=True,
                check=True,
            )
            online_tokens = shlex.split(online.stdout)
            self.assertIn("--share-net", online_tokens)
            self.assertNotIn("--unshare-net", online_tokens)

    def test_waydroid_setup_gates_wayland_binder_and_stack(self) -> None:
        script = ROOT / "runtimes" / "waydroid-setup.sh"
        with tempfile.TemporaryDirectory() as tmp:
            fake_binder = Path(tmp) / "binder"
            fake_binder.touch()

            no_wayland = subprocess.run(
                ["bash", str(script), "--dry-run"],
                env={**os.environ, "BUZZ_WAYLAND_OVERRIDE": "x11", "BUZZ_BINDER_DEV": str(fake_binder)},
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(no_wayland.returncode, 0)
            self.assertIn("Wayland", no_wayland.stderr)

            no_binder = subprocess.run(
                ["bash", str(script), "--dry-run"],
                env={
                    **os.environ,
                    "BUZZ_WAYLAND_OVERRIDE": "wayland",
                    "BUZZ_BINDER_DEV": str(Path(tmp) / "missing-binder"),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(no_binder.returncode, 0)
            self.assertIn("binder", no_binder.stderr.lower())

            fdroid_ok = subprocess.run(
                ["bash", str(script), "--dry-run", "--fdroid", "--launch", "org.videolan.vlc"],
                env={**os.environ, "BUZZ_WAYLAND_OVERRIDE": "wayland", "BUZZ_BINDER_DEV": str(fake_binder)},
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("waydroid app launch org.videolan.vlc", fdroid_ok.stdout)
            self.assertIn("mem_cap=600M", fdroid_ok.stdout)
            # Default network class is offline: everything from the bridge drops.
            self.assertIn('iifname "waydroid0" drop', fdroid_ok.stdout)

            web_ok = subprocess.run(
                ["bash", str(script), "--dry-run", "--network", "web", "--launch", "org.videolan.vlc"],
                env={**os.environ, "BUZZ_WAYLAND_OVERRIDE": "wayland", "BUZZ_BINDER_DEV": str(fake_binder)},
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn('tcp dport { 53, 80, 443 }', web_ok.stdout)
            self.assertIn('iifname "waydroid0" drop', web_ok.stdout)

            microg_init = subprocess.run(
                ["bash", str(script), "--dry-run", "--microg", "--init"],
                env={**os.environ, "BUZZ_WAYLAND_OVERRIDE": "wayland", "BUZZ_BINDER_DEV": str(fake_binder)},
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("MicroG opt-in", microg_init.stderr)
            self.assertIn("waydroid init -s GAPPS", microg_init.stdout)

    def test_win_vm_launch_ram_floors_and_16_9_sdl(self) -> None:
        script = ROOT / "runtimes" / "win-vm-launch.sh"
        too_small = subprocess.run(
            ["bash", str(script), "--dry-run", "/var/lib/buzz/win11.qcow2"],
            env={**os.environ, "BUZZ_HOST_RAM_MB": "2048"},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(too_small.returncode, 0)
        self.assertIn("2 GB floor", too_small.stderr)

        four_gb = subprocess.run(
            ["bash", str(script), "--dry-run", "/var/lib/buzz/win11.qcow2"],
            env={**os.environ, "BUZZ_HOST_RAM_MB": "4096"},
            capture_output=True,
            text=True,
            check=True,
        )
        four_gb_tokens = shlex.split(four_gb.stdout)
        self.assertIn("1800", four_gb_tokens)
        self.assertIn("virtio-vga,xres=1280,yres=720", four_gb_tokens)
        self.assertIn("sdl", four_gb_tokens)
        # FD3: offline by default, so no netdev is configured at all.
        self.assertIn("-nic", four_gb_tokens)
        self.assertIn("none", four_gb_tokens)
        self.assertNotIn("user,id=net0", four_gb_tokens)

        net_ok = subprocess.run(
            ["bash", str(script), "--dry-run", "--allow-net", "/var/lib/buzz/win11.qcow2"],
            env={**os.environ, "BUZZ_HOST_RAM_MB": "4096"},
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("user,id=net0", shlex.split(net_ok.stdout))

        uefi = subprocess.run(
            ["bash", str(script), "--dry-run", "--uefi", "/var/lib/buzz/win11.qcow2"],
            env={**os.environ, "BUZZ_HOST_RAM_MB": "4096"},
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn(
            "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
            shlex.split(uefi.stdout),
        )

        virtio_sb = subprocess.run(
            [
                "bash",
                str(script),
                "--dry-run",
                "--secure-boot",
                "--iso",
                "/tmp/win11.iso",
                "--virtio-iso",
                "/tmp/virtio-win.iso",
                "--tpm-sock",
                "/tmp/swtpm.sock",
                "/var/lib/buzz/win11.qcow2",
            ],
            env={**os.environ, "BUZZ_HOST_RAM_MB": "8192"},
            capture_output=True,
            text=True,
            check=True,
        )
        vs_tokens = shlex.split(virtio_sb.stdout)
        self.assertIn("4096", vs_tokens)
        self.assertIn("file=/tmp/win11.iso,media=cdrom,index=0,readonly=on", vs_tokens)
        self.assertIn("file=/tmp/virtio-win.iso,media=cdrom,index=1,readonly=on", vs_tokens)
        self.assertIn("tpm-tis,tpmdev=tpm0", vs_tokens)
        self.assertIn("Microsoft Windows license", virtio_sb.stderr)

    def test_world_backends_materialize_launchers_and_vm_gate(self) -> None:
        payload = b"installer-bytes"
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            engine = DownloadEngine(cache, fetcher=lambda _u, _p: payload)
            backends = build_backend_registry(engine, root / "install")
            artifact_file = root / "pkg.bin"
            artifact_file.write_bytes(payload)

            entry = CatalogEntry(
                app_id="org.videolan.vlc",
                name="VLC",
                summary="Media",
                developer="VideoLAN",
                trust="verified",
                category="AudioVideo",
                compatibility_tier="Verified",
                runtimes={
                    "windows": RuntimeArtifact("windows", "proton", "https://example.org/vlc.exe", sha256=digest),
                    "android": RuntimeArtifact("android", "fdroid", "org.videolan.vlc", sha256=digest),
                    "vm": RuntimeArtifact("vm", "installer", "https://example.org/vlc.exe", sha256=digest, min_ram_mb=4096),
                },
            )

            wine_res = backends["windows"].install(entry, artifact_file)
            wine_meta = json.loads((root / "install" / "windows" / "org-videolan-vlc" / "launch.json").read_text())
            self.assertEqual(wine_meta["network_class"], "none")
            self.assertEqual(wine_meta["memory_cap"], "450M")
            self.assertIn("--dxvk", wine_meta["command"])
            self.assertTrue(any(f.endswith("launch.sh") for f in wine_res.created_files))

            and_res = backends["android"].install(entry, artifact_file)
            and_meta = json.loads((root / "install" / "android" / "org-videolan-vlc" / "launch.json").read_text())
            self.assertEqual(and_meta["memory_cap"], "600M")
            self.assertIn("--fdroid", and_meta["command"])
            self.assertEqual(
                and_meta["command"][and_meta["command"].index("--network") + 1], "none"
            )
            self.assertTrue(any(f.endswith("launch.sh") for f in and_res.created_files))

            # A network grant reaches the Waydroid policy, not just the metadata.
            backends["android"].install(entry, artifact_file, grants={"network": "web"})
            and_web = json.loads(
                (root / "install" / "android" / "org-videolan-vlc" / "launch.json").read_text()
            )
            self.assertEqual(
                and_web["command"][and_web["command"].index("--network") + 1], "web"
            )

            with self.assertRaises(BuzzTxError):
                backends["vm"].resolve(entry, MachineFacts(ram_mb=2048, hw_virt=True))
            backends["vm"].resolve(entry, MachineFacts(ram_mb=4096, hw_virt=True))
            backends["vm"].install(entry, artifact_file)
            vm_meta = json.loads((root / "install" / "vm" / "org-videolan-vlc" / "launch.json").read_text())
            self.assertEqual(vm_meta["memory_cap"], "1800M")
            self.assertTrue(any("win-vm-launch.sh" in c for c in vm_meta["command"]))

    def test_compatibility_matrix_generator_and_cli(self) -> None:
        entries = load_catalog_directory(ROOT / "catalog" / "entries")
        rows_2g = build_compat_rows(entries, ram_mb=2048, hw_virt=False)
        tiers = {r["tier"] for r in rows_2g}
        self.assertIn("Verified", tiers)
        self.assertIn("Expected", tiers)
        self.assertIn("Unsupported", tiers)

        valorant = next(r for r in rows_2g if r["app_id"] == "com.riotgames.valorant")
        self.assertIn("vm (needs >= 4096 MB RAM)", valorant["blocked_on_machine"])

        md = render_compat_markdown(rows_2g, ram_mb=2048, hw_virt=False)
        self.assertIn("Buzz OS Application Worlds Compatibility Matrix", md)
        self.assertEqual(buzz_cli.main(["compat", "--ram", "4096", "--hw-virt"]), 0)


if __name__ == "__main__":
    unittest.main()
