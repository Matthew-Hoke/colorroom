"""What an export leaves as it is, said before the export (the old review's W5).

Made by Opus 5.5 (2026-11-28, launch plan L2A "what won't change"). No Qt here. Read from the
Photoshop file itself with psd-tools, so nothing has to ask Photoshop first:

* `photoshop(psd)`: Photoshop writes the export (`app_links`, route A). It changes shapes,
  fills, strokes, layer effects, gradients and text colors in the whole document, and leaves
  pictures (pixel layers, smart objects, patterns) and adjustment layers exactly as they are
  (`app_links.LEFT_AS_THEY_ARE`). Layers locked in Photoshop, and layers inside a locked group,
  are skipped (`photoshop_apply.jsx`, "locked" and "group-locked"). Hidden layers change too.
* `colorroom(psd, page)`: Colorroom writes the Photoshop file itself (no Photoshop on this
  computer). Exactly the layers `file_export.export_psd` reports as kept (`kept_layers`).

Text whose font is not installed is skipped by Photoshop as well; only Photoshop knows which
fonts it has, so that one is a note here and is named in the export report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from . import file_export

#: Photoshop's lock flags (psd-tools `ProtectedFlags`): "lock all" and "lock image pixels" keep
#: Colorroom out, as in `photoshop_lib.jsx` (`color_locked`); a locked group is "lock all".
_LOCK_ALL = 0x80000000
_LOCK_PIXELS = 0x2
_PICTURES = ("pixel", "smartobject", "patternfill")

LOCKED = "Locked in Photoshop"
GROUP_LOCKED = "Inside a locked group"
ADJUSTMENTS = "Adjustment layers"
PICTURES = "Pictures"
_HINTS = {
    LOCKED: "Unlock them in Photoshop to change them.",
    GROUP_LOCKED: "Unlock the group in Photoshop to change them.",
    ADJUSTMENTS: "They color the pictures below them, so the pictures look as before.",
    PICTURES: "Pixel layers, smart objects and patterns: change pictures in Photoshop.",
}
#: The short words in the summary line, (one, several).
_COUNTS = {
    LOCKED: ("locked layer", "locked layers"),
    GROUP_LOCKED: ("layer in a locked group", "layers in locked groups"),
    ADJUSTMENTS: ("adjustment layer", "adjustment layers"),
    PICTURES: ("picture", "pictures"),
}

#: When Colorroom writes the file itself: a heading, a hint and the summary words per reason.
_COLORROOM = {
    file_export._WHY["type"]: ("Text layers", "Their color can only be changed inside Photoshop.", ("text layer", "text layers")),
    file_export._WHY["shape"]: ("Shape layers", "Their color can only be changed inside Photoshop.", ("shape", "shapes")),
    file_export._WHY["solidcolorfill"]: ("Color fill layers", "Their color can only be changed inside Photoshop.", ("color fill", "color fills")),
    file_export._WHY["gradientfill"]: ("Gradient fill layers", "Their colors can only be changed inside Photoshop.", ("gradient fill", "gradient fills")),
    file_export._WHY["patternfill"]: ("Pattern fill layers", "", ("pattern fill", "pattern fills")),
    file_export._WHY["smartobject"]: ("Smart objects", "Their contents are a file of their own.", ("smart object", "smart objects")),
    file_export.ADJUSTMENT_WHY: ("Adjustment layers", "", ("adjustment layer", "adjustment layers")),
    file_export.EFFECTS_WHY: ("Layer effects", "Effects keep their own colors.", ("layer with effects", "layers with effects")),
    file_export.HIDDEN_WHY: ("Hidden layers", "", ("hidden layer", "hidden layers")),
}


@dataclass
class Group:
    """Layers that stay for one reason, as the Layers panel lists them (top first)."""

    heading: str
    layers: list[str]
    hint: str = ""
    words: tuple = ("layer", "layers")  # how the summary line counts them: (one, several)


@dataclass
class Stays:
    """Everything an export leaves as it is, in plain words."""

    groups: list[Group] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return sum(len(group.layers) for group in self.groups)

    @property
    def empty(self) -> bool:
        return not self.groups and not self.notes

    def line(self) -> str:
        """One line for the Project tab: "Stays as it is: 1 locked layer, 2 pictures."."""
        if not self.groups:
            return ""
        parts = [f"{len(group.layers)} {group.words[0] if len(group.layers) == 1 else group.words[1]}" for group in self.groups]
        return "Stays as it is: " + ", ".join(parts) + "."

    def details(self) -> str:
        """Every layer by name, grouped, then the notes."""
        blocks = []
        for group in self.groups:
            text = f"{group.heading}: " + ", ".join(f"“{name}”" for name in group.layers) + "."
            if group.hint:
                text += " " + group.hint
            blocks.append(text)
        blocks.extend(self.notes)
        return "\n\n".join(blocks)


def _path(layer, root) -> str:
    """"Group / Layer", as the export report names layers."""
    names = [layer.name]
    up = layer.parent
    while up is not None and up is not root:
        names.append(up.name)
        up = up.parent
    return " / ".join(reversed(names))


def _locks(layer) -> int:
    try:
        return int(layer.locks or 0)
    except (TypeError, ValueError, AttributeError):
        return 0


def _in_locked_group(layer, root) -> bool:
    up = layer.parent
    while up is not None and up is not root:
        if _locks(up) & _LOCK_ALL:
            return True
        up = up.parent
    return False


#: psd-tools' kinds of adjustment layer (its `adjustments` module; a test keeps this complete).
ADJUSTMENT_KINDS = frozenset((
    "blackandwhite", "brightnesscontrast", "channelmixer", "colorbalance", "colorlookup", "curves", "exposure", "gradientmap",
    "huesaturation", "invert", "levels", "photofilter", "posterize", "selectivecolor", "threshold", "vibrance",
))  # fmt: skip


def _is_adjustment(layer) -> bool:
    return layer.kind in ADJUSTMENT_KINDS


def _grouped(found: dict, order: list, headings: dict) -> list[Group]:
    groups = []
    for key in order:
        if found.get(key):
            heading, hint, words = headings[key]
            groups.append(Group(heading, found[key], hint, words))
    return groups


def photoshop(psd) -> Stays:
    """What a Photoshop export leaves as it is, for the whole document `psd` (psd-tools)."""
    found: dict = {LOCKED: [], GROUP_LOCKED: [], ADJUSTMENTS: [], PICTURES: []}
    texts = False
    for layer in reversed(list(psd.descendants())):  # top first, as in the Layers panel
        if layer.is_group():
            continue
        name = _path(layer, psd)
        in_group = _in_locked_group(layer, psd)
        locked = bool(_locks(layer) & (_LOCK_ALL | _LOCK_PIXELS))
        visible = layer.is_visible()
        if _is_adjustment(layer):
            if visible:
                found[ADJUSTMENTS].append(name)
        elif layer.kind in _PICTURES:
            if layer.has_effects() and (in_group or locked):
                found[GROUP_LOCKED if in_group else LOCKED].append(name)  # its effects are skipped too
            elif visible:
                if layer.kind == "patternfill":
                    name += " (a pattern)"
                elif layer.has_effects():
                    name += " (its effects change)"
                found[PICTURES].append(name)
        elif in_group:
            found[GROUP_LOCKED].append(name)
        elif locked:
            found[LOCKED].append(name)
        elif layer.kind == "type" and visible:
            texts = True
    headings = {key: (key, _HINTS[key], _COUNTS[key]) for key in found}
    notes = []
    mode = getattr(getattr(psd, "color_mode", None), "name", "") or ""
    if mode and mode != "RGB":
        notes.append(
            f"This document is in {mode.title()} mode. Colorroom can change colors in RGB documents only for now, "
            "so Photoshop will change nothing and the export will say so."
        )
    elif getattr(psd, "depth", 8) == 32:
        notes.append("This document uses 32 bits per channel. Colorroom can change 8 and 16 bit documents only for now.")
    if texts:
        notes.append(
            "Text whose font is not installed on this computer keeps its color too, so Photoshop never replaces the font. "
            "The report after the export names it."
        )
    return Stays(_grouped(found, [LOCKED, GROUP_LOCKED, ADJUSTMENTS, PICTURES], headings), notes)


def colorroom(psd, page: int = 0) -> Stays:
    """What Colorroom leaves as it is when it writes the Photoshop file itself (no Photoshop):
    the layers `file_export.export_psd` will report as kept, for the artboard `page`."""
    boards = [layer for layer in psd if layer.kind == "artboard" and layer.is_visible()]
    scope = boards[page] if boards and 0 <= page < len(boards) else psd
    found: dict = {}
    for layer, _, why in reversed(file_export.kept_layers(scope)):
        found.setdefault(why, []).append(_path(layer, scope))
    order = [why for why in _COLORROOM if why in found]
    notes = []
    if any(why != file_export.HIDDEN_WHY for why in found):
        notes.append(
            "Colorroom recolors the pixel layers themselves. When these layers color the picture, it adds the new colors as "
            f"one layer on top (“{file_export.LAYER_NAME}”) instead, and every layer stays as it is. "
            "With Photoshop on this computer, Photoshop changes them for you."
        )
    return Stays(_grouped(found, order, _COLORROOM), notes)


def for_document(document: Any, page: int, program_writes: bool) -> Optional[Stays]:
    """`photoshop` or `colorroom` for an open Photoshop document (`documents.PsdDocument`),
    or None for any other file. Never raises: a file psd-tools cannot walk gives None."""
    psd = getattr(document, "_psd", None)
    if psd is None:
        return None
    try:
        return photoshop(psd) if program_writes else colorroom(psd, page)
    except Exception:  # noqa: BLE001 - a helper line: an odd file shows no list, never an error
        return None
