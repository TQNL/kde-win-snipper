"""Fast native KWin ScreenShot2 capture backend with Spectacle fallback and window geometry discovery."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from PyQt6.QtCore import QRect
from PyQt6.QtGui import QImage

from .config import runtime_dir

CAPTURE_HELPER = Path.home() / ".local" / "bin" / "kde-win-snipper-capture"


@dataclass
class CaptureResult:
    image: QImage
    scale: float
    width: int
    height: int


@dataclass
class WindowBox:
    title: str
    app_name: str
    rect: QRect
    z_index: int


def _load_ksnp(path: Path) -> CaptureResult:
    raw = path.read_bytes()
    if len(raw) < 28 or raw[:4] != b"KSNP":
        raise RuntimeError("Invalid KSNP screenshot header")
    width, height, stride, fmt_val, scale = struct.unpack("<IIIId", raw[4:28])
    pixel_bytes = raw[28 : 28 + stride * height]
    if len(pixel_bytes) < stride * height:
        raise RuntimeError("Truncated KSNP pixel payload")
    fmt = QImage.Format(fmt_val)
    # Copy ensures QImage owns its pixel buffer cleanly after temp bytes are GC'd.
    img = QImage(pixel_bytes, width, height, stride, fmt).copy()
    if img.format() != QImage.Format.Format_ARGB32:
        img = img.convertToFormat(QImage.Format.Format_ARGB32)
    return CaptureResult(image=img, scale=scale or 1.0, width=width, height=height)


def _capture_via_helper(mode: str, include_cursor: bool) -> CaptureResult | None:
    if not (CAPTURE_HELPER.exists() and os.access(CAPTURE_HELPER, os.X_OK)):
        return None
    tmp = runtime_dir() / f"capture_{os.getpid()}.ksnp"
    cmd = [str(CAPTURE_HELPER), mode, str(tmp), "--raw"]
    if include_cursor:
        cmd.append("--cursor")
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if res.returncode == 0 and tmp.exists():
            return _load_ksnp(tmp)
    except Exception:
        return None
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return None


def _capture_via_spectacle(flag: str, include_cursor: bool) -> CaptureResult:
    with tempfile.NamedTemporaryFile(suffix=".png", dir=runtime_dir(), delete=False) as tf:
        tmp = Path(tf.name)
    cmd = ["spectacle", flag, "-b", "-n", "-o", str(tmp)]
    if include_cursor:
        cmd.append("-p")
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if res.returncode != 0 or not tmp.exists():
            raise RuntimeError(f"spectacle failed (rc={res.returncode}): {res.stderr.strip()}")
        img = QImage(str(tmp))
        if img.isNull():
            raise RuntimeError("spectacle returned empty image")
        if img.format() != QImage.Format.Format_ARGB32:
            img = img.convertToFormat(QImage.Format.Format_ARGB32)
        return CaptureResult(image=img, scale=1.0, width=img.width(), height=img.height())
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def capture_workspace(include_cursor: bool = False) -> CaptureResult:
    res = _capture_via_helper("workspace", include_cursor=include_cursor)
    if res is not None:
        return res
    return _capture_via_spectacle("-f", include_cursor=include_cursor)


def capture_active_window(include_cursor: bool = False) -> CaptureResult:
    res = _capture_via_helper("active-window", include_cursor=include_cursor)
    if res is not None:
        return res
    return _capture_via_spectacle("-a", include_cursor=include_cursor)


def capture_interactive_window(include_cursor: bool = False) -> CaptureResult | None:
    res = _capture_via_helper("interactive-window", include_cursor=include_cursor)
    if res is not None:
        return res
    try:
        return _capture_via_spectacle("-u", include_cursor=include_cursor)
    except Exception:
        return None


def list_visible_windows() -> list[WindowBox]:
    """Query live window bounding boxes quickly via cua-driver if available (~25ms)."""
    cua = shutil.which("cua-driver") or str(Path.home() / ".local" / "bin" / "cua-driver")
    if not (cua and os.path.exists(cua)):
        return []
    try:
        res = subprocess.run(
            [cua, "call", "list_windows", "{}"],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        payload = json.loads(res.stdout)
        raw_windows = payload.get("windows") or []
        boxes: list[WindowBox] = []
        skip_apps = {"plasmashell", "org.kde.plasmashell", "kde-win-snipper", "kwin_wayland"}
        for w in raw_windows:
            if not w.get("is_on_screen", True):
                continue
            app = str(w.get("app_name") or "")
            title = str(w.get("title") or "")
            if app in skip_apps or title in ("Desktop @ QRect", "Plasma"):
                continue
            bounds = w.get("bounds") or w
            x = int(bounds.get("x", 0))
            y = int(bounds.get("y", 0))
            width = int(bounds.get("width", 0))
            height = int(bounds.get("height", 0))
            if width < 40 or height < 40:
                continue
            boxes.append(
                WindowBox(
                    title=title or app or "Window",
                    app_name=app,
                    rect=QRect(x, y, width, height),
                    z_index=int(w.get("z_index", 999)),
                )
            )
        # Smaller z_index is frontmost in cua-driver list_windows
        boxes.sort(key=lambda b: b.z_index)
        return boxes
    except Exception:
        return []
