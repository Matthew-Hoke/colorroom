"""Tests for the heavy work behind Your project: reading a file, finding its main colors.

Made by Fable 5.2 (2026-11-26). `core/project_file.py` runs on background threads, so it must
work without any window, and give the same answers as the window's plain methods.
"""

from __future__ import annotations

import subprocess
import sys

import numpy as np
import pytest
from PIL import Image

from colorroom.core import project_file
from colorroom.core import project as rules
from colorroom.core.index import ImageError

NAVY, RED = (16, 42, 84), (224, 69, 47)


def two_halves(width=300, height=200) -> np.ndarray:
    picture = np.full((height, width, 4), 255, dtype=np.uint8)
    picture[:, : width // 2, :3] = NAVY
    picture[:, width // 2 :, :3] = RED
    return picture


def test_the_module_needs_no_window():
    code = "import sys; import colorroom.core.project_file; print([m for m in sys.modules if m.split('.')[0] == 'PySide6'])"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and done.stdout.strip() == "[]", done.stdout + done.stderr


def test_analyse_finds_the_main_colors_and_respects_boxes():
    picture = two_halves()
    plain = project_file.analyse(picture, [], [], None)
    assert set(plain.layers.colors) == {"#102A54", "#E0452F"} and len(plain.suggested) == len(plain.layers.colors)
    assert plain.photo_area is None and plain.manual_mask is None and plain.left_out == [] and not plain.everything_left_out
    boxed = project_file.analyse(picture, [], [(0.5, 0.0, 1.0, 1.0)], None)  # the right half is left alone
    assert boxed.manual == [(0.5, 0.0, 1.0, 1.0)] and boxed.left_out == [(0.5, 0.0, 1.0, 1.0)]
    assert boxed.layers.colors == ["#102A54"] and boxed.manual_mask[:, 150:].all() and not boxed.manual_mask[:, :150].any()
    everything = project_file.analyse(picture, [], [(0.0, 0.0, 1.0, 1.0)], None)
    assert everything.everything_left_out


def test_when_photoshop_writes_the_file_exactly_its_pictures_stay():
    picture = two_halves()
    pictures = np.zeros(picture.shape[:2], dtype=bool)
    pictures[:, 150:] = True  # a pixel layer over the right half
    photos = np.zeros(picture.shape[:2], dtype=bool)
    photos[:50, :50] = True  # the file's own photo layer
    ours = project_file.analyse(picture, [], [], None, photos, pictures, layers_stay=False)
    assert ours.photo_area is not None and ours.photo_area[:50, :50].all() and not ours.photo_area[:, 150:].any()
    theirs = project_file.analyse(picture, [], [], None, photos, pictures, layers_stay=True)
    assert np.array_equal(theirs.photo_area, pictures) and theirs.layers.colors == ["#102A54"] and not theirs.whole
    nothing = project_file.analyse(picture, [], [], None, None, None, layers_stay=True)  # a file of shapes only
    assert nothing.photo_area is None and len(nothing.layers.colors) == 2


def test_prepare_shrinks_scales_the_masks_and_analyses():
    picture = two_halves(600, 400)
    pictures = np.zeros((40, 60), dtype=bool)  # masks come at any size
    pictures[:, 30:] = True
    half = lambda rgba: np.ascontiguousarray(rgba[::2, ::2])  # noqa: E731 - a stand-in for the window's smooth scaling
    prepared = project_file.prepare(picture, None, None, pictures, layers_stay=True, shrink=half)
    assert prepared.source.shape == (200, 300, 4) and prepared.doc_pictures.shape == (200, 300) and prepared.doc_photos is None
    assert prepared.layers_stay and prepared.analysis.layers.colors == ["#102A54"]
    assert prepared.analysis.layers.rgba.shape == prepared.source.shape
    same = project_file.analyse(prepared.source, prepared.found, [], None, None, prepared.doc_pictures, True)
    assert same.layers.colors == prepared.analysis.layers.colors and np.array_equal(same.photo_area, prepared.analysis.photo_area)
    unshrunk = project_file.prepare(picture, None)
    assert unshrunk.source.shape == picture.shape and not unshrunk.layers_stay


def test_read_file_reads_pictures_documents_and_says_no_in_plain_words(tmp_path):
    png = tmp_path / "halves.png"
    Image.fromarray(two_halves(), "RGBA").save(png)
    opened = project_file.read_file(str(png))
    assert opened.document is None and opened.rgba.shape == (200, 300, 4) and opened.page == 0 and opened.prepared is None
    assert opened.facts.line().startswith("300 × 200")

    psd_tools = pytest.importorskip("psd_tools")
    psd = psd_tools.PSDImage.new("RGB", (300, 200), color=(255, 255, 255))
    psd.append(psd.create_pixel_layer(Image.fromarray(two_halves()[..., :3], "RGB"), name="Page"))
    poster = tmp_path / "poster.psd"
    psd.save(str(poster))
    opened = project_file.read_file(str(poster))
    try:
        assert opened.document is not None and opened.name == "poster.psd" and opened.pictures is not None and opened.pictures.all()
        again = project_file.read_page(opened.document, str(poster), 0)
        assert np.array_equal(again.rgba, opened.rgba) and again.page == 0
    finally:
        opened.document.close()

    indd = tmp_path / "brochure.indd"
    indd.write_bytes(b"not really")
    with pytest.raises(ImageError) as problem:
        project_file.read_file(str(indd))
    assert str(problem.value) == rules.indd_message(False)

    class InDesign:
        def preview(self, path, progress, cancelled):
            return two_halves(60, 40)

    links = {"indd": InDesign(), "idml": InDesign()}
    assert project_file.idml_readable(links, {"idml": True}) and not project_file.idml_readable(links, {})
    drawn = project_file.read_file(str(indd), links, {"indd": True, "idml": True})
    assert drawn.rgba.shape == (40, 60, 4) and drawn.document is None and drawn.facts.line().startswith("60 × 40")
