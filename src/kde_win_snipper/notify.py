"""Windows-11-style post-snip toast notification via KDE D-Bus org.freedesktop.Notifications."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage


class ToastNotifier(QObject):
    editRequested = pyqtSignal(str)
    saveRequested = pyqtSignal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._last_id: int = 0
        self._notif_paths: dict[int, str] = {}
        self._connected = False
        self._connect_signals()

    def _connect_signals(self) -> None:
        bus = QDBusConnection.sessionBus()
        self._connected = bus.connect(
            "org.freedesktop.Notifications",
            "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications",
            "ActionInvoked",
            self._on_action_invoked,
        )

    @pyqtSlot(int, str)
    def _on_action_invoked(self, notif_id: int, action_key: str) -> None:
        path = self._notif_paths.get(int(notif_id))
        if not path:
            return
        if action_key in ("default", "edit"):
            self.editRequested.emit(path)
        elif action_key == "save":
            self.saveRequested.emit(path)

    def show_snip_copied(self, image_path: Path, width: int, height: int) -> None:
        iface = QDBusInterface(
            "org.freedesktop.Notifications",
            "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications",
            QDBusConnection.sessionBus(),
        )
        if not iface.isValid():
            return

        actions = [
            "default", "Edit",
            "edit", "Markup & Edit",
            "save", "Save As…",
        ]
        hints = {
            "desktop-entry": "kde-win-snipper",
            "image-path": str(image_path),
            "transient": True,
            "urgency": 1,
        }
        reply = iface.call(
            "Notify",
            "Snipping Tool",
            self._last_id,
            "kde-win-snipper",
            "Snip copied to clipboard",
            f"{width} × {height} px — Click to mark up or save",
            actions,
            hints,
            5000,
        )
        if reply.type() == QDBusMessage.MessageType.ReplyMessage and reply.arguments():
            try:
                nid = int(reply.arguments()[0])
                self._last_id = nid
                self._notif_paths[nid] = str(image_path)
                # Keep map bounded
                if len(self._notif_paths) > 16:
                    oldest = sorted(self._notif_paths.keys())[:-8]
                    for k in oldest:
                        self._notif_paths.pop(k, None)
            except Exception:
                pass
