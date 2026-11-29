"""Documents with pages: PDFs, Illustrator files and images with several frames.

A `Document` gives each page as a picture (for everything Colorroom already does with
images) and, for PDF-based files, the exact fill and stroke colors written in the file.
No window code in here.

Formats:
    PDF            rendered with pypdfium2 (PDFium; Apache-2.0 / BSD-3-Clause)
    Illustrator    .ai files saved with "Create PDF Compatible File" (Illustrator's default)
                   contain a PDF, and that part is what gets opened. Illustrator's private
                   data is never parsed.
    Photoshop      .psd and .psb files are read with psd-tools (MIT). Artboards become pages.
                   Reading only: recolored copies are written by `file_export`, which
                   checks each one and never touches the original.
    Images         GIF frames and multi-page TIFFs become pages.
"""

from __future__ import annotations

import ctypes
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import numpy as np

from .colorspace import hex_to_key, key_to_oklab, oklab_distance
from .index import MAX_PIXELS, ImageError
from .loader import load_image

#: File extensions opened as documents (besides images with several frames).
DOCUMENT_EXTENSIONS = (".pdf", ".ai", ".psd", ".psb")
PAGE_LONGEST = 2000  # longest side, in pixels, of a page rendered for analysis
THUMBNAIL_LONGEST = 240
MAX_PAGES = 500

_PDFIUM_LOCK = threading.Lock()  # PDFium is not thread-safe: one call at a time

NO_PDF_SUPPORT = (
    "Opening PDF and Illustrator files needs the pypdfium2 package. "
    'Install it with:  .venv\\Scripts\\python -m pip install -e ".[pdf]"'
)
NO_PSD_SUPPORT = (
    "Opening Photoshop files needs the psd-tools package. "
    'Install it with:  .venv\\Scripts\\python -m pip install -e ".[psd]"'
)
AI_WITHOUT_PDF = (
    "This Illustrator file was saved without PDF compatibility. In Illustrator choose "
    "File > Save As and tick Create PDF Compatible File, or export a PDF."
)


class DocumentError(ImageError):
    """A document could not be opened. The message is written for the person using the app."""


def is_document(path) -> bool:
    return Path(str(path)).suffix.lower() in DOCUMENT_EXTENSIONS


def _to_rgba(rgb: np.ndarray) -> np.ndarray:
    height, width = rgb.shape[:2]
    rgba = np.empty((height, width, 4), dtype=np.uint8)
    rgba[..., :3] = rgb[..., :3]
    rgba[..., 3] = rgb[..., 3] if rgb.shape[2] == 4 else 255
    return rgba


class Document:
    """Base class: a named file with one or more pages."""

    kind = "Image"

    def __init__(self, path: str, page_names: Sequence[str]) -> None:
        self.path = str(path)
        self.name = Path(self.path).name
        self.page_names = list(page_names)

    @property
    def page_count(self) -> int:
        return len(self.page_names)

    def render(self, page: int, longest: int = PAGE_LONGEST) -> np.ndarray:
        """The page as an RGBA picture, its longest side at most `longest` pixels."""
        raise NotImplementedError

    def thumbnail(self, page: int) -> np.ndarray:
        return self.render(page, THUMBNAIL_LONGEST)

    def vector_colors(self, page: int) -> list[str]:
        """Exact fill and stroke colors written in the file for this page (may be empty)."""
        return []

    def image_boxes(self, page: int) -> list[tuple[float, float, float, float]]:
        """Where the page's placed pictures are: (left, top, right, bottom) as fractions 0..1.

        These are the file's own image objects or raster layers, so they are exact, unlike
        a guess made from pixels. Empty when the format cannot tell.
        """
        return []

    def photo_mask(self, page: int, shape) -> Optional[np.ndarray]:
        """Where the page's photos show, pixel by pixel, at `shape` (height, width); None when
        the format can only say where they are as rectangles (`image_boxes`)."""
        return None

    def picture_mask(self, page: int, shape) -> Optional[np.ndarray]:
        """Where any picture layer (pixel layer or smart object, photo or not) is the top visible
        layer, at `shape`; None when the file does not say. A Photoshop export leaves exactly
        these areas as they are, so the preview does too."""
        return None

    def photo_layers(self, page: int) -> list[int]:
        """The file's own ids of its photo layers (Photoshop layer ids), when it has them."""
        return []

    #: A sentence for the status line when the page is not shown exactly as its program draws it.
    note = ""
    #: True when `image_boxes` already judged each picture on its own pixels (Photoshop layers),
    #: so `designer.photo_boxes` must not judge them again on the finished page.
    photos_judged = False

    def close(self) -> None:
        pass


