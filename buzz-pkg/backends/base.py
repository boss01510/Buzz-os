"""Unified 8-method backend interface for buzz-pkg (Rev 3 Table 15)."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import shutil
from typing import Protocol

from catalog import CatalogEntry, LocalCatalogIndex, RuntimeArtifact
from download import DownloadEngine, DownloadPlan
from state_machine import BuzzTxError


@dataclass(frozen=True)
class MachineFacts:
    arch: str = "x86_64"
    ram_mb: int = 2048
    free_disk_mb: int = 20480
    hw_virt: bool = False
    offline: bool = False


@dataclass(frozen=True)
class InstalledEntry:
    app_id: str
    runtime: str
    domain_name: str
    network_class: str
    files: tuple[str, ...] = ()


@dataclass(frozen=True)
class InstallResult:
    entry: InstalledEntry
    created_files: list[str] = field(default_factory=list)


class PackageBackend(Protocol):
    name: str
    runtime_key: str
    system_level: bool

    def search(self, index: LocalCatalogIndex, query: str) -> list[CatalogEntry]: ...
    def resolve(self, entry: CatalogEntry, facts: MachineFacts) -> DownloadPlan: ...
    def download(self, plan: DownloadPlan) -> Path: ...
    def verify(self, artifact_path: Path, expected_sha256: str) -> bool: ...
    def install(
        self,
        entry: CatalogEntry,
        artifact_path: Path,
        grants: dict[str, str] | None = None,
    ) -> InstallResult: ...
    def remove(self, installed: InstalledEntry) -> list[str]: ...
    def update(self, installed: list[InstalledEntry]) -> list[str]: ...
    def list_installed(self) -> list[InstalledEntry]: ...


class BaseManagedBackend:
    """Shared implementation for buzz-pkg backends; subclasses customize world policy."""

    def __init__(
        self,
        name: str,
        runtime_key: str,
        system_level: bool,
        downloader: DownloadEngine,
        install_root: Path,
    ) -> None:
        self.name = name
        self.runtime_key = runtime_key
        self.system_level = system_level
        self.downloader = downloader
        self.install_root = install_root / name
        self.install_root.mkdir(parents=True, exist_ok=True)
        self._installed: dict[str, InstalledEntry] = {}

    def search(self, index: LocalCatalogIndex, query: str) -> list[CatalogEntry]:
        return index.search(query, runtime=self.runtime_key)

    def _validate_machine(self, artifact: RuntimeArtifact, facts: MachineFacts) -> None:
        if facts.ram_mb < artifact.min_ram_mb:
            raise BuzzTxError(
                "no_candidate",
                f"{self.name} requires {artifact.min_ram_mb} MB RAM (machine has {facts.ram_mb} MB)",
            )
        if facts.free_disk_mb < artifact.size_mb:
            raise BuzzTxError(
                "insufficient_disk",
                f"Need {artifact.size_mb} MB, only {facts.free_disk_mb} MB free",
            )

    def resolve(self, entry: CatalogEntry, facts: MachineFacts) -> DownloadPlan:
        if self.runtime_key not in entry.runtimes:
            raise BuzzTxError(
                "unsupported_runtime",
                f"{entry.app_id} does not support runtime {self.runtime_key}",
            )
        artifact = entry.runtimes[self.runtime_key]
        self._validate_machine(artifact, facts)
        return DownloadPlan(
            app_id=entry.app_id,
            urls=(artifact.ref_or_url,),
            expected_sha256=artifact.sha256,
            allowed_hosts=artifact.allowed_hosts,
            offline_only=facts.offline,
        )

    def download(self, plan: DownloadPlan) -> Path:
        return self.downloader.fetch_and_verify(plan)

    def verify(self, artifact_path: Path, expected_sha256: str) -> bool:
        digest = hashlib.sha256()
        with artifact_path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected_sha256:
            raise BuzzTxError("signature_invalid", f"Verification failed for {artifact_path.name}")
        return True

    def _default_network(self, entry: CatalogEntry, grants: dict[str, str] | None) -> str:
        if grants and "network" in grants:
            return grants["network"]
        return entry.runtimes[self.runtime_key].default_network

    def install(
        self,
        entry: CatalogEntry,
        artifact_path: Path,
        grants: dict[str, str] | None = None,
    ) -> InstallResult:
        safe_id = entry.app_id.lower().replace(".", "-")
        dom_dir = self.install_root / safe_id
        dom_dir.mkdir(parents=True, exist_ok=True)
        marker = dom_dir / "installed.artifact"
        # Copy on disk instead of slurping the whole artifact into memory.
        shutil.copyfile(artifact_path, marker)
        net_class = self._default_network(entry, grants)
        installed = InstalledEntry(
            app_id=entry.app_id,
            runtime=self.name,
            domain_name=safe_id,
            network_class=net_class,
            files=(str(marker),),
        )
        self._installed[entry.app_id] = installed
        return InstallResult(entry=installed, created_files=[str(marker)])

    def remove(self, installed: InstalledEntry) -> list[str]:
        removed: list[str] = []
        for f in installed.files:
            p = Path(f)
            if p.exists():
                p.unlink()
                removed.append(f)
        self._installed.pop(installed.app_id, None)
        return removed

    def update(self, installed: list[InstalledEntry]) -> list[str]:
        return [item.app_id for item in installed]

    def list_installed(self) -> list[InstalledEntry]:
        return list(self._installed.values())
