//@include "photoshop_lib.jsx"
// Made by Opus 5.5 (2026-11-14). Colorroom, Photoshop bridge: change exact colors in a copy.
// One job: open the copy Colorroom made beside the original, change every color named in the
// mapping on the real layers (fills, shapes, strokes, text runs, gradient fills, gradient
// maps, other adjustment colors, layer effects) in one history step, save it in place and
// close it. Colorroom then opens the saved file again with photoshop_read.jsx and checks
// every color.
// Never opens the original: Colorroom refuses before it gets here if the paths are the same.
// CR_ARGS: { path: "C:/.../name - Colorroom A.psd",
//            map: { "#OLDHEX": "#NEWHEX", ... },
//            hidden: true   (change hidden layers too),
//            locked: false  (unlock, change and lock again layers locked in Photoshop),
//            parts: { "<layer id>": { "<part key>": "#NEWHEX" } }   (optional, tone first:
//                   the new color of every part that changes; other parts the read found stay),
//            tone: { layers: [ids], stops: [[0..4096, "#HEX"]], bw: {red, yellow, ...},
//                    names: [black & white layer, gradient map layer],
//                    per: { "<layer id>": { stops, name } } (optional: that layer's own map) }   (optional) }
// Returns { before, changes, skipped, errors, added: [{ of, bw, map }] (tone layer ids), saved }.

CR.applyLayer = function (layer, job) {
    var map = job.map, desc, list, i, classId, ctx, change, target, set, words = [];
    var hits = { adj: false, stroke: false, fx: false, text: false }, j, key, relock = null, done = [];
    var mine = job.parts ? job.parts[String(layer.id)] || {} : null;
    for (j = 0; j < layer.parts.length; j++) {
        if (mine ? mine.hasOwnProperty(layer.parts[j].key) : layer.parts[j].hex !== null && map.hasOwnProperty(layer.parts[j].hex)) {
            key = layer.parts[j].key.split("/")[0];
            hits[key] = true;
        }
    }
    if (!hits.adj && !hits.stroke && !hits.fx && !hits.text) {
        return;
    }
    if (!layer.visible && !job.hidden) {
        job.skipped.push({ id: layer.id, reason: "hidden" });
        return;
    }
    if (layer.group_locked) {
        job.skipped.push({ id: layer.id, reason: "group-locked", detail: layer.group_locked });
        return;
    }
    if (layer.color_locked && !job.locked) {
        job.skipped.push({ id: layer.id, reason: "locked", detail: layer.lock });
        return;
    }
    if (hits.text && layer.missing_fonts && layer.missing_fonts.length) {
        job.skipped.push({ id: layer.id, reason: "missing-font", detail: layer.missing_fonts.join(", "), part: "text" });
        hits.text = false;
        if (!hits.adj && !hits.stroke && !hits.fx) {
            return;
        }
    }
    CR.selectLayer(layer.id);
    desc = CR.layerById(layer.id);
    if (layer.color_locked) {
        relock = desc.getObjectValue(CR.s("layerLocking"));
        set = new ActionDescriptor();
        set.putBoolean(CR.s("protectNone"), true);
        CR.setLocking(set);
    }
    try {
        if (hits.adj && desc.hasKey(CR.s("adjustment"))) {
            words.push("fill");
            try {
                list = desc.getList(CR.s("adjustment"));
                target = layer.ps_kind === 2 ? CR.c("AdjL") : CR.s("contentLayer");
                for (i = 0; i < list.count; i++) {
                    classId = list.getObjectType(i);
                    ctx = CR.context(job, layer, null);
                    change = CR.recolor(list.getObjectValue(i), "adj/" + i + "/" + CR.name(classId), ctx);
                    if (ctx.changes.length) {
                        set = new ActionDescriptor();
                        set.putReference(CR.c("null"), CR.targetRef(target));
                        set.putObject(CR.c("T   "), classId, change);
                        executeAction(CR.c("setd"), set, DialogModes.NO);
                        done = done.concat(ctx.changes);
                    }
                }
            } catch (e1) {
                job.errors.push({ id: layer.id, part: layer.ps_kind === 2 ? "adjustment" : "fill", message: String(e1.message || e1) });
            }
        }
        if (hits.stroke && desc.hasKey(CR.s("AGMStrokeStyleInfo"))) {
            try {
                ctx = CR.context(job, layer, CR.strokeAccept);
                change = CR.recolor(desc.getObjectValue(CR.s("AGMStrokeStyleInfo")), "stroke", ctx);
                if (ctx.changes.length) {
                    var style = new ActionDescriptor();
                    style.putObject(CR.s("strokeStyle"), CR.s("strokeStyle"), change);
                    set = new ActionDescriptor();
                    set.putReference(CR.c("null"), CR.targetRef(CR.s("contentLayer")));
                    set.putObject(CR.c("T   "), CR.s("shapeStyle"), style);
                    executeAction(CR.c("setd"), set, DialogModes.NO);
                    done = done.concat(ctx.changes);
                }
            } catch (e2) {
                job.errors.push({ id: layer.id, part: "stroke", message: String(e2.message || e2) });
            }
        }
        if (hits.text && desc.hasKey(CR.s("textKey"))) {
            try {
                CR.applyText(layer, desc.getObjectValue(CR.s("textKey")), CR.context(job, layer, CR.textAccept), done);
            } catch (e3) {
                job.errors.push({ id: layer.id, part: "text", message: String(e3.message || e3) });
            }
        }
        if (hits.fx && desc.hasKey(CR.s("layerEffects"))) {
            try {
                ctx = CR.context(job, layer, null);
                change = CR.recolor(desc.getObjectValue(CR.s("layerEffects")), "fx", ctx);
                if (ctx.changes.length) {
                    var ref = new ActionReference();
                    ref.putProperty(CR.c("Prpr"), CR.c("Lefx"));
                    ref.putEnumerated(CR.c("Lyr "), CR.c("Ordn"), CR.c("Trgt"));
                    set = new ActionDescriptor();
                    set.putReference(CR.c("null"), ref);
                    set.putObject(CR.c("T   "), CR.c("Lefx"), change);
                    executeAction(CR.c("setd"), set, DialogModes.NO);
                    done = done.concat(ctx.changes);
                }
            } catch (e4) {
                job.errors.push({ id: layer.id, part: "effects", message: String(e4.message || e4) });
            }
        }
    } finally {
        if (relock) {
            try {
                CR.setLocking(relock);
            } catch (e5) {
                job.errors.push({ id: layer.id, part: "lock", message: "Colorroom could not lock this layer again: " + e5.message });
            }
        }
    }
    for (j = 0; j < done.length; j++) {
        done[j].id = layer.id;
        job.changes.push(done[j]);
    }
};