# --------------------------------------------------------------------------------------
# PDF and Illustrator
# --------------------------------------------------------------------------------------


class PdfDocument(Document):
    kind = "PDF"

    def __init__(self, path: str, kind: str = "PDF") -> None:
        try:
            import pypdfium2 as pdfium
        except ImportError:
            raise DocumentError(NO_PDF_SUPPORT) from None
        self._pdfium = pdfium
        try:
            with _PDFIUM_LOCK:
                self._pdf = pdfium.PdfDocument(str(path))
                count = len(self._pdf)
        except pdfium.PdfiumError as error:
            if "password" in str(error).lower():
                raise DocumentError("This PDF is password-protected. Save a copy without the password, then open that.") from None
            raise DocumentError("This file could not be opened as a PDF. It may be damaged.") from None
        except (OSError, ValueError):
            raise DocumentError("This file could not be read.") from None
        if count == 0:
            raise DocumentError("This PDF has no pages.")
        if count > MAX_PAGES:
            raise DocumentError(f"This document has {count:,} pages. Colorroom opens up to {MAX_PAGES}.")
        self.kind = kind
        word = "Artboard" if kind == "Illustrator" else "Page"
        names = []
        for number in range(count):
            label = ""
            try:
                with _PDFIUM_LOCK:
                    label = (self._pdf.get_page_label(number) or "").strip()
            except Exception:
                label = ""
            plain = f"{word} {number + 1}"
            names.append(plain if not label or label == str(number + 1) else f"{plain} · {label}")
        super().__init__(path, names)

    def _scale_for(self, page, longest: int) -> float:
        width, height = page.get_size()
        width, height = max(1.0, width), max(1.0, height)
        scale = longest / max(width, height)
        # Never go over the app's pixel limit, however the page is shaped.
        return min(scale, (MAX_PIXELS * 0.98 / (width * height)) ** 0.5)

    def page_size(self, page: int) -> tuple[float, float]:
        """(width, height) of the page in points (1/72 inch)."""
        try:
            with _PDFIUM_LOCK:
                width, height = self._pdf[page].get_size()
        except (self._pdfium.PdfiumError, IndexError, ValueError):
            raise DocumentError("That page could not be measured.") from None
        return max(1.0, float(width)), max(1.0, float(height))

    def render(self, page: int, longest: int = PAGE_LONGEST) -> np.ndarray:
        try:
            with _PDFIUM_LOCK:
                sheet = self._pdf[page]
                bitmap = sheet.render(scale=self._scale_for(sheet, longest), rev_byteorder=True)
                pixels = bitmap.to_numpy().copy()
        except (self._pdfium.PdfiumError, IndexError, ValueError, MemoryError):
            raise DocumentError(f"{self.page_names[page] if 0 <= page < self.page_count else 'That page'} could not be drawn.") from None
        return _to_rgba(pixels)

    def vector_colors(self, page: int) -> list[str]:
        """Fill and stroke colors of the shapes and text on the page, most used first.

        PDFium reports them as RGB; CMYK and spot colors arrive already converted, so
        treat those as close matches rather than exact print values.
        """
        raw = self._pdfium.raw
        counts: dict[str, int] = {}

        def read(function, handle) -> Optional[str]:
            red, green, blue, alpha = (ctypes.c_uint() for _ in range(4))
            if function(handle, ctypes.byref(red), ctypes.byref(green), ctypes.byref(blue), ctypes.byref(alpha)) and alpha.value:
                return f"#{red.value:02X}{green.value:02X}{blue.value:02X}"
            return None

        try:
            with _PDFIUM_LOCK:
                sheet = self._pdf[page]
                for item in sheet.get_objects(max_depth=8):
                    if item.type == raw.FPDF_PAGEOBJ_PATH:
                        mode, stroked = ctypes.c_int(), ctypes.c_int()
                        raw.FPDFPath_GetDrawMode(item.raw, ctypes.byref(mode), ctypes.byref(stroked))
                        wanted = ([raw.FPDFPageObj_GetFillColor] if mode.value else []) + (
                            [raw.FPDFPageObj_GetStrokeColor] if stroked.value else []
                        )
                    elif item.type == raw.FPDF_PAGEOBJ_TEXT:
                        wanted = [raw.FPDFPageObj_GetFillColor]
                    else:
                        continue
                    for function in wanted:
                        color = read(function, item.raw)
                        if color:
                            counts[color] = counts.get(color, 0) + 1
        except Exception:
            return []  # the picture of the page still works; exact colors are a bonus
        return sorted(counts, key=lambda color: -counts[color])

    def image_boxes(self, page: int) -> list[tuple[float, float, float, float]]:
        raw = self._pdfium.raw
        boxes = []
        try:
            with _PDFIUM_LOCK:
                sheet = self._pdf[page]
                width, height = sheet.get_size()
                for item in sheet.get_objects(max_depth=8):
                    if item.type != raw.FPDF_PAGEOBJ_IMAGE:
                        continue
                    left, bottom, right, top = item.get_bounds()
                    box = (left / width, 1 - top / height, right / width, 1 - bottom / height)
                    box = tuple(min(1.0, max(0.0, value)) for value in box)
                    if box[2] - box[0] > 0.002 and box[3] - box[1] > 0.002:
                        boxes.append(box)
        except Exception:
            return []
        return boxes

    def close(self) -> None:
        try:
            with _PDFIUM_LOCK:
                self._pdf.close()
        except Exception:
            pass


