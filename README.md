# Snippie

A lightweight **Windows 11-style snipping & image markup tool** for **KDE Plasma 6 Wayland**, focused on instant clipboard capture, an uncluttered Fluent overlay, and a compact markup editor.

## History & Context

Snippie was built during a move from Windows 11 to KDE Plasma 6 Wayland (Kubuntu 26.04 LTS). KDE's built-in Spectacle is capable (and stays untouched for screen recording), but its image-capture overlay felt busier than Windows 11's quick `Win + Shift + S` → drag → paste flow.

Originally started as `kde-win-snipper`, Snippie grew across quick iterations to bridge that gap:

- **`v1.0.0`** — Native C++ Qt6 helper talking directly to `org.kde.KWin.ScreenShot2` (fast, full-resolution Wayland capture without XDG portal popups, with automatic Spectacle fallback), a warm background daemon holding `KGlobalAccel` hotkeys, a centered Fluent capture bar, and clipboard-first PNG copy.
- **`v1.1.0`** — Post-capture `Copied | Edit | Done` floating pill with adjustable handles, automatic KDE Light/Dark theme following, and a Windows 11-style markup editor (Pen, Highlighter, stroke-accurate Eraser, floating Shapes bar with Fill/Outline, Crop, optional `tesseract` OCR, and external image-editor handoff).
- **`v1.2.0`–`v1.3.x`** — Modular refactor (`editor.py`, `canvas.py`, `widgets.py`), hot-path performance upgrades (parallel `mmap` capture, async background `wl-copy` + zero-re-encode PNG saves, tiled `QBrush` canvas, zero-copy CoW undo, zero-wakeup daemon), enlarged HiDPI icons, auto-scaling preview on resize/maximize, `Save` button in the overlay bar, and automatic dismissal on `Alt + Tab` / focus loss.
- **`v1.4.0`** — Rebranded as **Snippie** with a redesigned Fluent app icon.

## AI Disclosure

This project was built collaboratively with AI coding assistants (primarily Gemini via Antigravity), which wrote the bulk of the code and automated checks under iterative human direction, requirements, visual feedback, and live testing on KDE Plasma 6 Wayland. Review the code before relying on it in your own setup, as it was tailored around one personal KDE Wayland workflow rather than broad multi-distro packaging.

## What It Does

- **Capture overlay (`Print` / `Win + Shift + S`):** Rectangle, Freeform (transparent PNG), Window, and Full-screen modes. Drag and release copies straight to the Wayland clipboard (`wl-copy`, no auto-save or toast spam by default) and shows a compact `Copied | Edit | Save | Done` bar; `Alt + Tab`bing away closes cleanly.
- **Markup editor:** Light/Dark adaptive Windows 11 toolbar with Ballpoint Pen, Highlighter, Stroke Eraser (*Erase all ink*), Shapes (Rectangle, Ellipse, Line, Arrow with Fill/Outline/Opacity/Size popovers), interactive Crop, optional Text Actions OCR (`tesseract`), auto-scaling preview on resize/maximize, Undo/Redo, Save As, Copy, and external image-app handoff.
- **Direct shortcuts:** `Alt + Print` captures the active window; `Meta + Print` / `Shift + Print` captures full screen straight to the clipboard.

## Requirements & Build

Tested on **Kubuntu 26.04 LTS (KDE Plasma 6.6, Wayland)**.

- **Runtime:** Python 3, PyQt6, `python3-gi` (D-Bus/GLib), `wl-clipboard` (`wl-copy`), and optionally `tesseract-ocr` for Text Actions.
- **Build (C++ `ScreenShot2` helper):** `g++`, `pkg-config`, `qt6-base-dev` (`Qt6Core`, `Qt6DBus`, `Qt6Gui`).

```bash
make install          # User-local (~/.local)
# or:
sudo make install-system   # System-wide (/usr/local)
snippie --daemon
```

> **Note on `ScreenShot2`:** KWin restricts `org.kde.KWin.ScreenShot2` to binaries declared with `X-KDE-DBUS-Restricted-Interfaces=org.kde.KWin.ScreenShot2` in a matching `.desktop` file. If not configured, the helper falls back automatically to `spectacle -f -b -n`.

### CLI

```bash
snippie --snip              # Open capture overlay (default)
snippie --snip --mode window
snippie --active-window     # Active window -> clipboard
snippie --fullscreen        # Full screen -> clipboard
snippie --editor [file]     # Open markup editor
snippie --daemon            # Run background daemon
```

## License

Licensed under the [MIT License](LICENSE).
