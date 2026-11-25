"""The design programs behind "Export to Photoshop / Illustrator / InDesign" (route A).

Made by Opus 5.5 (2026-11-14), for Fable 5.2 to review.

`program_links()` gives `ProjectPage.set_app_links` one link per file format. When the person
presses Export, the link:

1. asks the program for the file's exact colors (`Bridge.read`): fills, strokes, text runs,
   gradient and gradient map stops, effects, swatches;
2. works out what the preview does to each of those exact colors (`exact_mapping`: the same
   color moves as the preview, applied to the exact values), so the program changes exactly
   what the person saw change, and only by HEX values the file really holds;
3. lets the program write "name - Colorroom A.ext" beside the original (`Bridge.apply`), which
   reads the saved copy back and checks every color, and returns that report.

For InDesign files the link can also draw page 1 (`preview`), because Colorroom cannot draw
.indd or .idml itself. Nothing here imports pywin32 or window code until a link is used.
Qt-free.

Photoshop goes tone first (launch plan R6, Opus 5.5, 2026-11-24): `tone_plan` decides each
exact color by the colors table and the palette's ramp (`tonemap`), not by the preview's
hue steps, and tones picture layers with a Black & White + Gradient Map pair.
"""

from __future__ import annotations

import dataclasses
import os
import re
import tempfile
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from . import tonemap
from .colorspace import hex_to_key, key_to_rgb, normalize_hex
from .file_export import Recipe, recolor_pixels

Progress = Optional[Callable[[float, str], None]]
Cancelled = Optional[Callable[[], bool]]

PROGRAMS = {"psd": "Photoshop", "psb": "Photoshop", "ai": "Illustrator", "indd": "InDesign", "idml": "InDesign"}
PREVIEW_PPI = 150.0  # InDesign page pictures: plenty for the preview, quick to make
PICTURE_KINDS = ("image", "smart-object")  # layers whose colors are pixels: toned, never recolored
LEFT_ALONE_OVERLAP = 0.5  # a picture layer this much the same (overlap ÷ union) as an area left alone stays as it is
_STOP_KEY = re.compile(r"^(.*)/(?:colors|Clrs)/\d+/(?:color|Clr )$")


def exact_mapping(exact_colors, recipe: Recipe) -> dict:
    """{exact HEX in the file: new HEX} for every exact color the preview's moves change.

    Each exact color is treated as one pixel of the preview: it moves by the same steps, so a
    flat color the person sees turn navy becomes that navy in the file. Areas left alone are
    about pictures, which the programs never change, so they play no part here.
    """
    colors = list(dict.fromkeys(normalize_hex(color) for color in exact_colors if color))
    if not colors:
        return {}
    strip = np.zeros((1, len(colors), 4), dtype=np.uint8)
    for position, color in enumerate(colors):
        strip[0, position, :3] = key_to_rgb(hex_to_key(color))
        strip[0, position, 3] = 255
    moved = recolor_pixels(strip, dataclasses.replace(recipe, boxes=[]))
    mapping = {}
    for position, color in enumerate(colors):
        new = "#%02X%02X%02X" % tuple(int(value) for value in moved[0, position, :3])
        if new != color:
            mapping[color] = new
    return mapping


@dataclasses.dataclass
class TonePlan:
    """What a tone-first export changes (see `tone_plan`)."""

    parts: dict  # {layer id: {part key: new HEX}}, only the parts that change
    mapping: dict  # {old HEX: new HEX} of the flat colors, for the report
    tone: Optional[dict] = None  # {"layers": [ids], "stops": [[location, HEX]], "bw": weights}, or None
    notes: list = dataclasses.field(default_factory=list)  # plain words for the export report

    @property
    def count(self) -> int:
        """How many single colors change."""
        return sum(len(keys) for keys in self.parts.values())

    @property
    def toned(self) -> int:
        return len(self.tone["layers"]) if self.tone else 0

    @property
    def empty(self) -> bool:
        return not self.parts and not self.toned


