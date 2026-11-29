"""What an export leaves as it is, said before the export (`core.what_stays`, the old review's W5).

Made by Opus 5.5 (2026-11-28). psd-tools cannot write text, shape, fill or adjustment layers,
so the Photoshop rules are checked on stand-in layers that answer the same questions; the
live test in test_bridge_photoshop.py checks them against Photoshop's own export report.
"""

from __future__ import annotations

import inspect

import psd_tools.api.adjustments as adjustments
from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import AdjustmentLayer

from colorroom.core import documents, file_export, what_stays
from colorroom.core.file_export import Recipe

LOCK_ALL, LOCK_PIXELS, LOCK_POSITION = 0x80000000, 0x2, 0x4


class Fake:
    """A psd-tools layer, as far as `what_stays` asks."""

    def __init__(self, name, kind, *, locks=0, visible=True, effects=False, children=()):
        self.name, self.kind, self.locks, self.visible, self.effects = name, kind, locks, visible, effects
        self.children = list(children)
        self.parent = None
        for child in self.children:
            child.parent = self

    def is_group(self):
        return self.kind in ("group", "artboard")

    def is_visible(self):
        layer = self
        while layer is not None and isinstance(layer, Fake):
            if not layer.visible:
                return False
            layer = layer.parent
        return True

    def has_effects(self):
        return self.effects

    def descendants(self):
        for child in self.children:
            yield child
            yield from child.descendants()


class FakeDocument(Fake):
    def __init__(self, children, mode="RGB", depth=8):
        super().__init__("document", "psdimage", children=children)
        self.color_mode = type("Mode", (), {"name": mode})()
        self.depth = depth

    def __iter__(self):
        return iter(self.children)


def poster(mode="RGB", depth=8):
    """Bottom to top, as psd-tools lists them."""
    return FakeDocument(
        [
            Fake("Background", "pixel", locks=LOCK_POSITION),
            Fake("Photo", "smartobject"),
            Fake("Gradient Map", "gradientmap"),
            Fake("Hidden map", "huesaturation", visible=False),
            Fake("Paper", "solidcolorfill", locks=LOCK_ALL),
            Fake("Texture", "patternfill"),
            Fake("Badge", "pixel", effects=True),
            Fake("Stamp", "pixel", effects=True, locks=LOCK_PIXELS),
            Fake("Logo", "shape", locks=LOCK_POSITION),  # a position lock does not keep its color
            Fake("Frame", "group", locks=LOCK_ALL, children=[Fake("Border", "shape"), Fake("Sticker", "pixel", effects=True), Fake("Note", "type")]),
            Fake("Hidden fill", "solidcolorfill", visible=False),
            Fake("Title", "type"),
        ],
        mode,
        depth,
    )


def test_a_photoshop_export_names_every_layer_it_leaves_alone_and_why():
    stays = what_stays.photoshop(poster())
    groups = {group.heading: group.layers for group in stays.groups}
    assert list(groups) == [what_stays.LOCKED, what_stays.GROUP_LOCKED, what_stays.ADJUSTMENTS, what_stays.PICTURES]
    assert groups[what_stays.LOCKED] == ["Stamp", "Paper"]  # top first, as in the Layers panel; its effects stay too
    assert groups[what_stays.GROUP_LOCKED] == ["Frame / Note", "Frame / Sticker", "Frame / Border"]
    assert groups[what_stays.ADJUSTMENTS] == ["Gradient Map"]  # hidden ones do not color anything
    assert groups[what_stays.PICTURES] == ["Badge (its effects change)", "Texture (a pattern)", "Photo", "Background"]
    for changes in ("Logo", "Title", "Hidden fill"):  # shapes, text and hidden layers change
        assert all(changes not in name for names in groups.values() for name in names)
    assert stays.count == 10
    assert stays.line() == "Stays as it is: 2 locked layers, 3 layers in locked groups, 1 adjustment layer, 4 pictures."
    details = stays.details()
    assert "Locked in Photoshop: “Stamp”, “Paper”. Unlock them in Photoshop to change them." in details
    assert "font is not installed" in details  # the file has text


def test_documents_photoshop_cannot_change_say_so_first():
    assert "Cmyk mode" in what_stays.photoshop(poster(mode="CMYK")).details()
    assert "32 bits" in what_stays.photoshop(poster(depth=32)).details()
    plain = what_stays.photoshop(FakeDocument([Fake("Logo", "shape")]))
    assert plain.groups == [] and plain.notes == [] and plain.empty and plain.line() == ""


def test_the_adjustment_kinds_are_all_of_psd_tools():
    found = {name.lower() for name, cls in inspect.getmembers(adjustments, inspect.isclass) if issubclass(cls, AdjustmentLayer) and cls is not AdjustmentLayer}
    assert found == set(what_stays.ADJUSTMENT_KINDS)


def layered(path, *extra):
    psd = PSDImage.new("RGB", (300, 200), color=(255, 255, 255))
    psd.append(psd.create_pixel_layer(Image.new("RGB", (300, 200), (0, 0, 0)), name="Paper"))
    psd.append(psd.create_pixel_layer(Image.new("RGB", (140, 80), (230, 200, 40)), name="Block", top=40, left=60))
    psd.append(psd.create_pixel_layer(Image.new("RGB", (30, 30), (230, 200, 40)), name="Hidden", top=150, left=10))
    psd[-1].visible = False
    psd.save(str(path))
    return path


def test_when_colorroom_writes_the_file_the_list_is_the_export_report(tmp_path):
    """No Photoshop: the layers named before the export are the ones its report names after."""
    source = layered(tmp_path / "poster.psd")
    document = documents.PsdDocument(str(source))
    stays = what_stays.for_document(document, 0, program_writes=False)
    assert [(group.heading, group.layers) for group in stays.groups] == [("Hidden layers", ["Hidden"])]
    assert stays.line() == "Stays as it is: 1 hidden layer." and stays.notes == []  # nothing forces a layer on top
    report = file_export.export_upload(source, Recipe(["#000000", "#E6C828"], ["#102A54", None]), tmp_path / "out.psd", "psd")
    assert report.how == "layers" and report.kept == [("Hidden", "hidden")]
    assert [name for _, name, _ in file_export.kept_layers(PSDImage.open(str(source)))] == ["Hidden"]
    assert what_stays.for_document(document, 0, program_writes=True).groups[0].layers == ["Block", "Paper"]  # Photoshop: pictures


def test_other_files_have_no_list():
    assert what_stays.for_document(object(), 0, True) is None

    class Broken:
        _psd = object()  # not a document psd-tools made

    assert what_stays.for_document(Broken(), 0, True) is None
