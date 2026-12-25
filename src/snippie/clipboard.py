"""Zero-focus-steal Wayland clipboard publisher (ext-data-control-v1 + wl-copy fallback) and Save As helpers."""

from __future__ import annotations

import array
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
import hashlib
import os
from pathlib import Path
import select
import shutil
import socket
import struct
import sys
import subprocess
import threading
import time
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
_PRE_GEN = 0
_LAST_PRE_FUTURE: Future[bytes | None] | None = None
_LAST_PNG_CACHE: tuple[int, bytes] | None = None
_LAST_COPIED_DIGEST: bytes | None = None


def _wl_str(s: str) -> bytes:
    raw = s.encode("utf-8") + b"\x00"
    pad = (4 - (len(raw) % 4)) % 4
    return struct.pack("<I", len(raw)) + raw + (b"\x00" * pad)


def _wl_msg(oid: int, op: int, payload: bytes = b"") -> bytes:
    return struct.pack("<II", oid, ((8 + len(payload)) << 16) | op) + payload


def _write_fd_async(w_fd: int, data: bytes) -> None:
    def _worker() -> None:
        try:
            view = memoryview(data)
            sent = 0
            while sent < len(view):
                n = os.write(w_fd, view[sent:])
                if n <= 0:
                    break
                sent += n
        except OSError:
            pass
        finally:
            try:
                os.close(w_fd)
            except OSError:
                pass

    threading.Thread(target=_worker, daemon=True, name="snippie-wl-send").start()


