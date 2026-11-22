"""Shared helpers for the tests."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from colorroom.core.index import ColorIndex

FIXTURES = Path(__file__).parent / "fixtures"
IMAGE_NAMES = sorted(path.stem for path in (FIXTURES / "images").glob("*.png"))


def load_rgba(name: str) -> np.ndarray:
    return np.array(Image.open(FIXTURES / "images" / f"{name}.png").convert("RGBA"), dtype=np.uint8)


def load_expected(name: str) -> dict:
    return json.loads((FIXTURES / "expected" / f"{name}.json").read_text(encoding="utf-8"))


def sha1_u32(values) -> str:
    """SHA-1 of the values as little-endian 32-bit integers (matches tools/make_fixtures.mjs)."""
    return hashlib.sha1(np.asarray(values, dtype="<u4").tobytes()).hexdigest()


_cache: dict[str, ColorIndex] = {}


def build_index(name: str) -> ColorIndex:
    if name not in _cache:
        _cache[name] = ColorIndex.build(load_rgba(name))
    return _cache[name]


@pytest.fixture(params=IMAGE_NAMES)
def case(request):
    """(image name, its ColorIndex, what Colorroom 1.7 produced for it)."""
    name = request.param
    return name, build_index(name), load_expected(name)


@pytest.fixture
def sample_index() -> ColorIndex:
    return build_index("sample")


@pytest.fixture
def blobs_index() -> ColorIndex:
    return build_index("blobs")


@pytest.fixture(autouse=True)
def _free_main_windows():
    """Delete every main window a test made, once the test and its own fixtures are done.

    A closed window otherwise stays in memory with its ~600 widgets, and every theme switch
    restyles all widgets still alive, so each test got slower than the one before (15 s per test
    by the end of the run). No test shares a window with another test."""
    yield
    module = sys.modules.get("colorroom.ui.main_window")
    if module is None:  # this test never touched the interface
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        return
    for widget in app.topLevelWidgets():
        if isinstance(widget, module.MainWindow):
            widget.close()
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
