"""The log file and the "Something went wrong" window (launch plan L0, Opus 5.5, 2026-11-21)."""

from __future__ import annotations

import os
import sys
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no window appears while testing

pytest.importorskip("PySide6")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from colorroom import __version__, logs  # noqa: E402
from colorroom.ui import error_dialog  # noqa: E402
from colorroom.ui.error_dialog import ErrorDialog, ErrorReports  # noqa: E402
from colorroom.ui.tasks import Task  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def started(tmp_path, monkeypatch):
    """Logging started into a temporary folder, and fully undone after the test."""
    monkeypatch.setenv("COLORROOM_LOG_DIR", str(tmp_path / "logs"))
    folder = logs.start_logging()
    yield folder
    logs.stop_logging()


def settle(app, condition=lambda: False, seconds: float = 2.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)


def log_text(folder) -> str:
    for handler in logs.LOG.handlers:
        handler.flush()
    return (folder / logs.LOG_NAME).read_text(encoding="utf-8")


def test_the_log_folder_can_be_moved(tmp_path, monkeypatch):
    monkeypatch.setenv("COLORROOM_LOG_DIR", str(tmp_path / "here"))
    assert logs.log_folder() == tmp_path / "here"
    monkeypatch.delenv("COLORROOM_LOG_DIR")
    if sys.platform == "win32":
        assert logs.log_folder().parts[-2:] == ("ColorroomFABLE", "logs")


def test_nothing_is_written_until_logging_starts(tmp_path, monkeypatch):
    monkeypatch.setenv("COLORROOM_LOG_DIR", str(tmp_path / "logs"))
    logs.LOG.error("before start")
    assert not (tmp_path / "logs").exists()


def test_start_writes_the_version_and_stop_puts_the_hooks_back(started):
    assert sys.excepthook is logs._excepthook
    assert threading.excepthook is logs._thread_excepthook
    assert logs.start_logging() == started  # a second start changes nothing
    assert "started" in log_text(started) and __version__ in log_text(started)
    assert (started / logs.CRASH_NAME).exists()
    logs.stop_logging()
    assert sys.excepthook is not logs._excepthook
    assert threading.excepthook is not logs._thread_excepthook


def test_an_unexpected_error_is_logged_and_reported(started):
    heard = []
    logs.set_reporter(heard.append)
    try:
        raise ValueError("a broken thing")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    assert len(heard) == 1
    assert "ValueError: a broken thing" in heard[0] and __version__ in heard[0]
    assert "a broken thing" in log_text(started)


def test_an_error_on_a_worker_thread_is_logged_and_reported(started):
    heard = []
    logs.set_reporter(heard.append)

    def fail():
        raise RuntimeError("worker broke")

    worker = threading.Thread(target=fail, name="Analysis")
    worker.start()
    worker.join()
    assert heard and "RuntimeError: worker broke" in heard[0]
    assert "in Analysis" in log_text(started)


def test_a_broken_reporter_never_hides_the_error(started):
    def broken(_text):
        raise OSError("no window")

    logs.set_reporter(broken)
    try:
        raise KeyError("lost?")
    except KeyError:
        sys.excepthook(*sys.exc_info())
    text = log_text(started)
    assert "KeyError" in text and "Could not show the error message" in text


def test_an_error_inside_a_qt_slot_reaches_the_log(app, started):
    """The packaged app has no console: errors in Qt callbacks must not vanish."""
    heard = []
    logs.set_reporter(heard.append)

    def slot():
        raise ZeroDivisionError("slot broke")

    QTimer.singleShot(0, slot)
    settle(app, lambda: bool(heard))
    assert heard and "ZeroDivisionError: slot broke" in heard[0]
    assert "slot broke" in log_text(started)


def test_a_failed_background_task_is_logged(app, started):
    def work(progress, cancelled):
        raise ValueError("task broke")

    task = Task(7, work)
    failures = []
    task.signals.failed.connect(lambda task_id, error: failures.append((task_id, error)))
    task.run()  # on this thread: the same code the pool runs
    settle(app, lambda: bool(failures))
    assert failures and failures[0][0] == 7 and isinstance(failures[0][1], ValueError)
    text = log_text(started)
    assert "Background task 7 failed" in text and "task broke" in text


def test_the_dialog_hides_details_until_asked_and_copies_them(app):
    dialog = ErrorDialog("Colorroom FABLE 9\nTraceback: boom")
    assert dialog.windowTitle() == "Something went wrong"
    assert "never saved over" in dialog.text.text()
    assert not dialog.details.isVisibleTo(dialog)
    dialog.toggle_details()
    assert dialog.details.isVisibleTo(dialog) and dialog.show_button.text() == "Hide details"
    dialog.copy_details()
    assert QGuiApplication.clipboard().text() == "Colorroom FABLE 9\nTraceback: boom"
    assert dialog.copy_button.text() == "Copied"
    dialog.add("second")
    assert "2 times" in dialog.count_label.text() and "second" in dialog.details_text()
    dialog.deleteLater()


def test_reports_from_a_worker_open_one_window_at_a_time(app, monkeypatch):
    from PySide6.QtWidgets import QWidget

    parent = QWidget()
    opened = []

    def show(dialog):
        opened.append(dialog)
        dialog.show()

    reports = ErrorReports(parent, show=show)
    worker = threading.Thread(target=reports.report, args=("first error",))
    worker.start()
    worker.join()
    settle(app, lambda: bool(opened))
    assert len(opened) == 1 and "first error" in opened[0].details_text()

    reports.report("second error")  # the window is still open: counted, not stacked
    settle(app, lambda: opened[0].extra == 1)
    assert len(opened) == 1 and "second error" in opened[0].details_text()

    opened[0].close()
    monkeypatch.setattr(error_dialog, "MAX_SHOWN", 2)
    reports.report("third error")
    settle(app, lambda: len(opened) == 2)
    opened[1].close()
    reports.report("fourth error")  # over the limit: only the log has it
    settle(app, seconds=0.1)
    assert len(opened) == 2
    parent.deleteLater()


def test_the_window_shows_reports_and_lets_go_when_closed(app, monkeypatch):
    from colorroom.ui.main_window import MainWindow

    window = MainWindow(persist=False)
    opened = []
    reports = window.attach_error_reports()
    reports._show = opened.append
    assert logs._reporter == reports.report
    reports.report("from the app")
    settle(app, lambda: bool(opened))
    assert opened and "from the app" in opened[0].details_text()
    help_items = [item.text() for item in window.menuBar().actions()[-1].menu().actions()]
    assert "Open &log folder" in help_items
    window.close()
    assert logs._reporter is None and window.error_reports is None
