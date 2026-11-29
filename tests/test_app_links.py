"""Tests for the links between Your project and the design programs (made by Opus 5.5).

No design program is used here: a stand-in bridge records what it is asked. The live round
trips are in tests/test_bridge_*.py and tests/test_app_links_live.py.
"""

from __future__ import annotations

import dataclasses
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

from colorroom.core import app_links, file_export, palette_fit  # noqa: E402
from colorroom.core.bridges import ApplyReport, BridgeError  # noqa: E402
from colorroom.core.file_export import Recipe  # noqa: E402
from colorroom.core.manifest import ColorPart, Manifest, ManifestLayer  # noqa: E402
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


def test_the_illustrator_link_lets_gradients_go_tone_first(tmp_path):
    """Launch plan R6 for Illustrator: flat colors move as the preview moves them, and every
    gradient is decided as a whole by the palette's ramp."""

    class GradientBridge(FakeBridge):
        def read(self, path, *, work_dir=None, preview=True, leave_open=False):
            parts = [("fill/gradient/0", "gradient", "#0EA5E9"), ("fill/gradient/1", "gradient", "#8B5CF6"), ("stroke", "stroke", "#000000")]
            layer = ManifestLayer(
                1, "Sky", "Sky", "shape", True, False, None, [(where, color) for _, where, color in parts],
                parts=[ColorPart(key, where, color, "") for key, where, color in parts],
            )
            return Manifest(Path(str(path)), "Illustrator", "30", os.path.basename(str(path)), "RGB", 10, 10, None, [layer], [])

    bridge = GradientBridge([])
    link = app_links.program_links(start=False)["ai"]
    link._factory, link.work_dir = (lambda: bridge), tmp_path
    recipe = Recipe(["#0EA5E9", "#8B5CF6", "#000000"], ["#F4A261", "#2A9D8F", "#264653"])
    assert app_links.manifest_gradients(bridge.read(tmp_path / "art.ai")) == [["#0EA5E9", "#8B5CF6"]]
    steps = []
    request = ExportRequest(str(tmp_path / "art.ai"), "ai", 0, recipe, tmp_path / "art - Colorroom.ai", (), {})
    link.export(request, lambda f, t: steps.append(t))
    (_, mapping, _), = bridge.applied
    assert mapping["#000000"] == "#264653"
    decide = bridge.options["gradient_stops"]
    assert decide(["#0EA5E9", "#8B5CF6"]) == ["#F4A261", "#2A9D8F"]
    assert any("1 gradient" in step for step in steps)
    # A greyscale copy turns the stops gray, each by its own lightness.
    grey = app_links.gradient_decider(dataclasses.replace(recipe, greyscale=True))(["#0EA5E9", "#8B5CF6"])
    assert grey == [palette_fit.grey_of("#0EA5E9"), palette_fit.grey_of("#8B5CF6")]
    # Nothing to change at all: said so, and Illustrator is not asked to save.
    with pytest.raises(BridgeError, match="None of the exact colors"):
        link.export(dataclasses.replace(request, recipe=Recipe(list(recipe.colors), [None, None, None])))
    assert len(bridge.applied) == 1


