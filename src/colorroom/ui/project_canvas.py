"""Your project: the picture (drag a box to leave an area alone) and the empty state.

Split out of `project_tab.py` by Fable 5.2 (2026-11-26, launch plan L2A) so each file stays
readable.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core import project as rules
from ..core import project_file
from . import theme

UPLOAD_LIMIT = project_file.UPLOAD_LIMIT  # longest side of the picture worked on, in pixels


def _qimage(rgba: np.ndarray) -> QImage:
    pixels = np.ascontiguousarray(rgba)
    height, width = pixels.shape[:2]
    return QImage(pixels.data, width, height, 4 * width, QImage.Format.Format_RGBA8888).copy()


def _shrink(rgba: np.ndarray, limit: int = UPLOAD_LIMIT) -> np.ndarray:
    """The picture with its longest side at most `limit` pixels (smooth scaling)."""
    height, width = rgba.shape[:2]
    longest = max(width, height)
    if longest <= limit:
        return np.ascontiguousarray(rgba)
    image = QImage(np.ascontiguousarray(rgba).data, width, height, 4 * width, QImage.Format.Format_RGBA8888)
    image = image.scaled(
        max(1, round(width * limit / longest)),
        max(1, round(height * limit / longest)),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    ).convertToFormat(QImage.Format.Format_RGBA8888)
    buffer = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.sizeInBytes())
    return buffer.reshape(image.height(), image.bytesPerLine())[:, : image.width() * 4].reshape(image.height(), image.width(), 4).copy()


# ======================================================================================
# The artwork
# ======================================================================================


class ProjectCanvas(QWidget):
    """The open file, as large as fits. Dragging a box over it leaves that area alone."""

    boxDrawn = Signal(float, float, float, float)  # left, top, right, bottom as fractions

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._image: Optional[QImage] = None
        self._left_out: list = []
        self._drag_from: Optional[QPointF] = None
        self._drag_to: Optional[QPointF] = None
        self.show_left_out = True
        self.setMinimumSize(240, 160)  # small enough for a 1280 × 720 screen
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_picture(self, image: Optional[QImage]) -> None:
        self._image = image
        self.setCursor(Qt.CursorShape.CrossCursor if image is not None else Qt.CursorShape.ArrowCursor)
        self.update()

    def set_left_out(self, boxes) -> None:
        self._left_out = list(boxes)
        self.update()

    def picture_rect(self) -> QRectF:
        """Where the picture is drawn: as large as fits, centered, keeping its proportions."""
        if self._image is None or self._image.isNull():
            return QRectF()
        ratio = self._image.width() / max(1, self._image.height())
        room = QRectF(self.rect()).adjusted(10, 10, -10, -10)
        height = min(room.height(), room.width() / ratio)
        width = height * ratio
        return QRectF(room.x() + (room.width() - width) / 2, room.y() + (room.height() - height) / 2, width, height)

    def artwork_image(self) -> QImage:
        return self.grab(self.picture_rect().toAlignedRect()).toImage()

    def _inside(self, position: QPointF) -> QPointF:
        rect = self.picture_rect()
        return QPointF(min(rect.right(), max(rect.left(), position.x())), min(rect.bottom(), max(rect.top(), position.y())))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.picture_rect().contains(event.position()):
            self._drag_from = self._drag_to = self._inside(event.position())

    def mouseMoveEvent(self, event) -> None:
        if self._drag_from is not None:
            self._drag_to = self._inside(event.position())
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_from is None:
            return
        start, end = self._drag_from, self._inside(event.position())
        self._drag_from = self._drag_to = None
        rect = self.picture_rect()
        if rect.width() > 0 and abs(end.x() - start.x()) >= 8 and abs(end.y() - start.y()) >= 8:  # a drag, not a click
            left, right = sorted(((start.x() - rect.x()) / rect.width(), (end.x() - rect.x()) / rect.width()))
            top, bottom = sorted(((start.y() - rect.y()) / rect.height(), (end.y() - rect.y()) / rect.height()))
            self.boxDrawn.emit(left, top, right, bottom)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        stage = QPainterPath()
        stage.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        painter.fillPath(stage, QColor(theme.STAGE))
        rect = self.picture_rect()
        if rect.isEmpty():
            return
        painter.fillRect(rect, theme.checker_brush())
        painter.drawImage(rect, self._image)
        painter.setPen(QPen(QColor(128, 120, 140, 90), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5))
        painter.save()
        painter.setClipRect(rect)
        if self.show_left_out:
            for left, top, right, bottom in self._left_out:
                box = QRectF(rect.x() + left * rect.width(), rect.y() + top * rect.height(), (right - left) * rect.width(), (bottom - top) * rect.height())
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(0, 0, 0, 150), 3))
                painter.drawRect(box)
                painter.setPen(QPen(QColor("white"), 1.5, Qt.PenStyle.DashLine))
                painter.drawRect(box)
                whole = (right - left) * (bottom - top) >= rules.WHOLE_PICTURE
                if not whole and box.width() > 110 and box.height() > 30:  # no chip on a box over everything
                    tag = QRectF(box.x() + 6, box.y() + 6, 98, 20)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(20, 16, 28, 205))
                    painter.drawRoundedRect(tag, 5, 5)
                    painter.setFont(theme.small_font(8))
                    painter.setPen(QColor("white"))
                    painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, "Not recolored")
        if self._drag_from is not None and self._drag_to is not None:
            painter.setPen(QPen(QColor(theme.ACCENT), 2, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(90, 60, 176, 40))
            painter.drawRect(QRectF(self._drag_from, self._drag_to).normalized())
        painter.restore()


# ======================================================================================
# The empty state
# ======================================================================================


class DropZone(QFrame):
    """The dashed area of the empty state. The window passes dropped files to the page."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._active = False
        self.setMinimumHeight(150)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        layout.addStretch(1)
        self.label = QLabel("Drop a file here: PSD, AI, PDF, PNG, JPG")
        self.label.setProperty("strong", True)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.label)
        self.open_button = QPushButton("Open file…")
        self.open_button.setProperty("primary", True)
        self.open_button.setToolTip("Open a Photoshop, Illustrator, PDF or picture file from this computer (Ctrl+O)")
        layout.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)

    def set_active(self, active: bool) -> None:
        if active != self._active:
            self._active = active
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(theme.ACCENT if self._active else theme.ACCENT_SOFT), 1.6, Qt.PenStyle.DashLine))
        painter.setBrush(QColor(theme.TINT if self._active else theme.PANEL_TINT))
        painter.drawRoundedRect(frame, 14, 14)


def _steps_row() -> QWidget:
    """ "1 Open your file › 2 Try palettes on it › 3 Export the same file type"."""
    row = QWidget()
    box = QHBoxLayout(row)
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(8)
    box.addStretch(1)
    for number, text in enumerate(("Open your file", "Try palettes on it", "Export the same file type"), 1):
        if number > 1:
            arrow = QLabel("›")
            arrow.setProperty("small", True)
            box.addWidget(arrow)
        badge = QLabel(str(number))
        badge.setProperty("step", True)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(22, 22)
        box.addWidget(badge)
        box.addWidget(QLabel(text))
    box.addStretch(1)
    return row