def _open_illustrator(path: str) -> Document:
    try:
        with open(path, "rb") as handle:
            head = handle.read(1024)
    except OSError:
        raise DocumentError("That file could not be found or read.") from None
    if b"%PDF-" not in head:
        raise DocumentError(AI_WITHOUT_PDF)
    return PdfDocument(path, "Illustrator")


# --------------------------------------------------------------------------------------
# Photoshop
# --------------------------------------------------------------------------------------

#: Layer kinds that hold pictures (pixels), as opposed to shapes, text and fills.
_RASTER_KINDS = ("pixel", "smartobject")
#: Layer kinds that hide nothing below them in `PsdDocument.photo_mask`: adjustment layers
#: change colors without covering anything.
_NO_COVER = (
    "brightnesscontrast",
    "levels",
    "curves",
    "exposure",
    "vibrance",
    "huesaturation",
    "colorbalance",
    "blackandwhite",
    "photofilter",
    "channelmixer",
    "colorlookup",
    "invert",
    "posterize",
    "threshold",
    "selectivecolor",
    "gradientmap",
)
_JUDGE_LONGEST = 800  # a layer's own pixels are judged at most this size (it is about texture, not detail)
# Share of a layer's covered squares that must look photographic. 0.2 (0.25 until 2026-11-25):
# photos with a wide smooth sky measured 0.24 on a real layered design, while flat artwork,
# textures and patterns measured at most 0.1.
_PHOTO_SHARE = 0.2


