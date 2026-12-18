"""D-Bus manager facade for org.buzzos.pkg (Rev 3 Tables 11-12, Rev 4 §6).

The facade is pure Python so it can be unit-tested without a bus. ``run_daemon``
owns the well-known name ``org.buzzos.pkg`` on the system bus via Gio when
python3-gi is available, and degrades to a signal-driven stub otherwise.
"""

from __future__ import annotations

from dataclasses import asdict
import json
import os
from pathlib import Path
import signal
import sys
import uuid

from catalog import LocalCatalogIndex, parse_catalog_entry
from containment import (
    BtrfsSubvolumeStore,
    ContainmentManager,
    default_host_ops,
    default_policy_installer,
)
from package_service import (
    build_backends,
    default_snapshotter,
    install_app,
    installed_domains,
    machine_facts,
    remove_app,
)
from state_machine import BuzzTxError, TransactionEngine, TxRecord
from store_model import build_store_rows

SERVICE_NAME = "org.buzzos.pkg"
MANAGER_PATH = "/org/buzzos/pkg"

# D-Bus types are kept simple and stable: JSON strings for structured payloads,
# arrays of JSON strings for search hits, and a (path, tx_id) pair for new
# transactions. This avoids leaking Python dataclasses over the wire.
INTROSPECTION_XML = """<!DOCTYPE node PUBLIC
 "-//freedesktop//DTD D-BUS Object Introspection 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/introspect.dtd">
<node>
  <interface name="org.buzzos.pkg.Manager">
    <method name="Search">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="as" direction="out"/>
    </method>
    <method name="Info">
      <arg type="s" direction="in"/>
      <arg type="s" direction="out"/>
    </method>
    <method name="NewTransactionPath">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="b" direction="in"/>
      <arg type="s" direction="out"/>
      <arg type="s" direction="out"/>
    </method>
    <method name="FreezeDomain">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="s" direction="out"/>
    </method>
    <method name="Install">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="s" direction="out"/>
    </method>
    <method name="Remove">
      <arg type="s" direction="in"/>
      <arg type="b" direction="out"/>
    </method>
    <method name="ListInstalled">
      <arg type="as" direction="out"/>
    </method>
    <method name="StoreRows">
      <arg type="s" direction="out"/>
    </method>
    <method name="ListDomains">
      <arg type="s" direction="out"/>
    </method>
    <method name="UnfreezeDomain">
      <arg type="s" direction="in"/>
      <arg type="s" direction="out"/>
    </method>
    <method name="RestoreDomain">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="s" direction="out"/>
    </method>
  </interface>
</node>
"""


