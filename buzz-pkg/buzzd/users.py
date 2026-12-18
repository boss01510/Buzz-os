"""Buzz OS multi-user account & lock-screen helpers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
from typing import Callable

USER_NAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,30}$")
NOLOGIN_SHELLS = {"/bin/false", "/sbin/nologin", "/usr/sbin/nologin"}
STANDARD_GROUPS = ("users", "video", "render", "audio")
ADMIN_GROUPS = ("sudo", "adm", "cdrom", "dip", "plugdev", *STANDARD_GROUPS)


@dataclass(frozen=True)
class DesktopUser:
    username: str
    uid: int
    full_name: str
    home: str
    shell: str
    role: str  # admin | standard
    locked: bool = False


def validate_username(username: str) -> str:
    if not USER_NAME_RE.match(username) or username == "root":
        raise ValueError(f"Invalid desktop username: {username!r}")
    return username


def _read_sudo_members(group_file: Path) -> set[str]:
    if not group_file.is_file():
        return set()
    for line in group_file.read_text(encoding="utf-8").splitlines():
        parts = line.split(":")
        if len(parts) >= 4 and parts[0] == "sudo":
            return {m for m in parts[3].split(",") if m}
    return set()


def _read_locked_users(shadow_file: Path) -> set[str]:
    if not shadow_file.is_file():
        return set()
    try:
        lines = shadow_file.read_text(encoding="utf-8").splitlines()
    except PermissionError:
        return set()
    locked: set[str] = set()
    for line in lines:
        parts = line.split(":")
        if len(parts) >= 2 and parts[1].startswith(("!", "*")):
            locked.add(parts[0])
    return locked


def list_desktop_users(
    passwd_file: Path = Path("/etc/passwd"),
    group_file: Path = Path("/etc/group"),
    shadow_file: Path = Path("/etc/shadow"),
) -> list[DesktopUser]:
    """Enumerate interactive desktop user accounts (1000 <= UID < 60000)."""
    if not passwd_file.is_file():
        return []
    admins = _read_sudo_members(group_file)
    locked_accounts = _read_locked_users(shadow_file)
    users: list[DesktopUser] = []
    for raw in passwd_file.read_text(encoding="utf-8").splitlines():
        if not raw or raw.startswith("#"):
            continue
        parts = raw.split(":")
        if len(parts) < 7:
            continue
        uname, _, uid_str, _, gecos, home, shell = parts[:7]
        try:
            uid = int(uid_str)
        except ValueError:
            continue
        if not (1000 <= uid < 60000) or shell in NOLOGIN_SHELLS:
            continue
        full_name = gecos.split(",")[0] or uname
        role = "admin" if uname in admins else "standard"
        users.append(
            DesktopUser(
                username=uname,
                uid=uid,
                full_name=full_name,
                home=home,
                shell=shell,
                role=role,
                locked=uname in locked_accounts,
            )
        )
    return sorted(users, key=lambda u: u.uid)


def build_create_user_command(username: str, full_name: str, admin: bool = False) -> list[str]:
    """Build validated useradd command for creating a new desktop user."""
    clean = validate_username(username)
    groups = ",".join(ADMIN_GROUPS if admin else STANDARD_GROUPS)
    return [
        "useradd",
        "-m",
        "-s",
        "/bin/bash",
        "-c",
        full_name or clean,
        "-G",
        groups,
        clean,
    ]


def build_account_lock_command(username: str, lock: bool) -> list[str]:
    """Build usermod command to lock or unlock a user account."""
    clean = validate_username(username)
    return ["usermod", "-L" if lock else "-U", clean]


def run_user_command(
    cmd: list[str],
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
) -> subprocess.CompletedProcess[str]:
    exec_fn = runner or (lambda args: subprocess.run(args, capture_output=True, text=True, check=True))
    return exec_fn(cmd)
