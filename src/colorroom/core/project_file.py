"""Reading a file for Your project and finding its main colors: the heavy work, on any thread.

Made by Fable 5.2 (2026-11-26, launch plan L2A "no frozen window"). No Qt here: the window
(`ui/project_tab.py`) runs these functions in a background task and shows what they return,
so opening a file, changing page or drawing a box never freezes it.

* `read_file` opens a design file or picture and draws the page worked on (`Opened`).
* `prepare` makes the picture the tab works on and finds its photos and main colors
  (`Prepared`); `analyse` finds the main colors again when the boxes or the program that
  writes the export change (`Analysis`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

import numpy as np

from . import designer, documents
from . import palette_fit as fit
from . import project as rules
from .index import ImageError
from .loader import load_image

UPLOAD_LIMIT = 1100  # longest side of the picture worked on, in pixels (exports use the full size)

Progress = Optional[Callable[[float, str], None]]
Cancelled = Optional[Callable[[], bool]]


# --------------------------------------------------------------------------------------
# The main colors
# --------------------------------------------------------------------------------------


@dataclass
class Analysis:
    """The main colors of a picture, and the areas that keep their colors."""

    layers: designer.Layers  # the picture, split into its main colors
    suggested: list  # a job for each main color (`palette_fit.suggest_jobs`)
    photo_area: Optional[np.ndarray]  # where the photos (or, for Photoshop, the pictures) are; None: none
    manual_mask: Optional[np.ndarray]  # the boxes drawn by hand, as a mask
    left_out: list  # every box left alone: the ones drawn by hand, then the ones found
    whole: bool  # the photo areas found covered the whole picture and were dropped
    everything_left_out: bool
    manual: list = field(default_factory=list)  # the boxes drawn by hand this was made for


def analyse(
    source: np.ndarray,
    found: Sequence,
    manual: Sequence,
    known: Optional[Sequence],
    doc_photos: Optional[np.ndarray] = None,
    doc_pictures: Optional[np.ndarray] = None,
    layers_stay: bool = False,
) -> Analysis:
    """Find the main colors of `source` (RGBA). Photos never take the color moves, and neither
    do the boxes drawn by hand (`manual`, as fractions of the picture).

    `found` are the photo areas guessed from the pixels, `known` where the file says its
    pictures are, `doc_photos` where the file's photo layers show pixel by pixel. When
    Photoshop writes the export (`layers_stay`), every pixel layer and smart object stays as it
    is (`doc_pictures`), so exactly those areas are left out, with no whole-picture guess.
    """
    shape = source.shape[:2]
    manual = [tuple(box) for box in manual]
    boxes, whole = rules.leave_out(shape, found, manual, False, known)
    automatic = [box for box in boxes if box not in manual]
    manual_mask = designer.boxes_mask(shape, manual) if manual else None
    photo: Optional[np.ndarray]
    if layers_stay:
        photo, whole, automatic = (doc_pictures.copy() if doc_pictures is not None else None), False, []
    elif doc_photos is not None:
        photo = doc_photos.copy()
        if float(photo.mean()) >= rules.WHOLE_PICTURE:
            photo, whole, automatic = None, True, []
    else:
        photo = designer.boxes_mask(shape, automatic) if automatic else None
    if photo is not None and manual_mask is not None:
        photo &= ~manual_mask
    photo_area = photo if photo is not None and photo.any() else None
    mask = manual_mask
    if photo_area is not None:
        mask = photo_area if mask is None else (mask | photo_area)
    layers = designer.find_layers(source, count=fit.MAIN_COLORS, exclude=mask)
    suggested = fit.suggest_jobs(layers, designer.assign_roles(["#FFFFFF", "#000000"]))
    return Analysis(layers, suggested, photo_area, manual_mask, manual + automatic, whole, mask is not None and bool(mask.all()), manual)


# --------------------------------------------------------------------------------------
# The picture worked on
# --------------------------------------------------------------------------------------


@dataclass
class Prepared:
    """A picture ready for the tab: shrunk, its photos found, its main colors found."""

    source: np.ndarray  # RGBA, longest side at most `UPLOAD_LIMIT`
    doc_photos: Optional[np.ndarray]  # the file's photo layers, at the size of `source`
    doc_pictures: Optional[np.ndarray]  # every pixel layer and smart object, at the size of `source`
    found: list  # photo areas found (from the file, or guessed from the pixels)
    analysis: Analysis
    layers_stay: bool = False  # what `analysis` was made for (see `analyse`)


def prepare(
    rgba: np.ndarray,
    known: Optional[Sequence],
    photos: Optional[np.ndarray] = None,
    pictures: Optional[np.ndarray] = None,
    *,
    judged: bool = False,
    layers_stay: bool = False,
    shrink: Optional[Callable[[np.ndarray], np.ndarray]] = None,
) -> Prepared:
    """Everything `ProjectPage` needs to show a new picture, with no box drawn yet.

    `shrink` makes the picture small enough to work on (the window passes its own smooth
    scaling); `judged` says the document already judged its picture layers one by one.
    """
    source = shrink(rgba) if shrink is not None else np.ascontiguousarray(rgba)
    doc_photos = fit.scaled_mask(photos, source.shape[:2]) if photos is not None else None
    doc_pictures = fit.scaled_mask(pictures, source.shape[:2]) if pictures is not None else None
    found = designer.photo_boxes(source, known, judged=judged)
    analysis = analyse(source, found, [], known, doc_photos, doc_pictures, layers_stay)
    return Prepared(source, doc_photos, doc_pictures, found, analysis, layers_stay)


# --------------------------------------------------------------------------------------
# Reading a file
# --------------------------------------------------------------------------------------


@dataclass
class Opened:
    """A file (or one of its pages) read in the background, ready to be shown."""

    path: str
    document: Optional[documents.Document]
    rgba: np.ndarray
    name: str
    known: Optional[list]
    facts: rules.FileFacts
    note: str = ""
    photos: Optional[np.ndarray] = None  # where the file's photos show, pixel by pixel (Photoshop)
    pictures: Optional[np.ndarray] = None  # where any pixel layer or smart object shows (Photoshop)
    page: int = 0
    prepared: Optional[Prepared] = None  # made in the background too, when the caller asked


def idml_readable(links: Mapping[str, Any], link_ok: Mapping[str, bool]) -> bool:
    """True when InDesign is there to draw .idml and .indd files."""
    link = links.get("idml")
    return link is not None and callable(getattr(link, "preview", None)) and bool(link_ok.get("idml", False))


def read_page(document: documents.Document, path: str, page: int, progress: Progress = None, facts_name: str = "") -> Opened:
    """Draw one page or artboard of an open document and find where its pictures are."""
    name = Path(path).name if path else document.name
    rgba = document.render(page, UPLOAD_LIMIT)
    known = document.image_boxes(page) if document.kind != "Image" else None
    facts = rules.read_facts(path, document, page, rgba, facts_name or document.name)
    if progress is not None:
        progress(0.7, f"Finding the photos in {name}…")
    photos = document.photo_mask(page, rgba.shape[:2])
    pictures = document.picture_mask(page, rgba.shape[:2])
    label = document.name if document.page_count == 1 else f"{document.name}, {document.page_names[page]}"
    return Opened(path, document, rgba, label, known, facts, document.note, photos, pictures, page)


def read_file(
    path: str,
    links: Optional[Mapping[str, Any]] = None,
    link_ok: Optional[Mapping[str, bool]] = None,
    progress: Progress = None,
    cancelled: Cancelled = None,
) -> Opened:
    """Read a design file or picture. Raises ImageError with a message for the person.

    `links` are the design programs (`ProjectPage.set_app_links`) and `link_ok` which of them
    can be used: InDesign draws the .indd and .idml files Colorroom cannot draw itself.
    """
    links, link_ok = links or {}, link_ok or {}
    suffix = Path(path).suffix.lower()
    name = Path(path).name
    if suffix in (".indd", ".idml"):
        key = suffix[1:]
        link = links.get(key)
        preview = getattr(link, "preview", None)
        if link is not None and callable(preview) and link_ok.get(key, False):
            rgba = np.ascontiguousarray(preview(path, progress, cancelled), dtype=np.uint8)
            return Opened(path, None, rgba, name, None, rules.FileFacts(name, int(rgba.shape[1]), int(rgba.shape[0])))
        raise ImageError(rules.indd_message(idml_readable(links, link_ok)) if key == "indd" else rules.IDML_NOT_YET)
    if documents.is_document(path):
        document = documents.open_document(path)
        try:
            return read_page(document, path, 0, progress, name)
        except Exception:
            document.close()
            raise
    loaded = load_image(path)
    return Opened(path, None, loaded.rgba, loaded.name, None, rules.read_facts(path, None, 0, loaded.rgba, loaded.name))
