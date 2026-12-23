"""Faithful Windows 11 Fluent Dark capture overlay (Rectangle, Freeform, Window, Fullscreen)."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
)
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QPushButton,
    QWidget,
)

from .capture import CaptureResult, WindowBox
from .icons import make_icon

MODES = ("rectangle", "freeform", "window", "fullscreen")


class _ModeButton(QPushButton):
    """Windows 11 Fluent top-bar icon button with bottom accent indicator pill."""

    def __init__(self, icon_name: str, tooltip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._active = False
        self._hovered = False
        self._is_close = icon_name == "close"
        self.setIcon(make_icon(icon_name, "#f3f3f3", 20))
        self.setIconSize(QSize(20, 20))
        self.setFixedSize(42, 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip(tooltip)
        self.setFlat(True)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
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

        if self._is_close and self._hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#c42b1c"))
            p.drawRoundedRect(r, 6, 6)
        elif self._active:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 28 if not self._hovered else 38))
            p.drawRoundedRect(r, 6, 6)
            # Authentic Windows 11 Fluent blue bottom indicator pill
            pill = QRectF((self.width() - 16) / 2.0, self.height() - 4.5, 16.0, 2.8)
            p.setBrush(QColor("#60cdff"))
            p.drawRoundedRect(pill, 1.4, 1.4)
        elif self._hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 20))
            p.drawRoundedRect(r, 6, 6)

        p.end()
        super().paintEvent(event)


class _CaptureBar(QFrame):
    """Floating centered Windows 11 dark Fluent capture toolbar."""

    modeSelected = pyqtSignal(str)
    closeRequested = pyqtSignal()

    def __init__(self, initial_mode: str = "rectangle", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CaptureBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            """
            #CaptureBar {
                background-color: rgba(32, 32, 32, 240);
                border: 1px solid rgba(255, 255, 255, 32);
                border-radius: 10px;
            }
            """
        )

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 150))
        self.setGraphicsEffect(shadow)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(7, 5, 7, 5)
        layout.setSpacing(3)

        self._buttons: dict[str, _ModeButton] = {}
        specs = [
            ("rectangle", "Rectangle mode (1)"),
            ("freeform", "Freeform mode (2)"),
            ("window", "Window mode (3)"),
            ("fullscreen", "Full-screen mode (4)"),
        ]
        for key, tip in specs:
            btn = _ModeButton(key, tip, self)
            btn.clicked.connect(lambda _=False, m=key: self.modeSelected.emit(m))
            layout.addWidget(btn)
            self._buttons[key] = btn

        # Subtle vertical divider (Windows 11 capture bar separator)
        div = QFrame(self)
        div.setFixedSize(1, 22)
        div.setStyleSheet("background-color: rgba(255, 255, 255, 34); border: none;")
        layout.addSpacing(3)
        layout.addWidget(div)
        layout.addSpacing(3)

        close_btn = _ModeButton("close", "Close (Esc)", self)
        close_btn.clicked.connect(self.closeRequested.emit)
        layout.addWidget(close_btn)

        self.set_mode(initial_mode)
        self.adjustSize()

    def set_mode(self, mode: str) -> None:
        for k, btn in self._buttons.items():
            btn.set_active(k == mode)


class SnipOverlay(QWidget):
    """Fullscreen frozen-screen snipping overlay faithful to Windows 11 Win+Shift+S."""

    captured = pyqtSignal(QImage)
    cancelled = pyqtSignal()

    def __init__(
        self,
        capture: CaptureResult,
        windows: list[WindowBox],
        initial_mode: str = "rectangle",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._capture = capture
        self._windows = windows
        self._mode = initial_mode if initial_mode in MODES else "rectangle"

        self._dragging = False
        self._start_pt = QPointF()
        self._current_pt = QPointF()
        self._freeform_pts: list[QPointF] = []
        self._hovered_win: WindowBox | None = None
        self._bar_faded = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.BypassWindowManagerHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

        screen = QGuiApplication.primaryScreen()
        geom = screen.geometry() if screen else QRect(0, 0, capture.width, capture.height)
        self.setGeometry(geom)

        self._bar = _CaptureBar(initial_mode=self._mode, parent=self)
        self._bar.modeSelected.connect(self._on_mode_selected)
        self._bar.closeRequested.connect(self._cancel)
        self._position_bar()

        if self._mode == "window":
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _position_bar(self) -> None:
        self._bar.adjustSize()
        x = (self.width() - self._bar.width()) // 2
        self._bar.move(max(8, x), 14)
        self._bar.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_bar()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._position_bar()
        self.activateWindow()
        self.raise_()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        if self._mode == "window":
            self._update_hovered_window(self.mapFromGlobal(QCursor.pos()))

    def _on_mode_selected(self, mode: str) -> None:
        if mode == "fullscreen":
            self._finish_fullscreen()
            return
        self._mode = mode
        self._dragging = False
        self._freeform_pts.clear()
        self._bar.set_mode(mode)
        if mode == "window":
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self._update_hovered_window(self.mapFromGlobal(QCursor.pos()))
        else:
            self._hovered_win = None
            self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()

    def _cancel(self) -> None:
        self.hide()
        self.cancelled.emit()
        self.close()

    def _finish_image(self, img: QImage) -> None:
        self.hide()
        self.captured.emit(img)
        self.close()

    def _finish_fullscreen(self) -> None:
        self._finish_image(self._capture.image.copy())

    def _scale_factors(self) -> tuple[float, float]:
        w = max(1, self.width())
        h = max(1, self.height())
        return self._capture.image.width() / float(w), self._capture.image.height() / float(h)

    def _current_rect_logical(self) -> QRectF:
        x1, y1 = self._start_pt.x(), self._start_pt.y()
        x2, y2 = self._current_pt.x(), self._current_pt.y()
        mods = QGuiApplication.keyboardModifiers()
        if mods & Qt.KeyboardModifier.ShiftModifier:
            dx = x2 - x1
            dy = y2 - y1
            side = max(abs(dx), abs(dy))
            x2 = x1 + (side if dx >= 0 else -side)
            y2 = y1 + (side if dy >= 0 else -side)
        rect = QRectF(QPointF(x1, y1), QPointF(x2, y2)).normalized()
        return rect.intersected(QRectF(0, 0, self.width(), self.height()))

    def _crop_logical_rect(self, logical_rect: QRectF) -> QImage | None:
        if logical_rect.width() < 2 or logical_rect.height() < 2:
            return None
        sx, sy = self._scale_factors()
        px_rect = QRect(
            int(round(logical_rect.left() * sx)),
            int(round(logical_rect.top() * sy)),
            max(1, int(round(logical_rect.width() * sx))),
            max(1, int(round(logical_rect.height() * sy))),
        ).intersected(self._capture.image.rect())
        if px_rect.width() < 2 or px_rect.height() < 2:
            return None
        return self._capture.image.copy(px_rect)

    def _crop_freeform(self) -> QImage | None:
        if len(self._freeform_pts) < 3:
            return None
        sx, sy = self._scale_factors()
        path = QPainterPath(QPointF(self._freeform_pts[0].x() * sx, self._freeform_pts[0].y() * sy))
        for pt in self._freeform_pts[1:]:
            path.lineTo(pt.x() * sx, pt.y() * sy)
        path.closeSubpath()

        bounds = path.boundingRect().toAlignedRect().intersected(self._capture.image.rect())
        if bounds.width() < 3 or bounds.height() < 3:
            return None

        out = QImage(bounds.size(), QImage.Format.Format_ARGB32)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        shifted = path.translated(-bounds.left(), -bounds.top())
        p.setClipPath(shifted)
        p.drawImage(-bounds.left(), -bounds.top(), self._capture.image)
        p.end()
        return out

    def _update_hovered_window(self, pos: QPointF | QPoint) -> None:
        px, py = int(pos.x()), int(pos.y())
        found = None
        for win in self._windows:
            if win.rect.contains(px, py):
                found = win
                break
        if found is not self._hovered_win:
            self._hovered_win = found
            self.update()

    def _set_bar_faded(self, faded: bool) -> None:
        if self._bar_faded == faded:
            return
        self._bar_faded = faded
        self._bar.setVisible(not faded)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        if key == Qt.Key.Key_Escape:
            self._cancel()
            return
        if key == Qt.Key.Key_1:
            self._on_mode_selected("rectangle")
            return
        if key == Qt.Key.Key_2:
            self._on_mode_selected("freeform")
            return
        if key == Qt.Key.Key_3:
            self._on_mode_selected("window")
            return
        if key == Qt.Key.Key_4:
            self._on_mode_selected("fullscreen")
            return
        if key == Qt.Key.Key_M and (mods & Qt.KeyboardModifier.AltModifier):
            idx = (MODES.index(self._mode) + 1) % 3  # cycle rect -> freeform -> window
            self._on_mode_selected(MODES[idx])
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self._mode == "window" and self._hovered_win is not None:
                img = self._crop_logical_rect(QRectF(self._hovered_win.rect))
                if img is not None:
                    self._finish_image(img)
                return
            self._finish_fullscreen()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            if self._dragging:
                # Right-click resets current drag cleanly without closing overlay
                self._dragging = False
                self._freeform_pts.clear()
                self._set_bar_faded(False)
                self.update()
            else:
                self._cancel()
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        pos = event.position()
        if self._bar.isVisible() and self._bar.geometry().contains(pos.toPoint()):
            return

        if self._mode == "window":
            self._update_hovered_window(pos)
            if self._hovered_win is not None:
                img = self._crop_logical_rect(QRectF(self._hovered_win.rect))
                if img is not None:
                    self._finish_image(img)
            else:
                self._finish_fullscreen()
            return

        if self._mode == "fullscreen":
            self._finish_fullscreen()
            return

        self._dragging = True
        self._start_pt = pos
        self._current_pt = pos
        if self._mode == "freeform":
            self._freeform_pts = [pos]
        if pos.y() < 86:
            self._set_bar_faded(True)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._mode == "window":
            self._update_hovered_window(pos)
            return
        if not self._dragging:
            return
        self._current_pt = pos
        if self._mode == "freeform":
            if not self._freeform_pts or (pos - self._freeform_pts[-1]).manhattanLength() >= 2.0:
                self._freeform_pts.append(pos)
        # Hide bar only if drag box overlaps top capture bar zone
        if self._mode == "rectangle":
            r = self._current_rect_logical()
            self._set_bar_faded(r.intersects(QRectF(self._bar.geometry().adjusted(-8, -8, 8, 8))))
        else:
            self._set_bar_faded(pos.y() < 80)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._dragging:
            return
        self._dragging = False
        self._current_pt = event.position()
        self._set_bar_faded(False)

        if self._mode == "rectangle":
            img = self._crop_logical_rect(self._current_rect_logical())
            if img is not None:
                self._finish_image(img)
                return
        elif self._mode == "freeform":
            img = self._crop_freeform()
            if img is not None:
                self._finish_image(img)
                return

        self._freeform_pts.clear()
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 1. Draw crisp 1:1 native frozen desktop across exact full widget rect
        #    (immune to pre-map Wayland integer DPR reporting on fractional scales).
        p.drawImage(self.rect(), self._capture.image)

        # 2. Build dim mask with un-dimmed cutout for active selection
        full_path = QPainterPath()
        full_path.addRect(QRectF(self.rect()))
        cutout: QPainterPath | None = None
        sel_rect: QRectF | None = None

        if self._mode == "rectangle" and self._dragging:
            sel_rect = self._current_rect_logical()
            if sel_rect.width() >= 1 and sel_rect.height() >= 1:
                cutout = QPainterPath()
                cutout.addRect(sel_rect)
        elif self._mode == "freeform" and self._dragging and len(self._freeform_pts) >= 2:
            cutout = QPainterPath(self._freeform_pts[0])
            for pt in self._freeform_pts[1:]:
                cutout.lineTo(pt)
            cutout.closeSubpath()
        elif self._mode == "window" and self._hovered_win is not None:
            sel_rect = QRectF(self._hovered_win.rect).intersected(QRectF(self.rect()))
            cutout = QPainterPath()
            cutout.addRoundedRect(sel_rect, 8, 8)

        dim_path = full_path.subtracted(cutout) if cutout is not None else full_path
        p.fillPath(dim_path, QColor(0, 0, 0, 112))

        # 3. Draw crisp Windows 11 selection outline & subtle dimensions pill
        if self._mode == "rectangle" and sel_rect is not None and sel_rect.width() >= 2 and sel_rect.height() >= 2:
            # Subtle dark outer hairline for high contrast on bright white pages
            p.setPen(QPen(QColor(0, 0, 0, 140), 2.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(sel_rect)
            # Crisp white selection frame (Windows 11 style)
            p.setPen(QPen(QColor(255, 255, 255, 240), 1.4))
            p.drawRect(sel_rect)

            # Compact physical-pixel dimensions pill
            sx, sy = self._scale_factors()
            pw = max(1, int(round(sel_rect.width() * sx)))
            ph = max(1, int(round(sel_rect.height() * sy)))
            self._draw_badge(p, f"{pw} × {ph}", sel_rect)

        elif self._mode == "freeform" and cutout is not None:
            p.setPen(QPen(QColor(96, 205, 255, 160), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(cutout)
            p.setPen(QPen(QColor(255, 255, 255, 245), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(cutout)

        elif self._mode == "window" and sel_rect is not None and self._hovered_win is not None:
            p.setPen(QPen(QColor("#60cdff"), 2.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(sel_rect.adjusted(1, 1, -1, -1), 8, 8)
            title = self._hovered_win.title
            if len(title) > 48:
                title = title[:47] + "…"
            self._draw_window_label(p, title, sel_rect)

        p.end()

    def _draw_badge(self, p: QPainter, text: str, anchor_rect: QRectF) -> None:
        font = QFont("Noto Sans", 9)
        font.setWeight(QFont.Weight.Medium)
        p.setFont(font)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        th = fm.height()
        bw, bh = tw + 14, th + 8
        bx = anchor_rect.right() - bw
        by = anchor_rect.bottom() + 8
        if by + bh > self.height() - 8:
            by = anchor_rect.bottom() - bh - 8
        if bx < 8:
            bx = anchor_rect.left()
        badge = QRectF(bx, by, bw, bh)
        p.setPen(QPen(QColor(255, 255, 255, 32), 1.0))
        p.setBrush(QColor(28, 28, 28, 232))
        p.drawRoundedRect(badge, 6, 6)
        p.setPen(QColor("#f3f3f3"))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_window_label(self, p: QPainter, text: str, win_rect: QRectF) -> None:
        font = QFont("Noto Sans", 9)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        fm = QFontMetrics(font)
        bw = fm.horizontalAdvance(text) + 18
        bh = fm.height() + 10
        bx = max(12.0, min(self.width() - bw - 12.0, win_rect.left() + 12.0))
        by = max(72.0, win_rect.top() + 12.0)
        badge = QRectF(bx, by, bw, bh)
        p.setPen(QPen(QColor(96, 205, 255, 160), 1.0))
        p.setBrush(QColor(28, 28, 28, 235))
        p.drawRoundedRect(badge, 7, 7)
        p.setPen(QColor("#f3f3f3"))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
