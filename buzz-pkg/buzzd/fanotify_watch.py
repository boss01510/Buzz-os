"""Local watchpoint detector (Rev 5 F0/F6 real kernel fanotify listener -> <2s freeze)."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import errno
import os
from pathlib import Path
import select
import stat
import struct
from typing import Callable

from containment import ContainmentManager

# Linux <linux/fanotify.h> ABI constants (64-bit / multi-arch safe).
FAN_CLASS_NOTIF = 0x00000000
FAN_CLOEXEC = 0x00000001
FAN_NONBLOCK = 0x00000002
FAN_MARK_ADD = 0x00000001
FAN_CLOSE_WRITE = 0x00000008
FAN_OPEN_EXEC = 0x00001000
FAN_EVENT_ON_CHILD = 0x08000000
FAN_Q_OVERFLOW = 0x00004000
FAN_NOFD = -1
FAN_EVENT_METADATA_VERSION = 3
AT_FDCWD = -100

# struct fanotify_event_metadata:
#   __u32 event_len; __u8 vers; __u8 reserved; __u16 metadata_len;
#   __aligned_u64 mask; __s32 fd; __s32 pid;
_META_STRUCT = struct.Struct("<IBBHQii")

_LIBC: ctypes.CDLL | None = None


def _get_libc() -> ctypes.CDLL:
    global _LIBC
    if _LIBC is None:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.fanotify_init.argtypes = [ctypes.c_uint, ctypes.c_uint]
        libc.fanotify_init.restype = ctypes.c_int
        libc.fanotify_mark.argtypes = [
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint64,
            ctypes.c_int,
            ctypes.c_char_p,
        ]
        libc.fanotify_mark.restype = ctypes.c_int
        _LIBC = libc
    return _LIBC


@dataclass(frozen=True)
class WatchEvent:
    domain: str
    rule: str
    path: str
    pid: int = 0


def is_executable_payload(path: Path) -> bool:
    """Detect ELF binaries or executable scripts dropped inside data-only paths."""
    if not path.is_file():
        return False
    if path.stat().st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
        return True
    try:
        with path.open("rb") as fh:
            magic = fh.read(4)
            return magic == b"\x7fELF" or magic.startswith(b"#!")
    except OSError:
        return False


def scan_domain_data_path(
    manager: ContainmentManager,
    domain: str,
    data_subdir: str = "data",
    allowlisted_names: frozenset[str] = frozenset(),
) -> list[WatchEvent]:
    """Scan a domain's data-only subdir for EXE-IN-DATA and freeze immediately on hit."""
    root = manager.store.domain_dir(domain) / data_subdir
    if not root.exists():
        return []

    events: list[WatchEvent] = []
    for candidate in sorted(root.rglob("*")):
        if candidate.name in allowlisted_names:
            continue
        if is_executable_payload(candidate):
            rel = str(candidate.relative_to(manager.store.domain_dir(domain)))
            events.append(WatchEvent(domain=domain, rule="watchpoint:EXE-IN-DATA", path=rel))

    if events:
        manager.freeze(domain, reason=events[0].rule)
    return events


def parse_fanotify_buffer(raw: bytes) -> list[tuple[int, int, int]]:
    """Decode zero or more kernel ``fanotify_event_metadata`` structs -> (mask, fd, pid)."""
    parsed: list[tuple[int, int, int]] = []
    offset = 0
    total = len(raw)
    while offset + _META_STRUCT.size <= total:
        event_len, vers, _res, _meta_len, mask, fd, pid = _META_STRUCT.unpack_from(raw, offset)
        if event_len < _META_STRUCT.size or offset + event_len > total:
            raise ValueError(f"Malformed fanotify_event_metadata (event_len={event_len})")
        if vers != FAN_EVENT_METADATA_VERSION:
            raise ValueError(f"Unsupported fanotify metadata version {vers}")
        parsed.append((mask, fd, pid))
        offset += event_len
    return parsed


