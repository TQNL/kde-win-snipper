"""Warm background daemon & IPC client for instant (<70ms) Windows 11 snips on KDE Wayland."""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import socket
import sys

from PyQt6.QtCore import QObject, QSocketNotifier, QTimer, Qt, pyqtSlot
from PyQt6.QtDBus import QDBusConnection
from PyQt6.QtGui import QIcon, QImage
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from .capture import capture_active_window, capture_workspace, capture_workspace_and_windows
from .clipboard import (
    auto_save_image,
    copy_image_to_clipboard,
    preencode_image_async,
    save_image_with_dialog,
    save_path_with_dialog,
    start_clipboard_publisher,
    stop_clipboard_publisher,
)
from .config import APP_NAME, load_config, socket_path
from .editor import SnipEditorWindow
from .notify import ToastNotifier
from .overlay import SnipOverlay


def send_daemon_command(payload: dict, timeout_s: float = 1.5) -> bool:
    sp = socket_path()
    if not sp.exists():
        return False
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout_s)
        sock.connect(str(sp))
        sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        sock.shutdown(socket.SHUT_WR)
        resp = sock.recv(256)
        sock.close()
        return resp.strip() == b"OK"
    except Exception:
        return False


class SnipperDaemon(QObject):
    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self._app = app
        self._overlay: SnipOverlay | None = None
        self._editor: SnipEditorWindow | None = None
        self._notifier = ToastNotifier(self)
        self._notifier.editRequested.connect(self._open_editor_for_path)
        self._notifier.saveRequested.connect(self._save_path_dialog)

        sp = str(socket_path())
        QLocalServer.removeServer(sp)
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._on_connection)
        if not self._server.listen(sp):
            raise RuntimeError(f"Failed to listen on {sp}: {self._server.errorString()}")
        os.chmod(sp, 0o600)
        self._register_global_shortcuts()

    def _register_global_shortcuts(self) -> None:
        """Register Print, Meta+Shift+S, Alt+Print, Meta+Print directly with KGlobalAccel."""
        try:
            from gi.repository import Gio, GLib

            self._gio_bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            KEY_PRINT = 0x01000009
            MOD_SHIFT = 0x02000000
            MOD_ALT = 0x08000000
            MOD_META = 0x10000000
            KEY_S = 0x53

            def kga(method: str, sig: str, args: tuple):
                return self._gio_bus.call_sync(
                    "org.kde.kglobalaccel",
                    "/kglobalaccel",
                    "org.kde.KGlobalAccel",
                    method,
                    GLib.Variant(sig, args),
                    None,
                    Gio.DBusCallFlags.NONE,
                    3000,
                    None,
                )

            specs = [
                ("snip_region", "Take Snip (Windows 11 Bar)", [KEY_PRINT, MOD_META | MOD_SHIFT | KEY_S]),
                ("snip_active_window", "Capture Active Window", [MOD_ALT | KEY_PRINT]),
                ("snip_fullscreen", "Capture Full Screen", [MOD_META | KEY_PRINT, MOD_SHIFT | KEY_PRINT]),
            ]
            for uid, label, default_keys in specs:
                aid = ["snippie", uid, "Snippie", label]
                kga("doRegister", "(as)", (aid,))
                existing = kga("shortcut", "(as)", (aid,)).unpack()[0]
                keys = list(existing) if existing else default_keys
                kga("setShortcut", "(asaiu)", (aid, keys, 6))

            QDBusConnection.sessionBus().connect(
                "org.kde.kglobalaccel",
                "/component/snippie",
                "org.kde.kglobalaccel.Component",
                "globalShortcutPressed",
                self._on_global_shortcut,
            )
        except Exception as exc:
            print(f"[snippie] KGlobalAccel registration note: {exc}", file=sys.stderr, flush=True)

    @pyqtSlot(str, str, "qlonglong")
    def _on_global_shortcut(self, component: str, action: str, _ts: int) -> None:
        if component != "snippie":
            return
        if action == "snip_region":
            QTimer.singleShot(0, lambda: self.dispatch({"action": "snip"}))
        elif action == "snip_active_window":
            QTimer.singleShot(0, lambda: self.dispatch({"action": "active-window"}))
        elif action == "snip_fullscreen":
            QTimer.singleShot(0, lambda: self.dispatch({"action": "fullscreen"}))

    def _on_connection(self) -> None:
        while self._server.hasPendingConnections():
            conn: QLocalSocket = self._server.nextPendingConnection()
            conn.disconnected.connect(conn.deleteLater)
            conn.readyRead.connect(lambda c=conn: self._handle_client(c))

    def _handle_client(self, conn: QLocalSocket) -> None:
        raw = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip()
        conn.write(b"OK\n")
        conn.flush()
        conn.disconnectFromServer()
        if not raw:
            return
        try:
            payload = json.loads(raw)
        except Exception:
            return
        QTimer.singleShot(0, lambda p=payload: self.dispatch(p))

    def dispatch(self, payload: dict) -> None:
        action = payload.get("action", "snip")
        delay = int(payload.get("delay", 0))
        if delay > 0:
            next_p = dict(payload)
            next_p["delay"] = 0
            QTimer.singleShot(delay * 1000, lambda p=next_p: self.dispatch(p))
            return

        if action == "snip":
            mode = str(payload.get("mode") or load_config().get("default_mode", "rectangle"))
            return_to_editor = bool(payload.get("return_to_editor", False))
            self.start_overlay(mode=mode, return_to_editor=return_to_editor)
        elif action == "fullscreen":
            self.capture_fullscreen_now()
        elif action == "active-window":
            self.capture_active_window_now()
        elif action == "editor":
            path = payload.get("path")
            self.open_editor(path=path)
        elif action == "cancel":
            if self._overlay is not None:
                self._overlay._pending_image = None
                self._overlay._cancel_or_done()
        elif action == "close_editor":
            if self._editor is not None:
                self._editor.close()

    def start_overlay(self, mode: str = "rectangle", return_to_editor: bool = False) -> None:
        if self._overlay is not None:
            try:
                self._overlay.close()
            except Exception:
                pass
            self._overlay = None

        cfg = load_config()
        include_cursor = bool(cfg.get("include_cursor", False))
        confirm_pill = (not return_to_editor) and bool(cfg.get("confirm_pill_after_snip", True))
        cap, windows = capture_workspace_and_windows(include_cursor=include_cursor)

        overlay = SnipOverlay(cap, windows=windows, initial_mode=mode, confirm_pill=confirm_pill)
        self._overlay = overlay

        def on_selection_prepared(img: QImage) -> None:
            # Pre-encode PNG in RAM only (no Wayland clipboard write until commit!)
            preencode_image_async(img)

        def on_captured(img: QImage, action: str) -> None:
            self._overlay = None
            eff_action = "edit" if return_to_editor else action
            self._on_image_captured(img, action=eff_action)

        def on_cancelled() -> None:
            dismissed_by_focus_loss = bool(getattr(overlay, "_dismissed_by_focus_loss", False))
            self._overlay = None
            if return_to_editor and not dismissed_by_focus_loss and self._editor is not None:
                self._editor.show()
                self._editor.activateWindow()

        overlay.selectionPrepared.connect(on_selection_prepared)
        overlay.captured.connect(on_captured)
        overlay.cancelled.connect(on_cancelled)
        overlay.showFullScreen()

    def capture_fullscreen_now(self) -> None:
        cfg = load_config()
        cap = capture_workspace(include_cursor=bool(cfg.get("include_cursor", False)))
        self._on_image_captured(cap.image, action="done")

    def capture_active_window_now(self) -> None:
        cfg = load_config()
        cap = capture_active_window(include_cursor=bool(cfg.get("include_cursor", False)))
        self._on_image_captured(cap.image, action="done")

    def _on_image_captured(self, img: QImage, action: str = "done") -> None:
        cfg = load_config()
        will_edit = action == "edit" or bool(cfg.get("open_editor_after_snip", False))

        if will_edit:
            auto_save_image(img, cfg=cfg)
            if cfg.get("auto_copy_edits", True):
                # Defer clipboard write to editor (copy-on-leave/close) so Klippie isn't spammed with raw draft
                preencode_image_async(img)
                self.open_editor(image=img, already_copied=False)
            else:
                copy_image_to_clipboard(img, force=True)
                self.open_editor(image=img, already_copied=True)
            return

        cache_path = copy_image_to_clipboard(img, force=True)

        if action != "save":
            auto_save_image(img, cfg=cfg)

        if action == "save":
            QTimer.singleShot(0, lambda i=img, c=cfg: save_image_with_dialog(i, cfg=c))
            return

        if cfg.get("show_toast", False):
            self._notifier.show_snip_copied(cache_path, img.width(), img.height())

    def _ensure_editor(self) -> SnipEditorWindow:
        if self._editor is None:
            ed = SnipEditorWindow()
            ed.newSnipRequested.connect(
                lambda delay, mode: self.dispatch({"action": "snip", "delay": delay, "mode": mode, "return_to_editor": True})
            )
            self._editor = ed
        return self._editor

    def open_editor(self, image: QImage | None = None, path: str | None = None, already_copied: bool = True) -> None:
        ed = self._ensure_editor()
        ed.refresh_theme()
        if image is not None and not image.isNull():
            ed.load_image(image, already_copied=already_copied)
        elif path:
            ed.load_file(path)
        if ed.windowState() & Qt.WindowState.WindowMinimized:
            ed.showNormal()
        else:
            ed.show()
        ed.raise_()
        ed.activateWindow()

    def _open_editor_for_path(self, path: str) -> None:
        self.open_editor(path=path)

    def _save_path_dialog(self, path: str) -> None:
        save_path_with_dialog(path)


def run_daemon() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName("snippie")
    app.setQuitOnLastWindowClosed(False)
    icon_file = Path(__file__).resolve().parents[2] / "assets" / "snippie.svg"
    if icon_file.exists():
        app.setWindowIcon(QIcon(str(icon_file)))

    # Zero-wakeup UNIX signal handling via wakeup fd + QSocketNotifier (replaces 500ms polling timer)
    sig_r, sig_w = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    sig_r.setblocking(False)
    sig_w.setblocking(False)
    signal.set_wakeup_fd(sig_w.fileno(), warn_on_full_buffer=False)
    signal.signal(signal.SIGTERM, lambda *_: None)
    signal.signal(signal.SIGINT, lambda *_: None)

    sig_notifier = QSocketNotifier(sig_r.fileno(), QSocketNotifier.Type.Read, app)

    def _on_unix_signal() -> None:
        try:
            sig_r.recv(64)
        except OSError:
            pass
        app.quit()

    sig_notifier.activated.connect(_on_unix_signal)

    start_clipboard_publisher()
    _daemon = SnipperDaemon(app)
    try:
        return app.exec()
    finally:
        stop_clipboard_publisher()
        signal.set_wakeup_fd(-1)
        sig_r.close()
        sig_w.close()
