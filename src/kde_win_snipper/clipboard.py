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

    cache_path = last_snip_path()
    cache_path.write_bytes(png_bytes)

    # Use wl-copy as the sole Wayland clipboard owner when available (avoids wl-copy vs QClipboard race)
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
            return cache_path
        except Exception:
            pass

    # Fallback to Qt clipboard only when wl-copy is unavailable
    cb = QGuiApplication.clipboard()
    if cb is not None:
        cb.setImage(image)

    return cache_path


def default_screenshot_filename(directory: str | Path) -> Path:
    d = Path(directory).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H%M%S")
    return d / f"Screenshot {stamp}.png"


def ensure_image_extension(path: str, selected_filter: str = "") -> str:
    p = Path(path)
    if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        return path
    if "jpg" in selected_filter.lower() or "jpeg" in selected_filter.lower():
        return f"{path}.jpg"
    return f"{path}.png"
