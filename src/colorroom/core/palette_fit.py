"""Enough colors for the file, photos, and gray (launch plan R8–R10). Qt-free.

Made by Opus 5.5 (2026-11-25), after the user's second test round.

Why: a finished design has many color groups, but the colors table used to find only 6 and let
each take one of 6 roles, so a 10-group file collapsed onto a few colors and looked muddy, and
extra palette colors went unused. Here:

* `needs`: how many palette colors the open file needs (its color groups) against how many the
  palette has, as a plain line for the person.
* `suggest_extras`: 2–3 sets of extra colors built from the palette (in-between tones, lighter
  and darker, matched to the file). The person picks one; nothing is added silently.
* Jobs: besides a role name, "" (keep) and `designer.BLEND`, a file color can take a palette
  HEX directly ("#RRGGBB") or `TONE`: the palette color whose lightness fits its place in the
  file, chosen again for every palette (`resolve_jobs`). `suggest_jobs` gives TONE to the colors
  that used to fall back on Surface, so spare palette colors get used.
* Photos (`PHOTO_MODES`): keep, greyscale (Photoshop's Black & White, `tonemap.black_and_white`)
  or palette tones (the Black & White + Gradient Map pair, `tonemap.Ramp.picture`).
* Gray: `grey_of` / `greyscale_pixels` give each color the neutral gray of the same Oklab
  lightness, for the Greyscale view and "Export greyscale copy".
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

from . import tonemap
from .colorspace import normalize_hex
from .designer import BLEND, ROLE_NAMES, _oklab_to_rgb, _rgb_to_oklab

#: Most main colors the Your-project tab looks for in a file (was a fixed 6 until 2026-11-25).
MAIN_COLORS = 12
#: The job "a palette color of matching lightness", resolved for the palette in use.
TONE = "Tone"
#: A color group covering less of the picture than this does not need a palette color of its own.
SIGNIFICANT = 0.003
#: File colors closer than this (Oklab distance) count as one group.
SAME_GROUP = 0.05
#: An extra color is at least this far (Oklab distance) from every palette color and every other extra.
DISTINCT = 0.04
#: TONE prefers an unused palette color when it is at most this much further in lightness.
SPARE_WINDOW = 0.15

PHOTO_MODES = ("keep", "grey", "palette")
PHOTO_LABELS = {"keep": "Keep", "grey": "Greyscale", "palette": "Palette tones"}
PHOTO_TIPS = {
    "keep": "Photos keep their own colors.",
    "grey": "Photos turn black and white (in Photoshop: an editable Black & White layer; your pixels stay).",
    "palette": "Photos are toned with your palette, dark to light, like a duotone (in Photoshop: Black & White + Gradient Map).",
}
DEFAULT_PHOTO_MODE = "grey"
#: The name of the Gradient Map Colorroom adds above a photo turned gray (its Black & White
#: partner keeps the usual name, `photoshop_win.TONE_NAMES[0]`).
GREY_MAP_NAME = "Colorroom tone: gray"

#: The Gradient Map that leaves a black-and-white picture as it is: a gray at every 16 levels.
GREY_STOPS = [(round(gray / 255 * tonemap.LOCATIONS), "#%02X%02X%02X" % (gray, gray, gray)) for gray in sorted(set(range(0, 256, 16)) | {255})]


# ---- helpers -------------------------------------------------------------------------------


def _lab(colors: Sequence[str]) -> np.ndarray:
    return tonemap.lab_of(list(colors)) if colors else np.zeros((0, 3))


def _hexes(lab: np.ndarray) -> list[str]:
    rgb = _oklab_to_rgb(tonemap.fit_to_screen(np.asarray(lab, dtype=np.float64).reshape(-1, 3)))
    return ["#%02X%02X%02X" % tuple(int(value) for value in row) for row in rgb]


def _unique(colors: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(normalize_hex(color) for color in colors if color))


def _chroma(lab: np.ndarray) -> np.ndarray:
    return np.hypot(lab[..., 1], lab[..., 2])


# ---- how many colors the file needs ----------------------------------------------------------


def color_groups(layers) -> list[int]:
    """Main colors that need a palette color of their own, biggest first: not in-between shades
    (they follow their two ends), not specks, and not near twins of a bigger one."""
    blended = {blend.index for blend in getattr(layers, "blends", ())}
    lab = _lab(layers.colors)
    groups: list[int] = []
    for index in sorted(range(len(layers.colors)), key=lambda i: -layers.shares[i]):
        if index in blended or layers.shares[index] < SIGNIFICANT:
            continue
        if any(float(np.linalg.norm(lab[index] - lab[other])) < SAME_GROUP for other in groups):
            continue
        groups.append(index)
    return groups


@dataclass
class Needs:
    """How many palette colors the open file needs, against what the palette has."""

    groups: int  # color groups in the file
    have: int  # distinct colors in the palette

    @property
    def missing(self) -> int:
        return max(0, self.groups - self.have)

    def line(self) -> str:
        groups = f"{self.groups} color {'group' if self.groups == 1 else 'groups'}"
        have = f"{self.have} {'color' if self.have == 1 else 'colors'}"
        if not self.groups:
            return ""
        if not self.missing:
            return f"This file has {groups}; your palette's {have} are enough for each to get its own."
        more = f"{self.missing} more" if self.missing > 1 else "1 more"
        return f"This file has {groups}, your palette {have}. Add {more} so every part gets its own color:"


def needs(layers, palette: Sequence[str]) -> Needs:
    if layers is None:
        return Needs(0, len(_unique(palette)))
    return Needs(len(color_groups(layers)), len(_unique(palette)))


# ---- extra colors ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Extras:
    """One set of extra colors the person can add to the palette."""

    key: str  # "between", "range" or "file"
    label: str
    why: str
    colors: tuple


def _pick(candidates: np.ndarray, taken: np.ndarray, count: int) -> list[str]:
    """Up to `count` of `candidates` (Oklab, in order of preference), each clearly different
    from everything taken so far. Returned as HEX, fitted to the screen."""
    chosen: list[str] = []
    have = [row for row in np.asarray(taken).reshape(-1, 3)]
    for row in np.asarray(candidates).reshape(-1, 3):
        color = _hexes(row)[0]
        lab = _lab([color])[0]
        if all(float(np.linalg.norm(lab - other)) >= DISTINCT for other in have):
            chosen.append(color)
            have.append(lab)
            if len(chosen) == count:
                break
    return chosen


def _in_between(palette: list[str], count: int) -> list[str]:
    """Split the widest lightness gap of the palette again and again: smooth steps between colors."""
    points = sorted((row for row in _lab(palette)), key=lambda row: row[0])
    if len(points) == 1:  # one color: steps toward a deep and a pale version of it
        only = points[0]
        deep = np.array([max(0.12, only[0] - 0.45), only[1] * 0.6, only[2] * 0.6])
        pale = np.array([min(0.97, only[0] + 0.45), only[1] * 0.3, only[2] * 0.3])
        points = [deep, only, pale]
    made = []
    for _ in range(count * 3):
        gaps = [(points[i + 1][0] - points[i][0], i) for i in range(len(points) - 1)]
        if not gaps:
            break
        gap, at = max(gaps, key=lambda item: item[0])
        if gap < 0.03:
            break
        middle = (points[at] + points[at + 1]) / 2
        points.insert(at + 1, middle)
        made.append(middle)
    return _pick(np.array(made) if made else np.zeros((0, 3)), _lab(palette), count)


def _lighter_and_darker(palette: list[str], count: int) -> list[str]:
    """Lighter and darker versions of the palette's strongest colors first."""
    lab = _lab(palette)
    order = np.argsort(-_chroma(lab))
    candidates = []
    for step in (0.14, 0.26, 0.38):
        for index in order:
            for sign in (1, -1):
                lightness = lab[index, 0] + sign * step
                if 0.14 <= lightness <= 0.97:
                    # Pale tints lose some colorfulness, as paint mixed with white does.
                    keep = 0.75 if sign > 0 else 0.95
                    candidates.append([lightness, lab[index, 1] * keep, lab[index, 2] * keep])
    return _pick(np.array(candidates) if candidates else np.zeros((0, 3)), lab, count)


