"""Tone-first recolor (launch plan R6): extra colors go onto the palette by their lightness.

Made by Opus 5.5 (2026-11-24). Qt-free.

A finished design holds many colors the colors table never lists: gradient stops, strokes,
shadows, photos, painted pixel layers. Moving those by the hue step of the nearest table color
(what the preview does to in-between shades) can land anywhere, such as neon greens and icy
cyans. Here each one is matched by its lightness (Oklab L) to the palette laid out from dark to
light, the "ramp". So:

* every color that comes out lies on the ramp, and nothing of the old hue is left;
* a gradient keeps its dark-to-light order, so a gradient map never flips and photos never
  turn negative;
* the light and dark areas of the design stay light and dark.

Pieces:

* `Ramp`: the palette from dark to light. `color` gives any lightness (between two palette
  colors, with colorfulness cut where the screen cannot show it), `nearest` the palette color
  closest in lightness and colorfulness (for flat colors that must be an exact palette HEX),
  `gradient` maps stop by stop.
* Pictures: `black_and_white` is Photoshop's Black & White adjustment, with weights
  (`BW_WEIGHTS`) fitted to Oklab lightness. `Ramp.picture_stops` is the Gradient Map that
  follows it: the picture's whole range, black to white, is spread over the palette, darkest to
  lightest. `Ramp.picture` draws the pair for the preview.
* `Table`: the colors table (each main color and what it becomes) with its ramp. It decides
  each exact color of a file: `solid` for flat colors (always an exact palette HEX),
  `gradient` for gradient stops (exact palette HEXes when they keep the gradient's order,
  else the ramp by lightness).
"""

from __future__ import annotations

from typing import Optional, Sequence

import numpy as np

from .colorspace import hex_to_key, key_to_rgb, normalize_hex
from .designer import _oklab_to_rgb, _rgb_to_oklab

#: An exact color this close (Oklab distance) to a table color takes that color's new HEX.
FOLLOW = 0.06
#: Palette colors closer than this in lightness count as one step of the ramp (the more used
#: one is kept), so a ramp never jumps between two hues of the same lightness.
SAME_LIGHTNESS = 0.02
#: `Ramp.nearest` weighs colorfulness among palette colors this much further in lightness than
#: the closest one, so grays go to quiet colors and strong colors to strong ones.
NEAR_WINDOW = 0.12
#: A ramp spanning less lightness than this makes pictures look flat: worth a word to the person.
NARROW_SPAN = 0.25
#: The Gradient Map for pictures has a stop every this many gray levels, plus one stop at each
#: palette color, so it looks the same whatever way Photoshop blends between stops.
PICTURE_STEP = 16
#: Photoshop's gradient locations run from 0 to this.
LOCATIONS = 4096

_HUES = {
    "red": (255, 0, 0),
    "yellow": (255, 255, 0),
    "green": (0, 255, 0),
    "cyan": (0, 255, 255),
    "blue": (0, 0, 255),
    "magenta": (255, 0, 255),
}


def _hex(rgb) -> str:
    return "#%02X%02X%02X" % tuple(int(value) for value in rgb)


def lab_of(colors: Sequence[str]) -> np.ndarray:
    """Oklab (n, 3) of HEX colors."""
    rgb = np.array([key_to_rgb(hex_to_key(color)) for color in colors], dtype=np.uint8).reshape(-1, 3)
    return _rgb_to_oklab(rgb)


def _linear_rgb(lab: np.ndarray) -> np.ndarray:
    """Oklab (n, 3) -> linear sRGB (n, 3), not clipped (B. Ottosson, "A perceptual color space
    for image processing", 2020: the inverse matrices)."""
    lightness, a, b = lab[:, 0], lab[:, 1], lab[:, 2]
    long_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    medium = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    short = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return np.stack(
        [
            4.0767416621 * long_ - 3.3077115913 * medium + 0.2309699292 * short,
            -1.2684380046 * long_ + 2.6097574011 * medium - 0.3413193965 * short,
            -0.0041960863 * long_ - 0.7034186147 * medium + 1.7076147010 * short,
        ],
        axis=1,
    )


def _shown(lab: np.ndarray) -> np.ndarray:
    linear = _linear_rgb(lab)
    return np.all((linear >= -1e-4) & (linear <= 1 + 1e-4), axis=1)


