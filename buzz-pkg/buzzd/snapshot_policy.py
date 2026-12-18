"""Snapper retention policy for Fortress volumes (plan §5.2, FD10)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RetentionPolicy:
    timeline_hourly: int = 0
    timeline_daily: int = 0
    timeline_weekly: int = 0
    timeline_monthly: int = 0
    number_limit: int = 10
    number_limit_important: int = 10

    @property
    def timeline_enabled(self) -> bool:
        return bool(self.timeline_hourly or self.timeline_daily or self.timeline_weekly)


# APP-* domains: 24 hourly, 7 daily, 4 weekly, plus pre/post around transactions.
APP_DOMAINS = RetentionPolicy(24, 7, 4, 0, 24, 7)
# USER-DATA (/home): same breadth, manual snapshot button uses "important".
USER_DATA = RetentionPolicy(24, 7, 4, 0, 24, 7)
# PKG state: no timeline, keep 10 pre/post pairs around catalog/policy changes.
PKG_STATE = RetentionPolicy(0, 0, 0, 0, 10, 10)
# DESKTOP session state: 7 daily.
DESKTOP_SESSION = RetentionPolicy(0, 7, 0, 0, 7, 7)

# Snapper config name -> (subvolume, policy)
VOLUMES: dict[str, tuple[str, RetentionPolicy]] = {
    "var": ("/var", PKG_STATE),
    "home": ("/home", USER_DATA),
    "domains": ("/var/lib/buzz/domains", APP_DOMAINS),
    "session": ("/var/lib/buzz/session", DESKTOP_SESSION),
}


def render_snapper_config(
    subvolume: str,
    policy: RetentionPolicy,
    fstype: str = "btrfs",
    space_limit: str = "0.5",
    free_limit: str = "0.2",
) -> str:
    """Render one /etc/snapper/configs/<name> file."""
    lines = [
        f'SUBVOLUME="{subvolume}"',
        f'FSTYPE="{fstype}"',
        'QGROUP=""',
        f'SPACE_LIMIT="{space_limit}"',
        f'FREE_LIMIT="{free_limit}"',
        'ALLOW_USERS=""',
        'ALLOW_GROUPS=""',
        'SYNC_ACL="no"',
        'BACKGROUND_COMPARISON="yes"',
        'NUMBER_CLEANUP="yes"',
        'NUMBER_MIN_AGE="1800"',
        f'NUMBER_LIMIT="{policy.number_limit}"',
        f'NUMBER_LIMIT_IMPORTANT="{policy.number_limit_important}"',
        f'TIMELINE_CREATE="{"yes" if policy.timeline_enabled else "no"}"',
        'TIMELINE_CLEANUP="yes"',
        'TIMELINE_MIN_AGE="1800"',
        f'TIMELINE_LIMIT_HOURLY="{policy.timeline_hourly}"',
        f'TIMELINE_LIMIT_DAILY="{policy.timeline_daily}"',
        f'TIMELINE_LIMIT_WEEKLY="{policy.timeline_weekly}"',
        f'TIMELINE_LIMIT_MONTHLY="{policy.timeline_monthly}"',
        'TIMELINE_LIMIT_YEARLY="0"',
    ]
    return "\n".join(lines) + "\n"


def write_snapper_configs(root: Path) -> list[Path]:
    """Write all volume configs plus /etc/default/snapper under a rootfs."""
    configs = root / "etc" / "snapper" / "configs"
    configs.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, (subvolume, policy) in VOLUMES.items():
        path = configs / name
        path.write_text(render_snapper_config(subvolume, policy), encoding="utf-8")
        written.append(path)
    default = root / "etc" / "default" / "snapper"
    default.parent.mkdir(parents=True, exist_ok=True)
    default.write_text(f'SNAPPER_CONFIGS="{" ".join(VOLUMES)}"\n', encoding="utf-8")
    written.append(default)
    return written
