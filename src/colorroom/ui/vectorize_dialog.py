"""The "Trace to vector" window: turn a logo or flat artwork into SVG or PDF shapes.

The tracing itself is `core.vectorize`; this window only collects the settings, shows a live
preview and saves the file. Tracing runs in the background, so sliders never freeze.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

import numpy as np
from PySide6.QtCore import QByteArray, QRectF, QSize, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core import vectorize
from ..core.vectorize import TraceSettings, VectorArt
from . import theme
from .tasks import Task
from .widgets import field_label, heading, small_label


class VectorPreview(QWidget):
    """Draws the traced SVG over a checkerboard (so a left-out background shows)."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._renderer = QSvgRenderer(self)
        self._ratio = 1.0
        self._empty = True
        self.setMinimumSize(QSize(320, 240))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_svg(self, svg: Optional[str], ratio: float = 1.0) -> None:
        self._empty = not svg
        if svg:
            self._renderer.load(QByteArray(svg.encode("utf-8")))
            self._ratio = ratio
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, height = self.width(), self.height()
        if self._ratio * height > width:
            box_w, box_h = width, width / self._ratio
        else:
            box_w, box_h = height * self._ratio, height
        box = QRectF((width - box_w) / 2, (height - box_h) / 2, box_w, box_h)
        painter.fillRect(box, theme.checker_brush())
        if not self._empty:
            self._renderer.render(painter, box)
        painter.end()


def _same_file(first: Path, second: Path) -> bool:
    try:
        return first.resolve() == second.resolve()
    except OSError:
        return False


