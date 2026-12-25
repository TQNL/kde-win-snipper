"""Snippie markup editor (Windows 11 Fluent Light/Dark parity with crisp HiDPI icons)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import shutil
import subprocess

from PyQt6.QtCore import QEvent, QObject, QProcess, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QColor,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QKeySequence,
    QShortcut,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .canvas import MarkupCanvas, StrokeItem
from .clipboard import (
    copy_image_if_changed,
    copy_image_to_clipboard,
    copy_text_to_clipboard,
    preencode_image_async,
    save_image_with_dialog,
)
from .config import load_config, runtime_dir, save_config
from .icons import make_dot_icon, make_icon
from .theme import current_palette
from .widgets import EraserPopover, FluentStylePopover, FluentToolButton

# Exported aliases for clean module ergonomics & test imports
_FluentStylePopover = FluentStylePopover
__all__ = ["SnipEditorWindow", "MarkupCanvas", "StrokeItem", "FluentStylePopover", "_FluentStylePopover"]


class SnipEditorWindow(QMainWindow):
    """Snippie markup editor with Windows 11 Fluent Light/Dark parity."""

    newSnipRequested = pyqtSignal(int, str)  # (delay_seconds, mode)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cfg = load_config()
        self._pal = current_palette()
        self._active_tool = "pen"
        self._active_shape = "rect"
        self._selected_mode = str(self._cfg.get("default_mode", "rectangle"))
        self._selected_delay = int(self._cfg.get("delay_seconds", 0))
        self._ocr_proc: QProcess | None = None
        self._ocr_tmp: Path | None = None
        self._auto_fit: bool = True
        self._clipboard_dirty: bool = False
        self._has_edits: bool = False
        self._armed_for_leave: bool = False
        self._in_modal_dialog: bool = False
        self._cached_flat: QImage | None = None

        self.setWindowTitle("Snippie")
        self.resize(1060, 700)
        self.setMinimumSize(920, 480)

        self._paint_net_bin = Path.home() / ".local" / "bin" / "paint-dot-net"
        self._has_paint_net = self._paint_net_bin.exists()
        self._has_tesseract = bool(shutil.which("tesseract"))

        # Silently pre-encode flattened PNG in RAM while idle (never writes to clipboard!)
        # Actual clipboard push happens ONCE when leaving/closing Snippie (zero history spam).
        self._preencode_timer = QTimer(self)
        self._preencode_timer.setSingleShot(True)
        self._preencode_timer.setInterval(350)
        self._preencode_timer.timeout.connect(self._preencode_current)

        self._build_ui()
        self._apply_theme()

        app = QGuiApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(self._on_app_state_changed)

        QShortcut(QKeySequence.StandardKey.Copy, self, self._copy_current)
        QShortcut(QKeySequence.StandardKey.Save, self, self._save_as)
        QShortcut(QKeySequence.StandardKey.Undo, self, self._undo)
        QShortcut(QKeySequence.StandardKey.Redo, self, self._redo)
        QShortcut(QKeySequence("Ctrl+N"), self, self._trigger_new)
        QShortcut(QKeySequence("Ctrl+0"), self, self._fit_zoom)
        QShortcut(QKeySequence("Ctrl+1"), self, lambda: self._set_manual_zoom(1.0))
        QShortcut(QKeySequence("Ctrl+="), self, lambda: self._set_manual_zoom(self._canvas._zoom * 1.15))
        QShortcut(QKeySequence("Ctrl++"), self, lambda: self._set_manual_zoom(self._canvas._zoom * 1.15))
        QShortcut(QKeySequence("Ctrl+-"), self, lambda: self._set_manual_zoom(self._canvas._zoom / 1.15))

    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)
        main_v = QVBoxLayout(central)
        main_v.setContentsMargins(0, 0, 0, 0)
        main_v.setSpacing(0)

        # ---- Single unified Windows 11 top command bar (airy 56px height, crisp 24px icons!) ----
        self._top_bar = QFrame(central)
        self._top_bar.setObjectName("TopBar")
        self._top_bar.setFixedHeight(56)
        tb = QHBoxLayout(self._top_bar)
        tb.setContentsMargins(12, 6, 12, 6)
        tb.setSpacing(5)

        # Left: + New, compact icon Mode button, compact icon Delay button
        self._new_btn = QPushButton(" New", self._top_bar)
        self._new_btn.setObjectName("NewBtn")
        self._new_btn.setFixedHeight(36)
        self._new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_btn.setToolTip("Start a new snip (Ctrl+N)")
        self._new_btn.clicked.connect(self._trigger_new)
        tb.addWidget(self._new_btn)

        self._mode_btn = QToolButton(self._top_bar)
        self._mode_btn.setObjectName("CompactDropBtn")
        self._mode_btn.setFixedHeight(36)
        self._mode_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._mode_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mode_btn.setToolTip("Snipping mode for + New")
        tb.addWidget(self._mode_btn)

        self._delay_btn = QToolButton(self._top_bar)
        self._delay_btn.setObjectName("CompactDropBtn")
        self._delay_btn.setFixedHeight(36)
        self._delay_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._delay_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._delay_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delay_btn.setToolTip("Capture delay for + New")
        tb.addWidget(self._delay_btn)

        tb.addStretch(1)

        # Center: Windows 11 markup tools (40x38 buttons with bold 24px icons)
        self._tool_btns: dict[str, FluentToolButton] = {}
        tool_specs = [
            ("pen", "Ballpoint pen — click again for colors, opacity & size"),
            ("highlighter", "Highlighter — click again for colors, opacity & size"),
            ("eraser", "Eraser — click stroke to remove; click again for Erase all ink"),
            ("shapes", "Shapes — Rectangle, Circle, Line, Arrow with Fill & Outline"),
            ("crop", "Image crop (Enter applies, Esc cancels)"),
        ]
        if self._has_tesseract:
            tool_specs.append(("ocr", "Text actions — extract & copy text (OCR)"))

        for key, tip in tool_specs:
            btn = FluentToolButton(self._pal, self._top_bar)
            btn.setFixedSize(40, 38)
            btn.setCheckable(True)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, k=key: self._on_tool_clicked(k))
            tb.addWidget(btn)
            self._tool_btns[key] = btn

        self._div1 = QFrame(self._top_bar)
        self._div1.setFixedSize(1, 24)
        tb.addSpacing(3)
        tb.addWidget(self._div1)
        tb.addSpacing(3)

        self._undo_btn = FluentToolButton(self._pal, self._top_bar)
        self._undo_btn.setFixedSize(38, 38)
        self._undo_btn.setToolTip("Undo (Ctrl+Z)")
        self._undo_btn.clicked.connect(self._undo)
        tb.addWidget(self._undo_btn)

        self._redo_btn = FluentToolButton(self._pal, self._top_bar)
        self._redo_btn.setFixedSize(38, 38)
        self._redo_btn.setToolTip("Redo (Ctrl+Y)")
        self._redo_btn.clicked.connect(self._redo)
        tb.addWidget(self._redo_btn)

        tb.addStretch(1)

        # Right: Edit in Paint.NET (split button), Save, Copy, More (...)
        self._paint_btn = QToolButton(self._top_bar)
        self._paint_btn.setObjectName("PaintBtn")
        self._paint_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._paint_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._paint_btn.setFixedHeight(36)
        if self._has_paint_net:
            self._paint_btn.setText(" Edit in Paint.NET")
            self._paint_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
            self._paint_btn.setToolTip("Open in Paint.NET (or click arrow for default image viewer)")
            pmenu = QMenu(self._paint_btn)
            act_pnet = QAction("Edit in Paint.NET", pmenu)
            act_pnet.triggered.connect(lambda: self._edit_in_paint_app(force_xdg=False))
            act_def = QAction("Open in default image app (Gwenview)", pmenu)
            act_def.triggered.connect(lambda: self._edit_in_paint_app(force_xdg=True))
            pmenu.addAction(act_pnet)
            pmenu.addAction(act_def)
            self._paint_btn.setMenu(pmenu)
        else:
            self._paint_btn.setText(" Edit in Image App")
            self._paint_btn.setToolTip("Open this snip in your default image app")
        self._paint_btn.clicked.connect(lambda: self._edit_in_paint_app(force_xdg=False))
        tb.addWidget(self._paint_btn)

        self._save_btn = FluentToolButton(self._pal, self._top_bar)
        self._save_btn.setFixedSize(38, 38)
        self._save_btn.setToolTip("Save As (Ctrl+S)")
        self._save_btn.clicked.connect(self._save_as)
        tb.addWidget(self._save_btn)

        self._copy_btn = FluentToolButton(self._pal, self._top_bar)
        self._copy_btn.setFixedSize(38, 38)
        self._copy_btn.setToolTip("Copy (Ctrl+C)")
        self._copy_btn.clicked.connect(self._copy_current)
        tb.addWidget(self._copy_btn)

        self._more_btn = FluentToolButton(self._pal, self._top_bar)
        self._more_btn.setFixedSize(36, 38)
        self._more_btn.setToolTip("See more / Settings")
        self._more_btn.clicked.connect(lambda: self._show_settings_menu(self._more_btn))
        tb.addWidget(self._more_btn)

        main_v.addWidget(self._top_bar)

        # ---- Floating Windows 11 Shapes Sub-Bar ----
        self._shapes_bar_wrap = QWidget(central)
        self._shapes_bar_wrap.setVisible(False)
        sw_lay = QHBoxLayout(self._shapes_bar_wrap)
        sw_lay.setContentsMargins(0, 8, 0, 6)
        sw_lay.addStretch(1)

        self._shapes_pill = QFrame(self._shapes_bar_wrap)
        self._shapes_pill.setObjectName("ShapesPill")
        self._shapes_shadow = QGraphicsDropShadowEffect(self._shapes_pill)
        self._shapes_shadow.setBlurRadius(18)
        self._shapes_shadow.setOffset(0, 4)
        self._shapes_shadow.setColor(QColor(0, 0, 0, self._pal.shadow_alpha))
        self._shapes_pill.setGraphicsEffect(self._shapes_shadow)

        sp_lay = QHBoxLayout(self._shapes_pill)
        sp_lay.setContentsMargins(8, 5, 10, 5)
        sp_lay.setSpacing(4)

        self._shape_btns: dict[str, FluentToolButton] = {}
        for key, tip in (
            ("rect", "Rectangle"),
            ("ellipse", "Circle / Ellipse"),
            ("line", "Line"),
            ("arrow", "Arrow"),
        ):
            sb = FluentToolButton(self._pal, self._shapes_pill)
            sb.setFixedSize(38, 34)
            sb.setCheckable(True)
            sb.setToolTip(tip)
            sb.clicked.connect(lambda _=False, k=key: self._select_shape(k))
            sp_lay.addWidget(sb)
            self._shape_btns[key] = sb

        self._sdiv = QFrame(self._shapes_pill)
        self._sdiv.setFixedSize(1, 22)
        sp_lay.addSpacing(4)
        sp_lay.addWidget(self._sdiv)
        sp_lay.addSpacing(4)

        self._fill_btn = QPushButton("  Fill ▾", self._shapes_pill)
        self._fill_btn.setObjectName("SubPillBtn")
        self._fill_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fill_btn.clicked.connect(lambda: self._open_popover(self._fill_pop, self._fill_btn))
        sp_lay.addWidget(self._fill_btn)

        self._outline_btn = QPushButton("  Outline ▾", self._shapes_pill)
        self._outline_btn.setObjectName("SubPillBtn")
        self._outline_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._outline_btn.clicked.connect(lambda: self._open_popover(self._outline_pop, self._outline_btn))
        sp_lay.addWidget(self._outline_btn)

        sw_lay.addWidget(self._shapes_pill)
        sw_lay.addStretch(1)
        main_v.addWidget(self._shapes_bar_wrap)

        # ---- Contextual Crop strip ----
        self._crop_bar = QFrame(central)
        self._crop_bar.setObjectName("CropBar")
        self._crop_bar.setFixedHeight(44)
        self._crop_bar.setVisible(False)
        cb = QHBoxLayout(self._crop_bar)
        cb.setContentsMargins(14, 4, 14, 4)
        cb.addStretch(1)
        cb.addWidget(QLabel("Drag corners to crop  (Enter to apply, Esc to cancel)", self._crop_bar))
        cb.addSpacing(12)
        apply_btn = QPushButton("Apply crop", self._crop_bar)
        apply_btn.setObjectName("AccentBtn")
        apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_btn.clicked.connect(self._apply_crop)
        cancel_btn = QPushButton("Cancel", self._crop_bar)
        cancel_btn.setObjectName("NewBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self._cancel_crop)
        cb.addWidget(apply_btn)
        cb.addWidget(cancel_btn)
        cb.addStretch(1)
        main_v.addWidget(self._crop_bar)

        # ---- Main Canvas Well ----
        self._scroll = QScrollArea(central)
        self._scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._scroll.setWidgetResizable(False)

        self._canvas = MarkupCanvas(self._pal, self._scroll)
        self._canvas.historyChanged.connect(self._update_buttons)
        self._canvas.contentMutated.connect(self._on_canvas_mutated)
        self._canvas.zoomChanged.connect(self._update_status)
        self._scroll.setWidget(self._canvas)
        self._scroll.viewport().installEventFilter(self)

        self._welcome = QLabel(
            "Press  PrintScreen  or  Win + Shift + S  to capture\nor click  + New  above.",
            central,
        )
        self._welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main_v.addWidget(self._welcome, 1)
        main_v.addWidget(self._scroll, 1)
        self._scroll.setVisible(False)

        # ---- OCR Text Actions Drawer ----
        self._ocr_drawer = QFrame(central)
        self._ocr_drawer.setObjectName("OcrDrawer")
        self._ocr_drawer.setVisible(False)
        od = QVBoxLayout(self._ocr_drawer)
        od.setContentsMargins(14, 8, 14, 10)
        od.setSpacing(6)
        od_top = QHBoxLayout()
        od_top.addWidget(QLabel("Extracted text (OCR)", self._ocr_drawer))
        od_top.addStretch(1)
        copy_ocr = QPushButton("Copy all text", self._ocr_drawer)
        copy_ocr.setObjectName("AccentBtn")
        copy_ocr.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_ocr.clicked.connect(self._copy_ocr_text)
        close_ocr = QPushButton("Close", self._ocr_drawer)
        close_ocr.setObjectName("NewBtn")
        close_ocr.setCursor(Qt.CursorShape.PointingHandCursor)
        close_ocr.clicked.connect(lambda: self._ocr_drawer.setVisible(False))
        od_top.addWidget(copy_ocr)
        od_top.addWidget(close_ocr)
        od.addLayout(od_top)
        self._ocr_text = QPlainTextEdit(self._ocr_drawer)
        self._ocr_text.setReadOnly(True)
        self._ocr_text.setFixedHeight(96)
        od.addWidget(self._ocr_text)
        main_v.addWidget(self._ocr_drawer)

        # ---- Bottom Status Bar ----
        self._status_bar = QFrame(central)
        self._status_bar.setObjectName("StatusBar")
        self._status_bar.setFixedHeight(30)
        sb = QHBoxLayout(self._status_bar)
        sb.setContentsMargins(14, 0, 14, 0)
        self._status_left = QLabel("Ready", self._status_bar)
        self._status_right = QLabel("", self._status_bar)
        self._status_right.setCursor(Qt.CursorShape.PointingHandCursor)
        self._status_right.setToolTip("Click or press Ctrl+0 to fit image to window")
        self._status_right.installEventFilter(self)
        sb.addWidget(self._status_left)
        sb.addStretch(1)
        sb.addWidget(self._status_right)
        main_v.addWidget(self._status_bar)

        self._build_mode_delay_menus()
        self._rebuild_popovers()
        self._select_shape("rect")
        self._set_tool("pen")

    def _build_mode_delay_menus(self) -> None:
        m_menu = QMenu(self._mode_btn)
        m_grp = QActionGroup(m_menu)
        for key, label in (("rectangle", "Rectangle"), ("freeform", "Freeform"), ("window", "Window"), ("fullscreen", "Full screen")):
            act = QAction(label, m_menu)
            act.setCheckable(True)
            act.setChecked(self._selected_mode == key)
            act.triggered.connect(lambda _=False, k=key: self._set_capture_mode(k))
            m_grp.addAction(act)
            m_menu.addAction(act)
        self._mode_btn.setMenu(m_menu)

        d_menu = QMenu(self._delay_btn)
        d_grp = QActionGroup(d_menu)
        for sec, label in ((0, "No delay"), (3, "3 seconds"), (5, "5 seconds"), (10, "10 seconds")):
            act = QAction(label, d_menu)
            act.setCheckable(True)
            act.setChecked(self._selected_delay == sec)
            act.triggered.connect(lambda _=False, s=sec: self._set_delay_sec(s))
            d_grp.addAction(act)
            d_menu.addAction(act)
        self._delay_btn.setMenu(d_menu)
        self._refresh_mode_delay_buttons()

    def _set_capture_mode(self, mode: str) -> None:
        self._selected_mode = mode
        self._cfg["default_mode"] = mode
        save_config(self._cfg)
        self._refresh_mode_delay_buttons()

    def _set_delay_sec(self, sec: int) -> None:
        self._selected_delay = sec
        self._cfg["delay_seconds"] = sec
        save_config(self._cfg)
        self._refresh_mode_delay_buttons()

    def _refresh_mode_delay_buttons(self) -> None:
        self._mode_btn.setIcon(make_icon(self._selected_mode, self._pal.text, 21))
        self._mode_btn.setIconSize(QSize(21, 21))
        self._mode_btn.setText(" ▾")
        self._delay_btn.setIcon(make_icon("timer", self._pal.text, 21))
        self._delay_btn.setIconSize(QSize(21, 21))
        self._delay_btn.setText(f" {self._selected_delay}s ▾" if self._selected_delay > 0 else " ▾")

    def _rebuild_popovers(self) -> None:
        p_col = getattr(self, "_pen_pop", None).selected_color if hasattr(self, "_pen_pop") else "#e81123"
        p_op = getattr(self, "_pen_pop", None).selected_opacity if hasattr(self, "_pen_pop") else 100
        p_sz = getattr(self, "_pen_pop", None).selected_size if hasattr(self, "_pen_pop") else 4

        h_col = getattr(self, "_hl_pop", None).selected_color if hasattr(self, "_hl_pop") else "#fff100"
        h_op = getattr(self, "_hl_pop", None).selected_opacity if hasattr(self, "_hl_pop") else 38
        h_sz = getattr(self, "_hl_pop", None).selected_size if hasattr(self, "_hl_pop") else 22

        o_col = getattr(self, "_outline_pop", None).selected_color if hasattr(self, "_outline_pop") else "#10c610"
        o_op = getattr(self, "_outline_pop", None).selected_opacity if hasattr(self, "_outline_pop") else 100
        o_sz = getattr(self, "_outline_pop", None).selected_size if hasattr(self, "_outline_pop") else 5

        f_col = getattr(self, "_fill_pop", None).selected_color if hasattr(self, "_fill_pop") else None
        f_op = getattr(self, "_fill_pop", None).selected_opacity if hasattr(self, "_fill_pop") else 35

        self._pen_pop = FluentStylePopover(self._pal, p_col, p_op, p_sz, 1, 24, allow_none=False, parent=self)
        self._hl_pop = FluentStylePopover(self._pal, h_col, h_op, h_sz, 8, 48, allow_none=False, parent=self)
        self._outline_pop = FluentStylePopover(self._pal, o_col, o_op, o_sz, 1, 22, allow_none=True, parent=self)
        self._fill_pop = FluentStylePopover(self._pal, f_col, f_op, None, 1, 20, allow_none=True, parent=self)
        self._eraser_pop = EraserPopover(self._pal, parent=self)

        self._pen_pop.changed.connect(self._sync_styles)
        self._hl_pop.changed.connect(self._sync_styles)
        self._outline_pop.changed.connect(self._sync_styles)
        self._fill_pop.changed.connect(self._sync_styles)
        self._eraser_pop.eraseAllRequested.connect(self._canvas.erase_all_ink)
        self._sync_styles()

    def _dismiss_popovers(self) -> None:
        for name in ("_pen_pop", "_hl_pop", "_outline_pop", "_fill_pop", "_eraser_pop"):
            pop = getattr(self, name, None)
            if pop is not None and pop.isVisible():
                pop.hide()

    def refresh_theme(self) -> None:
        new_pal = current_palette()
        if new_pal.is_dark != self._pal.is_dark:
            self._pal = new_pal
            self._canvas.set_palette_theme(self._pal)
            self._rebuild_popovers()
            self._apply_theme()

    def _apply_theme(self) -> None:
        pal = self._pal
        self.setStyleSheet(
            f"""
            QMainWindow, QWidget#CentralRoot {{
                background-color: {pal.canvas_bg};
                color: {pal.text};
                font-family: "Noto Sans", sans-serif;
            }}
            QFrame#TopBar {{
                background-color: {pal.toolbar_bg};
                border-bottom: 1px solid {pal.border};
            }}
            QFrame#ShapesPill {{
                background-color: {pal.surface_bg};
                border: 1px solid {pal.border_strong};
                border-radius: 10px;
            }}
            QFrame#CropBar, QFrame#OcrDrawer {{
                background-color: {pal.toolbar_bg};
                border-bottom: 1px solid {pal.border};
                border-top: 1px solid {pal.border};
            }}
            QFrame#StatusBar {{
                background-color: {pal.toolbar_bg};
                border-top: 1px solid {pal.border};
            }}
            QPushButton#NewBtn {{
                background-color: {pal.surface_bg};
                color: {pal.text};
                border: 1px solid {pal.border};
                border-radius: 7px;
                padding: 4px 13px;
                font-size: 13.5px;
                font-weight: 500;
            }}
            QPushButton#NewBtn:hover {{ background-color: {pal.hover_bg}; }}
            QToolButton#CompactDropBtn {{
                background-color: transparent;
                color: {pal.text_muted};
                border: 1px solid transparent;
                border-radius: 7px;
                padding: 2px 7px;
                font-size: 12px;
            }}
            QToolButton#CompactDropBtn:hover {{ background-color: {pal.hover_bg}; color: {pal.text}; }}
            QToolButton#CompactDropBtn::menu-indicator {{ image: none; width: 0px; }}
            QToolButton#PaintBtn {{
                background-color: {pal.surface_bg};
                color: {pal.text};
                border: 1px solid {pal.border};
                border-radius: 7px;
                padding: 4px 20px 4px 11px;
                font-size: 13px;
                font-weight: 500;
            }}
            QToolButton#PaintBtn:hover {{ background-color: {pal.hover_bg}; }}
            QToolButton#PaintBtn::menu-button {{
                border-left: 1px solid {pal.border};
                width: 18px;
                border-top-right-radius: 7px;
                border-bottom-right-radius: 7px;
            }}
            QPushButton#SubPillBtn {{
                background: transparent;
                color: {pal.text};
                border: 1px solid transparent;
                border-radius: 7px;
                padding: 5px 11px;
                font-size: 13px;
                font-weight: 500;
            }}
            QPushButton#SubPillBtn:hover {{ background-color: {pal.hover_bg}; }}
            QPushButton#AccentBtn {{
                background-color: {pal.accent};
                color: {pal.accent_text};
                border: none;
                border-radius: 7px;
                padding: 5px 14px;
                font-size: 12.5px;
                font-weight: 600;
            }}
            QPushButton#AccentBtn:hover {{ background-color: {pal.accent_hover}; }}
            QScrollArea {{ background-color: {pal.canvas_bg}; border: none; }}
            QPlainTextEdit {{
                background-color: {pal.surface_bg};
                color: {pal.text};
                border: 1px solid {pal.border};
                border-radius: 6px;
                font-size: 12px;
                padding: 6px;
            }}
            QMenu {{
                background-color: {pal.surface_bg};
                color: {pal.text};
                border: 1px solid {pal.border_strong};
                border-radius: 8px;
                padding: 4px;
            }}
            QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 5px; }}
            QMenu::item:selected {{ background-color: {pal.hover_bg}; }}
            """
        )
        self._div1.setStyleSheet(f"background: {pal.divider};")
        self._sdiv.setStyleSheet(f"background: {pal.divider};")
        self._shapes_shadow.setColor(QColor(0, 0, 0, pal.shadow_alpha))
        self._welcome.setStyleSheet(f"color: {pal.text_muted}; font-size: 14px;")
        self._status_left.setStyleSheet(f"color: {pal.text_muted}; font-size: 12px;")
        self._status_right.setStyleSheet(f"color: {pal.text_muted}; font-size: 12px;")

        for b in list(self._tool_btns.values()) + list(self._shape_btns.values()) + [
            self._undo_btn, self._redo_btn, self._save_btn, self._copy_btn, self._more_btn
        ]:
            b.set_palette_theme(pal)

        self._new_btn.setIcon(make_icon("new", pal.accent, 19))
        self._new_btn.setIconSize(QSize(19, 19))
        self._paint_btn.setIcon(make_icon("paint", pal.text, 20))
        self._paint_btn.setIconSize(QSize(20, 20))

        for btn, name in (
            (self._undo_btn, "undo"),
            (self._redo_btn, "redo"),
            (self._save_btn, "save"),
            (self._copy_btn, "copy"),
            (self._more_btn, "more"),
        ):
            btn.setIcon(make_icon(name, pal.text, 23))
            btn.setIconSize(QSize(23, 23))

        for k, icon_name in (("rect", "rect_shape"), ("ellipse", "ellipse_shape"), ("line", "line_shape"), ("arrow", "arrow")):
            self._shape_btns[k].setIcon(make_icon(icon_name, pal.text, 22))
            self._shape_btns[k].setIconSize(QSize(22, 22))

        self._refresh_mode_delay_buttons()
        self._refresh_tool_icons()

    def _refresh_tool_icons(self) -> None:
        pal = self._pal
        for key, dot in (
            ("pen", self._pen_pop.selected_color),
            ("highlighter", self._hl_pop.selected_color),
            ("eraser", None),
            ("shapes", None),
            ("crop", None),
            ("ocr", None),
        ):
            if key in self._tool_btns:
                self._tool_btns[key].setIcon(make_icon(key, pal.text, 24, accent_dot=dot))
                self._tool_btns[key].setIconSize(QSize(24, 24))

        if self._fill_pop.selected_color:
            self._fill_btn.setIcon(make_dot_icon(self._fill_pop.selected_color, pal.border_strong, True, 19))
        else:
            self._fill_btn.setIcon(make_icon("none_circle", pal.text_muted, 19))
        self._fill_btn.setIconSize(QSize(19, 19))

        if self._outline_pop.selected_color:
            self._outline_btn.setIcon(make_dot_icon(self._outline_pop.selected_color, pal.border_strong, False, 19))
        else:
            self._outline_btn.setIcon(make_icon("none_circle", pal.text_muted, 19))
        self._outline_btn.setIconSize(QSize(19, 19))

    def load_image(self, img: QImage, *, already_copied: bool = True) -> None:
        self._dismiss_popovers()
        self._preencode_timer.stop()
        self.refresh_theme()
        self._welcome.setVisible(False)
        self._scroll.setVisible(True)
        self._ocr_drawer.setVisible(False)
        self._canvas.set_image(img)
        self._auto_fit = True
        self._cached_flat = None
        self._has_edits = False
        self._clipboard_dirty = not already_copied
        self._armed_for_leave = False
        if self._clipboard_dirty:
            preencode_image_async(img)
        self._set_tool("pen" if self._active_tool in ("crop", "none") else self._active_tool)
        QTimer.singleShot(0, self._fit_zoom)
        self._update_buttons()

    def load_file(self, path: str | Path) -> bool:
        img = QImage(str(path))
        if img.isNull():
            return False
        self.load_image(img, already_copied=True)
        return True

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.isActiveWindow():
            self._armed_for_leave = True
        else:
            QTimer.singleShot(250, self._arm_leave)

    def _arm_leave(self) -> None:
        if self.isVisible():
            self._armed_for_leave = True

    def _on_app_state_changed(self, state: Qt.ApplicationState) -> None:
        if not self.isVisible():
            return
        if state == Qt.ApplicationState.ApplicationActive:
            self._armed_for_leave = True
            return
        if not self._armed_for_leave or self._in_modal_dialog:
            return
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return
        self._flush_auto_copy()

    def changeEvent(self, event: QEvent) -> None:
        et = event.type()
        if et == QEvent.Type.WindowActivate:
            self._armed_for_leave = True
        elif et == QEvent.Type.WindowStateChange:
            if self._armed_for_leave and self.isMinimized() and not self._in_modal_dialog:
                self._flush_auto_copy()
        super().changeEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._dismiss_popovers()
        self._preencode_timer.stop()
        self._flush_auto_copy()
        if self._active_tool == "crop":
            self._cancel_crop()
        self._ocr_drawer.setVisible(False)
        super().closeEvent(event)

    def _fit_zoom(self) -> None:
        self._auto_fit = True
        self._canvas.fit_to_viewport(self._scroll.viewport().size())

    def _set_manual_zoom(self, factor: float) -> None:
        self._auto_fit = False
        self._canvas.set_zoom(factor)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self._scroll.viewport() and event.type() == QEvent.Type.Resize:
            if self._auto_fit and self._canvas.has_image():
                self._canvas.fit_to_viewport(self._scroll.viewport().size())
        elif obj is self._status_right and event.type() == QEvent.Type.MouseButtonRelease:
            if self._canvas.has_image():
                self._fit_zoom()
                return True
        return super().eventFilter(obj, event)

    def _update_status(self, zoom: float | None = None) -> None:
        if not self._canvas.has_image():
            self._status_left.setText("Ready")
            self._status_right.setText("")
            return
        sz = self._canvas.image_size()
        suffix = " · Auto-copies on leave" if (self._clipboard_dirty and load_config().get("auto_copy_edits", True)) else ""
        self._status_left.setText(f"{sz.width()} × {sz.height()} px{suffix}")
        z = zoom if zoom is not None else self._canvas._zoom
        self._status_right.setText(f"{int(round(z * 100))}%")

    def _update_buttons(self) -> None:
        has_img = self._canvas.has_image()
        for btn in self._tool_btns.values():
            btn.setEnabled(has_img)
        self._paint_btn.setEnabled(has_img)
        self._copy_btn.setEnabled(has_img)
        self._save_btn.setEnabled(has_img)
        self._undo_btn.setEnabled(has_img and self._canvas.can_undo())
        self._redo_btn.setEnabled(has_img and self._canvas.can_redo())
        self._update_status()

    def _sync_styles(self) -> None:
        self._canvas.set_pen_style(self._pen_pop.selected_color, self._pen_pop.selected_opacity, self._pen_pop.selected_size)
        self._canvas.set_highlighter_style(self._hl_pop.selected_color, self._hl_pop.selected_opacity, self._hl_pop.selected_size)
        self._canvas.set_shape_style(
            self._active_shape,
            self._outline_pop.selected_color,
            self._outline_pop.selected_opacity,
            self._outline_pop.selected_size,
            self._fill_pop.selected_color,
            self._fill_pop.selected_opacity,
        )
        self._refresh_tool_icons()

    def _on_tool_clicked(self, key: str) -> None:
        if key == "ocr":
            self._tool_btns["ocr"].setChecked(False)
            self._run_ocr_async()
            return
        was_active = self._active_tool == key
        if was_active and key in ("pen", "highlighter", "eraser"):
            self._tool_btns[key].setChecked(True)
            pop = {"pen": self._pen_pop, "highlighter": self._hl_pop, "eraser": self._eraser_pop}[key]
            self._open_popover(pop, self._tool_btns[key])
            return
        self._set_tool("none" if was_active else key)

    def _select_shape(self, key: str) -> None:
        self._active_shape = key
        for k, b in self._shape_btns.items():
            b.setChecked(k == key)
        self._sync_styles()

    def _open_popover(self, popup: QWidget, anchor: QWidget) -> None:
        popup.adjustSize()
        pw, ph = popup.width(), popup.height()
        bot_left = anchor.mapToGlobal(anchor.rect().bottomLeft())
        top_left = anchor.mapToGlobal(anchor.rect().topLeft())
        x = bot_left.x() - (pw - anchor.width()) // 2
        y = bot_left.y() + 6

        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 8, min(avail.right() - pw - 8, x))
            if y + ph > avail.bottom() - 8:
                flipped_y = top_left.y() - ph - 6
                y = flipped_y if flipped_y >= avail.top() + 8 else max(avail.top() + 8, avail.bottom() - ph - 8)
        else:
            x, y = max(8, x), max(8, y)

        popup.move(x, y)
        popup.show()

    def _set_tool(self, key: str) -> None:
        self._active_tool = key
        for k, b in self._tool_btns.items():
            b.setChecked(k == key)
        self._shapes_bar_wrap.setVisible(key == "shapes")
        self._crop_bar.setVisible(key == "crop")
        self._canvas.set_tool(key)

    def _apply_crop(self) -> None:
        if self._canvas.apply_crop():
            self._set_tool("pen")
            self._fit_zoom()

    def _cancel_crop(self) -> None:
        self._canvas.cancel_crop()
        self._set_tool("pen")

    def _undo(self) -> None:
        self._canvas.undo()

    def _redo(self) -> None:
        self._canvas.redo()

    def _on_canvas_mutated(self) -> None:
        self._has_edits = True
        self._clipboard_dirty = True
        self._cached_flat = None
        if load_config().get("auto_copy_edits", True) and self._canvas.has_image():
            self._preencode_timer.start()
        self._update_status()

    def _preencode_current(self) -> None:
        if not self._canvas.has_image() or not self._clipboard_dirty:
            return
        img = self._canvas.render_flattened()
        self._cached_flat = img
        preencode_image_async(img)

    def _flush_auto_copy(self) -> None:
        self._preencode_timer.stop()
        if not self._canvas.has_image() or not self._clipboard_dirty:
            return
        if not load_config().get("auto_copy_edits", True):
            return
        img = self._cached_flat if self._cached_flat is not None else self._canvas.render_flattened()
        self._cached_flat = img
        _, copied = copy_image_if_changed(img, force=False)
        self._clipboard_dirty = False
        if copied:
            self._status_left.setText(f"Copied to clipboard ({img.width()} × {img.height()} px)")
        else:
            self._update_status()

    def _copy_current(self) -> None:
        if not self._canvas.has_image():
            return
        self._preencode_timer.stop()
        img = self._cached_flat if self._cached_flat is not None else self._canvas.render_flattened()
        self._cached_flat = img
        copy_image_to_clipboard(img, force=True)
        self._clipboard_dirty = False
        self._copy_btn.setIcon(make_icon("check", self._pal.accent, 23))
        self._status_left.setText(f"Copied to clipboard ({img.width()} × {img.height()} px)")
        QTimer.singleShot(1400, self._restore_copy_icon)

    def _restore_copy_icon(self) -> None:
        self._copy_btn.setIcon(make_icon("copy", self._pal.text, 23))
        self._update_status()

    def _save_as(self) -> None:
        if not self._canvas.has_image():
            return
        img = self._cached_flat if self._cached_flat is not None else self._canvas.render_flattened()
        self.save_image_dialog(img)

    def save_image_dialog(self, img: QImage) -> None:
        self._in_modal_dialog = True
        try:
            ok, final_path = save_image_with_dialog(img, parent=self)
        finally:
            self._in_modal_dialog = False
        if final_path is None:
            return
        if ok:
            self._status_left.setText(f"Saved to {final_path.name}")
        else:
            self._status_left.setText(f"Save failed: could not write {final_path.name}")

    def _edit_in_paint_app(self, force_xdg: bool = False) -> None:
        if not self._canvas.has_image():
            return
        rdir = runtime_dir()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]
        handoff = rdir / f"snip_handoff_{stamp}.png"
        img = self._cached_flat if self._cached_flat is not None else self._canvas.render_flattened()
        self._cached_flat = img
        img.save(str(handoff), "PNG")
        for stale in sorted(rdir.glob("snip_handoff_*.png"))[:-10]:
            try:
                stale.unlink(missing_ok=True)
            except OSError:
                pass
        if self._clipboard_dirty:
            copy_image_if_changed(img, force=False)
            self._clipboard_dirty = False
        cmd = [str(self._paint_net_bin), str(handoff)] if (not force_xdg and self._has_paint_net) else ["xdg-open", str(handoff)]
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self._status_left.setText("Opened in Paint.NET" if (not force_xdg and self._has_paint_net) else "Opened in default image app")

    def _run_ocr_async(self) -> None:
        if not self._canvas.has_image():
            return
        if self._ocr_proc is not None and self._ocr_proc.state() != QProcess.ProcessState.NotRunning:
            return
        tmp = runtime_dir() / f"ocr_input_{datetime.now().strftime('%H%M%S%f')}.png"
        self._canvas.render_flattened().save(str(tmp), "PNG")
        self._ocr_tmp = tmp
        self._status_left.setText("Recognizing text…")

        proc = QProcess(self)
        self._ocr_proc = proc
        proc.finished.connect(self._on_ocr_finished)
        proc.start("tesseract", [str(tmp), "stdout"])

    def _on_ocr_finished(self) -> None:
        proc = self._ocr_proc
        self._ocr_proc = None
        if self._ocr_tmp is not None:
            try:
                self._ocr_tmp.unlink(missing_ok=True)
            except OSError:
                pass
            self._ocr_tmp = None
        text = ""
        if proc is not None:
            text = bytes(proc.readAllStandardOutput()).decode("utf-8", errors="replace").strip()
            proc.deleteLater()
        self._ocr_text.setPlainText(text or "(No text detected in this snip.)")
        self._ocr_drawer.setVisible(True)
        self._update_status()

    def _copy_ocr_text(self) -> None:
        txt = self._ocr_text.toPlainText()
        if not txt:
            return
        copy_text_to_clipboard(txt)
        self._status_left.setText("Extracted text copied to clipboard")

    def _trigger_new(self) -> None:
        self._dismiss_popovers()
        # Preserve finished edits on clipboard before retaking; skip unedited draft
        if self._clipboard_dirty and self._has_edits:
            self._flush_auto_copy()
        else:
            self._preencode_timer.stop()
            self._clipboard_dirty = False
        self.hide()
        QTimer.singleShot(180, lambda: self.newSnipRequested.emit(self._selected_delay, self._selected_mode))

    def _show_settings_menu(self, anchor: QToolButton) -> None:
        self._cfg = load_config()
        menu = QMenu(self)

        def add_toggle(label: str, key: str, default: bool = False) -> None:
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(bool(self._cfg.get(key, default)))
            act.toggled.connect(lambda val, k=key: self._toggle_cfg(k, val))
            menu.addAction(act)

        add_toggle("Show Edit / Done bar after snip", "confirm_pill_after_snip", True)
        add_toggle("Auto-copy edits on switch / close", "auto_copy_edits", True)
        add_toggle("Show notification after snip", "show_toast", False)
        add_toggle("Open editor automatically after snip", "open_editor_after_snip", False)
        add_toggle("Auto-save snips to Pictures/Screenshots", "auto_save", False)
        add_toggle("Include mouse cursor in captures", "include_cursor", False)

        menu.addSeparator()
        theme_menu = menu.addMenu("App theme")
        grp = QActionGroup(theme_menu)
        cur_theme = str(self._cfg.get("theme", "auto")).lower()
        for label, val in (("Follow KDE theme (Auto)", "auto"), ("Light (Windows 11)", "light"), ("Dark (Windows 11)", "dark")):
            act = QAction(label, theme_menu)
            act.setCheckable(True)
            act.setChecked(cur_theme == val)
            act.triggered.connect(lambda _=False, v=val: self._set_theme_pref(v))
            grp.addAction(act)
            theme_menu.addAction(act)

        menu.exec(anchor.mapToGlobal(anchor.rect().bottomRight()))

    def _toggle_cfg(self, key: str, value: bool) -> None:
        self._cfg[key] = value
        save_config(self._cfg)

    def _set_theme_pref(self, val: str) -> None:
        self._cfg["theme"] = val
        save_config(self._cfg)
        self._pal = current_palette(val)
        self._canvas.set_palette_theme(self._pal)
        self._rebuild_popovers()
        self._apply_theme()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._canvas.delete_selected_shape():
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._active_tool == "crop":
            self._apply_crop()
            return
        if key == Qt.Key.Key_Escape:
            if self._active_tool == "crop":
                self._cancel_crop()
                return
            if self._ocr_drawer.isVisible():
                self._ocr_drawer.setVisible(False)
                return
        super().keyPressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and self._canvas.has_image():
            delta = event.angleDelta().y()
            self._set_manual_zoom(self._canvas._zoom * (1.12 if delta > 0 else 1.0 / 1.12))
            event.accept()
            return
        super().wheelEvent(event)
