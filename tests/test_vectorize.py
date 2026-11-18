"""Trace to vector: the tracer, the SVG and PDF files, the command line and the window."""

from __future__ import annotations

import os
import re
import time

import numpy as np
import pytest
from PIL import Image, ImageDraw

from colorroom import cli
from colorroom.core import vectorize
from colorroom.core.index import AnalysisCancelled
from colorroom.core.vectorize import TraceError, TraceSettings, trace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

NAVY, ORANGE, GOLD = "#1F3A5F", "#E4572E", "#F3A712"


def logo(size=(400, 250)) -> np.ndarray:
    """A small antialiased logo: a ring, a rounded box with a hole, a triangle, on white."""
    width, height = size
    scale = 4  # draw big and shrink, like a real antialiased logo
    image = Image.new("RGBA", (width * scale, height * scale), "white")
    draw = ImageDraw.Draw(image)
    s = scale
    draw.ellipse((30 * s, 30 * s, 180 * s, 180 * s), fill=ORANGE)
    draw.ellipse((70 * s, 70 * s, 140 * s, 140 * s), fill="white")
    draw.rounded_rectangle((200 * s, 40 * s, 370 * s, 150 * s), 20 * s, fill=NAVY)
    draw.rectangle((240 * s, 70 * s, 300 * s, 120 * s), fill="white")
    draw.polygon([(225 * s, 225 * s), (300 * s, 165 * s), (375 * s, 225 * s)], fill=GOLD)
    return np.array(image.resize(size, Image.Resampling.LANCZOS))