class BuzzPkgDBusFacade:
    """Method router backing org.buzzos.pkg without shell interpolation."""

    SERVICE_NAME = SERVICE_NAME
    MANAGER_PATH = MANAGER_PATH

    def __init__(
        self,
        index: LocalCatalogIndex,
        tx_engine: TransactionEngine,
        containment: ContainmentManager,
        backends=None,
        facts=None,
        snapshotter=None,
    ) -> None:
        self.index = index
        self.tx_engine = tx_engine
        self.containment = containment
        self.backends = backends
        self.facts = facts
        self.snapshotter = snapshotter

    def Search(
        self,
        query: str,
        runtime: str | None = None,
        category: str | None = None,
        trust: str | None = None,
    ) -> list[dict[str, str]]:
        hits = self.index.search(query, runtime=runtime, category=category, trust=trust)
        return [
            {"app_id": e.app_id, "name": e.name, "trust": e.trust}
            for e in hits
        ]

    def Info(self, app_id: str) -> dict[str, object]:
        entry = self.index.get(app_id)
        return {
            "app_id": entry.app_id,
            "name": entry.name,
            "summary": entry.summary,
            "developer": entry.developer,
            "trust": entry.trust,
            "compatibility_tier": entry.compatibility_tier,
            "runtimes": {k: asdict(v) for k, v in entry.runtimes.items()},
        }

    def NewTransactionPath(self, app_id: str, runtime: str, system_level: bool) -> tuple[str, TxRecord]:
        tx_id = uuid.uuid4().hex[:12]
        rec = TxRecord(tx_id=tx_id, app_id=app_id, runtime=runtime, system_level=system_level)
        return f"/org/buzzos/pkg/transactions/{tx_id}", rec

    def FreezeDomain(self, domain: str, reason: str) -> dict[str, object]:
        rec, ms = self.containment.freeze(domain, reason)
        return {"domain": rec.name, "state": rec.state.value, "freeze_ms": ms}

    def Install(self, app_id: str, runtime: str = "", grants_json: str = "{}") -> str:
        if self.backends is None:
            raise BuzzTxError("backend_error", "Package backends are not available")
        try:
            grants = json.loads(grants_json) if grants_json else {}
        except json.JSONDecodeError as exc:
            raise BuzzTxError("backend_error", f"Malformed grants JSON: {exc}") from exc
        record = install_app(
            self.index,
            self.backends,
            self.tx_engine,
            app_id,
            runtime or None,
            self.facts,
            grants,
            self.snapshotter,
        )
        return json.dumps(
            {
                "tx_id": record.tx_id,
                "state": record.state.value,
                "error_code": record.error_code,
                "error_message": record.error_message,
            }
        )

    def Remove(self, app_id: str) -> bool:
        if self.backends is None:
            return False
        return remove_app(self.backends, app_id)

    def ListInstalled(self) -> list[str]:
        if self.backends is None:
            return []
        return [f"{name}:{domain.name}" for name, domain in installed_domains(self.backends)]

    def StoreRows(self) -> list[dict[str, object]]:
        installed = (
            [domain.name for _, domain in installed_domains(self.backends)]
            if self.backends is not None
            else []
        )
        ram_mb = int(getattr(self.facts, "ram_mb", 2048)) if self.facts is not None else 2048
        hw_virt = bool(getattr(self.facts, "hw_virt", False)) if self.facts is not None else False
        return build_store_rows(
            self.index.search("", limit=10000),
            installed_domains=installed,
            ram_mb=ram_mb,
            hw_virt=hw_virt,
        )

    def ListDomains(self) -> list[dict[str, object]]:
        return [
            {
                "name": rec.name,
                "world": rec.world,
                "state": rec.state.value,
                "network": rec.network,
                "latest_snapshot": rec.latest_snapshot,
                "freeze_reason": rec.freeze_reason,
            }
            for rec in self.containment.list_domains()
        ]

    def UnfreezeDomain(self, domain: str) -> dict[str, object]:
        rec = self.containment.unfreeze_false_alarm(domain)
        return {"domain": rec.name, "state": rec.state.value}

    def RestoreDomain(self, domain: str, snapshot_id: str) -> dict[str, object]:
        self.containment.restore(domain, snapshot_id)
        rec = self.containment.resume(domain)
        return {"domain": rec.name, "state": rec.state.value, "snapshot_id": snapshot_id}


def _invoke(facade: BuzzPkgDBusFacade, method_name: str, args: list[object], GLib) -> object:
    """Adapt facade results to D-Bus variants described by INTROSPECTION_XML."""
    if method_name == "Search":
        hits = facade.Search(*args)
        return GLib.Variant("(as)", ([json.dumps(h) for h in hits],))
    if method_name == "Info":
        return GLib.Variant("(s)", (json.dumps(facade.Info(*args)),))
    if method_name == "NewTransactionPath":
        path, rec = facade.NewTransactionPath(*args)
        return GLib.Variant("(ss)", (path, rec.tx_id))
    if method_name == "FreezeDomain":
        return GLib.Variant("(s)", (json.dumps(facade.FreezeDomain(*args)),))
    if method_name == "Install":
        return GLib.Variant("(s)", (facade.Install(*args),))
    if method_name == "Remove":
        return GLib.Variant("(b)", (facade.Remove(*args),))
    if method_name == "ListInstalled":
        return GLib.Variant("(as)", (facade.ListInstalled(),))
    if method_name == "StoreRows":
        return GLib.Variant("(s)", (json.dumps(facade.StoreRows()),))
    if method_name == "ListDomains":
        return GLib.Variant("(s)", (json.dumps(facade.ListDomains()),))
    if method_name == "UnfreezeDomain":
        return GLib.Variant("(s)", (json.dumps(facade.UnfreezeDomain(*args)),))
    if method_name == "RestoreDomain":
        return GLib.Variant("(s)", (json.dumps(facade.RestoreDomain(*args)),))
    raise ValueError(f"Unknown D-Bus method: {method_name}")