class FanotifyWatchListener:
    """Real Linux kernel fanotify listener triggering <2s freeze on EXE-IN-DATA."""

    def __init__(
        self,
        manager: ContainmentManager,
        data_subdir: str = "data",
        allowlisted_names: frozenset[str] = frozenset(),
        fd_resolver: Callable[[int], Path] | None = None,
        notify_fd: int | None = None,
    ) -> None:
        self.manager = manager
        self.data_subdir = data_subdir
        self.allowlisted_names = allowlisted_names
        self._fd_resolver = fd_resolver or (lambda fd: Path(os.readlink(f"/proc/self/fd/{fd}")))
        self._watches: dict[str, Path] = {}

        if notify_fd is not None:
            self.fd = notify_fd
            return

        libc = _get_libc()
        flags = FAN_CLASS_NOTIF | FAN_CLOEXEC | FAN_NONBLOCK
        event_flags = os.O_RDONLY | os.O_LARGEFILE if hasattr(os, "O_LARGEFILE") else os.O_RDONLY
        fd = int(libc.fanotify_init(flags, event_flags))
        if fd < 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        self.fd = fd

    def close(self) -> None:
        if getattr(self, "fd", -1) >= 0:
            try:
                os.close(self.fd)
            finally:
                self.fd = -1

    def __enter__(self) -> FanotifyWatchListener:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def watch_domain(self, domain: str, register_kernel_mark: bool = True) -> Path:
        """Watch ``<domain>/<data_subdir>`` and its subdirectories for dropped executables."""
        root = self.manager.store.domain_dir(domain) / self.data_subdir
        root.mkdir(parents=True, exist_ok=True)
        resolved = root.resolve()
        if register_kernel_mark:
            libc = _get_libc()
            mask = FAN_CLOSE_WRITE | FAN_OPEN_EXEC | FAN_EVENT_ON_CHILD
            rc = int(libc.fanotify_mark(self.fd, FAN_MARK_ADD, mask, AT_FDCWD, os.fsencode(resolved)))
            if rc != 0:
                err = ctypes.get_errno()
                raise OSError(err, os.strerror(err))
            # Mark any existing child directories too (fanotify inode marks are non-recursive).
            for sub in sorted(resolved.rglob("*")):
                if sub.is_dir():
                    libc.fanotify_mark(self.fd, FAN_MARK_ADD, mask, AT_FDCWD, os.fsencode(sub))
        self._watches[domain] = resolved
        return resolved

    def _match_domain(self, target: Path) -> tuple[str, Path] | None:
        resolved = target.resolve() if target.exists() else target
        for domain, root in self._watches.items():
            try:
                rel = resolved.relative_to(root)
                return domain, Path(self.data_subdir) / rel
            except ValueError:
                continue
        return None

    def process_events(self, timeout_ms: int = 0) -> list[WatchEvent]:
        """Drain pending fanotify events and freeze any offending domain immediately."""
        if self.fd < 0:
            return []
        poller = select.poll()
        poller.register(self.fd, select.POLLIN)
        ready = poller.poll(timeout_ms)
        if not ready:
            return []
        try:
            raw = os.read(self.fd, 65536)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return []
            raise
        return self.handle_raw_buffer(raw)

    def handle_raw_buffer(self, raw: bytes) -> list[WatchEvent]:
        events: list[WatchEvent] = []
        for mask, fd, pid in parse_fanotify_buffer(raw):
            try:
                if mask & FAN_Q_OVERFLOW or fd == FAN_NOFD or fd < 0:
                    continue
                target = self._fd_resolver(fd)
                matched = self._match_domain(target)
                if matched is None:
                    continue
                domain, rel = matched
                if target.name in self.allowlisted_names:
                    continue
                if (mask & FAN_OPEN_EXEC) or is_executable_payload(target):
                    evt = WatchEvent(
                        domain=domain,
                        rule="watchpoint:EXE-IN-DATA",
                        path=str(rel),
                        pid=pid,
                    )
                    events.append(evt)
                    self.manager.freeze(domain, reason=evt.rule)
            finally:
                if fd >= 0 and self._fd_resolver.__name__ == "<lambda>":
                    try:
                        os.close(fd)
                    except OSError:
                        pass
        return events