def rasterize(svg: str, width: int, height: int) -> np.ndarray:
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QByteArray, QRectF
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    image = QImage(width, height, QImage.Format.Format_RGBA8888)
    image.fill(QColor(0, 0, 0, 0))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, width, height))
    painter.end()
    data = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.sizeInBytes())
    return data.reshape(height, image.bytesPerLine() // 4, 4)[:, :width].copy()


def color_mask(rgba: np.ndarray, color: str, limit: int = 60) -> np.ndarray:
    key = int(color.lstrip("#"), 16)
    target = np.array([(key >> 16) & 255, (key >> 8) & 255, key & 255])
    near = np.abs(rgba[:, :, :3].astype(int) - target).sum(axis=2) < limit
    return near & (rgba[:, :, 3] > 128)


def overlap(first: np.ndarray, second: np.ndarray) -> float:
    return (first & second).sum() / max(1, (first | second).sum())


# --------------------------------------------------------------------------------------
# Tracing
# --------------------------------------------------------------------------------------


def test_finds_the_logo_colors_with_background_at_the_bottom():
    art = trace(logo(), TraceSettings(count=4))
    assert len(art.layers) == 4
    assert art.layers[0].color in ("#FFFFFF", "#FEFEFE")  # the background is drawn first
    found = art.colors[1:]
    for wanted in (NAVY, ORANGE, GOLD):
        key = int(wanted[1:], 16)
        assert any(
            sum(abs(((int(c[1:], 16) >> shift) & 255) - ((key >> shift) & 255)) for shift in (16, 8, 0)) <= 12
            for c in found
        ), wanted


def test_exact_colors_are_used_as_given():
    art = trace(logo(), TraceSettings(colors=("#ffffff", NAVY, ORANGE, GOLD)))
    assert sorted(art.colors) == sorted(["#FFFFFF", NAVY, ORANGE, GOLD])


def test_shapes_match_the_image():
    rgba = logo()
    art = trace(rgba, TraceSettings(colors=("#FFFFFF", NAVY, ORANGE, GOLD), drop_background=True))
    drawn = rasterize(vectorize.to_svg(art), rgba.shape[1], rgba.shape[0])
    for color in (NAVY, ORANGE, GOLD):
        assert overlap(color_mask(drawn, color), color_mask(rgba, color)) > 0.95, color


def test_holes_and_background_become_transparent():
    rgba = logo()
    art = trace(rgba, TraceSettings(count=4, drop_background=True))
    assert len(art.layers) == 3
    drawn = rasterize(vectorize.to_svg(art), rgba.shape[1], rgba.shape[0])
    assert drawn[105, 105, 3] == 0  # the middle of the ring
    assert drawn[95, 270, 3] == 0  # the window in the box
    assert drawn[5, 5, 3] == 0  # the background
    assert drawn[100, 40, 3] == 255  # the ring itself


def test_straight_edges_stay_straight_and_corners_sharp():
    rgba = np.zeros((120, 160, 4), dtype=np.uint8)
    rgba[:, :, 3] = 255
    rgba[20:100, 30:130, :3] = 200
    art = trace(rgba, TraceSettings(count=2, drop_background=True))
    (path,) = art.layers[0].paths
    assert [command[0] for command in path] == ["M", "L", "L", "L", "L"]
    corners = sorted((round(c[-2]), round(c[-1])) for c in path[1:])
    assert corners == sorted([(30, 20), (130, 20), (130, 100), (30, 100)])


def test_circles_come_out_as_smooth_curves():
    rgba = np.zeros((200, 200, 4), dtype=np.uint8)
    yy, xx = np.mgrid[:200, :200]
    rgba[:, :, 3] = 255
    rgba[(xx - 100) ** 2 + (yy - 100) ** 2 < 70**2, :3] = 255
    art = trace(rgba, TraceSettings(count=2, drop_background=True))
    (path,) = art.layers[0].paths
    assert all(command[0] in ("M", "C") for command in path)
    assert len(path) < 20  # a handful of curves, not hundreds of points
    sampled = []
    for previous, command in zip(path, path[1:]):
        p0 = np.array(previous[-2:])
        c1, c2, p3 = np.array(command[1:3]), np.array(command[3:5]), np.array(command[5:7])
        for t in np.linspace(0, 1, 9):
            sampled.append((1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * c1 + 3 * (1 - t) * t * t * c2 + t**3 * p3)
    radius = np.hypot(*(np.array(sampled) - 100).T)
    assert np.abs(radius - 70).max() < 1.2


def test_specks_are_left_out():
    rgba = np.full((100, 100, 4), 255, dtype=np.uint8)
    rgba[10:12, 10:12, :3] = 0  # 4 px of dust
    rgba[40:80, 40:80, :3] = 0
    art = trace(rgba, TraceSettings(count=2, speckle=16, drop_background=True))
    assert art.shape_count == 1


def test_transparent_images_keep_their_transparency():
    rgba = np.zeros((80, 80, 4), dtype=np.uint8)
    rgba[20:60, 20:60] = (10, 120, 200, 255)
    art = trace(rgba, TraceSettings(count=3))
    assert art.colors == ["#0A78C8"]


def test_big_images_are_traced_smaller_but_drawn_full_size():
    rgba = logo((800, 500))
    art = trace(rgba, TraceSettings(count=4, max_side=400))
    assert (art.width, art.height) == (800, 500)
    xs = [c[-2] for layer in art.layers for path in layer.paths for c in path]
    assert max(xs) > 700


def test_nothing_visible_is_an_error():
    with pytest.raises(TraceError):
        trace(np.zeros((10, 10, 4), dtype=np.uint8))


def test_cancel_stops_the_trace():
    with pytest.raises(AnalysisCancelled):
        trace(logo(), TraceSettings(), cancelled=lambda: True)


def test_progress_is_reported():
    seen = []
    trace(logo(), TraceSettings(), progress=lambda fraction, text: seen.append(fraction))
    assert seen[0] == 0.0 and seen[-1] == 1.0 and seen == sorted(seen)


# --------------------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------------------


def test_svg_has_one_named_shape_per_color(tmp_path):
    art = trace(logo(), TraceSettings(count=4))
    target = vectorize.save_vector(art, tmp_path / "logo.svg", "Logo <test>")
    text = target.read_text(encoding="utf-8")
    assert text.count("<path ") == 4
    assert 'id="color-1F3A5F"' in text or re.search(r'id="color-1[EF]3[9AB]5[EF]"', text)
    assert "<title>Logo &lt;test&gt;</title>" in text
    assert 'viewBox="0 0 400 250"' in text


def test_pdf_is_a_valid_one_page_file(tmp_path):
    art = trace(logo(), TraceSettings(count=4))
    target = vectorize.save_vector(art, tmp_path / "logo.pdf", "Logo (test)")
    data = target.read_bytes()
    assert data.startswith(b"%PDF-1.4") and data.rstrip().endswith(b"%%EOF")
    pdfium = pytest.importorskip("pypdfium2")
    document = pdfium.PdfDocument(str(target))
    assert len(document) == 1
    width, height = document[0].get_size()
    assert (round(width), round(height)) == (400, 250)
    picture = np.array(document[0].render(scale=1).to_pil().convert("RGBA"))
    assert overlap(color_mask(picture, NAVY, 80), color_mask(logo(), NAVY, 80)) > 0.9
    document.close()


def test_unknown_format_is_refused(tmp_path):
    art = trace(logo(), TraceSettings(count=2))
    with pytest.raises(ValueError):
        vectorize.save_vector(art, tmp_path / "logo.eps")


# --------------------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------------------


def test_command_line_vectorize(tmp_path, capsys):
    source = tmp_path / "logo.png"
    Image.fromarray(logo()).save(source)
    target = tmp_path / "logo.svg"
    code = cli.main(["vectorize", str(source), "-o", str(target), "-n", "4", "--no-background"])
    assert code == 0
    assert target.read_text(encoding="utf-8").count("<path ") == 3
    assert "3 colors" in capsys.readouterr().out
    exact = tmp_path / "exact.pdf"
    code = cli.main(["vectorize", str(source), "-o", str(exact), "--use", NAVY, "--use", "#FFFFFF"])
    assert code == 0 and exact.read_bytes().startswith(b"%PDF")


# --------------------------------------------------------------------------------------
# Window
# --------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from colorroom.ui.theme import apply_theme

    application = QApplication.instance() or QApplication([])
    apply_theme(application)
    return application


def test_window_traces_and_saves(app, tmp_path):
    from colorroom.ui.main_window import MainWindow

    window = MainWindow(persist=False)
    window.resize(1460, 940)
    window.show()
    assert not window.vectorize_action.isEnabled()
    window.open_sample()
    deadline = time.monotonic() + 30
    while window.index is None or window.is_busy():
        app.processEvents()
        time.sleep(0.005)
        assert time.monotonic() < deadline
    assert window.vectorize_action.isEnabled() and window.vector_button.isEnabled()

    dialog = window.open_vectorize()
    dialog.wait_until_traced()
    assert dialog.art is not None and dialog.svg_button.isEnabled()
    first = dialog.art

    dialog.palette_radio.setChecked(True)
    dialog.wait_until_traced()
    assert dialog.art is not first
    assert set(dialog.art.colors) <= set(window.palette.colors)

    saved = dialog.save("svg", str(tmp_path / "trace"))
    assert saved == tmp_path / "trace.svg" and saved.read_text(encoding="utf-8").startswith("<?xml")
    assert dialog.save("pdf", str(tmp_path / "trace.pdf")).read_bytes().startswith(b"%PDF")
    dialog.close()
    app.processEvents()
    window.close()
    app.processEvents()


def test_dialog_never_saves_over_the_opened_file(app, tmp_path):
    # Review fix (Opus 5.5, 2026-11-18): like every other Colorroom export, the original stays as it is.
    from colorroom.ui.vectorize_dialog import VectorizeDialog

    original = tmp_path / "artwork.pdf"
    original.write_bytes(b"%PDF-1.4 original")
    dialog = VectorizeDialog(logo(), "artwork", source=str(original))
    dialog.wait_until_traced()
    assert dialog.save("pdf", str(original)) is None
    assert original.read_bytes() == b"%PDF-1.4 original"
    assert "original" in dialog.status.text()
    assert dialog.save("pdf", str(tmp_path / "artwork-vector.pdf")) is not None
    dialog.close()
    app.processEvents()
