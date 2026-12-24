"""Wayland clipboard copy (with async background encode & PNG cache) and unified Save As helpers."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import shutil
import subprocess
import threading
from typing import Any

from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtGui import QGuiApplication, QImage
from PyQt6.QtWidgets import QFileDialog, QWidget

from .config import last_snip_path, load_config

SAVE_FILE_FILTER = "PNG Image (*.png);;JPEG Image (*.jpg *.jpeg)"
# Qt PNG quality=85 maps to fast zlib compression (~32% faster than default -1, ~550 KiB lossless)
_PNG_FAST_QUALITY = 85

_WL_COPY_BIN: str | None = shutil.which("wl-copy")
_CLIP_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="snip-clip")
_CLIP_LOCK = threading.Lock()
_CLIP_GEN = 0
_LAST_FUTURE: Future[Path] | None = None
_LAST_PNG_CACHE: tuple[int, bytes] | None = None


def _get_cached_png(cache_key: int) -> bytes | None:
    with _CLIP_LOCK:
        if _LAST_PNG_CACHE is not None and _LAST_PNG_CACHE[0] == cache_key:
            return _LAST_PNG_CACHE[1]
    return None


def _store_cached_png(cache_key: int, png_bytes: bytes) -> None:
    global _LAST_PNG_CACHE
    with _CLIP_LOCK:
        _LAST_PNG_CACHE = (cache_key, png_bytes)


def image_to_png_bytes(image: QImage) -> bytes:
    """Encode QImage as fast lossless PNG, reusing cached bytes when cacheKey matches."""
    key = image.cacheKey()
    cached = _get_cached_png(key)
    if cached is not None:
        return cached
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG", _PNG_FAST_QUALITY)
    data = bytes(buf.data())
    _store_cached_png(key, data)
    return data


def _write_clipboard_and_cache(png_bytes: bytes, image: QImage | None = None) -> Path:
    cache_path = last_snip_path()
    cache_path.write_bytes(png_bytes)

    # Use wl-copy as sole Wayland clipboard owner when available (avoids wl-copy vs QClipboard race)
    wl_copy = _WL_COPY_BIN or shutil.which("wl-copy")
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

    # Fallback to Qt clipboard only when wl-copy is unavailable (safe only on GUI thread)
    if image is not None and threading.current_thread() is threading.main_thread():
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setImage(image)

    return cache_path


def copy_image_to_clipboard(image: QImage) -> Path:
    """Synchronously copy QImage as PNG to Wayland clipboard and write ephemeral last_snip cache."""
    global _CLIP_GEN
    with _CLIP_LOCK:
        _CLIP_GEN += 1
    png_bytes = image_to_png_bytes(image)
    return _write_clipboard_and_cache(png_bytes, image=image)


def copy_image_to_clipboard_async(image: QImage) -> None:
    """Encode PNG and push to wl-copy on a background worker so overlay/editor UI never stalls."""
    global _CLIP_GEN, _LAST_FUTURE
    # Fallback synchronously when wl-copy is absent (QClipboard must run on GUI thread)
    if not (_WL_COPY_BIN or shutil.which("wl-copy")):
        copy_image_to_clipboard(image)
        return

    with _CLIP_LOCK:
        _CLIP_GEN += 1
        my_gen = _CLIP_GEN

    # Detach/share immutable QImage value safely for worker thread
    img_ref = QImage(image)

    def _worker() -> Path:
        with _CLIP_LOCK:
            if my_gen != _CLIP_GEN:
                return last_snip_path()
        png_bytes = image_to_png_bytes(img_ref)
        with _CLIP_LOCK:
            if my_gen != _CLIP_GEN:
                return last_snip_path()
        return _write_clipboard_and_cache(png_bytes, image=None)

    fut = _CLIP_POOL.submit(_worker)
    with _CLIP_LOCK:
        _LAST_FUTURE = fut


def wait_clipboard_ready(timeout_s: float = 5.0) -> Path:
    """Block briefly until any in-flight async clipboard copy finishes (for toast/save/exit)."""
    with _CLIP_LOCK:
        fut = _LAST_FUTURE
    if fut is not None:
        try:
            return fut.result(timeout=timeout_s)
        except Exception:
            pass
    return last_snip_path()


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


def save_image_to_path(image: QImage, dest: str | Path, png_bytes: bytes | None = None) -> bool:
    """Save QImage to dest, reusing already-encoded PNG bytes when available (zero re-encode)."""
    target = Path(dest)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.suffix.lower() == ".png":
        cached = png_bytes if png_bytes is not None else _get_cached_png(image.cacheKey())
        if cached is not None:
            try:
                target.write_bytes(cached)
                return target.exists() and target.stat().st_size > 0
            except OSError:
                return False
        return bool(image.save(str(target), "PNG", _PNG_FAST_QUALITY))
    return bool(image.save(str(target)))


def save_image_with_dialog(
    image: QImage,
    parent: QWidget | None = None,
    cfg: dict[str, Any] | None = None,
    png_bytes: bytes | None = None,
) -> tuple[bool, Path | None]:
    """Unified Save As dialog shared across overlay pill, markup editor, and toast notifications.

    Returns (saved_ok, final_path). When cancelled by the user, returns (False, None).
    """
    if image.isNull():
        return False, None
    c = cfg if cfg is not None else load_config()
    default_path = default_screenshot_filename(c.get("auto_save_dir", str(Path.home() / "Pictures" / "Screenshots")))
    dest, selected_filter = QFileDialog.getSaveFileName(
        parent,
        "Save Snip",
        str(default_path),
        SAVE_FILE_FILTER,
    )
    if not dest:
        return False, None
    final_path = Path(ensure_image_extension(dest, selected_filter))
    # Ensure any background PNG encode for this image has finished so we can reuse its bytes
    if png_bytes is None and final_path.suffix.lower() == ".png" and _get_cached_png(image.cacheKey()) is None:
        wait_clipboard_ready(timeout_s=1.0)
    ok = save_image_to_path(image, final_path, png_bytes=png_bytes)
    return ok, final_path


def save_path_with_dialog(
    path: str | Path,
    parent: QWidget | None = None,
    cfg: dict[str, Any] | None = None,
) -> tuple[bool, Path | None]:
    """Open unified Save As dialog for an image file on disk (e.g. from toast notification)."""
    src = Path(path)
    if not src.exists():
        return False, None
    raw_png = src.read_bytes() if src.suffix.lower() == ".png" else None
    img = QImage.fromData(raw_png, "PNG") if raw_png is not None else QImage(str(src))
    if img.isNull():
        return False, None
    return save_image_with_dialog(img, parent=parent, cfg=cfg, png_bytes=raw_png)


def auto_save_image(image: QImage, cfg: dict[str, Any] | None = None) -> Path | None:
    """Save image automatically to configured auto_save_dir when auto_save is enabled."""
    c = cfg if cfg is not None else load_config()
    if not c.get("auto_save", False):
        return None
    target = default_screenshot_filename(c.get("auto_save_dir", str(Path.home() / "Pictures" / "Screenshots")))
    return target if save_image_to_path(image, target) else None