def _matched_to_file(palette: list[str], layers, count: int) -> list[str]:
    """The palette's own hues at the lightness of each part of the file, biggest part first, so
    the file keeps its light and dark structure in the palette's colors."""
    groups = color_groups(layers)
    if not groups:
        return []
    pal = _lab(palette)
    file_lab = _lab([layers.colors[index] for index in groups])
    file_low, file_high = float(file_lab[:, 0].min()), float(file_lab[:, 0].max())
    pal_low, pal_high = float(pal[:, 0].min()), float(pal[:, 0].max())
    # Halfway between the palette's range and the file's: a narrow palette reaches a bit further.
    low, high = min(pal_low, (pal_low + file_low) / 2), max(pal_high, (pal_high + file_high) / 2)
    span = file_high - file_low
    candidates = []
    file_chroma = _chroma(file_lab)
    quiet = int(np.argmin(_chroma(pal)))
    for row, chroma in zip(file_lab, file_chroma, strict=True):
        share = (row[0] - file_low) / span if span > 0.05 else 0.5
        lightness = low + share * (high - low)
        if chroma > 0.04:  # a colorful part: the palette color of the nearest hue
            hue = math.atan2(row[2], row[1])
            apart = [abs(math.remainder(math.atan2(p[2], p[1]) - hue, math.tau)) if _chroma(p) > 0.02 else math.pi for p in pal]
            family = pal[int(np.argmin(apart))]
        else:  # a gray part: the palette's quietest color
            family = pal[quiet]
        candidates.append([lightness, family[1], family[2]])
    return _pick(np.array(candidates), pal, count)


