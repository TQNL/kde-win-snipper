"""Configuration and runtime paths for Snippie (mtime-cached)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

APP_ID = "snippie"
APP_NAME = "Snippie"

DEFAULT_CONFIG: dict[str, Any] = {
    "default_mode": "rectangle",
    "theme": "auto",  # "auto" (follows KDE Light/Dark), "light", "dark"
    "confirm_pill_after_snip": True,
    "show_toast": False,
    "open_editor_after_snip": False,
    "auto_copy_edits": True,
    "auto_save": False,
    "auto_save_dir": str(Path.home() / "Pictures" / "Screenshots"),
    "include_cursor": False,
    "delay_seconds": 0,
}

_cfg_cache: tuple[int, dict[str, Any]] | None = None


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    p = Path(base) / APP_ID
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    p = config_dir() / "config.json"
    if not p.exists():
        # Migrate legacy kde-win-snipper config seamlessly on first run
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        legacy = Path(base) / "kde-win-snipper" / "config.json"
        if legacy.exists():
            try:
                p.write_bytes(legacy.read_bytes())
            except OSError:
                pass
    return p


def runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/{APP_ID}-{os.getuid()}"
    p = Path(base) / APP_ID
    p.mkdir(parents=True, exist_ok=True)
    return p


def socket_path() -> Path:
    return runtime_dir() / "daemon.sock"


def last_snip_path() -> Path:
    return runtime_dir() / "last_snip.png"


def load_config() -> dict[str, Any]:
    global _cfg_cache
    p = config_path()
    try:
        mtime = p.stat().st_mtime_ns
    except OSError:
        return dict(DEFAULT_CONFIG)
    if _cfg_cache is not None and _cfg_cache[0] == mtime:
        return dict(_cfg_cache[1])
    cfg = dict(DEFAULT_CONFIG)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            cfg.update(data)
    except Exception:
        pass
    _cfg_cache = (mtime, cfg)
    return dict(cfg)


def save_config(cfg: dict[str, Any]) -> None:
    global _cfg_cache
    p = config_path()
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    p.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    try:
        _cfg_cache = (p.stat().st_mtime_ns, merged)
    except OSError:
        _cfg_cache = None
