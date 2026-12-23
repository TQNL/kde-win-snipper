"""Crisp HiDPI Segoe-Fluent-style vector icons rendered via QPainter."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _make_pixmap(size: int, dpr: float = 2.0) -> tuple[QPixmap, QPainter]:
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return px, painter


def _pen(color: str, width: float = 1.5, dash: bool = False) -> QPen:
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    if dash:
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setDashPattern([2.5, 2.5])
    return pen


def make_icon(name: str, color: str = "#f3f3f3", size: int = 20) -> QIcon:
    px, p = _make_pixmap(size)
    s = float(size)
    m = 3.0

    if name == "rectangle":
        # Windows 11 dotted rectangle snip icon with solid top-left + crosshair hint
        p.setPen(_pen(color, 1.5, dash=True))
        p.drawRoundedRect(QRectF(m, m + 1.0, s - 2 * m - 2.0, s - 2 * m - 2.0), 2.0, 2.0)
        p.setPen(_pen(color, 1.6))
        cx, cy = s - m - 1.5, s - m - 1.5
        p.drawLine(QPointF(cx - 2.6, cy), QPointF(cx + 2.6, cy))
        p.drawLine(QPointF(cx, cy - 2.6), QPointF(cx, cy + 2.6))

    elif name == "freeform":
        # Windows 11 organic lasso / freeform curve icon
        path = QPainterPath()
        path.moveTo(s * 0.25, s * 0.30)
        path.cubicTo(s * 0.12, s * 0.65, s * 0.32, s * 0.86, s * 0.56, s * 0.78)
        path.cubicTo(s * 0.82, s * 0.70, s * 0.88, s * 0.42, s * 0.70, s * 0.26)
        path.cubicTo(s * 0.54, s * 0.12, s * 0.34, s * 0.14, s * 0.25, s * 0.30)
        p.setPen(_pen(color, 1.5, dash=True))
        p.drawPath(path)

    elif name == "window":
        # Windows 11 application window outline icon
        rect = QRectF(m, m + 1.0, s - 2 * m, s - 2 * m - 2.0)
        p.setPen(_pen(color, 1.5))
        p.drawRoundedRect(rect, 2.5, 2.5)
        p.drawLine(QPointF(rect.left(), rect.top() + 4.2), QPointF(rect.right(), rect.top() + 4.2))
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            p.drawEllipse(QPointF(rect.left() + 3.0 + i * 2.6, rect.top() + 2.1), 0.75, 0.75)

    elif name == "fullscreen":
        # Windows 11 fullscreen frame with inner corners
        rect = QRectF(m, m + 1.0, s - 2 * m, s - 2 * m - 2.0)
        p.setPen(_pen(color, 1.5))
        p.drawRoundedRect(rect, 2.2, 2.2)
        inset = 3.2
        c = 3.0
        l, t, r, b = rect.left() + inset, rect.top() + inset, rect.right() - inset, rect.bottom() - inset
        p.setPen(_pen(color, 1.4))
        p.drawLine(QPointF(l, t), QPointF(l + c, t))
        p.drawLine(QPointF(l, t), QPointF(l, t + c))
        p.drawLine(QPointF(r, b), QPointF(r - c, b))
        p.drawLine(QPointF(r, b), QPointF(r, b - c))

    elif name == "close":
        p.setPen(_pen(color, 1.6))
        d = 5.0
        p.drawLine(QPointF(d, d), QPointF(s - d, s - d))
        p.drawLine(QPointF(s - d, d), QPointF(d, s - d))

    elif name == "new":
        p.setPen(_pen(color, 1.7))
        c = s / 2.0
        r = s * 0.28
        p.drawLine(QPointF(c - r, c), QPointF(c + r, c))
        p.drawLine(QPointF(c, c - r), QPointF(c, c + r))

    elif name == "pen":
        p.setPen(_pen(color, 1.5))
        path = QPainterPath()
        path.moveTo(s * 0.22, s * 0.78)
        path.lineTo(s * 0.28, s * 0.58)
        path.lineTo(s * 0.68, s * 0.18)
        path.lineTo(s * 0.82, s * 0.32)
        path.lineTo(s * 0.42, s * 0.72)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "highlighter":
        p.setPen(_pen(color, 1.5))
        p.drawLine(QPointF(s * 0.26, s * 0.74), QPointF(s * 0.66, s * 0.24))
        p.drawLine(QPointF(s * 0.38, s * 0.82), QPointF(s * 0.78, s * 0.32))
        p.drawLine(QPointF(s * 0.66, s * 0.24), QPointF(s * 0.78, s * 0.32))
        p.drawLine(QPointF(s * 0.20, s * 0.84), QPointF(s * 0.42, s * 0.84))

    elif name == "eraser":
        p.setPen(_pen(color, 1.5))
        path = QPainterPath()
        path.moveTo(s * 0.28, s * 0.76)
        path.lineTo(s * 0.18, s * 0.62)
        path.lineTo(s * 0.56, s * 0.24)
        path.lineTo(s * 0.82, s * 0.50)
        path.lineTo(s * 0.54, s * 0.76)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.38, s * 0.42), QPointF(s * 0.64, s * 0.66))
        p.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.82, s * 0.78))

    elif name == "shapes":
        p.setPen(_pen(color, 1.5))
        p.drawRect(QRectF(s * 0.18, s * 0.42, s * 0.40, s * 0.40))
        p.drawEllipse(QRectF(s * 0.44, s * 0.18, s * 0.38, s * 0.38))

    elif name == "arrow":
        p.setPen(_pen(color, 1.6))
        p.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.78, s * 0.22))
        p.drawLine(QPointF(s * 0.46, s * 0.22), QPointF(s * 0.78, s * 0.22))
        p.drawLine(QPointF(s * 0.78, s * 0.54), QPointF(s * 0.78, s * 0.22))

    elif name == "rect_shape":
        p.setPen(_pen(color, 1.5))
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.24, s * 0.64, s * 0.52), 2.0, 2.0)

    elif name == "ellipse_shape":
        p.setPen(_pen(color, 1.5))
        p.drawEllipse(QRectF(s * 0.18, s * 0.24, s * 0.64, s * 0.52))

    elif name == "line_shape":
        p.setPen(_pen(color, 1.6))
        p.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.78, s * 0.22))

    elif name == "crop":
        p.setPen(_pen(color, 1.5))
        p.drawLine(QPointF(s * 0.32, s * 0.14), QPointF(s * 0.32, s * 0.68))
        p.drawLine(QPointF(s * 0.32, s * 0.68), QPointF(s * 0.86, s * 0.68))
        p.drawLine(QPointF(s * 0.14, s * 0.32), QPointF(s * 0.68, s * 0.32))
        p.drawLine(QPointF(s * 0.68, s * 0.32), QPointF(s * 0.68, s * 0.86))

    elif name == "undo":
        p.setPen(_pen(color, 1.5))
        p.drawLine(QPointF(s * 0.26, s * 0.40), QPointF(s * 0.42, s * 0.24))
        p.drawLine(QPointF(s * 0.26, s * 0.40), QPointF(s * 0.42, s * 0.56))
        path = QPainterPath()
        path.moveTo(s * 0.28, s * 0.40)
        path.lineTo(s * 0.60, s * 0.40)
        path.cubicTo(s * 0.80, s * 0.40, s * 0.80, s * 0.74, s * 0.56, s * 0.74)
        path.lineTo(s * 0.36, s * 0.74)
        p.drawPath(path)

    elif name == "redo":
        p.setPen(_pen(color, 1.5))
        p.drawLine(QPointF(s * 0.74, s * 0.40), QPointF(s * 0.58, s * 0.24))
        p.drawLine(QPointF(s * 0.74, s * 0.40), QPointF(s * 0.58, s * 0.56))
        path = QPainterPath()
        path.moveTo(s * 0.72, s * 0.40)
        path.lineTo(s * 0.40, s * 0.40)
        path.cubicTo(s * 0.20, s * 0.40, s * 0.20, s * 0.74, s * 0.44, s * 0.74)
        path.lineTo(s * 0.64, s * 0.74)
        p.drawPath(path)

    elif name == "copy":
        p.setPen(_pen(color, 1.5))
        p.drawRoundedRect(QRectF(s * 0.32, s * 0.28, s * 0.48, s * 0.54), 2.0, 2.0)
        path = QPainterPath()
        path.moveTo(s * 0.32, s * 0.66)
        path.lineTo(s * 0.22, s * 0.66)
        path.lineTo(s * 0.22, s * 0.18)
        path.lineTo(s * 0.64, s * 0.18)
        path.lineTo(s * 0.64, s * 0.28)
        p.drawPath(path)

    elif name == "save":
        p.setPen(_pen(color, 1.5))
        path = QPainterPath()
        path.moveTo(s * 0.20, s * 0.20)
        path.lineTo(s * 0.68, s * 0.20)
        path.lineTo(s * 0.80, s * 0.32)
        path.lineTo(s * 0.80, s * 0.80)
        path.lineTo(s * 0.20, s * 0.80)
        path.closeSubpath()
        p.drawPath(path)
        p.drawRect(QRectF(s * 0.34, s * 0.20, s * 0.30, s * 0.22))
        p.drawRect(QRectF(s * 0.32, s * 0.54, s * 0.36, s * 0.26))

    elif name == "more":
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        cy = s / 2.0
        for cx in (s * 0.24, s * 0.50, s * 0.76):
            p.drawEllipse(QPointF(cx, cy), 1.35, 1.35)

    elif name == "check":
        p.setPen(_pen(color, 1.8))
        p.drawLine(QPointF(s * 0.22, s * 0.54), QPointF(s * 0.42, s * 0.74))
        p.drawLine(QPointF(s * 0.42, s * 0.74), QPointF(s * 0.80, s * 0.28))

    elif name == "timer":
        p.setPen(_pen(color, 1.5))
        p.drawEllipse(QRectF(s * 0.22, s * 0.28, s * 0.56, s * 0.56))
        p.drawLine(QPointF(s * 0.42, s * 0.16), QPointF(s * 0.58, s * 0.16))
        p.drawLine(QPointF(s * 0.50, s * 0.56), QPointF(s * 0.50, s * 0.38))
        p.drawLine(QPointF(s * 0.50, s * 0.56), QPointF(s * 0.62, s * 0.56))

    p.end()
    return QIcon(px)
