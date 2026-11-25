"""core/tonemap.py: tone-first recolor (launch plan R6).

The rules checked here are the user's (2026-11-21): no output color outside the palette ramp,
gradients keep their dark-to-light order (gradient maps never flip, photos never turn
negative), a flat color becomes an exact palette HEX, and colors that belong to table colors
that stay are left alone.
"""

from __future__ import annotations

import numpy as np
import pytest

from colorroom.core import tonemap
from colorroom.core.tonemap import BW_WEIGHTS, Ramp, Table, black_and_white, gray_lightness, lab_of, lightness_gray

PALETTE = ["#1B2A4A", "#2A9D8F", "#F4EBD0", "#E76F51"]  # navy, teal, cream, coral


def _random_colors(count: int, seed: int = 7) -> list[str]:
    rng = np.random.default_rng(seed)
    return ["#%02X%02X%02X" % tuple(rgb) for rgb in rng.integers(0, 256, size=(count, 3))]


def _gray_of(lightness: float) -> str:
    value = int(round(float(lightness_gray(lightness))))
    return "#%02X%02X%02X" % (value, value, value)


def _off_ramp(ramp: Ramp, colors) -> float:
    """The largest Oklab distance from any of `colors` to the ramp's line through its colors."""
    points = lab_of(list(colors))
    if len(ramp.colors) == 1:
        return float(np.linalg.norm(points - ramp.lab[0], axis=1).max())
    worst = 0.0
    for point in points:
        best = np.inf
        for start, end in zip(ramp.lab[:-1], ramp.lab[1:], strict=True):
            step = end - start
            share = np.clip(np.dot(point - start, step) / np.dot(step, step), 0.0, 1.0)
            best = min(best, float(np.linalg.norm(point - (start + share * step))))
        worst = max(worst, best)
    return worst


# ---- grays and Black & White -------------------------------------------------------------


def test_black_and_white_weights_follow_oklab_lightness():
    assert BW_WEIGHTS == {"red": 48, "yellow": 94, "green": 81, "cyan": 86, "blue": 27, "magenta": 58}
    hues = np.array([[255, 0, 0], [255, 255, 0], [0, 255, 0], [0, 255, 255], [0, 0, 255], [255, 0, 255]], dtype=np.uint8)
    hue_error = gray_lightness(black_and_white(hues)) - lab_of(["#FF0000", "#FFFF00", "#00FF00", "#00FFFF", "#0000FF", "#FF00FF"])[:, 0]
    assert np.abs(hue_error).max() < 0.065
    steps = np.arange(0, 256, 17)
    grid = np.array(np.meshgrid(steps, steps, steps)).reshape(3, -1).T.astype(np.uint8)
    error = gray_lightness(black_and_white(grid)) - lab_of(["#%02X%02X%02X" % tuple(rgb) for rgb in grid])[:, 0]
    assert np.abs(error).mean() < 0.025 and abs(error.mean()) < 0.025  # mixed colors: neither much lighter nor darker


def test_black_and_white_follows_photoshops_formula():
    # A gray stays the same gray, a pure hue becomes its weight, a mix uses both of its hues.
    pixels = np.array([[0, 0, 0], [77, 77, 77], [255, 255, 255], [255, 0, 0], [0, 0, 255], [200, 100, 50], [50, 100, 200]], dtype=np.uint8)
    w = {name: value / 100 for name, value in BW_WEIGHTS.items()}
    wanted = [0, 77, 255, 255 * w["red"], 255 * w["blue"], 50 + 50 * w["yellow"] + 100 * w["red"], 50 + 50 * w["cyan"] + 100 * w["blue"]]
    assert black_and_white(pixels) == pytest.approx(wanted)


def test_gray_and_lightness_are_inverse():
    grays = np.arange(256, dtype=np.float64)
    assert lightness_gray(gray_lightness(grays)) == pytest.approx(grays, abs=1e-6)
    # Oklab's lightness of a neutral gray is exactly this.
    assert gray_lightness(np.array([128.0]))[0] == pytest.approx(lab_of(["#808080"])[0, 0], abs=1e-6)