// The context CR.recolor needs for one layer: the HEX map, and with tone first the new color
// of each part Colorroom decided (job.parts) plus every part the read found (known).
CR.context = function (job, layer, accept) {
    var known = null, i;
    if (job.parts) {
        known = {};
        for (i = 0; i < layer.parts.length; i++) {
            known[layer.parts[i].key] = true;
        }
    }
    return { map: job.map, parts: job.parts ? job.parts[String(layer.id)] || {} : null, known: known, changes: [], accept: accept };
};

// Text: one color for the whole layer goes through the plain text color (the DOM), which
// touches nothing else. Several colors go through the text's style runs, written back whole.
CR.applyText = function (layer, textKey, ctx, done) {
    var runs, copy, set, i, colors = {}, count = 0;
    runs = CR.recolorList(textKey.getList(CR.s("textStyleRange")), "text/textStyleRange", ctx);
    if (!ctx.changes.length) {
        return;
    }
    for (i = 0; i < layer.parts.length; i++) {
        if (layer.parts[i].key.indexOf("text/") === 0 && !colors[layer.parts[i].hex]) {
            colors[layer.parts[i].hex] = true;
            count += 1;
        }
    }
    if (count === 1) {
        app.activeDocument.activeLayer.textItem.color = CR.solid(ctx.changes[0].to);
    } else {
        copy = CR.recolor(textKey, "text", { map: {}, changes: [], accept: null });
        copy.putList(CR.s("textStyleRange"), runs);
        set = new ActionDescriptor();
        set.putReference(CR.c("null"), CR.targetRef(CR.c("TxLr")));
        set.putObject(CR.c("T   "), CR.c("TxLr"), copy);
        executeAction(CR.c("setd"), set, DialogModes.NO);
    }
    for (i = 0; i < ctx.changes.length; i++) {
        done.push(ctx.changes[i]);
    }
};

// ---- tone first: picture layers (launch plan R6) -------------------------------------------
// A pixel layer or smart object gets two adjustment layers right above it, clipped to it:
// Black & White (job.tone.bw, so each hue keeps its lightness) and a Gradient Map of the
// palette's ramp (job.tone.stops). Its light and dark land on the palette; its pixels stay.