def _run_gio(facade: BuzzPkgDBusFacade, Gio, GLib) -> None:
    loop = GLib.MainLoop()
    node = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION_XML)

    def on_method_call(
        _conn, _sender, _path, _iface, method_name, parameters, invocation
    ) -> None:
        try:
            reply = _invoke(facade, method_name, list(parameters.unpack()), GLib)
        except BuzzTxError as exc:
            invocation.return_dbus_error(
                "org.buzzos.pkg.Error",
                f"{exc.code}: {exc.detail or exc.policy.user_message}",
            )
            return
        except Exception as exc:  # noqa: BLE001 - never leak a traceback over the bus
            invocation.return_dbus_error("org.buzzos.pkg.Error", f"backend_error: {exc}")
            return
        invocation.return_value(reply)

    def on_bus_acquired(connection, _name: str) -> None:
        connection.register_object(
            MANAGER_PATH, node.interfaces[0], on_method_call, None, None
        )

    def on_name_lost(_conn, _name: str) -> None:
        print(f"[buzzd] lost D-Bus name {SERVICE_NAME}; exiting", file=sys.stderr)
        loop.quit()

    bus_type = Gio.BusType.SESSION if os.environ.get("BUZZD_BUS") == "session" else Gio.BusType.SYSTEM
    Gio.bus_own_name(
        bus_type,
        SERVICE_NAME,
        Gio.BusNameOwnerFlags.NONE,
        on_bus_acquired,
        None,
        on_name_lost,
    )
    loop.run()


def _run_signal_fallback() -> None:
    """Keep the unit alive on dev hosts without python3-gi, but say so loudly."""
    print(
        "[buzzd] python3-gi unavailable; D-Bus interface is NOT served",
        file=sys.stderr,
    )
    stop = False

    def _handle(_signum: int, _frame: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    while not stop:
        signal.pause()


def load_default_catalog(catalog_dir: Path | None = None) -> LocalCatalogIndex:
    """Load catalog entries from BUZZ_CATALOG_DIR, /usr/share/buzz/catalog/entries, or repo."""
    candidates = [
        catalog_dir,
        Path(os.environ["BUZZ_CATALOG_DIR"]) if os.environ.get("BUZZ_CATALOG_DIR") else None,
        Path("/usr/share/buzz/catalog/entries"),
        Path(__file__).resolve().parents[2] / "catalog" / "entries",
    ]
    entries = []
    for candidate in candidates:
        if candidate is not None and candidate.is_dir():
            for path in sorted(candidate.glob("*.json")):
                entries.append(parse_catalog_entry(json.loads(path.read_text(encoding="utf-8"))))
            break
    return LocalCatalogIndex(entries)


def run_daemon(
    state_root: Path | None = None,
    journal_root: Path | None = None,
    lock_path: Path | None = None,
    catalog_dir: Path | None = None,
) -> None:
    """Recover incomplete transactions on startup, then serve org.buzzos.pkg."""
    s_root = state_root or Path(os.environ.get("BUZZ_STATE_ROOT", "/var/lib/buzz"))
    j_root = journal_root or Path(os.environ.get("BUZZ_JOURNAL_ROOT", "/var/lib/buzzd/journal"))
    l_path = lock_path or Path(os.environ.get("BUZZ_LOCK_PATH", "/run/buzzd/lock"))
    mgr = ContainmentManager(
        s_root,
        store=BtrfsSubvolumeStore(s_root / "storage"),
        host_ops=default_host_ops(),
        policy=default_policy_installer(),
    )
    tx_engine = TransactionEngine(j_root, l_path)
    tx_engine.recover_incomplete(lambda _rec: None)
    facade = BuzzPkgDBusFacade(
        load_default_catalog(catalog_dir),
        tx_engine,
        mgr,
        backends=build_backends(s_root),
        facts=machine_facts(s_root),
        snapshotter=default_snapshotter(),
    )

    try:
        from gi.repository import Gio, GLib
    except ImportError:
        _run_signal_fallback()
        return

    _run_gio(facade, Gio, GLib)


if __name__ == "__main__":
    run_daemon()
