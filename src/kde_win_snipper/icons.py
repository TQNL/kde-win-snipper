"""Crisp HiDPI Windows 11 Segoe-Fluent-style vector icons rendered via QPainter."""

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
        pen.setDashPattern([2.4, 2.4])
    return pen


def make_icon(name: str, color: str = "#f3f3f3", size: int = 20, accent_dot: str | None = None) -> QIcon:
    px, p = _make_pixmap(size)
    s = float(size)
    m = 3.0

    if name == "rectangle":
        p.setPen(_pen(color, 1.5, dash=True))
        p.drawRoundedRect(QRectF(m, m + 1.0, s - 2 * m - 2.0, s - 2 * m - 2.0), 2.0, 2.0)
        p.setPen(_pen(color, 1.6))
        cx, cy = s - m - 1.5, s - m - 1.5
        p.drawLine(QPointF(cx - 2.6, cy), QPointF(cx + 2.6, cy))
        p.drawLine(QPointF(cx, cy - 2.6), QPointF(cx, cy + 2.6))

    elif name == "freeform":
        path = QPainterPath()
        path.moveTo(s * 0.25, s * 0.30)
        path.cubicTo(s * 0.12, s * 0.65, s * 0.32, s * 0.86, s * 0.56, s * 0.78)
        path.cubicTo(s * 0.82, s * 0.70, s * 0.88, s * 0.42, s * 0.70, s * 0.26)
        path.cubicTo(s * 0.54, s * 0.12, s * 0.34, s * 0.14, s * 0.25, s * 0.30)
        p.setPen(_pen(color, 1.5, dash=True))
        p.drawPath(path)

    elif name == "window":
        rect = QRectF(m, m + 1.0, s - 2 * m, s - 2 * m - 2.0)
        p.setPen(_pen(color, 1.5))
        p.drawRoundedRect(rect, 2.5, 2.5)
        p.drawLine(QPointF(rect.left(), rect.top() + 4.2), QPointF(rect.right(), rect.top() + 4.2))
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            p.drawEllipse(QPointF(rect.left() + 3.0 + i * 2.6, rect.top() + 2.1), 0.75, 0.75)

    elif name == "fullscreen":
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
        # Bold recognizable Windows 11 downward-pointing pen with vibrant colored nib (red default)
        tip_col = QColor(accent_dot or "#e81123")
        # Colored collar + nib
        nib = QPainterPath()
        nib.moveTo(s * 0.50, s * 0.90)
        nib.lineTo(s * 0.30, s * 0.44)
        nib.lineTo(s * 0.70, s * 0.44)
        nib.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tip_col)
        p.drawPath(nib)
        # Upper metallic/neutral body
        body = QPainterPath()
        body.moveTo(s * 0.30, s * 0.12)
        body.lineTo(s * 0.70, s * 0.12)
        body.lineTo(s * 0.70, s * 0.44)
        body.lineTo(s * 0.50, s * 0.90)
        body.lineTo(s * 0.30, s * 0.44)
        body.closeSubpath()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(color, 1.45))
        p.drawPath(body)
        p.drawLine(QPointF(s * 0.30, s * 0.44), QPointF(s * 0.70, s * 0.44))

    elif name == "highlighter":
        # Bold recognizable Windows 11 wide chisel highlighter with bright yellow tip
        tip_col = QColor(accent_dot or "#f2c811")
        chisel = QPainterPath()
        chisel.moveTo(s * 0.32, s * 0.50)
        chisel.lineTo(s * 0.68, s * 0.50)
        chisel.lineTo(s * 0.62, s * 0.88)
        chisel.lineTo(s * 0.38, s * 0.78)
        chisel.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tip_col)
        p.drawPath(chisel)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(color, 1.45))
        p.drawRoundedRect(QRectF(s * 0.25, s * 0.12, s * 0.50, s * 0.38), 2.0, 2.0)
        p.drawPath(chisel)

    elif name == "eraser":
        p.setPen(_pen(color, 1.45))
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
        p.setPen(_pen(color, 1.45))
        p.drawEllipse(QRectF(s * 0.16, s * 0.18, s * 0.42, s * 0.42))
        p.drawRoundedRect(QRectF(s * 0.44, s * 0.44, s * 0.40, s * 0.40), 2.0, 2.0)

    elif name == "arrow":
        p.setPen(_pen(color, 1.6))
        p.drawLine(QPointF(s * 0.24, s * 0.76), QPointF(s * 0.76, s * 0.24))
        p.drawLine(QPointF(s * 0.48, s * 0.24), QPointF(s * 0.76, s * 0.24))
        p.drawLine(QPointF(s * 0.76, s * 0.52), QPointF(s * 0.76, s * 0.24))

    elif name == "rect_shape":
        p.setPen(_pen(color, 1.5))
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.24, s * 0.60, s * 0.52), 2.0, 2.0)

    elif name == "ellipse_shape":
        p.setPen(_pen(color, 1.5))
        p.drawEllipse(QRectF(s * 0.20, s * 0.22, s * 0.60, s * 0.56))

    elif name == "line_shape":
        p.setPen(_pen(color, 1.6))
        p.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.78, s * 0.22))

    elif name == "crop":
        p.setPen(_pen(color, 1.5))
        p.drawLine(QPointF(s * 0.32, s * 0.14), QPointF(s * 0.32, s * 0.68))
        p.drawLine(QPointF(s * 0.32, s * 0.68), QPointF(s * 0.86, s * 0.68))
        p.drawLine(QPointF(s * 0.14, s * 0.32), QPointF(s * 0.68, s * 0.32))
        p.drawLine(QPointF(s * 0.68, s * 0.32), QPointF(s * 0.68, s * 0.86))

    elif name == "ocr":
        p.setPen(_pen(color, 1.45))
        c = 3.2
        l, t, r, b = s * 0.16, s * 0.16, s * 0.84, s * 0.84
        for (x0, y0, dx, dy) in ((l, t, c, c), (r, t, -c, c), (l, b, c, -c), (r, b, -c, -c)):
            p.drawLine(QPointF(x0, y0), QPointF(x0 + dx, y0))
            p.drawLine(QPointF(x0, y0), QPointF(x0, y0 + dy))
        p.drawLine(QPointF(s * 0.32, s * 0.38), QPointF(s * 0.68, s * 0.38))
        p.drawLine(QPointF(s * 0.32, s * 0.52), QPointF(s * 0.68, s * 0.52))
        p.drawLine(QPointF(s * 0.32, s * 0.66), QPointF(s * 0.54, s * 0.66))

    elif name == "paint":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2b88d8"))
        p.drawEllipse(QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.66))
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(s * 0.68, s * 0.64), s * 0.11, s * 0.11)
        for (cx, cy, col) in (
            (0.36, 0.36, "#ff4b4b"),
            (0.54, 0.32, "#ffd500"),
            (0.68, 0.44, "#00cc6a"),
            (0.32, 0.56, "#c586ff"),
        ):
            p.setBrush(QColor(col))
            p.drawEllipse(QPointF(s * cx, s * cy), s * 0.08, s * 0.08)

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
        p.setPen(_pen(color, 1.85))
        p.drawLine(QPointF(s * 0.22, s * 0.54), QPointF(s * 0.42, s * 0.74))
        p.drawLine(QPointF(s * 0.42, s * 0.74), QPointF(s * 0.80, s * 0.28))

    elif name == "edit":
        p.setPen(_pen(color, 1.5))
        path = QPainterPath()
        path.moveTo(s * 0.20, s * 0.80)
        path.lineTo(s * 0.26, s * 0.58)
        path.lineTo(s * 0.68, s * 0.16)
        path.lineTo(s * 0.84, s * 0.32)
        path.lineTo(s * 0.42, s * 0.74)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "timer":
        p.setPen(_pen(color, 1.5))
        p.drawEllipse(QRectF(s * 0.22, s * 0.28, s * 0.56, s * 0.56))
        p.drawLine(QPointF(s * 0.42, s * 0.16), QPointF(s * 0.58, s * 0.16))
        p.drawLine(QPointF(s * 0.50, s * 0.56), QPointF(s * 0.50, s * 0.38))
        p.drawLine(QPointF(s * 0.50, s * 0.56), QPointF(s * 0.62, s * 0.56))

    elif name == "chevron_down":
        p.setPen(_pen(color, 1.5))
        p.drawLine(QPointF(s * 0.26, s * 0.40), QPointF(s * 0.50, s * 0.64))
        p.drawLine(QPointF(s * 0.50, s * 0.64), QPointF(s * 0.74, s * 0.40))

    elif name == "none_circle":
        p.setPen(_pen(color, 1.6))
        p.drawEllipse(QRectF(s * 0.12, s * 0.12, s * 0.76, s * 0.76))
        p.drawLine(QPointF(s * 0.25, s * 0.75), QPointF(s * 0.75, s * 0.25))

    p.end()
    return QIcon(px)
