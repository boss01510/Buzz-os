"""D-Bus client and Qt QML bridge binding Buzz Store QML to org.buzzos.pkg (Phase F6)."""

from __future__ import annotations

import json
import os
from typing import Any

SERVICE_NAME = "org.buzzos.pkg"
MANAGER_PATH = "/org/buzzos/pkg"
MANAGER_IFACE = "org.buzzos.pkg.Manager"


class StoreDBusClient:
    """Thin client calling org.buzzos.pkg.Manager over Gio system/session D-Bus."""

    def __init__(self, bus_type: str | None = None, proxy: Any | None = None) -> None:
        self.bus_type = bus_type or ("session" if os.environ.get("BUZZD_BUS") == "session" else "system")
        self._proxy = proxy

    def _get_proxy(self) -> Any:
        if self._proxy is not None:
            return self._proxy
        from gi.repository import Gio

        gio_bus = Gio.BusType.SESSION if self.bus_type == "session" else Gio.BusType.SYSTEM
        self._proxy = Gio.DBusProxy.new_for_bus_sync(
            gio_bus,
            Gio.DBusProxyFlags.NONE,
            None,
            SERVICE_NAME,
            MANAGER_PATH,
            MANAGER_IFACE,
            None,
        )
        return self._proxy

    def _call(self, method: str, sig: str, *args: object) -> Any:
        from gi.repository import GLib

        proxy = self._get_proxy()
        variant = GLib.Variant(sig, args) if sig else None
        result = proxy.call_sync(method, variant, 0, 30000, None)
        return result.unpack()

    def search(self, query: str, runtime: str = "", category: str = "", trust: str = "") -> list[dict[str, Any]]:
        (rows,) = self._call("Search", "(ssss)", query, runtime, category, trust)
        return [json.loads(r) for r in rows]

    def info(self, app_id: str) -> dict[str, Any]:
        (payload,) = self._call("Info", "(s)", app_id)
        return json.loads(payload)

    def store_rows(self) -> list[dict[str, Any]]:
        (payload,) = self._call("StoreRows", "")
        return json.loads(payload)

    def install(self, app_id: str, runtime: str = "", grants: dict[str, object] | None = None) -> dict[str, Any]:
        (payload,) = self._call("Install", "(sss)", app_id, runtime, json.dumps(grants or {}))
        return json.loads(payload)

    def remove(self, app_id: str) -> bool:
        (removed,) = self._call("Remove", "(s)", app_id)
        return bool(removed)

    def list_domains(self) -> list[dict[str, Any]]:
        (payload,) = self._call("ListDomains", "")
        return json.loads(payload)

    def freeze_domain(self, domain: str, reason: str = "hud:manual") -> dict[str, Any]:
        (payload,) = self._call("FreezeDomain", "(ss)", domain, reason)
        return json.loads(payload)

    def unfreeze_domain(self, domain: str) -> dict[str, Any]:
        (payload,) = self._call("UnfreezeDomain", "(s)", domain)
        return json.loads(payload)

    def restore_domain(self, domain: str, snapshot_id: str) -> dict[str, Any]:
        (payload,) = self._call("RestoreDomain", "(ss)", domain, snapshot_id)
        return json.loads(payload)


def create_qt_bridge(client: StoreDBusClient | None = None) -> Any:
    """Create a Qt QObject context property ('buzzStoreBridge') when PySide6 or PyQt6 is present."""
    dbus_client = client or StoreDBusClient()
    qt_mod = None
    for candidate in ("PySide6.QtCore", "PyQt6.QtCore"):
        try:
            qt_mod = __import__(candidate, fromlist=["QObject", "Slot"])
            break
        except ImportError:
            continue
    if qt_mod is None:
        raise RuntimeError("PySide6 or PyQt6 is required to host BuzzStore.qml directly")

    QObject = qt_mod.QObject
    Slot = getattr(qt_mod, "Slot", None) or getattr(qt_mod, "pyqtSlot")

    class BuzzStoreQObject(QObject):
        @Slot(result=str)
        def storeRowsJson(self) -> str:
            return json.dumps(dbus_client.store_rows())

        @Slot(str, str, result=str)
        def searchJson(self, query: str, runtime: str) -> str:
            return json.dumps(dbus_client.search(query, runtime=runtime))

        @Slot(str, str, result=str)
        def installApp(self, app_id: str, runtime: str) -> str:
            return json.dumps(dbus_client.install(app_id, runtime))

        @Slot(str, result=bool)
        def removeApp(self, app_id: str) -> bool:
            return dbus_client.remove(app_id)

        @Slot(result=str)
        def listDomainsJson(self) -> str:
            return json.dumps(dbus_client.list_domains())

        @Slot(str, str, result=str)
        def freezeDomain(self, domain: str, reason: str) -> str:
            return json.dumps(dbus_client.freeze_domain(domain, reason))

        @Slot(str, result=str)
        def unfreezeDomain(self, domain: str) -> str:
            return json.dumps(dbus_client.unfreeze_domain(domain))

        @Slot(str, str, result=str)
        def restoreDomain(self, domain: str, snapshot_id: str) -> str:
            return json.dumps(dbus_client.restore_domain(domain, snapshot_id))

    return BuzzStoreQObject()


def main() -> int:  # pragma: no cover - GUI entry point
    from pathlib import Path
    import sys

    for candidate, mod in (("PySide6", "PySide6"), ("PyQt6", "PyQt6")):
        try:
            qtw = __import__(f"{mod}.QtWidgets", fromlist=["QApplication"])
            qtq = __import__(f"{mod}.QtQml", fromlist=["QQmlApplicationEngine"])
            break
        except ImportError:
            continue
    else:
        raise SystemExit("Install PySide6 or PyQt6 to launch Buzz Store")

    app = qtw.QApplication(sys.argv)
    engine = qtq.QQmlApplicationEngine()
    bridge = create_qt_bridge()
    engine.rootContext().setContextProperty("buzzStoreBridge", bridge)
    engine.load(str(Path(__file__).with_name("BuzzStore.qml")))
    if not engine.rootObjects():
        return 1
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
