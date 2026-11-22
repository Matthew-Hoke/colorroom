"""The app's log file: what went wrong, kept on this computer so a problem can be explained later.

Made by Opus 5.5 on 2026-11-21 (launch plan L0).

The packaged app has no console, so without this an unexpected error would vanish without a
trace. ``start_logging()`` (called once by the window app, never by tests or the command line):

- writes ``colorroom.log`` (rotating, at most 4 × 1 MB) in the log folder;
- catches unexpected errors on any thread, writes their details, and hands a short report to the
  window (``set_reporter``) so it can show a plain message with "Copy details";
- turns on ``faulthandler`` so even a hard crash leaves its last steps in ``crash.log``.

Nothing is ever sent anywhere. The log can name files the user opened (in error messages), so it
stays in the user's own app-data folder: ``%LOCALAPPDATA%\\ColorroomFABLE\\logs`` on Windows.
``COLORROOM_LOG_DIR`` overrides the folder (used by the tests).
"""

from __future__ import annotations

import faulthandler
import logging
import logging.handlers
import os
import platform
import sys
import threading
import traceback
from pathlib import Path
from typing import Callable, Optional

from . import APP_NAME, __version__

LOG = logging.getLogger("colorroom")
LOG.addHandler(logging.NullHandler())  # silent until start_logging(), so tests print nothing

LOG_NAME = "colorroom.log"
CRASH_NAME = "crash.log"
MAX_BYTES = 1_000_000
BACKUPS = 3

_reporter: Optional[Callable[[str], None]] = None
_started: Optional[Path] = None
_crash_file = None  # kept open for faulthandler for the whole run
_previous_hooks: tuple = ()
_faulthandler_was_on = False


def log_folder() -> Path:
    """Where the log files go (not created here)."""
    override = os.environ.get("COLORROOM_LOG_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "ColorroomFABLE" / "logs"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "ColorroomFABLE"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "ColorroomFABLE" / "logs"


def set_reporter(reporter: Optional[Callable[[str], None]]) -> None:
    """The window's way to hear about unexpected errors. It is called with the details text,
    possibly from a worker thread, so it must hand the work to the interface thread itself."""
    global _reporter
    _reporter = reporter


def details(kind, value, tb) -> str:
    """The text a user copies when something goes wrong: versions plus the error's traceback."""
    lines = [
        f"{APP_NAME} {__version__}",
        f"Python {platform.python_version()} on {platform.platform(terse=True)}",
        "",
        "".join(traceback.format_exception(kind, value, tb)).rstrip(),
    ]
    return "\n".join(lines)


def _report(kind, value, tb, where: str) -> None:
    text = details(kind, value, tb)
    LOG.error("Unexpected error %s\n%s", where, text)
    reporter = _reporter
    if reporter is not None:
        try:
            reporter(text)
        except Exception:  # the report itself failed: the log already has the details
            LOG.exception("Could not show the error message")


def _excepthook(kind, value, tb) -> None:
    if issubclass(kind, KeyboardInterrupt):
        sys.__excepthook__(kind, value, tb)
        return
    _report(kind, value, tb, "in the app")


def _thread_excepthook(args) -> None:
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread is not None else "a worker"
    _report(args.exc_type, args.exc_value, args.exc_traceback, f"in {name}")


def start_logging() -> Optional[Path]:
    """Start the log file and the error hooks. Returns the log folder, or None when it cannot be
    written (the app still runs; errors then go nowhere, exactly as before)."""
    global _started, _crash_file, _previous_hooks, _faulthandler_was_on
    if _started is not None:
        return _started
    folder = log_folder()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(folder / LOG_NAME, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
    except OSError:
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    LOG.addHandler(handler)
    LOG.setLevel(logging.INFO)
    _faulthandler_was_on = faulthandler.is_enabled()
    try:
        _crash_file = open(folder / CRASH_NAME, "a", encoding="utf-8")  # noqa: SIM115 (open for the whole run)
        faulthandler.enable(file=_crash_file)
    except (OSError, RuntimeError, ValueError):
        _crash_file = None
    _previous_hooks = (sys.excepthook, threading.excepthook)
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook
    LOG.info("%s %s started (Python %s, %s)", APP_NAME, __version__, platform.python_version(), platform.platform(terse=True))
    _started = folder
    return folder


def stop_logging() -> None:
    """Undo start_logging (for tests)."""
    global _started, _crash_file, _previous_hooks
    if _previous_hooks:
        sys.excepthook, threading.excepthook = _previous_hooks
        _previous_hooks = ()
    if _crash_file is not None:
        faulthandler.disable()
        _crash_file.close()
        _crash_file = None
        if _faulthandler_was_on and sys.__stderr__ is not None:
            faulthandler.enable(file=sys.__stderr__)  # give the test runner its own back
    for handler in list(LOG.handlers):
        if isinstance(handler, logging.handlers.RotatingFileHandler):
            LOG.removeHandler(handler)
            handler.close()
    set_reporter(None)
    _started = None