def suggest_extras(palette: Sequence[str], layers, count: int) -> list[Extras]:
    """Sets of `count` extra colors for `palette`, for the open file. Sets that come out empty or
    the same as an earlier set are left out."""
    palette = _unique(palette)
    if not palette or count <= 0:
        return []
    made = [
        Extras("between", "In-between tones", "Steps between your colors, so shading and small parts stay smooth.", tuple(_in_between(palette, count))),
        Extras("range", "Lighter and darker", "Lighter and darker versions of your strongest colors.", tuple(_lighter_and_darker(palette, count))),
    ]
    if layers is not None:
        matched = tuple(_matched_to_file(palette, layers, count))
        made.append(Extras("file", "Matched to your file", "Your palette's colors at the lightness of each part of the file.", matched))
    result: list[Extras] = []
    for extras in made:
        if extras.colors and all(set(extras.colors) != set(other.colors) for other in result):
            result.append(extras)
    return result


# ---- jobs: roles, palette colors and "by tone" -------------------------------------------------


def suggest_jobs(layers, roles) -> list[str]:
    """`designer.suggest_targets`, except that only the biggest leftover color keeps Surface: the
    others go TONE, so each finds a palette color of its own lightness instead of all becoming
    the Surface color."""
    from .designer import suggest_targets

    jobs = suggest_targets(layers, roles)
    surface = [index for index, job in enumerate(jobs) if job == "Surface"]
    for index in surface[1:]:
        jobs[index] = TONE
    return jobs


def is_job(job: str) -> bool:
    """True for every job a file color can have."""
    if job in ("", BLEND, TONE) or job in ROLE_NAMES:
        return True
    try:
        normalize_hex(job)
    except (ValueError, TypeError):
        return False
    return job.startswith("#")


def resolve_jobs(colors: Sequence[str], shares: Sequence[float], jobs: Sequence[str], table: dict, palette: Sequence[str]) -> list[str]:
    """`jobs` ready for `designer.job_targets`: every TONE becomes a palette HEX.

    A HEX that is no longer in the palette (another palette was chosen) counts as TONE. TONE
    keeps the file's light-and-dark structure: the colors that already have a role or a palette
    color, and those kept as they are, are anchors (file lightness -> new lightness), every TONE
    color's lightness is read
    off the line through them, and it takes the palette color closest to that, preferring one
    nothing else uses yet (biggest file colors choose first).
    """
    palette = _unique(palette)
    count = min(len(colors), len(jobs))
    jobs = list(jobs[:count])
    if not palette:
        return ["" if job == TONE or job.startswith("#") else job for job in jobs]
    out = []
    for job in jobs:
        if job.startswith("#"):
            hexed = normalize_hex(job)
            out.append(hexed if hexed in palette else TONE)
        else:
            out.append(job)
    tone = [index for index, job in enumerate(out) if job == TONE]
    if not tone:
        return out
    file_l = _lab(list(colors[:count]))[:, 0]
    pal_lab = _lab(palette)
    anchors = []
    for index, job in enumerate(out):
        target = job if job.startswith("#") else table.get(job) if job in table else None
        if target:
            anchors.append((float(file_l[index]), float(_lab([target])[0, 0])))
        elif job == "":  # a color kept as it is stays exactly as light
            anchors.append((float(file_l[index]), float(file_l[index])))
    if anchors:
        anchors.sort()
        xs: list[float] = []
        ys: list[float] = []
        for x, y in anchors:
            if xs and abs(x - xs[-1]) < 1e-6:
                ys[-1] = (ys[-1] + y) / 2
            else:
                xs.append(x)
                ys.append(y)
        if len(xs) == 1:
            wanted = {index: ys[0] + (file_l[index] - xs[0]) for index in tone}
        else:
            wanted = {index: float(np.interp(file_l[index], xs, ys)) for index in tone}
    else:
        low, high = float(file_l.min()), float(file_l.max())
        p_low, p_high = float(pal_lab[:, 0].min()), float(pal_lab[:, 0].max())
        wanted = {index: p_low + ((file_l[index] - low) / (high - low) if high - low > 0.05 else 0.5) * (p_high - p_low) for index in tone}
    used = {target for job in out for target in [job if job.startswith("#") else table.get(job) if job in table else None] if target}
    spare = [color for color in palette if color not in used]
    for index in sorted(tone, key=lambda i: -(shares[i] if i < len(shares) else 0.0)):
        apart = np.abs(pal_lab[:, 0] - wanted[index])
        best = palette[int(np.argmin(apart))]
        if spare:
            spare_apart = {color: float(apart[palette.index(color)]) for color in spare}
            nearest_spare = min(spare_apart, key=lambda color: spare_apart[color])
            if spare_apart[nearest_spare] <= float(apart.min()) + SPARE_WINDOW:
                best = nearest_spare
                spare.remove(nearest_spare)
        out[index] = best
    return out


