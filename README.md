# kde-win-snipper

A lightweight recreation of the **Windows 11 Snipping Tool (image side)** for **KDE Plasma 6 Wayland**, focused on instant clipboard capture, an uncluttered Fluent overlay, and a compact markup editor.

## History & Context

This tool was built during a move from Windows 11 to KDE Plasma 6 Wayland (Kubuntu 26.04 LTS). KDE's built-in Spectacle is capable (and stays untouched for screen recording), but its image-capture overlay felt busier than Windows 11's quick `Win + Shift + S` → drag → paste flow.

`kde-win-snipper` grew across three quick iterations to bridge that gap:

- **`v1.0.0`** — Native C++ Qt6 helper talking directly to `org.kde.KWin.ScreenShot2` (fast, full-resolution Wayland capture without XDG portal popups, with automatic Spectacle fallback), a warm background daemon holding `KGlobalAccel` hotkeys, a centered Fluent capture bar, and clipboard-first PNG copy.
- **`v1.1.0`** — Post-capture `Copied | Edit | Done` floating pill with adjustable handles, automatic KDE Light/Dark theme following, and a Windows 11-style markup editor (Pen, Highlighter, stroke-accurate Eraser, floating Shapes bar with Fill/Outline, Crop, optional `tesseract` OCR, and external image-editor handoff).
- **`v1.2.0`** — Split the editor into modular components (`editor.py`, `canvas.py`, `widgets.py`), optimized hot paths (parallel capture/window query, tiled `QBrush` canvas, zero-copy CoW undo, cached HiDPI vector icons), and enlarged/sharpened the icons to match Windows 11 proportions at fractional scaling.

## AI Disclosure

This project was built collaboratively with AI coding assistants (primarily Gemini via Antigravity), which wrote the bulk of the code and automated checks under iterative human direction, requirements, visual feedback, and live testing on KDE Plasma 6 Wayland. Review the code before relying on it in your own setup, as it was tailored around one personal KDE Wayland workflow rather than broad multi-distro packaging.

## What It Does

- **Capture overlay (`Print` / `Win + Shift + S`):** Rectangle, Freeform (transparent PNG), Window, and Full-screen modes. Drag and release copies straight to the Wayland clipboard (`wl-copy`, no auto-save by default) and shows a compact `Copied | Edit | Save | Done` bar plus a native KDE toast notification.
- **Markup editor:** Light/Dark adaptive Windows 11 toolbar with Ballpoint Pen, Highlighter, Stroke Eraser (*Erase all ink*), Shapes (Rectangle, Ellipse, Line, Arrow with Fill/Outline/Opacity/Size popovers), interactive Crop, optional Text Actions OCR (`tesseract`), Undo/Redo, Save As, Copy, and external image-app handoff.
- **Direct shortcuts:** `Alt + Print` captures the active window; `Meta + Print` / `Shift + Print` captures full screen straight to the clipboard.

## Requirements & Build

Tested on **Kubuntu 26.04 LTS (KDE Plasma 6.6, Wayland)**.

- **Runtime:** Python 3, PyQt6, `python3-gi` (D-Bus/GLib), `wl-clipboard` (`wl-copy`), and optionally `tesseract-ocr` for Text Actions.
- **Build (C++ `ScreenShot2` helper):** `g++`, `pkg-config`, `qt6-base-dev` (`Qt6Core`, `Qt6DBus`, `Qt6Gui`).

```bash
make install
kde-win-snipper --daemon
```

> **Note on `ScreenShot2`:** KWin restricts `org.kde.KWin.ScreenShot2` to binaries declared with `X-KDE-DBUS-Restricted-Interfaces=org.kde.KWin.ScreenShot2` in a matching `.desktop` file. If not configured, the helper falls back automatically to `spectacle -f -b -n`.

### CLI

```bash
kde-win-snipper --snip              # Open capture overlay (default)
kde-win-snipper --snip --mode window
kde-win-snipper --active-window     # Active window -> clipboard
kde-win-snipper --fullscreen        # Full screen -> clipboard
kde-win-snipper --editor [file]     # Open markup editor
kde-win-snipper --daemon            # Run background daemon
```

## License

Licensed under the [MIT License](LICENSE).
