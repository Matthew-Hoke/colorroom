"""Tests for the links between Your project and the design programs (made by Opus 5.5).

No design program is used here: a stand-in bridge records what it is asked. The live round
trips are in tests/test_bridge_*.py and tests/test_app_links_live.py.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("psd_tools")
pytest.importorskip("PySide6")

from PIL import Image  # noqa: E402
from psd_tools import PSDImage  # noqa: E402

from colorroom.core import app_links, file_export  # noqa: E402
from colorroom.core.bridges import ApplyReport, BridgeError  # noqa: E402
from colorroom.core.file_export import Recipe  # noqa: E402
from colorroom.core.manifest import Manifest, ManifestLayer  # noqa: E402
from colorroom.core.project import ExportRequest  # noqa: E402

NAVY, WHITE, BLACK, YELLOW = "#0B295F", "#FFFFFF", "#000000", "#E6C828"


def test_exact_colors_move_exactly_as_the_preview_moves_them():
    recipe = Recipe([BLACK, YELLOW], [WHITE, NAVY])
    mapping = app_links.exact_mapping(["#000000", "#E6C828", "#e6c828", "#E6C829"], recipe)
    assert mapping["#000000"] == WHITE and mapping["#E6C828"] == NAVY
    assert mapping["#E6C829"] == NAVY  # one level off the main color still lands on its target
    strip = np.array([[[0, 0, 0, 255], [230, 200, 40, 255]]], dtype=np.uint8)
    preview = file_export.recolor_pixels(strip, recipe)
    assert mapping["#000000"] == "#%02X%02X%02X" % tuple(preview[0, 0, :3])
    assert app_links.exact_mapping(["#123456"], Recipe([BLACK], [None])) == {}  # nothing moves
    assert app_links.exact_mapping([], recipe) == {}
    boxed = Recipe([BLACK, YELLOW], [WHITE, NAVY], [(0, 0, 1, 1)])  # boxes are about pictures only
    assert app_links.exact_mapping(["#000000"], boxed) == {"#000000": WHITE}


class FakeBridge:
    """Records what the program would be asked."""

    def __init__(self, colors, installed=True):
        self.colors, self.installed, self.applied = colors, installed, []

    def available(self):
        return self.installed

    def read(self, path, *, work_dir=None, preview=True, leave_open=False):
        layer = ManifestLayer(1, "Title", "Title", "text", True, False, None, [("text", color) for color in self.colors])
        return Manifest(Path(str(path)), "Photoshop", "27", os.path.basename(str(path)), "RGB", 10, 10, None, [layer], [])

    def apply(self, source_path, mapping, save_as=None, *, option="A", **options):
        self.applied.append((str(source_path), dict(mapping), option))
        self.options = options
        report = ApplyReport("Photoshop", str(source_path), str(source_path).replace(".psd", " - Colorroom A.psd"), dict(mapping))
        return report


def request_for(path, recipe):
    return ExportRequest(str(path), "psd", 0, recipe, path.with_name("x - Colorroom.psd"), (WHITE, NAVY), {})


def test_a_link_reads_exact_colors_then_lets_the_program_write(tmp_path):
    bridge = FakeBridge(["#000000", "#E6C828", "#FF0000"])
    link = app_links.ProgramLink("Photoshop", lambda: bridge, work_dir=tmp_path)
    assert link.available()
    steps = []
    report = link.export(request_for(tmp_path / "poster.psd", Recipe([BLACK, YELLOW], [WHITE, NAVY])), lambda f, t: steps.append(t))
    (path, mapping, option), = bridge.applied
    assert path.endswith("poster.psd") and option == "A"
    assert mapping["#000000"] == WHITE and mapping["#E6C828"] == NAVY
    assert report.saved.endswith("poster - Colorroom A.psd")
    assert any("exact colors" in step for step in steps) and any("changing" in step for step in steps)


def test_nothing_to_change_says_so_and_asks_nothing(tmp_path):
    bridge = FakeBridge(["#336699"])
    link = app_links.ProgramLink("Photoshop", lambda: bridge, work_dir=tmp_path)
    with pytest.raises(BridgeError, match="None of the exact colors"):
        link.export(request_for(tmp_path / "poster.psd", Recipe([BLACK], [None])))
    assert bridge.applied == []


def test_a_program_that_is_not_installed_is_not_offered(tmp_path):
    assert not app_links.ProgramLink("Photoshop", lambda: FakeBridge([], installed=False)).available()

    def broken():
        raise RuntimeError("no COM here")

    assert not app_links.ProgramLink("Photoshop", broken).available()
    links = app_links.program_links(start=False)
    assert set(links) == {"psd", "psb", "ai", "indd", "idml"}
    assert links["psd"] is links["psb"] and links["indd"] is links["idml"]
    assert callable(getattr(links["indd"], "preview", None)) and not hasattr(links["psd"], "preview")


# ---- Photoshop, tone first (launch plan R6) --------------------------------------------------

#: The Photoshop test document's main colors, and a new palette (#457B9D keeps its color).
TONE_RECIPE = Recipe(["#FFFFFF", "#E63946", "#1D3557", "#457B9D"], ["#F4EBD0", "#E76F51", "#1B2A4A", None])


def _recorded_manifest():
    """What Photoshop read from tests/fixtures/photoshop_make_test_doc.jsx's document."""
    import json

    from colorroom.core.bridges.photoshop_win import manifest_from

    answer = json.loads((Path(__file__).parent / "fixtures" / "photoshop_read_answer.json").read_text(encoding="utf-8"))
    return manifest_from(answer, "a.psd")


