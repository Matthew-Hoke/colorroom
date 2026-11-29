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

import threading
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

import numpy as np
from PySide6.QtCore import QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QGuiApplication, QImage, QKeySequence, QShortcut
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

from ..core import designer, documents, project_file, tonemap
from ..core import what_stays as stay_rules
from ..core import palette_fit as fit
from ..core import project as rules
from ..core.designer import Library, PaletteColor, Project
from . import theme
from .project_canvas import DropZone, ProjectCanvas, _qimage, _steps_row
from .project_export import ProjectExports
from .project_open import ProjectFiles
from .project_preview import ExactPreview
from .studio import RoleChooser, strip_icon
from .color_picker import ClickBlock, CopyHex, SwatchCombo
from .tasks import Task
from .widgets import Chip, ColorBlock, FlowArea, field_label, heading, refresh_style, small_label

EXACT_PAUSE = 500  # milliseconds without a change before the design program is asked for its picture
KEEP = "Keep"
SHADING = "Shading"  # the role menu's word for designer.BLEND
BY_TONE = "By tone"  # the role menu's word for palette_fit.TONE
UPLOAD_LIMIT = project_file.UPLOAD_LIMIT  # longest side of the picture worked on, in pixels


# ======================================================================================
# The tab
# ======================================================================================


