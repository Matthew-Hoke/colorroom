"""Visual color pickers (launch plan R11, Opus 5.5, 2026-11-25).

`SwatchCombo` is a QComboBox, so code and tests use the usual calls (`addItem`, `findData`,
`setCurrentIndex`, `currentData`, `currentText`, `currentIndexChanged`). Only the look changes:

* closed, it shows a swatch, the label and the full HEX, never cut short;
* open, it is a grid of big swatches grouped in sections ("Follow", "Roles", "Palette colors"),
  with the current choice shown first, at the top, so the person sees at once which color plays
  that part, and picks by looking at colors instead of reading codes.

Every item can carry a color (`COLOR_ROLE`), a section (`SECTION_ROLE`) and a short note under
its label (`HINT_ROLE`); `add_choice` sets them in one call.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from . import theme

COLOR_ROLE = Qt.ItemDataRole.UserRole + 1
SECTION_ROLE = Qt.ItemDataRole.UserRole + 2
HINT_ROLE = Qt.ItemDataRole.UserRole + 3
COLUMNS = 5


def _border() -> QColor:
    return QColor(33, 29, 38, 60)


class SwatchCombo(QComboBox):
    """A dropdown of colors that looks like one: swatch, label, full HEX; opens as a swatch grid."""

    picked = Signal(int)  # the person chose an item in the grid (also emits `activated`)

    def __init__(self, parent: Optional[QWidget] = None, show_hex: bool = True) -> None:
        super().__init__(parent)
        self.show_hex = show_hex
        self._popup: Optional[_SwatchPopup] = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # -- items

    def add_choice(self, text: str, data, color: Optional[str] = None, section: str = "", hint: str = "") -> None:
        self.addItem(text, data)
        index = self.count() - 1
        self.setItemData(index, color, COLOR_ROLE)
        self.setItemData(index, section, SECTION_ROLE)
        self.setItemData(index, hint, HINT_ROLE)
        self.updateGeometry()

    def item_color(self, index: int) -> Optional[str]:
        return self.itemData(index, COLOR_ROLE) if 0 <= index < self.count() else None

    def current_color(self) -> Optional[str]:
        return self.item_color(self.currentIndex())

    # -- size and painting

    def _parts(self, index: int) -> tuple[str, str]:
        text = self.itemText(index) if 0 <= index < self.count() else ""
        color = self.item_color(index) or ""
        hexed = color if self.show_hex and color and color.upper() != text.upper() else ""
        return text, hexed

    def sizeHint(self) -> QSize:
        base = super().sizeHint()
        label_metrics = QFontMetrics(self.font())
        mono = QFontMetrics(theme.mono_font(9))
        widest = 0
        for index in range(self.count()):
            text, hexed = self._parts(index)
            widest = max(widest, label_metrics.horizontalAdvance(text) + (mono.horizontalAdvance(hexed) + 8 if hexed else 0))
        return QSize(max(base.width(), 12 + 16 + 8 + widest + 34), max(base.height(), 30))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentText = ""
        option.currentIcon = QIcon()
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        field = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        x = field.left() + 4
        color = self.current_color()
        if color:
            swatch = QRectF(x, field.center().y() - 7, 16, 16)
            painter.setPen(QPen(_border(), 1))
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(swatch, 4, 4)
            x += 16 + 7
        text, hexed = self._parts(self.currentIndex())
        enabled = self.isEnabled()
        painter.setFont(self.font())
        painter.setPen(QColor(theme.INK if enabled else theme.DISABLED))
        width = QFontMetrics(self.font()).horizontalAdvance(text)
        painter.drawText(QRect(x, field.top(), width + 2, field.height()), Qt.AlignmentFlag.AlignVCenter, text)
        x += width + 8
        if hexed:
            painter.setFont(theme.mono_font(9))
            painter.setPen(QColor(theme.MUTED if enabled else theme.DISABLED))
            painter.drawText(QRect(x, field.top(), max(0, field.right() - x), field.height()), Qt.AlignmentFlag.AlignVCenter, hexed)

    # -- the grid

    def showPopup(self) -> None:
        if not self.isEnabled() or not self.count():
            return
        if self._popup is not None:  # an older grid: hidden now, deleted by Qt later
            self._popup.hide()
            self._popup.deleteLater()
        self._popup = _SwatchPopup(self)
        self._popup.place()
        self._popup.show()
        self._popup.focus_current()

    def hidePopup(self) -> None:
        if self._popup is not None:
            self._popup.hide()
        super().hidePopup()

    def choose(self, index: int) -> None:
        """Pick an item as the person would in the grid."""
        if 0 <= index < self.count():
            self.setCurrentIndex(index)
            self.activated.emit(index)
            self.picked.emit(index)
        if self._popup is not None:
            self._popup.hide()

    def popup_widget(self) -> Optional["_SwatchPopup"]:
        return self._popup if self._popup is not None and self._popup.isVisible() else None


class _Tile(QAbstractButton):
    """One choice in the grid: a big block of its color, its label, its HEX."""

    WIDTH, HEIGHT = 78, 76

    def __init__(self, text: str, color: Optional[str], hint: str, current: bool, parent: QWidget) -> None:
        super().__init__(parent)
        self.label, self.color, self.hint, self.current = text, color, hint, current
        self._inside = False
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        tip = text if not color or color.upper() == text.upper() else f"{text}  {color}"
        self.setToolTip(f"{tip}\n{hint}" if hint else tip)
        self.setAccessibleName(tip)

    def enterEvent(self, event) -> None:
        self._inside = True
        self.update()

    def leaveEvent(self, event) -> None:
        self._inside = False
        self.update()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        active = self._inside or self.hasFocus()
        outline = QPainterPath()
        outline.addRoundedRect(rect, 8, 8)
        painter.fillPath(outline, QColor(theme.TINT if self.current or active else theme.WHITE))
        block = QRectF(rect.left() + 5, rect.top() + 5, rect.width() - 10, 34)
        painter.setPen(QPen(_border(), 1))
        if self.color:
            painter.setBrush(QColor(self.color))
        else:
            painter.setBrush(theme.checker_brush(6))
        painter.drawRoundedRect(block, 5, 5)
        painter.setPen(QPen(QColor(theme.ACCENT if self.current or active else theme.LINE), 2 if self.current else 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(outline)
        painter.setFont(theme.small_font(8))
        painter.setPen(QColor(theme.ACCENT if self.current else theme.INK))
        metrics = QFontMetrics(painter.font())
        label = metrics.elidedText(self.label, Qt.TextElideMode.ElideRight, int(rect.width()) - 6)
        painter.drawText(QRectF(rect.left(), block.bottom() + 2, rect.width(), 15), Qt.AlignmentFlag.AlignCenter, label)
        if self.color and self.color.upper() != self.label.upper():
            painter.setFont(theme.mono_font(7.5))
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(QRectF(rect.left(), block.bottom() + 16, rect.width(), 14), Qt.AlignmentFlag.AlignCenter, self.color)


class _SwatchPopup(QFrame):
    """The open state of a `SwatchCombo`: "Now" at the top, then each section's tiles."""

    def __init__(self, combo: SwatchCombo) -> None:
        super().__init__(combo, Qt.WindowType.Popup)
        self.combo = combo
        self.tiles: list[_Tile] = []
        self.setObjectName("swatchPopup")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 12)
        box.setSpacing(6)
        current = combo.currentIndex()
        # Now: the current choice, first and large.
        now = QHBoxLayout()
        now.setSpacing(10)
        title = QLabel("Now")
        title.setProperty("fieldLabel", True)
        now.addWidget(title)
        swatch = _NowSwatch(combo.item_color(current))
        now.addWidget(swatch)
        text = combo.itemText(current) if current >= 0 else ""
        color = combo.item_color(current) or ""
        hexed = color if color and color.upper() != text.upper() else ""  # the HEX, always, up here
        words = QLabel(f"<b>{text}</b>" + (f"&nbsp;&nbsp;<span style='font-family:Consolas,monospace'>{hexed}</span>" if hexed else ""))
        now.addWidget(words, 1)
        box.addLayout(now)
        sections: dict[str, list[int]] = {}
        for index in range(combo.count()):
            sections.setdefault(str(combo.itemData(index, SECTION_ROLE) or ""), []).append(index)
        for section, indexes in sections.items():
            if section:
                heading = QLabel(section)
                heading.setProperty("fieldLabel", True)
                box.addWidget(heading)
            grid = QGridLayout()
            grid.setHorizontalSpacing(6)
            grid.setVerticalSpacing(6)
            for position, index in enumerate(indexes):
                tile = _Tile(
                    combo.itemText(index), combo.item_color(index), str(combo.itemData(index, HINT_ROLE) or ""), index == current, self
                )
                tile.clicked.connect(lambda _=False, i=index: combo.choose(i))
                tile.setProperty("index", index)
                grid.addWidget(tile, *divmod(position, COLUMNS), Qt.AlignmentFlag.AlignLeft)
                self.tiles.append(tile)
            grid.setColumnStretch(COLUMNS, 1)  # tiles line up on the left, in every section
            box.addLayout(grid)

    def focus_current(self) -> None:
        for tile in self.tiles:
            if tile.current:
                tile.setFocus()
                return
        if self.tiles:
            self.tiles[0].setFocus()

    def tile_for(self, data) -> Optional[_Tile]:
        for tile in self.tiles:
            if self.combo.itemData(int(tile.property("index"))) == data:
                return tile
        return None

    def place(self) -> None:
        """Below the combo, kept on the screen."""
        self.adjustSize()
        spot = self.combo.mapToGlobal(QPoint(0, self.combo.height() + 2))
        screen = QGuiApplication.screenAt(spot) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            x = min(max(area.left(), spot.x()), area.right() - self.width())
            y = spot.y() if spot.y() + self.height() <= area.bottom() else self.combo.mapToGlobal(QPoint(0, 0)).y() - self.height() - 2
            spot = QPoint(x, max(area.top(), y))
        self.move(spot)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.LINE), 1))
        painter.setBrush(QColor(theme.WHITE))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)



