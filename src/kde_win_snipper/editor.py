"""Faithful Windows 11 Snipping Tool editor (Image side) with Fluent Light/Dark parity."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math
from pathlib import Path
import shutil
import subprocess

from PyQt6.QtCore import QPointF, QProcess, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QColor,
    QGuiApplication,
    QIcon,
    QImage,
    QKeyEvent,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .clipboard import (
    copy_image_to_clipboard,
    default_screenshot_filename,
    ensure_image_extension,
)
from .config import load_config, runtime_dir, save_config
from .icons import make_icon
from .theme import ThemePalette, current_palette

# Exact Windows 11 Snipping Tool 5x6 swatch palette:
# Row 1: neutrals (when allow_none=True, slot 0 becomes None and slots 1..5 stay Black..DarkGrey so Rows 2..5 never shift!)
WIN11_ROW1_SOLID: list[str] = ["#000000", "#ffffff", "#d2d2d2", "#a0a0a0", "#767676", "#4a4a4a"]
WIN11_ROW1_WITH_NONE: list[str | None] = [None, "#000000", "#ffffff", "#d2d2d2", "#a0a0a0", "#767676"]
WIN11_ROWS_2_TO_5: list[str] = [
    "#b4009e", "#e81123", "#ff5722", "#ff9800", "#ffb900", "#fff100",
    "#8cbd18", "#10c610", "#008a4b", "#0099bc", "#0067c0", "#4b0082",
    "#7a00ff", "#6b2d84", "#f5cbb7", "#b88c66", "#8d5524", "#5c3317",
    "#ff9eb5", "#ffc178", "#fff59d", "#a5f2a5", "#81d4fa", "#c5b3ff",
]


@dataclass
class StrokeItem:
    kind: str  # "pen", "highlighter", "arrow", "rect", "ellipse", "line"
    stroke_color: QColor  # alpha 0 means no outline
    fill_color: QColor  # alpha 0 means no fill (used for rect/ellipse)
    width: float
    points: list[QPointF]


def _dist_point_to_segment(pt: QPointF, a: QPointF, b: QPointF) -> float:
    dx, dy = b.x() - a.x(), b.y() - a.y()
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-6:
        return math.hypot(pt.x() - a.x(), pt.y() - a.y())
    t = max(0.0, min(1.0, ((pt.x() - a.x()) * dx + (pt.y() - a.y()) * dy) / seg_len_sq))
    proj_x = a.x() + t * dx
    proj_y = a.y() + t * dy
    return math.hypot(pt.x() - proj_x, pt.y() - proj_y)


class _FluentToolButton(QToolButton):
    """Windows 11 Fluent toolbar button with crisp centered 16px rounded bottom accent pill."""

    def __init__(self, pal: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pal = pal
        self._hovered = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRaise(True)
        self.setStyleSheet("QToolButton { background: transparent; border: none; padding: 0; }")

    def set_palette_theme(self, pal: ThemePalette) -> None:
        self._pal = pal
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isEnabled():
            if self.isChecked():
                bg = QColor(255, 255, 255, 28) if self._pal.is_dark else QColor(0, 0, 0, 18)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(bg)
                p.drawRoundedRect(r, 6, 6)
                pill = QRectF((self.width() - 16) / 2.0, self.height() - 4.0, 16.0, 2.6)
                p.setBrush(QColor(self._pal.accent))
                p.drawRoundedRect(pill, 1.3, 1.3)
            elif self._hovered:
                bg = QColor(255, 255, 255, 18) if self._pal.is_dark else QColor(0, 0, 0, 12)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(bg)
                p.drawRoundedRect(r, 6, 6)
        p.end()
        super().paintEvent(event)


class _WavePreview(QWidget):
    """Live wavy sine-curve stroke preview matching Windows 11 Snipping Tool's Size preview."""

    def __init__(self, pal: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pal = pal
        self._color = QColor("#e81123")
        self._opacity = 1.0
        self._stroke_width = 4.0
        self.setFixedHeight(42)
        self.setMinimumWidth(216)

    def set_style(self, color_hex: str | None, opacity: float, width: float) -> None:
        if color_hex:
            self._color = QColor(color_hex)
            self._opacity = max(0.05, min(1.0, opacity))
        else:
            self._color = QColor(self._pal.text_muted)
            self._opacity = 0.25
        self._stroke_width = max(1.0, float(width))
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        pad_x = 16.0
        mid_y = h / 2.0
        amp = min(10.0, max(4.0, (h - self._stroke_width) * 0.28))

        path = QPainterPath()
        steps = 64
        for i in range(steps + 1):
            t = i / steps
            x = pad_x + t * (w - 2 * pad_x)
            y = mid_y - math.sin(t * math.pi * 2.0) * amp
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)

        col = QColor(self._color)
        col.setAlphaF(self._opacity)
        pen = QPen(col, min(self._stroke_width, 26.0), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


class _OpacitySlider(QWidget):
    """Unified Windows 11 checkerboard-to-color opacity bar with thumb sliding directly on it."""

    valueChanged = pyqtSignal(int)

    def __init__(self, pal: ThemePalette, value: int = 100, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pal = pal
        self._value = max(10, min(100, value))
        self._color = QColor("#e81123")
        self._dragging = False
        self.setFixedHeight(24)
        self.setMinimumWidth(216)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def value(self) -> int:
        return self._value

    def set_color(self, color_hex: str | None) -> None:
        self._color = QColor(color_hex or self._pal.accent)
        self.update()

    def _update_from_x(self, x: float) -> None:
        pad = 9.0
        span = max(1.0, self.width() - 2 * pad)
        frac = max(0.0, min(1.0, (x - pad) / span))
        val = int(round(10 + frac * 90))
        if val != self._value:
            self._value = val
            self.update()
            self.valueChanged.emit(val)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._update_from_x(event.position().x())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._update_from_x(event.position().x())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging = False

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pad = 9.0
        track_h = 10.0
        ty = (self.height() - track_h) / 2.0
        track = QRectF(pad, ty, max(1.0, self.width() - 2 * pad), track_h)

        # Clipped checkerboard + linear color gradient pill
        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(track, track_h / 2.0, track_h / 2.0)
        p.setClipPath(clip)
        tile = 5
        ca, cb = QColor(self._pal.checker_a), QColor(self._pal.checker_b)
        for y in range(int(track.top()), int(track.bottom()) + tile, tile):
            for x in range(int(track.left()), int(track.right()) + tile, tile):
                even = ((x // tile) + (y // tile)) % 2 == 0
                p.fillRect(x, y, tile, tile, ca if even else cb)
        grad = QLinearGradient(track.left(), 0, track.right(), 0)
        c0 = QColor(self._color)
        c0.setAlpha(0)
        c1 = QColor(self._color)
        c1.setAlpha(255)
        grad.setColorAt(0.0, c0)
        grad.setColorAt(1.0, c1)
        p.fillRect(track, grad)
        p.restore()

        # Subtle border on track
        p.setPen(QPen(QColor(self._pal.border), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(track, track_h / 2.0, track_h / 2.0)

        # Windows 11 circular thumb directly on track
        frac = (self._value - 10) / 90.0
        cx = track.left() + frac * track.width()
        cy = self.height() / 2.0
        p.setPen(QPen(QColor(self._pal.border_strong), 1.0))
        p.setBrush(QColor(self._pal.surface_bg))
        p.drawEllipse(QPointF(cx, cy), 8.5, 8.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._pal.accent))
        p.drawEllipse(QPointF(cx, cy), 4.8, 4.8)
        p.end()


class _ColorSwatchButton(QPushButton):
    """Crisp Windows 11 circular color swatch with clean double-ring selection & slashed None circle."""

    def __init__(self, col: str | None, pal: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._col = col
        self._pal = pal
        self._selected = False
        self._hovered = False
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        if col is None:
            self.setToolTip("No color (transparent)")

    def set_selected(self, sel: bool) -> None:
        if self._selected != sel:
            self._selected = sel
            self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0

        if self._selected:
            p.setPen(QPen(QColor(self._pal.accent), 2.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), 12.2, 12.2)

        r = 9.8 if self._selected else (11.2 if self._hovered else 10.6)
        if self._col is None:
            p.setPen(QPen(QColor(self._pal.text_muted), 1.6))
            p.setBrush(QColor(self._pal.surface_bg))
            p.drawEllipse(QPointF(cx, cy), r, r)
            d = r * 0.68
            p.drawLine(QPointF(cx - d, cy + d), QPointF(cx + d, cy - d))
        else:
            p.setPen(QPen(QColor(self._pal.border_strong), 1.0))
            p.setBrush(QColor(self._col))
            p.drawEllipse(QPointF(cx, cy), r, r)
        p.end()


class _FluentStylePopover(QFrame):
    """Faithful Windows 11 Colors (5x6 swatches) + unified Opacity bar + Size wavy-curve popover."""

    changed = pyqtSignal()

    def __init__(
        self,
        pal: ThemePalette,
        initial_color: str | None,
        initial_opacity: int = 100,
        initial_size: int | None = 4,
        min_size: int = 1,
        max_size: int = 24,
        allow_none: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self._pal = pal
        self.selected_color: str | None = initial_color
        self.selected_opacity: int = initial_opacity
        self.selected_size: int = initial_size if initial_size is not None else 4
        self._has_size = initial_size is not None

        self.setObjectName("FluentPopover")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"""
            #FluentPopover {{
                background-color: {pal.surface_bg};
                border: 1px solid {pal.border_strong};
                border-radius: 10px;
            }}
            QLabel {{ color: {pal.text}; font-size: 12px; font-weight: 500; background: transparent; }}
            QLabel#PctBadge {{
                background-color: {pal.toolbar_bg};
                border: 1px solid {pal.border};
                border-radius: 5px;
                color: {pal.text};
                padding: 1px 6px;
                font-size: 11px;
            }}
            QSlider::groove:horizontal {{
                height: 4px; background: {pal.border_strong}; border-radius: 2px;
            }}
            QSlider::sub-page:horizontal {{
                background: {pal.accent}; border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                background: {pal.accent}; border: 2px solid {pal.surface_bg};
                width: 15px; height: 15px; margin: -6px 0; border-radius: 8px;
            }}
            """
        )

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, pal.shadow_alpha))
        self.setGraphicsEffect(shadow)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 14)
        root.setSpacing(10)

        root.addWidget(QLabel("Colors", self))

        grid = QGridLayout()
        grid.setSpacing(6)
        self._swatch_btns: dict[str | None, _ColorSwatchButton] = {}

        row1 = WIN11_ROW1_WITH_NONE if allow_none else WIN11_ROW1_SOLID
        palette_items: list[str | None] = list(row1) + list(WIN11_ROWS_2_TO_5)
        for idx, col in enumerate(palette_items):
            r, c = divmod(idx, 6)
            btn = _ColorSwatchButton(col, pal, self)
            btn.clicked.connect(lambda _=False, color=col: self._pick_color(color))
            grid.addWidget(btn, r, c)
            self._swatch_btns[col] = btn
        root.addLayout(grid)

        # Unified Windows 11 Opacity bar
        op_hdr = QHBoxLayout()
        op_hdr.addWidget(QLabel("Opacity", self))
        op_hdr.addStretch(1)
        self._pct_lbl = QLabel(f"{initial_opacity}%", self)
        self._pct_lbl.setObjectName("PctBadge")
        op_hdr.addWidget(self._pct_lbl)
        root.addLayout(op_hdr)

        self._op_slider = _OpacitySlider(pal, initial_opacity, self)
        self._op_slider.valueChanged.connect(self._on_opacity)
        root.addWidget(self._op_slider)

        # Size section with live wavy curve preview
        self._wave: _WavePreview | None = None
        if self._has_size:
            sz_hdr = QHBoxLayout()
            sz_hdr.addWidget(QLabel("Size", self))
            sz_hdr.addStretch(1)
            self._sz_lbl = QLabel(f"{self.selected_size} px", self)
            self._sz_lbl.setObjectName("PctBadge")
            sz_hdr.addWidget(self._sz_lbl)
            root.addLayout(sz_hdr)

            self._wave = _WavePreview(pal, self)
            root.addWidget(self._wave)

            self._sz_slider = QSlider(Qt.Orientation.Horizontal, self)
            self._sz_slider.setRange(min_size, max_size)
            self._sz_slider.setValue(self.selected_size)
            self._sz_slider.valueChanged.connect(self._on_size)
            root.addWidget(self._sz_slider)

        self._refresh_swatches()
        self._sync_previews()

    def _pick_color(self, col: str | None) -> None:
        self.selected_color = col
        self._refresh_swatches()
        self._sync_previews()
        self.changed.emit()

    def _on_opacity(self, val: int) -> None:
        self.selected_opacity = val
        self._pct_lbl.setText(f"{val}%")
        self._sync_previews()
        self.changed.emit()

    def _on_size(self, val: int) -> None:
        self.selected_size = val
        self._sz_lbl.setText(f"{val} px")
        self._sync_previews()
        self.changed.emit()

    def _sync_previews(self) -> None:
        self._op_slider.set_color(self.selected_color)
        if self._wave is not None:
            self._wave.set_style(self.selected_color, self.selected_opacity / 100.0, float(self.selected_size))

    def _refresh_swatches(self) -> None:
        for col, btn in self._swatch_btns.items():
            btn.set_selected(col == self.selected_color)


class _EraserPopover(QFrame):
    """Tiny Windows 11 Eraser popover offering 'Erase all ink'."""

    eraseAllRequested = pyqtSignal()

    def __init__(self, pal: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("EraserPop")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"""
            #EraserPop {{
                background-color: {pal.surface_bg};
                border: 1px solid {pal.border_strong};
                border-radius: 8px;
            }}
            QPushButton {{
                background: transparent; color: {pal.text};
                border: none; border-radius: 6px; padding: 7px 14px; font-size: 13px;
            }}
            QPushButton:hover {{ background-color: {pal.hover_bg}; }}
            """
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        btn = QPushButton("Erase all ink", self)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda: (self.close(), self.eraseAllRequested.emit()))
        lay.addWidget(btn)


class MarkupCanvas(QWidget):
    """High-DPI image + vector annotation canvas with re-selectable shapes, accurate eraser & crop."""

    historyChanged = pyqtSignal()
    contentMutated = pyqtSignal()
    zoomChanged = pyqtSignal(float)

    def __init__(self, pal: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pal = pal
        self._base_image: QImage | None = None
        self._strokes: list[StrokeItem] = []
        self._undo_stack: list[tuple[QImage, list[StrokeItem]]] = []
        self._redo_stack: list[tuple[QImage, list[StrokeItem]]] = []

        self._tool = "pen"
        self._pen_color = QColor("#e81123")
        self._pen_size = 4.0
        self._hl_color = QColor("#fff100")
        self._hl_color.setAlpha(98)
        self._hl_size = 22.0

        self._shape_kind = "rect"
        self._shape_outline = QColor("#10c610")
        self._shape_fill = QColor(0, 0, 0, 0)
        self._shape_size = 5.0

        self._zoom = 1.0
        self._active_stroke: StrokeItem | None = None
        self._selected_shape_idx: int | None = None
        self._style_undo_pushed_for_idx: int | None = None
        self._shape_drag_mode: str | None = None
        self._shape_drag_start = QPointF()
        self._shape_orig_pts: list[QPointF] = []

        self._crop_rect: QRectF | None = None
        self._crop_drag_mode: str | None = None
        self._crop_drag_start = QPointF()
        self._crop_orig = QRectF()

        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setStyleSheet("background: transparent;")

    def set_palette_theme(self, pal: ThemePalette) -> None:
        self._pal = pal
        self.update()

    def has_image(self) -> bool:
        return self._base_image is not None and not self._base_image.isNull()

    def image_size(self) -> QSize:
        return self._base_image.size() if self._base_image is not None else QSize(0, 0)

    def set_image(self, img: QImage) -> None:
        self._base_image = img.convertToFormat(QImage.Format.Format_ARGB32)
        self._strokes = []
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._active_stroke = None
        self._selected_shape_idx = None
        self._style_undo_pushed_for_idx = None
        self._crop_rect = None
        self._update_canvas_size()
        self.historyChanged.emit()
        self.update()

    def set_zoom(self, factor: float) -> None:
        self._zoom = max(0.15, min(4.0, factor))
        self._update_canvas_size()
        self.zoomChanged.emit(self._zoom)
        self.update()

    def fit_to_viewport(self, vp_size: QSize) -> None:
        if not self.has_image():
            return
        iw, ih = self._base_image.width(), self._base_image.height()
        pad = 40
        avail_w = max(120, vp_size.width() - pad)
        avail_h = max(120, vp_size.height() - pad)
        self.set_zoom(min(1.0, avail_w / iw, avail_h / ih))

    def _update_canvas_size(self) -> None:
        if not self.has_image():
            self.setFixedSize(640, 420)
            return
        w = max(1, int(round(self._base_image.width() * self._zoom)))
        h = max(1, int(round(self._base_image.height() * self._zoom)))
        self.setFixedSize(w, h)

    def set_tool(self, tool: str) -> None:
        self._tool = tool
        if tool != "shapes":
            self._selected_shape_idx = None
            self._style_undo_pushed_for_idx = None
        if tool == "crop" and self.has_image():
            self._crop_rect = QRectF(0, 0, self._base_image.width(), self._base_image.height())
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self._crop_rect = None
            if tool in ("pen", "highlighter", "shapes"):
                self.setCursor(Qt.CursorShape.CrossCursor)
            elif tool == "eraser":
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def set_pen_style(self, color_hex: str | None, opacity_pct: int, size: int) -> None:
        c = QColor(color_hex or "#e81123")
        c.setAlphaF(max(0.1, opacity_pct / 100.0))
        self._pen_color = c
        self._pen_size = float(size)

    def set_highlighter_style(self, color_hex: str | None, opacity_pct: int, size: int) -> None:
        c = QColor(color_hex or "#fff100")
        c.setAlphaF(max(0.1, opacity_pct / 100.0))
        self._hl_color = c
        self._hl_size = float(size)

    def set_shape_style(
        self,
        kind: str,
        outline_hex: str | None,
        outline_opacity: int,
        outline_size: int,
        fill_hex: str | None,
        fill_opacity: int,
    ) -> None:
        self._shape_kind = kind
        if outline_hex:
            oc = QColor(outline_hex)
            oc.setAlphaF(max(0.05, outline_opacity / 100.0))
        else:
            oc = QColor(0, 0, 0, 0)
        if fill_hex:
            fc = QColor(fill_hex)
            fc.setAlphaF(max(0.05, fill_opacity / 100.0))
        else:
            fc = QColor(0, 0, 0, 0)
        self._shape_outline = oc
        self._shape_fill = fc
        self._shape_size = float(outline_size)

        if self._selected_shape_idx is not None and 0 <= self._selected_shape_idx < len(self._strokes):
            s = self._strokes[self._selected_shape_idx]
            changed = (s.stroke_color != oc) or (s.fill_color != fc) or (abs(s.width - float(outline_size)) > 0.01)
            if changed:
                if self._style_undo_pushed_for_idx != self._selected_shape_idx:
                    self._push_undo()
                    self._style_undo_pushed_for_idx = self._selected_shape_idx
                s.stroke_color = QColor(oc)
                s.fill_color = QColor(fc)
                s.width = float(outline_size)
                self.update()
                self.contentMutated.emit()

    def delete_selected_shape(self) -> bool:
        if self._selected_shape_idx is not None and 0 <= self._selected_shape_idx < len(self._strokes):
            self._push_undo()
            self._strokes.pop(self._selected_shape_idx)
            self._selected_shape_idx = None
            self._style_undo_pushed_for_idx = None
            self.update()
            self.contentMutated.emit()
            return True
        return False

    def erase_all_ink(self) -> None:
        if not self._strokes:
            return
        self._push_undo()
        self._strokes.clear()
        self._selected_shape_idx = None
        self._style_undo_pushed_for_idx = None
        self.update()
        self.contentMutated.emit()

    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    def _clone_strokes(self) -> list[StrokeItem]:
        return [
            StrokeItem(s.kind, QColor(s.stroke_color), QColor(s.fill_color), s.width, [QPointF(pt) for pt in s.points])
            for s in self._strokes
        ]

    def _push_undo(self) -> None:
        if self._base_image is None:
            return
        self._undo_stack.append((self._base_image.copy(), self._clone_strokes()))
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self.historyChanged.emit()

    def undo(self) -> None:
        if not self._undo_stack or self._base_image is None:
            return
        self._redo_stack.append((self._base_image.copy(), self._clone_strokes()))
        self._base_image, self._strokes = self._undo_stack.pop()
        self._selected_shape_idx = None
        self._style_undo_pushed_for_idx = None
        self._crop_rect = None
        self._update_canvas_size()
        self.historyChanged.emit()
        self.contentMutated.emit()
        self.update()

    def redo(self) -> None:
        if not self._redo_stack or self._base_image is None:
            return
        self._undo_stack.append((self._base_image.copy(), self._clone_strokes()))
        self._base_image, self._strokes = self._redo_stack.pop()
        self._selected_shape_idx = None
        self._style_undo_pushed_for_idx = None
        self._crop_rect = None
        self._update_canvas_size()
        self.historyChanged.emit()
        self.contentMutated.emit()
        self.update()

    def apply_crop(self) -> bool:
        if not self.has_image() or self._crop_rect is None:
            return False
        r = self._crop_rect.toAlignedRect().intersected(self._base_image.rect())
        if r.width() < 4 or r.height() < 4:
            return False
        self._push_undo()
        flattened = self.render_flattened()
        self._base_image = flattened.copy(r)
        self._strokes = []
        self._selected_shape_idx = None
        self._style_undo_pushed_for_idx = None
        self._crop_rect = None
        self._update_canvas_size()
        self.historyChanged.emit()
        self.contentMutated.emit()
        self.update()
        return True

    def cancel_crop(self) -> None:
        self._crop_rect = None
        self.update()

    def render_flattened(self) -> QImage:
        if self._base_image is None:
            return QImage()
        out = self._base_image.copy()
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for s in self._strokes:
            self._draw_stroke(p, s)
        p.end()
        return out

    def _to_img_pt(self, widget_pt: QPointF) -> QPointF:
        return QPointF(widget_pt.x() / self._zoom, widget_pt.y() / self._zoom)

    def _draw_stroke(self, p: QPainter, s: StrokeItem) -> None:
        if not s.points:
            return
        if s.kind == "highlighter":
            pen = QPen(s.stroke_color, s.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            self._draw_polyline(p, s.points)
        elif s.kind == "pen":
            pen = QPen(s.stroke_color, s.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            self._draw_polyline(p, s.points)
        elif len(s.points) >= 2:
            a, b = s.points[0], s.points[-1]
            has_outline = s.stroke_color.alpha() > 0
            has_fill = s.fill_color.alpha() > 0
            pen = QPen(s.stroke_color, s.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin) if has_outline else Qt.PenStyle.NoPen
            p.setPen(pen)
            p.setBrush(s.fill_color if (has_fill and s.kind in ("rect", "ellipse")) else Qt.BrushStyle.NoBrush)
            if s.kind == "line":
                if not has_outline:
                    p.setPen(QPen(s.fill_color, s.width))
                p.drawLine(a, b)
            elif s.kind == "rect":
                p.drawRoundedRect(QRectF(a, b).normalized(), 4, 4)
            elif s.kind == "ellipse":
                p.drawEllipse(QRectF(a, b).normalized())
            elif s.kind == "arrow":
                if not has_outline:
                    p.setPen(QPen(s.fill_color, s.width))
                p.drawLine(a, b)
                angle = math.atan2(b.y() - a.y(), b.x() - a.x())
                head_len = max(14.0, s.width * 3.8)
                p1 = QPointF(b.x() - head_len * math.cos(angle - math.pi / 6.5), b.y() - head_len * math.sin(angle - math.pi / 6.5))
                p2 = QPointF(b.x() - head_len * math.cos(angle + math.pi / 6.5), b.y() - head_len * math.sin(angle + math.pi / 6.5))
                p.drawLine(b, p1)
                p.drawLine(b, p2)

    @staticmethod
    def _draw_polyline(p: QPainter, pts: list[QPointF]) -> None:
        if len(pts) == 1:
            p.drawPoint(pts[0])
            return
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        p.drawPath(path)

    def _hit_stroke_geometry(self, s: StrokeItem, pt: QPointF, base_tol: float) -> bool:
        hit_r = base_tol + s.width * 0.55
        if s.kind in ("pen", "highlighter"):
            if len(s.points) == 1:
                return math.hypot(pt.x() - s.points[0].x(), pt.y() - s.points[0].y()) <= hit_r
            for i in range(len(s.points) - 1):
                if _dist_point_to_segment(pt, s.points[i], s.points[i + 1]) <= hit_r:
                    return True
            return False
        if len(s.points) < 2:
            return False
        a, b = s.points[0], s.points[-1]
        if s.kind in ("line", "arrow"):
            return _dist_point_to_segment(pt, a, b) <= hit_r
        r = QRectF(a, b).normalized()
        if s.kind == "rect":
            if s.fill_color.alpha() > 0 and r.contains(pt):
                return True
            edges = (
                (r.topLeft(), r.topRight()),
                (r.topRight(), r.bottomRight()),
                (r.bottomRight(), r.bottomLeft()),
                (r.bottomLeft(), r.topLeft()),
            )
            return any(_dist_point_to_segment(pt, e0, e1) <= hit_r for e0, e1 in edges)
        if s.kind == "ellipse":
            rx = max(1.0, r.width() / 2.0)
            ry = max(1.0, r.height() / 2.0)
            cx, cy = r.center().x(), r.center().y()
            nx = (pt.x() - cx) / rx
            ny = (pt.y() - cy) / ry
            d = math.hypot(nx, ny)
            if s.fill_color.alpha() > 0 and d <= 1.0:
                return True
            # Approximate pixel distance from ellipse perimeter
            radial_px = abs(d - 1.0) * min(rx, ry)
            return radial_px <= hit_r
        return False

    def _erase_at(self, pt: QPointF) -> bool:
        base_tol = max(8.0, 10.0 / self._zoom)
        for i in range(len(self._strokes) - 1, -1, -1):
            if self._hit_stroke_geometry(self._strokes[i], pt, base_tol):
                self._push_undo()
                self._strokes.pop(i)
                if self._selected_shape_idx == i:
                    self._selected_shape_idx = None
                    self._style_undo_pushed_for_idx = None
                elif self._selected_shape_idx is not None and i < self._selected_shape_idx:
                    self._selected_shape_idx -= 1
                self.update()
                self.contentMutated.emit()
                return True
        return False

    def _shape_handle_hit(self, idx: int, pt: QPointF) -> str | None:
        s = self._strokes[idx]
        if len(s.points) < 2:
            return None
        tol = 13.0 / self._zoom
        if s.kind in ("line", "arrow"):
            if math.hypot(pt.x() - s.points[0].x(), pt.y() - s.points[0].y()) <= tol * 1.4:
                return "p0"
            if math.hypot(pt.x() - s.points[-1].x(), pt.y() - s.points[-1].y()) <= tol * 1.4:
                return "p1"
            return "move" if _dist_point_to_segment(pt, s.points[0], s.points[-1]) <= tol + s.width * 0.5 else None
        r = QRectF(s.points[0], s.points[-1]).normalized()
        for name, c in (("tl", r.topLeft()), ("tr", r.topRight()), ("bl", r.bottomLeft()), ("br", r.bottomRight())):
            if abs(pt.x() - c.x()) <= tol and abs(pt.y() - c.y()) <= tol:
                return name
        if self._hit_stroke_geometry(s, pt, tol) or r.contains(pt):
            return "move"
        return None

    def _find_shape_at(self, pt: QPointF) -> tuple[int, str] | None:
        # Check currently selected shape handles first
        if self._selected_shape_idx is not None and 0 <= self._selected_shape_idx < len(self._strokes):
            hit = self._shape_handle_hit(self._selected_shape_idx, pt)
            if hit is not None:
                return self._selected_shape_idx, hit
        # Otherwise check all shapes top-to-bottom so user can re-select any earlier shape
        base_tol = max(10.0, 12.0 / self._zoom)
        for i in range(len(self._strokes) - 1, -1, -1):
            s = self._strokes[i]
            if s.kind not in ("rect", "ellipse", "line", "arrow"):
                continue
            if self._hit_stroke_geometry(s, pt, base_tol):
                return i, "move"
        return None

    def _crop_hit_test(self, pt: QPointF) -> str | None:
        if self._crop_rect is None:
            return None
        r = self._crop_rect
        tol = 14.0 / self._zoom
        for name, c in (("tl", r.topLeft()), ("tr", r.topRight()), ("bl", r.bottomLeft()), ("br", r.bottomRight())):
            if abs(pt.x() - c.x()) <= tol and abs(pt.y() - c.y()) <= tol:
                return name
        return "move" if r.contains(pt) else "new"

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self.has_image() or event.button() != Qt.MouseButton.LeftButton:
            return
        pt = self._to_img_pt(event.position())
        if self._tool == "pen":
            self._push_undo()
            self._active_stroke = StrokeItem("pen", QColor(self._pen_color), QColor(0, 0, 0, 0), self._pen_size, [pt])
            self._strokes.append(self._active_stroke)
        elif self._tool == "highlighter":
            self._push_undo()
            self._active_stroke = StrokeItem("highlighter", QColor(self._hl_color), QColor(0, 0, 0, 0), self._hl_size, [pt])
            self._strokes.append(self._active_stroke)
        elif self._tool == "shapes":
            found = self._find_shape_at(pt)
            if found is not None:
                idx, hit = found
                self._selected_shape_idx = idx
                self._style_undo_pushed_for_idx = None
                self._push_undo()
                self._shape_drag_mode = hit
                self._shape_drag_start = pt
                self._shape_orig_pts = [QPointF(p) for p in self._strokes[idx].points]
                self.update()
                return
            self._push_undo()
            self._active_stroke = StrokeItem(
                self._shape_kind,
                QColor(self._shape_outline),
                QColor(self._shape_fill),
                self._shape_size,
                [pt, pt],
            )
            self._strokes.append(self._active_stroke)
            self._selected_shape_idx = len(self._strokes) - 1
            self._style_undo_pushed_for_idx = None
        elif self._tool == "eraser":
            self._erase_at(pt)
        elif self._tool == "crop":
            self._crop_drag_mode = self._crop_hit_test(pt)
            self._crop_drag_start = pt
            self._crop_orig = QRectF(self._crop_rect) if self._crop_rect else QRectF(pt, pt)
            if self._crop_drag_mode == "new":
                self._crop_rect = QRectF(pt, pt)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self.has_image():
            return
        pt = self._to_img_pt(event.position())
        if self._active_stroke is not None:
            if self._active_stroke.kind in ("pen", "highlighter"):
                if (pt - self._active_stroke.points[-1]).manhattanLength() >= 1.5:
                    self._active_stroke.points.append(pt)
            else:
                self._active_stroke.points[-1] = pt
            self.update()
        elif self._shape_drag_mode is not None and self._selected_shape_idx is not None:
            s = self._strokes[self._selected_shape_idx]
            m = self._shape_drag_mode
            if m == "p0":
                s.points[0] = pt
            elif m == "p1":
                s.points[-1] = pt
            elif m == "move":
                delta = pt - self._shape_drag_start
                s.points = [p + delta for p in self._shape_orig_pts]
            else:
                r = QRectF(self._shape_orig_pts[0], self._shape_orig_pts[-1]).normalized()
                if m == "tl":
                    r.setTopLeft(pt)
                elif m == "tr":
                    r.setTopRight(pt)
                elif m == "bl":
                    r.setBottomLeft(pt)
                elif m == "br":
                    r.setBottomRight(pt)
                rn = r.normalized()
                s.points = [rn.topLeft(), rn.bottomRight()]
            self.update()
        elif self._tool == "eraser" and (event.buttons() & Qt.MouseButton.LeftButton):
            self._erase_at(pt)
        elif self._tool == "crop" and self._crop_drag_mode and self._crop_rect is not None:
            bounds = QRectF(0, 0, self._base_image.width(), self._base_image.height())
            cx = max(0.0, min(bounds.width(), pt.x()))
            cy = max(0.0, min(bounds.height(), pt.y()))
            r = QRectF(self._crop_orig)
            m = self._crop_drag_mode
            if m == "tl":
                r.setTopLeft(QPointF(min(cx, r.right() - 12), min(cy, r.bottom() - 12)))
            elif m == "tr":
                r.setTopRight(QPointF(max(cx, r.left() + 12), min(cy, r.bottom() - 12)))
            elif m == "bl":
                r.setBottomLeft(QPointF(min(cx, r.right() - 12), max(cy, r.top() + 12)))
            elif m == "br":
                r.setBottomRight(QPointF(max(cx, r.left() + 12), max(cy, r.top() + 12)))
            elif m == "move":
                r.translate(pt.x() - self._crop_drag_start.x(), pt.y() - self._crop_drag_start.y())
                if r.left() < 0:
                    r.moveLeft(0)
                if r.top() < 0:
                    r.moveTop(0)
                if r.right() > bounds.width():
                    r.moveRight(bounds.width())
                if r.bottom() > bounds.height():
                    r.moveBottom(bounds.height())
            elif m == "new":
                r = QRectF(self._crop_drag_start, QPointF(cx, cy)).normalized()
            self._crop_rect = r.intersected(bounds)
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        mutated = False
        if self._active_stroke is not None:
            s = self._active_stroke
            self._active_stroke = None
            # Discard accidental 0x0 phantom shapes from single empty-canvas clicks (deselect cleanly instead!)
            if s.kind in ("rect", "ellipse", "line", "arrow") and len(s.points) >= 2:
                dist = math.hypot(s.points[-1].x() - s.points[0].x(), s.points[-1].y() - s.points[0].y())
                if dist < 3.0:
                    if self._strokes and self._strokes[-1] is s:
                        self._strokes.pop()
                    if self._undo_stack:
                        self._undo_stack.pop()
                    self._selected_shape_idx = None
                    self._style_undo_pushed_for_idx = None
                    self.historyChanged.emit()
                    self.update()
                    return
            mutated = True
        elif self._shape_drag_mode is not None:
            self._shape_drag_mode = None
            # If user only clicked to select without moving, drop the no-op undo snapshot
            if self._selected_shape_idx is not None and self._selected_shape_idx < len(self._strokes):
                cur_pts = self._strokes[self._selected_shape_idx].points
                if len(cur_pts) == len(self._shape_orig_pts) and all(
                    math.hypot(a.x() - b.x(), a.y() - b.y()) < 0.5 for a, b in zip(cur_pts, self._shape_orig_pts)
                ):
                    if self._undo_stack:
                        self._undo_stack.pop()
                    self.historyChanged.emit()
                else:
                    mutated = True
        self._crop_drag_mode = None
        if mutated:
            self.contentMutated.emit()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if not self.has_image():
            p.end()
            return

        tile = 12
        ca, cb = QColor(self._pal.checker_a), QColor(self._pal.checker_b)
        for y in range(0, self.height(), tile):
            for x in range(0, self.width(), tile):
                p.fillRect(x, y, tile, tile, ca if ((x // tile) + (y // tile)) % 2 == 0 else cb)

        p.save()
        p.scale(self._zoom, self._zoom)
        p.drawImage(0, 0, self._base_image)
        for s in self._strokes:
            self._draw_stroke(p, s)

        if (
            self._tool == "shapes"
            and self._selected_shape_idx is not None
            and 0 <= self._selected_shape_idx < len(self._strokes)
        ):
            s = self._strokes[self._selected_shape_idx]
            if len(s.points) >= 2:
                inv_z = 1.0 / self._zoom
                p.setBrush(QColor("#ffffff"))
                if s.kind in ("line", "arrow"):
                    p.setPen(QPen(QColor(self._pal.accent), 1.6 * inv_z))
                    for pt in (s.points[0], s.points[-1]):
                        p.drawEllipse(pt, 5.5 * inv_z, 5.5 * inv_z)
                else:
                    r = QRectF(s.points[0], s.points[-1]).normalized()
                    p.setPen(QPen(QColor(self._pal.text_muted), 1.2 * inv_z, Qt.PenStyle.DashLine))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRect(r)
                    p.setBrush(QColor("#ffffff"))
                    p.setPen(QPen(QColor(self._pal.accent), 1.6 * inv_z))
                    for c in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
                        p.drawEllipse(c, 5.5 * inv_z, 5.5 * inv_z)

        if self._tool == "crop" and self._crop_rect is not None:
            full = QPainterPath()
            full.addRect(QRectF(0, 0, self._base_image.width(), self._base_image.height()))
            cut = QPainterPath()
            cut.addRect(self._crop_rect)
            p.fillPath(full.subtracted(cut), QColor(0, 0, 0, 140))
            inv_z = 1.0 / self._zoom
            p.setPen(QPen(QColor(self._pal.accent), 2.0 * inv_z))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self._crop_rect)
            p.setBrush(QColor("#ffffff"))
            p.setPen(QPen(QColor(self._pal.accent), 1.6 * inv_z))
            hs = 6.0 * inv_z
            for c in (
                self._crop_rect.topLeft(),
                self._crop_rect.topRight(),
                self._crop_rect.bottomLeft(),
                self._crop_rect.bottomRight(),
            ):
                p.drawEllipse(c, hs, hs)
        p.restore()
        p.end()


class SnipEditorWindow(QMainWindow):
    """Faithful Windows 11 Snipping Tool editor (Image side) with Fluent Light/Dark parity."""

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

        self.setWindowTitle("Snipping Tool")
        self.resize(1020, 680)
        self.setMinimumSize(820, 460)

        self._paint_net_bin = Path.home() / ".local" / "bin" / "paint-dot-net"
        self._has_paint_net = self._paint_net_bin.exists()
        self._has_tesseract = bool(shutil.which("tesseract"))

        # Debounce clipboard auto-copy on rapid style slider drags (220 ms)
        self._autocopy_timer = QTimer(self)
        self._autocopy_timer.setSingleShot(True)
        self._autocopy_timer.setInterval(220)
        self._autocopy_timer.timeout.connect(self._flush_auto_copy)

        self._build_ui()
        self._apply_theme()

        QShortcut(QKeySequence.StandardKey.Copy, self, self._copy_current)
        QShortcut(QKeySequence.StandardKey.Save, self, self._save_as)
        QShortcut(QKeySequence.StandardKey.Undo, self, self._undo)
        QShortcut(QKeySequence.StandardKey.Redo, self, self._redo)
        QShortcut(QKeySequence("Ctrl+N"), self, self._trigger_new)
        QShortcut(QKeySequence("Ctrl+0"), self, self._fit_zoom)
        QShortcut(QKeySequence("Ctrl+1"), self, lambda: self._canvas.set_zoom(1.0))
        QShortcut(QKeySequence("Ctrl+="), self, lambda: self._canvas.set_zoom(self._canvas._zoom * 1.15))
        QShortcut(QKeySequence("Ctrl++"), self, lambda: self._canvas.set_zoom(self._canvas._zoom * 1.15))
        QShortcut(QKeySequence("Ctrl+-"), self, lambda: self._canvas.set_zoom(self._canvas._zoom / 1.15))

    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)
        main_v = QVBoxLayout(central)
        main_v.setContentsMargins(0, 0, 0, 0)
        main_v.setSpacing(0)

        # ---- Single unified Windows 11 top command bar (compact — fits cleanly at 680 px!) ----
        self._top_bar = QFrame(central)
        self._top_bar.setObjectName("TopBar")
        self._top_bar.setFixedHeight(50)
        tb = QHBoxLayout(self._top_bar)
        tb.setContentsMargins(10, 6, 10, 6)
        tb.setSpacing(4)

        # Left: + New, compact icon Mode button, compact icon Delay button (exact Win11 screenshot!)
        self._new_btn = QPushButton(" New", self._top_bar)
        self._new_btn.setObjectName("NewBtn")
        self._new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_btn.setToolTip("Start a new snip (Ctrl+N)")
        self._new_btn.clicked.connect(self._trigger_new)
        tb.addWidget(self._new_btn)

        self._mode_btn = QToolButton(self._top_bar)
        self._mode_btn.setObjectName("CompactDropBtn")
        self._mode_btn.setFixedHeight(32)
        self._mode_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._mode_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mode_btn.setToolTip("Snipping mode for + New")
        tb.addWidget(self._mode_btn)

        self._delay_btn = QToolButton(self._top_bar)
        self._delay_btn.setObjectName("CompactDropBtn")
        self._delay_btn.setFixedHeight(32)
        self._delay_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._delay_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._delay_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delay_btn.setToolTip("Capture delay for + New")
        tb.addWidget(self._delay_btn)

        tb.addStretch(1)

        # Center: Faithful Windows 11 markup tool strip with centered 16px Fluent blue accent pills
        self._tool_btns: dict[str, _FluentToolButton] = {}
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
            btn = _FluentToolButton(self._pal, self._top_bar)
            btn.setFixedSize(36, 34)
            btn.setCheckable(True)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, k=key: self._on_tool_clicked(k))
            tb.addWidget(btn)
            self._tool_btns[key] = btn

        self._div1 = QFrame(self._top_bar)
        self._div1.setFixedSize(1, 20)
        tb.addSpacing(3)
        tb.addWidget(self._div1)
        tb.addSpacing(3)

        self._undo_btn = _FluentToolButton(self._pal, self._top_bar)
        self._undo_btn.setFixedSize(34, 34)
        self._undo_btn.setToolTip("Undo (Ctrl+Z)")
        self._undo_btn.clicked.connect(self._undo)
        tb.addWidget(self._undo_btn)

        self._redo_btn = _FluentToolButton(self._pal, self._top_bar)
        self._redo_btn.setFixedSize(34, 34)
        self._redo_btn.setToolTip("Redo (Ctrl+Y)")
        self._redo_btn.clicked.connect(self._redo)
        tb.addWidget(self._redo_btn)

        tb.addStretch(1)

        # Right: Edit in Paint.NET (with split menu for default viewer), Save, Copy, More (...)
        self._paint_btn = QToolButton(self._top_bar)
        self._paint_btn.setObjectName("PaintBtn")
        self._paint_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._paint_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._paint_btn.setFixedHeight(32)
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

        self._save_btn = _FluentToolButton(self._pal, self._top_bar)
        self._save_btn.setFixedSize(34, 34)
        self._save_btn.setToolTip("Save As (Ctrl+S)")
        self._save_btn.clicked.connect(self._save_as)
        tb.addWidget(self._save_btn)

        self._copy_btn = _FluentToolButton(self._pal, self._top_bar)
        self._copy_btn.setFixedSize(34, 34)
        self._copy_btn.setToolTip("Copy (Ctrl+C)")
        self._copy_btn.clicked.connect(self._copy_current)
        tb.addWidget(self._copy_btn)

        self._more_btn = _FluentToolButton(self._pal, self._top_bar)
        self._more_btn.setFixedSize(34, 34)
        self._more_btn.setToolTip("See more / Settings")
        self._more_btn.clicked.connect(lambda: self._show_settings_menu(self._more_btn))
        tb.addWidget(self._more_btn)

        main_v.addWidget(self._top_bar)

        # ---- Floating Windows 11 Shapes Sub-Bar (with soft Fluent elevation shadow) ----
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
        sp_lay.setSpacing(3)

        self._shape_btns: dict[str, _FluentToolButton] = {}
        for key, tip in (
            ("rect", "Rectangle"),
            ("ellipse", "Circle / Ellipse"),
            ("line", "Line"),
            ("arrow", "Arrow"),
        ):
            sb = _FluentToolButton(self._pal, self._shapes_pill)
            sb.setFixedSize(34, 30)
            sb.setCheckable(True)
            sb.setToolTip(tip)
            sb.clicked.connect(lambda _=False, k=key: self._select_shape(k))
            sp_lay.addWidget(sb)
            self._shape_btns[key] = sb

        self._sdiv = QFrame(self._shapes_pill)
        self._sdiv.setFixedSize(1, 20)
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
        self._crop_bar.setFixedHeight(42)
        self._crop_bar.setVisible(False)
        cb = QHBoxLayout(self._crop_bar)
        cb.setContentsMargins(14, 4, 14, 4)
        cb.addStretch(1)
        cb.addWidget(QLabel("Drag corners to crop  (Enter to apply, Esc to cancel)", self._crop_bar))
        cb.addSpacing(12)
        self._apply_crop_btn = QPushButton("Apply crop", self._crop_bar)
        self._apply_crop_btn.setObjectName("AccentBtn")
        self._apply_crop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_crop_btn.clicked.connect(self._apply_crop)
        self._cancel_crop_btn = QPushButton("Cancel", self._crop_bar)
        self._cancel_crop_btn.setObjectName("NewBtn")
        self._cancel_crop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_crop_btn.clicked.connect(self._cancel_crop)
        cb.addWidget(self._apply_crop_btn)
        cb.addWidget(self._cancel_crop_btn)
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
        self._mode_btn.setIcon(make_icon(self._selected_mode, self._pal.text, 17))
        self._mode_btn.setIconSize(QSize(17, 17))
        self._mode_btn.setText(" ▾")
        self._delay_btn.setIcon(make_icon("timer", self._pal.text, 17))
        self._delay_btn.setIconSize(QSize(17, 17))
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

        self._pen_pop = _FluentStylePopover(self._pal, p_col, p_op, p_sz, 1, 24, allow_none=False, parent=self)
        self._hl_pop = _FluentStylePopover(self._pal, h_col, h_op, h_sz, 8, 48, allow_none=False, parent=self)
        self._outline_pop = _FluentStylePopover(self._pal, o_col, o_op, o_sz, 1, 22, allow_none=True, parent=self)
        self._fill_pop = _FluentStylePopover(self._pal, f_col, f_op, None, 1, 20, allow_none=True, parent=self)
        self._eraser_pop = _EraserPopover(self._pal, parent=self)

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
                border-radius: 9px;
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
                border-radius: 6px;
                padding: 4px 11px;
                font-size: 13px;
                font-weight: 500;
            }}
            QPushButton#NewBtn:hover {{ background-color: {pal.hover_bg}; }}
            QToolButton#CompactDropBtn {{
                background-color: transparent;
                color: {pal.text_muted};
                border: 1px solid transparent;
                border-radius: 6px;
                padding: 2px 6px;
                font-size: 11px;
            }}
            QToolButton#CompactDropBtn:hover {{ background-color: {pal.hover_bg}; color: {pal.text}; }}
            QToolButton#CompactDropBtn::menu-indicator {{ image: none; width: 0px; }}
            QToolButton#PaintBtn {{
                background-color: {pal.surface_bg};
                color: {pal.text};
                border: 1px solid {pal.border};
                border-radius: 6px;
                padding: 4px 18px 4px 10px;
                font-size: 12px;
                font-weight: 500;
            }}
            QToolButton#PaintBtn:hover {{ background-color: {pal.hover_bg}; }}
            QToolButton#PaintBtn::menu-button {{
                border-left: 1px solid {pal.border};
                width: 16px;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
            }}
            QPushButton#SubPillBtn {{
                background: transparent;
                color: {pal.text};
                border: 1px solid transparent;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 12px;
                font-weight: 500;
            }}
            QPushButton#SubPillBtn:hover {{ background-color: {pal.hover_bg}; }}
            QPushButton#AccentBtn {{
                background-color: {pal.accent};
                color: {pal.accent_text};
                border: none;
                border-radius: 6px;
                padding: 5px 14px;
                font-size: 12px;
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

        self._new_btn.setIcon(make_icon("new", pal.accent, 16))
        self._new_btn.setIconSize(QSize(16, 16))
        self._paint_btn.setIcon(make_icon("paint", pal.text, 17))
        self._paint_btn.setIconSize(QSize(17, 17))
        self._undo_btn.setIcon(make_icon("undo", pal.text, 19))
        self._undo_btn.setIconSize(QSize(19, 19))
        self._redo_btn.setIcon(make_icon("redo", pal.text, 19))
        self._redo_btn.setIconSize(QSize(19, 19))
        self._save_btn.setIcon(make_icon("save", pal.text, 19))
        self._save_btn.setIconSize(QSize(19, 19))
        self._copy_btn.setIcon(make_icon("copy", pal.text, 19))
        self._copy_btn.setIconSize(QSize(19, 19))
        self._more_btn.setIcon(make_icon("more", pal.text, 19))
        self._more_btn.setIconSize(QSize(19, 19))

        for k, icon_name in (("rect", "rect_shape"), ("ellipse", "ellipse_shape"), ("line", "line_shape"), ("arrow", "arrow")):
            self._shape_btns[k].setIcon(make_icon(icon_name, pal.text, 18))
            self._shape_btns[k].setIconSize(QSize(18, 18))

        self._refresh_mode_delay_buttons()
        self._refresh_tool_icons()

    def _refresh_tool_icons(self) -> None:
        pal = self._pal
        self._tool_btns["pen"].setIcon(make_icon("pen", pal.text, 20, accent_dot=self._pen_pop.selected_color))
        self._tool_btns["pen"].setIconSize(QSize(20, 20))
        self._tool_btns["highlighter"].setIcon(make_icon("highlighter", pal.text, 20, accent_dot=self._hl_pop.selected_color))
        self._tool_btns["highlighter"].setIconSize(QSize(20, 20))
        self._tool_btns["eraser"].setIcon(make_icon("eraser", pal.text, 20))
        self._tool_btns["eraser"].setIconSize(QSize(20, 20))
        self._tool_btns["shapes"].setIcon(make_icon("shapes", pal.text, 20))
        self._tool_btns["shapes"].setIconSize(QSize(20, 20))
        self._tool_btns["crop"].setIcon(make_icon("crop", pal.text, 20))
        self._tool_btns["crop"].setIconSize(QSize(20, 20))
        if "ocr" in self._tool_btns:
            self._tool_btns["ocr"].setIcon(make_icon("ocr", pal.text, 20))
            self._tool_btns["ocr"].setIconSize(QSize(20, 20))

        if self._fill_pop.selected_color:
            self._fill_btn.setIcon(self._make_dot_icon(self._fill_pop.selected_color, filled=True))
        else:
            self._fill_btn.setIcon(make_icon("none_circle", pal.text_muted, 16))
        self._fill_btn.setIconSize(QSize(16, 16))

        if self._outline_pop.selected_color:
            self._outline_btn.setIcon(self._make_dot_icon(self._outline_pop.selected_color, filled=False))
        else:
            self._outline_btn.setIcon(make_icon("none_circle", pal.text_muted, 16))
        self._outline_btn.setIconSize(QSize(16, 16))

    def _make_dot_icon(self, color_hex: str, filled: bool) -> QIcon:
        px = QPixmap(32, 32)
        px.setDevicePixelRatio(2.0)
        px.fill(Qt.GlobalColor.transparent)
        p = QPainter(px)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if filled:
            p.setBrush(QColor(color_hex))
            p.setPen(QPen(QColor(self._pal.border_strong), 1.0))
            p.drawEllipse(QRectF(2.5, 2.5, 11.0, 11.0))
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(color_hex), 2.5))
            p.drawEllipse(QRectF(3.0, 3.0, 10.0, 10.0))
        p.end()
        return QIcon(px)

    def load_image(self, img: QImage) -> None:
        self._dismiss_popovers()
        self.refresh_theme()
        self._welcome.setVisible(False)
        self._scroll.setVisible(True)
        self._ocr_drawer.setVisible(False)
        self._canvas.set_image(img)
        # Always reset transient tools like crop so reused window never shows a broken crop bar
        if self._active_tool in ("crop", "none"):
            self._set_tool("pen")
        else:
            self._set_tool(self._active_tool)
        QTimer.singleShot(0, self._fit_zoom)
        self._status_left.setText(f"{img.width()} × {img.height()} px")
        self._update_buttons()

    def load_file(self, path: str | Path) -> bool:
        img = QImage(str(path))
        if img.isNull():
            return False
        self.load_image(img)
        return True

    def closeEvent(self, event: QCloseEvent) -> None:
        self._dismiss_popovers()
        if self._autocopy_timer.isActive():
            self._autocopy_timer.stop()
            self._flush_auto_copy()
        if self._active_tool == "crop":
            self._cancel_crop()
        self._ocr_drawer.setVisible(False)
        super().closeEvent(event)

    def _fit_zoom(self) -> None:
        self._canvas.fit_to_viewport(self._scroll.viewport().size())

    def _update_status(self, zoom: float | None = None) -> None:
        if not self._canvas.has_image():
            self._status_left.setText("Ready")
            self._status_right.setText("")
            return
        sz = self._canvas.image_size()
        self._status_left.setText(f"{sz.width()} × {sz.height()} px")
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
        if was_active and key == "pen":
            self._tool_btns[key].setChecked(True)
            self._open_popover(self._pen_pop, self._tool_btns[key])
            return
        if was_active and key == "highlighter":
            self._tool_btns[key].setChecked(True)
            self._open_popover(self._hl_pop, self._tool_btns[key])
            return
        if was_active and key == "eraser":
            self._tool_btns[key].setChecked(True)
            self._open_popover(self._eraser_pop, self._tool_btns[key])
            return
        if was_active:
            self._set_tool("none")
            return

        self._set_tool(key)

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
            x = max(8, x)
            y = max(8, y)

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
        if load_config().get("auto_copy_edits", True) and self._canvas.has_image():
            self._autocopy_timer.start()

    def _flush_auto_copy(self) -> None:
        if not self._canvas.has_image():
            return
        img = self._canvas.render_flattened()
        copy_image_to_clipboard(img)
        self._status_left.setText(f"Edits copied to clipboard ({img.width()} × {img.height()} px)")

    def _copy_current(self) -> None:
        if not self._canvas.has_image():
            return
        self._autocopy_timer.stop()
        img = self._canvas.render_flattened()
        copy_image_to_clipboard(img)
        self._copy_btn.setIcon(make_icon("check", self._pal.accent, 19))
        self._status_left.setText(f"Copied to clipboard ({img.width()} × {img.height()} px)")
        QTimer.singleShot(1400, self._restore_copy_icon)

    def _restore_copy_icon(self) -> None:
        self._copy_btn.setIcon(make_icon("copy", self._pal.text, 19))
        self._update_status()

    def _save_as(self) -> None:
        if not self._canvas.has_image():
            return
        self.save_image_dialog(self._canvas.render_flattened())

    def save_image_dialog(self, img: QImage) -> None:
        cfg = load_config()
        default_path = default_screenshot_filename(cfg.get("auto_save_dir", str(Path.home() / "Pictures" / "Screenshots")))
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Save Snip",
            str(default_path),
            "PNG Image (*.png);;JPEG Image (*.jpg *.jpeg)",
        )
        if not path:
            return
        final_path = ensure_image_extension(path, selected_filter)
        if img.save(final_path):
            self._status_left.setText(f"Saved to {Path(final_path).name}")
        else:
            self._status_left.setText(f"Save failed: could not write {Path(final_path).name}")

    def _edit_in_paint_app(self, force_xdg: bool = False) -> None:
        if not self._canvas.has_image():
            return
        rdir = runtime_dir()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]
        handoff = rdir / f"snip_handoff_{stamp}.png"
        img = self._canvas.render_flattened()
        img.save(str(handoff), "PNG")
        # Prune older handoff files beyond 10 so runtime_dir stays tidy
        old_files = sorted(rdir.glob("snip_handoff_*.png"))
        for stale in old_files[:-10]:
            try:
                stale.unlink(missing_ok=True)
            except OSError:
                pass
        copy_image_to_clipboard(img)
        if not force_xdg and self._has_paint_net:
            subprocess.Popen(
                [str(self._paint_net_bin), str(handoff)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._status_left.setText("Opened in Paint.NET")
        else:
            subprocess.Popen(
                ["xdg-open", str(handoff)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._status_left.setText("Opened in default image app")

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
        wl_copy = shutil.which("wl-copy")
        if wl_copy:
            try:
                proc = subprocess.Popen([wl_copy], stdin=subprocess.PIPE, start_new_session=True)
                assert proc.stdin is not None
                proc.stdin.write(txt.encode("utf-8"))
                proc.stdin.close()
            except Exception:
                pass
        else:
            cb = QGuiApplication.clipboard()
            if cb is not None:
                cb.setText(txt)
        self._status_left.setText("Extracted text copied to clipboard")

    def _trigger_new(self) -> None:
        self._dismiss_popovers()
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
        add_toggle("Auto-copy edits to clipboard", "auto_copy_edits", True)
        add_toggle("Show notification after snip", "show_toast", True)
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
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self._canvas.delete_selected_shape():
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
            factor = 1.12 if delta > 0 else 1.0 / 1.12
            self._canvas.set_zoom(self._canvas._zoom * factor)
            event.accept()
            return
        super().wheelEvent(event)
