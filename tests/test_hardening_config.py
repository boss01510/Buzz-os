"""Static checks for F3 hardening configuration (sysctls, MAC randomization, Bluetooth)."""

from __future__ import annotations

import configparser
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _sysctl(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


class TestHardeningConfig(unittest.TestCase):
    def test_sysctl_hardening_keys(self) -> None:
        values = _sysctl(ROOT / "config" / "sysctl" / "90-buzz-hardening.conf")
        self.assertEqual(values["kernel.kptr_restrict"], "2")
        self.assertEqual(values["kernel.unprivileged_bpf_disabled"], "1")
        self.assertEqual(values["kernel.yama.ptrace_scope"], "1")
        self.assertEqual(values["kernel.apparmor_restrict_unprivileged_userns"], "1")
        self.assertEqual(values["net.ipv4.tcp_syncookies"], "1")
        self.assertEqual(values["fs.suid_dumpable"], "0")

    def test_networkmanager_mac_randomization(self) -> None:
        parser = configparser.ConfigParser()
        parser.read(ROOT / "config" / "NetworkManager" / "00-buzz-mac.conf")
        self.assertEqual(parser["device"]["wifi.scan-rand-mac-address"], "yes")
        self.assertEqual(parser["connection"]["wifi.cloned-mac-address"], "random")

    def test_customize_installs_configs_and_keeps_bluetooth_off(self) -> None:
        script = (ROOT / "scripts" / "02-customize.sh").read_text(encoding="utf-8")
        self.assertIn("00-buzz-mac.conf", script)
        self.assertIn("90-buzz-hardening.conf", script)
        self.assertNotIn("bluetooth.target.wants/bluetooth.service", script)
        self.assertIn("AutoEnable=false", script)


if __name__ == "__main__":
    unittest.main()
