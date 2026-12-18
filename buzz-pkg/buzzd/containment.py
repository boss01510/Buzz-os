"""Fortress Edition 6-stage domain containment protocol (Rev 4 Chapter 6)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time
from typing import Protocol

from domain_gen import (
    NETWORK_CLASSES,
    WORLD_PREFIX,
    DomainSpec,
    render_apparmor_profile,
    render_systemd_unit,
)


class ContainmentState(str, Enum):
    NORMAL = "running"
    DETECTED = "detected"
    FROZEN = "frozen"
    DIAGNOSED = "diagnosed"
    RESTORED = "restored"
    VERIFIED = "verified"


@dataclass
class QuarantineDiff:
    domain: str
    snapshot_id: str
    reason: str
    quarantine_path: str
    created_executables: list[str] = field(default_factory=list)
    modified_files: list[str] = field(default_factory=list)
    deleted_files: list[str] = field(default_factory=list)

    @property
    def total_changed(self) -> int:
        return (
            len(self.created_executables)
            + len(self.modified_files)
            + len(self.deleted_files)
        )


@dataclass
class DomainRecord:
    name: str
    world: str
    state: ContainmentState = ContainmentState.NORMAL
    network: str = "off"
    latest_snapshot: str = "1"
    last_change: str = "init"
    freeze_reason: str | None = None
    ephemeral: bool = False
    frozen_at_ms: float | None = None


class SnapshotStore(Protocol):
    """Abstraction over Snapper/Btrfs domain directories for testing and runtime."""

    def domain_dir(self, domain: str) -> Path: ...
    def snapshot_dir(self, domain: str, snapshot_id: str) -> Path: ...
    def quarantine_dir(self, domain: str, snapshot_id: str) -> Path: ...
    def take_snapshot(self, domain: str, snapshot_id: str) -> None: ...
    def rollback_snapshot(self, domain: str, snapshot_id: str) -> None: ...


class HostOps(Protocol):
    """Privileged host actions the freeze stage must perform."""

    def stop_domain(self, unit: str) -> None: ...
    def cut_network(self, cgroup_label: str) -> None: ...
    def revoke_devices(self, cgroup_label: str) -> None: ...
    def release_bus_names(self, cgroup_label: str) -> None: ...


class NoopHostOps:
    """Unprivileged default for simulators and unit tests."""

    def stop_domain(self, unit: str) -> None:
        return None

    def cut_network(self, cgroup_label: str) -> None:
        return None

    def revoke_devices(self, cgroup_label: str) -> None:
        return None

    def release_bus_names(self, cgroup_label: str) -> None:
        return None


class SystemHostOps:
    """Real freeze actions, used only when buzzd/CLI runs as root on systemd."""

    def _run(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(argv, capture_output=True, text=True, check=False)

    def stop_domain(self, unit: str) -> None:
        # SIGKILL first so the <2 s budget does not depend on a graceful exit,
        # then stop to tear down the cgroup and its device/network state.
        self._run(["systemctl", "kill", "--kill-whom=all", "--signal=SIGKILL", unit])
        self._run(["systemctl", "stop", unit])

    def cut_network(self, cgroup_label: str) -> None:
        # Egress rules are generated with `comment "<cgroup_label>"`; delete
        # every matching rule by handle.
        listing = self._run(["nft", "-a", "list", "chain", "inet", "buzz", "egress"])
        if listing.returncode != 0:
            return
        for line in listing.stdout.splitlines():
            if f'comment "{cgroup_label}"' not in line:
                continue
            match = re.search(r"# handle (\d+)", line)
            if match:
                self._run(
                    ["nft", "delete", "rule", "inet", "buzz", "egress", "handle", match.group(1)]
                )

    def revoke_devices(self, cgroup_label: str) -> None:
        # Stopping the unit removes it from the device cgroup; there is no
        # separate device to revoke once the cgroup is empty.
        return None

    def release_bus_names(self, cgroup_label: str) -> None:
        # Well-known names are dropped when the owning processes are killed.
        return None


_NETWORK_ALIASES = {
    "off": "none",
    "none": "none",
    "cut": "none",
    "web": "web",
    "updates": "updates",
    "desktop": "desktop",
    "grant": "web",
}


def normalize_network_class(network: str) -> str:
    value = _NETWORK_ALIASES.get(network, "none")
    return value if value in NETWORK_CLASSES else "none"


class PolicyInstaller(Protocol):
    """Installs or removes the per-domain unit and AppArmor profile."""

    def install(self, spec: DomainSpec) -> None: ...
    def remove(self, spec: DomainSpec) -> None: ...


class NoopPolicyInstaller:
    """Unprivileged default for simulators and unit tests."""

    def install(self, spec: DomainSpec) -> None:
        return None

    def remove(self, spec: DomainSpec) -> None:
        return None


class SystemPolicyInstaller:
    """Writes units/profiles under a root and reloads systemd + AppArmor."""

    def __init__(self, root: Path = Path("/"), runner=None) -> None:
        self.root = root
        self._runner = runner or (
            lambda argv: subprocess.run(argv, capture_output=True, text=True, check=False)
        )

    def _write(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def _unit_path(self, spec: DomainSpec) -> Path:
        return self.root / "etc" / "systemd" / "system" / spec.unit_name

    def _profile_path(self, spec: DomainSpec) -> Path:
        return self.root / "etc" / "apparmor.d" / spec.apparmor_profile

    def install(self, spec: DomainSpec) -> None:
        self._write(self._unit_path(spec), render_systemd_unit(spec))
        self._write(self._profile_path(spec), render_apparmor_profile(spec))
        self._runner(["systemctl", "daemon-reload"])
        self._runner(["apparmor_parser", "-r", str(self._profile_path(spec))])

    def remove(self, spec: DomainSpec) -> None:
        self._unit_path(spec).unlink(missing_ok=True)
        self._profile_path(spec).unlink(missing_ok=True)
        self._runner(["systemctl", "daemon-reload"])


def default_policy_installer() -> PolicyInstaller:
    if os.geteuid() == 0 and Path("/run/systemd/system").is_dir():
        return SystemPolicyInstaller()
    return NoopPolicyInstaller()


def default_host_ops() -> HostOps:
    """Enforce real actions only on a booted systemd host running as root."""
    if os.geteuid() == 0 and Path("/run/systemd/system").is_dir():
        return SystemHostOps()
    return NoopHostOps()


class LocalSubvolumeStore:
    """File-backed subvolume & snapshot simulator for local Linux tests and drills."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.domains_root = root / "domains"
        self.snapshots_root = root / "snapshots"
        self.quarantine_root = root / "quarantine"
        for d in (self.domains_root, self.snapshots_root, self.quarantine_root):
            d.mkdir(parents=True, exist_ok=True)

    def domain_dir(self, domain: str) -> Path:
        path = self.domains_root / domain
        path.mkdir(parents=True, exist_ok=True)
        return path

    def snapshot_dir(self, domain: str, snapshot_id: str) -> Path:
        return self.snapshots_root / domain / snapshot_id

    def quarantine_dir(self, domain: str, snapshot_id: str) -> Path:
        return self.quarantine_root / f"{domain}-{snapshot_id}"

    def take_snapshot(self, domain: str, snapshot_id: str) -> None:
        src = self.domain_dir(domain)
        dst = self.snapshot_dir(domain, snapshot_id)
        if dst.exists():
            shutil.rmtree(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst)

    def rollback_snapshot(self, domain: str, snapshot_id: str) -> None:
        snap = self.snapshot_dir(domain, snapshot_id)
        if not snap.exists():
            raise FileNotFoundError(f"Snapshot {snapshot_id} missing for {domain}")
        live = self.domain_dir(domain)
        if live.exists():
            shutil.rmtree(live)
        shutil.copytree(snap, live)


