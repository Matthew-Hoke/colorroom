"""Your project: preview = export (launch plan P1). The design program draws the result.

Split out of `project_tab.py` by Fable 5.2 (2026-11-26) so each file stays readable.
`ExactPreview` is one part of `ProjectPage`: its methods use the page's own widgets and state.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import numpy as np
from PySide6.QtCore import QThreadPool

from ..core import project as rules
from .tasks import Task


if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget as _Base
else:
    _Base = object

class ExactPreview(_Base):
    """The exact-preview half of `ProjectPage` (see the module's note)."""

    if TYPE_CHECKING:  # what these methods set; everything else is ProjectPage's own
        _exact_on: bool
        _exact_image: Optional[np.ndarray]
        _task_id: int

        def __getattr__(self, name: str) -> Any: ...

    # ----------------------------------------------------------------------------------
    # Preview = export (launch plan P1): the design program draws the picture of the result
    # ----------------------------------------------------------------------------------

    def exact_possible(self) -> bool:
        """True when the program that writes the export can also draw its picture
        (`ProgramLink.exact_pages`): Photoshop and Illustrator for any artboard ("all"); a
        link that says "one", or has `exact_preview` without `exact_pages`, draws only files
        of a single page."""
        link = self.app_link()
        if link is None or not callable(getattr(link, "exact_preview", None)) or self._layers is None or not self._upload_path:
            return False
        pages = getattr(link, "exact_pages", "one")
        return pages == "all" or (pages == "one" and (self._document is None or self._document.page_count == 1))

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