#: A layer with at least this many distinct colors (16 levels per channel, each on 0.05% of its
#: pixels or more) whose 8 commonest colors cover at most `_PICTURE_TOP8` of it is a picture:
#: a photo or a painted illustration (measured 2026-11-25 on two real layered print designs: pictures
#: 199–347 colors with the top 8 at 0.16–0.57; flat artwork, patterns and textures 1–100 colors
#: with the top 8 at 0.46–1.0).
_PICTURE_COLORS = 150
_PICTURE_TOP8 = 0.6


def _painted_over(layer, photo: bool) -> bool:
    """True when a pixel layer's own colors are hidden under a layer effect a Photoshop export
    changes: a Color or Gradient Overlay, or (on a layer that is not a photo) a Stroke painted
    inside it, at half opacity or more in Normal mode. Its pixels are then artwork, not a
    picture: what shows is the effect's color. Measured 2026-11-26 on a real layered design: line
    art colored by a wide inside Stroke, a pattern under a 65% Gradient Overlay."""
    try:
        effects = layer.effects
        if not effects or not getattr(effects, "enabled", True):
            return False
        for effect in effects:
            name = type(effect).__name__
            if not getattr(effect, "enabled", False) or float(getattr(effect, "opacity", 100) or 0) < 50:
                continue
            if "NORMAL" not in str(getattr(effect, "blend_mode", "NORMAL")).upper():
                continue
            if name in ("ColorOverlay", "GradientOverlay"):
                return True
            if name == "Stroke" and not photo and "OUTSIDE" not in str(getattr(effect, "position", "")).upper():
                return "PATTERN" not in str(getattr(effect, "fill_type", "")).upper()
    except Exception:  # noqa: BLE001 - effects psd-tools cannot read change nothing here
        return False
    return False


def _masked(layer, alpha):
    """`alpha` (a PIL "L" picture the size of the layer's rectangle) with the layer's own mask:
    what the mask hides (a cut-out statue's sky, say) is not drawn, so it covers nothing."""
    from PIL import Image, ImageChops

    try:
        if not layer.has_mask() or layer.mask is None or layer.mask.disabled:
            return alpha
        mask = layer.mask
        picture = mask.topil()
        left, top = layer.bbox[0], layer.bbox[1]
        canvas = Image.new("L", alpha.size, int(mask.background_color))
        if picture is not None:
            canvas.paste(picture.convert("L"), (mask.bbox[0] - left, mask.bbox[1] - top))
        return ImageChops.multiply(alpha, canvas)
    except Exception:  # noqa: BLE001 - psd-tools fails in many ways on odd masks; then the mask is ignored
        return alpha


def _many_colors(rgba: np.ndarray) -> bool:
    opaque = rgba[..., 3] > 128
    pixels = rgba[opaque][:, :3]
    if len(pixels) < 400:
        return False
    coarse = (pixels >> 4).astype(np.int32)
    counts = np.bincount(coarse[:, 0] * 256 + coarse[:, 1] * 16 + coarse[:, 2], minlength=4096)
    used = int((counts >= max(2, len(pixels) * 0.0005)).sum())
    top = float(np.sort(counts)[-8:].sum()) / len(pixels)
    return used >= _PICTURE_COLORS and top <= _PICTURE_TOP8


def _looks_like_photo(layer) -> bool:
    """True when a raster layer's own pixels look like a photograph or a painted picture.

    Judged on the layer alone, and only where it has pixels, so a flat paper or background
    layer that spans the whole page is not mistaken for the photo lying on top of it. A layer
    counts when its squares look photographic (`designer.busy_grid`) or when it holds many
    colors with no few of them dominating (`_many_colors`), as painted illustrations do.
    """
    from .designer import busy_grid

    try:
        image = layer.topil()
    except Exception:
        return False
    if image is None:
        return False
    image = image.convert("RGBA")
    if max(image.size) > _JUDGE_LONGEST:
        image.thumbnail((_JUDGE_LONGEST, _JUDGE_LONGEST))
    rgba = np.asarray(image, dtype=np.uint8)
    block = 12
    grid = busy_grid(rgba, block)
    rows, columns = grid.shape
    if rgba.shape[0] < block or rgba.shape[1] < block:
        return False
    covered = rgba[: rows * block, : columns * block, 3].reshape(rows, block, columns, block).mean(axis=(1, 3)) > 128
    if not covered.any():
        return False
    return float(grid[covered].mean()) >= _PHOTO_SHARE or _many_colors(rgba)