# ---- the ramp ------------------------------------------------------------------------------


def test_a_ramp_runs_dark_to_light_and_keeps_the_more_used_of_two_equal_lightnesses():
    ramp = Ramp(PALETTE)
    assert ramp.colors == ("#1B2A4A", "#2A9D8F", "#E76F51", "#F4EBD0")
    assert list(ramp.lightness) == sorted(ramp.lightness)
    twin = "#%02X%02X%02X" % (0x2A, 0x9D, 0x91)  # almost the teal's lightness, a little later in the list
    assert Ramp(["#1B2A4A", "#2A9D8F", twin]).colors == ("#1B2A4A", "#2A9D8F")
    assert Ramp(["#1B2A4A", "#2A9D8F", twin]).left_out == (twin,)
    assert Ramp([twin, "#2A9D8F", "#1B2A4A"]).colors == ("#1B2A4A", twin)
    assert ramp.span == pytest.approx(ramp.lightness[-1] - ramp.lightness[0]) and Ramp(["#336699"]).span == 0
    with pytest.raises(ValueError):
        Ramp(["", None])


def test_ramp_colors_keep_their_lightness_inside_the_ramp_and_clamp_outside():
    ramp = Ramp(PALETTE)
    colors = _random_colors(300)
    lightness = lab_of(colors)[:, 0]
    out = lab_of([ramp.color(color) for color in colors])[:, 0]
    inside = (lightness > ramp.lightness[0]) & (lightness < ramp.lightness[-1])
    assert np.abs(out[inside] - lightness[inside]).max() < 0.01
    assert ramp.color("#000000") == ramp.colors[0]
    assert ramp.color("#FFFFFF") == ramp.colors[-1]


def test_no_color_comes_out_off_the_ramp():
    ramp = Ramp(PALETTE)
    colors = _random_colors(300)
    assert _off_ramp(ramp, [ramp.color(color) for color in colors]) < 0.01
    assert _off_ramp(ramp, ramp.gradient(colors)) < 0.01
    assert all(ramp.nearest(color) in ramp.palette for color in colors)


def test_flat_colors_go_to_palette_colors_of_like_lightness_and_colorfulness():
    ramp = Ramp(["#1B2A4A", "#E63946", "#F4EBD0"])  # navy, red, cream
    assert ramp.nearest("#07722A") == "#E63946"  # a strong green goes to the strong color
    assert ramp.nearest("#5A6B5E") == "#1B2A4A"  # a gray-green goes to the quiet navy, not to red
    assert ramp.nearest("#B0B0B0") == "#F4EBD0"  # a light gray goes to cream
    # A gray as light as the red is left out of the ramp, but a gray flat color still gets it.
    red = lab_of(["#E63946"])[0, 0]
    twin = _gray_of(red + 0.01)
    twins = Ramp(["#E63946", "#1B2A4A", twin])
    assert twin in twins.left_out
    assert twins.nearest(_gray_of(red)) == twin


def test_blends_the_screen_cannot_show_keep_their_lightness():
    ramp = Ramp(["#FF0000", "#FFFF00"])  # the straight Oklab line between them leaves sRGB
    middle = 0.808  # where it is furthest out
    raw = ramp.lab_at([middle])
    assert not tonemap._shown(raw).all()
    fitted = tonemap.fit_to_screen(raw)
    assert tonemap._shown(fitted).all()
    assert fitted[0, 0] == pytest.approx(middle)
    assert np.hypot(*fitted[0, 1:]) < np.hypot(*raw[0, 1:])  # only colorfulness was cut
    assert lab_of([ramp.color(_gray_of(middle))])[0, 0] == pytest.approx(middle, abs=0.01)


