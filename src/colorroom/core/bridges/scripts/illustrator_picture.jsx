// Made by Fable 5.2 (2026-11-26). Colorroom, Illustrator bridge: a picture of one artboard.
//
// For the exact preview (launch plan P1): Colorroom opens a temporary copy, makes the export's
// changes on it (illustrator_apply.jsx), asks for this picture and closes the copy without
// saving. This script changes nothing in the document.
// Arguments (CR_ARGS): path (the open copy; the active document is never used instead),
// preview (the PNG to write), board (the artboard, from 0), limit (the picture's longest side
// in pixels; 0 draws it at 100%).
// Answers { preview, board, scale }.
//@include "illustrator_lib.jsx"

CR.run(function (args) {
    var doc = CR.findDocument(args.path), options, board, rect, longest, scale = 100, was;
    if (!args.path || !doc) {
        throw new Error("The copy to draw is not open in Illustrator.");
    }
    if (!args.preview) {
        throw new Error("No picture file was given.");
    }
    board = Math.max(0, Math.min(doc.artboards.length - 1, args.board || 0));
    rect = doc.artboards[board].artboardRect; // left, top, right, bottom (y grows upward)
    longest = Math.max(rect[2] - rect[0], rect[1] - rect[3]);
    if (args.limit && longest > 0) {
        scale = Math.max(1, Math.min(776, 100 * args.limit / longest)); // 776.19% is the most Illustrator exports
    }
    options = new ExportOptionsPNG24();
    options.artBoardClipping = true;
    options.antiAliasing = true;
    options.transparency = false;
    options.horizontalScale = scale;
    options.verticalScale = scale;
    was = doc.artboards.getActiveArtboardIndex();
    doc.artboards.setActiveArtboardIndex(board);
    try {
        doc.exportFile(new File(args.preview), ExportType.PNG24, options);
    } finally {
        doc.artboards.setActiveArtboardIndex(was);
    }
    return { preview: args.preview, board: board, scale: scale };
});