def _overlap(first, second) -> float:
    """Overlap ÷ union of two (left, top, right, bottom) boxes."""
    width = min(first[2], second[2]) - max(first[0], second[0])
    height = min(first[3], second[3]) - max(first[1], second[1])
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    union = (first[2] - first[0]) * (first[3] - first[1]) + (second[2] - second[0]) * (second[3] - second[1]) - shared
    return shared / union if union > 0 else 0.0


def tone_plan(manifest, recipe: Recipe) -> TonePlan:
    """Every exact color of a program's file, decided tone first (launch plan R6).

    * Flat colors (fills, strokes, text, effects) go through `tonemap.Table.solid`: a table
      color takes its new HEX exactly; a color further away stays if the table color it is
      nearest to stays, else it becomes the palette color closest to it in lightness.
    * Gradient stops go through `tonemap.Table.gradient`, one gradient at a time, so a
      gradient (or gradient map) changes as a whole and keeps its dark-to-light order.
    * Pixel layers and smart objects get a Black & White + Gradient Map pair of the palette's
      ramp, unless the person left that area alone in the preview. (Photoshop itself skips a
      layer a Color Overlay covers: Normal, 100%; the overlay's color is changed instead.)
    """
    table = tonemap.Table(recipe.colors, recipe.targets)
    parts: dict = {}
    mapping: dict = {}
    for layer in manifest.layers:
        changed = {}
        gradients: dict = {}
        for part in layer.parts:
            if not part.hex:
                continue
            old = normalize_hex(part.hex)
            match = _STOP_KEY.match(part.key)  # gradient fills, gradient maps, gradient overlays, gradient strokes
            if match or part.where == "gradient":
                gradients.setdefault(match.group(1) if match else part.key, []).append((part.key, old))
                continue
            new = table.solid(old)
            if new != old:
                changed[part.key] = new
                mapping[old] = new
        for stops in gradients.values():
            for (key, old), new in zip(stops, table.gradient([old for _, old in stops]), strict=True):
                if new != old:
                    changed[key] = new
        if changed:
            parts[layer.id] = changed
    tone = None
    if table.changes and table.ramp is not None:
        boxes = list(recipe.boxes or [])
        layers = [
            layer.id
            for layer in manifest.layers
            if layer.kind in PICTURE_KINDS
            and not (layer.bounds and any(_overlap(layer.bounds, box) >= LEFT_ALONE_OVERLAP for box in boxes))
        ]
        if layers:
            tone = {"layers": layers, "stops": [[location, color] for location, color in table.ramp.picture_stops()], "bw": dict(tonemap.BW_WEIGHTS)}
    return TonePlan(parts, mapping, tone, _notes(manifest, table.ramp, tone))


def _notes(manifest, ramp, tone) -> list:
    """What the person should know about a tone-first export, in plain words."""
    notes: list[str] = []
    if ramp is None:
        return notes
    if tone and ramp.span < tonemap.NARROW_SPAN:
        notes.append(
            "Your palette's colors are all about equally light, so the photos and pixel layers toned to it look flat. "
            "For more depth, add a clearly darker and a clearly lighter color, or leave the photos alone."
        )
    if ramp.left_out:
        names = ", ".join(ramp.left_out)
        notes.append(
            f"{names} {'is' if len(ramp.left_out) == 1 else 'are'} almost as light as another palette color, so photos and "
            "gradients use only the other one. Flat colors can still become it."
        )
    profile = str(getattr(manifest, "color_profile", "") or "")
    if profile and "srgb" not in profile.lower():
        notes.append(
            f"This document uses the color profile “{profile}”, not sRGB. The HEX values are written as they are, "
            "so the colors may look a little different in Photoshop than in Colorroom's preview."
        )
    return notes


