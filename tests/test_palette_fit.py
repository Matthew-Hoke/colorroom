"""Enough colors, photos and gray (launch plan R8–R12, Opus 5.5, 2026-11-25).

Core rules first (no window), then the Project tab and the window driven off-screen.
"""

from __future__ import annotations

import os
import time

import numpy as np
import pytest

from colorroom.core import app_links, designer, palette_fit, tonemap
from colorroom.core.file_export import Recipe, recolor_pixels
from colorroom.core.tonemap import lab_of


def flat_image(colors, shares, size=200):
    """A picture of flat stripes: each color as wide as its share."""
    rgba = np.zeros((40, size, 4), dtype=np.uint8)
    rgba[..., 3] = 255
    start = 0
    for color, share in zip(colors, shares, strict=True):
        end = start + max(1, round(share * size))
        rgba[:, start:end, :3] = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
        start = end
    rgba[:, start:, :3] = rgba[:, start - 1 : start, :3]
    return rgba


TEN = ["#F7F3E8", "#1B1B1F", "#C8553D", "#2E86AB", "#F2C14E", "#5B8E7D", "#8E5572", "#A7C4BC", "#3D3B8E", "#E8998D"]
SIX = ["#0B132B", "#F4F1DE", "#E07A5F", "#3D405B", "#81B29A", "#F2CC8F"]


def ten_layers():
    return designer.find_layers(flat_image(TEN, [0.3, 0.1, 0.1, 0.1, 0.08, 0.08, 0.07, 0.07, 0.05, 0.05]), count=palette_fit.MAIN_COLORS)


# ---- how many colors the file needs (R8) -------------------------------------------------------


def test_a_ten_color_file_needs_ten_palette_colors():
    layers = ten_layers()
    assert len(layers.colors) == 10  # the analysis is no longer capped at 6
    need = palette_fit.needs(layers, SIX)
    assert (need.groups, need.have, need.missing) == (10, 6, 4)
    assert need.line() == "This file has 10 color groups, your palette 6 colors. Add 4 more so every part gets its own color:"
    assert "enough" in palette_fit.needs(layers, TEN).line()


def test_shading_specks_and_twins_need_no_color_of_their_own():
    rgba = flat_image(["#FFFFFF", "#102A54", "#102B55"], [0.6, 0.399, 0.001])
    layers = designer.find_layers(rgba, count=palette_fit.MAIN_COLORS)
    assert palette_fit.needs(layers, ["#000000"]).groups == 2


def test_extra_colors_come_in_sets_of_the_missing_count_and_are_new():
    layers = ten_layers()
    sets = palette_fit.suggest_extras(SIX, layers, 4)
    assert [extras.key for extras in sets] == ["between", "range", "file"]
    palette = lab_of(SIX)
    for extras in sets:
        assert len(extras.colors) == 4 and extras.label and extras.why
        lab = lab_of(list(extras.colors))
        for row in lab:  # every extra is clearly different from the palette...
            assert np.linalg.norm(palette - row, axis=1).min() >= palette_fit.DISTINCT - 1e-6
        for first in range(4):  # ...and from the other extras
            for second in range(first + 1, 4):
                assert np.linalg.norm(lab[first] - lab[second]) >= palette_fit.DISTINCT - 1e-6
    between = lab_of(list(sets[0].colors))[:, 0]
    low, high = palette[:, 0].min(), palette[:, 0].max()
    assert np.all((between > low) & (between < high))  # in-between tones stay inside the palette's range
    assert palette_fit.suggest_extras(SIX, layers, 0) == [] and palette_fit.suggest_extras([], layers, 3) == []


# ---- jobs: palette colors and by tone (R8) --------------------------------------------------


def test_a_file_color_can_take_any_palette_color_directly():
    targets = designer.job_targets(["#FFFFFF", "#000000"], ["#e07a5f", "Text"], {"Text": "#0B132B"})
    assert targets == ["#E07A5F", "#0B132B"]


