"""Your project: opening a file, its pages, and finding its main colors.

Split out of `project_tab.py` by Fable 5.2 (2026-11-26, launch plan L2A) so each file stays
readable. `ProjectFiles` is one part of `ProjectPage`: its methods use the page's own widgets
and state. The heavy work itself is in `core/project_file.py` (no Qt) and runs in background
tasks from here; every background method has a plain twin for tests (`open_file` and
`load_upload`, `show_page_later` and `show_page`, `leave_out_later` and `leave_out`).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import numpy as np
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFileDialog,
)

from ..core import designer, project_file
from ..core import palette_fit as fit
from ..core import project as rules
from ..core.index import ImageError
from ..core.sample import SAMPLE_NAME, sample_image
from ..logs import LOG
from .image_view import qimage_to_rgba
from .project_canvas import _qimage, _shrink


if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget as _Base

    from ..core import documents
else:
    _Base = object

class ProjectFiles(_Base):
    """The file half of `ProjectPage` (see the module's note)."""

    if TYPE_CHECKING:  # what these methods set; everything else is ProjectPage's own
        _manual: list
        _jobs: list
        _extended: list
        _ideas: list
        _left_out: list
        _found: list
        _known: Optional[list]
        _document: Optional[documents.Document]
        _layers: Optional[designer.Layers]
        _source: Optional[np.ndarray]
        _photo_area: Optional[np.ndarray]
        _manual_mask: Optional[np.ndarray]
        _doc_photos: Optional[np.ndarray]
        _doc_pictures: Optional[np.ndarray]
        _latest_page: int
        _exact_image: Optional[np.ndarray]
        _latest_open: int
        _whole: bool
        _everything_left_out: bool

        def __getattr__(self, name: str) -> Any: ...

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
        self,
        rgba: Optional[np.ndarray],
        name: str,
        known: Optional[list],
        facts: rules.FileFacts,
        photos=None,
        pictures=None,
        prepared: Optional[project_file.Prepared] = None,
    ) -> None:
        """Show a new picture. `prepared` is the heavy part done ahead, in the background
        (`core.project_file.prepare`); without it, it is done here."""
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
        if prepared is None or prepared.layers_stay != self._layers_stay():
            prepared = project_file.prepare(rgba, known, photos, pictures, judged=self._judged(self._document), layers_stay=self._layers_stay(), shrink=_shrink)
        self._source = prepared.source
        self._known, self._upload_name = known, name
        self._doc_photos, self._doc_pictures, self._found = prepared.doc_photos, prepared.doc_pictures, prepared.found
        self._before_image = _qimage(self._source)
        self.empty_message.hide()
        self._use_analysis(prepared.analysis, new_picture=True)

    @staticmethod
    def _judged(document) -> bool:
        """True when the document judged its picture layers one by one (Photoshop files)."""
        return document is not None and bool(getattr(document, "photos_judged", False))

    def _analyze(self) -> None:
        """Find the main colors of the picture again, now (see `core.project_file.analyse`):
        after a box was drawn or forgotten, or the program that writes the export changed.
        `_analyze_later` does the same without holding up the window."""
        if self._source is None:
            self._layers, self._jobs, self._left_out, self._whole, self._everything_left_out = None, [], [], False, False
            self._photo_area = self._manual_mask = None
            self._analysis_shown()
            return
        self._use_analysis(
            project_file.analyse(self._source, self._found, self._manual, self._known, self._doc_photos, self._doc_pictures, self._layers_stay())
        )

    def _use_analysis(self, analysis: project_file.Analysis, new_picture: bool = False) -> None:
        """Show the main colors found. Choices already made for (nearly) the same colors are kept."""
        previous = dict(zip(self._layers.colors, self._jobs)) if self._layers is not None and not new_picture else {}
        self._layers = analysis.layers
        self._photo_area, self._manual_mask = analysis.photo_area, analysis.manual_mask
        self._left_out, self._whole, self._everything_left_out = list(analysis.left_out), analysis.whole, analysis.everything_left_out
        suggested = analysis.suggested
        if new_picture:
            self._jobs = list(suggested)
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
        self._analysis_shown()

    def _analysis_shown(self) -> None:
        self.canvas.set_left_out([tuple(box) for box in self._manual])
        self._needs_key = ()
        self._build_mapping()
        self._show()

    def _analyze_later(self) -> None:
        """`_analyze` on a background thread: the window stays responsive, and when the boxes
        changed again meanwhile only the newest answer is shown."""
        if self._source is None:
            self._analyze()
            return
        self.canvas.set_left_out([tuple(box) for box in self._manual])  # the box shows at once
        source, manual = self._source, [tuple(box) for box in self._manual]
        arguments = (source, list(self._found), manual, self._known, self._doc_photos, self._doc_pictures, self._layers_stay())

        def work(progress, cancelled):
            progress(0.3, "Finding the colors again…")
            return source, project_file.analyse(*arguments)

        self._start(work, self._analyzed, self._analysis_failed, self._analysis_tasks)
        self._show()

    def _analyzed(self, task_id: int, result) -> None:
        self._finish(task_id, self._analysis_tasks)
        source, analysis = result
        if source is self._source and analysis.manual == [tuple(box) for box in self._manual]:
            self._use_analysis(analysis)
        else:
            self._show()  # an older answer: the newest one is on its way, or another picture is open

    def _analysis_failed(self, task_id: int, error) -> None:
        self._finish(task_id, self._analysis_tasks)
        if error is not None:
            self.status.emit(f"The colors could not be found again: {error}", True)
        self._show()

    def close_document(self) -> None:
        if self._document is not None:
            with self._doc_lock:  # never while a background task is reading a page of it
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
        """Work on another page or artboard of the open document, now. `show_page_later` does
        the same without holding up the window."""
        document = self._document
        if document is None or not 0 <= page < document.page_count or self._syncing:
            return
        try:
            opened = project_file.read_page(document, self._upload_path, page)
        except ImageError as error:
            self.status.emit(str(error), True)
            return
        self._apply_page(opened)

    def show_page_later(self, page: int) -> None:
        """`show_page` in the background; when another page is asked meanwhile, the newest wins."""
        document: Optional[documents.Document] = self._document
        if document is None or not 0 <= page < document.page_count or self._syncing:
            return
        path, stay, name = self._upload_path, self._layers_stay(), document.page_names[page]
        shown = document  # the document as the background task knows it (never None)

        def work(progress, cancelled):
            progress(0.1, f"Opening {name}…")
            with self._doc_lock:
                if document is not self._document:
                    return None  # the file was closed meanwhile
                opened = project_file.read_page(shown, path, page, progress)
            progress(0.85, "Finding the colors…")
            opened.prepared = project_file.prepare(
                opened.rgba, opened.known, opened.photos, opened.pictures, judged=self._judged(document), layers_stay=stay, shrink=_shrink
            )
            return opened

        task = self._start(work, self._page_read, self._page_failed, self._open_tasks)
        self._latest_page = task.task_id
        self.status.emit(f"Opening {name}…", False)

    def _page_read(self, task_id: int, opened) -> None:
        self._finish(task_id, self._open_tasks)
        if opened is not None and task_id == self._latest_page and opened.document is self._document:
            self._apply_page(opened)

    def _page_failed(self, task_id: int, error) -> None:
        self._finish(task_id, self._open_tasks)
        if error is not None and task_id == self._latest_page:
            self.status.emit(str(error) if isinstance(error, ImageError) else f"This page could not be opened: {error}", True)

    def _apply_page(self, opened: project_file.Opened) -> None:
        self._upload_page = opened.page
        self._set_picture(opened.rgba, opened.name, opened.known, opened.facts, opened.photos, opened.pictures, opened.prepared)
        if opened.note:
            self.status.emit(opened.note, False)

    def _idml_readable(self) -> bool:
        return project_file.idml_readable(self._links, self._link_ok)

    def _read(self, path: str, progress=None, cancelled=None) -> project_file.Opened:
        """Read a file (on any thread). Raises ImageError with a message for the person."""
        return project_file.read_file(path, self._links, self._link_ok, progress, cancelled)

    def _apply_opened(self, opened: project_file.Opened) -> None:
        self.close_document()
        self._document = opened.document
        self._upload_path, self._upload_page = opened.path, 0
        self.last_dir = str(Path(opened.path).parent)
        self._syncing = True
        self.page_spin.setRange(1, opened.document.page_count if opened.document is not None else 1)
        self.page_spin.setValue(1)
        self._syncing = False
        self._set_picture(opened.rgba, opened.name, opened.known, opened.facts, opened.photos, opened.pictures, opened.prepared)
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

        source = rules.source_format(path)
        stay = bool(self._link_ok.get(source)) and source in ("psd", "psb")  # `_layers_stay`, once this file is open

        def work(progress, cancelled):
            progress(0.05, f"Opening {name}…")
            opened = self._read(path, progress, cancelled)
            progress(0.85, f"Finding the colors in {name}…")
            try:
                opened.prepared = project_file.prepare(
                    opened.rgba, opened.known, opened.photos, opened.pictures, judged=self._judged(opened.document), layers_stay=stay, shrink=_shrink
                )
            except Exception:
                if opened.document is not None:
                    opened.document.close()
                raise
            return opened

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