def test_a_gradient_keeps_its_dark_to_light_order():
    ramp = Ramp(PALETTE)
    rng = np.random.default_rng(3)
    for _ in range(50):
        stops = _random_colors(int(rng.integers(2, 7)), seed=int(rng.integers(1 << 30)))
        stops.sort(key=lambda color: lab_of([color])[0, 0])
        out = lab_of(ramp.gradient(stops))[:, 0]
        assert np.all(np.diff(out) > -0.005), stops


def test_a_one_color_ramp_gives_that_color():
    ramp = Ramp(["#336699"])
    assert ramp.color("#000000") == ramp.color("#FFFFFF") == ramp.nearest("#808080") == "#336699"
    assert {color for _, color in ramp.picture_stops()} == {"#336699"}


# ---- pictures ------------------------------------------------------------------------------


def test_picture_stops_run_from_0_to_4096_and_hold_every_palette_color():
    ramp = Ramp(PALETTE)
    stops = ramp.picture_stops()
    locations = [location for location, _ in stops]
    assert locations[0] == 0 and locations[-1] == tonemap.LOCATIONS
    assert locations == sorted(set(locations))
    assert set(ramp.colors) <= {color for _, color in stops}
    assert _off_ramp(ramp, [color for _, color in stops]) < 0.01


def test_a_picture_is_drawn_like_the_black_and_white_and_gradient_map_pair():
    ramp = Ramp(PALETTE)
    rng = np.random.default_rng(11)
    pixels = rng.integers(0, 256, size=(40, 30, 4), dtype=np.uint8)
    out = ramp.picture(pixels, chunk=97)
    assert out.shape == pixels.shape and out.dtype == np.uint8
    assert np.array_equal(out[..., 3], pixels[..., 3])  # transparency kept
    table = ramp.picture_table()
    gray = np.rint(black_and_white(pixels[..., :3].reshape(-1, 3))).astype(int)
    assert np.array_equal(out[..., :3].reshape(-1, 3), table[gray])
    colors = {"#%02X%02X%02X" % tuple(rgb) for rgb in out[..., :3].reshape(-1, 3)}
    assert _off_ramp(ramp, colors) < 0.02  # straight blends between close stops stay on the ramp


def test_a_picture_never_turns_negative():
    # Darker pixels stay darker: the table's lightness never goes down as the gray goes up.
    # (A straight blend between two stops, as Photoshop draws it, may dip a few thousandths.)
    for palette in (PALETTE, ["#F4EBD0", "#1B2A4A"], ["#E76F51", "#2A9D8F", "#111111", "#FFFFFF"]):
        lightness = lab_of(["#%02X%02X%02X" % tuple(rgb) for rgb in Ramp(palette).picture_table()])[:, 0]
        assert np.all(np.diff(lightness) > -0.01), palette
        assert lightness[-1] - lightness[0] > 0.5


def _rgb(color: str) -> np.ndarray:
    return np.array([int(color[i : i + 2], 16) for i in (1, 3, 5)])


def test_a_picture_spreads_over_the_whole_palette():
    ramp = Ramp(PALETTE)
    table = ramp.picture_table()
    assert np.array_equal(table[0], _rgb(ramp.colors[0])) and np.array_equal(table[255], _rgb(ramp.colors[-1]))
    for color, lightness in zip(ramp.colors, ramp.lightness, strict=True):
        share = (lightness - ramp.lightness[0]) / ramp.span
        gray = int(round(float(lightness_gray(share))))
        assert np.abs(table[gray].astype(int) - _rgb(color)).max() <= 3, color


def test_a_light_palette_keeps_a_photos_detail():
    ramp = Ramp(["#C9D6E8", "#F4EBD0"])
    table = ramp.picture_table()
    assert len({tuple(rgb) for rgb in table}) > 20  # not one flat slab
    assert not np.array_equal(table[64], table[0]) and not np.array_equal(table[192], table[255])


# ---- the colors table ----------------------------------------------------------------------


