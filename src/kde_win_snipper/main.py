"""CLI entrypoint for kde-win-snipper."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon, QImage
from PyQt6.QtWidgets import QApplication

from .capture import capture_active_window, capture_workspace, list_visible_windows
from .clipboard import copy_image_to_clipboard, default_screenshot_filename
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

    # Determine action
    if args.fullscreen:
        payload = {"action": "fullscreen", "delay": args.delay}
    elif args.active_window:
        payload = {"action": "active-window", "delay": args.delay}
    elif args.editor is not None:
        payload = {"action": "editor", "path": args.editor or None}
    else:
        payload = {"action": "snip", "mode": args.mode, "delay": args.delay}

    # Instant path: hand off to warm background daemon (< 5 ms IPC)
    if not args.standalone and send_daemon_command(payload):
        return 0

    # Standalone fallback when daemon is not running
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
        if cfg.get("show_toast", True):
            ToastNotifier().show_snip_copied(cache_path, cap.image.width(), cap.image.height())
        return 0

    if payload["action"] == "active-window":
        cap = capture_active_window(include_cursor=include_cursor)
        cache_path = copy_image_to_clipboard(cap.image)
        if cfg.get("show_toast", True):
            ToastNotifier().show_snip_copied(cache_path, cap.image.width(), cap.image.height())
        return 0

    if payload["action"] == "editor":
        ed = SnipEditorWindow()
        if payload.get("path"):
            ed.load_file(payload["path"])
        ed.show()
        return app.exec()

    # Standalone overlay
    windows = list_visible_windows()
    cap = capture_workspace(include_cursor=include_cursor)
    mode = payload.get("mode") or cfg.get("default_mode", "rectangle")
    overlay = SnipOverlay(cap, windows=windows, initial_mode=mode)

    def on_captured(img: QImage) -> None:
        cache_path = copy_image_to_clipboard(img)
        if cfg.get("auto_save", False):
            target = default_screenshot_filename(cfg.get("auto_save_dir", str(Path.home() / "Pictures" / "Screenshots")))
            img.save(str(target), "PNG")
        if cfg.get("open_editor_after_snip", False):
            ed = SnipEditorWindow()
            ed.load_image(img)
            ed.show()
            return
        if cfg.get("show_toast", True):
            ToastNotifier().show_snip_copied(cache_path, img.width(), img.height())
        QTimer.singleShot(150, app.quit)

    overlay.captured.connect(on_captured)
    overlay.cancelled.connect(app.quit)
    overlay.showFullScreen()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