class ProjectPage(ProjectFiles, ProjectExports, ExactPreview, QWidget):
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
        self._stays_open = False  # the "Stays as it is" list is unfolded
        self._stays: tuple = ((), None)  # (what it was made for, `what_stays.Stays` or None)
        # Background work and links
        self._export_tasks: dict[int, Task] = {}
        self._open_tasks: dict[int, Task] = {}
        self._analysis_tasks: dict[int, Task] = {}  # the main colors found again (boxes), off the window's thread
        self._latest_page = 0  # the newest "show another page" task
        self._doc_lock = threading.Lock()  # one thread at a time reads the open document
        self._after: tuple = ((), None)  # the last After picture and the choices it shows
        self._task_id = 0
        self._latest_open = 0
        self._links: dict[str, Any] = {}
        self._link_ok: dict[str, bool] = {}
        # Asked before a design program is started and controlled: confirm_app(program, file name)
        # returns True to go ahead. None (tests) asks nothing.
        self.confirm_app = None
        # Saves a palette to the My palette tab: save_palette(name, colors) returns the new
        # NamedPalette. The window sets it; None (tests without a window) adds it to the project.
        self.save_palette: Optional[Callable[[str, list], Any]] = None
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
        self.save_palette_button = QPushButton("Save to My palette")
        self.save_palette_button.setProperty("link", True)
        self.save_palette_button.setToolTip(
            "This palette exists only for this file. Save it to My palette to keep it, edit it and use it on other files."
        )
        self.save_palette_button.hide()
        links.add(self.save_palette_button)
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
        # What the export leaves as it is, named before the export (the old review's W5)
        self.stays_note = small_label()
        self.stays_note.setAccessibleName("What the export leaves as it is")
        column.addWidget(self.stays_note)
        self.stays_toggle = QPushButton("Show the layers")
        self.stays_toggle.setProperty("link", True)
        self.stays_toggle.setCheckable(True)
        self.stays_toggle.setToolTip("Every layer the export leaves as it is, by name, and why")
        column.addWidget(self.stays_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.stays_details = small_label()
        self.stays_details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.stays_details.setAccessibleName("The layers the export leaves as they are")
        self.stays_details.hide()
        column.addWidget(self.stays_details)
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
        self.page_spin.valueChanged.connect(lambda value: self.show_page_later(value - 1))
        self.before_button.clicked.connect(lambda: self.set_before(True))
        self.after_button.clicked.connect(lambda: self.set_before(False))
        self.grey_button.clicked.connect(lambda: self.set_greyscale(True))
        self.leave_area_action.triggered.connect(self._explain_boxes)
        self.forget_boxes_action.triggered.connect(self.forget_boxes_later)
        self.keep_all_action.triggered.connect(self.keep_all)
        self.suggest_action.triggered.connect(self.suggest_jobs)
        self.copy_preview_action.triggered.connect(self.copy_preview)
        self.save_preview_action.triggered.connect(self.save_preview_dialog)
        self.canvas.boxDrawn.connect(lambda left, top, right, bottom: self.leave_out_later((left, top, right, bottom)))
        self.palette_combo.activated.connect(self._palette_picked)
        self.role_chooser.changed.connect(self._roles_changed)
        self.roles_toggle.toggled.connect(self._toggle_roles)
        self.small_toggle.clicked.connect(self._toggle_small)
        self.stays_toggle.toggled.connect(self.show_what_stays)
        self.export_button.clicked.connect(self.export_primary)
        self.exact_button.clicked.connect(self.show_exact)
        self.save_palette_button.clicked.connect(self.save_to_my_palette)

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
        targets, mode = self.targets(), self.photo_mode()
        key = (id(self._layers), id(self._photo_area), id(self._manual_mask), self._grey, tuple(targets), mode)
        if self._after[0] == key and self._after[1] is not None:
            return self._after[1]  # Before/After and other redraws do not recolor again
        if self._grey:
            keep = self._photo_area
            if self._manual_mask is not None:
                keep = self._manual_mask if keep is None else (keep | self._manual_mask)
            out = fit.greyscale_image(self._layers.rgba, keep)
        else:
            out = designer.recolor(self._layers, targets)
            if self._photo_area is not None and mode != "keep":
                table = tonemap.Table(self._layers.colors, targets)
                out = fit.tone_photos(out, self._photo_area, mode, table.ramp if table.changes else None)
        self._after = (key, out)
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

    def leave_out_later(self, box) -> None:
        """`leave_out` without holding up the window (what the picture's drag does)."""
        if self._source is not None:
            self._manual.append(tuple(float(value) for value in box))
            self._analyze_later()

    def forget_boxes_later(self) -> None:
        if self._manual:
            self._manual = []
            self._analyze_later()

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
        busy = bool(self._export_tasks or self._analysis_tasks)  # no export while the colors are being found again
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
        self.save_palette_button.setVisible(self.can_save_palette())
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
        stays = self._show_what_stays()
        self.contrast_label.setText(rules.contrast_line(roles.text, roles.background) if roles is not None else "Choose a palette to see the contrast.")
        source, app = self.source_format(), self.app_found()
        state = self.exact_state()
        program = rules.APP_NAMES.get(source, "The design program")
        self.exact_button.setToolTip(
            f"{program} tries your colors on a temporary copy and sends back the picture, so the preview is "
            "what the export will be. Nothing is saved. After that it follows every change you make."
        )
        self.exact_button.setAccessibleName(f"Show exact preview, drawn by {program}")
        self.accuracy_label.setText(rules.accuracy_line(source, app, state))
        self.exact_button.setVisible(self.exact_possible() and not state and (not self._exact_on or self._exact_failed == self._exact_wanted()))
        if self._exact_on and self.exact_possible() and not self.exact_showing() and self._exact_failed != self._exact_wanted():
            self._exact_timer.start()  # asked once the choices have stopped changing
        self.export_button.setText(rules.export_label(source, app))
        tip = self._export_tip(source, app)
        if stays is not None and stays.line():
            tip += "\n" + stays.line()
        self.export_button.setToolTip(tip)
        self.export_button.setEnabled(not busy and (app or source != "indd"))
        self.export_arrow.setEnabled(not busy)
        self._rebuild_export_menu(source, app)

    def what_stays(self) -> Optional[stay_rules.Stays]:
        """What the main export leaves as it is (`core.what_stays`), for a Photoshop file;
        None for any other file. Photoshop's rules when Photoshop writes the export, else
        Colorroom's own for the artboard on show."""
        if self._layers is None or self.source_format() not in ("psd", "psb") or self._document is None:
            return None
        writes = self._layers_stay()
        key = (id(self._document), self._upload_page, writes)
        if self._stays[0] != key:
            self._stays = (key, stay_rules.for_document(self._document, self._upload_page, writes))
        return self._stays[1]

    def show_what_stays(self, on: bool) -> None:
        """Unfold (or fold) the list of layers the export leaves as they are."""
        self._stays_open = bool(on)
        self._show_what_stays()

    def _show_what_stays(self) -> Optional[stay_rules.Stays]:
        stays = self.what_stays()
        details = stays.details() if stays is not None else ""
        line = stays.line() if stays is not None else ""
        if stays is not None and not line and self._layers_stay():
            line = "Every layer can change color."
        self.stays_note.setText(line)
        self.stays_note.setVisible(bool(line))
        self.stays_toggle.setVisible(bool(details))
        if self.stays_toggle.isChecked() != self._stays_open:
            self.stays_toggle.blockSignals(True)
            self.stays_toggle.setChecked(self._stays_open)
            self.stays_toggle.blockSignals(False)
        self.stays_toggle.setText("Hide the layers" if self._stays_open else ("Show the layers" if stays is not None and stays.groups else "Show why"))
        self.stays_details.setText(details)
        self.stays_details.setVisible(bool(details) and self._stays_open)
        return stays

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

    def can_save_palette(self) -> bool:
        """True when the palette being tried exists only for this file: the starter palette, an
        idea made from the file, or a palette with colors added for it (launch plan R8)."""
        choice = self._choice()
        return choice is not None and bool(choice.colors) and self._project is not None and (choice.from_file or choice.group == rules.EXTENDED)

    def save_to_my_palette(self) -> Optional[str]:
        """Keep the palette being tried as a new palette on the My palette tab, and go on with
        that one: every choice made for the file stays. Returns the saved palette's key."""
        choice = self._choice()
        if choice is None or not self.can_save_palette():
            return None
        if choice.from_file:
            stem = Path(self._upload_path).stem if self._upload_path else self._upload_name
            name = f"{stem} palette".strip() if stem else "Palette from a file"
        else:
            name = choice.label
        names = list(choice.names) + [""] * len(choice.colors)
        colors = [PaletteColor(color, names[position]) for position, color in enumerate(choice.colors)][: designer.MAX_COLORS]
        overrides, was_extended = self.overrides(), choice.group == rules.EXTENDED
        if self.save_palette is not None:
            saved = self.save_palette(name, colors)
        else:
            saved = self._project.new_palette(name, colors) if self._project is not None else None
        if saved is None:
            return None
        if was_extended:
            self._extended = [entry for entry in self._extended if entry.key != choice.key]  # it lives in My palette now
        key = rules.mine_key(saved)
        self._refresh_choices()
        if not self.choose_palette(key):
            return None
        self.role_chooser.set_overrides(overrides)
        self._show()
        left = len(choice.colors) - len(colors)
        extra = f" The last {left} did not fit: a palette holds {designer.MAX_COLORS} colors." if left > 0 else ""
        self.notify.emit(f"Saved to My palette as “{saved.name}”.{extra}")
        return key

    # ----------------------------------------------------------------------------------
    # Copying and saving the preview
    # ----------------------------------------------------------------------------------

    def preview_image(self) -> QImage:
        """The recolored picture at the size it is worked on (the program's own when it is on show)."""
        pixels = self.shown_pixels()
        return _qimage(pixels) if pixels is not None else QImage()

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
        return bool(self._export_tasks or self._open_tasks or self._analysis_tasks)

    def cancel_work(self) -> None:
        self._exact_timer.stop()
        for task in (*self._export_tasks.values(), *self._open_tasks.values(), *self._analysis_tasks.values(), *self._preview_tasks.values()):
            task.cancel()
