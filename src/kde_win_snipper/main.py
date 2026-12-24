"""CLI entrypoint for kde-win-snipper."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon, QImage
from PyQt6.QtWidgets import QApplication

from .capture import capture_active_window, capture_workspace, capture_workspace_and_windows
from .clipboard import (
    auto_save_image,
    copy_image_to_clipboard,
    copy_image_to_clipboard_async,
    save_image_with_dialog,
    wait_clipboard_ready,
)
from .config import APP_NAME, load_config
from .daemon import run_daemon, send_daemon_command
from .editor import SnipEditorWindow
from .notify import ToastNotifier
from .overlay import MODES, SnipOverlay


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kde-win-snipper",
        description="Faithful Windows 11 Snipping Tool (Image side) for KDE Plasma Wayland.",
    )
    parser.add_argument("--daemon", action="store_true", help="Run warm background daemon for instant snips.")
    parser.add_argument("--snip", action="store_true", help="Open Windows 11 capture bar overlay (default).")
    parser.add_argument("--mode", choices=MODES, default=None, help="Initial capture mode for --snip.")
    parser.add_argument("--fullscreen", action="store_true", help="Instantly capture full screen to clipboard.")
    parser.add_argument("--active-window", action="store_true", help="Instantly capture active window to clipboard.")
    parser.add_argument("--editor", nargs="?", const="", default=None, help="Open the Windows 11 markup editor (optional image path).")
    parser.add_argument("--delay", type=int, default=0, help="Delay in seconds before capturing.")
    parser.add_argument("--standalone", action="store_true", help="Bypass running daemon and execute directly.")

    args = parser.parse_args(argv)

    if args.daemon:
        return run_daemon()

    if args.fullscreen:
        payload = {"action": "fullscreen", "delay": args.delay}
    elif args.active_window:
        payload = {"action": "active-window", "delay": args.delay}
    elif args.editor is not None:
        payload = {"action": "editor", "path": args.editor or None}
    else:
        payload = {"action": "snip", "mode": args.mode, "delay": args.delay}

    if not args.standalone and send_daemon_command(payload):
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName("kde-win-snipper")
    icon_file = Path(__file__).resolve().parents[2] / "assets" / "kde-win-snipper.svg"
    if icon_file.exists():
        app.setWindowIcon(QIcon(str(icon_file)))

    cfg = load_config()
    include_cursor = bool(cfg.get("include_cursor", False))

    if payload["action"] == "fullscreen":
        cap = capture_workspace(include_cursor=include_cursor)
        cache_path = copy_image_to_clipboard(cap.image)
        if cfg.get("show_toast", False):
            ToastNotifier().show_snip_copied(cache_path, cap.image.width(), cap.image.height())
        return 0

    if payload["action"] == "active-window":
        cap = capture_active_window(include_cursor=include_cursor)
        cache_path = copy_image_to_clipboard(cap.image)
        if cfg.get("show_toast", False):
            ToastNotifier().show_snip_copied(cache_path, cap.image.width(), cap.image.height())
        return 0

    if payload["action"] == "editor":
        ed = SnipEditorWindow()
        if payload.get("path"):
            ed.load_file(payload["path"])
        ed.show()
        return app.exec()

    cap, windows = capture_workspace_and_windows(include_cursor=include_cursor)
    mode = payload.get("mode") or cfg.get("default_mode", "rectangle")
    overlay = SnipOverlay(
        cap,
        windows=windows,
        initial_mode=mode,
        confirm_pill=bool(cfg.get("confirm_pill_after_snip", True)),
    )
    # Keep strong reference to editor in standalone mode so Qt doesn't GC it after callback returns
    holder: dict[str, object] = {}

    def on_ready(img: QImage) -> None:
        copy_image_to_clipboard_async(img)

    def on_captured(img: QImage, action: str) -> None:
        cache_path = wait_clipboard_ready()
        if action != "save":
            auto_save_image(img, cfg=cfg)
        if action == "save":
            def _do_save() -> None:
                save_image_with_dialog(img, cfg=cfg)
                QTimer.singleShot(50, app.quit)
            QTimer.singleShot(0, _do_save)
            return
        if action == "edit" or cfg.get("open_editor_after_snip", False):
            ed = SnipEditorWindow()
            holder["editor"] = ed
            ed.load_image(img)
            ed.show()
            return
        if cfg.get("show_toast", False):
            ToastNotifier().show_snip_copied(cache_path, img.width(), img.height())
        QTimer.singleShot(150, app.quit)

    overlay.readyForClipboard.connect(on_ready)
    overlay.captured.connect(on_captured)
    overlay.cancelled.connect(app.quit)
    overlay.showFullScreen()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
