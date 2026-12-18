"""Userspace controller and ringbuf event decoder for ebpf_watchpoint.c (Rev 4 FD2)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess

from containment import ContainmentManager

BUZZ_EVT_EXEC_IN_DATA = 1
BUZZ_EVT_CROSS_PTRACE = 2
BUZZ_EVT_RENAME_BURST = 3

EVENT_REASON_MAP = {
    BUZZ_EVT_EXEC_IN_DATA: "watchpoint:EXE-IN-DATA",
    BUZZ_EVT_CROSS_PTRACE: "watchpoint:CROSS-PTRACE",
    BUZZ_EVT_RENAME_BURST: "watchpoint:RENAME-BURST",
}

# struct buzz_watch_event { __u64 cgroup_id; __u32 pid; __u32 kind; char comm[16]; };
EVENT_STRUCT = struct.Struct("<QII16s")

REQUIRED_BPF_SECTIONS = (
    "tracepoint/sched/sched_process_exec",
    "tracepoint/syscalls/sys_enter_ptrace",
    "tracepoint/syscalls/sys_enter_renameat2",
    ".maps",
    "license",
)

DEFAULT_SOURCE = Path(__file__).resolve().with_name("ebpf_watchpoint.c")
DEFAULT_PIN_DIR = Path("/sys/fs/bpf/buzz_watch")


@dataclass(frozen=True)
class EbpfWatchEvent:
    cgroup_id: int
    pid: int
    kind: int
    comm: str

    @property
    def rule(self) -> str:
        if self.kind not in EVENT_REASON_MAP:
            raise ValueError(f"Unknown BPF event kind: {self.kind}")
        return EVENT_REASON_MAP[self.kind]


def _arch_include_dir() -> str:
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        return "/usr/include/x86_64-linux-gnu"
    if machine in ("aarch64", "arm64"):
        return "/usr/include/aarch64-linux-gnu"
    return "/usr/include"


def compile_watchpoint_bpf(
    source_path: Path = DEFAULT_SOURCE,
    output_obj: Path | None = None,
) -> Path:
    """Compile ebpf_watchpoint.c to a CO-RE/BTF BPF ELF object with clang."""
    clang = shutil.which("clang")
    if not clang:
        raise FileNotFoundError("clang is required to compile ebpf_watchpoint.c")
    obj = output_obj or source_path.with_suffix(".o")
    cmd = [
        clang,
        "-O2",
        "-g",
        "-target",
        "bpf",
        f"-I{_arch_include_dir()}",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-c",
        str(source_path),
        "-o",
        str(obj),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"clang BPF compilation failed: {res.stderr.strip()}")
    return obj


def inspect_bpf_sections(obj_path: Path) -> set[str]:
    """Return ELF section names from a compiled BPF object."""
    readelf = shutil.which("readelf") or shutil.which("llvm-readelf")
    if not readelf:
        raise FileNotFoundError("readelf is required to inspect compiled BPF ELF sections")
    res = subprocess.run([readelf, "-SW", str(obj_path)], capture_output=True, text=True, check=True)
    sections: set[str] = set()
    for line in res.stdout.splitlines():
        m = re.match(r"^\s*\[\s*\d+\]\s+(\S+)", line)
        if m:
            sections.add(m.group(1))
    return sections


def decode_ebpf_event(raw: bytes) -> EbpfWatchEvent:
    """Decode one ``struct buzz_watch_event`` record emitted via BPF ringbuf."""
    if len(raw) != EVENT_STRUCT.size:
        raise ValueError(f"Expected {EVENT_STRUCT.size}-byte buzz_watch_event, got {len(raw)}")
    cgroup_id, pid, kind, comm_raw = EVENT_STRUCT.unpack(raw)
    if kind not in EVENT_REASON_MAP:
        raise ValueError(f"Unknown BPF event kind: {kind}")
    comm = comm_raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")
    return EbpfWatchEvent(cgroup_id=cgroup_id, pid=pid, kind=kind, comm=comm)


class EbpfWatchpointController:
    """Loads ebpf_watchpoint.o via bpftool and maps cgroup IDs to domain freezes."""

    def __init__(
        self,
        manager: ContainmentManager,
        pin_dir: Path = DEFAULT_PIN_DIR,
    ) -> None:
        self.manager = manager
        self.pin_dir = pin_dir
        self._cgroup_domains: dict[int, str] = {}

    def register_domain_cgroup(self, cgroup_id: int, domain: str, update_map: bool = False) -> None:
        self._cgroup_domains[cgroup_id] = domain
        if update_map:
            bpftool = shutil.which("bpftool")
            if not bpftool:
                raise FileNotFoundError("bpftool is required to update watched_cgroups")
            key_hex = [f"{b:02x}" for b in struct.pack("<Q", cgroup_id)]
            val_hex = ["01", "00", "00", "00"]
            subprocess.run(
                [
                    bpftool,
                    "map",
                    "update",
                    "pinned",
                    str(self.pin_dir / "watched_cgroups"),
                    "key",
                    "hex",
                    *key_hex,
                    "value",
                    "hex",
                    *val_hex,
                ],
                check=True,
                capture_output=True,
                text=True,
            )

    def load_into_kernel(self, obj_path: Path) -> None:
        """Load and pin maps for ebpf_watchpoint.o (requires CAP_BPF + CAP_SYS_ADMIN)."""
        bpftool = shutil.which("bpftool")
        if not bpftool:
            raise FileNotFoundError("bpftool is required to load BPF programs")
        self.pin_dir.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                bpftool,
                "prog",
                "loadall",
                str(obj_path),
                str(self.pin_dir),
                "autoattach",
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    def handle_ringbuf_record(self, raw: bytes) -> EbpfWatchEvent | None:
        """Decode one ringbuf record and immediately freeze the owning domain."""
        event = decode_ebpf_event(raw)
        domain = self._cgroup_domains.get(event.cgroup_id)
        if domain is None:
            return None
        self.manager.freeze(domain, reason=event.rule)
        return event
