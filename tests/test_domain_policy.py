"""Domain policy generation: AppArmor profiles, systemd units, nftables, host allowlists."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from catalog import validate_artifact_host  # noqa: E402
from domain_gen import (  # noqa: E402
    DomainSpec,
    render_apparmor_profile,
    render_nftables_ruleset,
    render_systemd_unit,
)
from state_machine import BuzzTxError  # noqa: E402


class TestDomainPolicy(unittest.TestCase):
    def test_unit_profile_reference_matches_generated_profile(self) -> None:
        spec = DomainSpec(name="vlc", world="wine", network_class="none")
        unit = render_systemd_unit(spec)
        profile = render_apparmor_profile(spec)
        self.assertIn(f"AppArmorProfile={spec.apparmor_profile}", unit)
        self.assertIn(f"profile {spec.apparmor_profile} ", profile)

    def test_offline_profile_has_no_network_rules(self) -> None:
        offline = render_apparmor_profile(DomainSpec(name="vlc", world="wine"))
        self.assertNotIn("network inet", offline)
        self.assertIn("deny /home/**", offline)

    def test_online_profile_grants_network(self) -> None:
        online = render_apparmor_profile(DomainSpec(name="browser", world="linux", network_class="web"))
        self.assertIn("network inet stream,", online)
        self.assertIn("network inet6 stream,", online)

    def test_profile_denies_other_worlds_but_not_own(self) -> None:
        spec = DomainSpec(name="notes", world="linux")
        profile = render_apparmor_profile(spec)
        self.assertIn(f"{spec.subvolume_path}/** rwklix,", profile)
        self.assertIn("deny /var/lib/buzz/domains/wine/**", profile)
        self.assertIn("deny /var/lib/buzz/domains/android/**", profile)
        self.assertNotIn("deny /var/lib/buzz/domains/linux/**", profile)

    def test_nftables_uses_valid_cgroup_match(self) -> None:
        rules = render_nftables_ruleset(
            [DomainSpec(name="browser", world="linux", network_class="web")]
        )
        self.assertIn('socket cgroupv2 level 2 "buzz.slice/app-linux-browser.service"', rules)
        self.assertNotIn('cgroup2 "dom.', rules)

    def test_host_allowlist_fails_closed_for_network_artifacts(self) -> None:
        with self.assertRaises(BuzzTxError):
            validate_artifact_host("https://evil.example.net/app.exe", ())
        # Non-network references (Flatpak/Waydroid IDs) are unaffected.
        validate_artifact_host("org.mozilla.firefox", ())
        validate_artifact_host("https://mirror.example.org/app.exe", ("mirror.example.org",))


if __name__ == "__main__":
    unittest.main()