def fit_to_screen(lab: np.ndarray) -> np.ndarray:
    """Oklab colors the screen (sRGB) cannot show, with their colorfulness cut until it can,
    keeping lightness and hue. A straight line between two palette colors can leave sRGB;
    clipping each channel instead would shift both hue and lightness."""
    out = np.array(lab, dtype=np.float64).reshape(-1, 3)
    out[:, 0] = np.clip(out[:, 0], 0.0, 1.0)
    bad = ~_shown(out)
    if bad.any():
        low, high = np.zeros(int(bad.sum())), np.ones(int(bad.sum()))
        for _ in range(20):
            middle = (low + high) / 2
            trial = out[bad].copy()
            trial[:, 1:] *= middle[:, None]
            fits = _shown(trial)
            low, high = np.where(fits, middle, low), np.where(fits, high, middle)
        out[bad, 1:] *= low[:, None]
    return out


def _hexes(lab: np.ndarray) -> list[str]:
    return [_hex(rgb) for rgb in _oklab_to_rgb(fit_to_screen(lab))]


# ---- grays ---------------------------------------------------------------------------------


def gray_lightness(gray) -> np.ndarray:
    """Oklab lightness of the neutral gray `gray` (0 to 255, any shape)."""
    channel = np.clip(np.asarray(gray, dtype=np.float64) / 255, 0.0, 1.0)
    linear = np.where(channel <= 0.04045, channel / 12.92, ((channel + 0.055) / 1.055) ** 2.4)
    return np.cbrt(linear)


def lightness_gray(lightness) -> np.ndarray:
    """The neutral gray (0 to 255, not rounded) whose Oklab lightness is `lightness`."""
    linear = np.clip(np.asarray(lightness, dtype=np.float64), 0.0, 1.0) ** 3
    encoded = np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - 0.055)
    return encoded * 255


#: Black & White adjustment settings (percent), fitted so the gray's Oklab lightness matches
#: the color's (Opus 5.5 with the color-scientist review, 2026-11-24). On a 16-step sRGB grid
#: the average error is 0.023 L and no pure hue is off by more than 0.062. Weights that make the
#: six pure hues exact (53 96 83 88 34 62) read every mixed color too light (+0.037 on average);
#: a full least-squares fit (40 92 78 84 19 55) makes pure blue far too dark (-0.14).
BW_WEIGHTS = {"red": 48, "yellow": 94, "green": 81, "cyan": 86, "blue": 27, "magenta": 58}


def black_and_white(rgb: np.ndarray, weights: Optional[dict] = None) -> np.ndarray:
    """Photoshop's Black & White adjustment: (n, 3) 8-bit RGB -> (n,) gray, 0 to 255.

    For each pixel, the smallest channel passes as it is; the step from it to the middle
    channel is weighted by the secondary hue the two largest channels make (yellow, cyan or
    magenta); the step from the middle to the largest by the primary hue (red, green or blue).
    """
    weights = BW_WEIGHTS if weights is None else weights
    values = np.asarray(rgb, dtype=np.float64).reshape(-1, 3)
    order = np.argsort(values, axis=1, kind="stable")
    rows = np.arange(len(values))
    low, mid, high = (values[rows, order[:, n]] for n in range(3))
    primary = np.array([weights["red"], weights["green"], weights["blue"]], dtype=np.float64) / 100
    # Indexed by (index of the largest + index of the middle channel): 1 = red+green, 2 = red+blue, 3 = green+blue.
    secondary = np.array([0.0, weights["yellow"], weights["magenta"], weights["cyan"]], dtype=np.float64) / 100
    gray = low + (mid - low) * secondary[order[:, 2] + order[:, 1]] + (high - mid) * primary[order[:, 2]]
    return np.clip(gray, 0.0, 255.0)


# ---- the ramp ------------------------------------------------------------------------------