class PsdDocument(Document):
    """A Photoshop file, for looking at and for palette work.

    The picture comes from psd-tools' own rendering of the layers. Some effects and
    adjustment layers are approximated; if rendering fails altogether, the preview that
    Photoshop saved inside the file is shown instead and `note` says so.
    """

    kind = "Photoshop"
    photos_judged = True

    def __init__(self, path: str) -> None:
        try:
            from psd_tools import PSDImage
        except ImportError:
            raise DocumentError(NO_PSD_SUPPORT) from None
        try:
            self._psd = PSDImage.open(str(path))
        except FileNotFoundError:
            raise DocumentError("That file could not be found.") from None
        except Exception:
            raise DocumentError("This file could not be opened as a Photoshop file. It may be damaged.") from None
        width, height = self._psd.size
        if width < 1 or height < 1:
            raise DocumentError("This Photoshop file has no picture in it.")
        self._artboards = [layer for layer in self._psd if layer.kind == "artboard" and layer.is_visible()][:MAX_PAGES]
        names = [f"Artboard {n + 1} · {board.name}" for n, board in enumerate(self._artboards)] or ["Whole image"]
        super().__init__(path, names)
        self.note = ""
        self._cache: dict[int, np.ndarray] = {}
        self._boxes: dict[int, list] = {}
        self._photo_ids: dict[int, list] = {}
        self._photo_layer_objects: dict[int, set] = {}  # id() of the photo layers, page by page
        self._masks: dict[tuple, tuple] = {}  # (page, height, width): (photos, pictures)

    def _area(self, page: int) -> tuple[int, int, int, int]:
        """(left, top, right, bottom) of the page in the file's own pixels."""
        if self._artboards:
            return tuple(self._artboards[page].bbox)
        return (0, 0, *self._psd.size)

    def artboard_area(self, page: int) -> Optional[tuple[int, int, int, int]]:
        """(left, top, right, bottom) of artboard `page` in the file's own pixels, as Photoshop
        counts them; None for a file without artboards (the page is the whole document)."""
        if not self._artboards:
            return None
        if not 0 <= page < len(self._artboards):
            raise DocumentError("That artboard could not be found in the file.")
        left, top, right, bottom = (int(value) for value in self._artboards[page].bbox)
        return (left, top, right, bottom)

    def _full(self, page: int) -> np.ndarray:
        if page in self._cache:
            return self._cache[page]
        source = self._artboards[page] if self._artboards else self._psd
        image = None
        try:
            image = source.composite()
        except Exception:
            image = None
        if image is None:
            self.note = "Shown from the preview Photoshop saved in the file, so some layers may look slightly different."
            try:
                image = self._psd.topil()
                if image is not None and self._artboards:
                    image = image.crop(self._area(page))
            except Exception:
                image = None
        if image is None:
            raise DocumentError(
                "This Photoshop file could not be drawn. In Photoshop, save it again with Maximize Compatibility on."
            )
        if image.width * image.height > MAX_PIXELS:
            scale = (MAX_PIXELS * 0.98 / (image.width * image.height)) ** 0.5
            image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))))
        rgba = np.array(image.convert("RGBA"), dtype=np.uint8)
        self._cache = {page: rgba}  # keep one page: these can be large
        return rgba

    def render(self, page: int, longest: int = PAGE_LONGEST) -> np.ndarray:
        if not 0 <= page < self.page_count:
            raise DocumentError("That page could not be drawn.")
        rgba = self._full(page)
        height, width = rgba.shape[:2]
        if max(width, height) <= longest:
            return rgba
        from PIL import Image

        scale = longest / max(width, height)
        small = Image.fromarray(rgba, "RGBA").resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.LANCZOS)
        return np.array(small, dtype=np.uint8)

    def image_boxes(self, page: int) -> list[tuple[float, float, float, float]]:
        """Raster layers and smart objects whose own pixels look like photographs.

        Flat raster layers (a paper or background color, a rasterized shape) are not
        pictures: they are recolored like any flat artwork.
        """
        if page in self._boxes:
            return list(self._boxes[page])
        left, top, right, bottom = self._area(page)
        width, height = max(1, right - left), max(1, bottom - top)
        source = self._artboards[page] if self._artboards else self._psd
        boxes, ids, objects = [], [], set()
        try:
            for layer in source.descendants():
                if layer.kind not in _RASTER_KINDS or not layer.is_visible() or not _looks_like_photo(layer):
                    continue
                l, t, r, b = layer.bbox
                box = ((l - left) / width, (t - top) / height, (r - left) / width, (b - top) / height)
                box = tuple(min(1.0, max(0.0, value)) for value in box)
                if box[2] - box[0] > 0.002 and box[3] - box[1] > 0.002:
                    boxes.append(box)
                    ids.append(int(getattr(layer, "layer_id", 0) or 0))
                    objects.add(id(layer))
        except Exception:
            return []
        self._boxes[page] = boxes
        self._photo_ids[page] = [identity for identity in ids if identity > 0]  # files not saved by Photoshop have none
        self._photo_layer_objects[page] = objects
        return list(boxes)

    def photo_layers(self, page: int) -> list[int]:
        if page not in self._photo_ids:
            self.image_boxes(page)
        return list(self._photo_ids.get(page, []))

    def photo_mask(self, page: int, shape) -> Optional[np.ndarray]:
        """Where a photo layer is the top visible layer, at `shape` (height, width).

        Each visible layer covers the pixels where it is mostly opaque: its own pixels
        (Photoshop saves them for text and shapes too) times its opacity, or its rectangle for a
        fill layer without pixels. Adjustment layers and blended layers (multiply, overlay...)
        cover nothing. Going from the top down, a pixel belongs to the first layer that covers
        it. So artwork lying on top of a photo (patterns, numbers, text, frames) counts as
        artwork, and only the parts where the photo shows are photo.
        """
        return self._layer_masks(page, shape)[0]

    def picture_mask(self, page: int, shape) -> Optional[np.ndarray]:
        """Like `photo_mask`, for every pixel layer and smart object, photo or not."""
        return self._layer_masks(page, shape)[1]

    def _layer_masks(self, page: int, shape) -> tuple:
        """(photos, pictures) in one walk down the layers; see `photo_mask`."""
        height, width = int(shape[0]), int(shape[1])
        key = (page, height, width)
        if key in self._masks:
            return self._masks[key]
        from PIL import Image

        self.image_boxes(page)  # finds the photo layers
        left, top, right, bottom = self._area(page)
        scale_x, scale_y = width / max(1, right - left), height / max(1, bottom - top)
        source: Any = self._artboards[page] if self._artboards else self._psd
        photos = self._photo_layer_objects.get(page, set())
        photo = np.zeros((height, width), dtype=bool)
        picture = np.zeros((height, width), dtype=bool)
        covered = np.zeros((height, width), dtype=bool)
        try:
            layers = [layer for layer in source.descendants() if not layer.is_group() and layer.is_visible()]
            for layer in reversed(layers):  # top of the Layers panel first
                own_left, own_top, own_right, own_bottom = layer.bbox
                if own_right <= own_left or own_bottom <= own_top or layer.kind in _NO_COVER:
                    continue
                x0, y0 = int(round((own_left - left) * scale_x)), int(round((own_top - top) * scale_y))
                x1, y1 = int(round((own_right - left) * scale_x)), int(round((own_bottom - top) * scale_y))
                if x1 <= max(0, x0) or y1 <= max(0, y0) or x0 >= width or y0 >= height:
                    continue
                opacity = float(getattr(layer, "opacity", 255)) / 255
                if opacity < 0.5 or "NORMAL" not in str(getattr(layer, "blend_mode", "NORMAL")).upper():
                    continue  # faint, or blended (multiply, overlay...): what is below still shows
                here = None
                try:
                    image = layer.topil()
                except Exception:  # noqa: BLE001 - a layer psd-tools cannot draw covers nothing
                    image = None
                if image is not None:
                    alpha = image.getchannel("A") if "A" in image.getbands() else Image.new("L", image.size, 255)
                    alpha = _masked(layer, alpha)
                    alpha = alpha.resize((max(1, x1 - x0), max(1, y1 - y0)), Image.Resampling.BILINEAR)
                    here = np.asarray(alpha, dtype=np.float32) / 255 * opacity > 0.5
                elif "fill" in str(layer.kind):
                    here = np.ones((max(1, y1 - y0), max(1, x1 - x0)), dtype=bool)
                else:
                    continue  # nothing Colorroom can see: it hides nothing
                # Cut to the page.
                cx0, cy0 = max(0, x0), max(0, y0)
                cx1, cy1 = min(width, x1), min(height, y1)
                part = here[cy0 - y0 : cy1 - y0, cx0 - x0 : cx1 - x0]
                spot = (slice(cy0, cy1), slice(cx0, cx1))
                is_photo = id(layer) in photos
                if layer.kind in _RASTER_KINDS and not _painted_over(layer, is_photo):
                    shows = part & ~covered[spot]
                    picture[spot] |= shows
                    if is_photo:
                        photo[spot] |= shows
                covered[spot] |= part
        except Exception:  # noqa: BLE001 - an unreadable file: fall back on the photo rectangles
            result: tuple = (None, None)
        else:
            result = (photo if photo.any() else None, picture if picture.any() else None)
        self._masks = {key: result}  # one size at a time: these can be large
        return result

    def layer_names(self, page: int = 0) -> list[tuple[str, str]]:
        """(name, kind) of every visible layer, top first: text, shape, pixel, smartobject..."""
        source = self._artboards[page] if self._artboards else self._psd
        return [(layer.name, layer.kind) for layer in reversed(list(source.descendants())) if layer.is_visible()]


