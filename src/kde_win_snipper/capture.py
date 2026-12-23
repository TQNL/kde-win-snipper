"""Fast native KWin ScreenShot2 capture backend with parallel window discovery and Spectacle fallback."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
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
_NATIVE_FAST_FORMATS = frozenset({
    QImage.Format.Format_ARGB32_Premultiplied,
    QImage.Format.Format_ARGB32,
    QImage.Format.Format_RGB32,
})


@dataclass(slots=True)
class CaptureResult:
    image: QImage
    scale: float
    width: int
    height: int


@dataclass(slots=True)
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
    end = 28 + stride * height
    if len(raw) < end:
        raise RuntimeError("Truncated KSNP pixel payload")
    fmt = QImage.Format(fmt_val)
    # Single copy to detach from temporary bytes; keep Format_ARGB32_Premultiplied natively (zero extra 16 MiB convert!)
    img = QImage(memoryview(raw)[28:end], width, height, stride, fmt).copy()
    if img.format() not in _NATIVE_FAST_FORMATS:
        img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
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
        if img.format() not in _NATIVE_FAST_FORMATS:
            img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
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
            width = int(bounds.get("width", 0))
            height = int(bounds.get("height", 0))
            if width < 40 or height < 40:
                continue
            boxes.append(
                WindowBox(
                    title=title or app or "Window",
                    app_name=app,
                    rect=QRect(int(bounds.get("x", 0)), int(bounds.get("y", 0)), width, height),
                    z_index=int(w.get("z_index", 0)),
                )
            )
        # Higher z_index is frontmost in KWin / cua-driver list_windows
        boxes.sort(key=lambda b: b.z_index, reverse=True)
        return boxes
    except Exception:
        return []


def capture_workspace_and_windows(include_cursor: bool = False) -> tuple[CaptureResult, list[WindowBox]]:
    """Run ScreenShot2 capture and window geometry discovery concurrently (~68 ms total)."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_win = pool.submit(list_visible_windows)
        fut_cap = pool.submit(capture_workspace, include_cursor)
        return fut_cap.result(), fut_win.result()