def test_leftover_colors_go_by_tone_and_use_spare_palette_colors():
    layers = ten_layers()
    roles = designer.assign_roles(SIX)
    jobs = palette_fit.suggest_jobs(layers, roles)
    assert jobs.count("Surface") == 1 and palette_fit.TONE in jobs  # no longer every leftover on Surface
    palette = SIX + ["#B9B4A6", "#6E7A8A"]  # two spare colors no role holds
    table = designer.with_overrides(designer.assign_roles(palette), {}).as_dict()
    resolved = palette_fit.resolve_jobs(layers.colors, layers.shares, jobs, table, palette)
    assert palette_fit.TONE not in resolved
    toned = [resolved[i] for i, job in enumerate(jobs) if job == palette_fit.TONE]
    assert all(color in palette for color in toned)
    spare = set(palette) - set(table.values())
    assert spare & set(toned)  # spare colors get used


def test_by_tone_keeps_light_and_dark_where_they_were():
    colors = ["#FFFFFF", "#000000", "#BBBBBB", "#444444"]
    jobs = ["Background", "Text", palette_fit.TONE, palette_fit.TONE]
    table = {"Background": "#F4F1DE", "Text": "#0B132B"}
    palette = ["#F4F1DE", "#0B132B", "#C9C2A8", "#3D405B"]
    resolved = palette_fit.resolve_jobs(colors, [0.4, 0.3, 0.2, 0.1], jobs, table, palette)
    assert resolved[2] == "#C9C2A8" and resolved[3] == "#3D405B"  # the light gray stays light, the dark one dark
    inverted = {"Background": "#0B132B", "Text": "#F4F1DE"}  # a dark background: the grays flip with it
    resolved = palette_fit.resolve_jobs(colors, [0.4, 0.3, 0.2, 0.1], jobs, inverted, palette)
    assert resolved[2] == "#3D405B" and resolved[3] == "#C9C2A8"


def test_a_palette_color_that_left_the_palette_goes_by_tone():
    resolved = palette_fit.resolve_jobs(["#FFFFFF", "#777777"], [0.5, 0.5], ["", "#ABCDEF"], {}, ["#101010", "#808080", "#F0F0F0"])
    assert resolved == ["", "#808080"]
    assert palette_fit.resolve_jobs(["#FFFFFF"], [1.0], [palette_fit.TONE], {}, []) == [""]
    assert palette_fit.is_job("#abcdef") and palette_fit.is_job(palette_fit.TONE) and not palette_fit.is_job("Purple")


# ---- gray and photos (R9, R10) -------------------------------------------------------------------


def test_gray_keeps_each_colors_lightness():
    for color in ("#E07A5F", "#0B132B", "#81B29A", "#FFFFFF", "#000000"):
        gray = palette_fit.grey_of(color)
        assert gray[1:3] == gray[3:5] == gray[5:7]
        assert abs(lab_of([gray])[0, 0] - lab_of([color])[0, 0]) < 0.006
    rgba = flat_image(["#E07A5F", "#2E86AB"], [0.5, 0.5], size=20)
    keep = np.zeros(rgba.shape[:2], dtype=bool)
    keep[:, 10:] = True
    out = palette_fit.greyscale_image(rgba, keep)
    assert np.array_equal(out[:, 10:], rgba[:, 10:])  # the photo stays
    assert np.all(out[:, :10, 0] == out[:, :10, 1]) and np.array_equal(out[..., 3], rgba[..., 3])


def test_photo_modes():
    rgba = flat_image(["#C8553D", "#2E86AB"], [0.5, 0.5], size=20)
    photos = np.zeros(rgba.shape[:2], dtype=bool)
    photos[:, :10] = True
    assert palette_fit.tone_photos(rgba, photos, "keep", None) is rgba
    gray = palette_fit.tone_photos(rgba, photos, "grey", None)
    assert np.all(gray[:, :10, 0] == gray[:, :10, 2]) and np.array_equal(gray[:, 10:], rgba[:, 10:])
    expected = np.rint(tonemap.black_and_white(rgba[0, 0, :3][None])).astype(int)[0]
    assert gray[0, 0, 0] == expected  # Photoshop's Black & White, as the export makes it
    ramp = tonemap.Ramp(["#0B132B", "#E07A5F", "#F4F1DE"])
    toned = palette_fit.tone_photos(rgba, photos, "palette", ramp)
    assert np.array_equal(toned[0, 0, :3], ramp.picture_table()[expected])
    assert palette_fit.tone_photos(rgba, None, "grey", None) is rgba


