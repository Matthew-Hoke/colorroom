// Made by Opus 5.5. Colorroom, InDesign bridge: change swatch colors in a copy and save it.
//
// Arguments (CR_ARGS):
//   open  the file to open: Colorroom's copy of the .indd, or an .idml (never the original .indd)
//   save  where to save the .indd (the copy itself, or the new .indd for an .idml)
//   idml  optional: also export the result as IDML here
//   plan  [{id, name, space: "RGB"|"CMYK"|"LAB", rgb: [r, g, b]} or {id, name, space, values: [...]}]
//         rgb: set the color as RGB, then let InDesign convert it to `space` with the document's
//         own color profile. values: set these exact values in `space`.
//   background  optional {paper: id of the Paper swatch, rgb: [r, g, b], space: "RGB"|"CMYK"}:
//         give every page this background color (Fable 5.2, 2026-11-21). Paper itself only
//         colors the screen, never print or PDF, so the script adds a swatch "Colorroom
//         Background", a locked bottom layer "Colorroom background" with one frame per parent
//         page (and per page that shows no parent items) reaching into the bleed, and moves
//         everything that used Paper (styles, frames, text, table cells, gradient stops) to the
//         new swatch. Editing that one swatch later changes every page.
// Changing a swatch recolors everything that uses it (frames, strokes, text, tints, gradient
// stops), the way editing a swatch does in InDesign. All changes are one undo step.
//@include "indesign_lib.jsx"

var CR_SPACES = {RGB: ColorSpace.RGB, CMYK: ColorSpace.CMYK, LAB: ColorSpace.LAB};
var CR_BG_LAYER = "Colorroom background";
var CR_BG_SWATCH = "Colorroom Background";
// Every place a style, frame or run of text can hold a swatch.
var CR_COLOR_PROPS = ["fillColor", "strokeColor", "gapColor", "ruleAboveColor", "ruleBelowColor", "underlineColor", "strikeThroughColor"];

function swapPaper(object, paperId, swatch, out, field) {
    // Move every color property of `object` that holds Paper to `swatch`.
    var i, value;
    for (i = 0; i < CR_COLOR_PROPS.length; i++) {
        try {
            value = object[CR_COLOR_PROPS[i]];
        } catch (e) {
            continue;
        }
        if (CR.swatchKey(value) !== paperId) {
            continue;
        }
        try {
            object[CR_COLOR_PROPS[i]] = swatch;
            out[field] += 1;
        } catch (e2) {
            out.refused += 1; // a locked item, or a built-in style InDesign does not let scripts edit
        }
    }
}

function swapPaperInRanges(ranges, paperId, swatch, out, field) {
    // Text runs: read all fills and strokes in two calls, then change only the Paper ones.
    var fills, strokes, j;
    if (ranges.length === 0) {
        return;
    }
    fills = ranges.everyItem().fillColor;
    strokes = ranges.everyItem().strokeColor;
    for (j = 0; j < fills.length; j++) {
        try {
            if (CR.swatchKey(fills[j]) === paperId) { ranges[j].fillColor = swatch; out[field] += 1; }
            if (CR.swatchKey(strokes[j]) === paperId) { ranges[j].strokeColor = swatch; out[field] += 1; }
        } catch (e) {
            out.refused += 1;
        }
    }
}

