"""Trace an image into flat-color vector shapes (SVG and PDF) for Illustrator and friends.

The steps:

1. **Colors.** Every visible pixel is given one of a few colors: either the colors you pass
   (for example your palette, so the logo comes out in exact hex codes) or colors found by
   k-means in Oklab, so similar shades merge the way the eye merges them.
2. **Clean up.** Stray pixels and one-pixel antialiasing fringes take their neighbors' color.
3. **Stack.** Colors are drawn bottom to top, background first. Each layer covers its own
   pixels *and every layer above it*, so neighboring shapes overlap under each other and no
   hairline gaps show between them (the "stacked" method of most tracers).
4. **Outlines.** Each layer's outline is followed along pixel edges, straightened with
   pixel-edge midpoints (45-degree staircases become straight), lightly smoothed,
   cut at sharp corners, and fitted with as few cubic curves as stay within the tolerance
   (Schneider's curve fitting, the method behind Illustrator-style tracing).

No Qt here, and no new dependencies: NumPy and Pillow only, so the window, the command line
and the packaged app all use the same code.

Made by an unrecorded model (work in progress found 2026-11-16); reviewed and released in 3.1
by Opus 5.5 on 2026-11-18. Fable 5.2: review.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from PIL import Image

from .colorspace import hex_to_key, keys_to_oklab, normalize_hex
from .index import AnalysisCancelled

#: Vector formats: key -> (label, extension).
VECTOR_FORMATS = {
    "svg": ("SVG (Illustrator, Figma, Inkscape, web)", ".svg"),
    "pdf": ("PDF (opens as editable shapes in Illustrator)", ".pdf"),
}

MIN_COLORS = 1
MAX_COLORS = 24


class TraceError(ValueError):
    """The image cannot be traced (for example, nothing in it is visible)."""


@dataclass(frozen=True)
class TraceSettings:
    #: How many colors to find when `colors` is not given.
    count: int = 4
    #: Exact colors to use (each pixel takes the nearest one). None = find `count` colors.
    colors: Optional[tuple[str, ...]] = None
    #: 0 = loose, simple shapes; 1 = follows every pixel.
    detail: float = 0.6
    #: 0 = every bend is a sharp corner; 1 = only very sharp bends stay corners.
    smoothness: float = 0.5
    #: Shapes smaller than this many pixels (at the traced size) are dropped.
    speckle: int = 16
    #: Leave out the background color (the most common color along the image's edge).
    drop_background: bool = False
    #: Longest side the image is traced at. Larger images are scaled down first; the
    #: result is drawn at the original size either way.
    max_side: int = 1600
    #: Pixels at least this opaque (0 to 255) count as visible.
    alpha_threshold: int = 128


@dataclass
class VectorLayer:
    color: str
    #: Closed subpaths. Each is a list of drawing commands:
    #: ("M", x, y), ("L", x, y) or ("C", x1, y1, x2, y2, x, y).
    paths: list[list[tuple]] = field(default_factory=list)
    pixels: int = 0


@dataclass
class VectorArt:
    width: int
    height: int
    #: Bottom to top.
    layers: list[VectorLayer]

    @property
    def colors(self) -> list[str]:
        return [layer.color for layer in self.layers]

    @property
    def shape_count(self) -> int:
        return sum(len(layer.paths) for layer in self.layers)


# --------------------------------------------------------------------------------------
# Colors
# --------------------------------------------------------------------------------------


def _rgb_keys(rgb: np.ndarray) -> np.ndarray:
    rgb = rgb.astype(np.int64)
    return (rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2]


def _nearest(lab: np.ndarray, centers: np.ndarray, chunk: int = 1 << 18) -> np.ndarray:
    labels = np.empty(len(lab), dtype=np.int32)
    for start in range(0, len(lab), chunk):
        part = lab[start : start + chunk]
        distance = ((part[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        labels[start : start + chunk] = distance.argmin(axis=1)
    return labels


def _kmeans(lab: np.ndarray, weights: np.ndarray, count: int, rounds: int = 20) -> np.ndarray:
    """Weighted k-means on distinct Oklab colors, k-means++ start, fixed seed (repeatable)."""
    rng = np.random.default_rng(7)
    count = min(count, len(lab))
    first = int(np.argmax(weights))
    centers = [lab[first]]
    nearest = ((lab - lab[first]) ** 2).sum(axis=1)
    for _ in range(1, count):
        score = nearest * weights
        total = score.sum()
        if total <= 0:
            break
        choice = int(rng.choice(len(lab), p=score / total))
        centers.append(lab[choice])
        nearest = np.minimum(nearest, ((lab - lab[choice]) ** 2).sum(axis=1))
    centers = np.array(centers)
    for _ in range(rounds):
        labels = _nearest(lab, centers)
        moved = centers.copy()
        for k in range(len(centers)):
            mine = labels == k
            if mine.any():
                moved[k] = np.average(lab[mine], axis=0, weights=weights[mine])
        if np.allclose(moved, centers, atol=1e-6):
            centers = moved
            break
        centers = moved
    return centers


def quantize(rgba: np.ndarray, settings: TraceSettings) -> tuple[np.ndarray, list[str]]:
    """Give each pixel a color number. Returns (labels with -1 for transparent, hex colors)."""
    height, width = rgba.shape[:2]
    visible = rgba[:, :, 3] >= settings.alpha_threshold
    if not visible.any():
        raise TraceError("Nothing in this image is visible to trace.")
    keys = _rgb_keys(rgba[visible][:, :3])
    distinct, inverse, counts = np.unique(keys, return_inverse=True, return_counts=True)
    lab = keys_to_oklab(distinct).T

    if settings.colors:
        colors = list(dict.fromkeys(normalize_hex(color) for color in settings.colors))
        centers = keys_to_oklab(np.array([hex_to_key(color) for color in colors], dtype=np.int64)).T
        labels = _nearest(lab, centers)
    else:
        count = max(MIN_COLORS, min(MAX_COLORS, int(settings.count)))
        centers = _kmeans(lab, counts.astype(np.float64), count)
        labels = _nearest(lab, centers)
        # Each color is the exact color most of its pixels have (a logo's real HEX code),
        # or, when no single color stands out (gradients, photos), their average.
        rgb = np.stack([(distinct >> 16) & 255, (distinct >> 8) & 255, distinct & 255], axis=1)
        colors = []
        for k in range(len(centers)):
            mine = np.flatnonzero(labels == k)
            if len(mine) == 0:
                colors.append("#000000")
                continue
            weights = counts[mine]
            top = mine[int(np.argmax(weights))]
            if counts[top] >= 0.2 * weights.sum():
                value = rgb[top]
            else:
                value = np.average(rgb[mine], axis=0, weights=weights)
            colors.append("#{:02X}{:02X}{:02X}".format(*(int(round(v)) for v in value)))

    out = np.full((height, width), -1, dtype=np.int32)
    out[visible] = labels[inverse]
    return out, colors


def _clean(labels: np.ndarray, passes: int = 1) -> np.ndarray:
    """Recolor stray pixels: any pixel that matches at most 2 of its 8 neighbors takes the
    most common neighboring color. That removes single pixels and the one-pixel fringes
    antialiasing leaves along edges, but keeps square corners square (a corner pixel
    matches 3 neighbors), unlike a plain majority filter."""
    height, width = labels.shape
    if passes <= 0 or height < 3 or width < 3:
        return labels
    labels = labels.copy()
    offsets = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
    for _ in range(passes):
        padded = np.pad(labels, 1, mode="edge")
        around = np.stack([padded[1 + dy : 1 + dy + height, 1 + dx : 1 + dx + width] for dy, dx in offsets])
        same = (around == labels[None]).sum(axis=0)
        rows, cols = np.nonzero(same <= 2)
        if len(rows) == 0:
            break
        neighbors = np.sort(around[:, rows, cols].T, axis=1)  # (n, 8)
        # Most common value per row: the longest run in each sorted row.
        best = neighbors[:, 0].copy()
        best_run = np.zeros(len(rows), dtype=np.int32)
        run = np.zeros(len(rows), dtype=np.int32)
        for column in range(8):
            if column:
                run = np.where(neighbors[:, column] == neighbors[:, column - 1], run + 1, 0)
            better = run > best_run
            best = np.where(better, neighbors[:, column], best)
            best_run = np.maximum(best_run, run)
        labels[rows, cols] = best
    return labels


# --------------------------------------------------------------------------------------
# Outlines
# --------------------------------------------------------------------------------------


def trace_loops(mask: np.ndarray) -> list[np.ndarray]:
    """Closed outlines of a boolean mask along pixel edges, as arrays of corner points (x, y).

    Outer edges run clockwise on screen, holes counter-clockwise. Pixels that touch only at
    a corner are kept apart.
    """
    height, width = mask.shape
    padded = np.zeros((height + 2, width + 2), dtype=bool)
    padded[1:-1, 1:-1] = mask
    inside = padded[1:-1, 1:-1]
    stride = width + 1

    starts, ends = [], []
    rows, cols = np.nonzero(inside & ~padded[:-2, 1:-1])  # top edges, going right
    starts.append(rows * stride + cols)
    ends.append(rows * stride + cols + 1)
    rows, cols = np.nonzero(inside & ~padded[1:-1, 2:])  # right edges, going down
    starts.append(rows * stride + cols + 1)
    ends.append((rows + 1) * stride + cols + 1)
    rows, cols = np.nonzero(inside & ~padded[2:, 1:-1])  # bottom edges, going left
    starts.append((rows + 1) * stride + cols + 1)
    ends.append((rows + 1) * stride + cols)
    rows, cols = np.nonzero(inside & ~padded[1:-1, :-2])  # left edges, going up
    starts.append((rows + 1) * stride + cols)
    ends.append(rows * stride + cols)
    start = np.concatenate(starts)
    end = np.concatenate(ends)
    if len(start) == 0:
        return []

    # At most two edges leave any corner (two when pixels touch diagonally).
    order = np.argsort(start, kind="stable")
    sorted_start = start[order]
    first_of = {}
    second_of = {}
    for position, vertex in enumerate(sorted_start.tolist()):
        if vertex in first_of:
            second_of[vertex] = int(order[position])
        else:
            first_of[vertex] = int(order[position])

    start_list = start.tolist()
    end_list = end.tolist()
    used = bytearray(len(start_list))
    loops = []
    for seed in range(len(start_list)):
        if used[seed]:
            continue
        points = []
        edge = seed
        while not used[edge]:
            used[edge] = 1
            a, b = start_list[edge], end_list[edge]
            points.append(a)
            if b in second_of:
                # Two ways on: turn right (toward the inside) so diagonal pixels stay apart.
                ax, ay = a % stride, a // stride
                bx, by = b % stride, b // stride
                dx, dy = bx - ax, by - ay
                right = (by + dx) * stride + (bx - dy)  # right turn on screen: (-dy, dx)
                options = (first_of[b], second_of[b])
                edge = next((e for e in options if end_list[e] == right and not used[e]), None)
                if edge is None:
                    edge = next((e for e in options if not used[e]), seed)
            else:
                edge = first_of.get(b, seed)
        array = np.array(points, dtype=np.int64)
        loops.append(np.stack([array % stride, array // stride], axis=1).astype(np.float64))
    return loops


def _signed_area(points: np.ndarray) -> float:
    x, y = points[:, 0], points[:, 1]
    inner = float(np.dot(x[:-1], y[1:]) - np.dot(x[1:], y[:-1]))
    return 0.5 * (inner + float(x[-1] * y[0] - x[0] * y[-1]))


def find_corners(points: np.ndarray, corner_degrees: float, reach: int = 4) -> np.ndarray:
    """Indexes of sharp corners on a closed, evenly spaced outline (sorted)."""
    count = len(points)
    if count < 2 * reach + 2:
        return np.zeros(0, dtype=np.int64)
    back = points - np.roll(points, reach, axis=0)
    ahead = np.roll(points, -reach, axis=0) - points
    cosine = (back * ahead).sum(axis=1) / (np.hypot(back[:, 0], back[:, 1]) * np.hypot(ahead[:, 0], ahead[:, 1]) + 1e-12)
    turn = np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0)))
    # Keep only the sharpest point of each bend.
    peak = np.ones(count, dtype=bool)
    for offset in range(1, reach + 1):
        peak &= turn >= np.roll(turn, offset)
        peak &= turn > np.roll(turn, -offset)
    return np.flatnonzero(peak & (turn > corner_degrees))


def _relax(points: np.ndarray, pinned: np.ndarray, rounds: int = 2) -> np.ndarray:
    """Light smoothing that irons out pixel steps; corners stay where they are."""
    points = points.copy()
    free = ~pinned
    for _ in range(rounds):
        averaged = (np.roll(points, 1, axis=0) + 2 * points + np.roll(points, -1, axis=0)) / 4.0
        points[free] = averaged[free]
    return points


def _unit(vector: np.ndarray) -> np.ndarray:
    length = math.hypot(vector[0], vector[1])
    return vector / length if length > 1e-12 else np.array([1.0, 0.0])


def _bezier(control: np.ndarray, t: np.ndarray) -> np.ndarray:
    u = 1.0 - t
    return (
        (u**3)[:, None] * control[0]
        + (3 * u * u * t)[:, None] * control[1]
        + (3 * u * t * t)[:, None] * control[2]
        + (t**3)[:, None] * control[3]
    )


def _chord_parameters(points: np.ndarray) -> np.ndarray:
    steps = np.hypot(*np.diff(points, axis=0).T)
    total = np.concatenate([[0.0], np.cumsum(steps)])
    return total / total[-1] if total[-1] > 0 else np.linspace(0, 1, len(points))


def _solve_bezier(points: np.ndarray, t: np.ndarray, start_tangent, end_tangent) -> np.ndarray:
    """Least-squares cubic with fixed end points and end directions (Schneider, 1990)."""
    first, last = points[0], points[-1]
    u = 1.0 - t
    a1 = (3 * u * u * t)[:, None] * start_tangent
    a2 = (3 * u * t * t)[:, None] * end_tangent
    c00 = (a1 * a1).sum()
    c01 = (a1 * a2).sum()
    c11 = (a2 * a2).sum()
    rest = points - ((u**3 + 3 * u * u * t)[:, None] * first + (3 * u * t * t + t**3)[:, None] * last)
    x0 = (a1 * rest).sum()
    x1 = (a2 * rest).sum()
    determinant = c00 * c11 - c01 * c01
    chord = math.hypot(*(last - first))
    alpha1 = alpha2 = 0.0
    if abs(determinant) > 1e-12:
        alpha1 = (x0 * c11 - x1 * c01) / determinant
        alpha2 = (c00 * x1 - c01 * x0) / determinant
    if alpha1 < 1e-6 * chord or alpha2 < 1e-6 * chord:
        alpha1 = alpha2 = chord / 3.0
    return np.array([first, first + start_tangent * alpha1, last + end_tangent * alpha2, last])


def _newton(control: np.ndarray, points: np.ndarray, t: np.ndarray) -> np.ndarray:
    d1 = 3 * np.diff(control, axis=0)
    d2 = 2 * np.diff(d1, axis=0)
    u = 1.0 - t
    q = _bezier(control, t)
    q1 = (u * u)[:, None] * d1[0] + (2 * u * t)[:, None] * d1[1] + (t * t)[:, None] * d1[2]
    q2 = u[:, None] * d2[0] + t[:, None] * d2[1]
    difference = q - points
    numerator = (difference * q1).sum(axis=1)
    denominator = (q1 * q1).sum(axis=1) + (difference * q2).sum(axis=1)
    safe = np.abs(denominator) > 1e-12
    out = t.copy()
    out[safe] -= numerator[safe] / denominator[safe]
    return np.clip(out, 0.0, 1.0)


def fit_curves(points: np.ndarray, start_tangent, end_tangent, tolerance: float, depth: int = 0) -> list[np.ndarray]:
    """Cubic Bezier pieces through an open run of points, each within `tolerance` of them."""
    if len(points) < 3:
        chord = math.hypot(*(points[-1] - points[0])) / 3.0
        return [np.array([points[0], points[0] + start_tangent * chord, points[-1] + end_tangent * chord, points[-1]])]
    t = _chord_parameters(points)
    control = _solve_bezier(points, t, start_tangent, end_tangent)
    squared = tolerance * tolerance
    for attempt in range(5):
        error = ((_bezier(control, t) - points) ** 2).sum(axis=1)
        worst = int(np.argmax(error))
        if error[worst] <= squared:
            return [control]
        if error[worst] > 16 * squared or attempt == 4:
            break
        t = _newton(control, points, t)
        control = _solve_bezier(points, t, start_tangent, end_tangent)
    if depth > 24:
        return [control]
    split = min(max(worst, 1), len(points) - 2)
    middle = _unit(points[split - 1] - points[split + 1])
    return fit_curves(points[: split + 1], start_tangent, middle, tolerance, depth + 1) + fit_curves(
        points[split:], -middle, end_tangent, tolerance, depth + 1
    )


def _end_tangent(run: np.ndarray, at_start: bool) -> np.ndarray:
    reach = min(4, len(run) - 1)
    return _unit(run[reach] - run[0]) if at_start else _unit(run[-1 - reach] - run[-1])


#: Mean offset (pixels) above which a nearly straight run is treated as a gentle curve.
_ARC_BIAS = 0.12


def _line_fits(run: np.ndarray, first: int, last: int, tolerance: float) -> bool:
    a, b = run[first], run[last]
    direction = b - a
    length = math.hypot(direction[0], direction[1])
    if length < 1e-9:
        return False
    part = run[first : last + 1]
    signed = (direction[0] * (part[:, 1] - a[1]) - direction[1] * (part[:, 0] - a[0])) / length
    # A real straight edge wobbles around its line; a gentle arc stays on one side of it.
    return float(np.abs(signed).max()) <= tolerance and abs(float(signed.mean())) <= _ARC_BIAS


def _longest_line(run: np.ndarray, first: int, tolerance: float, minimum: int) -> int:
    """Last index of the longest straight stretch from `first`, or `first` if it is too short."""
    end = len(run) - 1
    if first + minimum > end or not _line_fits(run, first, first + minimum, tolerance):
        return first
    good, step = first + minimum, minimum
    bad = None
    while bad is None:
        trial = good + step
        if trial >= end:
            if _line_fits(run, first, end, tolerance):
                return end
            bad = end
        elif _line_fits(run, first, trial, tolerance):
            good, step = trial, step * 2
        else:
            bad = trial
    while bad - good > 1:
        middle = (good + bad) // 2
        if _line_fits(run, first, middle, tolerance):
            good = middle
        else:
            bad = middle
    return good


def _radius(ring: np.ndarray, indexes) -> float:
    """Radius of the circle through three points of the ring (inf when they are in line)."""
    p0, p1, p2 = (ring[i % len(ring)] for i in indexes)
    first, second = p1 - p0, p2 - p0
    twice_area = abs(first[0] * second[1] - first[1] * second[0])
    if twice_area < 1e-9:
        return math.inf
    return math.hypot(*first) * math.hypot(*(p2 - p1)) * math.hypot(*second) / (2.0 * twice_area)


def _pieces(
    ring: np.ndarray, offset: int, length: int, tolerance: float, at_corners: bool
) -> list[tuple[str, int, int]]:
    """Split ring[offset : offset + length] into straight lines (kept exactly straight) and
    the curves between them.

    A pixel circle has flat stretches of its own (about 2 * sqrt(2 * radius * tolerance)
    long), so a line counts only when it is clearly longer than the flat stretch the
    curves on either side of it would make, or when it runs into a sharp corner.
    """
    run = ring[offset : offset + length]
    pieces: list[tuple[str, int, int]] = []
    last = len(run) - 1
    curve_from = 0
    index = 0
    while index < last:
        end = _longest_line(run, index, tolerance, SHORT_LINE)
        accepted = False
        if end > index:
            if at_corners and (index == 0 or end == last):
                accepted = True
            else:
                # The circle through the line's middle and points half a line-length beyond
                # each end: for the flat top of a big circle, that is the circle itself.
                start, stop = offset + index, offset + end
                middle = (start + stop) // 2
                radius = min(
                    _radius(ring, (start - reach, middle, stop + reach))
                    for reach in (max(6, (end - index) // 2), max(10, end - index))
                )
                accepted = math.isinf(radius) or end - index >= 3.2 * math.sqrt(2.0 * radius * tolerance)
        if accepted:
            if index > curve_from:
                pieces.append(("curve", curve_from, index))
            pieces.append(("line", index, end))
            index = curve_from = end
        else:
            index += 1
    if curve_from < last:
        pieces.append(("curve", curve_from, last))
    return pieces


#: Shortest straight line, in traced pixels.
SHORT_LINE = 8


def outline_commands(loop: np.ndarray, tolerance: float, corner_degrees: float, scale: float = 1.0) -> list[tuple]:
    """Smooth closed path for a pixel-edge loop: exact straight lines, smooth curves, and
    sharp points only at real corners."""
    # Midpoints of the pixel edges already turn 45-degree staircases into straight lines.
    dense = (loop + np.roll(loop, -1, axis=0)) / 2.0
    count = len(dense)
    corners = find_corners(dense, corner_degrees)
    pinned = np.zeros(count, dtype=bool)
    pinned[corners] = True
    dense = _relax(dense, pinned)
    # A corner sits on a pixel corner, not on the midpoint beside it (no clipped tips).
    for index in corners.tolist():
        a, b = dense[(index - 4) % count], dense[(index + 4) % count]
        chord = b - a
        options = (loop[index], loop[(index + 1) % count])
        dense[index] = max(options, key=lambda p: abs(chord[0] * (p[1] - a[1]) - chord[1] * (p[0] - a[0])))

    def tangent_at(index: int) -> np.ndarray:
        reach = max(1, min(6, count // 8))
        return _unit(dense[(index + reach) % count] - dense[(index - reach) % count])

    if len(corners) == 0:
        # No corners: cut the loop at two opposite points that join smoothly.
        cuts = [0, count // 2]
        smooth_cut = True
    else:
        cuts = corners.tolist()
        smooth_cut = False
    base = cuts[0]
    ring = np.roll(dense, -base, axis=0)
    closed = np.vstack([ring, ring[:1]])
    ring_twice = np.vstack([ring, ring])
    cuts = [(c - base) % count for c in cuts] + [count]
    line_tolerance = min(0.75, max(0.45, tolerance))

    def point(xy) -> tuple[float, float]:
        return float(xy[0] * scale), float(xy[1] * scale)

    commands: list[tuple] = [("M", *point(closed[0]))]
    for first, last in zip(cuts[:-1], cuts[1:]):
        run = closed[first : last + 1]
        if len(run) < 2:
            continue
        if smooth_cut:
            run_start, run_end = tangent_at(base + first), -tangent_at(base + last)
        else:
            run_start, run_end = _end_tangent(run, True), _end_tangent(run, False)
        pieces = _pieces(ring_twice, first, last - first + 1, line_tolerance, not smooth_cut)
        for number, (kind, a, b) in enumerate(pieces):
            if kind == "line":
                commands.append(("L", *point(run[b])))
                continue
            before = pieces[number - 1] if number > 0 else None
            after = pieces[number + 1] if number + 1 < len(pieces) else None
            start = _unit(run[before[2]] - run[before[1]]) if before else run_start
            end = -_unit(run[after[2]] - run[after[1]]) if after else run_end
            for piece in fit_curves(run[a : b + 1], start, end, tolerance):
                commands.append(("C", *point(piece[1]), *point(piece[2]), *point(piece[3])))
    return commands


# --------------------------------------------------------------------------------------
# Trace
# --------------------------------------------------------------------------------------


def _background_label(labels: np.ndarray, color_count: int) -> Optional[int]:
    edge = np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])
    edge = edge[edge >= 0]
    if len(edge) == 0:
        return None
    return int(np.bincount(edge, minlength=color_count).argmax())


def trace(
    rgba: np.ndarray,
    settings: TraceSettings = TraceSettings(),
    progress: Optional[Callable[[float, str], None]] = None,
    cancelled: Optional[Callable[[], bool]] = None,
) -> VectorArt:
    """Trace an RGBA image (height x width x 4, uint8) into stacked flat-color shapes.

    `progress(fraction, message)` and `cancelled()` work as in `ColorIndex.build`;
    cancelling raises `AnalysisCancelled`.
    """

    def check(fraction: float, message: str) -> None:
        if cancelled is not None and cancelled():
            raise AnalysisCancelled()
        if progress is not None:
            progress(fraction, message)

    check(0.0, "Finding the colors…")
    rgba = np.ascontiguousarray(rgba, dtype=np.uint8)
    height, width = rgba.shape[:2]
    if height == 0 or width == 0:
        raise TraceError("The image is empty.")
    scale = 1.0
    work = rgba
    longest = max(width, height)
    if longest > settings.max_side:
        factor = settings.max_side / longest
        size = (max(1, round(width * factor)), max(1, round(height * factor)))
        work = np.asarray(Image.fromarray(rgba, "RGBA").resize(size, Image.Resampling.LANCZOS))
        scale = width / size[0]

    labels, colors = quantize(work, settings)
    check(0.15, "Tracing the shapes…")
    labels = _clean(labels, passes=2 if settings.speckle > 0 else 0)
    counts = np.bincount(labels[labels >= 0], minlength=len(colors))

    background = _background_label(labels, len(colors))
    order = sorted(range(len(colors)), key=lambda k: (k != background, -counts[k]))
    order = [k for k in order if counts[k] > 0]
    rank = np.full(len(colors) + 1, -1, dtype=np.int32)  # last slot: transparent (-1)
    for position, k in enumerate(order):
        rank[k] = position
    ranks = rank[labels]

    detail = min(1.0, max(0.0, settings.detail))
    tolerance = 0.25 + (1.0 - detail) * 1.25
    corner_degrees = 40.0 + min(1.0, max(0.0, settings.smoothness)) * 60.0
    minimum_area = max(0, settings.speckle)

    layers = []
    for position, k in enumerate(order):
        if settings.drop_background and k == background and len(order) > 1:
            continue
        mask = ranks >= position
        layer = VectorLayer(colors[k], pixels=int(counts[k]))
        loops = trace_loops(mask)
        for number, loop in enumerate(loops):
            if number % 64 == 0:
                done = (position + number / max(1, len(loops))) / len(order)
                check(0.15 + 0.85 * done, f"Tracing color {position + 1} of {len(order)}…")
            if abs(_signed_area(loop)) < minimum_area:
                continue
            layer.paths.append(outline_commands(loop, tolerance, corner_degrees, scale))
        if layer.paths:
            layers.append(layer)
    check(1.0, "Done")
    return VectorArt(width, height, layers)


# --------------------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------------------


def _n(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _svg_d(path: list[tuple]) -> str:
    parts = []
    for command in path:
        parts.append(command[0] + " ".join(_n(v) for v in command[1:]))
    return "".join(parts) + "Z"


def to_svg(art: VectorArt, title: str = "Colorroom trace") -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{art.width}" height="{art.height}" '
        f'viewBox="0 0 {art.width} {art.height}">',
        f"<title>{_xml(title)}</title>",
    ]
    for layer in art.layers:
        name = layer.color.lstrip("#")
        d = "".join(_svg_d(path) for path in layer.paths)
        lines.append(f'<path id="color-{name}" fill="{layer.color}" fill-rule="evenodd" d="{d}"/>')
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def _xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def to_pdf(art: VectorArt, title: str = "Colorroom trace") -> bytes:
    """A one-page PDF, one point per pixel, every color a compound shape."""
    ops = [f"1 0 0 -1 0 {art.height} cm"]
    for layer in art.layers:
        key = hex_to_key(layer.color)
        r, g, b = (key >> 16) & 255, (key >> 8) & 255, key & 255
        ops.append(f"{_n(r / 255)} {_n(g / 255)} {_n(b / 255)} rg")
        for path in layer.paths:
            for command in path:
                values = " ".join(_n(v) for v in command[1:])
                ops.append(f"{values} {dict(M='m', L='l', C='c')[command[0]]}")
            ops.append("h")
        ops.append("f*")
    content = ("\n".join(ops) + "\n").encode("ascii")
    safe_title = title.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {art.width} {art.height}] /Contents 4 0 R "
        f"/Resources << >> >>".encode("ascii"),
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream",
        b"<< /Title (" + safe_title + b") /Producer (Colorroom FABLE) >>",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 5 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def save_vector(art: VectorArt, path, title: str = "Colorroom trace") -> Path:
    """Write SVG or PDF, chosen by the file extension."""
    target = Path(path)
    suffix = target.suffix.lower()
    if suffix == ".svg":
        target.write_text(to_svg(art, title), encoding="utf-8")
    elif suffix == ".pdf":
        target.write_bytes(to_pdf(art, title))
    else:
        raise ValueError(f"Unknown vector format {target.suffix!r}: use .svg or .pdf.")
    return target