class _NowSwatch(QWidget):
    def __init__(self, color: Optional[str], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.color = color
        self.setFixedSize(40, 26)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(_border(), 1))
        painter.setBrush(QColor(self.color) if self.color else theme.checker_brush(6))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)


class CopyHex(QLabel):
    """A HEX code that copies itself when clicked (R12). `copied` carries the message to show."""

    copied = Signal(str)

    def __init__(self, color: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(color, parent)
        self.setFont(theme.mono_font(9))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to copy")

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(f"{text}\nClick to copy" if text else "")
        self.setAccessibleName(f"{text}, click to copy" if text else "")

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.text() and self.rect().contains(event.position().toPoint()):
            QGuiApplication.clipboard().setText(self.text())
            self.copied.emit(f"{self.text()} copied")
        super().mouseReleaseEvent(event)


class PaletteBar(QWidget):
    """The palette at hand, under every tab (R12): click a swatch to copy its HEX, or copy all.

    The window decides which palette it shows (the one tried on Your project there, My palette
    elsewhere) with `set_palette`. `copied` carries the message for the window's toast."""

    copied = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        from PySide6.QtWidgets import QPushButton, QScrollArea

        from .widgets import Chip

        super().__init__(parent)
        self._chip_class = Chip
        self.colors: list[str] = []
        self.chips: list = []
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 2, 14, 0)
        row.setSpacing(8)
        self.title = QLabel("Palette")
        self.title.setProperty("fieldLabel", True)
        self.title.setToolTip("The palette you are working with. Click a color to copy its HEX code.")
        row.addWidget(self.title)
        # One row, never taller: a long palette scrolls sideways instead of taking room from the artwork.
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setFixedHeight(42)
        self.area = QWidget()
        self.area.setAutoFillBackground(False)
        self.strip = QHBoxLayout(self.area)
        self.strip.setContentsMargins(0, 2, 0, 2)
        self.strip.setSpacing(5)
        self.strip.addStretch(1)
        self.scroll.setWidget(self.area)
        self.scroll.viewport().setAutoFillBackground(False)
        row.addWidget(self.scroll, 1)
        self.copy_all = QPushButton("Copy all")
        self.copy_all.setProperty("link", True)
        self.copy_all.setToolTip("Copy every HEX code of this palette, one per line")
        self.copy_all.clicked.connect(self.copy_everything)
        row.addWidget(self.copy_all)

    def set_palette(self, colors, label: str = "") -> None:
        colors = [str(color).upper() for color in colors]
        if colors == self.colors and self.title.text() == (label or "Palette"):
            return
        self.colors = colors
        self.title.setText(label or "Palette")
        for chip in self.chips:
            chip.hide()
            chip.deleteLater()
        self.chips = []
        for color in colors:
            chip = self._chip_class(color, color)
            chip.setToolTip(f"{color}\nClick to copy")
            chip.setAccessibleName(f"{color}, click to copy")
            chip.clicked.connect(lambda _=False, c=color: self.copy(c))
            self.strip.insertWidget(self.strip.count() - 1, chip)
            self.chips.append(chip)
        self.copy_all.setEnabled(bool(colors))
        self.setVisible(bool(colors))

    def copy(self, color: str) -> None:
        QGuiApplication.clipboard().setText(color)
        self.copied.emit(f"{color} copied")

    def copy_everything(self) -> None:
        if self.colors:
            QGuiApplication.clipboard().setText("\n".join(self.colors))
            self.copied.emit(f"{len(self.colors)} HEX codes copied")


class ClickBlock(QWidget):
    """A color block that can be clicked (the "becomes" swatch opens its row's picker)."""

    clicked = Signal()

    def __init__(self, size: int = 22, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._color: Optional[str] = None
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_color(self, color: Optional[str]) -> None:
        self._color = color
        self.update()

    def color(self) -> Optional[str]:
        return self._color

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(_border(), 1))
        painter.setBrush(QColor(self._color) if self._color else QColor(theme.PANEL_TINT))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)
