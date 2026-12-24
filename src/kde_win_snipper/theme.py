"""Windows 11 Fluent Light & Dark theme detection (auto-follows KDE Plasma kdeglobals)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess

from .config import load_config


@dataclass(frozen=True)
class ThemePalette:
    is_dark: bool
    window_bg: str
    toolbar_bg: str
    canvas_bg: str
    surface_bg: str
    surface_rgba: str
    hover_bg: str
    checked_bg: str
    pressed_bg: str
    border: str
    border_strong: str
    divider: str
    text: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_text: str
    checker_a: str
    checker_b: str
    shadow_alpha: int


LIGHT_PALETTE = ThemePalette(
    is_dark=False,
    window_bg="#f3f3f3",
    toolbar_bg="#f6f6f6",
    canvas_bg="#f0f0f0",
    surface_bg="#ffffff",
    surface_rgba="rgba(249, 249, 249, 244)",
    hover_bg="rgba(0, 0, 0, 14)",
    checked_bg="rgba(0, 0, 0, 22)",
    pressed_bg="rgba(0, 0, 0, 30)",
    border="rgba(0, 0, 0, 22)",
    border_strong="rgba(0, 0, 0, 38)",
    divider="rgba(0, 0, 0, 24)",
    text="#1a1a1a",
    text_muted="#5c5c5c",
    accent="#0067c0",
    accent_hover="#1975c5",
    accent_text="#ffffff",
    checker_a="#e0e0e0",
    checker_b="#f6f6f6",
    shadow_alpha=58,
)

DARK_PALETTE = ThemePalette(
    is_dark=True,
    window_bg="#191919",
    toolbar_bg="#202020",
    canvas_bg="#181818",
    surface_bg="#2b2b2b",
    surface_rgba="rgba(34, 34, 34, 242)",
    hover_bg="rgba(255, 255, 255, 20)",
    checked_bg="rgba(255, 255, 255, 30)",
    pressed_bg="rgba(255, 255, 255, 40)",
    border="rgba(255, 255, 255, 26)",
    border_strong="rgba(255, 255, 255, 42)",
    divider="rgba(255, 255, 255, 30)",
    text="#f3f3f3",
    text_muted="#a6a6a6",
    accent="#60cdff",
    accent_hover="#7ad6ff",
    accent_text="#0a0a0a",
    checker_a="#2a2a2a",
    checker_b="#222222",
    shadow_alpha=150,
)


_KDEGLOBALS_PATH = Path.home() / ".config" / "kdeglobals"
_THEME_CACHE: tuple[int, bool] | None = None


def _detect_kde_is_dark() -> bool:
    global _THEME_CACHE
    try:
        mtime = _KDEGLOBALS_PATH.stat().st_mtime_ns
    except OSError:
        mtime = -1
    if _THEME_CACHE is not None and _THEME_CACHE[0] == mtime:
        return _THEME_CACHE[1]

    scheme_name = ""
    bg_luma: float | None = None
    if mtime >= 0:
        try:
            section = ""
            for raw in _KDEGLOBALS_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw.strip()
                if line.startswith("["):
                    section = line.lower()
                elif section == "[general]" and line.lower().startswith("colorscheme="):
                    scheme_name = line.split("=", 1)[1].strip().lower()
                elif section == "[colors:window]" and line.lower().startswith("backgroundnormal="):
                    parts = [int(x.strip()) for x in line.split("=", 1)[1].split(",")[:3]]
                    if len(parts) == 3:
                        bg_luma = 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
        except Exception:
            pass

    result = False
    if bg_luma is not None:
        result = bg_luma < 128.0
    elif "light" in scheme_name:
        result = False
    elif any(k in scheme_name for k in ("dark", "noir", "black")):
        result = True
    else:
        try:
            out = subprocess.run(
                ["kreadconfig6", "--file", "kdeglobals", "--group", "General", "--key", "ColorScheme"],
                capture_output=True,
                text=True,
                timeout=1.0,
            ).stdout.strip().lower()
            if "dark" in out:
                result = True
        except Exception:
            pass

    _THEME_CACHE = (mtime, result)
    return result


def current_palette(theme_override: str | None = None) -> ThemePalette:
    pref = (theme_override or load_config().get("theme", "auto") or "auto").lower()
    if pref == "light":
        return LIGHT_PALETTE
    if pref == "dark":
        return DARK_PALETTE
    return DARK_PALETTE if _detect_kde_is_dark() else LIGHT_PALETTE