class Ramp:
    """Palette colors from dark to light, and every color between two neighbors."""

    def __init__(self, colors: Sequence[str]) -> None:
        """`colors` most important first: of two with almost the same lightness, the first stays."""
        picked: list[str] = []
        for color in colors:
            if color:
                color = normalize_hex(color)
                if color not in picked:
                    picked.append(color)
        if not picked:
            raise ValueError("A ramp needs at least one color.")
        lab = lab_of(picked)
        #: Every distinct color given, including those the ramp leaves out (same lightness).
        self.palette: tuple[str, ...] = tuple(picked)
        self._palette_lab = lab
        keep: list[int] = []
        for index in range(len(picked)):
            if all(abs(lab[index, 0] - lab[other, 0]) >= SAME_LIGHTNESS for other in keep):
                keep.append(index)
        keep.sort(key=lambda index: lab[index, 0])
        self.colors: tuple[str, ...] = tuple(picked[index] for index in keep)
        self.lab: np.ndarray = lab[keep]
        self.lightness: np.ndarray = self.lab[:, 0]

    def __repr__(self) -> str:
        return f"Ramp({list(self.colors)!r})"

    def lab_at(self, lightness) -> np.ndarray:
        """Oklab (n, 3) on the ramp at each lightness; beyond its ends, its end colors."""
        wanted = np.clip(np.asarray(lightness, dtype=np.float64).ravel(), self.lightness[0], self.lightness[-1])
        if len(self.colors) == 1:
            return np.repeat(self.lab, len(wanted), axis=0)
        low = np.clip(np.searchsorted(self.lightness, wanted, side="right") - 1, 0, len(self.colors) - 2)
        share = (wanted - self.lightness[low]) / (self.lightness[low + 1] - self.lightness[low])
        return self.lab[low] + share[:, None] * (self.lab[low + 1] - self.lab[low])

    def color(self, color: str) -> str:
        """The ramp color with `color`'s lightness (between two palette colors when it falls there)."""
        return _hexes(self.lab_at(lab_of([color])[:, 0]))[0]

    @property
    def span(self) -> float:
        """How much lightness the ramp covers, darkest to lightest (0 for one color)."""
        return float(self.lightness[-1] - self.lightness[0])

    @property
    def left_out(self) -> tuple[str, ...]:
        """Palette colors the ramp leaves out, because a more used one has the same lightness."""
        return tuple(color for color in self.palette if color not in self.colors)

    def nearest(self, color: str) -> str:
        """The palette color for a flat `color`: always one of the palette's HEX values.

        Among the palette colors nearly as close in lightness as the closest one (within
        `NEAR_WINDOW`), the one closest in lightness plus colorfulness (Oklab chroma) wins, so a
        gray goes to a quiet color and a strong color to a strong one. Hue is never used.
        """
        lab = lab_of([color])[0]
        apart = np.abs(self._palette_lab[:, 0] - lab[0])
        score = apart + np.abs(np.hypot(self._palette_lab[:, 1], self._palette_lab[:, 2]) - np.hypot(lab[1], lab[2]))
        score[apart > apart.min() + NEAR_WINDOW] = np.inf
        return self.palette[int(np.argmin(score))]

    def gradient(self, stops: Sequence[str]) -> list[str]:
        """Each stop by its own lightness, so the gradient keeps its dark-to-light order."""
        if not stops:
            return []
        return _hexes(self.lab_at(lab_of(list(stops))[:, 0]))

    # -- pictures

    def _spread(self, share) -> np.ndarray:
        """Ramp lightness at `share` (0 = darkest palette color, 1 = lightest)."""
        return self.lightness[0] + np.asarray(share, dtype=np.float64) * self.span

    def picture_stops(self, step: int = PICTURE_STEP) -> list[tuple[int, str]]:
        """The Gradient Map for pictures: [(location 0 to 4096, HEX)], dark end first.

        It follows `black_and_white`: gray g (0 to 255) sits at location g / 255 * 4096. The
        picture's whole range is spread over the palette, as designers build a gradient map:
        black becomes the darkest palette color, white the lightest, and a gray of lightness t
        the ramp color t of the way between them. So a light palette still keeps a photo's
        detail instead of flattening its darks into one color. Each palette color sits exactly
        at its own place, so the tones there come out as that very HEX.
        """
        grays = sorted(set(range(0, 256, step)) | {255})
        stops = {}
        for gray, color in zip(grays, _hexes(self.lab_at(self._spread(gray_lightness(grays)))), strict=True):
            stops[round(gray / 255 * LOCATIONS)] = color
        for color, lightness in zip(self.colors, self.lightness, strict=True):
            share = (lightness - self.lightness[0]) / self.span if self.span > 0 else 0.0
            stops[int(round(float(lightness_gray(share)) / 255 * LOCATIONS))] = color
        return sorted(stops.items())

    def picture_table(self) -> np.ndarray:
        """(256, 3) 8-bit RGB for each gray: `picture_stops` blended straight from stop to stop."""
        stops = self.picture_stops()
        where = np.array([location for location, _ in stops], dtype=np.float64) / LOCATIONS * 255
        rgb = np.array([key_to_rgb(hex_to_key(color)) for _, color in stops], dtype=np.float64)
        grays = np.arange(256, dtype=np.float64)
        table = np.stack([np.interp(grays, where, rgb[:, channel]) for channel in range(3)], axis=1)
        return np.rint(table).astype(np.uint8)

    def picture(self, pixels: np.ndarray, weights: Optional[dict] = None, chunk: int = 1 << 20) -> np.ndarray:
        """`pixels` (height, width, 3 or 4) as the Black & White + Gradient Map pair draws them.

        Transparency is kept. Done in slices, so a large picture needs little extra memory.
        """
        out = np.array(pixels, dtype=np.uint8, copy=True)
        if not out.size:
            return out
        flat = out.reshape(-1, out.shape[-1])
        table = self.picture_table()
        for start in range(0, len(flat), chunk):
            part = flat[start : start + chunk, :3]
            part[:] = table[np.rint(black_and_white(part, weights)).astype(np.intp)]
        return out


