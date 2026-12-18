"""Shared application install/remove pipeline for the buzz CLI and buzzd."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Protocol
import uuid

_BACKENDS_DIR = Path(__file__).resolve().parents[1] / "backends"
if _BACKENDS_DIR.is_dir() and str(_BACKENDS_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKENDS_DIR))

from base import MachineFacts  # noqa: E402
from catalog import CatalogEntry, LocalCatalogIndex  # noqa: E402
from download import DownloadEngine  # noqa: E402
from registry import build_backend_registry  # noqa: E402
from state_machine import BuzzTxError, TransactionEngine, TxRecord, TxState  # noqa: E402


def http_fetch(url: str, part: Path) -> bytes:
    """Fetch a catalog artifact. The URL host was allowlisted by the caller."""
    from urllib.request import urlopen

    with urlopen(url, timeout=300) as response:  # noqa: S310
        payload = response.read()
    part.write_bytes(payload)
    return payload


class Snapshotter(Protocol):
    """Pre/post transaction snapshot hook for system-level changes."""

    def create(self, description: str, tx_id: str) -> str | None: ...
    def rollback(self, snapshot_id: str) -> None: ...


class NoopSnapshotter:
    """Unprivileged default: no snapshot is taken."""

    def create(self, description: str, tx_id: str) -> str | None:
        return None

    def rollback(self, snapshot_id: str) -> None:
        return None


class SnapperSnapshotter:
    """Snapper-backed snapshot/rollback for the writable state volume."""

    def __init__(self, config: str = "var") -> None:
        self.config = config

    def create(self, description: str, tx_id: str) -> str | None:
        result = subprocess.run(
            [
                "snapper", "-c", self.config, "create",
                "--description", description,
                "--userdata", f"buzz_tx={tx_id}",
                "--print-number",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise BuzzTxError(
                "snapshot_failed",
                result.stderr.strip() or "snapper could not create a snapshot",
            )
        output = result.stdout.strip().splitlines()
        return output[-1] if output else None

    def rollback(self, snapshot_id: str) -> None:
        subprocess.run(
            ["snapper", "-c", self.config, "undochange", f"{snapshot_id}..0"],
            capture_output=True,
            text=True,
            check=False,
        )


def default_snapshotter(config: str = "var") -> Snapshotter:
    """Use real snapshots only on a booted systemd host as root."""
    if os.geteuid() == 0 and Path("/run/systemd/system").is_dir() and shutil.which("snapper"):
        return SnapperSnapshotter(config)
    return NoopSnapshotter()


def build_backends(state_root: Path):
    """Instantiate the six runtime backends rooted at a state directory."""
    return build_backend_registry(
        DownloadEngine(state_root / "cache", fetcher=http_fetch),
        state_root / "apps",
    )


def machine_facts(state_root: Path) -> MachineFacts:
    ram_mb = 0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                ram_mb = int(line.split()[1]) // 1024
                break
    except OSError:
        pass
    free_mb = shutil.disk_usage(state_root).free // (1024 * 1024)
    return MachineFacts(
        ram_mb=ram_mb or 2048,
        free_disk_mb=free_mb,
        hw_virt=Path("/dev/kvm").exists(),
    )


def select_backend(backends, entry: CatalogEntry, runtime: str):
    artifact = entry.runtimes[runtime]
    if runtime == "linux":
        mapping = {"flatpak": "flatpak", "apt": "apt", "appimage": "appimage"}
        return backends[mapping.get(artifact.source, "flatpak")]
    return {
        "windows": backends["windows"],
        "android": backends["android"],
        "vm": backends["vm"],
    }[runtime]


def installed_domains(backends):
    for name, backend in sorted(backends.items()):
        root = backend.install_root
        if not root.is_dir():
            continue
        for domain in sorted(root.iterdir()):
            if domain.is_dir() and (domain / "installed.artifact").exists():
                yield name, domain


def install_app(
    index: LocalCatalogIndex,
    backends,
    tx_engine: TransactionEngine,
    app_id: str,
    runtime: str | None = None,
    facts: MachineFacts | None = None,
    grants: dict[str, str] | None = None,
    snapshotter: Snapshotter | None = None,
) -> TxRecord:
    entry = index.get(app_id)
    runtime = runtime or next(iter(entry.runtimes))
    if runtime not in entry.runtimes:
        raise BuzzTxError("unsupported_runtime", f"{app_id} has no {runtime} runtime")
    backend = select_backend(backends, entry, runtime)
    facts = facts or MachineFacts()
    snapshotter = snapshotter or NoopSnapshotter()
    record = TxRecord(
        tx_id=uuid.uuid4().hex[:12],
        app_id=app_id,
        runtime=runtime,
        system_level=backend.system_level,
    )
    held: dict[str, object] = {}
    domain_dir = backend.install_root / app_id.lower().replace(".", "-")
    preexisting = (
        {str(p) for p in domain_dir.rglob("*")} if domain_dir.exists() else None
    )

    def rollback(record: TxRecord) -> None:
        """Undo a failed install without touching a pre-existing domain."""
        if record.snapshot_id:
            # The snapshot covers the whole state volume; file-level cleanup
            # would fight the restored tree.
            snapshotter.rollback(record.snapshot_id)
            return
        if preexisting is None:
            shutil.rmtree(domain_dir, ignore_errors=True)
            return
        for path in sorted(domain_dir.rglob("*"), key=lambda p: len(p.parts), reverse=True):
            if str(path) in preexisting:
                continue
            try:
                path.rmdir() if path.is_dir() else path.unlink(missing_ok=True)
            except OSError:
                pass

    def do_snapshot(record: TxRecord) -> None:
        record.snapshot_id = snapshotter.create(
            f"buzz {runtime} install {app_id}", record.tx_id
        )

    def do_download(_r: TxRecord) -> None:
        plan = backend.resolve(entry, facts)
        held["path"] = backend.download(plan)
        held["sha256"] = plan.expected_sha256

    def do_verify(_r: TxRecord) -> None:
        backend.verify(held["path"], held["sha256"])  # type: ignore[arg-type]

    def do_install(_r: TxRecord) -> None:
        held["result"] = backend.install(entry, held["path"], grants)  # type: ignore[arg-type]

    return tx_engine.run_transaction(
        record,
        {
            TxState.RESOLVING: lambda _r: None,
            TxState.SNAPSHOTTING: do_snapshot,
            TxState.DOWNLOADING: do_download,
            TxState.VERIFYING: do_verify,
            TxState.APPLYING: do_install,
        },
        rollback_fn=rollback,
    )


def remove_app(backends, app_id: str) -> bool:
    safe_id = app_id.lower().replace(".", "-")
    removed = False
    for _name, domain in installed_domains(backends):
        if domain.name == safe_id:
            shutil.rmtree(domain)
            removed = True
    return removed
