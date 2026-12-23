"""Configuration and runtime paths for kde-win-snipper."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

APP_ID = "kde-win-snipper"
APP_NAME = "Snipping Tool"

DEFAULT_CONFIG: dict[str, Any] = {
    "default_mode": "rectangle",
    "theme": "auto",  # "auto" (follows KDE Light/Dark), "light", "dark"
    "confirm_pill_after_snip": True,  # Show quick Edit | Done pill right after release (already on clipboard)
    "show_toast": True,
    "open_editor_after_snip": False,
    "auto_copy_edits": True,  # Automatically keep Wayland clipboard synced when editing
    "auto_save": False,
    "auto_save_dir": str(Path.home() / "Pictures" / "Screenshots"),
    "include_cursor": False,
    "delay_seconds": 0,
}


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    p = Path(base) / APP_ID
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return config_dir() / "config.json"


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
    cfg = dict(DEFAULT_CONFIG)
    p = config_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    p = config_path()
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    p.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
