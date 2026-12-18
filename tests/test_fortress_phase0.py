"""Phase F0 validation tests for Buzz OS Fortress configs, contrast, and policy."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "branding"))
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from domain_gen import (  # noqa: E402
    DomainSpec,
    render_nftables_ruleset,
    render_systemd_unit,
)
from verify_contrast import contrast_ratio, verify_tokens  # noqa: E402


class TestPhaseF0Baseline(unittest.TestCase):
    def test_wcag_contrast_passes_all_required_pairs(self) -> None:
        self.assertTrue(verify_tokens(ROOT / "branding" / "tokens.json"))
        # Dark background (#14161B) on Amber accent (#FFB300) >= 10.0
        self.assertGreater(contrast_ratio("#14161B", "#FFB300"), 10.0)
        # Forbidden pair: light text on amber must never become usable.
        self.assertLess(contrast_ratio("#E8E6E1", "#FFB300"), 4.5)

    def test_os_env_contains_rev5_pins(self) -> None:
        env_text = (ROOT / "config" / "os.env").read_text(encoding="utf-8")
        for expected in (
            'BASE_SUITE="resolute"',
            'DESKTOP_SESSION="wayland"',
            'SNAPD_ENABLED="false"',
            'RAM_FLOOR_FEATHER_MB="2048"',
            'RAM_MIN_FORTRESS_MB="8192"',
            'DISK_FLOOR_GB="32"',
            'WINE_DEFAULT_NETWORK="offline"',
            'WINE_DEFAULT_MEMORY_MB="1024"',
            'VERIFIED_BASE_MODE="uki-verity-ab"',
            'SECURE_BOOT_MODE="shim-systemd-boot-mok"',
            'RUNTIME_SYSTEM_APT="false"',
            'SNAPSHOT_MODE="host-managed"',
            'TPM2_PCRS="4+7+14"',
        ):
            self.assertIn(expected, env_text)

    def test_wine_domain_unit_defaults_offline_and_1g(self) -> None:
        spec = DomainSpec(name="vlc", world="wine")
        unit = render_systemd_unit(spec)
        self.assertIn("User=buzz-wine-vlc", unit)
        self.assertIn("MemoryMax=1024M", unit)
        self.assertIn("PrivateNetwork=yes", unit)
        self.assertIn("Slice=buzz.slice", unit)
        self.assertIn("ReadWritePaths=/var/lib/buzz/domains/wine/vlc", unit)
        self.assertIn("DevicePolicy=closed", unit)
        self.assertIn("DeviceAllow=/dev/dri/renderD128 rw", unit)
        self.assertIn("NoNewPrivileges=yes", unit)
        self.assertIn("AppArmorProfile=buzz-dom-wine-vlc", unit)

    def test_online_and_vm_units_get_expected_network_and_devices(self) -> None:
        online = render_systemd_unit(
            DomainSpec(name="firefox", world="linux", network_class="web")
        )
        self.assertIn("PrivateNetwork=no", online)
        self.assertIn(
            "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6", online
        )

        vm = render_systemd_unit(DomainSpec(name="win11", world="vm"))
        self.assertIn("MemoryMax=4096M", vm)
        self.assertIn("DeviceAllow=/dev/kvm rw", vm)

        android = render_systemd_unit(DomainSpec(name="notes", world="android"))
        self.assertIn("MemoryMax=2048M", android)

    def test_worlds_do_not_share_subvolumes_and_usernames_fit_limit(self) -> None:
        wine = DomainSpec(name="shared", world="wine")
        linux = DomainSpec(name="shared", world="linux")
        self.assertNotEqual(wine.subvolume_path, linux.subvolume_path)

        long_spec = DomainSpec(name="a" * 24, world="android")
        self.assertLessEqual(len(long_spec.user_name), 31)
        self.assertTrue(long_spec.user_name.startswith("buzz-android-"))

    def test_nftables_ruleset_default_deny_and_valid_cgroup_match(self) -> None:
        rules = render_nftables_ruleset(
            [
                DomainSpec(name="vlc", world="wine", network_class="none"),
                DomainSpec(name="firefox", world="linux", network_class="web"),
                DomainSpec(name="updater", world="linux", network_class="updates"),
            ]
        )
        self.assertIn("type filter hook input priority 0; policy drop;", rules)
        self.assertIn("type filter hook output priority 0; policy drop;", rules)
        self.assertIn('oif "lo" accept', rules)
        self.assertIn("# dom.wine-vlc: offline (no host egress rule)", rules)
        self.assertIn(
            'socket cgroupv2 level 2 "buzz.slice/app-linux-firefox.service" '
            "tcp dport { 80, 443 } accept",
            rules,
        )
        self.assertIn(
            'socket cgroupv2 level 2 "buzz.slice/app-linux-firefox.service" '
            "ip daddr 127.0.0.53 udp dport 53 accept",
            rules,
        )
        self.assertIn("ip daddr @buzz_updates_v4", rules)
        self.assertIn("ip6 daddr @buzz_updates_v6", rules)
        # The old invalid syntax and unrestricted web accept must be gone.
        self.assertNotIn('cgroup2 "dom.', rules)
        self.assertNotIn(
            'socket cgroupv2 level 2 "buzz.slice/app-linux-firefox.service" accept',
            rules,
        )

    def test_generated_nftables_is_accepted_by_nft_syntax_check(self) -> None:
        nft = shutil.which("nft")
        if not nft or not Path("/sys/fs/cgroup/user.slice").exists():
            self.skipTest("nft or a sample cgroup path is unavailable")

        rules = render_nftables_ruleset(
            [
                DomainSpec(name="vlc", world="wine", network_class="none"),
                DomainSpec(name="firefox", world="linux", network_class="web"),
                DomainSpec(name="updater", world="linux", network_class="updates"),
                DomainSpec(name="desktop", world="linux", network_class="desktop"),
            ]
        )
        # The generated paths do not exist before first boot, so validate the
        # ruleset grammar with an existing sample cgroup path substituted.
        sanitized = re.sub(
            r'socket cgroupv2 level \d+ "[^"]+"',
            'socket cgroupv2 level 1 "user.slice"',
            rules,
        )
        with tempfile.NamedTemporaryFile(
            "w", suffix=".nft", delete=False, encoding="utf-8"
        ) as fh:
            fh.write(sanitized)
            path = fh.name
        try:
            cmd = [nft, "-c", "-f", path]
            if os.geteuid() != 0 and shutil.which("unshare"):
                cmd = ["unshare", "-rn", *cmd]
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0 and (
                "Operation not permitted" in result.stderr
                or "unshare" in result.stderr
            ):
                self.skipTest(f"nft check unavailable here: {result.stderr.strip()}")
            self.assertEqual(0, result.returncode, result.stderr)
        finally:
            Path(path).unlink(missing_ok=True)

    def test_generated_systemd_unit_is_accepted_by_systemd_analyze(self) -> None:
        analyze = shutil.which("systemd-analyze")
        if not analyze:
            self.skipTest("systemd-analyze unavailable")
        spec = DomainSpec(name="vlc", world="wine")
        unit_text = render_systemd_unit(spec).replace(
            "/usr/lib/buzz/domain-run", "/bin/true"
        )
        with tempfile.TemporaryDirectory() as tmp:
            unit_path = Path(tmp) / spec.unit_name
            unit_path.write_text(unit_text, encoding="utf-8")
            result = subprocess.run(
                [analyze, "verify", str(unit_path)],
                capture_output=True,
                text=True,
            )
            if result.returncode != 0 and "Read-only file system" in result.stderr:
                self.skipTest(f"systemd-analyze unavailable in read-only sandbox: {result.stderr.strip()}")
            self.assertEqual(0, result.returncode, result.stderr)

    def test_invalid_domain_name_rejected(self) -> None:
        with self.assertRaises(ValueError):
            DomainSpec(name="../escape", world="linux")


if __name__ == "__main__":
    unittest.main()