def test_the_illustrator_link_draws_the_exact_preview_of_the_artboard_on_show(tmp_path):
    """Preview = export (launch plan P1) for Illustrator: the export's own mapping and gradient
    rule, on the artboard the person is looking at."""

    class DrawingBridge(FakeBridge):
        reads = 0

        def read(self, path, *, work_dir=None, preview=True, leave_open=False):
            self.reads += 1
            parts = [("fill/gradient/0", "gradient", "#0EA5E9"), ("fill/gradient/1", "gradient", "#8B5CF6"), ("stroke", "stroke", "#000000")]
            layer = ManifestLayer(
                1, "Sky", "Sky", "shape", True, False, None, [(where, color) for _, where, color in parts],
                parts=[ColorPart(key, where, color, "") for key, where, color in parts],
            )
            return Manifest(Path(str(path)), "Illustrator", "30", os.path.basename(str(path)), "RGB", 10, 10, None, [layer], [])

        def preview(self, source_path, mapping, *, gradient_stops=None, work_dir=None, limit=0, page=0):
            self.drawn = (dict(mapping), gradient_stops, limit, page)
            picture = Path(work_dir) / "result.png"
            Image.new("RGB", (6, 4), "#2A9D8F").save(picture)
            return picture

    bridge = DrawingBridge([])
    link = app_links.program_links(start=False)["ai"]
    link._factory, link.work_dir = (lambda: bridge), tmp_path
    source = tmp_path / "art.ai"
    source.write_bytes(b"%PDF")
    recipe = Recipe(["#0EA5E9", "#8B5CF6", "#000000"], ["#F4A261", "#2A9D8F", "#264653"])
    request = ExportRequest(str(source), "ai", 1, recipe, tmp_path / "art - Colorroom.ai", (), {})
    picture = link.exact_preview(request)
    assert picture.shape == (4, 6, 4) and tuple(picture[0, 0]) == (42, 157, 143, 255)
    mapping, decide, limit, page = bridge.drawn
    assert mapping["#000000"] == "#264653" and decide(["#0EA5E9", "#8B5CF6"]) == ["#F4A261", "#2A9D8F"]
    assert (limit, page) == (app_links.EXACT_PREVIEW_LIMIT, 1)  # the second artboard, as shown
    assert not (tmp_path / "result.png").exists() and bridge.applied == []
    link.exact_preview(request)
    assert bridge.reads == 1
    del bridge.drawn
    assert link.exact_preview(dataclasses.replace(request, recipe=Recipe(list(recipe.colors), [None, None, None]))) is None
    assert not hasattr(bridge, "drawn")  # nothing changes: Illustrator is not asked to draw
    link.forget_previews()  # a bridge without previews to forget is fine
    with pytest.raises(NotImplementedError):
        app_links.program_links(start=False)["indd"]._draw(request, None)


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
    gradient_fill = manifest.layer(8)  # light (#A8DADC) to dark (#6D597A)
    plan = app_links.tone_plan(manifest, TONE_RECIPE)
    stops = [plan.parts[8].get(part.key, part.hex) for part in gradient_fill.parts]
    palette = (set(TONE_RECIPE.targets) - {None}) | {"#457B9D"}  # #457B9D keeps its color: still in the palette
    assert set(stops) <= palette and len(set(stops)) == 2  # exact palette colors
    lightness = lab_of(stops)[:, 0]
    assert lightness[0] > lightness[1]  # still light to dark, as the designer made it
    flipped = Recipe(["#6D597A", "#A8DADC"], ["#F4EBD0", "#1B2A4A"])  # the dark stop takes a light role
    stops = [app_links.tone_plan(manifest, flipped).parts[8].get(part.key, part.hex) for part in gradient_fill.parts]
    lightness = lab_of(stops)[:, 0]
    assert lightness[0] > lightness[1]  # the gradient keeps its order: it never turns negative


def test_tone_plan_leaves_pictures_and_adjustment_layers_to_photoshop():
    """The user (2026-11-25): leave the pictures to Photoshop. Pixel layers, smart objects and
    adjustment layers keep every color; a layer effect on a pixel layer is a style and changes."""
    manifest = _recorded_manifest()
    plan = app_links.tone_plan(manifest, TONE_RECIPE)
    assert not hasattr(plan, "tone")
    assert {6, 5, 4, 2, 1}.isdisjoint(plan.parts)  # Gradient Map, Gray ramp, Smart photo, Photo pixels, Background
    assert all(key.startswith("fx/") for key in plan.parts.get(12, {}))  # Badge: only its effects
    assert plan.count == sum(len(keys) for keys in plan.parts.values())
    notes = " ".join(plan.notes)
    assert "5 picture layers (pixel layers and smart objects) are left exactly as they are" in notes  # Badge too
    assert "Adjustment layers that color the pictures below them (“Gradient Map”) are left as they are" in notes
    nothing = app_links.tone_plan(manifest, Recipe(TONE_RECIPE.colors, [None] * 4))
    assert nothing.empty
    grey = app_links.tone_plan(manifest, dataclasses.replace(TONE_RECIPE, greyscale=True))
    assert {6, 5, 4, 2, 1}.isdisjoint(grey.parts) and grey.parts[7] == {"adj/0/solidColorLayer/color": palette_fit.grey_of("#E63946")}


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
    plan = app_links.tone_plan(_recorded_manifest(), TONE_RECIPE)
    assert bridge.options["parts"] == plan.parts and "tone" not in bridge.options
    assert mapping["#E63946"] == "#E76F51"
    assert any(f"changing {plan.count} colors" in step for step in steps)