def test_a_table_color_takes_its_new_hex_exactly():
    table = Table(["#355844", "#FFFFFF", "#E63946"], ["#1B2A4A", "#F4EBD0", None])
    assert table.solid("#355844") == "#1B2A4A"
    assert table.solid("#365945") == "#1B2A4A"  # the same color, read a little differently
    assert table.solid("#FFFFFF") == "#F4EBD0"
    assert table.solid("#E63946") == "#E63946"  # kept
    assert table.solid("#E53945") == "#E53945"  # belongs to a kept color: left exactly as it is


def test_a_far_color_goes_to_the_palette_color_of_its_lightness():
    table = Table(["#355844", "#FFFFFF", "#E63946"], ["#1B2A4A", "#F4EBD0", "#E76F51"])
    for color in _random_colors(200, seed=5):
        assert table.solid(color) in table.results
    dark = table.solid("#0B1F12")  # a very dark green, far from every table color
    assert dark == "#1B2A4A"


def test_a_gradient_changes_as_a_whole_and_never_flips():
    # The dark green takes a LIGHT role: by the table the gradient map would flip.
    table = Table(["#1D3557", "#F1FAEE"], ["#F4EBD0", "#1B2A4A"])
    stops = ["#1D3557", "#F4A261", "#F1FAEE"]
    out = table.gradient(stops)
    lightness = lab_of(out)[:, 0]
    assert lightness[0] < lightness[1] < lightness[2]
    assert _off_ramp(table.ramp, out) < 0.01
    # A gradient whose colors all stay is left alone, even if other colors change.
    mixed = Table(["#1D3557", "#E63946"], ["#F4EBD0", None])
    assert mixed.gradient(["#E63946", "#E73A47"]) == ["#E63946", "#E73A47"]


def test_a_gradient_that_keeps_its_order_gets_exact_palette_colors():
    table = Table(["#1D3557", "#F1FAEE", "#E63946"], ["#1B2A4A", "#F4EBD0", "#E76F51"])
    assert table.gradient(["#1D3557", "#F1FAEE"]) == ["#1B2A4A", "#F4EBD0"]
    assert table.gradient(["#F1FAEE", "#1D3557"]) == ["#F4EBD0", "#1B2A4A"]  # light to dark stays light to dark
    # Two clearly different light stops would both become cream: the gradient would go flat,
    # so it goes by lightness instead and the two stay different.
    subtle = table.gradient(["#F1FAEE", "#C9D6E8"])
    assert subtle[0] != subtle[1] and lab_of(subtle)[0, 0] > lab_of(subtle)[1, 0]


def test_a_changing_gradient_keeps_no_old_color():
    # #6D597A is far from every table color; its nearest one (#457B9D) stays. As a flat color
    # it would stay too, but in a gradient that changes it goes onto the palette.
    table = Table(["#FFFFFF", "#457B9D"], ["#F4EBD0", None])
    assert table.solid("#6D597A") == "#6D597A"
    assert table.gradient(["#FFFFFF", "#6D597A"]) == ["#F4EBD0", "#457B9D"]


def test_keeps_order():
    assert tonemap.keeps_order(["#000000", "#808080", "#FFFFFF"], ["#111111", "#777777", "#EEEEEE"])
    assert not tonemap.keeps_order(["#000000", "#FFFFFF"], ["#FFFFFF", "#000000"])  # flipped
    assert not tonemap.keeps_order(["#202020", "#FFFFFF"], ["#EEEEEE", "#EEEEEE"])  # merged
    assert tonemap.keeps_order(["#808080", "#818181"], ["#EEEEEE", "#EEEEEE"])  # the same tone may merge


def test_nothing_changes_when_the_table_changes_nothing():
    table = Table(["#355844", "#FFFFFF"], [None, ""])
    assert not table.changes
    assert table.solid("#123456") == "#123456"
    assert table.gradient(["#000000", "#FFFFFF"]) == ["#000000", "#FFFFFF"]
    assert Table([], []).ramp is None
