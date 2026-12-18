"""Tests for Buzz OS SDDM login screen, KDE lockscreen, and multi-user system."""

from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from users import (  # noqa: E402
    build_account_lock_command,
    build_create_user_command,
    list_desktop_users,
    validate_username,
)

_BUZZ_PATH = ROOT / "buzz-pkg" / "buzz"
_LOADER = SourceFileLoader("buzz_cli_users", str(_BUZZ_PATH))
_SPEC = importlib.util.spec_from_loader("buzz_cli_users", _LOADER)
assert _SPEC is not None and _SPEC.loader is not None
buzz_cli = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(buzz_cli)


class TestLoginLockAndUsers(unittest.TestCase):
    def test_lists_interactive_users_with_roles_and_lock_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            passwd = t / "passwd"
            group = t / "group"
            shadow = t / "shadow"
            passwd.write_text(
                "\n".join(
                    [
                        "root:x:0:0:root:/root:/bin/bash",
                        "sddm:x:101:106:SDDM:/var/lib/sddm:/bin/false",
                        "buzz:x:1000:1000:Buzz OS Admin,,,:/home/buzz:/bin/bash",
                        "guest:x:1001:1001:Guest User,,,:/home/guest:/bin/bash",
                        "nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            group.write_text("sudo:x:27:buzz\nusers:x:100:buzz,guest\n", encoding="utf-8")
            shadow.write_text("buzz:$y$j9T$abc:19000:0:99999:7:::\nguest:!$y$abc:19000:0:99999:7:::\n", encoding="utf-8")

            users = list_desktop_users(passwd, group, shadow)
            self.assertEqual([u.username for u in users], ["buzz", "guest"])
            self.assertEqual(users[0].role, "admin")
            self.assertFalse(users[0].locked)
            self.assertEqual(users[1].role, "standard")
            self.assertTrue(users[1].locked)

    def test_user_validation_and_commands(self) -> None:
        with self.assertRaises(ValueError):
            validate_username("root")
        with self.assertRaises(ValueError):
            validate_username("alice;rm -rf /")

        cmd = build_create_user_command("dev1", "Developer One", admin=True)
        self.assertEqual(cmd[0], "useradd")
        self.assertIn("sudo", cmd[cmd.index("-G") + 1])
        self.assertEqual(build_account_lock_command("guest", True), ["usermod", "-L", "guest"])
        self.assertEqual(buzz_cli.main(["user", "list"]), 0)

    def test_sddm_autologin_live_session_defaults(self) -> None:
        cust = (ROOT / "scripts" / "02-customize.sh").read_text(encoding="utf-8")
        self.assertIn("buzz-live.conf", cust)
        self.assertIn("User=ubuntu", cust)
        self.assertIn("zz-buzz-managed.conf", cust)
        self.assertIn("firefox.desktop", cust)


if __name__ == "__main__":
    unittest.main()
