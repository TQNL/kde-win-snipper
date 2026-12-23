# kde-win-snipper

Faithful recreation of the **Windows 11 Snipping Tool (Image side)** for **KDE Plasma 6 Wayland** — built for clean Fluent Dark visual polish, zero floating toolbar clutter, native HiDPI accuracy, and instant (< 70 ms) capture speed.

## Features

- **Authentic Windows 11 Top Capture Bar (`PrintScreen` / `Win + Shift + S`):**
  - Compact centered Fluent Dark floating pill with crisp HiDPI vector icons and active `#60cdff` indicator pill:
    - **Rectangle (`1`)** — drag & release for instant clipboard copy, live physical-pixel `W × H` badge, `Shift` for 1:1 square, right-click resets drag cleanly.
    - **Freeform (`2`)** — smooth anti-aliased lasso cropped tightly with transparent alpha PNG.
    - **Window (`3`)** — live hover highlight over open windows, single-click to capture.
    - **Full-screen (`4`)** — single click captures entire native display.
  - Auto-hides the top bar if you drag near the top edge so `y = 0` UI is never blocked.
- **Native ~68 ms KWin `ScreenShot2` Backend:**
  - Lightweight C++ Qt6 helper (`native/kde-win-snipper-capture.cpp`) talks directly to `org.kde.KWin.ScreenShot2` with `native-resolution=true` (full `2560×1600` physical pixels, zero XDG portal prompts, automatic fallback to `spectacle -f -b -n`).
- **Warm Background Daemon (`kde-win-snipper.service`):**
  - Keeps Qt initialized on a Unix socket (`$XDG_RUNTIME_DIR/kde-win-snipper/daemon.sock`) so pressing `PrintScreen` / `Win + Shift + S` freezes & dims the screen instantaneously.
- **No Auto-Save by Default + Native KDE Toast:**
  - Copies crisp PNG straight to the Wayland clipboard (`wl-copy --type image/png`) and shows a clean KDE notification with thumbnail and **Markup & Edit** / **Save As…** actions.
- **Clean Windows 11 Dark Fluent Markup Editor:**
  - Single unified top command bar (no scattered edge panels): `+ New`, capture delay (`0s / 3s / 5s / 10s`), **Ballpoint Pen**, **Highlighter**, **Stroke Eraser**, **Shapes** (`Arrow`, `Rectangle`, `Ellipse`, `Line`), interactive **Crop**, **Undo / Redo**, **Copy** (`Ctrl+C`), **Save As** (`Ctrl+S`), and settings popover (`···`).

## Quick Build & Install

```bash
make install
systemctl --user enable --now kde-win-snipper.service
```

## CLI Usage

```bash
kde-win-snipper --snip              # Open Windows 11 capture bar (default)
kde-win-snipper --snip --mode window
kde-win-snipper --active-window     # Instant active window -> clipboard
kde-win-snipper --fullscreen        # Instant full screen -> clipboard
kde-win-snipper --editor [file]     # Open clean Windows 11 markup editor
kde-win-snipper --daemon            # Run background daemon
```
