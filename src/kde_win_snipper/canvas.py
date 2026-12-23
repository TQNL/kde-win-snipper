"""High-efficiency vector annotation canvas with zero-copy CoW undo and tiled checkerboard brush."""

from __future__ import annotations

from dataclasses import dataclass, field
import math

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from .theme import ThemePalette
from .widgets import make_checker_brush


@dataclass(slots=True)
class StrokeItem:
    kind: str  # "pen", "highlighter", "arrow", "rect", "ellipse", "line"
    stroke_color: QColor  # alpha 0 means no outline
    fill_color: QColor  # alpha 0 means no fill (used for rect/ellipse)
    width: float
    points: list[QPointF]
    _cached_path: QPainterPath | None = field(default=None, init=False, repr=False)

    def append_point(self, pt: QPointF) -> None:
        self.points.append(pt)
        if self._cached_path is not None:
            self._cached_path.lineTo(pt)

    def polyline_path(self) -> QPainterPath:
        if self._cached_path is None:
            path = QPainterPath(self.points[0])
            for pt in self.points[1:]:
                path.lineTo(pt)
            self._cached_path = path
        return self._cached_path


def _dist_point_to_segment(pt: QPointF, a: QPointF, b: QPointF) -> float:
    dx, dy = b.x() - a.x(), b.y() - a.y()
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-6:
        return math.hypot(pt.x() - a.x(), pt.y() - a.y())
    t = max(0.0, min(1.0, ((pt.x() - a.x()) * dx + (pt.y() - a.y()) * dy) / seg_len_sq))
    return math.hypot(pt.x() - (a.x() + t * dx), pt.y() - (a.y() + t * dy))


class MarkupCanvas(QWidget):
    """High-DPI image + vector annotation canvas with CoW undo, tiled brush & accurate hit-testing."""

    historyChanged = pyqtSignal()
    contentMutated = pyqtSignal()
    zoomChanged = pyqtSignal(float)

    def __init__(self, pal: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pal = pal
        self._checker_brush = make_checker_brush(pal, tile=12)
        self._base_image: QImage | None = None
        self._strokes: list[StrokeItem] = []
        # Store QImage references directly (Qt CoW avoids copying 16 MiB per pen stroke!)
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
        self._checker_brush = make_checker_brush(pal, tile=12)
        self.update()

    def has_image(self) -> bool:
        return self._base_image is not None and not self._base_image.isNull()

    def image_size(self) -> QSize:
        return self._base_image.size() if self._base_image is not None else QSize(0, 0)

    def set_image(self, img: QImage) -> None:
        if img.format() not in (QImage.Format.Format_ARGB32_Premultiplied, QImage.Format.Format_ARGB32):
            img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self._base_image = img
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
        clamped = max(0.15, min(4.0, factor))
        if abs(clamped - self._zoom) < 1e-4 and self.has_image():
            expected_w = max(1, int(round(self._base_image.width() * clamped)))
            expected_h = max(1, int(round(self._base_image.height() * clamped)))
            if self.width() == expected_w and self.height() == expected_h:
                return
        self._zoom = clamped
        self._update_canvas_size()
        self.zoomChanged.emit(self._zoom)
        self.update()

    def fit_to_viewport(self, vp_size: QSize) -> None:
        if not self.has_image():
            return
        iw, ih = self._base_image.width(), self._base_image.height()
        if iw <= 0 or ih <= 0 or vp_size.width() <= 0 or vp_size.height() <= 0:
            return
        pad = 40
        avail_w = max(120, vp_size.width() - pad)
        avail_h = max(120, vp_size.height() - pad)
        self.set_zoom(min(avail_w / iw, avail_h / ih))

    def _update_canvas_size(self) -> None:
        if not self.has_image():
            self.setFixedSize(640, 420)
            return
        self.setFixedSize(
            max(1, int(round(self._base_image.width() * self._zoom))),
            max(1, int(round(self._base_image.height() * self._zoom))),
        )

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
        oc = QColor(outline_hex) if outline_hex else QColor(0, 0, 0, 0)
        if outline_hex:
            oc.setAlphaF(max(0.05, outline_opacity / 100.0))
        fc = QColor(fill_hex) if fill_hex else QColor(0, 0, 0, 0)
        if fill_hex:
            fc.setAlphaF(max(0.05, fill_opacity / 100.0))
        self._shape_outline = oc
        self._shape_fill = fc
        self._shape_size = float(outline_size)

        if self._selected_shape_idx is not None and 0 <= self._selected_shape_idx < len(self._strokes):
            s = self._strokes[self._selected_shape_idx]
            if (s.stroke_color != oc) or (s.fill_color != fc) or (abs(s.width - float(outline_size)) > 0.01):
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
        # Zero-copy CoW reference to _base_image (only apply_crop replaces _base_image with a new QImage)
        self._undo_stack.append((self._base_image, self._clone_strokes()))
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self.historyChanged.emit()

    def undo(self) -> None:
        if not self._undo_stack or self._base_image is None:
            return
        self._redo_stack.append((self._base_image, self._clone_strokes()))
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
        self._undo_stack.append((self._base_image, self._clone_strokes()))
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
        if not self._strokes:
            return self._base_image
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
            if len(s.points) == 1:
                p.drawPoint(s.points[0])
            else:
                p.drawPath(s.polyline_path())
        elif s.kind == "pen":
            pen = QPen(s.stroke_color, s.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            if len(s.points) == 1:
                p.drawPoint(s.points[0])
            else:
                p.drawPath(s.polyline_path())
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

    def _hit_stroke_geometry(self, s: StrokeItem, pt: QPointF, base_tol: float) -> bool:
        hit_r = base_tol + s.width * 0.55
        if s.kind in ("pen", "highlighter"):
            if len(s.points) == 1:
                return math.hypot(pt.x() - s.points[0].x(), pt.y() - s.points[0].y()) <= hit_r
            return any(_dist_point_to_segment(pt, s.points[i], s.points[i + 1]) <= hit_r for i in range(len(s.points) - 1))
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
            rx, ry = max(1.0, r.width() / 2.0), max(1.0, r.height() / 2.0)
            d = math.hypot((pt.x() - r.center().x()) / rx, (pt.y() - r.center().y()) / ry)
            if s.fill_color.alpha() > 0 and d <= 1.0:
                return True
            return abs(d - 1.0) * min(rx, ry) <= hit_r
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
        return "move" if (self._hit_stroke_geometry(s, pt, tol) or r.contains(pt)) else None

    def _find_shape_at(self, pt: QPointF) -> tuple[int, str] | None:
        if self._selected_shape_idx is not None and 0 <= self._selected_shape_idx < len(self._strokes):
            hit = self._shape_handle_hit(self._selected_shape_idx, pt)
            if hit is not None:
                return self._selected_shape_idx, hit
        base_tol = max(10.0, 12.0 / self._zoom)
        for i in range(len(self._strokes) - 1, -1, -1):
            s = self._strokes[i]
            if s.kind in ("rect", "ellipse", "line", "arrow") and self._hit_stroke_geometry(s, pt, base_tol):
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
                    self._active_stroke.append_point(pt)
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
            if s.kind in ("rect", "ellipse", "line", "arrow") and len(s.points) >= 2:
                if math.hypot(s.points[-1].x() - s.points[0].x(), s.points[-1].y() - s.points[0].y()) < 3.0:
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
        if not self.has_image():
            p.end()
            return

        # Single C++ tiled brush fill (replaces up to 28,000 Python fillRect calls per repaint!)
        p.fillRect(self.rect(), self._checker_brush)

        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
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