# --------------------------------------------------------------------------------------
# Images with several frames
# --------------------------------------------------------------------------------------


class FramesDocument(Document):
    """An animated GIF or a multi-page TIFF: every frame is a page."""

    kind = "Image"

    def __init__(self, path: str, frames: int) -> None:
        word = "Page" if Path(str(path)).suffix.lower() in (".tif", ".tiff") else "Frame"
        super().__init__(path, [f"{word} {number + 1}" for number in range(min(frames, MAX_PAGES))])

    def render(self, page: int, longest: int = PAGE_LONGEST) -> np.ndarray:
        rgba = load_image(self.path, frame=page).rgba
        step = max(1, -(-max(rgba.shape[:2]) // max(1, longest))) if longest < PAGE_LONGEST else 1
        return np.ascontiguousarray(rgba[::step, ::step])


def open_document(path) -> Document:
    """Open a PDF or Illustrator file. Raises DocumentError with a message for the user."""
    path = str(path)
    if not Path(path).is_file():
        raise DocumentError("That file could not be found.")
    extension = Path(path).suffix.lower()
    if extension == ".ai":
        return _open_illustrator(path)
    if extension == ".pdf":
        return PdfDocument(path)
    if extension in (".psd", ".psb"):
        return PsdDocument(path)
    raise DocumentError("Colorroom opens PDF, Illustrator and Photoshop documents, and images.")


# --------------------------------------------------------------------------------------
# What a page looks like, and the whole document at once
# --------------------------------------------------------------------------------------


@dataclass
class PageSummary:
    """The quick look at one page shown in the page strip."""

    thumbnail: np.ndarray  # small RGBA picture
    colors: list[str]  # its main colors, biggest area first
    shares: list[float]  # how much of the page each covers (0..1)
    defined: list[str] = field(default_factory=list)  # exact colors written in the file


def summarize_page(document: Document, page: int, count: int = 6) -> PageSummary:
    from .designer import find_layers

    thumbnail = document.thumbnail(page)
    layers = find_layers(thumbnail, count)
    return PageSummary(thumbnail, layers.colors, layers.shares, document.vector_colors(page))


def summarize(
    document: Document,
    progress: Optional[Callable[[float, str], None]] = None,
    cancelled: Optional[Callable[[], bool]] = None,
    each: Optional[Callable[[int, PageSummary], None]] = None,
) -> list[PageSummary]:
    """Summaries of every page, in order. `each` is called as soon as a page is ready."""
    from .index import AnalysisCancelled

    summaries = []
    for page in range(document.page_count):
        if cancelled is not None and cancelled():
            raise AnalysisCancelled()
        summary = summarize_page(document, page)
        summaries.append(summary)
        if each is not None:
            each(page, summary)
        if progress is not None:
            progress((page + 1) / document.page_count, f"Looking at {document.page_names[page]}…")
    return summaries


@dataclass
class DocumentColor:
    """One color of the whole document, after merging near-identical colors across pages."""

    color: str  # the most common variant
    pages: list[int]  # pages it appears on (0-based, ascending)
    weight: float  # how much of the document it covers (sum of page shares)
    variants: list[str]  # every slightly different version that was merged into it
    defined: bool = False  # True if the file itself defines this color (not only sampled pixels)


def _lab(color: str):
    return key_to_oklab(hex_to_key(color))


def merge_document_colors(
    summaries: Sequence[PageSummary], threshold: float = 0.03, minimum_share: float = 0.004
) -> list[DocumentColor]:
    """One palette for the whole document.

    Colors closer than `threshold` (Oklab distance; about 0.02 is barely visible, 0.05 is
    clearly different) are treated as the same color. Tiny specks under `minimum_share`
    of a page are ignored. Most used first.
    """
    merged: list[DocumentColor] = []
    weights: list[dict[str, float]] = []
    for page, summary in enumerate(summaries):
        entries = [(color, share, False) for color, share in zip(summary.colors, summary.shares) if share >= minimum_share]
        entries += [(color, 0.0, True) for color in summary.defined]
        for color, share, defined in entries:
            home = next((i for i, known in enumerate(merged) if oklab_distance(known.color, color) <= threshold), None)
            if home is None:
                merged.append(DocumentColor(color, [page], share, [color], defined))
                weights.append({color: share})
                continue
            known = merged[home]
            if page not in known.pages:
                known.pages.append(page)
            known.weight += share
            known.defined = known.defined or defined
            if color not in known.variants:
                known.variants.append(color)
            weights[home][color] = weights[home].get(color, 0.0) + share
    for known, tally in zip(merged, weights):
        defined_here = [c for c in known.variants if any(c in s.defined for s in summaries)]
        # Prefer a color the file defines exactly; otherwise the most common sampled variant.
        known.color = defined_here[0] if defined_here else max(tally, key=tally.get)
        known.pages.sort()
    return sorted(merged, key=lambda item: (-len(item.pages), -item.weight))


def near_duplicates(colors: Sequence[DocumentColor], closest: float, farthest: float = 0.07) -> list[tuple[str, str, float]]:
    """Pairs of document colors that are different but suspiciously close.

    These are usually the same brand color typed slightly differently on different pages.
    """
    pairs = []
    for first in range(len(colors)):
        for second in range(first + 1, len(colors)):
            distance = oklab_distance(colors[first].color, colors[second].color)
            if closest < distance <= farthest:
                pairs.append((colors[first].color, colors[second].color, distance))
    return sorted(pairs, key=lambda pair: pair[2])
