//@include "photoshop_lib.jsx"
// Made by Fable 5.2 (2026-11-28). Builds a Photoshop test document with two artboards INSIDE
// Photoshop and saves it, so the exact preview of one artboard is tested on a file Photoshop
// itself wrote. Used by tests/test_bridge_photoshop.py (live tests only). Never touches any
// other file.
// CR_ARGS: { path: "C:/.../test-kit/live/ps-artboard-test.psd" }
//
// Artboards (left, top, right, bottom), with their layers bottom to top:
//   Poster (0, 0, 400, 300)
//     Poster paper   solid color fill #F1FAEE, the whole artboard
//     Poster block   solid color fill #E63946 (40, 40, 200, 260)
//     Poster pixels  pixel layer, a flat #3366CC rectangle (240, 40, 360, 260)
//   Card (500, 50, 800, 250)
//     Card paper     solid color fill #1D3557, the whole artboard
//     Card block     solid color fill #E63946 (540, 90, 640, 210)

CR.A = {};

CR.A.artboard = function (doc, name, box) {
    var desc = new ActionDescriptor(), ref = new ActionReference(), rect = new ActionDescriptor();
    ref.putClass(CR.s("artboardSection"));
    desc.putReference(CR.c("null"), ref);
    rect.putDouble(CR.s("top"), box[1]);
    rect.putDouble(CR.s("left"), box[0]);
    rect.putDouble(CR.s("bottom"), box[3]);
    rect.putDouble(CR.s("right"), box[2]);
    desc.putObject(CR.s("artboardRect"), CR.s("classFloatRect"), rect);
    executeAction(CR.c("Mk  "), desc, DialogModes.NO);
    doc.activeLayer.name = name;
    return doc.activeLayer;
};

CR.A.solidFill = function (doc, board, name, hex, box) {
    var desc = new ActionDescriptor(), ref = new ActionReference(), layer = new ActionDescriptor(), content = new ActionDescriptor();
    doc.activeLayer = board;
    doc.selection.select([[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]]);
    ref.putClass(CR.s("contentLayer"));
    desc.putReference(CR.c("null"), ref);
    content.putObject(CR.c("Clr "), CR.c("RGBC"), CR.rgbDesc(hex));
    layer.putObject(CR.c("Type"), CR.s("solidColorLayer"), content);
    desc.putObject(CR.c("Usng"), CR.s("contentLayer"), layer);
    executeAction(CR.c("Mk  "), desc, DialogModes.NO);
    doc.selection.deselect();
    doc.activeLayer.name = name;
    return doc.activeLayer;
};

CR.run(function (args) {
    var doc, poster, card, layer, options, steps = [], where = {}, i, j;
    app.preferences.rulerUnits = Units.PIXELS;
    try {
        doc = app.documents.add(400, 300, 72, "Colorroom artboard test", NewDocumentMode.RGB, DocumentFill.TRANSPARENT, 1, BitsPerChannelType.EIGHT);
        poster = CR.A.artboard(doc, "Poster", [0, 0, 400, 300]);
        steps.push("first artboard");
        card = CR.A.artboard(doc, "Card", [500, 50, 800, 250]);
        steps.push("second artboard");
        CR.A.solidFill(doc, poster, "Poster paper", "#F1FAEE", [0, 0, 400, 300]);
        CR.A.solidFill(doc, poster, "Poster block", "#E63946", [40, 40, 200, 260]);
        steps.push("poster fills");
        layer = poster.artLayers.add();
        layer.name = "Poster pixels";
        doc.activeLayer = layer;
        doc.selection.select([[240, 40], [360, 40], [360, 260], [240, 260]]);
        doc.selection.fill(CR.solid("#3366CC"));
        doc.selection.deselect();
        steps.push("poster pixels");
        CR.A.solidFill(doc, card, "Card paper", "#1D3557", [500, 50, 800, 250]);
        CR.A.solidFill(doc, card, "Card block", "#E63946", [540, 90, 640, 210]);
        steps.push("card fills");
        for (i = 0; i < doc.layerSets.length; i++) {
            where[doc.layerSets[i].name] = [];
            for (j = 0; j < doc.layerSets[i].layers.length; j++) {
                where[doc.layerSets[i].name].push(doc.layerSets[i].layers[j].name);
            }
        }
        where["(outside)"] = [];
        for (i = 0; i < doc.artLayers.length; i++) {
            where["(outside)"].push(doc.artLayers[i].name);
        }
        options = new PhotoshopSaveOptions();
        options.layers = true;
        options.embedColorProfile = true;
        doc.saveAs(new File(args.path), options, false, Extension.LOWERCASE);
        steps.push("saved");
    } catch (e) {
        e.message = "step after [" + steps.join(", ") + "]: " + e.message;
        throw e;
    } finally {
        if (doc) {
            doc.close(SaveOptions.DONOTSAVECHANGES);
        }
    }
    return { path: args.path, steps: steps, where: where };
});