function addBackground(doc, bg) {
    var out = {ok: false, frames: 0, styles: 0, items: 0, text: 0, cells: 0, stops: 0, refused: 0};
    var paperId = String(bg.paper), none = doc.swatches.itemByName("None");
    var view = doc.viewPreferences, prefs = doc.documentPreferences;
    var swatch, layer, bleed = 0, i, j, k, list, all, page, master, shown, stories, tables, cells, fills, stops;
    var savedOrigin, savedZero;

    if (doc.layers.itemByName(CR_BG_LAYER).isValid) {
        out.error = "EXISTS";
        return out;
    }
    try {
        swatch = doc.colors.itemByName(CR_BG_SWATCH);
        if (!swatch.isValid) {
            swatch = doc.colors.add({name: CR_BG_SWATCH, model: ColorModel.PROCESS, space: ColorSpace.RGB, colorValue: bg.rgb});
        } else {
            swatch.space = ColorSpace.RGB;
            swatch.colorValue = bg.rgb;
        }
        if (bg.space === "CMYK") {
            swatch.space = ColorSpace.CMYK; // InDesign converts with the document's own profile
        }
        out.id = String(swatch.id);
        out.space = CR.enumName(swatch.space);
        out.values = CR.values(swatch.colorValue);

        list = ["documentBleedTopOffset", "documentBleedBottomOffset", "documentBleedInsideOrLeftOffset", "documentBleedOutsideOrRightOffset"];
        for (i = 0; i < list.length; i++) {
            bleed = Math.max(bleed, Number(CR.get(prefs, list[i], 0)) || 0);
        }
        out.bleed = bleed;

        layer = doc.layers.add({name: CR_BG_LAYER});
        layer.move(LocationOptions.AT_END); // the bottom of the Layers panel: behind everything

        // Page bounds are read in spread coordinates from the spread's own corner.
        savedOrigin = view.rulerOrigin;
        savedZero = doc.zeroPoint;
        view.rulerOrigin = RulerOrigin.SPREAD_ORIGIN;
        doc.zeroPoint = [0, 0];
        try {
            var frame = function (target) {
                var b = target.bounds; // [top, left, bottom, right]
                target.rectangles.add({
                    itemLayer: layer, name: CR_BG_LAYER,
                    geometricBounds: [b[0] - bleed, b[1] - bleed, b[2] + bleed, b[3] + bleed],
                    fillColor: swatch, strokeColor: none, strokeWeight: 0
                });
                out.frames += 1;
            };
            for (i = 0; i < doc.masterSpreads.length; i++) {
                for (j = 0; j < doc.masterSpreads[i].pages.length; j++) {
                    frame(doc.masterSpreads[i].pages[j]);
                }
            }
            // Pages that show no parent items get their own frame.
            out.direct = 0;
            for (i = 0; i < doc.pages.length; i++) {
                page = doc.pages[i];
                master = CR.get(page, "appliedMaster", null);
                shown = CR.get(page.parent, "showMasterItems", true) !== false;
                if (!master || !CR.get(master, "isValid", false) || !shown) {
                    frame(page);
                    out.direct += 1;
                }
            }
        } finally {
            try { view.rulerOrigin = savedOrigin; } catch (e1) {}
            try { doc.zeroPoint = savedZero; } catch (e2) {}
        }

        // Everything that used Paper follows the new swatch. Styles first, so text and frames
        // that get Paper from a style follow without a local override.
        list = [doc.allParagraphStyles, doc.allCharacterStyles, doc.allObjectStyles, doc.allCellStyles];
        for (i = 0; i < list.length; i++) {
            for (j = 0; j < list[i].length; j++) {
                swapPaper(list[i][j], paperId, swatch, out, "styles");
            }
        }
        list = [doc.spreads, doc.masterSpreads];
        for (i = 0; i < list.length; i++) {
            for (j = 0; j < list[i].length; j++) {
                all = list[i][j].allPageItems;
                for (k = 0; k < all.length; k++) {
                    if (CR.get(all[k], "name", "") !== CR_BG_LAYER) {
                        swapPaper(all[k], paperId, swatch, out, "items");
                    }
                }
            }
        }
        stories = doc.stories;
        for (i = 0; i < stories.length; i++) {
            swapPaperInRanges(stories[i].textStyleRanges, paperId, swatch, out, "text");
            tables = stories[i].tables;
            for (j = 0; j < tables.length; j++) {
                cells = tables[j].cells;
                if (cells.length === 0) { continue; }
                fills = cells.everyItem().fillColor;
                for (k = 0; k < fills.length; k++) {
                    try {
                        if (CR.swatchKey(fills[k]) === paperId) { cells[k].fillColor = swatch; out.cells += 1; }
                    } catch (e3) { out.refused += 1; }
                }
                try {
                    all = cells.everyItem().texts.everyItem().textStyleRanges.everyItem().getElements();
                    for (k = 0; k < all.length; k++) {
                        swapPaper(all[k], paperId, swatch, out, "text");
                    }
                } catch (e4) {}
            }
        }
        list = doc.gradients;
        for (i = 0; i < list.length; i++) {
            stops = list[i].gradientStops;
            for (j = 0; j < stops.length; j++) {
                try {
                    if (CR.swatchKey(stops[j].stopColor) === paperId) { stops[j].stopColor = swatch; out.stops += 1; }
                } catch (e5) { out.refused += 1; }
            }
        }
        layer.locked = true;
        out.ok = true;
    } catch (e) {
        out.error = String(e.message || e);
    }
    return out;
}

function changeOne(doc, step) {
    var out = {id: String(step.id), ok: false};
    var color = doc.colors.itemByID(Number(step.id));
    var target = CR_SPACES[step.space];
    try {
        if (!color.isValid) {
            out.error = "The color is no longer in the document.";
            return out;
        }
        if (CR.get(color, "colorEditable", true) === false) {
            out.error = "InDesign does not allow this color to be edited.";
            return out;
        }
        if (!target) {
            out.error = "Unknown color space " + step.space + ".";
            return out;
        }
        out.spaceBefore = CR.enumName(color.space);
        out.valuesBefore = CR.values(color.colorValue);
        if (step.rgb) {
            color.space = ColorSpace.RGB;
            color.colorValue = step.rgb;
            if (target !== ColorSpace.RGB) {
                color.space = target;
            }
        } else {
            color.space = target;
            color.colorValue = step.values;
        }
        out.space = CR.enumName(color.space);
        out.values = CR.values(color.colorValue);
        out.model = CR.enumName(color.model);
        out.ok = true;
    } catch (e) {
        out.error = String(e.message || e);
    }
    return out;
}

function main(args) {
    var found = CR.document(args.open);
    if (!found.ours) {
        throw new Error("IN_USE: This copy is already open in InDesign. Close it there and try again.");
    }
    var doc = found.doc, results = [], background = null, i;
    app.doScript(function () {
        for (i = 0; i < args.plan.length; i++) {
            results.push(changeOne(doc, args.plan[i]));
        }
        if (args.background) {
            background = addBackground(doc, args.background);
        }
    }, ScriptLanguage.JAVASCRIPT, [], UndoModes.ENTIRE_SCRIPT, "Colorroom colors");
    doc.save(File(args.save));
    var idml = "";
    if (args.idml) {
        doc.exportFile(ExportFormat.INDESIGN_MARKUP, File(args.idml), false);
        idml = File(args.idml).fsName;
    }
    return {results: results, background: background, saved: File(args.save).fsName, idml: idml};
}

CR.run(main);