def test_tone_plan_gives_flat_colors_exact_palette_hexes():
    plan = app_links.tone_plan(_recorded_manifest(), TONE_RECIPE)
    assert plan.parts[7] == {"adj/0/solidColorLayer/color": "#E76F51"}  # Solid fill, a table color
    assert plan.parts[18] == {"text/textStyleRange/0/textStyle/color": "#1B2A4A"}  # Caption
    assert plan.parts[9] == {"stroke/strokeStyleContent/color": "#1B2A4A"}  # the fill #457B9D stays
    assert plan.parts[16]["text/textStyleRange/0/textStyle/color"] == "#1B2A4A"  # #111827: not in the table, by lightness
    flat = [new for keys in plan.parts.values() for key, new in keys.items() if "/gradient/" not in key]
    assert set(flat) <= set(TONE_RECIPE.targets) - {None}
    assert plan.mapping["#E63946"] == "#E76F51" and "#457B9D" not in plan.mapping
    assert "fx/solidFill/color" not in plan.parts.get(12, {})  # the Badge overlay belongs to #457B9D, which stays


def test_tone_plan_keeps_every_gradients_order():
    from colorroom.core.tonemap import lab_of

    manifest = _recorded_manifest()
    plan = app_links.tone_plan(manifest, TONE_RECIPE)
    gradient_map = manifest.layer(6)
    stops = [plan.parts[6].get(part.key, part.hex) for part in gradient_map.parts]
    assert stops == ["#1B2A4A", "#E76F51", "#F4EBD0"]  # dark to light, exact palette colors
    flipped = Recipe(["#1D3557", "#F1FAEE"], ["#F4EBD0", "#1B2A4A"])  # the dark stop takes a light role
    stops = [app_links.tone_plan(manifest, flipped).parts[6].get(part.key, part.hex) for part in gradient_map.parts]
    lightness = lab_of(stops)[:, 0]
    assert lightness[0] < lightness[1] < lightness[2]  # still dark to light: photos never turn negative


def test_tone_plan_tones_picture_layers_unless_left_alone():
    manifest = _recorded_manifest()
    plan = app_links.tone_plan(manifest, TONE_RECIPE)
    assert plan.tone["layers"] == [12, 5, 4, 2, 1]  # Badge (Photoshop skips it: an overlay covers it), Gray ramp, Smart photo, Photo pixels, Background
    assert plan.tone["bw"]["red"] == 48 and plan.tone["stops"][0][0] == 0 and plan.tone["stops"][-1][0] == 4096
    assert plan.toned == 5 and plan.count == sum(len(keys) for keys in plan.parts.values())
    photo = manifest.layer(2).bounds
    alone = Recipe(TONE_RECIPE.colors, TONE_RECIPE.targets, [tuple(photo)])
    assert app_links.tone_plan(manifest, alone).tone["layers"] == [12, 5, 4, 1]
    nothing = app_links.tone_plan(manifest, Recipe(TONE_RECIPE.colors, [None] * 4))
    assert nothing.empty and nothing.tone is None