class _WaylandClipboardPublisher:
    """Native ext-data-control-v1 Wayland clipboard publisher (zero focus steal, <1ms publish)."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._next_id = 7
        self._free_ids: list[int] = []
        self._manager_id = 0
        self._device_id = 0
        self._sources: dict[int, dict[str, bytes]] = {}
        self._active = False
        self._wake_r, self._wake_w = os.pipe()

    @property
    def is_active(self) -> bool:
        return self._active

    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return self._active
        self._stop.clear()
        self._ready.clear()
        self._thread = threading.Thread(target=self._supervisor_loop, daemon=True, name="snippie-wl-clip")
        self._thread.start()
        self._ready.wait(timeout=1.5)
        return self._active

    def stop(self) -> None:
        self._stop.set()
        try:
            os.write(self._wake_w, b"x")
        except OSError:
            pass
        if self._thread is not None:
            self._thread.join(timeout=1.5)
        for fd in (self._wake_r, self._wake_w):
            try:
                os.close(fd)
            except OSError:
                pass

    def _alloc_id(self) -> int:
        if self._free_ids:
            return self._free_ids.pop()
        oid = self._next_id
        self._next_id += 1
        return oid

    def set_selection(self, mime_map: dict[str, bytes]) -> bool:
        if not mime_map or not (self._active and self._manager_id and self._device_id):
            return False
        with self._send_lock:
            sock = self._sock
            if sock is None:
                return False
            while len(self._sources) >= 6:
                old_id = min(self._sources)
                self._sources.pop(old_id, None)
                try:
                    sock.sendall(_wl_msg(old_id, 1))  # source.destroy()
                except OSError:
                    break

            src_id = self._alloc_id()
            self._sources[src_id] = dict(mime_map)
            buf = bytearray(_wl_msg(self._manager_id, 0, struct.pack("<I", src_id)))
            for mime in mime_map:
                buf.extend(_wl_msg(src_id, 0, _wl_str(mime)))
            buf.extend(_wl_msg(self._device_id, 0, struct.pack("<I", src_id)))
            try:
                sock.sendall(bytes(buf))
                return True
            except OSError:
                self._sources.pop(src_id, None)
                return False

    def _connect_and_bind(self) -> tuple[socket.socket, int, int] | None:
        runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        display = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
        sock_path = os.path.join(runtime, display)
        if not os.path.exists(sock_path):
            return None
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(sock_path)
        s.settimeout(2.0)

        s.sendall(_wl_msg(1, 1, struct.pack("<I", 2)) + _wl_msg(1, 0, struct.pack("<I", 3)))
        globals_map: dict[str, tuple[int, int]] = {}
        buf = b""
        done = False
        while not done:
            chunk = s.recv(65536)
            if not chunk:
                s.close()
                return None
            buf += chunk
            off = 0
            while off + 8 <= len(buf):
                oid, sz_op = struct.unpack_from("<II", buf, off)
                sz, op = sz_op >> 16, sz_op & 0xFFFF
                if off + sz > len(buf):
                    break
                p = buf[off + 8 : off + sz]
                if oid == 2 and op == 0:
                    name, slen = struct.unpack_from("<II", p, 0)
                    iface = p[8 : 8 + slen - 1].decode("utf-8", "ignore")
                    ver = struct.unpack_from("<I", p, 8 + ((slen + 3) & ~3))[0]
                    globals_map[iface] = (name, ver)
                elif oid == 3 and op == 0:
                    done = True
                off += sz
            buf = buf[off:]

        if "wl_seat" not in globals_map or "ext_data_control_manager_v1" not in globals_map:
            s.close()
            return None

        seat_name, seat_ver = globals_map["wl_seat"]
        dc_name, dc_ver = globals_map["ext_data_control_manager_v1"]
        seat_id, mgr_id, dev_id = 4, 5, 6
        s.sendall(
            _wl_msg(2, 0, struct.pack("<I", seat_name) + _wl_str("wl_seat") + struct.pack("<II", min(seat_ver, 7), seat_id))
            + _wl_msg(2, 0, struct.pack("<I", dc_name) + _wl_str("ext_data_control_manager_v1") + struct.pack("<II", dc_ver, mgr_id))
            + _wl_msg(mgr_id, 1, struct.pack("<II", dev_id, seat_id))
        )
        s.settimeout(None)
        return s, mgr_id, dev_id

    def _destroy_offer(self, offer_id: int) -> None:
        with self._send_lock:
            sock = self._sock
            if sock is not None:
                try:
                    sock.sendall(_wl_msg(offer_id, 1))
                except OSError:
                    pass

    def _supervisor_loop(self) -> None:
        backoff = 0.5
        first = True
        while not self._stop.is_set():
            connected = self._run_session()
            if first:
                first = False
                self._ready.set()
            if self._stop.is_set():
                break
            if connected:
                backoff = 0.5
            self._stop.wait(timeout=backoff)
            backoff = min(backoff * 2.0, 5.0)

    def _run_session(self) -> bool:
        conn = None
        try:
            conn = self._connect_and_bind()
        except Exception as exc:
            print(f"[snippie] ext-data-control-v1 note: {exc}", file=sys.stderr, flush=True)
        if conn is None:
            self._active = False
            self._ready.set()
            return False

        sock, mgr_id, dev_id = conn
        with self._send_lock:
            self._sock = sock
            self._manager_id = mgr_id
            self._device_id = dev_id
            self._next_id = 7
            self._free_ids.clear()
            self._sources.clear()
        self._active = True
        self._ready.set()

        buf = b""
        fds_queue: list[int] = []
        pending_offers: set[int] = set()

        try:
            while not self._stop.is_set():
                rlist, _, _ = select.select([sock, self._wake_r], [], [], 1.0)
                if self._wake_r in rlist:
                    break
                if sock not in rlist:
                    continue
                try:
                    msg, ancdata, _flags, _addr = sock.recvmsg(65536, socket.CMSG_SPACE(64 * 4))
                except OSError:
                    break
                if not msg:
                    break
                for cmsg_level, cmsg_type, cmsg_data in ancdata:
                    if cmsg_level == socket.SOL_SOCKET and cmsg_type == socket.SCM_RIGHTS:
                        arr = array.array("i")
                        arr.frombytes(cmsg_data[: len(cmsg_data) - (len(cmsg_data) % arr.itemsize)])
                        fds_queue.extend(arr)
                buf += msg
                off = 0
                while off + 8 <= len(buf):
                    oid, sz_op = struct.unpack_from("<II", buf, off)
                    sz, op = sz_op >> 16, sz_op & 0xFFFF
                    if sz < 8 or off + sz > len(buf):
                        break
                    p = buf[off + 8 : off + sz]
                    off += sz

                    if oid == 1:  # wl_display
                        if op == 0 and len(p) >= 12:  # wl_display::error
                            err_oid, err_code, slen = struct.unpack_from("<III", p, 0)
                            err_msg = p[12 : 12 + max(0, slen - 1)].decode("utf-8", "replace") if 12 + slen <= len(p) else ""
                            print(
                                f"[snippie] Wayland protocol error obj={err_oid} code={err_code}: {err_msg}",
                                file=sys.stderr,
                                flush=True,
                            )
                        elif op == 1 and len(p) >= 4:  # delete_id
                            del_id = struct.unpack_from("<I", p, 0)[0]
                            if del_id >= 7:
                                with self._send_lock:
                                    if del_id not in self._sources and del_id not in self._free_ids:
                                        self._free_ids.append(del_id)
                    elif oid == dev_id:
                        if op == 0 and len(p) >= 4:  # data_offer(new_id)
                            pending_offers.add(struct.unpack_from("<I", p, 0)[0])
                        elif op in (1, 3) and len(p) >= 4:  # selection / primary_selection
                            offer_id = struct.unpack_from("<I", p, 0)[0]
                            if offer_id != 0:
                                pending_offers.discard(offer_id)
                                self._destroy_offer(offer_id)
                        elif op == 2:  # finished
                            return True
                    elif oid in self._sources:
                        if op == 0 and len(p) >= 4:  # source.send(mime, fd)
                            slen = struct.unpack_from("<I", p, 0)[0]
                            mime = p[4 : 4 + slen - 1].decode("utf-8", "ignore") if slen > 0 else ""
                            send_fd = fds_queue.pop(0) if fds_queue else -1
                            if send_fd >= 0:
                                data = self._sources.get(oid, {}).get(mime, b"")
                                _write_fd_async(send_fd, data)
                        elif op == 1:  # source.cancelled() — another client took the clipboard
                            with self._send_lock:
                                popped = self._sources.pop(oid, None)
                                remaining = len(self._sources)
                                if popped is not None and self._sock is not None:
                                    try:
                                        self._sock.sendall(_wl_msg(oid, 1))  # source.destroy()
                                    except OSError:
                                        pass
                            if popped is not None and remaining == 0:
                                _invalidate_last_copied_digest()
                buf = buf[off:]
        finally:
            self._active = False
            for fd in fds_queue:
                try:
                    os.close(fd)
                except OSError:
                    pass
            for offer_id in list(pending_offers):
                self._destroy_offer(offer_id)
            with self._send_lock:
                self._sock = None
                self._sources.clear()
            try:
                sock.close()
            except OSError:
                pass
        return True


_PUBLISHER: _WaylandClipboardPublisher | None = None


def start_clipboard_publisher() -> bool:
    """Start zero-focus-steal Wayland ext-data-control-v1 publisher (daemon mode)."""
    global _PUBLISHER
    with _CLIP_LOCK:
        if _PUBLISHER is None:
            _PUBLISHER = _WaylandClipboardPublisher()
        pub = _PUBLISHER
    return pub.start()


def stop_clipboard_publisher() -> None:
    """Stop Wayland clipboard publisher cleanly on daemon exit."""
    global _PUBLISHER
    with _CLIP_LOCK:
        pub = _PUBLISHER
        _PUBLISHER = None
    if pub is not None:
        pub.stop()


def _invalidate_last_copied_digest() -> None:
    global _LAST_COPIED_DIGEST
    with _CLIP_LOCK:
        _LAST_COPIED_DIGEST = None


def _digest_bytes(data: bytes) -> bytes:
    return hashlib.blake2b(data, digest_size=16).digest()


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


def preencode_image_async(image: QImage) -> None:
    """Pre-encode QImage to PNG in RAM only (zero clipboard write) so commit/leave copy is <1ms."""
    global _PRE_GEN, _LAST_PRE_FUTURE
    if image.isNull():
        return
    if _get_cached_png(image.cacheKey()) is not None:
        return
    with _CLIP_LOCK:
        _PRE_GEN += 1
        my_gen = _PRE_GEN
    img_ref = QImage(image)

    def _worker() -> bytes | None:
        with _CLIP_LOCK:
            if my_gen != _PRE_GEN:
                return None
        return image_to_png_bytes(img_ref)

    fut = _CLIP_POOL.submit(_worker)
    with _CLIP_LOCK:
        _LAST_PRE_FUTURE = fut


def wait_preencode_ready(timeout_s: float = 2.0) -> None:
    """Wait briefly if a background PNG pre-encode is currently running."""
    with _CLIP_LOCK:
        fut = _LAST_PRE_FUTURE
    if fut is not None:
        try:
            fut.result(timeout=timeout_s)
        except Exception:
            pass


def _publish_bytes(mime_map: dict[str, bytes], fallback_mime: str, fallback_bytes: bytes, image: QImage | None = None) -> None:
    # 1. Prefer zero-focus-steal native ext-data-control-v1 when running in daemon mode
    pub = _PUBLISHER
    if pub is not None and pub.is_active and pub.set_selection(mime_map):
        return

    # 2. Fallback to wl-copy (forks its own background owner; ideal for --standalone exits)
    wl_copy = _WL_COPY_BIN or shutil.which("wl-copy")
    if wl_copy:
        try:
            proc = subprocess.Popen(
                [wl_copy, "--type", fallback_mime],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            assert proc.stdin is not None
            proc.stdin.write(fallback_bytes)
            proc.stdin.close()
            return
        except Exception:
            pass

    # 3. Last-resort Qt clipboard (main GUI thread only)
    if threading.current_thread() is threading.main_thread():
        cb = QGuiApplication.clipboard()
        if cb is not None:
            if image is not None:
                cb.setImage(image)
            elif fallback_mime.startswith("text/"):
                cb.setText(fallback_bytes.decode("utf-8", errors="replace"))


def _write_clipboard_and_cache(png_bytes: bytes, image: QImage | None = None) -> Path:
    cache_path = last_snip_path()
    cache_path.write_bytes(png_bytes)
    _publish_bytes({"image/png": png_bytes}, "image/png", png_bytes, image=image)
    return cache_path


def copy_image_if_changed(image: QImage, *, force: bool = False) -> tuple[Path, bool]:
    """Copy QImage to Wayland clipboard once; skips duplicate writes when bytes match last copy."""
    global _LAST_COPIED_DIGEST
    # Reuse in-flight background pre-encode if it matches this exact image
    if _get_cached_png(image.cacheKey()) is None:
        wait_preencode_ready(timeout_s=0.6)
    png_bytes = image_to_png_bytes(image)
    digest = _digest_bytes(png_bytes)
    with _CLIP_LOCK:
        if not force and _LAST_COPIED_DIGEST is not None and _LAST_COPIED_DIGEST == digest:
            return last_snip_path(), False
        _LAST_COPIED_DIGEST = digest
    return _write_clipboard_and_cache(png_bytes, image=image), True


def copy_image_to_clipboard(image: QImage, *, force: bool = True) -> Path:
    """Copy QImage as PNG to Wayland clipboard and write ephemeral last_snip cache."""
    path, _ = copy_image_if_changed(image, force=force)
    return path


def copy_text_to_clipboard(text: str) -> None:
    """Copy UTF-8 text to Wayland clipboard without stealing focus."""
    if not text:
        return
    _invalidate_last_copied_digest()
    raw = text.encode("utf-8")
    _publish_bytes(
        {
            "text/plain;charset=utf-8": raw,
            "text/plain": raw,
            "UTF8_STRING": raw,
        },
        "text/plain;charset=utf-8",
        raw,
    )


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
    if png_bytes is None and final_path.suffix.lower() == ".png" and _get_cached_png(image.cacheKey()) is None:
        wait_preencode_ready(timeout_s=1.0)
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