def test_the_photoshop_link_draws_the_exact_preview(tmp_path):
    """Preview = export (launch plan P1): the picture comes from the export's own plan."""

    class DrawingBridge(RecordedBridge):
        reads = 0
        forgot = False

        def read(self, path, *, work_dir=None, preview=True, leave_open=False):
            self.reads += 1
            return _recorded_manifest()

        def preview(self, source_path, mapping, *, parts=None, work_dir=None, limit=0, area=None):
            self.drawn = (dict(mapping), parts, limit)
            self.area = area
            picture = Path(work_dir) / "result.png"
            Image.new("RGB", (6, 4), "#E76F51").save(picture)
            return picture

        def forget_previews(self):
            self.forgot = True

    bridge = DrawingBridge([])
    links = app_links.program_links(start=False)
    link = links["psd"]
    link._factory, link.work_dir = (lambda: bridge), tmp_path
    source = tmp_path / "poster.psd"
    source.write_bytes(b"8BPS")
    picture = link.exact_preview(request_for(source, TONE_RECIPE))
    plan = app_links.tone_plan(_recorded_manifest(), TONE_RECIPE)
    assert picture.shape == (4, 6, 4) and tuple(picture[0, 0]) == (231, 111, 81, 255)
    assert bridge.drawn == (plan.mapping, plan.parts, app_links.EXACT_PREVIEW_LIMIT)
    assert bridge.area is None  # no artboards: the picture is the whole document
    assert not (tmp_path / "result.png").exists() and bridge.applied == []  # the picture is read and gone; nothing exported
    link.exact_preview(request_for(source, TONE_RECIPE))
    assert bridge.reads == 1  # the exact colors are read once per file
    assert link.exact_preview(request_for(source, Recipe(list(TONE_RECIPE.colors), [None] * 4))) is None  # nothing changes
    link.forget_previews()
    assert bridge.forgot
    link.exact_preview(request_for(source, TONE_RECIPE))
    assert bridge.reads == 2
    assert (links["psd"].exact_pages, links["ai"].exact_pages, links["indd"].exact_pages) == ("all", "all", "")
    with pytest.raises(BridgeError, match="could not find that artboard"):
        link.exact_preview(dataclasses.replace(request_for(source, TONE_RECIPE), page=1))  # this file has no second page


def test_the_photoshop_link_draws_the_artboard_on_show(tmp_path, monkeypatch):
    """A Photoshop file with artboards (3.7): the picture is cut to the artboard the person is
    looking at, counted the way Colorroom's own reader counts the pages."""
    from colorroom.core import documents

    opened = []

    class Boards:
        page_count = 2

        def __init__(self, path):
            opened.append(path)

        def artboard_area(self, page):
            return [(0, 0, 400, 300), (500, 50, 800, 250)][page]

    class DrawingBridge(RecordedBridge):
        def read(self, path, *, work_dir=None, preview=True, leave_open=False):
            return _recorded_manifest()

        def preview(self, source_path, mapping, *, parts=None, work_dir=None, limit=0, area=None):
            self.areas = getattr(self, "areas", []) + [area]
            picture = Path(work_dir) / "result.png"
            Image.new("RGB", (6, 4), "#E76F51").save(picture)
            return picture

        def forget_previews(self):
            pass

    monkeypatch.setattr(documents, "PsdDocument", Boards)
    bridge = DrawingBridge([])
    link = app_links.program_links(start=False)["psd"]
    link._factory, link.work_dir = (lambda: bridge), tmp_path
    source = tmp_path / "boards.psd"
    source.write_bytes(b"8BPS")
    request = request_for(source, TONE_RECIPE)
    link.exact_preview(request)
    link.exact_preview(dataclasses.replace(request, page=1))
    assert bridge.areas == [(0, 0, 400, 300), (500, 50, 800, 250)]
    assert len(opened) == 1  # the artboards are found once per file
    with pytest.raises(BridgeError, match="could not find that artboard"):
        link.exact_preview(dataclasses.replace(request, page=2))
    link.forget_previews()
    link.exact_preview(request)
    assert len(opened) == 2


def test_tone_plan_explains_flat_palettes_left_out_colors_and_profiles():
    manifest = _recorded_manifest()
    base = app_links.tone_plan(manifest, TONE_RECIPE).notes
    assert len(base) == 2 and not any("almost as light" in note for note in base)  # only what stays as it is
    light = Recipe(["#FFFFFF", "#E63946", "#1D3557"], ["#F4EBD0", "#E8D5C4", "#C9D6E8"])  # all light; two equally light
    notes = " ".join(app_links.tone_plan(manifest, light).notes)
    assert "look flat" not in notes and "#C9D6E8 is almost as light" in notes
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


def test_export_to_photoshop_asks_first_and_uses_the_exact_colors(app, window, tmp_path, monkeypatch):
    from colorroom.core import documents

    monkeypatch.setattr(documents.PsdDocument, "picture_mask", lambda self, page, shape: None)  # as if shapes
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