def test_scaled_mask():
    mask = np.zeros((4, 6), dtype=bool)
    mask[:2, :3] = True
    big = palette_fit.scaled_mask(mask, (8, 12))
    assert big.shape == (8, 12) and big[:4, :6].all() and not big[4:].any() and not big[:, 6:].any()
    assert palette_fit.scaled_mask(None, (3, 3)) is None


def test_the_recipe_tones_photos_and_makes_greyscale_copies():
    rgba = flat_image(["#FFFFFF", "#102A54"], [0.5, 0.5], size=20)
    photo = np.zeros((4, 4), dtype=bool)
    photo[:, 2:] = True  # the right half, at another size
    recipe = Recipe(["#FFFFFF", "#102A54"], ["#F4F1DE", "#E07A5F"], photos="grey", photo_mask=photo)
    alone, photos = recipe.areas(rgba.shape[:2])
    assert alone[:, 10:].all() and not alone[:, :10].any() and np.array_equal(alone, photos)
    out = recolor_pixels(rgba, recipe, alone, photos=photos)
    assert tuple(out[0, 0, :3]) == (0xF4, 0xF1, 0xDE)  # artwork recolored
    assert out[0, 15, 0] == out[0, 15, 1] == out[0, 15, 2]  # the photo turned gray
    boxed = Recipe(recipe.colors, recipe.targets, [(0.75, 0.0, 1.0, 1.0)], photos="grey", photo_mask=photo)
    alone, photos = boxed.areas(rgba.shape[:2])
    assert not photos[:, 15:].any() and alone[:, 15:].all()  # a box drawn by hand wins over the photo
    grey = Recipe(recipe.colors, recipe.targets, greyscale=True, photo_mask=photo)
    alone, photos = grey.areas(rgba.shape[:2])
    out = recolor_pixels(rgba, grey, alone, photos=photos)
    assert np.array_equal(out[:, 10:], rgba[:, 10:])  # photos left as they are
    assert out[0, 0, 0] == out[0, 0, 1] == 255  # white stays white, gray by lightness
    mapping = app_links.exact_mapping(["#102A54", "#FFFFFF"], grey)
    assert mapping == {"#102A54": palette_fit.grey_of("#102A54")}


def test_photo_boxes_the_file_already_judged_are_kept():
    rgba = flat_image(["#FFFFFF", "#102A54"], [0.5, 0.5])
    box = (0.1, 0.1, 0.4, 0.9)
    assert designer.photo_boxes(rgba, [box]) == []  # flat pixels: judged again, not a photo
    assert designer.photo_boxes(rgba, [box], judged=True) == [box]


# ---- Photoshop: photos and greyscale copies in the tone plan ---------------------------------------


def _manifest():
    from test_app_links import _recorded_manifest

    return _recorded_manifest()


RECIPE = Recipe(["#FFFFFF", "#E63946", "#1D3557", "#457B9D"], ["#F4EBD0", "#E76F51", "#1B2A4A", None])


def _with(**changes):
    import dataclasses

    return dataclasses.replace(RECIPE, **changes)


def test_photoshop_leaves_every_picture_whatever_the_photo_switch():
    """3.3: the photo switch is about the preview of flat pictures; Photoshop files keep their
    pixel layers, smart objects and adjustment layers exactly as they are."""
    manifest = _manifest()
    plans = [app_links.tone_plan(manifest, _with(photos=mode)) for mode in palette_fit.PHOTO_MODES]
    assert all(plan.parts == plans[0].parts for plan in plans)
    assert {6, 5, 4, 2, 1}.isdisjoint(plans[0].parts)


def test_the_note_on_left_out_colors_names_only_palette_colors():
    manifest = _manifest()
    near = Recipe(["#FFFFFF", "#E63946", "#1D3557"], ["#F4EBD0", "#F2E8CC", "#1B2A4A"])  # two almost as light
    assert any("#F2E8CC" in note for note in app_links.tone_plan(manifest, near).notes)
    shading = app_links.tone_plan(manifest, near, palette=["#F4EBD0", "#1B2A4A"]).notes  # #F2E8CC was only a shade
    assert not any("almost as light" in note for note in shading)