# ---- the colors table ----------------------------------------------------------------------


class Table:
    """The colors table: each main color and what it becomes, plus the ramp of the result."""

    def __init__(self, colors: Sequence[str], targets: Sequence[Optional[str]]) -> None:
        """`colors` biggest area first (as in the table); a target of None or "" keeps its color."""
        count = min(len(colors), len(targets))
        self.colors = [normalize_hex(color) for color in colors[:count]]
        self.results = [normalize_hex(target) if target else color for color, target in zip(self.colors, targets[:count], strict=True)]
        self.changes = any(result != color for color, result in zip(self.colors, self.results, strict=True))
        self.ramp: Optional[Ramp] = Ramp(self.results) if self.results else None
        self._lab = lab_of(self.colors) if self.colors else np.zeros((0, 3))

    def owner(self, color: str) -> tuple[int, float]:
        """(index of the table color nearest to `color`, their Oklab distance)."""
        distance = np.linalg.norm(self._lab - lab_of([color])[0], axis=1)
        index = int(np.argmin(distance))
        return index, float(distance[index])

    def _stays(self, index: int) -> bool:
        return self.results[index] == self.colors[index]

    def solid(self, color: str) -> str:
        """What one flat color (fill, stroke, text, effect) becomes: always an exact HEX.

        A color that is (almost) a table color takes that color's new HEX. A color further
        away belongs to its nearest table color: if that one stays, it stays too; if not, it
        becomes the palette color closest to it in lightness.
        """
        color = normalize_hex(color)
        if not self.changes or self.ramp is None:
            return color
        index, distance = self.owner(color)
        if self._stays(index):
            return color
        if distance <= FOLLOW:
            return self.results[index]
        return self.ramp.nearest(color)

    def gradient(self, stops: Sequence[str]) -> list[str]:
        """What a gradient's stops become, in order. A gradient changes as a whole or not at all.

        When every stop belongs to a table color that stays, it stays. Otherwise each stop
        takes an exact palette HEX: a table color its own new HEX (or itself, if it stays),
        any other color the palette color closest to it in lightness, so no old color is
        left in a gradient that changes. That holds as long as it keeps the gradient's
        dark-to-light order and keeps clearly different stops different. If it would not (a
        dark color took a light role, or two stops would merge), every stop goes onto the ramp
        by its own lightness instead, so the gradient never flips and never goes flat.
        """
        stops = [normalize_hex(stop) for stop in stops]
        if not stops or not self.changes or self.ramp is None:
            return stops
        if all(self._stays(self.owner(stop)[0]) for stop in stops):
            return stops
        exact = [self._stop(stop) for stop in stops]
        if keeps_order(stops, exact):
            return exact
        return self.ramp.gradient(stops)

    def _stop(self, color: str) -> str:
        assert self.ramp is not None
        index, distance = self.owner(color)
        if distance <= FOLLOW:
            return color if self._stays(index) else self.results[index]
        return self.ramp.nearest(color)


def keeps_order(before: Sequence[str], after: Sequence[str]) -> bool:
    """True when every stop of `before` that is clearly lighter than another is still lighter
    in `after` (so the gradient neither flips nor merges those two stops)."""
    old, new = lab_of(list(before))[:, 0], lab_of(list(after))[:, 0]
    lighter = old[None, :] - old[:, None] >= SAME_LIGHTNESS  # [i, j]: stop j clearly lighter than stop i
    return bool(np.all(new[None, :] - new[:, None] > 0, where=lighter))
