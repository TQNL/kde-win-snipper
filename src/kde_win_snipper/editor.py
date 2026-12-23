"""Faithful Windows 11 Snipping Tool dark Fluent markup editor (Image side)."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QImage,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .clipboard import copy_image_to_clipboard, default_screenshot_filename
from .config import load_config, save_config
from .icons import make_icon

PEN_COLORS = ["#ff4b4b", "#ffb900", "#00cc6a", "#00b7c3", "#60cdff", "#ffffff", "#1f1f1f"]
HIGHLIGHT_COLORS = ["#fff100", "#76ff03", "#ff66cc", "#00e5ff", "#ff9100"]


@dataclass
class StrokeItem:
    kind: str  # "pen", "highlighter", "arrow", "rect", "ellipse", "line"
    color: QColor
    width: float
    points: list[QPointF]


class _ToolPopup(QFrame):
    """Compact Windows-11-style floating popover for Pen/Highlighter/Shapes options."""

    changed = pyqtSignal()

    def __init__(
        self,
        colors: list[str],
        initial_color: str,
        initial_size: int,
        min_size: int,
        max_size: int,
        shapes: list[tuple[str, str, str]] | None = None,
        initial_shape: str = "arrow",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.selected_color = initial_color
        self.selected_size = initial_size
        self.selected_shape = initial_shape
        self.setObjectName("ToolPopup")
        self.setStyleSheet(
            """
            #ToolPopup {
                background-color: #2b2b2b;
                border: 1px solid rgba(255, 255, 255, 34);
                border-radius: 10px;
            }
            QLabel { color: #d0d0d0; font-size: 12px; }
            QSlider::groove:horizontal {
                height: 4px; background: #4a4a4a; border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #60cdff; border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #60cdff; border: 2px solid #2b2b2b;
                width: 14px; height: 14px; margin: -6px 0; border-radius: 8px;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(10)

        self._shape_btns: dict[str, QPushButton] = {}
        if shapes:
            srow = QHBoxLayout()
            srow.setSpacing(4)
            for key, icon_name, tip in shapes:
                b = QPushButton(self)
                b.setIcon(make_icon(icon_name, "#f3f3f3", 18))
                b.setIconSize(QSize(18, 18))
                b.setFixedSize(34, 30)
                b.setToolTip(tip)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.clicked.connect(lambda _=False, k=key: self._pick_shape(k))
                srow.addWidget(b)
                self._shape_btns[key] = b
            root.addLayout(srow)
            self._refresh_shapes()

        crow = QHBoxLayout()
        crow.setSpacing(6)
        self._color_btns: dict[str, QPushButton] = {}
        for c in colors:
            b = QPushButton(self)
            b.setFixedSize(22, 22)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, col=c: self._pick_color(col))
            crow.addWidget(b)
            self._color_btns[c] = b
        root.addLayout(crow)
        self._refresh_colors()

        size_row = QHBoxLayout()
        size_row.setSpacing(8)
        self._size_lbl = QLabel(f"Size: {initial_size} px", self)
        slider = QSlider(Qt.Orientation.Horizontal, self)
        slider.setRange(min_size, max_size)
        slider.setValue(initial_size)
        slider.setFixedWidth(130)
        slider.valueChanged.connect(self._on_size)
        size_row.addWidget(self._size_lbl)
        size_row.addWidget(slider)
        root.addLayout(size_row)

    def _pick_shape(self, key: str) -> None:
        self.selected_shape = key
        self._refresh_shapes()
        self.changed.emit()

    def _refresh_shapes(self) -> None:
        for k, b in self._shape_btns.items():
            active = k == self.selected_shape
            b.setStyleSheet(
                f"QPushButton {{ background: {'#3d3d3d' if active else 'transparent'};"
                f" border: {'1px solid #60cdff' if active else '1px solid transparent'};"
                " border-radius: 6px; }"
                "QPushButton:hover { background: #3a3a3a; }"
            )

    def _pick_color(self, c: str) -> None:
        self.selected_color = c
        self._refresh_colors()
        self.changed.emit()

    def _refresh_colors(self) -> None:
        for c, b in self._color_btns.items():
            sel = c == self.selected_color
            ring = "2px solid #60cdff" if sel else "1px solid rgba(255,255,255,80)"
            b.setStyleSheet(f"QPushButton {{ background: {c}; border: {ring}; border-radius: 11px; }}")

    def _on_size(self, val: int) -> None:
        self.selected_size = val
        self._size_lbl.setText(f"Size: {val} px")
        self.changed.emit()


class MarkupCanvas(QWidget):
    """High-DPI image + vector annotation canvas with stroke eraser and interactive crop."""

    historyChanged = pyqtSignal()
    zoomChanged = pyqtSignal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._base_image: QImage | None = None
        self._strokes: list[StrokeItem] = []
        self._undo_stack: list[tuple[QImage, list[StrokeItem]]] = []
        self._redo_stack: list[tuple[QImage, list[StrokeItem]]] = []

        self._tool = "none"  # "none", "pen", "highlighter", "eraser", "shapes", "crop"
        self._pen_color = "#ff4b4b"
        self._pen_size = 4
        self._hl_color = "#fff100"
        self._hl_size = 20
        self._shape_kind = "arrow"
        self._shape_color = "#ff4b4b"
        self._shape_size = 4

        self._zoom = 1.0
        self._active_stroke: StrokeItem | None = None
        self._crop_rect: QRectF | None = None
        self._crop_drag_mode: str | None = None
        self._crop_drag_start = QPointF()
        self._crop_orig = QRectF()

        self.setMouseTracking(True)
        self.setStyleSheet("background: transparent;")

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
        pad = 36
        avail_w = max(120, vp_size.width() - pad)
        avail_h = max(120, vp_size.height() - pad)
        z = min(1.0, avail_w / iw, avail_h / ih)
        self.set_zoom(z)

    def _update_canvas_size(self) -> None:
        if not self.has_image():
            self.setFixedSize(640, 420)
            return
        w = max(1, int(round(self._base_image.width() * self._zoom)))
        h = max(1, int(round(self._base_image.height() * self._zoom)))
        self.setFixedSize(w, h)

    def set_tool(self, tool: str) -> None:
        self._tool = tool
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

    def set_pen_style(self, color: str, size: int) -> None:
        self._pen_color = color
        self._pen_size = size

    def set_highlighter_style(self, color: str, size: int) -> None:
        self._hl_color = color
        self._hl_size = size

    def set_shape_style(self, kind: str, color: str, size: int) -> None:
        self._shape_kind = kind
        self._shape_color = color
        self._shape_size = size

    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    def _push_undo(self) -> None:
        if self._base_image is None:
            return
        snapshot = (
            self._base_image.copy(),
            [StrokeItem(s.kind, QColor(s.color), s.width, [QPointF(pt) for pt in s.points]) for s in self._strokes],
        )
        self._undo_stack.append(snapshot)
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self.historyChanged.emit()

    def undo(self) -> None:
        if not self._undo_stack or self._base_image is None:
            return
        cur = (
            self._base_image.copy(),
            [StrokeItem(s.kind, QColor(s.color), s.width, [QPointF(pt) for pt in s.points]) for s in self._strokes],
        )
        self._redo_stack.append(cur)
        self._base_image, self._strokes = self._undo_stack.pop()
        self._crop_rect = None
        self._update_canvas_size()
        self.historyChanged.emit()
        self.update()

    def redo(self) -> None:
        if not self._redo_stack or self._base_image is None:
            return
        cur = (
            self._base_image.copy(),
            [StrokeItem(s.kind, QColor(s.color), s.width, [QPointF(pt) for pt in s.points]) for s in self._strokes],
        )
        self._undo_stack.append(cur)
        self._base_image, self._strokes = self._redo_stack.pop()
        self._crop_rect = None
        self._update_canvas_size()
        self.historyChanged.emit()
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
        self._crop_rect = None
        self._tool = "none"
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._update_canvas_size()
        self.historyChanged.emit()
        self.update()
        return True

    def cancel_crop(self) -> None:
        self._crop_rect = None
        self._tool = "none"
        self.setCursor(Qt.CursorShape.ArrowCursor)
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
        col = QColor(s.color)
        if s.kind == "highlighter":
            col.setAlpha(108)
            pen = QPen(col, s.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            self._draw_polyline(p, s.points)
        elif s.kind == "pen":
            pen = QPen(col, s.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            self._draw_polyline(p, s.points)
        elif len(s.points) >= 2:
            a, b = s.points[0], s.points[-1]
            pen = QPen(col, s.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            if s.kind == "line":
                p.drawLine(a, b)
            elif s.kind == "rect":
                p.drawRoundedRect(QRectF(a, b).normalized(), 4, 4)
            elif s.kind == "ellipse":
                p.drawEllipse(QRectF(a, b).normalized())
            elif s.kind == "arrow":
                p.drawLine(a, b)
                angle = math.atan2(b.y() - a.y(), b.x() - a.x())
                head_len = max(12.0, s.width * 3.8)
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

    def _erase_at(self, pt: QPointF) -> bool:
        thresh = max(10.0, 12.0 / self._zoom)
        for i in range(len(self._strokes) - 1, -1, -1):
            s = self._strokes[i]
            hit_r = thresh + s.width * 0.6
            if s.kind in ("pen", "highlighter"):
                for p in s.points:
                    if (p - pt).manhattanLength() <= hit_r:
                        self._push_undo()
                        self._strokes.pop(i)
                        self.update()
                        return True
            elif len(s.points) >= 2:
                r = QRectF(s.points[0], s.points[-1]).normalized().adjusted(-hit_r, -hit_r, hit_r, hit_r)
                if r.contains(pt):
                    self._push_undo()
                    self._strokes.pop(i)
                    self.update()
                    return True
        return False

    def _crop_hit_test(self, pt: QPointF) -> str | None:
        if self._crop_rect is None:
            return None
        r = self._crop_rect
        tol = 14.0 / self._zoom
        corners = {
            "tl": r.topLeft(),
            "tr": r.topRight(),
            "bl": r.bottomLeft(),
            "br": r.bottomRight(),
        }
        for name, c in corners.items():
            if abs(pt.x() - c.x()) <= tol and abs(pt.y() - c.y()) <= tol:
                return name
        if r.contains(pt):
            return "move"
        return "new"

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self.has_image() or event.button() != Qt.MouseButton.LeftButton:
            return
        pt = self._to_img_pt(event.position())
        if self._tool == "pen":
            self._push_undo()
            self._active_stroke = StrokeItem("pen", QColor(self._pen_color), float(self._pen_size), [pt])
            self._strokes.append(self._active_stroke)
        elif self._tool == "highlighter":
            self._push_undo()
            self._active_stroke = StrokeItem("highlighter", QColor(self._hl_color), float(self._hl_size), [pt])
            self._strokes.append(self._active_stroke)
        elif self._tool == "shapes":
            self._push_undo()
            self._active_stroke = StrokeItem(self._shape_kind, QColor(self._shape_color), float(self._shape_size), [pt, pt])
            self._strokes.append(self._active_stroke)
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
                dx = pt.x() - self._crop_drag_start.x()
                dy = pt.y() - self._crop_drag_start.y()
                r.translate(dx, dy)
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
        self._active_stroke = None
        self._crop_drag_mode = None

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if not self.has_image():
            p.end()
            return

        # Subtle checkerboard behind transparent (freeform) snips
        tile = 12
        for y in range(0, self.height(), tile):
            for x in range(0, self.width(), tile):
                even = ((x // tile) + (y // tile)) % 2 == 0
                p.fillRect(x, y, tile, tile, QColor("#2a2a2a" if even else "#222222"))

        p.save()
        p.scale(self._zoom, self._zoom)
        p.drawImage(0, 0, self._base_image)
        for s in self._strokes:
            self._draw_stroke(p, s)

        if self._tool == "crop" and self._crop_rect is not None:
            full = QPainterPath()
            full.addRect(QRectF(0, 0, self._base_image.width(), self._base_image.height()))
            cut = QPainterPath()
            cut.addRect(self._crop_rect)
            p.fillPath(full.subtracted(cut), QColor(0, 0, 0, 140))
            inv_z = 1.0 / self._zoom
            p.setPen(QPen(QColor("#60cdff"), 2.0 * inv_z))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self._crop_rect)
            # Corner handles
            p.setBrush(QColor("#ffffff"))
            p.setPen(QPen(QColor("#60cdff"), 1.6 * inv_z))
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
    """Clean, single-toolbar Windows 11 Dark Fluent Snipping Tool editor."""

    newSnipRequested = pyqtSignal(int)  # delay_seconds

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cfg = load_config()
        self._active_tool = "none"
        self.setWindowTitle("Snipping Tool")
        self.resize(980, 660)
        self.setMinimumSize(640, 440)

        self.setStyleSheet(
            """
            QMainWindow, QWidget#CentralRoot {
                background-color: #191919;
                color: #f3f3f3;
                font-family: "Noto Sans", sans-serif;
            }
            QFrame#TopBar {
                background-color: #202020;
                border-bottom: 1px solid rgba(255, 255, 255, 18);
            }
            QFrame#CropBar {
                background-color: #252525;
                border-bottom: 1px solid rgba(255, 255, 255, 18);
            }
            QFrame#StatusBar {
                background-color: #202020;
                border-top: 1px solid rgba(255, 255, 255, 16);
            }
            QPushButton#NewBtn {
                background-color: #2c2c2c;
                color: #f3f3f3;
                border: 1px solid rgba(255, 255, 255, 26);
                border-radius: 6px;
                padding: 5px 12px;
                font-size: 13px;
                font-weight: 500;
            }
            QPushButton#NewBtn:hover { background-color: #363636; }
            QPushButton#NewBtn:pressed { background-color: #252525; }
            QPushButton#AccentBtn {
                background-color: #60cdff;
                color: #0b0b0b;
                border: none;
                border-radius: 6px;
                padding: 5px 14px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton#AccentBtn:hover { background-color: #7ad6ff; }
            QToolButton {
                background: transparent;
                color: #f3f3f3;
                border: 1px solid transparent;
                border-radius: 6px;
                padding: 5px;
            }
            QToolButton:hover { background-color: rgba(255, 255, 255, 20); }
            QToolButton:checked {
                background-color: rgba(255, 255, 255, 28);
                border-bottom: 2px solid #60cdff;
            }
            QToolButton:disabled { opacity: 0.35; }
            QComboBox {
                background-color: #2a2a2a;
                color: #e6e6e6;
                border: 1px solid rgba(255, 255, 255, 22);
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 12px;
            }
            QComboBox:hover { background-color: #333333; }
            QComboBox QAbstractItemView {
                background-color: #2b2b2b;
                color: #f3f3f3;
                selection-background-color: #3a3a3a;
                border: 1px solid rgba(255, 255, 255, 30);
            }
            QScrollArea { background-color: #191919; border: none; }
            QMenu {
                background-color: #2b2b2b;
                color: #f3f3f3;
                border: 1px solid rgba(255, 255, 255, 32);
                border-radius: 8px;
                padding: 4px;
            }
            QMenu::item { padding: 6px 24px 6px 12px; border-radius: 5px; }
            QMenu::item:selected { background-color: #3a3a3a; }
            """
        )

        central = QWidget(self)
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)
        main_v = QVBoxLayout(central)
        main_v.setContentsMargins(0, 0, 0, 0)
        main_v.setSpacing(0)

        # ---- Single unified Windows 11 top command bar ----
        top_bar = QFrame(central)
        top_bar.setObjectName("TopBar")
        top_bar.setFixedHeight(50)
        tb = QHBoxLayout(top_bar)
        tb.setContentsMargins(12, 6, 12, 6)
        tb.setSpacing(6)

        # Left: + New & Delay
        new_btn = QPushButton("  New", top_bar)
        new_btn.setObjectName("NewBtn")
        new_btn.setIcon(make_icon("new", "#60cdff", 16))
        new_btn.setIconSize(QSize(16, 16))
        new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_btn.setToolTip("Start a new snip (Ctrl+N)")
        new_btn.clicked.connect(self._trigger_new)
        tb.addWidget(new_btn)

        self._delay_box = QComboBox(top_bar)
        self._delay_box.addItem("No delay", 0)
        self._delay_box.addItem("3 sec", 3)
        self._delay_box.addItem("5 sec", 5)
        self._delay_box.addItem("10 sec", 10)
        idx = self._delay_box.findData(int(self._cfg.get("delay_seconds", 0)))
        if idx >= 0:
            self._delay_box.setCurrentIndex(idx)
        self._delay_box.currentIndexChanged.connect(self._on_delay_changed)
        tb.addWidget(self._delay_box)

        tb.addStretch(1)

        # Center: Compact Windows 11 markup tool strip
        self._pen_popup = _ToolPopup(PEN_COLORS, "#ff4b4b", 4, 1, 24, parent=self)
        self._hl_popup = _ToolPopup(HIGHLIGHT_COLORS, "#fff100", 20, 8, 48, parent=self)
        self._shape_popup = _ToolPopup(
            PEN_COLORS,
            "#ff4b4b",
            4,
            1,
            18,
            shapes=[
                ("arrow", "arrow", "Arrow"),
                ("rect", "rect_shape", "Rectangle"),
                ("ellipse", "ellipse_shape", "Ellipse"),
                ("line", "line_shape", "Line"),
            ],
            initial_shape="arrow",
            parent=self,
        )
        self._pen_popup.changed.connect(self._sync_styles)
        self._hl_popup.changed.connect(self._sync_styles)
        self._shape_popup.changed.connect(self._sync_styles)

        self._tool_btns: dict[str, QToolButton] = {}
        for key, icon_name, tip in (
            ("pen", "pen", "Ballpoint pen (click again for color & size)"),
            ("highlighter", "highlighter", "Highlighter (click again for color & size)"),
            ("eraser", "eraser", "Eraser (click a stroke to remove it)"),
            ("shapes", "shapes", "Shapes: Arrow, Rectangle, Ellipse, Line"),
            ("crop", "crop", "Image crop"),
        ):
            btn = QToolButton(top_bar)
            btn.setIcon(make_icon(icon_name, "#f3f3f3", 20))
            btn.setIconSize(QSize(20, 20))
            btn.setFixedSize(36, 34)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, k=key: self._on_tool_clicked(k))
            tb.addWidget(btn)
            self._tool_btns[key] = btn

        div1 = QFrame(top_bar)
        div1.setFixedSize(1, 20)
        div1.setStyleSheet("background: rgba(255,255,255,28);")
        tb.addSpacing(4)
        tb.addWidget(div1)
        tb.addSpacing(4)

        self._undo_btn = QToolButton(top_bar)
        self._undo_btn.setIcon(make_icon("undo", "#f3f3f3", 19))
        self._undo_btn.setIconSize(QSize(19, 19))
        self._undo_btn.setFixedSize(34, 34)
        self._undo_btn.setToolTip("Undo (Ctrl+Z)")
        self._undo_btn.clicked.connect(self._undo)
        tb.addWidget(self._undo_btn)

        self._redo_btn = QToolButton(top_bar)
        self._redo_btn.setIcon(make_icon("redo", "#f3f3f3", 19))
        self._redo_btn.setIconSize(QSize(19, 19))
        self._redo_btn.setFixedSize(34, 34)
        self._redo_btn.setToolTip("Redo (Ctrl+Y)")
        self._redo_btn.clicked.connect(self._redo)
        tb.addWidget(self._redo_btn)

        tb.addStretch(1)

        # Right: Copy, Save As, More (...)
        self._copy_btn = QToolButton(top_bar)
        self._copy_btn.setIcon(make_icon("copy", "#f3f3f3", 19))
        self._copy_btn.setIconSize(QSize(19, 19))
        self._copy_btn.setFixedSize(36, 34)
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.setToolTip("Copy (Ctrl+C)")
        self._copy_btn.clicked.connect(self._copy_current)
        tb.addWidget(self._copy_btn)

        self._save_btn = QToolButton(top_bar)
        self._save_btn.setIcon(make_icon("save", "#f3f3f3", 19))
        self._save_btn.setIconSize(QSize(19, 19))
        self._save_btn.setFixedSize(36, 34)
        self._save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_btn.setToolTip("Save As (Ctrl+S)")
        self._save_btn.clicked.connect(self._save_as)
        tb.addWidget(self._save_btn)

        more_btn = QToolButton(top_bar)
        more_btn.setIcon(make_icon("more", "#f3f3f3", 19))
        more_btn.setIconSize(QSize(19, 19))
        more_btn.setFixedSize(34, 34)
        more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        more_btn.setToolTip("Settings")
        more_btn.clicked.connect(lambda: self._show_settings_menu(more_btn))
        tb.addWidget(more_btn)

        main_v.addWidget(top_bar)

        # ---- Contextual Crop confirmation strip (only visible when Crop active) ----
        self._crop_bar = QFrame(central)
        self._crop_bar.setObjectName("CropBar")
        self._crop_bar.setFixedHeight(40)
        self._crop_bar.setVisible(False)
        cb = QHBoxLayout(self._crop_bar)
        cb.setContentsMargins(14, 4, 14, 4)
        cb.addStretch(1)
        cb.addWidget(QLabel("Drag corners to crop", self._crop_bar))
        cb.addSpacing(12)
        apply_crop = QPushButton("Apply crop", self._crop_bar)
        apply_crop.setObjectName("AccentBtn")
        apply_crop.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_crop.clicked.connect(self._apply_crop)
        cancel_crop = QPushButton("Cancel", self._crop_bar)
        cancel_crop.setObjectName("NewBtn")
        cancel_crop.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_crop.clicked.connect(self._cancel_crop)
        cb.addWidget(apply_crop)
        cb.addWidget(cancel_crop)
        cb.addStretch(1)
        main_v.addWidget(self._crop_bar)

        # ---- Main canvas well ----
        self._scroll = QScrollArea(central)
        self._scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._scroll.setWidgetResizable(False)

        self._canvas = MarkupCanvas(self._scroll)
        self._canvas.historyChanged.connect(self._update_buttons)
        self._canvas.zoomChanged.connect(self._update_status)
        self._scroll.setWidget(self._canvas)

        self._welcome = QLabel(
            "Press  PrintScreen  or  Win + Shift + S  to capture\nor click  + New  above.",
            central,
        )
        self._welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._welcome.setStyleSheet("color: #9e9e9e; font-size: 14px; line-height: 1.5;")

        main_v.addWidget(self._welcome, 1)
        main_v.addWidget(self._scroll, 1)
        self._scroll.setVisible(False)

        # ---- Subtle bottom status bar ----
        status = QFrame(central)
        status.setObjectName("StatusBar")
        status.setFixedHeight(30)
        sb = QHBoxLayout(status)
        sb.setContentsMargins(14, 0, 14, 0)
        self._status_left = QLabel("Ready", status)
        self._status_left.setStyleSheet("color: #9e9e9e; font-size: 12px;")
        self._status_right = QLabel("", status)
        self._status_right.setStyleSheet("color: #9e9e9e; font-size: 12px;")
        sb.addWidget(self._status_left)
        sb.addStretch(1)
        sb.addWidget(self._status_right)
        main_v.addWidget(status)

        # Shortcuts
        QShortcut(QKeySequence.StandardKey.Copy, self, self._copy_current)
        QShortcut(QKeySequence.StandardKey.Save, self, self._save_as)
        QShortcut(QKeySequence.StandardKey.Undo, self, self._undo)
        QShortcut(QKeySequence.StandardKey.Redo, self, self._redo)
        QShortcut(QKeySequence("Ctrl+N"), self, self._trigger_new)
        QShortcut(QKeySequence("Ctrl+0"), self, self._fit_zoom)
        QShortcut(QKeySequence("Ctrl+1"), self, lambda: self._canvas.set_zoom(1.0))

        self._sync_styles()
        self._update_buttons()

    def load_image(self, img: QImage) -> None:
        self._welcome.setVisible(False)
        self._scroll.setVisible(True)
        self._canvas.set_image(img)
        QTimer.singleShot(0, self._fit_zoom)
        self._status_left.setText(f"{img.width()} × {img.height()} px")
        self._update_buttons()

    def load_file(self, path: str | Path) -> bool:
        img = QImage(str(path))
        if img.isNull():
            return False
        self.load_image(img)
        return True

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
        self._copy_btn.setEnabled(has_img)
        self._save_btn.setEnabled(has_img)
        self._undo_btn.setEnabled(has_img and self._canvas.can_undo())
        self._redo_btn.setEnabled(has_img and self._canvas.can_redo())
        self._update_status()

    def _sync_styles(self) -> None:
        self._canvas.set_pen_style(self._pen_popup.selected_color, self._pen_popup.selected_size)
        self._canvas.set_highlighter_style(self._hl_popup.selected_color, self._hl_popup.selected_size)
        self._canvas.set_shape_style(
            self._shape_popup.selected_shape,
            self._shape_popup.selected_color,
            self._shape_popup.selected_size,
        )

    def _on_tool_clicked(self, key: str) -> None:
        was_active = self._active_tool == key
        if was_active and key in ("pen", "highlighter", "shapes"):
            # Clicking active tool again opens its compact Windows 11 color/size popover
            self._tool_btns[key].setChecked(True)
            self._open_popup_for(key)
            return

        if was_active:
            self._set_tool("none")
            return

        self._set_tool(key)
        if key in ("pen", "highlighter", "shapes"):
            self._open_popup_for(key)

    def _open_popup_for(self, key: str) -> None:
        btn = self._tool_btns[key]
        popup = {"pen": self._pen_popup, "highlighter": self._hl_popup, "shapes": self._shape_popup}[key]
        popup.adjustSize()
        pos = btn.mapToGlobal(btn.rect().bottomLeft())
        popup.move(pos.x() - (popup.width() - btn.width()) // 2, pos.y() + 6)
        popup.show()

    def _set_tool(self, key: str) -> None:
        self._active_tool = key
        for k, b in self._tool_btns.items():
            b.setChecked(k == key)
        self._crop_bar.setVisible(key == "crop")
        self._canvas.set_tool(key)

    def _apply_crop(self) -> None:
        if self._canvas.apply_crop():
            self._set_tool("none")
            self._fit_zoom()

    def _cancel_crop(self) -> None:
        self._canvas.cancel_crop()
        self._set_tool("none")

    def _undo(self) -> None:
        self._canvas.undo()

    def _redo(self) -> None:
        self._canvas.redo()

    def _copy_current(self) -> None:
        if not self._canvas.has_image():
            return
        img = self._canvas.render_flattened()
        copy_image_to_clipboard(img)
        self._copy_btn.setIcon(make_icon("check", "#60cdff", 19))
        self._status_left.setText(f"Copied to clipboard ({img.width()} × {img.height()} px)")
        QTimer.singleShot(1400, self._restore_copy_icon)

    def _restore_copy_icon(self) -> None:
        self._copy_btn.setIcon(make_icon("copy", "#f3f3f3", 19))
        self._update_status()

    def _save_as(self) -> None:
        if not self._canvas.has_image():
            return
        self.save_image_dialog(self._canvas.render_flattened())

    def save_image_dialog(self, img: QImage) -> None:
        cfg = load_config()
        default_path = default_screenshot_filename(cfg.get("auto_save_dir", str(Path.home() / "Pictures" / "Screenshots")))
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Snip",
            str(default_path),
            "PNG Image (*.png);;JPEG Image (*.jpg *.jpeg)",
        )
        if path:
            img.save(path)
            self._status_left.setText(f"Saved to {Path(path).name}")

    def _trigger_new(self) -> None:
        delay = int(self._delay_box.currentData() or 0)
        self.hide()
        QTimer.singleShot(180, lambda: self.newSnipRequested.emit(delay))

    def _on_delay_changed(self) -> None:
        self._cfg["delay_seconds"] = int(self._delay_box.currentData() or 0)
        save_config(self._cfg)

    def _show_settings_menu(self, anchor: QToolButton) -> None:
        self._cfg = load_config()
        menu = QMenu(self)

        def add_toggle(label: str, key: str) -> None:
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(bool(self._cfg.get(key, False)))
            act.toggled.connect(lambda val, k=key: self._toggle_cfg(k, val))
            menu.addAction(act)

        add_toggle("Show notification after snip", "show_toast")
        add_toggle("Open editor automatically after snip", "open_editor_after_snip")
        add_toggle("Auto-save snips to Pictures/Screenshots", "auto_save")
        add_toggle("Include mouse cursor in captures", "include_cursor")
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomRight()))

    def _toggle_cfg(self, key: str, value: bool) -> None:
        self._cfg[key] = value
        save_config(self._cfg)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and self._canvas.has_image():
            delta = event.angleDelta().y()
            factor = 1.12 if delta > 0 else 1.0 / 1.12
            self._canvas.set_zoom(self._canvas._zoom * factor)
            event.accept()
            return
        super().wheelEvent(event)