class ProgramLink:
    """One design program, in the shape `ProjectPage.set_app_links` expects."""

    def __init__(self, program: str, factory: Callable, work_dir: Optional[Path] = None) -> None:
        self.program = program
        self._factory = factory
        self._bridge = None
        self.work_dir = Path(work_dir) if work_dir else Path(tempfile.gettempdir()) / "Colorroom"

    def bridge(self):
        if self._bridge is None:
            self._bridge = self._factory()
        return self._bridge

    def available(self) -> bool:
        """True when the program is installed and can be driven. Never starts it."""
        try:
            return bool(self.bridge().available())
        except Exception:
            return False

    def export(self, request, progress: Progress = None, cancelled: Cancelled = None):
        """Let the program recolor a copy of the file; returns its checked `ApplyReport`."""
        from .index import AnalysisCancelled

        tell = progress or (lambda fraction, text: None)
        name = Path(request.source_path).name
        tell(0.05, f"Asking {self.program} for the exact colors in {name}…")
        self.work_dir.mkdir(parents=True, exist_ok=True)
        manifest = self.bridge().read(request.source_path, work_dir=self.work_dir, preview=False)
        if cancelled is not None and cancelled():
            raise AnalysisCancelled()
        report = self._write(request, manifest, name, tell)
        tell(1.0, "Done")
        return report

    def _nothing(self, name: str):
        from .bridges import BridgeError

        return BridgeError(
            f"None of the exact colors in {name} change with these choices, so {self.program} was not asked "
            "to save a copy. Give one of the file's colors a different role and try again."
        )

    def _write(self, request, manifest, name: str, tell):
        mapping = exact_mapping([color.hex for color in manifest.colors()], request.recipe)
        if not mapping:
            raise self._nothing(name)
        tell(0.35, f"{self.program} is changing {len(mapping)} {'color' if len(mapping) == 1 else 'colors'} in a copy of {name}…")
        return self.bridge().apply(request.source_path, mapping, option="A")


class _PhotoshopLink(ProgramLink):
    """Photoshop goes tone first: see `tone_plan`."""

    def _write(self, request, manifest, name: str, tell):
        plan = tone_plan(manifest, request.recipe)
        if plan.empty:
            raise self._nothing(name)
        words = []
        if plan.count:
            words.append(f"{plan.count} {'color' if plan.count == 1 else 'colors'}")
        if plan.toned:
            words.append(f"the tones of {plan.toned} picture {'layer' if plan.toned == 1 else 'layers'}")
        tell(0.35, f"{self.program} is changing {' and '.join(words)} in a copy of {name}…")
        report = self.bridge().apply(request.source_path, plan.mapping, option="A", parts=plan.parts, tone=plan.tone)
        report.notes.extend(plan.notes)
        return report


class _InDesignLink(ProgramLink):
    """InDesign also draws the pages Colorroom cannot draw itself (.indd, .idml)."""

    def preview(self, path, progress: Progress = None, cancelled: Cancelled = None) -> np.ndarray:
        """Page 1 as an RGBA picture, drawn by InDesign."""
        from PIL import Image

        tell = progress or (lambda fraction, text: None)
        tell(0.1, f"Asking {self.program} for a picture of {Path(path).name}…")
        self.work_dir.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(suffix=".png", prefix="page-", dir=self.work_dir)
        os.close(handle)
        out = Path(name)
        try:
            self.bridge().preview(path, out, page=1, resolution=PREVIEW_PPI)
            with Image.open(out) as image:
                return np.array(image.convert("RGBA"), dtype=np.uint8)
        finally:
            try:
                out.unlink()
            except OSError:
                pass


def program_links(start: bool = True) -> dict:
    """{file format: link} for every design program Colorroom can drive on this computer.

    `start` lets a link start the program when it is not running. The window asks the person
    once before the first export (see `ProjectPage.confirm_app`).
    """
    from . import bridges

    photoshop = _PhotoshopLink("Photoshop", lambda: bridges.photoshop(start=start))
    illustrator = ProgramLink("Illustrator", lambda: bridges.illustrator(start=start))
    indesign = _InDesignLink("InDesign", lambda: bridges.indesign(start=start))
    return {"psd": photoshop, "psb": photoshop, "ai": illustrator, "indd": indesign, "idml": indesign}