class RecordedBridge(FakeBridge):
    def read(self, path, *, work_dir=None, preview=True, leave_open=False):
        return _recorded_manifest()


def test_the_photoshop_link_sends_the_tone_plan(tmp_path):
    bridge = RecordedBridge([])
    link = app_links.program_links(start=False)["psd"]
    link._factory, link.work_dir = (lambda: bridge), tmp_path
    steps = []
    link.export(request_for(tmp_path / "poster.psd", TONE_RECIPE), lambda f, t: steps.append(t))
    (_, mapping, _), = bridge.applied
    assert bridge.options["parts"] == app_links.tone_plan(_recorded_manifest(), TONE_RECIPE).parts
    assert bridge.options["tone"]["layers"] == [12, 5, 4, 2, 1]
    assert mapping["#E63946"] == "#E76F51"
    assert any("tones of 5 picture layers" in step for step in steps)


def test_tone_plan_explains_flat_palettes_left_out_colors_and_profiles():
    manifest = _recorded_manifest()
    assert app_links.tone_plan(manifest, TONE_RECIPE).notes == []
    light = Recipe(["#FFFFFF", "#E63946", "#1D3557"], ["#F4EBD0", "#E8D5C4", "#C9D6E8"])  # all light; two equally light
    notes = " ".join(app_links.tone_plan(manifest, light).notes)
    assert "look flat" in notes and "#C9D6E8 is almost as light" in notes
    manifest.color_profile = "Adobe RGB (1998)"
    assert "not sRGB" in " ".join(app_links.tone_plan(manifest, TONE_RECIPE).notes)


# ======================================================================================
# In the window: the button, the question before starting a program, the report
# ======================================================================================


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    from colorroom.ui.theme import apply_theme

    application = QApplication.instance() or QApplication([])
    apply_theme(application)
    return application


@pytest.fixture
def window(app):
    from colorroom.ui.main_window import MainWindow

    main = MainWindow(persist=False)  # never touch the user's settings; no real programs
    main.resize(1400, 900)
    main.show()
    app.processEvents()
    yield main
    main.close()
    for _ in range(5):
        app.processEvents()


def poster_psd(path):
    psd = PSDImage.new("RGB", (300, 200), color=(255, 255, 255))
    psd.append(psd.create_pixel_layer(Image.new("RGB", (300, 200), (0, 0, 0)), name="Paper"))
    psd.append(psd.create_pixel_layer(Image.new("RGB", (140, 80), (230, 200, 40)), name="Block", top=40, left=60))
    psd.save(str(path))
    return path


def wait(app, page, timeout=30):
    deadline = time.monotonic() + timeout
    while page.is_busy() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def test_export_to_photoshop_asks_first_and_uses_the_exact_colors(app, window, tmp_path):
    page = window.project
    bridge = FakeBridge(["#000000", "#E6C828"])
    page.set_app_links({"psd": app_links.ProgramLink("Photoshop", lambda: bridge, work_dir=tmp_path)})
    asked = []
    page.confirm_app = lambda program, name: asked.append((program, name)) or False  # the person says Cancel
    page.open_file(poster_psd(tmp_path / "poster.psd"))
    wait(app, page)
    assert page.app_found() and page.export_button.text().startswith("Export to Photoshop")
    page.export_primary()
    wait(app, page)
    assert asked == [("Photoshop", "poster.psd")] and bridge.applied == []  # cancelled: nothing sent

    page.confirm_app = lambda program, name: True
    page.export_primary()
    wait(app, page)
    assert len(bridge.applied) == 1
    _, mapping, _ = bridge.applied[0]
    assert mapping and set(mapping) <= {"#000000", "#E6C828"}
    assert page.last_report is not None and page.last_report.saved.endswith("poster - Colorroom A.psd")
