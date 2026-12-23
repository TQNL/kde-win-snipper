"""Crisp HiDPI Windows 11 Fluent vector icons with exact-DPR rendering and LRU caching."""

from __future__ import annotations

from functools import lru_cache

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _render_dpr() -> float:
    screen = QGuiApplication.primaryScreen()
    # Render at 2x the physical screen DPR (or 2.5x/3x) for razor-sharp fractional-scale anti-aliasing
    dpr = screen.devicePixelRatio() if screen is not None else 1.25
    return max(2.5, round(dpr * 2.0, 2))


def _make_pixmap(size: int, dpr: float) -> tuple[QPixmap, QPainter]:
    px = QPixmap(int(round(size * dpr)), int(round(size * dpr)))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    return px, painter


def _pen(color: str, width: float = 1.75, dash: bool = False) -> QPen:
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    if dash:
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setDashPattern([2.6, 2.4])
    return pen


@lru_cache(maxsize=256)
def _cached_icon(name: str, color: str, size: int, accent_dot: str, dpr: float) -> QIcon:
    px, p = _make_pixmap(size, dpr)
    s = float(size)
    # Tight outer margin (10-12%) so glyphs fill the icon frame boldly like Windows 11 Segoe Fluent Icons
    m = s * 0.11

    if name == "rectangle":
        w = s - 2 * m - s * 0.08
        h = s - 2 * m - s * 0.12
        p.setPen(_pen(color, 1.75, dash=True))
        p.drawRoundedRect(QRectF(m, m + s * 0.04, w, h), 2.5, 2.5)
        p.setPen(_pen(color, 1.9))
        cx, cy = s - m - s * 0.06, s - m - s * 0.06
        arm = s * 0.14
        p.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
        p.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))

    elif name == "freeform":
        path = QPainterPath()
        path.moveTo(s * 0.22, s * 0.28)
        path.cubicTo(s * 0.06, s * 0.68, s * 0.30, s * 0.92, s * 0.58, s * 0.82)
        path.cubicTo(s * 0.88, s * 0.72, s * 0.94, s * 0.38, s * 0.72, s * 0.20)
        path.cubicTo(s * 0.54, s * 0.06, s * 0.32, s * 0.09, s * 0.22, s * 0.28)
        p.setPen(_pen(color, 1.75, dash=True))
        p.drawPath(path)

    elif name == "window":
        rect = QRectF(m, m + s * 0.04, s - 2 * m, s - 2 * m - s * 0.08)
        p.setPen(_pen(color, 1.75))
        p.drawRoundedRect(rect, 3.0, 3.0)
        bar_y = rect.top() + s * 0.22
        p.drawLine(QPointF(rect.left(), bar_y), QPointF(rect.right(), bar_y))
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            p.drawEllipse(QPointF(rect.left() + s * (0.14 + i * 0.12), rect.top() + s * 0.11), s * 0.04, s * 0.04)

    elif name == "fullscreen":
        rect = QRectF(m, m + s * 0.04, s - 2 * m, s - 2 * m - s * 0.08)
        p.setPen(_pen(color, 1.75))
        p.drawRoundedRect(rect, 2.8, 2.8)
        inset = s * 0.15
        c = s * 0.16
        l, t, r, b = rect.left() + inset, rect.top() + inset, rect.right() - inset, rect.bottom() - inset
        p.setPen(_pen(color, 1.65))
        p.drawLine(QPointF(l, t), QPointF(l + c, t))
        p.drawLine(QPointF(l, t), QPointF(l, t + c))
        p.drawLine(QPointF(r, b), QPointF(r - c, b))
        p.drawLine(QPointF(r, b), QPointF(r, b - c))

    elif name == "close":
        p.setPen(_pen(color, 1.85))
        d = s * 0.22
        p.drawLine(QPointF(d, d), QPointF(s - d, s - d))
        p.drawLine(QPointF(s - d, d), QPointF(d, s - d))

    elif name == "new":
        p.setPen(_pen(color, 1.95))
        c = s / 2.0
        r = s * 0.32
        p.drawLine(QPointF(c - r, c), QPointF(c + r, c))
        p.drawLine(QPointF(c, c - r), QPointF(c, c + r))

    elif name == "pen":
        # Bold Windows 11 downward-pointing pen with vibrant colored nib (red default)
        tip_col = QColor(accent_dot or "#e81123")
        nib = QPainterPath()
        nib.moveTo(s * 0.50, s * 0.92)
        nib.lineTo(s * 0.26, s * 0.42)
        nib.lineTo(s * 0.74, s * 0.42)
        nib.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tip_col)
        p.drawPath(nib)
        body = QPainterPath()
        body.moveTo(s * 0.26, s * 0.08)
        body.lineTo(s * 0.74, s * 0.08)
        body.lineTo(s * 0.74, s * 0.42)
        body.lineTo(s * 0.50, s * 0.92)
        body.lineTo(s * 0.26, s * 0.42)
        body.closeSubpath()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(color, 1.65))
        p.drawPath(body)
        p.drawLine(QPointF(s * 0.26, s * 0.42), QPointF(s * 0.74, s * 0.42))

    elif name == "highlighter":
        # Bold Windows 11 chisel highlighter with vibrant yellow tip
        tip_col = QColor(accent_dot or "#f2c811")
        chisel = QPainterPath()
        chisel.moveTo(s * 0.28, s * 0.48)
        chisel.lineTo(s * 0.72, s * 0.48)
        chisel.lineTo(s * 0.64, s * 0.90)
        chisel.lineTo(s * 0.36, s * 0.78)
        chisel.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tip_col)
        p.drawPath(chisel)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(color, 1.65))
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.08, s * 0.60, s * 0.40), 2.2, 2.2)
        p.drawPath(chisel)

    elif name == "eraser":
        p.setPen(_pen(color, 1.65))
        path = QPainterPath()
        path.moveTo(s * 0.24, s * 0.80)
        path.lineTo(s * 0.12, s * 0.64)
        path.lineTo(s * 0.56, s * 0.18)
        path.lineTo(s * 0.88, s * 0.50)
        path.lineTo(s * 0.54, s * 0.80)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.35, s * 0.40), QPointF(s * 0.65, s * 0.68))
        p.drawLine(QPointF(s * 0.18, s * 0.84), QPointF(s * 0.88, s * 0.84))

    elif name == "shapes":
        p.setPen(_pen(color, 1.65))
        p.drawEllipse(QRectF(s * 0.12, s * 0.14, s * 0.46, s * 0.46))
        p.drawRoundedRect(QRectF(s * 0.42, s * 0.42, s * 0.46, s * 0.46), 2.5, 2.5)

    elif name == "arrow":
        p.setPen(_pen(color, 1.85))
        p.drawLine(QPointF(s * 0.18, s * 0.82), QPointF(s * 0.82, s * 0.18))
        p.drawLine(QPointF(s * 0.46, s * 0.18), QPointF(s * 0.82, s * 0.18))
        p.drawLine(QPointF(s * 0.82, s * 0.54), QPointF(s * 0.82, s * 0.18))

    elif name == "rect_shape":
        p.setPen(_pen(color, 1.75))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.20, s * 0.72, s * 0.60), 2.6, 2.6)

    elif name == "ellipse_shape":
        p.setPen(_pen(color, 1.75))
        p.drawEllipse(QRectF(s * 0.14, s * 0.16, s * 0.72, s * 0.68))

    elif name == "line_shape":
        p.setPen(_pen(color, 1.85))
        p.drawLine(QPointF(s * 0.18, s * 0.82), QPointF(s * 0.82, s * 0.18))

    elif name == "crop":
        p.setPen(_pen(color, 1.75))
        p.drawLine(QPointF(s * 0.28, s * 0.10), QPointF(s * 0.28, s * 0.72))
        p.drawLine(QPointF(s * 0.28, s * 0.72), QPointF(s * 0.90, s * 0.72))
        p.drawLine(QPointF(s * 0.10, s * 0.28), QPointF(s * 0.72, s * 0.28))
        p.drawLine(QPointF(s * 0.72, s * 0.28), QPointF(s * 0.72, s * 0.90))

    elif name == "ocr":
        p.setPen(_pen(color, 1.65))
        c = s * 0.18
        l, t, r, b = s * 0.12, s * 0.12, s * 0.88, s * 0.88
        for (x0, y0, dx, dy) in ((l, t, c, c), (r, t, -c, c), (l, b, c, -c), (r, b, -c, -c)):
            p.drawLine(QPointF(x0, y0), QPointF(x0 + dx, y0))
            p.drawLine(QPointF(x0, y0), QPointF(x0, y0 + dy))
        p.drawLine(QPointF(s * 0.28, s * 0.36), QPointF(s * 0.72, s * 0.36))
        p.drawLine(QPointF(s * 0.28, s * 0.52), QPointF(s * 0.72, s * 0.52))
        p.drawLine(QPointF(s * 0.28, s * 0.68), QPointF(s * 0.56, s * 0.68))

    elif name == "paint":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2b88d8"))
        p.drawEllipse(QRectF(s * 0.08, s * 0.12, s * 0.84, s * 0.76))
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(s * 0.70, s * 0.66), s * 0.12, s * 0.12)
        for (cx, cy, col) in (
            (0.34, 0.34, "#ff4b4b"),
            (0.55, 0.29, "#ffd500"),
            (0.71, 0.43, "#00cc6a"),
            (0.28, 0.57, "#c586ff"),
        ):
            p.setBrush(QColor(col))
            p.drawEllipse(QPointF(s * cx, s * cy), s * 0.095, s * 0.095)

    elif name == "undo":
        p.setPen(_pen(color, 1.75))
        p.drawLine(QPointF(s * 0.20, s * 0.38), QPointF(s * 0.38, s * 0.20))
        p.drawLine(QPointF(s * 0.20, s * 0.38), QPointF(s * 0.38, s * 0.56))
        path = QPainterPath()
        path.moveTo(s * 0.22, s * 0.38)
        path.lineTo(s * 0.62, s * 0.38)
        path.cubicTo(s * 0.86, s * 0.38, s * 0.86, s * 0.78, s * 0.58, s * 0.78)
        path.lineTo(s * 0.32, s * 0.78)
        p.drawPath(path)

    elif name == "redo":
        p.setPen(_pen(color, 1.75))
        p.drawLine(QPointF(s * 0.80, s * 0.38), QPointF(s * 0.62, s * 0.20))
        p.drawLine(QPointF(s * 0.80, s * 0.38), QPointF(s * 0.62, s * 0.56))
        path = QPainterPath()
        path.moveTo(s * 0.78, s * 0.38)
        path.lineTo(s * 0.38, s * 0.38)
        path.cubicTo(s * 0.14, s * 0.38, s * 0.14, s * 0.78, s * 0.42, s * 0.78)
        path.lineTo(s * 0.68, s * 0.78)
        p.drawPath(path)

    elif name == "copy":
        p.setPen(_pen(color, 1.7))
        p.drawRoundedRect(QRectF(s * 0.30, s * 0.26, s * 0.54, s * 0.60), 2.5, 2.5)
        path = QPainterPath()
        path.moveTo(s * 0.30, s * 0.68)
        path.lineTo(s * 0.16, s * 0.68)
        path.lineTo(s * 0.16, s * 0.14)
        path.lineTo(s * 0.66, s * 0.14)
        path.lineTo(s * 0.66, s * 0.26)
        p.drawPath(path)

    elif name == "save":
        p.setPen(_pen(color, 1.7))
        path = QPainterPath()
        path.moveTo(s * 0.14, s * 0.14)
        path.lineTo(s * 0.70, s * 0.14)
        path.lineTo(s * 0.86, s * 0.30)
        path.lineTo(s * 0.86, s * 0.86)
        path.lineTo(s * 0.14, s * 0.86)
        path.closeSubpath()
        p.drawPath(path)
        p.drawRect(QRectF(s * 0.30, s * 0.14, s * 0.34, s * 0.24))
        p.drawRect(QRectF(s * 0.28, s * 0.54, s * 0.44, s * 0.32))

    elif name == "more":
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        cy = s / 2.0
        for cx in (s * 0.20, s * 0.50, s * 0.80):
            p.drawEllipse(QPointF(cx, cy), s * 0.08, s * 0.08)

    elif name == "check":
        p.setPen(_pen(color, 2.0))
        p.drawLine(QPointF(s * 0.18, s * 0.54), QPointF(s * 0.40, s * 0.78))
        p.drawLine(QPointF(s * 0.40, s * 0.78), QPointF(s * 0.84, s * 0.24))

    elif name == "edit":
        p.setPen(_pen(color, 1.7))
        path = QPainterPath()
        path.moveTo(s * 0.16, s * 0.84)
        path.lineTo(s * 0.24, s * 0.58)
        path.lineTo(s * 0.68, s * 0.14)
        path.lineTo(s * 0.86, s * 0.32)
        path.lineTo(s * 0.42, s * 0.76)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "timer":
        p.setPen(_pen(color, 1.7))
        p.drawEllipse(QRectF(s * 0.18, s * 0.26, s * 0.64, s * 0.64))
        p.drawLine(QPointF(s * 0.40, s * 0.12), QPointF(s * 0.60, s * 0.12))
        p.drawLine(QPointF(s * 0.50, s * 0.58), QPointF(s * 0.50, s * 0.36))
        p.drawLine(QPointF(s * 0.50, s * 0.58), QPointF(s * 0.66, s * 0.58))

    elif name == "none_circle":
        p.setPen(_pen(color, 1.75))
        p.drawEllipse(QRectF(s * 0.10, s * 0.10, s * 0.80, s * 0.80))
        p.drawLine(QPointF(s * 0.23, s * 0.77), QPointF(s * 0.77, s * 0.23))

    p.end()
    return QIcon(px)


def make_icon(name: str, color: str = "#f3f3f3", size: int = 24, accent_dot: str | None = None) -> QIcon:
    return _cached_icon(name, color, size, accent_dot or "", _render_dpr())


@lru_cache(maxsize=64)
def make_dot_icon(color_hex: str, border_color: str, filled: bool, size: int = 19, dpr: float = 2.5) -> QIcon:
    px, p = _make_pixmap(size, dpr)
    s = float(size)
    if filled:
        p.setBrush(QColor(color_hex))
        p.setPen(QPen(QColor(border_color), 1.1))
        p.drawEllipse(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72))
    else:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(color_hex), 2.7))
        p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68))
    p.end()
    return QIcon(px)