class VectorizeDialog(QDialog):
    """Settings on the left, live preview on the right, Save buttons at the bottom."""

    notify = Signal(str)

    def __init__(
        self,
        rgba: np.ndarray,
        name: str,
        palette: Sequence[str] = (),
        last_dir: str = "",
        parent: Optional[QWidget] = None,
        source: str = "",
    ) -> None:
        super().__init__(parent)
        self.source = source  # the opened file: never saved over (review fix, Opus 5.5)
        self.setWindowTitle("Trace to vector")
        self.resize(980, 640)
        self.rgba = rgba
        self.name = name
        self.palette = list(palette)
        self.last_dir = last_dir
        self.art: Optional[VectorArt] = None
        self.saved_path: Optional[Path] = None
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._task: Optional[Task] = None
        self._running: dict[int, Task] = {}  # kept alive until each one reports back
        self._task_id = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.retrace)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(16)

        side = QVBoxLayout()
        side.setSpacing(8)
        side.addWidget(heading("Trace to vector", 16))
        side.addWidget(
            small_label(
                "Turns flat artwork such as a logo into clean shapes, one per color, that stay "
                "sharp at any size. Opens in Illustrator, Figma and Inkscape."
            )
        )

        side.addSpacing(4)
        side.addWidget(field_label("Colors"))
        self.auto_radio = QRadioButton("Find the colors")
        self.palette_radio = QRadioButton(f"Use the palette ({len(self.palette)} colors, exact HEX)")
        self.palette_radio.setToolTip("Every shape gets one of your palette's exact colors.")
        self.palette_radio.setEnabled(bool(self.palette))
        group = QButtonGroup(self)
        group.addButton(self.auto_radio)
        group.addButton(self.palette_radio)
        self.auto_radio.setChecked(True)
        count_row = QHBoxLayout()
        count_row.addWidget(self.auto_radio)
        self.count_spin = QSpinBox()
        self.count_spin.setRange(vectorize.MIN_COLORS, vectorize.MAX_COLORS)
        self.count_spin.setValue(4)
        self.count_spin.setToolTip("How many colors the artwork has. Count the background too.")
        count_row.addWidget(self.count_spin)
        count_row.addStretch(1)
        side.addLayout(count_row)
        side.addWidget(self.palette_radio)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self.detail_slider = self._slider(60, "How closely outlines follow the pixels. Lower gives simpler shapes.")
        self.smooth_slider = self._slider(50, "Lower keeps more sharp corners; higher rounds gentle bends.")
        rows = (
            ("Detail", self.detail_slider, "simple", "exact"),
            ("Corners", self.smooth_slider, "sharp", "smooth"),
        )
        for row, (label, slider, low, high) in enumerate(rows):
            grid.addWidget(field_label(label), row * 2, 0, 1, 3)
            grid.addWidget(small_label(low, wrap=False), row * 2 + 1, 0)
            grid.addWidget(slider, row * 2 + 1, 1)
            grid.addWidget(small_label(high, wrap=False), row * 2 + 1, 2)
        side.addSpacing(4)
        side.addLayout(grid)

        speck_row = QHBoxLayout()
        speck_row.addWidget(field_label("Ignore specks smaller than"))
        self.speck_spin = QSpinBox()
        self.speck_spin.setRange(0, 5000)
        self.speck_spin.setValue(16)
        self.speck_spin.setSuffix(" px")
        self.speck_spin.setToolTip("Dust, noise and tiny bits of antialiasing below this area are left out.")
        speck_row.addWidget(self.speck_spin)
        speck_row.addStretch(1)
        side.addLayout(speck_row)

        self.background_check = QCheckBox("Leave out the background")
        self.background_check.setToolTip(
            "Drops the color around the edge of the image, so the logo sits on transparency. "
            "Holes, such as the inside of an O, become see-through too."
        )
        side.addWidget(self.background_check)

        side.addStretch(1)
        self.status = small_label()
        side.addWidget(self.status)
        buttons = QHBoxLayout()
        self.svg_button = QPushButton("Save SVG…")
        self.svg_button.setProperty("primary", True)
        self.svg_button.setToolTip("Best for Illustrator, Figma and the web. Each color is one named compound shape.")
        self.pdf_button = QPushButton("Save PDF…")
        self.pdf_button.setToolTip("Opens in Illustrator as editable shapes, or place it in InDesign.")
        close = QPushButton("Close")
        buttons.addWidget(self.svg_button)
        buttons.addWidget(self.pdf_button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        side.addLayout(buttons)

        side_widget = QWidget()
        side_widget.setLayout(side)
        side_widget.setFixedWidth(340)
        layout.addWidget(side_widget)
        self.preview = VectorPreview()
        layout.addWidget(self.preview, 1)

        for widget in (self.count_spin, self.speck_spin):
            widget.valueChanged.connect(self._changed)
        for slider in (self.detail_slider, self.smooth_slider):
            slider.valueChanged.connect(self._changed)
        for button in (self.auto_radio, self.palette_radio, self.background_check):
            button.toggled.connect(self._changed)
        self.svg_button.clicked.connect(lambda: self.save("svg"))
        self.pdf_button.clicked.connect(lambda: self.save("pdf"))
        close.clicked.connect(self.reject)
        self._set_saveable(False)
        self.retrace()

    @staticmethod
    def _slider(value: int, tip: str) -> QSlider:
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 100)
        slider.setValue(value)
        slider.setToolTip(tip)
        return slider

    def settings(self) -> TraceSettings:
        use_palette = self.palette_radio.isChecked() and bool(self.palette)
        return TraceSettings(
            count=self.count_spin.value(),
            colors=tuple(self.palette) if use_palette else None,
            detail=self.detail_slider.value() / 100.0,
            smoothness=self.smooth_slider.value() / 100.0,
            speckle=self.speck_spin.value(),
            drop_background=self.background_check.isChecked(),
        )

    def _changed(self, *_args) -> None:
        self.count_spin.setEnabled(self.auto_radio.isChecked())
        self._timer.start()

    def _set_saveable(self, ready: bool) -> None:
        self.svg_button.setEnabled(ready)
        self.pdf_button.setEnabled(ready)

    # ----------------------------------------------------------------------------------

    def retrace(self) -> None:
        if self._task is not None:
            self._task.cancel()
        settings = self.settings()
        rgba = self.rgba
        self._task_id += 1
        task = Task(self._task_id, lambda progress, cancelled: vectorize.trace(rgba, settings, progress, cancelled))
        task.signals.finished.connect(self._traced)
        task.signals.failed.connect(self._failed)
        task.signals.progress.connect(self._progress)
        self._task = task
        self._running[task.task_id] = task
        self._set_saveable(False)
        self.status.setText("Tracing…")
        self._pool.start(task)

    @Slot(int, float, str)
    def _progress(self, task_id: int, fraction: float, text: str) -> None:
        if task_id == self._task_id and text != "Done":
            self.status.setText(f"{text} {round(fraction * 100)}%")

    @Slot(int, object)
    def _traced(self, task_id: int, art: VectorArt) -> None:
        self._running.pop(task_id, None)
        if task_id != self._task_id:
            return
        self._task = None
        self.art = art
        self.preview.set_svg(vectorize.to_svg(art, self.name), art.width / max(1, art.height))
        shapes = art.shape_count
        self.status.setText(
            f"{len(art.layers)} color{'s' if len(art.layers) != 1 else ''} · {shapes:,} shape{'s' if shapes != 1 else ''}"
            + (" · a lot of shapes: try fewer colors or bigger specks" if shapes > 3000 else "")
        )
        self._set_saveable(bool(art.layers))

    @Slot(int, object)
    def _failed(self, task_id: int, error) -> None:
        self._running.pop(task_id, None)
        if task_id != self._task_id:
            return
        self._task = None
        self.art = None
        self.preview.set_svg(None)
        if error is not None:
            self.status.setText(f"Could not trace: {error}")

    def wait_until_traced(self, timeout_ms: int = 60000) -> None:
        """For tests: let the current trace finish and deliver its result."""
        from PySide6.QtCore import QCoreApplication, QElapsedTimer

        if self._timer.isActive():
            self._timer.stop()
            self.retrace()
        clock = QElapsedTimer()
        clock.start()
        while self._task is not None and clock.elapsed() < timeout_ms:
            self._pool.waitForDone(20)
            QCoreApplication.processEvents()

    # ----------------------------------------------------------------------------------

    def save(self, kind: str, path: Optional[str] = None) -> Optional[Path]:
        if self.art is None:
            return None
        label, extension = vectorize.VECTOR_FORMATS[kind]
        if path is None:
            start = str(Path(self.last_dir or str(Path.home())) / f"{self.name}-vector{extension}")
            path, _ = QFileDialog.getSaveFileName(self, "Save vector", start, f"{label} (*{extension})")
            if not path:
                return None
        target = Path(path)
        if target.suffix.lower() != extension:
            target = target.with_suffix(extension)
        if self.source and _same_file(target, Path(self.source)):
            self.status.setText("That is the file you opened. Choose another name so your original stays as it is.")
            return None
        try:
            vectorize.save_vector(self.art, target, self.name)
        except (OSError, ValueError) as error:
            self.status.setText(f"Could not save: {error}")
            return None
        self.last_dir = str(target.parent)
        self.saved_path = target
        self.status.setText(f"Saved {target.name}. In Illustrator use File > Open (or drag it into a document).")
        self.notify.emit(f"Vector saved as {target.name}")
        return target

    def done(self, result: int) -> None:  # noqa: D401 (Qt name)
        if self._task is not None:
            self._task.cancel()
        self._pool.waitForDone(5000)
        super().done(result)