# ---- gray ------------------------------------------------------------------------------------


def greyscale_pixels(rgb: np.ndarray) -> np.ndarray:
    """(n, 3) 8-bit RGB -> (n, 3) neutral grays with the same Oklab lightness."""
    values = np.asarray(rgb, dtype=np.uint8).reshape(-1, 3)
    gray = np.rint(tonemap.lightness_gray(_rgb_to_oklab(values)[:, 0])).astype(np.uint8)
    return np.repeat(gray[:, None], 3, axis=1)


def grey_of(color: str) -> str:
    """The neutral gray with `color`'s Oklab lightness."""
    rgb = np.array([[int(normalize_hex(color)[i : i + 2], 16) for i in (1, 3, 5)]], dtype=np.uint8)
    return "#%02X%02X%02X" % tuple(int(value) for value in greyscale_pixels(rgb)[0])


def greyscale_image(rgba: np.ndarray, keep: Optional[np.ndarray] = None, chunk: int = 1 << 20) -> np.ndarray:
    """`rgba` (height, width, 3 or 4) in gray by lightness; pixels in `keep` (height, width) stay."""
    out = np.array(rgba, dtype=np.uint8, copy=True)
    flat = out.reshape(-1, out.shape[-1])
    mask = None if keep is None else ~np.asarray(keep, dtype=bool).reshape(-1)
    for start in range(0, len(flat), chunk):
        part = flat[start : start + chunk, :3]
        gray = greyscale_pixels(part)
        if mask is None:
            part[:] = gray
        else:
            here = mask[start : start + chunk]
            part[here] = gray[here]
    return out


def tone_photos(rgba: np.ndarray, photos: Optional[np.ndarray], mode: str, ramp: Optional[tonemap.Ramp]) -> np.ndarray:
    """`rgba` with the pixels in `photos` (height, width) toned as `mode` says. Keep (or no
    photos) returns the picture as it is. Palette tones without a ramp falls back to gray."""
    if mode == "keep" or photos is None:
        return rgba
    mask = np.asarray(photos, dtype=bool).reshape(-1)
    if not mask.any():
        return rgba
    out = np.array(rgba, dtype=np.uint8, copy=True)
    flat = out.reshape(-1, out.shape[-1])
    pixels = flat[mask, :3]
    gray = np.rint(tonemap.black_and_white(pixels)).astype(np.intp)
    if mode == "palette" and ramp is not None:
        flat[mask, :3] = ramp.picture_table()[gray]
    else:
        flat[mask, :3] = np.repeat(gray.astype(np.uint8)[:, None], 3, axis=1)
    return out


def scaled_mask(mask: Optional[np.ndarray], shape) -> Optional[np.ndarray]:
    """A (height, width) mask at another size (nearest pixel), or None."""
    if mask is None:
        return None
    mask = np.asarray(mask, dtype=bool)
    height, width = int(shape[0]), int(shape[1])
    if mask.shape == (height, width):
        return mask
    rows = np.minimum((np.arange(height) * mask.shape[0]) // max(1, height), mask.shape[0] - 1)
    columns = np.minimum((np.arange(width) * mask.shape[1]) // max(1, width), mask.shape[1] - 1)
    return mask[rows[:, None], columns[None, :]]