def test_a_greyscale_copy_makes_every_color_it_changes_gray_and_leaves_pictures():
    manifest = _manifest()
    plan = app_links.tone_plan(manifest, _with(greyscale=True))
    for keys in plan.parts.values():
        for new in keys.values():
            assert new[1:3] == new[3:5] == new[5:7]  # gray
    assert {6, 5, 4, 2, 1}.isdisjoint(plan.parts) and plan.parts[18]  # pictures and the Gradient Map stay; text turns gray
    assert "greyscale copy" in plan.notes[0] and any("left exactly as they are" in note for note in plan.notes)


# ---- the window (R11, R12) ----------------------------------------------------------------------

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from colorroom.ui.theme import apply_theme

    application = QApplication.instance() or QApplication([])
    apply_theme(application, "light")
    return application


def settle(app, seconds: float = 0.05) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)


@pytest.fixture
def window(app):
    from colorroom.ui.main_window import TAB_PROJECT, MainWindow

    window = MainWindow(persist=False)
    window.resize(1280, 640)
    window.show()
    window.studio.add_colors(SIX, quiet=True)
    window.show_tab(TAB_PROJECT)
    settle(app)
    yield window
    window.close()
    settle(app)


def test_the_swatch_picker_shows_the_current_color_first_and_picks_by_color(app):
    from PySide6.QtWidgets import QLabel

    from colorroom.ui.color_picker import SwatchCombo

    combo = SwatchCombo()
    combo.add_choice("Auto", "", "#0B132B", "Let Colorroom choose")
    for color in SIX:
        combo.add_choice(color, color, color, "Palette colors")
    combo.setCurrentIndex(combo.findData("#E07A5F"))
    combo.show()
    settle(app)
    width = combo.sizeHint().width()
    assert width >= combo.fontMetrics().horizontalAdvance("Auto") + 40  # room for the swatch and the full HEX
    combo.setCurrentIndex(0)
    combo.showPopup()
    popup = combo.popup_widget()
    assert popup is not None and popup.isVisible()
    words = " ".join(label.text() for label in popup.findChildren(QLabel))
    assert "Now" in words and "Auto" in words and "#0B132B" in words  # the current choice, at the top
    assert [tile.current for tile in popup.tiles].count(True) == 1 and popup.tiles[0].current
    picked = []
    combo.currentIndexChanged.connect(picked.append)
    popup.tile_for("#81B29A").click()
    assert combo.currentData() == "#81B29A" and picked and combo.popup_widget() is None
    combo.close()


def test_role_pickers_and_rows_are_visual_and_hexes_copy(app, window):
    from PySide6.QtGui import QGuiApplication

    from colorroom.ui.color_picker import SwatchCombo

    project = window.project
    project.set_upload(flat_image(TEN, [0.3, 0.1, 0.1, 0.1, 0.08, 0.08, 0.07, 0.07, 0.05, 0.05], size=400), "ten")
    settle(app)
    assert all(isinstance(combo, SwatchCombo) for combo in project.role_chooser.combos.values())
    background = project.role_chooser.combos["Background"]
    assert background.currentText() == "Auto" and background.current_color() == project.roles().background
    assert len(project.map_combos) == 10
    row = project.map_combos[1]
    assert row.findData(palette_fit.TONE) >= 0 and row.findData("Accent") >= 0 and row.findData(SIX[2]) >= 0
    # Clicking the "becomes" swatch opens the row's picker; picking a palette color sets it directly.
    block, code = project._results[1]
    block.clicked.emit()
    popup = row.popup_widget()
    assert popup is not None
    popup.tile_for(SIX[2]).click()
    assert project.jobs()[1] == SIX[2] and project.targets()[1] == SIX[2] and code.text() == SIX[2]
    # Every HEX in the table copies on click.
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    QGuiApplication.clipboard().setText("")
    QTest.mouseClick(code, Qt.MouseButton.LeftButton, pos=QPoint(3, 3))
    assert QGuiApplication.clipboard().text() == SIX[2]


