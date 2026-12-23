"""Reusable Windows 11 Fluent UI widgets for kde-win-snipper."""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .theme import ThemePalette

# Exact Windows 11 Snipping Tool 5x6 swatch palette:
# Row 1 swaps the 6th darkest grey for None when allow_none=True so Rows 2..5 stay 100% aligned!
WIN11_ROW1_SOLID: list[str] = ["#000000", "#ffffff", "#d2d2d2", "#a0a0a0", "#767676", "#4a4a4a"]
WIN11_ROW1_WITH_NONE: list[str | None] = [None, "#000000", "#ffffff", "#d2d2d2", "#a0a0a0", "#767676"]
WIN11_ROWS_2_TO_5: list[str] = [
    "#b4009e", "#e81123", "#ff5722", "#ff9800", "#ffb900", "#fff100",
    "#8cbd18", "#10c610", "#008a4b", "#0099bc", "#0067c0", "#4b0082",
    "#7a00ff", "#6b2d84", "#f5cbb7", "#b88c66", "#8d5524", "#5c3317",
    "#ff9eb5", "#ffc178", "#fff59d", "#a5f2a5", "#81d4fa", "#c5b3ff",
]


def make_checker_brush(pal: ThemePalette, tile: int = 12) -> QBrush:
    """Create a fast GPU/raster tiled checkerboard QBrush (replaces per-pixel Python tile loops)."""
    px = QPixmap(tile * 2, tile * 2)
    ca, cb = QColor(pal.checker_a), QColor(pal.checker_b)
    p = QPainter(px)
    p.fillRect(0, 0, tile, tile, ca)
    p.fillRect(tile, tile, tile, tile, ca)
    p.fillRect(tile, 0, tile, tile, cb)
    p.fillRect(0, tile, tile, tile, cb)
    p.end()
    return QBrush(px)


class FluentToolButton(QToolButton):
    """Windows 11 Fluent toolbar button with centered 18px rounded bottom accent pill."""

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
                p.drawRoundedRect(r, 7, 7)
                pill = QRectF((self.width() - 18) / 2.0, self.height() - 4.2, 18.0, 2.8)
                p.setBrush(QColor(self._pal.accent))
                p.drawRoundedRect(pill, 1.4, 1.4)
            elif self._hovered:
                bg = QColor(255, 255, 255, 18) if self._pal.is_dark else QColor(0, 0, 0, 12)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(bg)
                p.drawRoundedRect(r, 7, 7)
        p.end()
        super().paintEvent(event)


class WavePreview(QWidget):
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


class OpacitySlider(QWidget):
    """Unified Windows 11 checkerboard-to-color opacity bar with thumb sliding directly on it."""

    valueChanged = pyqtSignal(int)

    def __init__(self, pal: ThemePalette, value: int = 100, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pal = pal
        self._checker = make_checker_brush(pal, tile=5)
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

        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(track, track_h / 2.0, track_h / 2.0)
        p.setClipPath(clip)
        p.fillRect(track, self._checker)
        grad = QLinearGradient(track.left(), 0, track.right(), 0)
        c0 = QColor(self._color)
        c0.setAlpha(0)
        c1 = QColor(self._color)
        c1.setAlpha(255)
        grad.setColorAt(0.0, c0)
        grad.setColorAt(1.0, c1)
        p.fillRect(track, grad)
        p.restore()

        p.setPen(QPen(QColor(self._pal.border), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(track, track_h / 2.0, track_h / 2.0)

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


class ColorSwatchButton(QPushButton):
    """Crisp Windows 11 circular color swatch with double-ring selection & slashed None circle."""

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


class FluentStylePopover(QFrame):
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
        self._swatch_btns: dict[str | None, ColorSwatchButton] = {}

        row1 = WIN11_ROW1_WITH_NONE if allow_none else WIN11_ROW1_SOLID
        for idx, col in enumerate(list(row1) + list(WIN11_ROWS_2_TO_5)):
            r, c = divmod(idx, 6)
            btn = ColorSwatchButton(col, pal, self)
            btn.clicked.connect(lambda _=False, color=col: self._pick_color(color))
            grid.addWidget(btn, r, c)
            self._swatch_btns[col] = btn
        root.addLayout(grid)

        op_hdr = QHBoxLayout()
        op_hdr.addWidget(QLabel("Opacity", self))
        op_hdr.addStretch(1)
        self._pct_lbl = QLabel(f"{initial_opacity}%", self)
        self._pct_lbl.setObjectName("PctBadge")
        op_hdr.addWidget(self._pct_lbl)
        root.addLayout(op_hdr)

        self._op_slider = OpacitySlider(pal, initial_opacity, self)
        self._op_slider.valueChanged.connect(self._on_opacity)
        root.addWidget(self._op_slider)

        self._wave: WavePreview | None = None
        if self._has_size:
            sz_hdr = QHBoxLayout()
            sz_hdr.addWidget(QLabel("Size", self))
            sz_hdr.addStretch(1)
            self._sz_lbl = QLabel(f"{self.selected_size} px", self)
            self._sz_lbl.setObjectName("PctBadge")
            sz_hdr.addWidget(self._sz_lbl)
            root.addLayout(sz_hdr)

            self._wave = WavePreview(pal, self)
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


class EraserPopover(QFrame):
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