class BtrfsSubvolumeStore(LocalSubvolumeStore):
    """Host-managed Btrfs subvolume & read-only snapshot store (Rev 5 FD10).

    Uses ``btrfs subvolume create/snapshot -r/delete`` when ``root`` resides on a
    Btrfs filesystem and ``btrfs`` CLI is available; otherwise falls back to
    ``LocalSubvolumeStore`` directory snapshots cleanly.
    """

    def __init__(self, root: Path, use_btrfs: bool | None = None) -> None:
        super().__init__(root)
        if use_btrfs is None:
            self.use_btrfs = self._detect_btrfs(root)
        else:
            self.use_btrfs = use_btrfs

    @staticmethod
    def _detect_btrfs(path: Path) -> bool:
        if shutil.which("btrfs") is None:
            return False
        import subprocess

        res = subprocess.run(
            ["stat", "-f", "-c", "%T", str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
        return res.returncode == 0 and res.stdout.strip() == "btrfs"

    def _run_btrfs(self, *args: str) -> None:
        import subprocess

        subprocess.run(["btrfs", *args], check=True, capture_output=True, text=True)

    def domain_dir(self, domain: str) -> Path:
        path = self.domains_root / domain
        if path.exists():
            return path
        if self.use_btrfs:
            self.domains_root.mkdir(parents=True, exist_ok=True)
            self._run_btrfs("subvolume", "create", str(path))
            return path
        return super().domain_dir(domain)

    def take_snapshot(self, domain: str, snapshot_id: str) -> None:
        if not self.use_btrfs:
            super().take_snapshot(domain, snapshot_id)
            return
        src = self.domain_dir(domain)
        dst = self.snapshot_dir(domain, snapshot_id)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            self._run_btrfs("subvolume", "delete", str(dst))
        # Rev 5 FD10: host-managed read-only snapshot outside the domain subvolume
        self._run_btrfs("subvolume", "snapshot", "-r", str(src), str(dst))

    def rollback_snapshot(self, domain: str, snapshot_id: str) -> None:
        if not self.use_btrfs:
            super().rollback_snapshot(domain, snapshot_id)
            return
        snap = self.snapshot_dir(domain, snapshot_id)
        if not snap.exists():
            raise FileNotFoundError(f"Snapshot {snapshot_id} missing for {domain}")
        live = self.domains_root / domain
        if live.exists():
            self._run_btrfs("subvolume", "delete", str(live))
        # Restore writable clone from read-only snapshot
        self._run_btrfs("subvolume", "snapshot", str(snap), str(live))


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_executable_or_elf(path: Path) -> bool:
    mode = path.stat().st_mode
    if mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
        return True
    try:
        with path.open("rb") as fh:
            return fh.read(4) == b"\x7fELF"
    except OSError:
        return False


def _rel_file_map(root: Path) -> dict[str, Path]:
    if not root.exists():
        return {}
    return {
        str(p.relative_to(root)): p
        for p in root.rglob("*")
        if p.is_file()
    }


class ContainmentManager:
    """Executes Detect -> Freeze -> Diagnose -> Restore -> Verify -> Report."""

    def __init__(
        self,
        state_root: Path,
        store: SnapshotStore | None = None,
        host_ops: HostOps | None = None,
        policy: PolicyInstaller | None = None,
    ) -> None:
        self.state_root = state_root
        self.state_root.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.state_root / "domains.json"
        self.journal_path = self.state_root / "containment-journal.jsonl"
        self.store = store or LocalSubvolumeStore(self.state_root / "storage")
        self.host_ops: HostOps = host_ops or NoopHostOps()
        self.policy: PolicyInstaller = policy or NoopPolicyInstaller()

    def _load_registry(self) -> dict[str, DomainRecord]:
        if not self.registry_path.exists():
            return {}
        raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
        out: dict[str, DomainRecord] = {}
        for name, item in raw.items():
            item["state"] = ContainmentState(item["state"])
            out[name] = DomainRecord(**item)
        return out

    def _save_registry(self, reg: dict[str, DomainRecord]) -> None:
        serial = {}
        for name, rec in reg.items():
            d = asdict(rec)
            d["state"] = rec.state.value
            serial[name] = d
        self.registry_path.write_text(json.dumps(serial, indent=2), encoding="utf-8")

    def _append_journal(self, event: dict[str, object]) -> None:
        event["ts"] = time.time()
        with self.journal_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event) + "\n")

    def register_domain(
        self,
        name: str,
        world: str,
        network: str = "off",
        ephemeral: bool = False,
    ) -> DomainRecord:
        reg = self._load_registry()
        rec = DomainRecord(name=name, world=world, network=network, ephemeral=ephemeral)
        self.policy.install(
            DomainSpec(
                name=name,
                world=world,
                network_class=normalize_network_class(network),
            )
        )
        self.store.take_snapshot(name, rec.latest_snapshot)
        reg[name] = rec
        self._save_registry(reg)
        self._append_journal({"action": "instantiate", "domain": name, "world": world})
        return rec

    def list_domains(self) -> list[DomainRecord]:
        """Return all registered domains in name order."""
        return sorted(self._load_registry().values(), key=lambda record: record.name)

    def status(self, name: str) -> DomainRecord:
        reg = self._load_registry()
        if name not in reg:
            raise KeyError(f"Unknown domain: {name}")
        return reg[name]

    def freeze(self, name: str, reason: str) -> tuple[DomainRecord, float]:
        """Stop slice, drop egress, revoke devices, release D-Bus (< 2 s target)."""
        t0 = time.monotonic()
        reg = self._load_registry()
        if name not in reg:
            raise KeyError(f"Unknown domain: {name}")
        rec = reg[name]
        unit = f"{WORLD_PREFIX[rec.world]}-{name}.service"
        label = f"dom.{rec.world}-{name}"

        # Real host actions (no-ops in unprivileged simulations): stop the
        # slice, drop egress rules, revoke devices, release bus names.
        self.host_ops.stop_domain(unit)
        self.host_ops.cut_network(label)
        self.host_ops.revoke_devices(label)
        self.host_ops.release_bus_names(label)

        rec.state = ContainmentState.FROZEN
        rec.network = "cut"
        rec.freeze_reason = reason
        rec.frozen_at_ms = time.monotonic() * 1000.0
        self._save_registry(reg)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        self._append_journal(
            {
                "action": "freeze",
                "domain": name,
                "reason": reason,
                "unit": unit,
                "elapsed_ms": elapsed_ms,
            }
        )
        return rec, elapsed_ms

    def diagnose(self, name: str) -> QuarantineDiff:
        """Diff frozen subvolume against latest snapshot and copy diff to quarantine."""
        reg = self._load_registry()
        rec = reg[name]
        if rec.state != ContainmentState.FROZEN:
            raise RuntimeError(f"Domain {name} must be frozen before diagnose")

        snap_dir = self.store.snapshot_dir(name, rec.latest_snapshot)
        live_dir = self.store.domain_dir(name)
        q_dir = self.store.quarantine_dir(name, rec.latest_snapshot)
        if q_dir.exists():
            shutil.rmtree(q_dir)
        q_dir.mkdir(parents=True, exist_ok=True)

        snap_files = _rel_file_map(snap_dir)
        live_files = _rel_file_map(live_dir)

        diff = QuarantineDiff(
            domain=name,
            snapshot_id=rec.latest_snapshot,
            reason=rec.freeze_reason or "unspecified",
            quarantine_path=str(q_dir),
        )

        for rel, live_path in sorted(live_files.items()):
            if rel not in snap_files or _file_digest(live_path) != _file_digest(snap_files[rel]):
                if _is_executable_or_elf(live_path):
                    diff.created_executables.append(rel)
                else:
                    diff.modified_files.append(rel)
                dst = q_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(live_path, dst)

        for rel in sorted(snap_files):
            if rel not in live_files:
                diff.deleted_files.append(rel)

        rec.state = ContainmentState.DIAGNOSED
        self._save_registry(reg)
        self._append_journal(
            {
                "action": "diagnose",
                "domain": name,
                "quarantine": str(q_dir),
                "changed": diff.total_changed,
            }
        )
        return diff

    def restore(self, name: str, snapshot_id: str | None = None) -> DomainRecord:
        """Roll subvolume back to target snapshot without touching other domains."""
        reg = self._load_registry()
        rec = reg[name]
        target = snapshot_id or rec.latest_snapshot
        self.store.rollback_snapshot(name, target)
        rec.state = ContainmentState.RESTORED
        rec.last_change = f"restored-to-{target}"
        self._save_registry(reg)
        self._append_journal({"action": "restore", "domain": name, "to_snapshot": target})
        return rec

    def unfreeze_false_alarm(self, name: str) -> DomainRecord:
        """Resume a frozen domain without modifying subvolume contents (Rev 4 Fig 2)."""
        reg = self._load_registry()
        rec = reg[name]
        if rec.state not in (ContainmentState.FROZEN, ContainmentState.DIAGNOSED):
            raise RuntimeError(f"Domain {name} is not frozen")
        rec.state = ContainmentState.NORMAL
        rec.network = "off" if rec.world == "wine" else "grant"
        rec.freeze_reason = None
        self._save_registry(reg)
        self._append_journal({"action": "unfreeze_false_alarm", "domain": name})
        return rec

    def resume(self, name: str, quiet_seconds: int = 0) -> DomainRecord:
        """Verify restored state (optional quiet wait) and resume domain."""
        if quiet_seconds > 0:
            time.sleep(quiet_seconds)
        reg = self._load_registry()
        rec = reg[name]
        if rec.state != ContainmentState.RESTORED:
            raise RuntimeError(f"Domain {name} must be restored before resume")
        rec.state = ContainmentState.NORMAL
        rec.network = "off" if rec.world == "wine" else "grant"
        rec.freeze_reason = None
        self._save_registry(reg)
        self._append_journal({"action": "resume", "domain": name, "verified": True})
        return rec

    def spawn_burner(self, template_world: str, task_tag: str = "burner") -> DomainRecord:
        """Create a 1-second throwaway offline domain (Rev 4 §8)."""
        stamp = int(time.time() * 1000) % 100000
        name = f"{task_tag}-{stamp}"
        return self.register_domain(name=name, world=template_world, network="off", ephemeral=True)

    def destroy_domain(self, name: str) -> None:
        reg = self._load_registry()
        rec = reg.pop(name, None)
        if rec is not None:
            self.policy.remove(DomainSpec(name=name, world=rec.world))
        live = self.store.domain_dir(name)
        if live.exists():
            shutil.rmtree(live)
        self._save_registry(reg)
        self._append_journal({"action": "destroy", "domain": name})