def test_needs_card_adds_extra_colors_and_they_get_used(app, window):
    project = window.project
    project.set_upload(flat_image(TEN, [0.3, 0.1, 0.1, 0.1, 0.08, 0.08, 0.07, 0.07, 0.05, 0.05], size=400), "ten")
    settle(app)
    assert project.needs().missing == 4 and project.needs_box.isVisibleTo(window)
    assert "Add 4 more" in project.needs_label.text() and len(project.extra_buttons) == 3
    before = len(project.palette_colors())
    used_before = {color for color in project.targets() if color}
    project.extra_buttons[0].click()
    settle(app)
    assert len(project.palette_colors()) == before + 4 and project.palette_label().endswith("+ 4")
    assert project.palette_key().startswith("extended:") and project.needs().missing == 0
    used_after = {color for color in project.targets() if color}
    assert len(used_after) > len(used_before)  # the new colors are put to work by tone
    assert "enough" in project.needs_label.text()


def test_a_palette_made_for_the_file_is_saved_to_my_palette(app, window):
    """Launch plan R8: a palette with added colors (or the starter palette) exists only for the
    open file until "Save to My palette" keeps it. Every choice made for the file stays."""
    from colorroom.core import project as rules
    from colorroom.ui.main_window import TAB_PALETTE

    project, studio = window.project, window.studio
    project.set_upload(flat_image(TEN, [0.3, 0.1, 0.1, 0.1, 0.08, 0.08, 0.07, 0.07, 0.05, 0.05], size=400), "ten")
    settle(app)
    assert not project.can_save_palette() and not project.save_palette_button.isVisibleTo(window)  # My palette's own
    project.extra_buttons[0].click()
    settle(app)
    assert project.can_save_palette() and project.save_palette_button.isVisibleTo(window)
    colors, label, targets, palettes = project.palette_colors(), project.palette_label(), project.targets(), len(studio.project.palettes)
    project.save_palette_button.click()
    settle(app)
    saved = studio.palette
    assert len(studio.project.palettes) == palettes + 1 and saved.name == label and saved.hexes() == colors
    assert project.palette_key() == rules.mine_key(saved) and project.palette_colors() == colors
    assert project.targets() == targets  # what each file color becomes did not move
    assert not project.can_save_palette() and not project.save_palette_button.isVisibleTo(window)
    assert not any(choice.key.startswith("extended:") for choice in project.palette_choices())  # it lives in My palette now
    assert "Saved to My palette" in window.toast.text() and window.tab_bar.tabText(TAB_PALETTE) == f"My palette ({len(colors)})"

    # The starter palette, made from a file, is saved under the file's name.
    starter = next(choice for choice in project.palette_choices() if choice.from_file)
    assert project.choose_palette(starter.key) and project.can_save_palette()
    targets = project.targets()
    key = project.save_to_my_palette()
    assert key == rules.mine_key(studio.palette) and studio.palette.name == "ten palette" and studio.palette.hexes() == list(starter.colors)
    assert project.targets() == targets and len(studio.project.palettes) == palettes + 2
    assert project.save_to_my_palette() is None  # nothing left to save

    # Without a window around it, the page adds the palette to the project itself.
    project.save_palette = None
    assert project.choose_palette(starter.key)
    assert project.save_to_my_palette() == rules.mine_key(studio.project.palettes[-1])
    assert studio.project.palettes[-1].name.startswith("ten palette")


def test_the_palette_bar_is_on_every_tab_and_copies(app, window):
    from PySide6.QtGui import QGuiApplication

    from colorroom.ui.main_window import TAB_LIBRARY, TAB_PALETTE, TAB_PROJECT

    bar = window.palette_bar
    window.show_tab(TAB_PALETTE)
    settle(app)
    assert bar.isVisibleTo(window) and bar.colors == SIX and bar.title.text() == "My palette"
    bar.chips[2].click()
    assert QGuiApplication.clipboard().text() == SIX[2]
    bar.copy_all.click()
    assert QGuiApplication.clipboard().text().splitlines() == SIX
    window.show_tab(TAB_LIBRARY)
    settle(app)
    assert bar.isVisibleTo(window)
    project = window.project
    project.set_upload(flat_image(TEN[:4], [0.4, 0.2, 0.2, 0.2], size=200), "four")
    window.show_tab(TAB_PROJECT)
    settle(app)
    assert bar.colors == [color.upper() for color in project.palette_colors()]