CR.activeLayerId = function () {
    var ref = new ActionReference();
    ref.putProperty(CR.c("Prpr"), CR.s("layerID"));
    ref.putEnumerated(CR.c("Lyr "), CR.c("Ordn"), CR.c("Trgt"));
    return executeActionGet(ref).getInteger(CR.s("layerID"));
};

// Makes an adjustment layer right above the selected layer; returns its id.
CR.makeAdjustment = function (name, typeId, settings, clipped) {
    var desc = new ActionDescriptor(), ref = new ActionReference(), layer = new ActionDescriptor();
    ref.putClass(CR.c("AdjL"));
    desc.putReference(CR.c("null"), ref);
    layer.putString(CR.c("Nm  "), name);
    if (clipped) {
        layer.putBoolean(CR.c("Grup"), true);
    }
    layer.putObject(CR.c("Type"), typeId, settings);
    desc.putObject(CR.c("Usng"), CR.c("AdjL"), layer);
    executeAction(CR.c("Mk  "), desc, DialogModes.NO);
    return CR.activeLayerId();
};

CR.blackAndWhite = function (weights) {
    var desc = new ActionDescriptor();
    desc.putEnumerated(CR.s("presetKind"), CR.s("presetKindType"), CR.s("presetKindCustom"));
    desc.putInteger(CR.c("Rd  "), weights.red);
    desc.putInteger(CR.c("Yllw"), weights.yellow);
    desc.putInteger(CR.c("Grn "), weights.green);
    desc.putInteger(CR.c("Cyn "), weights.cyan);
    desc.putInteger(CR.c("Bl  "), weights.blue);
    desc.putInteger(CR.c("Mgnt"), weights.magenta);
    desc.putBoolean(CR.s("useTint"), false);
    return desc;
};

// stops: [[location 0..4096, "#RRGGBB"], ...]. Smoothness 0: straight from stop to stop.
CR.gradientMap = function (stops) {
    var gradient = new ActionDescriptor(), colors = new ActionList(), alphas = new ActionList(), map = new ActionDescriptor(), stop, i;
    gradient.putString(CR.c("Nm  "), "Colorroom palette");
    gradient.putEnumerated(CR.c("GrdF"), CR.c("GrdF"), CR.c("CstS"));
    gradient.putDouble(CR.c("Intr"), 0);
    for (i = 0; i < stops.length; i++) {
        stop = new ActionDescriptor();
        stop.putObject(CR.c("Clr "), CR.c("RGBC"), CR.rgbDesc(stops[i][1]));
        stop.putEnumerated(CR.c("Type"), CR.c("Clry"), CR.c("UsrS"));
        stop.putInteger(CR.c("Lctn"), stops[i][0]);
        stop.putInteger(CR.c("Mdpn"), 50);
        colors.putObject(CR.c("Clrt"), stop);
    }
    gradient.putList(CR.c("Clrs"), colors);
    for (i = 0; i < 2; i++) {
        stop = new ActionDescriptor();
        stop.putUnitDouble(CR.c("Opct"), CR.c("#Prc"), 100);
        stop.putInteger(CR.c("Lctn"), i * 4096);
        stop.putInteger(CR.c("Mdpn"), 50);
        alphas.putObject(CR.c("TrnS"), stop);
    }
    gradient.putList(CR.c("Trns"), alphas);
    map.putObject(CR.c("Grad"), CR.c("Grdn"), gradient);
    return map;
};

// True when a Color Overlay that is on, in Normal mode at 100%, paints the whole layer: its
// pixels are not seen, and the overlay's own color is changed exactly instead.
CR.coveredByOverlay = function (desc) {
    var fx, list = [], items, i, one, on, mode, opacity;
    if (!desc.hasKey(CR.s("layerEffects"))) {
        return false;
    }
    fx = desc.getObjectValue(CR.s("layerEffects"));
    if (fx.hasKey(CR.s("masterFXSwitch")) && !fx.getBoolean(CR.s("masterFXSwitch"))) {
        return false;
    }
    if (fx.hasKey(CR.s("solidFillMulti"))) {
        items = fx.getList(CR.s("solidFillMulti"));
        for (i = 0; i < items.count; i++) {
            list.push(items.getObjectValue(i));
        }
    } else if (fx.hasKey(CR.s("solidFill"))) {
        list.push(fx.getObjectValue(CR.s("solidFill")));
    }
    for (i = 0; i < list.length; i++) {
        one = list[i];
        on = one.hasKey(CR.c("enab")) ? one.getBoolean(CR.c("enab")) : true;
        mode = one.hasKey(CR.c("Md  ")) ? CR.name(one.getEnumerationValue(CR.c("Md  "))) : "normal";
        opacity = one.hasKey(CR.c("Opct")) ? CR.number(one, CR.c("Opct")) : 100;
        if (on && (mode === "normal" || mode === "Nrml") && opacity >= 100) {
            return true;
        }
    }
    return false;
};

