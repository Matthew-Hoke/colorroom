"""The "Your project" tab: open your own design file, try palettes on it, export the same type.

Made by Opus 5.5 (2026-11-14), for Fable 5.2 to review.

The window opens on this tab. Before a file is open it shows the empty state (a drop zone,
Open file… and the sample). With a file open:

    header   file name and facts ...................................... Open another file
    left     Before | After ................................................. More v
             the artwork, as large as fits (drag a box over it to leave an area alone)
    right    (scrolls) the palette picker and its colors, Try another arrangement,
             Change which color plays each role…, Colors in your file (a role for each),
             the photos line and Change photos too; the export report card below it
    footer   contrast line, accuracy line .......................... [ Export as PSD… | v ]

The engine moved here from Previews > Your image: `designer.find_layers` splits the picture
into its main colors, each main color takes a palette role (or Keep), `designer.recolor`
draws the result, and `file_export.export_upload` writes the same file type at full size, in
a background task. The rules that are not window code live in `core/project.py`.

Plain methods for tests sit beside every dialog: `load_upload` (open a file now),
`export_file`, `export_swatches`, `save_preview`. `set_app_links` lets the design programs
(core/bridges) write the file instead; see `core.project.run_app_link` for the contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFontMetrics, QGuiApplication, QImage, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import designer, documents, file_export, tonemap
from ..core import palette_fit as fit
from ..core import project as rules
from ..core.designer import Library, Project
from ..core.exporters import save_palette
from ..core.index import ImageError
from ..core.loader import load_image
from ..core.sample import SAMPLE_NAME, sample_image
from ..logs import LOG
from . import theme
from .image_view import qimage_to_rgba
from .studio import RoleChooser, strip_icon
from .color_picker import ClickBlock, CopyHex, SwatchCombo
from .tasks import Task
from .widgets import Chip, ColorBlock, FlowArea, field_label, heading, refresh_style, small_label

EXACT_PAUSE = 500  # milliseconds without a change before the design program is asked for its picture
KEEP = "Keep"
SHADING = "Shading"  # the role menu's word for designer.BLEND
BY_TONE = "By tone"  # the role menu's word for palette_fit.TONE
UPLOAD_LIMIT = 1100  # longest side of the picture worked on, in pixels (exports use the full size)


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


@dataclass
class _Opened:
    """A file read in the background, ready to be shown."""

    path: str
    document: Optional[documents.Document]
    rgba: np.ndarray
    name: str
    known: Optional[list]
    facts: rules.FileFacts
    note: str = ""
    photos: Optional[np.ndarray] = None  # where the file's photos show, pixel by pixel (Photoshop)
    pictures: Optional[np.ndarray] = None  # where any pixel layer or smart object shows (Photoshop)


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


# ======================================================================================
# The tab
# ======================================================================================


class ProjectPage(QWidget):
    """The whole "Your project" tab. See the module docstring."""

    notify = Signal(str)  # a short confirmation for the window to show
    status = Signal(str, bool)  # a status-line message, and whether it is an error
    busy = Signal(bool)  # a file is being opened or saved in the background
    progress = Signal(float, str)  # how far that work is
    paletteRequested = Signal()  # the person wants to edit palettes on the My palette tab
    paletteShown = Signal()  # the palette being tried changed (the window's palette bar follows it)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        # Palettes to try
        self._project: Optional[Project] = None
        self._library: Optional[Library] = None
        self._ideas: list[rules.PaletteChoice] = []
        self._choices: list[rules.PaletteChoice] = []
        self._choice_key = ""
        self._colors: list[str] = []
        self._names: list[str] = []
        # The open file
        self._layers: Optional[designer.Layers] = None  # the picture, split into its main colors
        self._source: Optional[np.ndarray] = None  # the picture itself (RGBA, at most UPLOAD_LIMIT)
        self._before_image: Optional[QImage] = None
        self._known: Optional[list] = None  # where the file says its pictures are (None: it cannot tell)
        self._found: list = []  # photo areas found (from the file, or guessed from the pixels)
        self._manual: list = []  # boxes drawn by hand
        self._left_out: list = []  # every area left alone right now
        self._whole = False  # the photo areas found covered the whole picture and were dropped
        self._everything_left_out = False
        # Photos (launch plan R9): what happens to them, and where they are
        self._photo_mode = fit.DEFAULT_PHOTO_MODE
        self._doc_photos: Optional[np.ndarray] = None  # from the file, pixel by pixel (Photoshop)
        self._doc_pictures: Optional[np.ndarray] = None  # every pixel layer and smart object (Photoshop)
        self._photo_area: Optional[np.ndarray] = None  # the photos in the picture worked on (None: none)
        self._manual_mask: Optional[np.ndarray] = None
        self._extended: list[rules.PaletteChoice] = []  # palettes with colors added for this file (R8)
        self._needs_key: tuple = ()
        self._grey = False  # the Greyscale view (R10)
        self._document: Optional[documents.Document] = None
        self._jobs: list[str] = []  # for each main color: a role name, or "" to keep it
        self._upload_name = ""
        self._upload_path = ""  # "" when the picture did not come from a file
        self._upload_page = 0
        self._facts = rules.FileFacts("")
        self._before = False
        self._show_small = False
        # Background work and links
        self._export_tasks: dict[int, Task] = {}
        self._open_tasks: dict[int, Task] = {}
        self._task_id = 0
        self._latest_open = 0
        self._links: dict[str, Any] = {}
        self._link_ok: dict[str, bool] = {}
        # Asked before a design program is started and controlled: confirm_app(program, file name)
        # returns True to go ahead. None (tests) asks nothing.
        self.confirm_app = None
        # Preview = export (launch plan P1): the design program draws the picture of the result.
        # Asked before the first one: confirm_preview(program, file name); None (tests) asks nothing.
        self.confirm_preview: Optional[Callable[[str, str], bool]] = None
        self._preview_tasks: dict[int, Task] = {}
        self._exact_on = False  # the person asked for exact previews; stays on while the window is open
        self._exact_image: Optional[np.ndarray] = None  # the program's picture...
        self._exact_key: tuple = ()  # ...and the choices it shows (`_exact_wanted`)
        self._exact_running: tuple = ()  # the choices of the picture being drawn
        self._exact_failed: tuple = ()  # the choices the program could not draw (not asked again)
        self._exact_timer = QTimer(self)
        self._exact_timer.setSingleShot(True)
        self._exact_timer.setInterval(EXACT_PAUSE)
        self._exact_timer.timeout.connect(self._exact_due)
        self.last_report: Any = None
        self.last_dir = ""
        self._syncing = False
        self._shown_swatches: tuple = ()
        self.mapping_table: Optional[QWidget] = None
        self.map_combos: list[SwatchCombo] = []
        self._results: list[tuple[ClickBlock, CopyHex]] = []
        self._small_rows: list[list[QWidget]] = []
        self._build()
        self._show()

    # ----------------------------------------------------------------------------------
    # Construction
    # ----------------------------------------------------------------------------------

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        root.addWidget(self.stack)
        self._build_empty()
        self._build_work()
        QShortcut(QKeySequence("Ctrl+E"), self, self.export_primary, context=Qt.ShortcutContext.WindowShortcut)
        QShortcut(QKeySequence(Qt.Key.Key_Backslash), self, self.toggle_before_after, context=Qt.ShortcutContext.WindowShortcut)

    def _build_empty(self) -> None:
        self.empty_page = QWidget()
        outer = QVBoxLayout(self.empty_page)
        outer.setContentsMargins(16, 8, 16, 8)
        outer.addStretch(1)
        column = QWidget()
        column.setMaximumWidth(760)
        column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        box = QVBoxLayout(column)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(16)
        title = heading("Recolor your own design and get the same file back", 21)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setWordWrap(True)
        box.addWidget(title)
        self.drop_zone = DropZone()
        self.open_file_button = self.drop_zone.open_button
        box.addWidget(self.drop_zone)
        box.addWidget(_steps_row())
        promise = small_label("Photoshop files come back as Photoshop files, with every layer.")
        promise.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(promise)
        self.empty_message = QLabel()
        self.empty_message.setWordWrap(True)
        self.empty_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_message.setProperty("error", True)
        self.empty_message.hide()
        box.addWidget(self.empty_message)
        self.sample_button = QPushButton("No file handy? Try the sample")
        self.sample_button.setProperty("link", True)
        box.addWidget(self.sample_button, 0, Qt.AlignmentFlag.AlignHCenter)
        middle = QHBoxLayout()
        middle.addStretch(1)
        middle.addWidget(column, 10)
        middle.addStretch(1)
        outer.addLayout(middle)
        outer.addStretch(2)
        self.stack.addWidget(self.empty_page)
        self.open_file_button.clicked.connect(self.open_dialog)
        self.sample_button.clicked.connect(self.open_sample)

    def _build_work(self) -> None:
        self.work_page = QWidget()
        layout = QVBoxLayout(self.work_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # --- header: the file ----------------------------------------------------------
        header = QHBoxLayout()
        header.setSpacing(12)
        self.title_label = QLabel()
        self.title_label.setFont(theme.heading_font(15))
        self.facts_label = QLabel()
        self.facts_label.setProperty("small", True)
        header.addWidget(self.title_label, 0)
        header.addWidget(self.facts_label, 0)
        header.addStretch(1)
        self.page_label = field_label("Page")
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.setToolTip("Which page or artboard of the file to work on")
        self.open_another_button = QPushButton("Open another file")
        self.open_another_button.setProperty("link", True)
        self.open_another_button.setToolTip("Open a different design file (Ctrl+O)")
        for widget in (self.page_label, self.page_spin, self.open_another_button):
            header.addWidget(widget)
        layout.addLayout(header)

        # --- left: the artwork ---------------------------------------------------------
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(12)
        self.splitter.setChildrenCollapsible(False)
        art = QFrame()
        art.setObjectName("panel")
        art_box = QVBoxLayout(art)
        art_box.setContentsMargins(12, 10, 12, 12)
        art_box.setSpacing(8)
        tools = QHBoxLayout()
        tools.setSpacing(0)
        self.before_button = QPushButton("Before")
        self.after_button = QPushButton("After")
        self.grey_button = QPushButton("Greyscale")
        self.before_button.setProperty("segment", "left")
        self.after_button.setProperty("segment", "middle")
        self.grey_button.setProperty("segment", "right")
        self.view_group = QButtonGroup(self)
        self.view_group.setExclusive(True)
        for button in (self.before_button, self.after_button, self.grey_button):
            button.setCheckable(True)
            button.setToolTip("Compare with the original (\\ key). Your choices stay as they are.")
            self.view_group.addButton(button)
            tools.addWidget(button)
        self.grey_button.setToolTip(
            "Your design in gray, each color at its own lightness: vectors, text, gradients and shapes. "
            "Photos are left out. Export a greyscale copy from the Export menu."
        )
        self.after_button.setChecked(True)
        tools.addStretch(1)
        self.more_button = QPushButton("More  ▾")
        self.more_menu = QMenu(self.more_button)
        self.leave_area_action = self.more_menu.addAction("Leave an area alone")
        self.leave_area_action.setToolTip("Drag a box over the picture: what is inside keeps its colors")
        self.forget_boxes_action = self.more_menu.addAction("Forget my boxes")
        self.keep_all_action = self.more_menu.addAction("Keep every original color")
        self.suggest_action = self.more_menu.addAction("Suggest roles again")
        self.more_menu.addSeparator()
        self.copy_preview_action = self.more_menu.addAction("Copy preview")
        self.save_preview_action = self.more_menu.addAction("Save preview as PNG…")
        self.more_button.setMenu(self.more_menu)
        tools.addWidget(self.more_button)
        art_box.addLayout(tools)
        self.canvas = ProjectCanvas()
        art_box.addWidget(self.canvas, 1)
        self.splitter.addWidget(art)

        # --- right: palette and colors (scrolls) ----------------------------------------
        side = QFrame()
        side.setObjectName("panel")
        side_box = QVBoxLayout(side)
        side_box.setContentsMargins(4, 6, 4, 8)
        side_box.setSpacing(8)
        self.side_scroll = QScrollArea()
        self.side_scroll.setWidgetResizable(True)
        self.side_scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setAutoFillBackground(False)
        column = QVBoxLayout(content)
        column.setContentsMargins(10, 4, 10, 4)
        column.setSpacing(8)
        picker = QHBoxLayout()
        picker.setSpacing(8)
        picker.addWidget(field_label("Palette"))
        self.palette_combo = QComboBox()
        self.palette_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.palette_combo.setMinimumContentsLength(14)
        self.palette_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.palette_combo.setIconSize(QSize(64, 14))
        self.palette_combo.setToolTip("Your palettes, your Library, and ideas made from this file")
        picker.addWidget(self.palette_combo, 1)
        column.addLayout(picker)
        self.swatches = FlowArea(5)
        column.addWidget(self.swatches)
        self.needs_box = QFrame()
        self.needs_box.setObjectName("card")
        needs = QVBoxLayout(self.needs_box)
        needs.setContentsMargins(10, 8, 10, 8)
        needs.setSpacing(6)
        self.needs_label = small_label()
        needs.addWidget(self.needs_label)
        self.extras_holder = QVBoxLayout()
        self.extras_holder.setSpacing(6)
        needs.addLayout(self.extras_holder)
        self.extra_rows: list[QWidget] = []
        self.extra_buttons: list[QPushButton] = []
        self.needs_box.hide()
        column.addWidget(self.needs_box)
        links = FlowArea(4)
        self.role_chooser = RoleChooser(inline_buttons=False)
        self.swap_button = self.role_chooser.swap_button
        links.add(self.swap_button)
        self.roles_toggle = QPushButton("Change which color plays each role…")
        self.roles_toggle.setProperty("link", True)
        self.roles_toggle.setCheckable(True)
        links.add(self.roles_toggle)
        column.addWidget(links)
        self.role_chooser.setVisible(False)
        column.addWidget(self.role_chooser)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color: rgba(128, 120, 140, 70);")
        column.addWidget(line)
        self.mapping_box = QWidget()
        self.mapping_holder = QVBoxLayout(self.mapping_box)
        self.mapping_holder.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.mapping_box)
        self.small_toggle = QPushButton()
        self.small_toggle.setProperty("link", True)
        column.addWidget(self.small_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.photo_note = small_label()
        column.addWidget(self.photo_note)
        self.photo_row = QWidget()
        photos_row = QHBoxLayout(self.photo_row)
        photos_row.setContentsMargins(0, 0, 0, 0)
        photos_row.setSpacing(0)
        photos_row.addWidget(field_label("Photos"))
        photos_row.addSpacing(8)
        self.photo_group = QButtonGroup(self)
        self.photo_group.setExclusive(True)
        self.photo_buttons: dict[str, QPushButton] = {}
        for number, mode in enumerate(fit.PHOTO_MODES):
            button = QPushButton(fit.PHOTO_LABELS[mode])
            button.setCheckable(True)
            button.setProperty("segment", "left" if number == 0 else "right" if number == len(fit.PHOTO_MODES) - 1 else "middle")
            button.setToolTip(fit.PHOTO_TIPS[mode])
            button.setAccessibleName(f"Photos: {fit.PHOTO_LABELS[mode]}")
            self.photo_group.addButton(button)
            self.photo_buttons[mode] = button
            photos_row.addWidget(button)
            button.clicked.connect(lambda _=False, m=mode: self.set_photo_mode(m))
        photos_row.addStretch(1)
        self.photo_buttons[self._photo_mode].setChecked(True)
        column.addWidget(self.photo_row)
        column.addStretch(1)
        self.side_scroll.setWidget(content)
        side_box.addWidget(self.side_scroll, 1)
        self._build_report_card()
        side_box.addWidget(self.report_card)
        self.splitter.addWidget(side)
        art.setMinimumWidth(300)
        side.setMinimumWidth(380)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes([860, 430])
        layout.addWidget(self.splitter, 1)

        # --- footer: always visible -----------------------------------------------------
        footer = QFrame()
        footer.setObjectName("panel")
        footer_box = QHBoxLayout(footer)
        footer_box.setContentsMargins(16, 10, 12, 10)
        footer_box.setSpacing(12)
        lines = QVBoxLayout()
        lines.setSpacing(2)
        self.contrast_label = QLabel()
        self.contrast_label.setProperty("strong", True)
        self.accuracy_label = small_label(wrap=False)
        self.exact_button = QPushButton("Show exact preview")
        self.exact_button.setProperty("link", True)
        self.exact_button.setProperty("inline", True)  # as tall as the line of text it sits in
        self.exact_button.setToolTip(
            "Photoshop tries your colors on a temporary copy and sends back the picture, so the preview is "
            "what the export will be. Nothing is saved. After that it follows every change you make."
        )
        self.exact_button.setAccessibleName("Show exact preview, drawn by Photoshop")
        self.exact_button.hide()
        accuracy_row = QHBoxLayout()
        accuracy_row.setSpacing(10)
        accuracy_row.addWidget(self.accuracy_label)
        accuracy_row.addWidget(self.exact_button)
        accuracy_row.addStretch(1)
        lines.addWidget(self.contrast_label)
        lines.addLayout(accuracy_row)
        footer_box.addLayout(lines, 1)
        split = QHBoxLayout()
        split.setSpacing(0)
        self.export_button = QPushButton("Export…")
        self.export_button.setProperty("primary", True)
        self.export_button.setProperty("split", "main")
        self.export_arrow = QPushButton("▾")
        self.export_arrow.setProperty("split", "arrow")
        self.export_arrow.setToolTip("Other formats, and the palette as swatches")
        self.export_menu = QMenu(self.export_arrow)
        self.export_arrow.setMenu(self.export_menu)
        split.addWidget(self.export_button)
        split.addWidget(self.export_arrow)
        footer_box.addLayout(split)
        layout.addWidget(footer)
        self.footer = footer
        self.stack.addWidget(self.work_page)

        # --- wiring ---------------------------------------------------------------------
        self.open_another_button.clicked.connect(self.open_dialog)
        self.page_spin.valueChanged.connect(lambda value: self.show_page(value - 1))
        self.before_button.clicked.connect(lambda: self.set_before(True))
        self.after_button.clicked.connect(lambda: self.set_before(False))
        self.grey_button.clicked.connect(lambda: self.set_greyscale(True))
        self.leave_area_action.triggered.connect(self._explain_boxes)
        self.forget_boxes_action.triggered.connect(self.forget_boxes)
        self.keep_all_action.triggered.connect(self.keep_all)
        self.suggest_action.triggered.connect(self.suggest_jobs)
        self.copy_preview_action.triggered.connect(self.copy_preview)
        self.save_preview_action.triggered.connect(self.save_preview_dialog)
        self.canvas.boxDrawn.connect(lambda left, top, right, bottom: self.leave_out((left, top, right, bottom)))
        self.palette_combo.activated.connect(self._palette_picked)
        self.role_chooser.changed.connect(self._roles_changed)
        self.roles_toggle.toggled.connect(self._toggle_roles)
        self.small_toggle.clicked.connect(self._toggle_small)
        self.export_button.clicked.connect(self.export_primary)
        self.exact_button.clicked.connect(self.show_exact)

    def _build_report_card(self) -> None:
        self.report_card = QFrame()
        self.report_card.setObjectName("card")
        box = QVBoxLayout(self.report_card)
        box.setContentsMargins(14, 10, 14, 10)
        box.setSpacing(6)
        self.report_title = QLabel()
        self.report_title.setProperty("strong", True)
        self.report_title.setWordWrap(True)
        box.addWidget(self.report_title)
        self.report_summary = small_label()
        box.addWidget(self.report_summary)
        self.report_details_button = QPushButton("Show details")
        self.report_details_button.setProperty("link", True)
        self.report_details_button.setCheckable(True)
        box.addWidget(self.report_details_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.report_details = QLabel()
        self.report_details.setProperty("small", True)
        self.report_details.setWordWrap(True)
        self.report_details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.report_scroll = QScrollArea()
        self.report_scroll.setWidgetResizable(True)
        self.report_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.report_scroll.setWidget(self.report_details)
        self.report_scroll.setMaximumHeight(150)
        self.report_scroll.hide()
        box.addWidget(self.report_scroll)
        buttons = FlowArea(6)
        self.show_folder_button = QPushButton("Show in folder")
        self.copy_report_button = QPushButton("Copy report")
        self.report_done_button = QPushButton("Done")
        self.report_done_button.setProperty("link", True)
        for button in (self.show_folder_button, self.copy_report_button, self.report_done_button):
            buttons.add(button)
        box.addWidget(buttons)
        self.report_card.hide()
        self.report_details_button.toggled.connect(self._toggle_report_details)
        self.show_folder_button.clicked.connect(self.show_in_folder)
        self.copy_report_button.clicked.connect(self.copy_report)
        self.report_done_button.clicked.connect(self.hide_report)

    # ----------------------------------------------------------------------------------
    # Palettes to try
    # ----------------------------------------------------------------------------------

    def set_sources(self, project: Optional[Project], library: Optional[Library]) -> None:
        """The palettes of the My palette tab and the Library. Call again after they change."""
        self._project, self._library = project, library
        before = (tuple(self._colors), tuple(self._names))
        self._refresh_choices()
        if (tuple(self._colors), tuple(self._names)) != before:
            self._show()

    def _refresh_choices(self, new_picture: bool = False) -> None:
        """Rebuild the picker; keep the chosen palette, or start a new picture on the starter."""
        self._choices = rules.palette_choices(self._project, self._library, [*self._extended, *self._ideas])
        keys = {choice.key for choice in self._choices}
        current = self._choice()
        starter = (new_picture and (current is None or current.from_file)) or (self._choice_key not in keys and self._layers is not None)
        if starter:
            self._choice_key = rules.choose_starter(self._project, self._library, self._ideas)
        choice = self._choice()
        colors, names = (list(choice.colors), list(choice.names)) if choice is not None else ([], [])
        if (colors, names) != (self._colors, self._names):
            self._colors, self._names = colors, names
            self.role_chooser.set_palette(colors, names)
        if starter and choice is not None and choice.from_file:
            self.role_chooser.set_overrides(dict(choice.roles))  # each file color gets its own partner
        self._fill_picker()

    def _choice(self) -> Optional[rules.PaletteChoice]:
        return next((choice for choice in self._choices if choice.key == self._choice_key), None)

    def _fill_picker(self) -> None:
        self._syncing = True
        combo = self.palette_combo
        combo.clear()
        group = None
        for choice in self._choices:
            if choice.group != group:
                group = choice.group
                combo.addItem(group.upper(), None)
                combo.model().item(combo.count() - 1).setEnabled(False)
            combo.addItem(strip_icon(choice.colors), choice.label, choice.key)
        combo.setCurrentIndex(max(0, combo.findData(self._choice_key)))
        combo.setEnabled(bool(self._choices))
        self._syncing = False

    def _palette_picked(self, index: int) -> None:
        key = self.palette_combo.itemData(index)
        if not self._syncing and key:
            self.choose_palette(key)

    def palette_choices(self) -> list[rules.PaletteChoice]:
        return list(self._choices)

    def palette_key(self) -> str:
        return self._choice_key

    def palette_label(self) -> str:
        choice = self._choice()
        return choice.label if choice is not None else ""

    def palette_colors(self) -> list[str]:
        return list(self._colors)

    def choose_palette(self, key: str) -> bool:
        """Try another palette on the file. The roles chosen for its colors stay."""
        if not any(choice.key == key for choice in self._choices):
            return False
        self._choice_key = key
        self._refresh_choices()
        choice = self._choice()
        if choice is not None and choice.from_file:
            self.role_chooser.set_overrides(dict(choice.roles))
        self._show()
        return True

    # ----------------------------------------------------------------------------------
    # Roles: which palette color plays Background, Text, Primary...
    # ----------------------------------------------------------------------------------

    def roles(self) -> Optional[designer.Roles]:
        return self.role_chooser.roles()

    def set_role(self, name: str, color: Optional[str]) -> None:
        self.role_chooser.set_role(name, color)

    def overrides(self) -> dict[str, str]:
        return self.role_chooser.overrides()

    def clear_overrides(self) -> None:
        self.role_chooser.clear_overrides()

    def next_variant(self) -> None:
        self.role_chooser.next_variant()

    def _roles_changed(self) -> None:
        self._show()

    def _toggle_roles(self, open_: bool) -> None:
        self.role_chooser.setVisible(open_)
        self.roles_toggle.setText("Hide the roles" if open_ else "Change which color plays each role…")

    # ----------------------------------------------------------------------------------
    # The open file
    # ----------------------------------------------------------------------------------

    def has_upload(self) -> bool:
        return self._layers is not None

    def file_name(self) -> str:
        return self._upload_name

    def source_format(self) -> str:
        return rules.source_format(self._upload_path)

    def set_upload(self, rgba: Optional[np.ndarray], name: str = "", known: Optional[list] = None) -> None:
        """Work on a picture that is not a file (RGBA array); None empties the tab.

        `known` is where the picture's photos are (boxes as fractions), when that is known.
        """
        self.close_document()
        self._upload_path, self._upload_page = "", 0
        facts = rules.read_facts("", None, 0, rgba, name) if rgba is not None else rules.FileFacts("")
        self._set_picture(rgba, name, known, facts)

    def _set_picture(
        self, rgba: Optional[np.ndarray], name: str, known: Optional[list], facts: rules.FileFacts, photos=None, pictures=None
    ) -> None:
        self._manual = []
        self._jobs = []
        self._before = False
        self._grey = False
        self._exact_image, self._exact_key, self._exact_failed = None, (), ()
        self._facts = facts
        self._extended = []
        self.hide_report()
        if rgba is None:
            self._source, self._known, self._upload_name, self._found = None, None, "", []
            self._doc_photos = self._doc_pictures = None
            self._before_image = None
            self._ideas = []
            self._analyze()
            self._refresh_choices()
            return
        self._source = _shrink(rgba)
        self._known, self._upload_name = known, name
        self._doc_photos = fit.scaled_mask(photos, self._source.shape[:2]) if photos is not None else None
        self._doc_pictures = fit.scaled_mask(pictures, self._source.shape[:2]) if pictures is not None else None
        judged = self._document is not None and getattr(self._document, "photos_judged", False)
        self._found = designer.photo_boxes(self._source, known, judged=judged)
        self._before_image = _qimage(self._source)
        self.empty_message.hide()
        self._analyze(new_picture=True)

    def _analyze(self, new_picture: bool = False) -> None:
        """Find the main colors of the picture. Photos never take the color moves (they are kept,
        turned gray or toned, `set_photo_mode`), and neither do the boxes drawn by hand. When
        Photoshop writes the file, every pixel layer and smart object stays (`pictures_stay`)."""
        previous = dict(zip(self._layers.colors, self._jobs)) if self._layers is not None and not new_picture else {}
        if self._source is None:
            self._layers, self._jobs, self._left_out, self._whole, self._everything_left_out = None, [], [], False, False
            self._photo_area = self._manual_mask = None
        else:
            shape = self._source.shape[:2]
            manual = [tuple(box) for box in self._manual]
            boxes, self._whole = rules.leave_out(shape, self._found, manual, False, self._known)
            automatic = [box for box in boxes if box not in manual]
            self._manual_mask = designer.boxes_mask(shape, manual) if manual else None
            photo: Optional[np.ndarray]
            if self._layers_stay():
                # Exactly what Photoshop leaves alone, so no whole-picture guess.
                photo, self._whole, automatic = (self._doc_pictures.copy() if self._doc_pictures is not None else None), False, []
            elif self._doc_photos is not None:
                photo = self._doc_photos.copy()
                if float(photo.mean()) >= rules.WHOLE_PICTURE:
                    photo, self._whole, automatic = None, True, []
            else:
                photo = designer.boxes_mask(shape, automatic) if automatic else None
            if photo is not None and self._manual_mask is not None:
                photo &= ~self._manual_mask
            self._photo_area = photo if photo is not None and photo.any() else None
            self._left_out = manual + automatic
            mask = self._manual_mask
            if self._photo_area is not None:
                mask = self._photo_area if mask is None else (mask | self._photo_area)
            self._everything_left_out = mask is not None and bool(mask.all())
            self._layers = designer.find_layers(self._source, count=fit.MAIN_COLORS, exclude=mask)
            suggested = fit.suggest_jobs(self._layers, designer.assign_roles(["#FFFFFF", "#000000"]))
            if new_picture:
                self._jobs = suggested
                # Ideas from the file's color groups only: shading and specks follow their ends anyway.
                groups = sorted(fit.color_groups(self._layers)) or list(range(len(self._layers.colors)))
                self._ideas = rules.ideas_from_file([self._layers.colors[i] for i in groups], [suggested[i] for i in groups])
                self.role_chooser.set_variant(rules.starting_variant(self._layers.colors))
                self._refresh_choices(new_picture=True)
            else:
                jobs = []
                for color, guess in zip(self._layers.colors, suggested):
                    # Keep a choice already made for (nearly) the same color.
                    near = min(previous, key=lambda old: designer.oklab_distance(old, color), default=None)
                    jobs.append(previous[near] if near is not None and designer.oklab_distance(near, color) < 0.03 else guess)
                self._jobs = jobs
        self.canvas.set_left_out([tuple(box) for box in self._manual])
        self._needs_key = ()
        self._build_mapping()
        self._show()

    def close_document(self) -> None:
        if self._document is not None:
            self._document.close()
        self._document = None
        for link in {id(link): link for link in self._links.values()}.values():
            forget = getattr(link, "forget_previews", None)
            if callable(forget):
                try:
                    forget()  # the temporary copy the program drew exact previews on
                except Exception:  # noqa: BLE001 - tidying up must never stop a file from closing
                    LOG.warning("The temporary preview copy could not be deleted", exc_info=True)

    def show_page(self, page: int) -> None:
        """Work on another page or artboard of the open document."""
        document = self._document
        if document is None or not 0 <= page < document.page_count or self._syncing:
            return
        try:
            rgba = document.render(page, UPLOAD_LIMIT)
        except ImageError as error:
            self.status.emit(str(error), True)
            return
        label = document.name if document.page_count == 1 else f"{document.name}, {document.page_names[page]}"
        known = document.image_boxes(page) if document.kind != "Image" else None
        photos = document.photo_mask(page, rgba.shape[:2])
        pictures = document.picture_mask(page, rgba.shape[:2])
        self._upload_page = page
        self._set_picture(rgba, label, known, rules.read_facts(self._upload_path, document, page, rgba, document.name), photos, pictures)
        if document.note:
            self.status.emit(document.note, False)

    def _idml_readable(self) -> bool:
        link = self._links.get("idml")
        return link is not None and callable(getattr(link, "preview", None)) and self._link_ok.get("idml", False)

    def _read(self, path: str, progress=None, cancelled=None) -> _Opened:
        """Read a file (on any thread). Raises ImageError with a message for the person."""
        suffix = Path(path).suffix.lower()
        name = Path(path).name
        if suffix in (".indd", ".idml"):
            key = suffix[1:]
            link = self._links.get(key)
            preview = getattr(link, "preview", None)
            if link is not None and callable(preview) and self._link_ok.get(key, False):
                rgba = np.ascontiguousarray(preview(path, progress, cancelled), dtype=np.uint8)
                return _Opened(path, None, rgba, name, None, rules.FileFacts(name, int(rgba.shape[1]), int(rgba.shape[0])))
            raise ImageError(rules.indd_message(self._idml_readable()) if key == "indd" else rules.IDML_NOT_YET)
        if documents.is_document(path):
            document = documents.open_document(path)
            try:
                rgba = document.render(0, UPLOAD_LIMIT)
                known = document.image_boxes(0) if document.kind != "Image" else None
                facts = rules.read_facts(path, document, 0, rgba, name)
                if progress is not None:
                    progress(0.7, f"Finding the photos in {name}…")
                photos = document.photo_mask(0, rgba.shape[:2])
                pictures = document.picture_mask(0, rgba.shape[:2])
            except Exception:
                document.close()
                raise
            label = document.name if document.page_count == 1 else f"{document.name}, {document.page_names[0]}"
            return _Opened(path, document, rgba, label, known, facts, document.note, photos, pictures)
        loaded = load_image(path)
        return _Opened(path, None, loaded.rgba, loaded.name, None, rules.read_facts(path, None, 0, loaded.rgba, loaded.name))

    def _apply_opened(self, opened: _Opened) -> None:
        self.close_document()
        self._document = opened.document
        self._upload_path, self._upload_page = opened.path, 0
        self.last_dir = str(Path(opened.path).parent)
        self._syncing = True
        self.page_spin.setRange(1, opened.document.page_count if opened.document is not None else 1)
        self.page_spin.setValue(1)
        self._syncing = False
        self._set_picture(opened.rgba, opened.name, opened.known, opened.facts, opened.photos, opened.pictures)
        message = f"{Path(opened.path).name} is ready. Try palettes on it, then export."
        self.status.emit(f"{message} {opened.note}".strip(), False)

    def _open_failed_message(self, text: str) -> None:
        self.status.emit(text, True)
        if self._layers is None:
            self.empty_message.setText(text)
            self.empty_message.show()

    def load_upload(self, path) -> bool:
        """Open a design file or picture now (the plain method behind Open file…)."""
        try:
            opened = self._read(str(path))
        except ImageError as error:
            self._open_failed_message(str(error))
            return False
        self._apply_opened(opened)
        return True

    def open_file(self, path) -> None:
        """Open a file in the background; the window stays responsive. A newer open wins."""
        path = str(path)
        name = Path(path).name

        def work(progress, cancelled):
            progress(0.05, f"Opening {name}…")
            return self._read(path, progress, cancelled)

        task = self._start(work, self._opened, self._open_failed, self._open_tasks)
        self._latest_open = task.task_id
        self.status.emit(f"Opening {name}…", False)

    def _opened(self, task_id: int, opened) -> None:
        self._finish(task_id, self._open_tasks)
        if task_id != self._latest_open:
            if opened.document is not None:
                opened.document.close()  # an older open, replaced by a newer one
            return
        self._apply_opened(opened)

    def _open_failed(self, task_id: int, error) -> None:
        self._finish(task_id, self._open_tasks)
        if task_id != self._latest_open:
            return
        if error is None:
            self.status.emit("Cancelled.", False)
        elif isinstance(error, ImageError):
            self._open_failed_message(str(error))
        elif isinstance(error, MemoryError):
            self._open_failed_message("There was not enough memory to open this file.")
        else:
            self._open_failed_message(f"This file could not be opened: {error}")

    def open_patterns(self) -> str:
        extensions = list(rules.OPEN_EXTENSIONS) + [".indd"]
        if self._idml_readable():
            extensions.append(".idml")
        return " ".join(f"*{extension}" for extension in extensions)

    def open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open your design file",
            self.last_dir,
            f"Design files and pictures ({self.open_patterns()});;All files (*)",
        )
        if path:
            self.open_file(path)

    def open_sample(self) -> None:
        """The app's sample picture, for trying the tab without a file of your own."""
        self.set_upload(sample_image(), SAMPLE_NAME)
        self.status.emit("This is the sample. Open your own file whenever you are ready.", False)

    def paste(self) -> None:
        """A picture or a file from the clipboard."""
        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData()
        if mime is not None and mime.hasUrls():
            files = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
            if files:
                self.open_file(files[0])
                return
        if mime is not None and mime.hasImage():
            image = clipboard.image()
            if not image.isNull():
                self.set_upload(qimage_to_rgba(image), "Pasted image")
                return
        self.notify.emit("The clipboard has no picture or file.")

    def set_drop_active(self, active: bool) -> None:
        self.drop_zone.set_active(active)

    # ----------------------------------------------------------------------------------
    # Colors in your file
    # ----------------------------------------------------------------------------------

    def jobs(self) -> list[str]:
        return list(self._jobs)

    def set_job(self, position: int, job: str) -> None:
        """Choose what replaces one main color of the file: a role name, or "" to keep it."""
        if 0 <= position < len(self._jobs) and fit.is_job(job):
            self._jobs[position] = job.upper() if job.startswith("#") else job
            self._sync_combos()
            self._show()

    def suggest_jobs(self) -> None:
        if self._layers is not None:
            self._jobs = fit.suggest_jobs(self._layers, self.roles() or designer.assign_roles(["#FFFFFF", "#000000"]))
            self._sync_combos()
            self._show()

    def keep_all(self) -> None:
        """Keep every original color (the roles of the palette stay as they are)."""
        if self._layers is not None:
            self._jobs = [""] * len(self._jobs)
            self._sync_combos()
            self._show()

    def _sync_combos(self) -> None:
        self._syncing = True
        for combo, job in zip(self.map_combos, self._jobs):
            combo.setCurrentIndex(max(0, combo.findData(job if combo.findData(job) >= 0 else fit.TONE)))
        self._syncing = False

    def _tone_colors(self, table: dict) -> list:
        """For each file color, the palette color By tone would give it right now."""
        if self._layers is None:
            return []
        colors, shares = self._layers.colors, self._layers.shares
        result = []
        for position in range(len(self._jobs)):
            jobs = list(self._jobs)
            jobs[position] = fit.TONE
            result.append(fit.resolve_jobs(colors, shares, jobs, table, self._colors)[position] or None)
        return result

    def _fill_row(self, combo: SwatchCombo, position: int, targets: list, table: dict, tones: Optional[list] = None) -> None:
        """The choices of one file color, each with the color it gives right now."""
        assert self._layers is not None
        color = self._layers.colors[position]
        target = targets[position] if position < len(targets) else None
        job = self._jobs[position]
        blend = next((b for b in self._layers.blends if b.index == position), None)
        combo.blockSignals(True)
        combo.clear()
        combo.add_choice(KEEP, "", color, "Follow", hint="Stays as it is")
        if blend is not None:  # an in-between shade: it can follow the two colors at its ends
            combo.add_choice(SHADING, designer.BLEND, target if job == designer.BLEND and target else color, "Follow", hint="Stays between its two ends")
        tone = target if job == fit.TONE or (job.startswith("#") and job not in self._colors) else None
        if tone is None and tones is not None and position < len(tones):
            tone = tones[position]
        combo.add_choice(BY_TONE, fit.TONE, tone, "Follow", hint="A palette color as light or dark as this one")
        for name in designer.ROLE_NAMES:
            combo.add_choice(name, name, table.get(name), "Roles")
        for spot, value in enumerate(self._colors):
            label = self._names[spot] if spot < len(self._names) and self._names[spot] else value
            roles = [name for name in designer.ROLE_NAMES if table.get(name) == value]
            combo.add_choice(label, value, value, "Palette colors", hint=", ".join(roles))
        wanted = job if combo.findData(job) >= 0 else fit.TONE
        combo.setCurrentIndex(max(0, combo.findData(wanted)))
        combo.blockSignals(False)
        combo.update()

    def _build_mapping(self) -> None:
        if self.mapping_table is not None:
            self.mapping_table.hide()
            self.mapping_table.deleteLater()
        self.mapping_table = None
        self.map_combos, self._results, self._small_rows = [], [], []
        if self._layers is None:
            self.small_toggle.hide()
            return
        table = QWidget(self.mapping_box)
        grid = QGridLayout(table)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(5)
        grid.addWidget(field_label("Colors in your file"), 0, 0, 1, 4)
        becomes = field_label("becomes")
        grid.addWidget(becomes, 0, 4, 1, 3)
        mono = theme.mono_font(9)
        hex_width = QFontMetrics(mono).horizontalAdvance("#DDDDDD") + 4
        small = set(rules.small_details(self._layers.shares))
        self._syncing = True
        for position, color in enumerate(self._layers.colors):
            row = position + 1
            share = self._layers.shares[position]
            block = ColorBlock(22)
            block.set_color(color)
            covers = f"{color} covers {share * 100:.0f}% of the picture" if share >= 0.005 else f"{color} (a small detail)"
            block.setToolTip(covers)
            code = CopyHex(color)
            code.setMinimumWidth(hex_width)  # a HEX code is never cut short
            code.copied.connect(self.notify.emit)
            amount = QLabel(f"{share * 100:.0f}%" if share >= 0.005 else "<1%")
            amount.setProperty("small", True)
            amount.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            amount.setMinimumWidth(QFontMetrics(theme.small_font(9)).horizontalAdvance("100%") + 4)
            combo = SwatchCombo(show_hex=False)
            combo.setAccessibleName(f"What {color} becomes")
            blend = next((b for b in self._layers.blends if b.index == position), None)
            combo.setToolTip(
                f"What replaces {color}: a role, any palette color, or By tone (a palette color as light or dark). "
                "Keep leaves it as it is. You can also click the color on the right."
                + (
                    f" {color} is shading between {self._layers.colors[blend.low]} and {self._layers.colors[blend.high]}:"
                    " Shading keeps it between whatever those two become, so soft shading stays smooth."
                    if blend is not None
                    else ""
                )
            )
            combo.setMinimumWidth(112)
            combo.currentIndexChanged.connect(lambda _=0, p=position, c=combo: self._job_chosen(p, c))
            arrow = QLabel("→")
            arrow.setProperty("small", True)
            result = ClickBlock(22)
            result.setToolTip("Click to choose another palette color")
            result.clicked.connect(combo.showPopup)
            result_code = CopyHex()
            result_code.setMinimumWidth(hex_width)
            result_code.copied.connect(self.notify.emit)
            widgets = [block, code, amount, combo, arrow, result, result_code]
            for column, widget in enumerate(widgets):
                grid.addWidget(widget, row, column)
            if position in small:
                self._small_rows.append(widgets)
            self.map_combos.append(combo)
            self._results.append((result, result_code))
        grid.setColumnStretch(3, 1)
        roles = self.roles()
        table_of_roles = roles.as_dict() if roles is not None else {}
        targets = self.targets()
        tones = self._tone_colors(table_of_roles)
        for position, combo in enumerate(self.map_combos):
            self._fill_row(combo, position, targets, table_of_roles, tones)
        self._syncing = False
        self.mapping_holder.addWidget(table)
        self.mapping_table = table
        self._apply_small_rows()

    def _apply_small_rows(self) -> None:
        for widgets in self._small_rows:
            for widget in widgets:
                widget.setVisible(self._show_small)
        count = len(self._small_rows)
        self.small_toggle.setVisible(bool(count))
        detail = "small detail" if count == 1 else "small details"
        self.small_toggle.setText(f"Hide the {detail}" if self._show_small else f"+ {count} {detail}")

    def _toggle_small(self) -> None:
        self._show_small = not self._show_small
        self._apply_small_rows()

    def _job_chosen(self, position: int, combo: QComboBox) -> None:
        if not self._syncing and 0 <= position < len(self._jobs):
            self._jobs[position] = combo.currentData() or ""
            self._show()

    def resolved_jobs(self) -> list[str]:
        """The jobs with By tone worked out for the palette in use (a palette HEX each)."""
        if self._layers is None:
            return []
        roles = self.roles()
        table = roles.as_dict() if roles is not None else {}
        return fit.resolve_jobs(self._layers.colors, self._layers.shares, self._jobs, table, self._colors)

    def targets(self) -> list[Optional[str]]:
        """What each main color becomes (None keeps it)."""
        if self._layers is None:
            return []
        if self._everything_left_out:
            return [None] * len(self._layers.colors)
        roles = self.roles()
        table = roles.as_dict() if roles is not None else {}
        return designer.job_targets(self._layers.colors, self.resolved_jobs(), table, self._layers.blends)

    def recolored(self) -> Optional[np.ndarray]:
        """The picture as the export will be (RGBA), or None when no file is open: the color moves,
        then the photos kept, turned gray or toned. In the Greyscale view: the design in gray."""
        if self._layers is None:
            return None
        if self._grey:
            keep = self._photo_area
            if self._manual_mask is not None:
                keep = self._manual_mask if keep is None else (keep | self._manual_mask)
            return fit.greyscale_image(self._layers.rgba, keep)
        targets = self.targets()
        out = designer.recolor(self._layers, targets)
        mode = self.photo_mode()
        if self._photo_area is not None and mode != "keep":
            table = tonemap.Table(self._layers.colors, targets)
            out = fit.tone_photos(out, self._photo_area, mode, table.ramp if table.changes else None)
        return out

    # ----------------------------------------------------------------------------------
    # Photos and gray (launch plan R9, R10)
    # ----------------------------------------------------------------------------------

    def photo_mode(self) -> str:
        """What happens to the photos: always Keep when a design program writes the file."""
        return "keep" if self.pictures_stay() else self._photo_mode

    def pictures_stay(self) -> bool:
        """True when a design program writes the export (the user, 2026-11-25: "leave the
        pictures to Photoshop"). Photoshop changes only shapes, fills, strokes, effects, gradients
        and text colors; Illustrator and InDesign keep placed photos as they are. The preview
        then leaves the pictures alone the same way, and the Photos switch is hidden."""
        return self.app_link() is not None

    def _layers_stay(self) -> bool:
        """Photoshop writes the file: every pixel layer and smart object stays as it is."""
        return self.pictures_stay() and self.source_format() in ("psd", "psb")

    def set_photo_mode(self, mode: str) -> None:
        """Keep, Greyscale or Palette tones for the photos (`palette_fit.PHOTO_MODES`)."""
        if mode not in fit.PHOTO_MODES:
            return
        self._photo_mode = mode
        self.photo_buttons[mode].setChecked(True)
        self._show()

    def photo_area(self) -> Optional[np.ndarray]:
        """Where the photos are in the picture worked on (None: no photos)."""
        return None if self._photo_area is None else self._photo_area.copy()

    def showing_greyscale(self) -> bool:
        return self._grey

    def set_greyscale(self, on: bool) -> None:
        """Show the design in gray (True) or go back to the result (False). Nothing is changed."""
        self._grey = bool(on) and self._layers is not None
        if self._grey:
            self._before = False
        self._show()

    # ----------------------------------------------------------------------------------
    # Photo areas
    # ----------------------------------------------------------------------------------

    def left_out(self) -> list:
        """The areas that keep their colors (boxes as fractions of the picture)."""
        return list(self._left_out)

    def leave_out(self, box) -> None:
        """Leave an area alone: what dragging a box over the picture does."""
        if self._source is not None:
            self._manual.append(tuple(float(value) for value in box))
            self._analyze()

    def forget_boxes(self) -> None:
        if self._manual:
            self._manual = []
            self._analyze()

    def _explain_boxes(self) -> None:
        self.set_before(False)
        self.notify.emit("Drag a box over the picture. What is inside keeps its colors.")

    # ----------------------------------------------------------------------------------
    # Before and after
    # ----------------------------------------------------------------------------------

    def showing_before(self) -> bool:
        return self._before

    def set_before(self, before: bool) -> None:
        """Show the original (True) or the result (False). No choice is changed."""
        self._before = bool(before) and self._layers is not None
        self._grey = False
        self._show()

    def toggle_before_after(self) -> None:
        if self._layers is not None:
            self.set_before(not self._before)

    # ----------------------------------------------------------------------------------
    # Showing
    # ----------------------------------------------------------------------------------

    def _show(self) -> None:
        loaded = self._layers is not None
        self.stack.setCurrentWidget(self.work_page if loaded else self.empty_page)
        roles = self.roles()
        busy = bool(self._export_tasks)
        for action in (self.copy_preview_action, self.save_preview_action):
            action.setEnabled(loaded)
        self.forget_boxes_action.setEnabled(bool(self._manual))
        self.keep_all_action.setEnabled(loaded)
        self.suggest_action.setEnabled(loaded)
        self.leave_area_action.setEnabled(loaded)
        if not loaded:
            self.canvas.set_picture(None)
            self.export_button.setEnabled(False)
            self.export_arrow.setEnabled(False)
            return
        metrics = QFontMetrics(self.title_label.font())
        self.title_label.setText(metrics.elidedText(self._upload_name, Qt.TextElideMode.ElideMiddle, 460))
        self.title_label.setToolTip(self._upload_path or self._upload_name)
        self.facts_label.setText(self._facts.line())
        several = self._document is not None and self._document.page_count > 1
        self.page_label.setVisible(several)
        self.page_spin.setVisible(several)
        self.before_button.setChecked(self._before and not self._grey)
        self.after_button.setChecked(not self._before and not self._grey)
        self.grey_button.setChecked(self._grey)
        self.canvas.set_picture(self._before_image if self._before and not self._grey else _qimage(self.shown_pixels()))
        self._show_swatches()
        self._show_needs()
        self._show_results(roles)
        share = float(self._photo_area.mean()) if self._photo_area is not None else 0.0
        exact = self._doc_photos is not None or self._known is not None
        covered = self._manual_mask is not None and bool(self._manual_mask.all())
        if self.pictures_stay():
            program = rules.APP_NAMES.get(self.source_format(), "the design program")
            self.photo_note.setText(rules.pictures_line(share, program, len(self._manual), covered))
        else:
            self.photo_note.setText(rules.photos_line(share, self._photo_mode, exact, len(self._manual), self._whole, covered))
        self.photo_row.setVisible(self._layers is not None and not self.pictures_stay())
        for mode, button in self.photo_buttons.items():
            button.setChecked(mode == self._photo_mode)
        self.contrast_label.setText(rules.contrast_line(roles.text, roles.background) if roles is not None else "Choose a palette to see the contrast.")
        source, app = self.source_format(), self.app_found()
        state = self.exact_state()
        self.accuracy_label.setText(rules.accuracy_line(source, app, state))
        self.exact_button.setVisible(self.exact_possible() and not state and (not self._exact_on or self._exact_failed == self._exact_wanted()))
        if self._exact_on and self.exact_possible() and not self.exact_showing() and self._exact_failed != self._exact_wanted():
            self._exact_timer.start()  # asked once the choices have stopped changing
        self.export_button.setText(rules.export_label(source, app))
        self.export_button.setToolTip(self._export_tip(source, app))
        self.export_button.setEnabled(not busy and (app or source != "indd"))
        self.export_arrow.setEnabled(not busy)
        self._rebuild_export_menu(source, app)

    def _show_swatches(self) -> None:
        shown = (tuple(self._colors), tuple(self._names))
        if shown == self._shown_swatches:
            return
        self._shown_swatches = shown
        self.paletteShown.emit()
        self.swatches.clear()
        for position, color in enumerate(self._colors):
            name = self._names[position] if position < len(self._names) else ""
            chip = Chip(color, color)
            chip.setToolTip(f"{name}  {color}\nClick to copy" if name else f"{color}\nClick to copy")
            chip.clicked.connect(lambda _=False, c=color: self._copy_hex(c))
            self.swatches.add(chip)

    def _copy_hex(self, color: str) -> None:
        QGuiApplication.clipboard().setText(color)
        self.notify.emit(f"{color} copied")

    def _show_results(self, roles: Optional[designer.Roles]) -> None:
        targets = self.targets()
        table = roles.as_dict() if roles is not None else {}
        tones = self._tone_colors(table)
        self._syncing = True
        for position, combo in enumerate(self.map_combos):
            self._fill_row(combo, position, targets, table, tones)
        self._syncing = False
        for (block, code), color, target in zip(self._results, self._layers.colors, targets):
            final = target or color
            block.set_color(final)
            code.setText(final)
            code.setProperty("small", not target)
            if target:
                block.setToolTip(f"{color} becomes {final}. Click to choose another palette color.")
            else:
                block.setToolTip(f"{color} keeps its color. Click to choose a palette color.")
            refresh_style(code)

    # ----------------------------------------------------------------------------------
    # Enough colors (launch plan R8)
    # ----------------------------------------------------------------------------------

    def needs(self) -> fit.Needs:
        return fit.needs(self._layers, self._colors)

    def extras(self) -> list[fit.Extras]:
        """The sets of extra colors offered for the open file and palette."""
        need = self.needs()
        return fit.suggest_extras(self._colors, self._layers, need.missing) if need.missing else []

    def _show_needs(self) -> None:
        key = (tuple(self._colors), id(self._layers))
        if key == self._needs_key:
            return
        self._needs_key = key
        for row in self.extra_rows:
            row.hide()
            row.deleteLater()
        self.extra_rows, self.extra_buttons = [], []
        need = self.needs()
        line = need.line()
        self.needs_label.setText(line)
        self.needs_box.setVisible(bool(line) and bool(self._colors))
        self.needs_box.setProperty("problem", False)
        for extras in self.extras():
            row = QWidget()
            box = QHBoxLayout(row)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(4)
            name = QLabel(extras.label)
            name.setProperty("strong", True)
            name.setToolTip(extras.why)
            box.addWidget(name)
            box.addSpacing(4)
            for color in extras.colors:
                chip = ClickBlock(18)
                chip.set_color(color)
                chip.setToolTip(f"{color}\nClick to copy")
                chip.clicked.connect(lambda c=color: self._copy_hex(c))
                box.addWidget(chip)
            box.addStretch(1)
            add = QPushButton("Add")
            add.setToolTip(f"Add these {len(extras.colors)} colors to a copy of this palette. {extras.why}")
            add.clicked.connect(lambda _=False, e=extras: self.add_extras(e))
            box.addWidget(add)
            self.extras_holder.addWidget(row)
            self.extra_rows.append(row)
            self.extra_buttons.append(add)

    def add_extras(self, extras: fit.Extras) -> Optional[str]:
        """Try the palette with these extra colors: a new entry "… + N" in the picker. Returns its key."""
        base = self._choice()
        if base is None or not extras.colors:
            return None
        colors = list(dict.fromkeys([*base.colors, *extras.colors]))
        names = [*(list(base.names) + [""] * len(base.colors))[: len(base.colors)], *[""] * (len(colors) - len(base.colors))]
        label = base.label.removeprefix("★ ").strip()
        key = f"extended:{len(self._extended) + 1}"
        self._extended.append(rules.PaletteChoice(key, f"{label} + {len(colors) - len(base.colors)}", tuple(colors), tuple(names), rules.EXTENDED))
        overrides = self.overrides()
        self._refresh_choices()
        self.choose_palette(key)
        self.role_chooser.set_overrides(overrides)
        self._show()
        self.notify.emit(f"Added {len(colors) - len(base.colors)} colors. Each part of the file can now get its own.")
        return key

    def _export_tip(self, source: str, app: bool) -> str:
        if app:
            program = rules.APP_NAMES[source]
            return f"{program} on this computer writes a recolored copy beside your file. Your original is never changed."
        if source == "ai":
            return "Illustrator's own format can only be written by Illustrator, so this saves a PDF that Illustrator opens."
        if source in ("psd", "psb"):
            return "Save a recolored copy of your Photoshop file, with its layers. Your original is never changed."
        return "Save the recolored file at full size, in the format it came in. Your original is never changed."

    def _rebuild_export_menu(self, source: str, app: bool) -> None:
        menu = self.export_menu
        menu.clear()
        formats = self.export_formats()
        others = formats if app else formats[1:]
        for key in others:
            action = menu.addAction(f"Export as {file_export.SHORT_NAMES[key]}…  ({file_export.label(key, source)})")
            action.triggered.connect(lambda _=False, k=key: self.export_file_dialog(k))
        grey = menu.addAction("Export greyscale copy…")
        grey.setToolTip("The same file with every color in gray by its lightness; photos stay as they are.")
        grey.setEnabled(app or source != "indd")
        grey.triggered.connect(self.export_greyscale)
        menu.addSeparator()
        swatches = menu.addAction("Export palette swatches (.ase)…")
        swatches.setEnabled(bool(self._colors))
        swatches.triggered.connect(self.export_swatches_dialog)

    # ----------------------------------------------------------------------------------
    # Copying and saving the preview
    # ----------------------------------------------------------------------------------

    def preview_image(self) -> QImage:
        """The recolored picture at the size it is worked on (the program's own when it is on show)."""
        pixels = self.shown_pixels()
        return _qimage(pixels) if pixels is not None else QImage()

    # ----------------------------------------------------------------------------------
    # Preview = export (launch plan P1): the design program draws the picture of the result
    # ----------------------------------------------------------------------------------

    def exact_possible(self) -> bool:
        """True when the program that writes the export can also draw its picture: a Photoshop
        file of one page, with Photoshop on this computer."""
        link = self.app_link()
        return (
            link is not None
            and callable(getattr(link, "exact_preview", None))
            and self._layers is not None
            and bool(self._upload_path)
            and self.source_format() in ("psd", "psb")
            and (self._document is None or self._document.page_count == 1)
        )

    def _exact_wanted(self) -> tuple:
        """The choices a picture of the result depends on."""
        if self._layers is None:
            return ()
        return (self._upload_path, self._upload_page, tuple(self._layers.colors), tuple(self.targets()), self._grey)

    def exact_showing(self) -> bool:
        """True when the program's picture of today's choices is ready."""
        return bool(self._exact_key) and self._exact_image is not None and self.exact_possible() and self._exact_key == self._exact_wanted()

    def exact_state(self) -> str:
        """Where the program's picture is: "shown", "drawing" or "" (see `core.project.accuracy_line`)."""
        if self.exact_showing():
            return "shown"
        return "drawing" if self._preview_tasks and self.exact_possible() else ""

    def is_drawing(self) -> bool:
        """True while the program draws a picture, or is about to."""
        return bool(self._preview_tasks) or self._exact_timer.isActive()

    def shown_pixels(self) -> Optional[np.ndarray]:
        """The After picture: the program's own when it has drawn today's choices, else Colorroom's."""
        return self._exact_image if self.exact_showing() else self.recolored()

    def show_exact(self) -> None:
        """Ask the design program for the picture of the result, from now on after every change."""
        if not self.exact_possible():
            return
        program = rules.APP_NAMES.get(self.source_format(), "The program")
        if not self._exact_on and self.confirm_preview is not None and not self.confirm_preview(program, Path(self._upload_path).name):
            return
        self._exact_on = True
        self._exact_failed = ()
        self._exact_due()
        self._show()

    def _exact_due(self) -> None:
        self._exact_timer.stop()
        wanted = self._exact_wanted()
        if not self._exact_on or not self.exact_possible() or self.exact_showing() or self._exact_failed == wanted:
            return
        if self._preview_tasks:
            return  # one at a time: `_exact_finished` asks again when the choices moved on
        link, request = self.app_link(), self.export_request(self._grey)
        if request is None:
            return

        def work(progress, cancelled):
            return link.exact_preview(request, progress, cancelled)

        self._task_id += 1
        task = Task(self._task_id, work)
        task.signals.finished.connect(self._exact_finished)
        task.signals.failed.connect(self._exact_stopped)
        self._preview_tasks[task.task_id] = task
        self._exact_running = wanted
        QThreadPool.globalInstance().start(task)

    def _exact_finished(self, task_id: int, picture) -> None:
        if self._preview_tasks.pop(task_id, None) is None:
            return
        if self._exact_running and self._exact_running[:3] == self._exact_wanted()[:3]:  # still the same file and colors
            # None: the export would change nothing, so its picture is the file as it is.
            self._exact_image = picture if picture is not None else self._source
            self._exact_key = self._exact_running
        self._exact_running = ()
        self._show()  # asks again when the choices moved on meanwhile

    def _exact_stopped(self, task_id: int, error) -> None:
        if self._preview_tasks.pop(task_id, None) is None:
            return
        failed, self._exact_running = self._exact_running, ()
        if error is not None:
            self._exact_failed = failed
            known = type(error).__name__.endswith(("BridgeError", "NotAvailable", "AppBusy"))
            program = rules.APP_NAMES.get(self.source_format(), "The program")
            self.status.emit(str(error) if known else f"{program} could not draw the exact preview: {error}", True)
        self._show()

    def copy_preview(self) -> None:
        if self._layers is not None:
            QGuiApplication.clipboard().setImage(self.preview_image())
            self.notify.emit("Preview copied as a picture")

    def save_preview(self, path) -> bool:
        if self._layers is None:
            return False
        target = Path(path)
        if target.suffix.lower() != ".png":
            target = target.with_name(target.name + ".png")
        if not self.preview_image().save(str(target), "PNG"):
            self.status.emit(f"The preview could not be saved to {target}", True)
            return False
        self.last_dir = str(target.parent)
        self.status.emit(f"Preview saved: {target}", False)
        self.notify.emit(f"Saved {target.name}")
        return True

    def save_preview_dialog(self) -> None:
        stem = Path(self._upload_path).stem if self._upload_path else "preview"
        start = str(Path(self.last_dir or str(Path.home())) / f"{stem} - preview.png")
        path, _ = QFileDialog.getSaveFileName(self, "Save preview as PNG", start, "PNG picture (*.png)")
        if path:
            self.save_preview(path)

    # ----------------------------------------------------------------------------------
    # App links: Photoshop, Illustrator or InDesign writes the file
    # ----------------------------------------------------------------------------------

    def set_app_links(self, links: Optional[Mapping[str, Any]]) -> None:
        """Let design programs write the exported file. See `core.project.run_app_link`.

        `links` maps a source format ("psd", "psb", "ai", "indd", "idml") to a link; None or
        an empty dict removes them all. `available()` is asked once here.
        """
        self._links = {str(key).lower().lstrip("."): link for key, link in dict(links or {}).items() if link is not None}
        self._link_ok = {key: rules.link_available(link) for key, link in self._links.items()}
        if self._source is not None:
            self._analyze()  # who writes the file decides what the preview leaves alone
        else:
            self._show()

    def app_link(self) -> Any:
        """The link for the open file's format, when there is one that can be used now."""
        source = self.source_format()
        return self._links.get(source) if self._link_ok.get(source) and self._upload_path else None

    def app_found(self) -> bool:
        return self.app_link() is not None

    # ----------------------------------------------------------------------------------
    # Exporting
    # ----------------------------------------------------------------------------------

    def export_formats(self) -> list[str]:
        """The formats Colorroom itself writes for this file; the first is the one it came in."""
        return rules.export_formats(self.source_format())

    def _recipe(self, greyscale: bool = False) -> file_export.Recipe:
        assert self._layers is not None
        return file_export.Recipe(
            list(self._layers.colors),
            self.targets(),
            [tuple(box) for box in self._manual],
            list(self._layers.blends),
            list(self._layers.flat),
            photos=self.photo_mode(),
            photo_mask=None if self._photo_area is None else self._photo_area.copy(),
            greyscale=greyscale,
        )

    def export_greyscale(self) -> None:
        """Export greyscale copy… (R10): the program writes it, or Colorroom asks where."""
        if self._layers is None or self._export_tasks:
            return
        if self.app_found():
            self.export_with_app(greyscale=True)
        elif self.source_format() != "indd":
            self.export_file_dialog(greyscale=True)

    def _export_work(self, path, key: Optional[str] = None, greyscale: bool = False):
        """(target, work): `work(progress, cancelled)` saves the file and returns its report."""
        formats = self.export_formats()
        target = Path(str(path))
        typed = file_export.source_format(target)
        if typed in formats:
            key = typed  # the ending the person typed wins
        elif key not in formats:
            key = formats[0]
        if typed != key:
            target = target.with_name(target.name + file_export.FORMATS[key][1])
        recipe = self._recipe(greyscale)
        source, page = self._upload_path, self._upload_page
        fallback = None if source else self._source

        def work(progress=None, cancelled=None):
            return file_export.export_upload(source, recipe, target, key, page, fallback, progress, cancelled)

        return target, work

    def export_file(self, path, key: Optional[str] = None, greyscale: bool = False):
        """Save the recolored file to `path` now (the format follows its ending, or `key`);
        `greyscale` saves the greyscale copy instead."""
        if self._layers is None:
            return None
        _, work = self._export_work(path, key, greyscale)
        try:
            report = work()
        except ImageError as error:
            self.status.emit(str(error), True)
            return None
        self._export_done(report)
        return report

    def export_primary(self) -> None:
        """The Export button (and Ctrl+E): the app writes the file, or Colorroom asks where."""
        if self._layers is None or self._export_tasks:
            return
        if self.app_found():
            self.export_with_app()
        elif self.source_format() != "indd":
            self.export_file_dialog()

    def export_file_dialog(self, key: Optional[str] = None, greyscale: bool = False) -> None:
        if self._layers is None or self._export_tasks:
            return
        source = file_export.source_format(self._upload_path)
        formats = self.export_formats()
        first = key if key in formats else formats[0]
        patterns = {"jpg": "*.jpg *.jpeg", "tiff": "*.tif *.tiff"}
        filters = {key: f"{file_export.label(key, source)} ({patterns.get(key, '*' + file_export.FORMATS[key][1])})" for key in formats}
        order = [first, *(key for key in formats if key != first)]
        start = file_export.default_target(self._upload_path, first, self.last_dir, "Grey" if greyscale else "")
        title = "Export a greyscale copy" if greyscale else "Export the recolored file"
        path, chosen = QFileDialog.getSaveFileName(self, title, str(start), ";;".join(filters[key] for key in order), filters[first])
        if not path:
            return
        picked = next((key for key, text in filters.items() if text == chosen), first)
        target, work = self._export_work(path, picked, greyscale)
        self._start(work, self._export_finished, self._export_failed, self._export_tasks)
        self.status.emit(f"Saving {target.name}…", False)
        self._show()

    def export_request(self, greyscale: bool = False) -> Optional[rules.ExportRequest]:
        """What an app link is given (see `core.project.ExportRequest`)."""
        if self._layers is None or not self._upload_path:
            return None
        roles = self.roles()
        return rules.ExportRequest(
            self._upload_path,
            self.source_format(),
            self._upload_page,
            self._recipe(greyscale),
            rules.suggested_target(self._upload_path),
            tuple(self._colors),
            roles.as_dict() if roles is not None else {},
            "Grey" if greyscale else "A",
        )

    def export_with_app(self, greyscale: bool = False) -> None:
        link, request = self.app_link(), self.export_request(greyscale)
        if link is None or request is None or self._export_tasks:
            return
        program = rules.APP_NAMES.get(request.source_format, "The program")
        if self.confirm_app is not None and not self.confirm_app(program, Path(request.source_path).name):
            return

        def work(progress, cancelled):
            progress(0.02, f"{program} is recoloring a copy of {Path(request.source_path).name}…")
            return rules.run_app_link(link, request, progress, cancelled)

        self._start(work, self._export_finished, self._export_failed, self._export_tasks)
        self.status.emit(f"Sending the colors to {program}…", False)
        self._show()

    def _export_done(self, report) -> None:
        self.last_report = report
        summary, _, saved, ok = rules.report_parts(report)
        if saved:
            self.last_dir = str(Path(saved).parent)
        self.status.emit(summary.splitlines()[0] if summary else "Export finished.", not ok)
        self.show_report(report)

    def _export_finished(self, task_id: int, report) -> None:
        self._finish(task_id, self._export_tasks)
        self._export_done(report)
        self._show()

    def _export_failed(self, task_id: int, error) -> None:
        self._finish(task_id, self._export_tasks)
        self._show()
        if error is None:
            self.status.emit("Export cancelled.", False)
        else:
            known = isinstance(error, ImageError) or type(error).__name__.endswith(("BridgeError", "NotAvailable", "AppBusy"))
            self.status.emit(str(error) if known else f"The file could not be saved: {error}", True)

    def export_swatches(self, path) -> bool:
        """Save the palette being tried as Adobe swatches (.ase), with the existing palette code."""
        if not self._colors:
            return False
        target = Path(path)
        if target.suffix.lower() != ".ase":
            target = target.with_name(target.name + ".ase")
        try:
            save_palette(self._colors, target, self.palette_label() or "Colorroom palette", self._names)
        except (OSError, ValueError) as error:
            self.status.emit(f"The swatches could not be saved: {error}", True)
            return False
        self.last_dir = str(target.parent)
        self.status.emit(f"Swatches saved: {target}  To load them in Photoshop: Window > Swatches, then the panel menu > Import Swatches.", False)
        self.notify.emit(f"Saved {target.name}")
        return True

    def export_swatches_dialog(self) -> None:
        if not self._colors:
            return
        name = designer.slug(self.palette_label(), "palette")
        start = str(Path(self.last_dir or str(Path.home())) / f"{name}.ase")
        path, _ = QFileDialog.getSaveFileName(self, "Export palette swatches", start, "Adobe Swatch Exchange (*.ase)")
        if path:
            self.export_swatches(path)

    # ----------------------------------------------------------------------------------
    # The report card
    # ----------------------------------------------------------------------------------

    def show_report(self, report) -> None:
        summary, details, saved, ok = rules.report_parts(report)
        lines = summary.splitlines() or ["Export finished."]
        self.report_title.setText(lines[0])
        self.report_summary.setText("\n".join(lines[1:]))
        self.report_summary.setVisible(len(lines) > 1)
        extra = details if details and details.strip() != summary.strip() else ""
        self.report_details.setText(extra)
        self.report_details_button.setVisible(bool(extra))
        self.report_details_button.setChecked(False)
        self.show_folder_button.setEnabled(bool(saved))
        self.report_card.setProperty("problem", not ok)
        refresh_style(self.report_card)
        self.report_card.show()

    def hide_report(self) -> None:
        self.report_card.hide()

    def _toggle_report_details(self, open_: bool) -> None:
        self.report_scroll.setVisible(open_)
        self.report_details_button.setText("Hide details" if open_ else "Show details")

    def report_text(self) -> str:
        if self.last_report is None:
            return ""
        summary, details, _, _ = rules.report_parts(self.last_report)
        return details or summary

    def copy_report(self) -> None:
        if self.last_report is not None:
            QGuiApplication.clipboard().setText(self.report_text())
            self.notify.emit("Report copied")

    def show_in_folder(self) -> bool:
        """Open the folder of the exported file in the file manager."""
        if self.last_report is None:
            return False
        saved = rules.report_parts(self.last_report)[2]
        if not saved:
            return False
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(saved).parent)))

    # ----------------------------------------------------------------------------------
    # Background work
    # ----------------------------------------------------------------------------------

    def _start(self, work, finished, failed, pool: dict) -> Task:
        self._task_id += 1
        task = Task(self._task_id, work)
        task.signals.finished.connect(finished)
        task.signals.failed.connect(failed)
        task.signals.progress.connect(lambda _id, fraction, text: self.progress.emit(fraction, text))
        pool[task.task_id] = task
        self.busy.emit(True)
        QThreadPool.globalInstance().start(task)
        return task

    def _finish(self, task_id: int, pool: dict) -> None:
        pool.pop(task_id, None)
        if not self.is_busy():
            self.busy.emit(False)

    def is_busy(self) -> bool:
        return bool(self._export_tasks or self._open_tasks)

    def cancel_work(self) -> None:
        self._exact_timer.stop()
        for task in (*self._export_tasks.values(), *self._open_tasks.values(), *self._preview_tasks.values()):
            task.cancel()
