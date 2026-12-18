"""The six Fortress runtime backends: apt, flatpak, appimage, android, windows, vm."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shlex

from base import BaseManagedBackend, InstallResult, MachineFacts
from catalog import CatalogEntry, RuntimeArtifact
from download import DownloadEngine
from state_machine import BuzzTxError

DEFAULT_RUNTIMES_LIBEXEC = Path("/usr/local/libexec/buzz-runtimes")


def _runtimes_dir() -> Path:
    override = os.environ.get("BUZZ_RUNTIMES_DIR")
    return Path(override) if override else DEFAULT_RUNTIMES_LIBEXEC


class _WorldLauncherBackend(BaseManagedBackend):
    """Shared launcher-script materializer for Wine, Android, and VM domains."""

    def build_launch_command(
        self,
        entry: CatalogEntry,
        dom_dir: Path,
        net_class: str,
        grants: dict[str, str] | None = None,
    ) -> list[str]:
        raise NotImplementedError

    def _world_subdir(self) -> str:
        return "workspace"

    def _memory_cap(self) -> str:
        return "512M"

    def install(
        self,
        entry: CatalogEntry,
        artifact_path: Path,
        grants: dict[str, str] | None = None,
    ) -> InstallResult:
        result = super().install(entry, artifact_path, grants)
        dom_dir = self.install_root / result.entry.domain_name
        sub_dir = dom_dir / self._world_subdir()
        sub_dir.mkdir(parents=True, exist_ok=True)

        cmd = self.build_launch_command(entry, dom_dir, result.entry.network_class, grants)
        launch_json = dom_dir / "launch.json"
        launch_sh = dom_dir / "launch.sh"
        launch_json.write_text(
            json.dumps(
                {
                    "app_id": entry.app_id,
                    "runtime": self.name,
                    "domain_name": result.entry.domain_name,
                    "network_class": result.entry.network_class,
                    "memory_cap": self._memory_cap(),
                    "command": cmd,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        launch_sh.write_text(
            "#!/usr/bin/env bash\nset -euo pipefail\nexec "
            + " ".join(shlex.quote(arg) for arg in cmd)
            + "\n",
            encoding="utf-8",
        )
        launch_sh.chmod(0o755)
        result.created_files.extend([str(launch_json), str(launch_sh)])
        return result


class AptBackend(BaseManagedBackend):
    def __init__(self, downloader: DownloadEngine, install_root: Path) -> None:
        super().__init__("apt", "linux", True, downloader, install_root)


class FlatpakBackend(BaseManagedBackend):
    def __init__(self, downloader: DownloadEngine, install_root: Path) -> None:
        super().__init__("flatpak", "linux", False, downloader, install_root)


class AppImageBackend(BaseManagedBackend):
    def __init__(self, downloader: DownloadEngine, install_root: Path) -> None:
        super().__init__("appimage", "linux", False, downloader, install_root)


class AndroidBackend(_WorldLauncherBackend):
    """Waydroid LXC container backend (600 MB cap, F-Droid default per Decision D4)."""

    def __init__(self, downloader: DownloadEngine, install_root: Path) -> None:
        super().__init__("android", "android", False, downloader, install_root)

    def _world_subdir(self) -> str:
        return "container"

    def _memory_cap(self) -> str:
        return "600M"

    def build_launch_command(
        self,
        entry: CatalogEntry,
        dom_dir: Path,
        net_class: str,
        grants: dict[str, str] | None = None,
    ) -> list[str]:
        artifact = entry.runtimes[self.runtime_key]
        stack_flag = "--microg" if (grants and grants.get("android_stack") == "microg") else "--fdroid"
        network = {
            "none": "none",
            "web": "web",
            "untrusted": "web",
            "updates": "updates",
            "desktop": "desktop",
        }.get(net_class, "none")
        wrapper = _runtimes_dir() / "waydroid-setup.sh"
        return [
            str(wrapper),
            stack_flag,
            "--network",
            network,
            "--launch",
            artifact.ref_or_url,
        ]


class WindowsWineBackend(_WorldLauncherBackend):
    """Wine/Proton prefix per app, strictly offline by default (Decision FD3)."""

    def __init__(self, downloader: DownloadEngine, install_root: Path) -> None:
        super().__init__("windows", "windows", False, downloader, install_root)

    def _world_subdir(self) -> str:
        return "prefix"

    def _memory_cap(self) -> str:
        return "450M"

    def _default_network(self, entry, grants):
        if grants and "network" in grants:
            return grants["network"]
        return "none"

    def build_launch_command(
        self,
        entry: CatalogEntry,
        dom_dir: Path,
        net_class: str,
        grants: dict[str, str] | None = None,
    ) -> list[str]:
        artifact = entry.runtimes[self.runtime_key]
        wrapper = _runtimes_dir() / "wine-wrapper.sh"
        cmd = [str(wrapper), "--domain", entry.app_id.lower().replace(".", "-")]
        if net_class != "none":
            cmd.append("--allow-net")
        if artifact.source == "proton" or (grants and grants.get("dxvk") == "1"):
            cmd.append("--dxvk")
        prefix_dir = dom_dir / "prefix"
        exe_path = dom_dir / "installed.artifact"
        cmd.extend([str(prefix_dir), str(exe_path)])
        return cmd


class WindowsVmBackend(_WorldLauncherBackend):
    """QEMU/KVM Windows VM fallback; offered only at >= 4096 MB RAM + VT-x/AMD-V (FD6)."""

    def __init__(self, downloader: DownloadEngine, install_root: Path) -> None:
        super().__init__("vm", "vm", True, downloader, install_root)

    def _world_subdir(self) -> str:
        return "disk"

    def _memory_cap(self) -> str:
        return "1800M"

    def _validate_machine(self, artifact: RuntimeArtifact, facts: MachineFacts) -> None:
        if facts.ram_mb < 4096:
            raise BuzzTxError(
                "no_candidate",
                "Windows VM requires >= 4096 MB RAM (disabled on 2 GB floor, FD6)",
            )
        if not facts.hw_virt:
            raise BuzzTxError(
                "no_candidate",
                "Windows VM requires hardware virtualization (Intel VT-x / AMD-V)",
            )
        super()._validate_machine(artifact, facts)

    def build_launch_command(
        self,
        entry: CatalogEntry,
        dom_dir: Path,
        net_class: str,
        grants: dict[str, str] | None = None,
    ) -> list[str]:
        wrapper = _runtimes_dir() / "win-vm-launch.sh"
        disk_path = dom_dir / "disk" / f"{entry.app_id.lower().replace('.', '-')}.qcow2"
        cmd = [str(wrapper), "--ram", "1800"]
        if net_class != "none":
            cmd.append("--allow-net")
        cmd.append(str(disk_path))
        return cmd


def build_backend_registry(
    downloader: DownloadEngine, install_root: Path
) -> dict[str, BaseManagedBackend]:
    """Instantiate all six buzz-pkg runtime backends."""
    backends = [
        AptBackend(downloader, install_root),
        FlatpakBackend(downloader, install_root),
        AppImageBackend(downloader, install_root),
        AndroidBackend(downloader, install_root),
        WindowsWineBackend(downloader, install_root),
        WindowsVmBackend(downloader, install_root),
    ]
    return {b.name: b for b in backends}
