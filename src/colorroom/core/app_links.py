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
hue steps. Since 3.3 (the user, 2026-11-25: "leave the pictures to Photoshop") it changes
only shapes, fill layers, strokes, layer effects, gradients and text colors: pixel layers,
smart objects and adjustment layers are left exactly as they are.
"""

from __future__ import annotations

import dataclasses
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from . import palette_fit, tonemap
from .colorspace import hex_to_key, key_to_rgb, normalize_hex
from .file_export import Recipe, recolor_pixels

Progress = Optional[Callable[[float, str], None]]
Cancelled = Optional[Callable[[], bool]]

PROGRAMS = {"psd": "Photoshop", "psb": "Photoshop", "ai": "Illustrator", "indd": "InDesign", "idml": "InDesign"}
PREVIEW_PPI = 150.0  # InDesign page pictures: plenty for the preview, quick to make
EXACT_PREVIEW_LIMIT = 1100  # longest side of the picture Photoshop draws of the result (the preview's own size)
#: Layer kinds a Photoshop export leaves exactly as they are: pictures, and the adjustment layers
#: that change pictures (Gradient Map, Hue/Saturation, Photo Filter...). Their colors are Photoshop's
#: business; shapes, fill layers, effects and text are Colorroom's.
LEFT_AS_THEY_ARE = ("image", "smart-object", "adjustment")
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
    notes: list = dataclasses.field(default_factory=list)  # plain words for the export report

    @property
    def count(self) -> int:
        """How many single colors change."""
        return sum(len(keys) for keys in self.parts.values())

    @property
    def empty(self) -> bool:
        return not self.parts


def _parts_of(layer) -> list:
    """The parts of a layer a Photoshop export may change (see `LEFT_AS_THEY_ARE`). Layer effects
    (Color Overlay, Stroke, Gradient Overlay...) are styles, so they change on a pixel layer too;
    the pixels themselves never do."""
    if layer.kind not in LEFT_AS_THEY_ARE:
        return list(layer.parts)
    if layer.kind == "adjustment":
        return []
    return [part for part in layer.parts if part.key.startswith("fx/")]


def tone_plan(manifest, recipe: Recipe, palette=None) -> TonePlan:
    """Every exact color of a Photoshop file that changes, decided tone first (launch plan R6).

    * Flat colors (fills, strokes, text, effects) go through `tonemap.Table.solid`: a table
      color takes its new HEX exactly; a color further away stays if the table color it is
      nearest to stays, else it becomes the palette color closest to it in lightness. Text
      changes color only: its fonts, sizes and words stay (the read-back checks them).
    * Gradient stops go through `tonemap.Table.gradient`, one gradient at a time, so a
      gradient fill, overlay or stroke changes as a whole and keeps its dark-to-light order.
    * Pixel layers, smart objects and adjustment layers stay exactly as they are
      (`LEFT_AS_THEY_ARE`); the preview leaves the pictures alone the same way.
    * A greyscale recipe (R10) turns every color it changes into the gray of its lightness.
    """
    if getattr(recipe, "greyscale", False):
        return _grey_plan(manifest)
    table = tonemap.Table(recipe.colors, recipe.targets)
    parts: dict = {}
    mapping: dict = {}
    for layer in manifest.layers:
        changed = {}
        gradients: dict = {}
        for part in _parts_of(layer):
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
    ramp = table.ramp if table.changes else None
    return TonePlan(parts, mapping, _notes(manifest, ramp, parts, palette))


def _grey_plan(manifest) -> TonePlan:
    """A greyscale copy: each exact color Colorroom changes becomes the gray of its own lightness
    (gradients stop by stop, so they keep their order). Pictures stay as they are."""
    parts: dict = {}
    mapping: dict = {}
    for layer in manifest.layers:
        changed = {}
        for part in _parts_of(layer):
            if not part.hex:
                continue
            old = normalize_hex(part.hex)
            new = palette_fit.grey_of(old)
            if new != old:
                changed[part.key] = new
                mapping[old] = new
        if changed:
            parts[layer.id] = changed
    notes = ["A greyscale copy: every shape, gradient and text color became the gray of its own lightness, ready for trying palettes on."]
    notes.extend(_left_alone_notes(manifest))
    return TonePlan(parts, mapping, notes)


def _left_alone_notes(manifest) -> list:
    """What a Photoshop export leaves to Photoshop, in plain words."""
    pictures = [layer for layer in manifest.layers if layer.kind in ("image", "smart-object") and layer.visible]
    adjustments = [layer for layer in manifest.layers if layer.kind == "adjustment" and layer.visible and any(part.hex for part in layer.parts)]
    notes = []
    if pictures:
        one = len(pictures) == 1
        notes.append(
            f"{len(pictures)} picture {'layer' if one else 'layers'} (pixel layers and smart objects) "
            f"{'is' if one else 'are'} left exactly as {'it is' if one else 'they are'}: change pictures in Photoshop."
        )
    if adjustments:
        names = ", ".join(f"“{layer.name}”" for layer in adjustments[:4]) + (" and more" if len(adjustments) > 4 else "")
        notes.append(
            f"Adjustment layers that color the pictures below them ({names}) are left as they are, so the pictures look as before. "
            "To tint them with your palette, change those layers in Photoshop."
        )
    return notes


def _notes(manifest, ramp, parts, palette=None) -> list:
    """What the person should know about a tone-first export, in plain words. `palette` (the
    palette's own colors, when known) keeps in-between shades out of the note on left-out colors."""
    notes: list[str] = _left_alone_notes(manifest)
    if ramp is None:
        return notes
    gradients = any(_STOP_KEY.match(key) for keys in parts.values() for key in keys)
    left_out = [color for color in ramp.left_out if not palette or color in {normalize_hex(c) for c in palette}]
    if left_out and gradients:
        names = ", ".join(left_out)
        notes.append(
            f"{names} {'is' if len(left_out) == 1 else 'are'} almost as light as another palette color, so "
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
        self._lock = threading.Lock()  # one conversation with the program at a time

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
        with self._lock:
            tell(0.05, f"Asking {self.program} for the exact colors in {name}…")
            self.work_dir.mkdir(parents=True, exist_ok=True)
            manifest = self.bridge().read(request.source_path, work_dir=self.work_dir, preview=False)
            if cancelled is not None and cancelled():
                raise AnalysisCancelled()
            report = self._write(request, manifest, name, tell)
        tell(1.0, "Done")
        return report

    # -- preview = export (launch plan P1): the program draws the picture of the result

    #: Which pages the program can draw: "" (none: this program has no exact preview), "one"
    #: (files of a single page) or "all" (any page or artboard).
    exact_pages = ""
    _read_key: tuple = ()
    _read_manifest = None

    def _exact_colors(self, source_path):
        """The file's exact colors, read once and kept until the file changes."""
        source = Path(source_path).resolve()
        facts = source.stat()
        key = (str(source), facts.st_size, facts.st_mtime_ns)
        if self._read_key != key or self._read_manifest is None:
            self.work_dir.mkdir(parents=True, exist_ok=True)
            self._read_manifest = self.bridge().read(source, work_dir=self.work_dir, preview=False)
            self._read_key = key
        return self._read_manifest

    def _draw(self, request, manifest) -> Optional[Path]:
        """Let the program draw the export of `request` on a temporary copy: the picture's
        path, or None when the export would change nothing. Only for links with `exact_pages`."""
        raise NotImplementedError

    def exact_preview(self, request, progress: Progress = None, cancelled: Cancelled = None) -> Optional[np.ndarray]:
        """What an export of `request` would look like, as an RGBA picture drawn by the program,
        or None when the export would change nothing (the picture is then the original).

        The program makes the export's own changes on a temporary copy, saves a picture of it
        and closes the copy without saving: nothing is written beside the original.
        `forget_previews` deletes the temporary copy.
        """
        from PIL import Image

        from .index import AnalysisCancelled

        with self._lock:
            if cancelled is not None and cancelled():
                raise AnalysisCancelled()
            manifest = self._exact_colors(request.source_path)
            if cancelled is not None and cancelled():
                raise AnalysisCancelled()
            picture = self._draw(request, manifest)
            if picture is None:
                return None
            try:
                with Image.open(picture) as image:
                    return np.asarray(image.convert("RGBA")).copy()
            finally:
                picture.unlink(missing_ok=True)

    def forget_previews(self) -> None:
        """Delete the temporary copy `exact_preview` let the program work on."""
        self._read_key, self._read_manifest = (), None
        forget = getattr(self._bridge, "forget_previews", None)
        if callable(forget) and self._lock.acquire(timeout=1.0):
            try:
                forget()
            finally:
                self._lock.release()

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
        return self.bridge().apply(request.source_path, mapping, option=getattr(request, "option", "A") or "A")


def gradient_decider(recipe: Recipe) -> Callable:
    """`decide(stops) -> stops` for a whole gradient, tone first (launch plan R6): the palette's
    colors by lightness (`tonemap.Table.gradient`), or grays for a greyscale copy."""
    if getattr(recipe, "greyscale", False):
        return lambda stops: [palette_fit.grey_of(normalize_hex(stop)) for stop in stops]
    return tonemap.Table(recipe.colors, recipe.targets).gradient


def manifest_gradients(manifest) -> list:
    """The stop colors of every gradient use in a manifest, in order: [[HEX, ...], ...]."""
    found: dict = {}
    for layer in manifest.layers:
        for part in layer.parts:
            if part.where == "gradient" and part.hex and "/gradient/" in part.key:
                found.setdefault((layer.id, part.key.rsplit("/gradient/", 1)[0]), []).append(normalize_hex(part.hex))
    return list(found.values())


class _IllustratorLink(ProgramLink):
    """Illustrator's gradients go tone first, each as a whole (launch plan R6): see
    `bridges.illustrator_win.gradient_plan`. Flat colors move as the preview moves them."""

    def _write(self, request, manifest, name: str, tell):
        mapping = exact_mapping([color.hex for color in manifest.colors()], request.recipe)
        decide = gradient_decider(request.recipe)
        moving = sum(1 for stops in manifest_gradients(manifest) if list(decide(stops)) != stops)
        if not mapping and not moving:
            raise self._nothing(name)
        words = [f"{len(mapping)} {'color' if len(mapping) == 1 else 'colors'}"] if mapping else []
        if moving:
            words.append(f"{moving} {'gradient' if moving == 1 else 'gradients'}")
        tell(0.35, f"{self.program} is changing {' and '.join(words)} in a copy of {name}…")
        return self.bridge().apply(request.source_path, mapping, option=getattr(request, "option", "A") or "A", gradient_stops=decide)

    exact_pages = "all"  # each artboard is a page of the file

    def _draw(self, request, manifest) -> Optional[Path]:
        """Illustrator makes the export's own changes on a temporary copy and exports the
        artboard on show."""
        mapping = exact_mapping([color.hex for color in manifest.colors()], request.recipe)
        decide = gradient_decider(request.recipe)
        if not mapping and not any(list(decide(stops)) != stops for stops in manifest_gradients(manifest)):
            return None
        return self.bridge().preview(
            request.source_path, mapping, gradient_stops=decide, work_dir=self.work_dir, limit=EXACT_PREVIEW_LIMIT, page=int(getattr(request, "page", 0) or 0)
        )


class _PhotoshopLink(ProgramLink):
    """Photoshop goes tone first: see `tone_plan`."""

    exact_pages = "all"  # each artboard is a page of the file: Photoshop cuts it out of its picture
    _areas_key: tuple = ()
    _areas: Optional[list] = None

    def _artboard_area(self, source_path, page: int) -> Optional[tuple]:
        """Where artboard `page` sits in the document (left, top, right, bottom, in pixels), or
        None when the file has no artboards. Read from the file once and kept until it changes.

        The pages are counted exactly as `documents.PsdDocument` counts them, so the picture is
        of the artboard the person is looking at."""
        from .bridges import BridgeError
        from .documents import DocumentError, PsdDocument

        source = Path(source_path).resolve()
        facts = source.stat()
        key = (str(source), facts.st_size, facts.st_mtime_ns)
        if self._areas_key != key or self._areas is None:
            try:
                document = PsdDocument(str(source))
                self._areas = [document.artboard_area(n) for n in range(document.page_count)]
            except DocumentError:
                self._areas = []  # Colorroom cannot read it itself: only the whole document can be drawn
            self._areas_key = key
        if not self._areas:
            if page:
                raise BridgeError("Colorroom could not find that artboard in the file, so Photoshop was not asked to draw it.", code="area")
            return None
        if not 0 <= page < len(self._areas):
            raise BridgeError("Colorroom could not find that artboard in the file, so Photoshop was not asked to draw it.", code="area")
        return self._areas[page]

    def _write(self, request, manifest, name: str, tell):
        plan = tone_plan(manifest, request.recipe, getattr(request, "palette", None))
        if plan.empty:
            raise self._nothing(name)
        tell(0.35, f"{self.program} is changing {plan.count} {'color' if plan.count == 1 else 'colors'} in a copy of {name}…")
        option = getattr(request, "option", "A") or "A"
        report = self.bridge().apply(request.source_path, plan.mapping, option=option, parts=plan.parts)
        report.notes.extend(plan.notes)
        return report

    # -- preview = export (launch plan P1): the picture of the result, drawn by Photoshop

    def _draw(self, request, manifest) -> Optional[Path]:
        """Photoshop makes the export's own changes (`tone_plan`) on a temporary copy and saves
        a picture of the whole document, or of the artboard on show."""
        plan = tone_plan(manifest, request.recipe, getattr(request, "palette", None))
        if plan.empty:
            return None
        area = self._artboard_area(request.source_path, int(getattr(request, "page", 0) or 0))
        return self.bridge().preview(request.source_path, plan.mapping, parts=plan.parts, work_dir=self.work_dir, limit=EXACT_PREVIEW_LIMIT, area=area)

    def forget_previews(self) -> None:
        self._areas_key, self._areas = (), None
        super().forget_previews()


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
    illustrator = _IllustratorLink("Illustrator", lambda: bridges.illustrator(start=start))
    indesign = _InDesignLink("InDesign", lambda: bridges.indesign(start=start))
    return {"psd": photoshop, "psb": photoshop, "ai": illustrator, "indd": indesign, "idml": indesign}
