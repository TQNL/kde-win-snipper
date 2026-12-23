"""Windows-11-style post-snip toast notification via exact D-Bus (susssasa{sv}i) signature."""

from __future__ import annotations

from pathlib import Path
import sys

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusConnection


class ToastNotifier(QObject):
    editRequested = pyqtSignal(str)
    saveRequested = pyqtSignal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._last_id: int = 0
        self._notif_paths: dict[int, str] = {}
        self._gio_bus = None
        self._connect_signals()

    def _connect_signals(self) -> None:
        # ActionInvoked has D-Bus signature (us) — uint32 + string
        QDBusConnection.sessionBus().connect(
            "org.freedesktop.Notifications",
            "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications",
            "ActionInvoked",
            self._on_action_invoked,
        )

    @pyqtSlot("uint", str)
    def _on_action_invoked(self, notif_id: int, action_key: str) -> None:
        path = self._notif_paths.get(int(notif_id))
        if not path:
            return
        if action_key in ("default", "edit"):
            self.editRequested.emit(path)
        elif action_key == "save":
            self.saveRequested.emit(path)

    def show_snip_copied(self, image_path: Path, width: int, height: int) -> None:
        try:
            from gi.repository import Gio, GLib

            if self._gio_bus is None:
                self._gio_bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

            actions = [
                "default", "Edit",
                "edit", "Markup & Edit",
                "save", "Save As…",
            ]
            hints = {
                "desktop-entry": GLib.Variant("s", "kde-win-snipper"),
                "image-path": GLib.Variant("s", str(image_path)),
                "transient": GLib.Variant("b", True),
                "urgency": GLib.Variant("y", 1),
            }
            params = GLib.Variant(
                "(susssasa{sv}i)",
                (
                    "Snipping Tool",
                    int(self._last_id),
                    "kde-win-snipper",
                    "Snip copied to clipboard",
                    f"{width} × {height} px — Click to mark up or save",
                    actions,
                    hints,
                    5000,
                ),
            )
            res = self._gio_bus.call_sync(
                "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications",
                "Notify",
                params,
                GLib.VariantType("(u)"),
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            )
            nid = int(res.unpack()[0])
            self._last_id = nid
            self._notif_paths[nid] = str(image_path)
            if len(self._notif_paths) > 16:
                for k in sorted(self._notif_paths.keys())[:-8]:
                    self._notif_paths.pop(k, None)
        except Exception as exc:
            print(f"[kde-win-snipper] Toast notify warning: {exc}", file=sys.stderr, flush=True)
