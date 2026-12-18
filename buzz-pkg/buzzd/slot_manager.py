"""A/B boot slot selection with Automatic Boot Assessment semantics (FD4).

The boot loader can only fall back to the other slot if the userspace records
attempts honestly. This module is the pure state machine behind that:
``begin_boot`` eats one try, ``confirm_success`` promotes a slot, and
``report_failure`` retires a slot once its tries are exhausted.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path
import re
import subprocess


class SlotState(str, Enum):
    EMPTY = "empty"
    BOOTING = "booting"
    HEALTHY = "healthy"
    FAILED = "failed"


DEFAULT_TRIES = 3


@dataclass
class Slot:
    name: str
    version: str = ""
    root_hash: str = ""
    state: SlotState = SlotState.EMPTY
    tries_left: int = 0

    @property
    def bootable(self) -> bool:
        return self.state in (SlotState.HEALTHY, SlotState.BOOTING) and self.tries_left > 0


class SlotManager:
    """Tracks two boot slots and decides what to boot or update."""

    def __init__(self, slots: dict[str, Slot], active: str, max_tries: int = DEFAULT_TRIES) -> None:
        if active not in slots:
            raise ValueError(f"Unknown active slot: {active!r}")
        self.slots = slots
        self.active = active
        self.max_tries = max_tries

    @classmethod
    def fresh(cls, max_tries: int = DEFAULT_TRIES) -> "SlotManager":
        slots = {
            "A": Slot("A", version="1", state=SlotState.HEALTHY, tries_left=max_tries),
            "B": Slot("B"),
        }
        return cls(slots, active="A", max_tries=max_tries)

    def select_boot(self) -> Slot:
        """Return the slot to boot, falling back when the active one is exhausted."""
        current = self.slots[self.active]
        if current.bootable:
            return current
        for name in sorted(self.slots):
            slot = self.slots[name]
            if name != self.active and slot.state is SlotState.HEALTHY and slot.tries_left > 0:
                self.active = name
                return slot
        raise RuntimeError("No bootable slot remains")

    def begin_boot(self, slot_name: str) -> Slot:
        """Record a boot attempt against a slot."""
        slot = self.slots[slot_name]
        if slot.state is SlotState.HEALTHY:
            slot.state = SlotState.BOOTING
        slot.tries_left = max(0, slot.tries_left - 1)
        return slot

    def confirm_success(self, slot_name: str) -> Slot:
        """Mark a boot as good and make it the active slot."""
        slot = self.slots[slot_name]
        slot.state = SlotState.HEALTHY
        slot.tries_left = self.max_tries
        self.active = slot_name
        return slot

    def report_failure(self, slot_name: str) -> Slot:
        """Record a failed boot; retire the slot when no tries remain."""
        slot = self.slots[slot_name]
        if slot.tries_left <= 0:
            slot.state = SlotState.FAILED
        elif slot.state is SlotState.HEALTHY:
            slot.state = SlotState.BOOTING
        return slot

    def update_slot(self) -> Slot:
        """The inactive slot, which is the only safe target for an update."""
        for name in sorted(self.slots):
            if name != self.active:
                return self.slots[name]
        raise RuntimeError("No inactive slot available")

    def stage_update(self, version: str, root_hash: str = "") -> Slot:
        """Write a new image version into the inactive slot and arm its tries."""
        slot = self.update_slot()
        slot.version = version
        slot.root_hash = root_hash
        slot.state = SlotState.BOOTING
        slot.tries_left = self.max_tries
        return slot

    def to_dict(self) -> dict[str, object]:
        return {
            "active": self.active,
            "max_tries": self.max_tries,
            "slots": {
                name: {
                    "name": slot.name,
                    "version": slot.version,
                    "root_hash": slot.root_hash,
                    "state": slot.state.value,
                    "tries_left": slot.tries_left,
                }
                for name, slot in sorted(self.slots.items())
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "SlotManager":
        slots = {
            name: Slot(
                name=item["name"],
                version=item.get("version", ""),
                root_hash=item.get("root_hash", ""),
                state=SlotState(item.get("state", "empty")),
                tries_left=int(item.get("tries_left", 0)),
            )
            for name, item in data["slots"].items()  # type: ignore[union-attr]
        }
        return cls(slots, active=str(data["active"]), max_tries=int(data.get("max_tries", DEFAULT_TRIES)))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "SlotManager":
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))


_BOOT_COUNT_RE = re.compile(r"^(?P<stem>.+?)\+(?P<left>\d+)(?:-(?P<done>\d+))?\.efi$")


def bless_esp_uki(uki_dir: Path, version: str | None = None) -> Path | None:
    """Rename a boot-counted UKI (`name+T-D.efi` -> `name.efi`) to confirm a good boot.

    Matches systemd-boot's Automatic Boot Assessment contract when
    ``systemd-bless-boot`` cannot run (e.g. offline/test ESP directories).
    """
    if not uki_dir.is_dir():
        return None
    for path in sorted(uki_dir.glob("*.efi")):
        m = _BOOT_COUNT_RE.match(path.name)
        if not m:
            continue
        if version and version not in m.group("stem"):
            continue
        target = uki_dir / f"{m.group('stem')}.efi"
        path.rename(target)
        return target
    return None


def invoke_systemd_bless_boot(action: str) -> int | None:
    """Invoke ``systemd-bless-boot good|bad`` if booted via systemd-boot."""
    efivar_glob = list(Path("/sys/firmware/efi/efivars").glob("LoaderBootCountPath-*"))
    if not efivar_glob:
        return None
    res = subprocess.run(["systemd-bless-boot", action], check=False)
    return res.returncode