CR.toneLayer = function (layer, job) {
    var desc, clipped, bw, map, own;
    if (!layer.visible && !job.hidden) {
        job.skipped.push({ id: layer.id, reason: "hidden" });
        return;
    }
    if (layer.group_locked) {
        job.skipped.push({ id: layer.id, reason: "group-locked", detail: layer.group_locked });
        return;
    }
    if (layer.color_locked && !job.locked) {
        job.skipped.push({ id: layer.id, reason: "locked", detail: layer.lock });
        return;
    }
    desc = CR.layerById(layer.id);
    if (CR.coveredByOverlay(desc)) {
        job.skipped.push({ id: layer.id, reason: "overlaid" });
        return;
    }
    if (desc.hasKey(CR.c("Grup")) && desc.getBoolean(CR.c("Grup"))) {
        job.skipped.push({ id: layer.id, reason: "clipped" });
        return;
    }
    CR.selectLayer(layer.id);
    // The background has nothing below it, so its pair needs no clipping (and cannot have it).
    clipped = layer.ps_kind !== 12;
    // A layer can have its own map (job.tone.per): a photo turned gray gets a black-to-white one.
    own = job.tone.per ? job.tone.per[String(layer.id)] : null;
    bw = CR.makeAdjustment(job.tone.names[0], CR.s("blackAndWhite"), CR.blackAndWhite(job.tone.bw), clipped);
    map = CR.makeAdjustment(own ? own.name : job.tone.names[1], CR.c("GdMp"), CR.gradientMap(own ? own.stops : job.tone.stops), clipped);
    job.added.push({ of: layer.id, bw: bw, map: map });
};

CR.applyAll = function () {
    var job = CR.job, i, wanted = {};
    for (i = 0; i < job.before.layers.length; i++) {
        try {
            CR.applyLayer(job.before.layers[i], job);
        } catch (e) {
            job.errors.push({ id: job.before.layers[i].id, part: "layer", message: String(e.message || e) });
        }
    }
    if (!job.tone) {
        return;
    }
    for (i = 0; i < job.tone.layers.length; i++) {
        wanted[String(job.tone.layers[i])] = true;
    }
    for (i = 0; i < job.before.layers.length; i++) {
        if (wanted[String(job.before.layers[i].id)]) {
            try {
                CR.toneLayer(job.before.layers[i], job);
            } catch (e2) {
                job.errors.push({ id: job.before.layers[i].id, part: "tone layers", message: String(e2.message || e2) });
            }
        }
    }
};

CR.run(function (args) {
    var doc, before, key, map = {};
    if (CR.findOpen(args.path)) {
        throw CR.fail("already-open", "A file with the export's name is already open in Photoshop. Close it there and try again.");
    }
    for (key in args.map) {
        if (args.map.hasOwnProperty(key)) {
            map[String(key).toUpperCase()] = String(args.map[key]).toUpperCase();
        }
    }
    doc = CR.open(args.path);
    try {
        before = CR.manifest(doc);
        if (before.color_mode !== "RGB") {
            throw CR.fail("mode", "This document is in " + before.color_mode + " mode. Colorroom can only change colors in RGB documents for now, so nothing was changed.");
        }
        if (before.bit_depth === 32) {
            throw CR.fail("bits", "This document uses 32 bits per channel. Colorroom can only change 8 and 16 bit documents for now, so nothing was changed.");
        }
        CR.job = {
            map: map, parts: args.parts || null, tone: args.tone || null,
            hidden: args.hidden !== false, locked: args.locked === true, before: before,
            changes: [], skipped: [], errors: [], added: []
        };
        doc.suspendHistory("Colorroom colors", "CR.applyAll()");
        doc.save();
    } finally {
        doc.close(SaveOptions.DONOTSAVECHANGES);
    }
    return { before: before, changes: CR.job.changes, skipped: CR.job.skipped, errors: CR.job.errors, added: CR.job.added, saved: true };
});
