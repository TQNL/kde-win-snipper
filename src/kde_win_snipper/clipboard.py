"""Wayland clipboard copy and file save utilities."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import shutil
import subprocess

from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtGui import QGuiApplication, QImage

from .config import last_snip_path


def image_to_png_bytes(image: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data())


def copy_image_to_clipboard(image: QImage) -> Path:
    """Copy QImage as crisp PNG to Wayland clipboard and write ephemeral last_snip cache."""
    png_bytes = image_to_png_bytes(image)

    # Save ephemeral runtime cache (never pollutes ~/Pictures; enables toast thumbnail & Edit)
    cache_path = last_snip_path()
    cache_path.write_bytes(png_bytes)

    # Prefer wl-copy so the image survives even if any GUI window closes cleanly
    wl_copy = shutil.which("wl-copy")
    if wl_copy:
        try:
            proc = subprocess.Popen(
                [wl_copy, "--type", "image/png"],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            assert proc.stdin is not None
            proc.stdin.write(png_bytes)
            proc.stdin.close()
        except Exception:
            pass

    # Also update Qt clipboard inside our running process
    cb = QGuiApplication.clipboard()
    if cb is not None:
        cb.setImage(image)

    return cache_path


def default_screenshot_filename(directory: str | Path) -> Path:
    d = Path(directory).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H%M%S")
    return d / f"Screenshot {stamp}.png"
