"""The window shown when something unexpected goes wrong (launch plan L0, Opus 5.5, 2026-11-21).

`logs.start_logging()` catches the error and writes it to the log; `ErrorReports` brings the
report to the interface thread and shows one `ErrorDialog` at a time. Errors that arrive while
the window is open are counted in it rather than stacking new windows.
"""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from .. import logs
from .widgets import heading, small_label

#: After this many reports in one run, errors are only written to the log.
MAX_SHOWN = 5


def open_log_folder() -> bool:
    """Open the log folder in Explorer (made first, so there is something to open)."""
    folder = logs.log_folder()
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class ErrorDialog(QDialog):
    """A plain message, the details hidden until asked for, and "Copy details"."""

    def __init__(self, details: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Something went wrong")
        self.setMinimumWidth(480)
        self.extra = 0  # further errors while this window was open

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(heading("Something went wrong", 15))
        self.text = small_label(
            "Colorroom ran into a problem it did not expect. What you were doing may not have "
            "finished, but your original files are never saved over.\n\n"
            "If it happens again, please copy the details and paste them into a bug report. "
            "They show the error and the versions, and they stay on this computer unless you share them."
        )
        layout.addWidget(self.text)
        self.count_label = small_label("")
        self.count_label.hide()
        layout.addWidget(self.count_label)

        self.details = QPlainTextEdit(details)
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(160)
        self.details.setAccessibleName("Error details")
        self.details.hide()
        layout.addWidget(self.details)

        buttons = QHBoxLayout()
        self.show_button = QPushButton("Show details")
        self.show_button.clicked.connect(self.toggle_details)
        self.folder_button = QPushButton("Open log folder")
        self.folder_button.clicked.connect(open_log_folder)
        self.copy_button = QPushButton("Copy details")
        self.copy_button.clicked.connect(self.copy_details)
        self.close_button = QPushButton("Close")
        self.close_button.setProperty("primary", True)
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.show_button)
        buttons.addWidget(self.folder_button)
        buttons.addStretch(1)
        buttons.addWidget(self.copy_button)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

    def details_text(self) -> str:
        return self.details.toPlainText()

    def toggle_details(self) -> None:
        visible = not self.details.isVisible()
        self.details.setVisible(visible)
        self.show_button.setText("Hide details" if visible else "Show details")
        self.adjustSize()

    def copy_details(self) -> None:
        QGuiApplication.clipboard().setText(self.details_text())
        self.copy_button.setText("Copied")

    def add(self, details: str) -> None:
        """Another error arrived while this window is open: keep its details too."""
        self.extra += 1
        self.details.appendPlainText("\n" + "-" * 40 + "\n" + details)
        self.count_label.setText(f"It happened {self.extra + 1} times. All of them are in the details.")
        self.count_label.show()


class ErrorReports(QObject):
    """Takes error reports from any thread and shows them on the interface thread."""

    arrived = Signal(str)

    def __init__(self, parent_widget: QWidget, show: Optional[Callable[[ErrorDialog], None]] = None) -> None:
        super().__init__(parent_widget)
        self._parent = parent_widget
        self._show = show or (lambda dialog: dialog.open())  # tests pass their own
        self.dialog: Optional[ErrorDialog] = None
        self.shown = 0
        self.arrived.connect(self._arrived)  # queued when emitted from a worker thread

    def report(self, details: str) -> None:
        """Safe to call from any thread (this is what `logs.set_reporter` gets)."""
        self.arrived.emit(details)

    @Slot(str)
    def _arrived(self, details: str) -> None:
        if self.dialog is not None and self.dialog.isVisible():
            self.dialog.add(details)
            return
        if self.shown >= MAX_SHOWN:
            return  # still in the log; a window every few seconds would make the app unusable
        self.shown += 1
        if self.dialog is not None:
            self.dialog.deleteLater()
        self.dialog = ErrorDialog(details, self._parent)
        self._show(self.dialog)
