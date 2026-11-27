"""Your project: exporting the recolored file, and the report card that follows.

Split out of `project_tab.py` by Fable 5.2 (2026-11-26, launch plan L2A) so each file stays
readable. `ProjectExports` is one part of `ProjectPage`: its methods use the page's own
widgets and state, and are called as `page.export_file(...)` like before.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFileDialog

from ..core import designer, file_export
from ..core import project as rules
from ..core.exporters import save_palette
from ..core.index import ImageError
from .widgets import refresh_style


if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget as _Base
else:
    _Base = object

class ProjectExports(_Base):
    """The export half of `ProjectPage` (see the module's note)."""

    if TYPE_CHECKING:  # what these methods set; everything else is ProjectPage's own

        def __getattr__(self, name: str) -> Any: ...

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
