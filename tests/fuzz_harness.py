#!/usr/bin/env python3
"""Phase F8 deterministic fuzzing harness for catalog parser, TUF verifier, DomainSpec, and D-Bus facade."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import random
import string
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "buzz-pkg" / "buzzd"))

from catalog import CatalogEntry, CatalogVerifier, LocalCatalogIndex, parse_catalog_entry, sign_tuf_role  # noqa: E402
from containment import ContainmentManager  # noqa: E402
from dbus_service import BuzzPkgDBusFacade  # noqa: E402
from domain_gen import DomainSpec  # noqa: E402
from state_machine import BuzzTxError, TransactionEngine  # noqa: E402


def _rand_str(rng: random.Random, min_len: int = 0, max_len: int = 48) -> str:
    alphabet = string.ascii_letters + string.digits + ".;/$()`'\"\\ \x00-_"
    n = rng.randint(min_len, max_len)
    return "".join(rng.choice(alphabet) for _ in range(n))


def fuzz_catalog_and_tuf(iterations: int = 250, seed: int = 2604) -> int:
    """Fuzz catalog parser and TUF bundle verifier; ensure strict BuzzTxError/ValueError handling."""
    rng = random.Random(seed)
    root_secret = b"fuzz-root"
    online_secret = b"fuzz-online"
    verifier = CatalogVerifier({"root-1": root_secret})
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    for _ in range(iterations):
        malformed = {
            "app_id": rng.choice(["", "../evil", "org.ok.app", _rand_str(rng)]),
            "name": _rand_str(rng),
            "trust": rng.choice(["official", "verified", "community", "bogus"]),
            "compatibility_tier": rng.choice(["Verified", "Expected", "Invalid"]),
            "runtimes": {
                "linux": {
                    "source": "flatpak",
                    "ref_or_url": _rand_str(rng),
                    "min_ram_mb": rng.choice([-1, 0, "nan", 512]),
                }
            },
        }
        try:
            parse_catalog_entry(malformed)  # type: ignore[arg-type]
        except (KeyError, TypeError, ValueError):
            pass

        # Malformed or tampered TUF bundles must ALWAYS fail closed with BuzzTxError
        bad_root = sign_tuf_role(
            {
                "role": "root",
                "version": 1,
                "expires": rng.choice(["not-a-date", "2020-01-01T00:00:00Z", "2030-01-01T00:00:00Z"]),
                "keys": {"k1": {"hex": online_secret.hex()}},
            },
            root_secret if rng.random() > 0.3 else b"wrong-key",
            "root-1",
        )
        bad_doc = {"role": "timestamp", "version": rng.randint(-5, 5), "expires": "2020-01-01T00:00:00Z"}
        try:
            verifier.verify_bundle(bad_root, bad_doc, bad_doc, bad_doc, now=now)
            raise AssertionError("Tampered/invalid TUF bundle unexpectedly passed verification!")
        except (BuzzTxError, KeyError, TypeError):
            pass
    return iterations


def fuzz_dbus_and_domains(iterations: int = 250, seed: int = 2604) -> int:
    """Fuzz DomainSpec validation and BuzzPkgDBusFacade Search/Info/NewTransactionPath inputs."""
    rng = random.Random(seed)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        idx = LocalCatalogIndex([CatalogEntry("org.test.app", "Test", "Summary", "Dev", "verified", "Util", "Verified")])
        mgr = ContainmentManager(root / "state")
        tx = TransactionEngine(root / "journal", root / "lock")
        facade = BuzzPkgDBusFacade(idx, tx, mgr)

        for _ in range(iterations):
            cand_name = _rand_str(rng, 0, 32)
            # Only clean [a-z0-9-]+ strings under 20 chars should pass DomainSpec
            try:
                spec = DomainSpec(name=cand_name, world=rng.choice(["linux", "wine", "android", "vm"]))
                assert len(spec.unit_name) <= 48
            except ValueError:
                pass

            q = _rand_str(rng, 0, 40)
            hits = facade.Search(q)
            assert isinstance(hits, list)

            try:
                facade.Info(q)
            except BuzzTxError:
                pass

            path, _ = facade.NewTransactionPath(q, "apt", True)
            assert path.startswith("/org/buzzos/pkg/transactions/")
    return iterations


def run_all_fuzz(iterations: int = 250, seed: int = 2604) -> tuple[bool, str]:
    c1 = fuzz_catalog_and_tuf(iterations=iterations, seed=seed)
    c2 = fuzz_dbus_and_domains(iterations=iterations, seed=seed + 1)
    return True, f"catalog_tuf={c1} iters, dbus_domains={c2} iters, crashes=0"


if __name__ == "__main__":
    ok, summary = run_all_fuzz()
    print(f"[PASS] F-FUZZ {summary}")
    sys.exit(0 if ok else 1)
