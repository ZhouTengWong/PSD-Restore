// PURE ASCII / ES3 / GENERATED TEMPLATE - CONFIG_PATH=__CONFIG_PATH__
// Default: build a project from build_plan.txt. The opt-in NATIVE_ENHANCE
// experiment uses a different plan and starts with a native PSD composition.
//
// Layer stack is back-to-front: every layers.add*() lands at index 1 (top),
// so L rows must be fed in REVERSE plan order to preserve PSD top-to-bottom order.
// W2-2: an L row may carry a 12th field = percent-encoded matte PNG path.
// When present, the fill footage layer is built FIRST, then the matte footage
// layer is added (also at index 1, i.e. immediately above the fill layer), and
// an ALPHA track matte is attached. The matte layer's eye is switched off but
// the matte still takes effect; its Position matches the fill layer, and its
// opacity / blending mode stay at AE defaults.
// W3 (rebuild/plan.py): L rows may carry fields 13..16 = kind|preserve_transparency|
// sx,sy,rot|collapse (kind: footage | precomp | adjustment). Extra row types, applied
// after all layers exist (keyed by comp_id + ":" + index_in_comp):
//   A|comp|idx|effect matchName|1=v;2=v          effect on an adjustment layer
//   F|comp|idx|fillOpacity=v                     layer-style blend options
//   S|comp|idx|style|inst|enabled|host|copy_name|k=v;...   AE Layer Style instance;
//      host=copy -> copy layer (same source, parented, Fill Opacity 0, opacity expr)
//   X|comp|idx|style|inst|enabled|copy_name|copy_blend|factor|Match~1=v^Match~...
//      effect-stack copy layer (plan B)
// Adding layer styles through menus is supported by the AE 27 build path.
// Other headless hosts can still use style groups already present on a layer.
// W4 (pass-through): G|comp|order|name|matte_png = hidden group-mask layer of a
// "distributed" pass-through group (see rebuild/plan.py). Each png becomes ONE footage
// item inside ONE mask comp (named like the G row) - the single place to edit/move the
// group mask. Every comp that needs it gets a hidden layer of that mask comp, and every
// non-collapsed layer of that comp is masked by it: shared ALPHA track matte, or - when
// the layer already has its own matte - a Set Matte effect on that own matte layer.
// (Set Matte reads the referenced layer's source and ignores its transform, so the
// mask comp is what makes a moved mask reach every user - W4 edit probe.)
// Set Matte references are re-verified by index before saving.
// Clip mattes: Z|comp|consumer_idx|source_idx|L|M|E[|outline_png] binds every PS
// clipping layer (consumer) to ONE base with setTrackMatte(base, ALPHA), AE 23.0+.
// L = the base layer itself; M = legacy mask-only footage; E = an outline footage
// whose alpha is base alpha x pixel mask (the real PS clipping outline). A matte
// source's own track matte is ignored by AE, so E must be a separate hidden layer.
// No precomp / copy / parent is added; the base keeps its original visibility.
// W4: an optional 2-field R row carries the percent-encoded reference PNG
// path. It is scanned separately from the C/L passes and imported as the
// locked topmost layer of comp 1, visible only when STRICT=1.
// @include-psd-layer-labels
var CFG = {};
var LINES = [];
var T0 = (new Date()).getTime();
var SAFE_QUIT = false, OWNED = false;

function tr(s) {
    try {
        var t = String(s), a = 0, b = t.length;
        while (a < b && (t.charCodeAt(a) === 32 || t.charCodeAt(a) === 9 ||
                         t.charCodeAt(a) === 10 || t.charCodeAt(a) === 13)) { a++; }
        while (b > a && (t.charCodeAt(b - 1) === 32 || t.charCodeAt(b - 1) === 9 ||
                         t.charCodeAt(b - 1) === 10 || t.charCodeAt(b - 1) === 13)) { b--; }
        return t.substring(a, b);
    } catch (e) { return String(s); }
}
function w(s) {
    LINES.push((((new Date()).getTime() - T0) / 1000).toFixed(1) + "s | " + String(s));
    var f = new File(cfg("LOG"));
    try { f.encoding = "UTF-8"; } catch (e0) { }
    try { if (f.open("w")) { f.write(LINES.join("\n")); f.close(); } } catch (e1) { }
}
function P(o, p, d) {
    try { var v = o[p]; if (v === null || v === undefined) { return d; } return v; }
    catch (e) { return d; }
}
function num(v, d) {
    try { if (v === null || v === undefined || isNaN(Number(v))) { return d; } return Number(v); }
    catch (e) { return d; }
}
function cfg(k) { return P(CFG, k, ""); }

function readCfg() {
    var out = {}, first = "";
    try {
        var me = new File($.fileName);
        if (me.open("r")) { first = me.readln(); me.close(); }
    } catch (e0) { first = ""; }
    var at = first.indexOf("CONFIG_PATH=");
    var boot = (at >= 0) ? tr(first.substring(at + 12)) : "";
    var bLine = "";
    try {
        var bf = new File(boot);
        if (bf.open("r")) { bLine = bf.readln(); bf.close(); }
    } catch (e1) { bLine = ""; }
    bLine = tr(bLine);
    var cfgPath = (bLine.indexOf("CONFIG_PATH=") === 0) ? tr(bLine.substring(12)) : boot;
    var f = new File(cfgPath), txt = "";
    try { if (f.open("r")) { txt = f.read(); f.close(); } } catch (e2) { txt = ""; }
    var arr = txt.split("\n");
    var DEC = "|PSD|AEP_IN|AEP_OUT|COMP|OUTBASE|LOG|TSV|MATTE|PLAN_PATH|MATTE_NAME|DISABLE_NAMES|IMPORT_AS|";
    for (var i = 0; i < arr.length; i++) {
        var ln = tr(arr[i]);
        if (ln.length === 0 || ln.charAt(0) === "#" || ln.indexOf("//") === 0) { continue; }
        var parts = ln.split("|"), sep = "|";
        if (parts.length < 2) { parts = ln.split("="); sep = "="; }
        if (parts.length < 2) { continue; }
        var k = tr(parts[0]), v = parts.slice(1).join(sep);
        if (k.length === 0 || k === "CONFIG_PATH") { continue; }
        if (DEC.indexOf("|" + k + "|") >= 0) { try { v = decodeURI(v); } catch (e3) { } }
        out[k] = v;
    }
    return out;
}

function readPlan(path) {
    var rows = [], f = new File(path), txt = "";
    try { if (f.open("r")) { txt = f.read(); f.close(); } } catch (e0) { return rows; }
    var arr = txt.split("\n");
    for (var i = 0; i < arr.length; i++) {
        var ln = tr(arr[i]);
        if (ln.length === 0) { continue; }
        rows.push(ln.split("|"));
    }
    return rows;
}
function dec(s) {
    try { return decodeURI(String(s)); } catch (e0) { return String(s); }
}
function blendFrom(s) {
    var v = String(s);
    var T = [["PASS_THROUGH", "NORMAL"], ["LINEAR_DODGE", "ADD"], ["LINEAR_BURN", "LINEAR_BURN"],
             ["COLOR_DODGE", "COLOR_DODGE"], ["COLOR_BURN", "COLOR_BURN"],
             ["LIGHTER_COLOR", "LIGHTER_COLOR"], ["DARKER_COLOR", "DARKER_COLOR"],
             ["SOFT_LIGHT", "SOFT_LIGHT"], ["HARD_LIGHT", "HARD_LIGHT"],
             ["VIVID_LIGHT", "VIVID_LIGHT"], ["LINEAR_LIGHT", "LINEAR_LIGHT"],
             ["PIN_LIGHT", "PIN_LIGHT"], ["HARD_MIX", "HARD_MIX"], ["NORMAL", "NORMAL"],
             ["DISSOLVE", "DISSOLVE"], ["DARKEN", "DARKEN"], ["MULTIPLY", "MULTIPLY"],
             ["LIGHTEN", "LIGHTEN"], ["SCREEN", "SCREEN"], ["OVERLAY", "OVERLAY"],
             ["DIFFERENCE", "DIFFERENCE"], ["EXCLUSION", "EXCLUSION"],
             ["SUBTRACT", "SUBTRACT"], ["DIVIDE", "DIVIDE"], ["SATURATION", "SATURATION"],
             ["LUMINOSITY", "LUMINOSITY"], ["HUE", "HUE"], ["COLOR", "COLOR"]];
    for (var t = 0; t < T.length; t++) {
        if (v.indexOf("." + T[t][0]) >= 0 || v === T[t][0]) {
            try { var bm = BlendingMode[T[t][1]]; if (bm !== undefined && bm !== null) { return bm; } } catch (eb) { }
        }
    }
    if (v.indexOf("NORMAL") >= 0) { return BlendingMode.NORMAL; }
    if (v.indexOf("PASS_THROUGH") >= 0) { return BlendingMode.NORMAL; }
    if (v.indexOf("COLOR_DODGE") >= 0) {
        try { return BlendingMode.COLOR_DODGE; } catch (e0) { }
    }
    if (v.indexOf("LINEAR_DODGE") >= 0) {
        try { return BlendingMode.ADD; } catch (e1) { }
    }
    if (v.indexOf("LIGHTER_COLOR") >= 0) {
        try { return BlendingMode.LIGHTER_COLOR; } catch (e2) { }
    }
    return null;
}
function setProp(layer, match, value) {
    try {
        var g = layer.property("ADBE Transform Group");
        if (!g) { return false; }
        var p = g.property(match);
        if (!p) { return false; }
        p.setValue(value);
        return true;
    } catch (e) { return false; }
}

function numList(s) {
    var p = String(s).split(","), out = [];
    for (var i = 0; i < p.length; i++) { out.push(Number(p[i])); }
    return out;
}
function parseVal(s) {
    var t = String(s);
    if (t.indexOf(",") >= 0) { return numList(t); }
    return Number(t);
}
function kvList(s) {
    var out = [], parts = String(s).split(";");
    for (var i = 0; i < parts.length; i++) {
        var at = parts[i].indexOf("=");
        if (at > 0) { out.push([parts[i].substring(0, at), parts[i].substring(at + 1)]); }
    }
    return out;
}
function setAny(prop, raw) {
    var v = parseVal(raw);
    try {
        if (prop.propertyValueType === PropertyValueType.COLOR && v.length === 3) { v = [v[0], v[1], v[2], 1]; }
    } catch (e0) { }
    prop.setValue(v);
}
// ---- W3: layer style commands for the validated AE 27 menu path ----
var STYLE_MENU = {
    dropShadow: ["\u6295\u5f71", "Drop Shadow", 9000], innerShadow: ["\u5185\u9634\u5f71", "Inner Shadow", 9001],
    outerGlow: ["\u5916\u53d1\u5149", "Outer Glow", 9002], innerGlow: ["\u5185\u53d1\u5149", "Inner Glow", 9003],
    bevelEmboss: ["\u659c\u9762\u548c\u6d6e\u96d5", "Bevel and Emboss", 9004], chromeFX: ["\u5149\u6cfd", "Satin", 9005],
    solidFill: ["\u989c\u8272\u53e0\u52a0", "Color Overlay", 9006], gradientFill: ["\u6e10\u53d8\u53e0\u52a0", "Gradient Overlay", 9007],
    frameFX: ["\u63cf\u8fb9", "Stroke", 9008]
};
var STYLE_IDS = null;
var MENU_COMMANDS = parseInt(app.version, 10) === 27;
// AVLayer.setTrackMatte() / trackMatteLayer: added in After Effects 23.0.
// Before 23.0 the legacy trackMatteType property can only use the layer
// directly above; shared, order-independent clip mattes must fail closed.
var HAS_TRACK_MATTE_API = parseFloat(app.version) >= 23;
function warmMenus(comp) {
    // In AE 24-26, command 2080 can terminate the -noui process.
    if (!MENU_COMMANDS || STYLE_IDS) { return; }
    try {
        comp.openInViewer();
        var z = comp.layers.addSolid([0, 0, 0], "__warm__", 4, 4, 1);
        for (var i = 1; i <= comp.numLayers; i++) { comp.layer(i).selected = false; }
        z.selected = true;
        app.executeCommand(2080);
        for (var k = comp.numLayers; k >= 1; k--) { if (comp.layer(k).name === "__warm__") { comp.layer(k).remove(); } }
    } catch (e0) { w("WARN warm-up failed " + String(e0)); }
    STYLE_IDS = {};
    for (var key in STYLE_MENU) {
        var id = 0;
        try { id = app.findMenuCommandId(STYLE_MENU[key][0]); } catch (e1) { id = 0; }
        if (!(id > 0)) { try { id = app.findMenuCommandId(STYLE_MENU[key][1]); } catch (e2) { id = 0; } }
        if (!(id > 0)) { id = STYLE_MENU[key][2]; }
        STYLE_IDS[key] = id;
    }
}
function styleGroup(layer, kind) {
    return layer.property("ADBE Layer Styles").property(kind + "/enabled");
}
function addStyle(layer, kind) {
    var g = styleGroup(layer, kind);
    if (g && g.enabled) { return g; }
    if (g && g.canSetEnabled) {
        g.enabled = true;
        return g;
    }
    if (!STYLE_IDS || !STYLE_IDS[kind]) { throw new Error("headless style creation unavailable: " + kind); }
    var comp = layer.containingComp;
    try { comp.openInViewer(); } catch (e0) { }
    for (var i = 1; i <= comp.numLayers; i++) { try { comp.layer(i).selected = false; } catch (e1) { } }
    layer.selected = true;
    app.executeCommand(STYLE_IDS[kind]);
    layer.selected = false;
    g = styleGroup(layer, kind);
    if (!g || !g.enabled) { throw new Error("style not added: " + kind); }
    return g;
}
function fillOpacityProp(layer) {
    return layer.property("ADBE Layer Styles").property("ADBE Blend Options Group")
        .property("ADBE Adv Blend Group").property("ADBE Layer Fill Opacity2");
}
function makeCopy(main, name, tail) {
    var comp = main.containingComp;
    var c = comp.layers.add(main.source);
    c.moveAfter(tail);
    try { c.name = name; } catch (e0) { }
    var tg = main.property("ADBE Transform Group"), cg = c.property("ADBE Transform Group");
    var props = ["ADBE Anchor Point", "ADBE Position", "ADBE Scale", "ADBE Rotate Z"];
    for (var i = 0; i < props.length; i++) {
        try { cg.property(props[i]).setValue(tg.property(props[i]).value); } catch (e1) { }
    }
    try { c.blendingMode = main.blendingMode; } catch (e2) { }
    try { c.preserveTransparency = main.preserveTransparency; } catch (e3) { }
    try { c.enabled = main.enabled; } catch (e4) { }
    c.parent = main;
    // W4: a copy of a matted layer (e.g. a distributed group mask) shares its matte.
    try { if (main.hasTrackMatte) { c.setTrackMatte(main.trackMatteLayer, main.trackMatteType); } } catch (e5) { }
    return c;
}
// Native import trial. The original footage layer holds the transforms and
// layer styles. Only its source changes. All style copies read the same comp.
function v3Points(raw) {
    var a = numList(raw), out = [];
    for (var i = 0; i < a.length; i += 2) { out.push([a[i], a[i+1]]); }
    return out;
}
function v3Geometry(group, row) {
    var paths = row[9] === "M" ? row[6].split("^") : ["1~"+row.slice(6,10).join("~")];
    var parts = [], i, j, count=0, x=0, y=0;
    for (i=0; i<paths.length; i++) {
        var f=paths[i].split("~"), op=Number(f[0]), sh=new Shape();
        if (op !== -1) { parts.push({op:op, paths:[]}); }
        var v=v3Points(f[1]);
        sh.vertices=v; sh.inTangents=v3Points(f[2]); sh.outTangents=v3Points(f[3]); sh.closed=f[4]==="1";
        for(j=0;j<v.length;j++){ x+=v[j][0]; y+=v[j][1]; count++; }
        parts[parts.length-1].paths.push(sh);
    }
    function addPath(g, shape) {
        g.addProperty("ADBE Vector Shape - Group").property("ADBE Vector Shape").setValue(shape);
    }
    function nested(g) {
        return g.addProperty("ADBE Vector Group").property("ADBE Vectors Group");
    }
    function merge(g,mode) {
        g.addProperty("ADBE Vector Filter - Merge").property("ADBE Vector Merge Type").setValue(mode);
    }
    // Consecutive unions share one operation. Subtraction uses the accumulated
    // top operand minus the following operands. Keep open strokes unmerged.
    function paint(g,end) {
        var k=end, op=parts[end].op;
        while(k>0 && parts[k-1].op===op){k--;}
        if(k>0){paint(nested(g),k-1);}
        for(var a=k;a<=end;a++){
            var list=parts[a].paths;
            var target=(list.length>1 && end>0)?nested(g):g;
            for(var t=0;t<list.length;t++){addPath(target,list[t]);}
            if(target!==g){merge(target,1);}
        }
        if(end>0){merge(g,op===2?3:2);}
    }
    if(row[10]){paint(group,parts.length-1);}
    else {
        for(i=0;i<parts.length;i++){
            for(j=0;j<parts[i].paths.length;j++){addPath(group,parts[i].paths[j]);}
        }
    }
    return [x/count,y/count];
}
function v3Shape(body, row, name) {
    var layer = body.layers.addShape();
    layer.name = name;
    var group = layer.property("ADBE Root Vectors Group");
    var pivot = v3Geometry(group,row);
    if (!setProp(layer, "ADBE Position", pivot) || !setProp(layer, "ADBE Anchor Point", pivot)) {
        throw new Error("shape registration failed");
    }
    // The stacking order of the shape paints follows the AE Contents panel.
    if (row[11]) {
        var s = numList(row[11]), stroke = group.addProperty("ADBE Vector Graphic - Stroke");
        stroke.property("ADBE Vector Stroke Color").setValue([s[0], s[1], s[2], 1]);
        stroke.property("ADBE Vector Stroke Opacity").setValue(s[3]);
        stroke.property("ADBE Vector Stroke Width").setValue(s[4]);
        stroke.property("ADBE Vector Stroke Line Join").setValue(s[5]);
        stroke.property("ADBE Vector Stroke Line Cap").setValue(s[6]);
        if (s[5] === 1) { stroke.property("ADBE Vector Stroke Miter Limit").setValue(s[7]); }
        if (s.length > 9) {
            var dashes=stroke.property("ADBE Vector Stroke Dashes");
            for (var d=9; d<s.length; d+=2) {
                var index=1+(d-9)/2;
                dashes.addProperty("ADBE Vector Stroke Dash "+index).setValue(s[d]);
                dashes.addProperty("ADBE Vector Stroke Gap "+index).setValue(s[d+1]);
            }
            if (s[8]>0) {
                // Match the spatial falloff of the PSD feather on stroke-only paths.
                var blur=layer.property("ADBE Effect Parade").addProperty("ADBE Gaussian Blur 2");
                blur.property(1).setValue(3.6*s[8]);
            }
        }
    }
    if (row[10]) {
        var f = numList(row[10]), fill = group.addProperty("ADBE Vector Graphic - Fill");
        fill.property("ADBE Vector Fill Color").setValue([f[0], f[1], f[2], 1]);
        fill.property("ADBE Vector Fill Opacity").setValue(f[3]);
        fill.property("ADBE Vector Fill Rule").setValue(2);
        if (f[4]>0) {
            layer.property("ADBE Effect Parade").addProperty("ADBE Gaussian Blur 2").property(1).setValue(3.6*f[4]);
        }
    }
    if (row[5] && row[5] !== "native") {
        layer.setTrackMatte(v3PixelMatte(body, row[5], name), TrackMatteType.ALPHA);
        if (!layer.hasTrackMatte) { throw new Error("no track matte"); }
    }
    return layer;
}
// Collect only footage imported for a matte. An ordinary layer PNG may
// have the same display name as a mask. Create no empty bins.
var MATTE_BIN = null;
function importMatteFootage(io) {
    var footage = app.project.importFile(io);
    if (!MATTE_BIN) { MATTE_BIN = app.project.items.addFolder("\u906e\u7f69 PNG"); }
    footage.parentFolder = MATTE_BIN;
    return footage;
}
// The standalone project has exactly one loose comp. This also identifies
// the master after an AEP import even if nested comps have the same name.
function organizeGeneratedComps(root) {
    var top = app.project.rootFolder, nested = [], folder, i, item;
    if (!(root instanceof CompItem)) { throw new Error("Missing master composition"); }
    if (root.parentFolder.id !== top.id) { root.parentFolder = top; }
    for (i = 1; i <= top.numItems; i++) {
        item = top.item(i);
        if (item instanceof CompItem && item.id !== root.id) { nested.push(item); }
    }
    if (!nested.length) { return; }
    folder = app.project.items.addFolder("\u5b50\u5408\u6210");
    for (i = 0; i < nested.length; i++) { nested[i].parentFolder = folder; }
}
function v3PixelMatte(comp, path, label) {
    var file = new File(decodeURIComponent(path));
    if (!file.exists) { throw new Error("matte missing"); }
    var footage = importMatteFootage(new ImportOptions(file));
    var matte = comp.layers.add(footage);
    matte.name = label + " \u00b7 \u8499\u7248";
    matte.enabled = false;
    return matte;
}
function v3FitQuarterTurn(text, original) {
    // The menu conversion can change the advance of a rotated label. Measure
    // the unstyled cropped PSD source, preserving sign for mirrored text.
    var tg=text.property("ADBE Transform Group");
    var angle=tg.property("ADBE Rotate Z").value;
    if(Math.abs(Math.abs(angle%180)-90)>0.01 || original.width<8 || original.height<32 ||
       original.width>=text.containingComp.width || original.height>=text.containingComp.height)return;
    var scale=tg.property("ADBE Scale"), v=scale.value, box=text.sourceRectAtTime(0,false);
    var fx=original.height/(box.width*Math.abs(v[0])/100);
    var fy=original.width/(box.height*Math.abs(v[1])/100);
    if(fx<0.65 || fx>1.5 || fy<0.65 || fy>1.5 || Math.abs(fx-1)<0.05)return;
    scale.setValue([v[0]*fx,v[1]*(Math.abs(fy-1)>0.08?fy:1)]);
    w("V3 FIT " + original.name + " " + fx + " " + fy);
}
// AE may insert above the current selection instead of at index 1. Never
// rewrite a pre-existing layer (especially the group above a track matte).
function v3CopyLayer(layer,c) {
    var known={}, added=[], i;
    for (i=1; i<=c.numLayers; i++) { known[c.layer(i).id]=true; }
    layer.copyToComp(c);
    for (i=1; i<=c.numLayers; i++) {
        if (!known[c.layer(i).id]) { added.push(c.layer(i)); }
    }
    if (added.length===1 && (layer instanceof TextLayer)===(added[0] instanceof TextLayer) &&
        (layer instanceof ShapeLayer)===(added[0] instanceof ShapeLayer)) { return added[0]; }
    for (i=0; i<added.length; i++) { added[i].remove(); }
    throw new Error("ambiguous layer copy");
}
function v3ApplyLayout(text, doc, r) {
    var tp=text.property("ADBE Text Properties").property("ADBE Text Document");
    var tg=text.property("ADBE Transform Group"), scale=tg.property("ADBE Scale"), pos=tg.property("ADBE Position");
    var v=scale.value, xy=pos.value, anchor=tg.property("ADBE Anchor Point").value;
    var name=decodeURIComponent(r[2]), mode=r[3], size=Number(r[4]), width=Number(r[5]), changed=false;
    try {
        var d=tp.value, rect=text.sourceRectAtTime(0,false), angle=tg.property("ADBE Rotate Z").value;
        if (!d.pointText || d.fauxBold || d.fauxItalic || d.tracking!==0 || d.allCaps!==(r[10]==="1") ||
            Math.abs(d.fontSize-size)>.02 || Math.abs(rect.width-width)>Math.max(2,width*.03) ||
            anchor[0] || anchor[1] || (angle && (mode!=="natural" || Math.abs(angle)!==90))) {
            throw new Error("metrics");
        }
        if (mode==="natural" || mode==="aligned") {
            var fonts=app.fonts.getFontsByPostScriptName(name);
            if (fonts.length!==1 || fonts[0].isSubstitute) { throw new Error("ambiguous font"); }
            d.fontObject=fonts[0];
        }
        if (mode!=="natural") {
            var track=r[11].split(",");
            if ((mode!=="aligned" && (mode!=="spacing" || name!==doc.font)) ||
                track.length!==d.text.length) { throw new Error("tracking"); }
            for (var k=0;k<track.length;k++) {
                if (Number(track[k])) { d.characterRange(k,k+1).tracking=Number(track[k]); }
            }
        }
        changed=true;
        tp.setValue(d);
        var read=tp.value;
        if (read.text!==doc.text || read.font!==name || read.fontObject.isSubstitute ||
            new File(read.fontLocation).fsName.toLowerCase()!==new File(decodeURIComponent(r[12])).fsName.toLowerCase()) {
            throw new Error("font readback");
        }
        if (mode!=="natural") {
            scale.setValue([(v[0]<0?-1:1)*Number(r[6])*100/size,Number(r[7])*100/size]);
        }
        pos.setValue([Number(r[8]),Number(r[9])]);
        w("V3 TYPEFACE "+r[1]+" "+mode+" "+name);
        return true;
    } catch (err) {
        if (changed) { tp.setValue(doc); scale.setValue(v); pos.setValue(xy); }
        w("V3 TYPEFACE "+r[1]+" retained "+doc.font+" "+String(err));
        return false;
    }
}
function v3Text(body, row, original, bounds, layout) {
    if (!MENU_COMMANDS) { throw new Error("headless text conversion unavailable"); }
    var expected = decodeURIComponent(row[7]);
    original.copyToComp(body);
    body.openInViewer();
    body.layer(1).selected = true;
    app.executeCommand(3799); // Convert to Editable Text. Check the result even on success.
    var text = body.layer(1);
    if (!(text instanceof TextLayer)) { throw new Error("AE did not convert text"); }
    var doc = text.property("ADBE Text Properties").property("ADBE Text Document").value;
    if (doc.text !== decodeURIComponent(row[6]) || doc.font !== expected) {
        throw new Error("converted text or font changed");
    }
    if (doc.fontObject.isSubstitute) {
        // Keep the Adobe source visible and manually convertible. The paired
        // text layer is opt-in so a font substitution cannot change the frame.
        var alt=v3CopyLayer(text,original.containingComp);
        alt.enabled=false;
        alt.name=original.name+" \u00b7 \u53ef\u7f16\u8f91 (\u7f3a "+expected+")";
        alt.moveBefore(original);
        return null;
    }
    text.name = original.name;
    text.enabled = true;
    text.blendingMode = BlendingMode.NORMAL;
    text.preserveTransparency = false;
    if (!setProp(text, "ADBE Opacity", 100)) { throw new Error("cannot reset inner opacity"); }
    var styles = text.property("ADBE Layer Styles");
    if (styles.enabled) { styles.enabled = false; }
    var calibrated=layout && v3ApplyLayout(text,doc,layout);
    if (!calibrated && !row[5] && doc.pointText && !/[\r\n]/.test(doc.text)) {
        v3FitQuarterTurn(text,original);
        if (bounds) { v3FitTextBox(text,bounds); }
    }
    if (row[5]) {
        text.setTrackMatte(v3PixelMatte(body, row[5], text.name), TrackMatteType.ALPHA);
        if (!text.hasTrackMatte) { throw new Error("no text track matte"); }
    }
    return text;
}
function v3FitTextBox(text,b) {
    // Single-line point text can change metrics after the Adobe conversion.
    // Use the source ink box only for a substantial, unrotated mismatch.
    var tg=text.property("ADBE Transform Group"),s=tg.property("ADBE Scale"),v=s.value;
    var r=text.sourceRectAtTime(0,false),a=tg.property("ADBE Anchor Point").value;
    if (tg.property("ADBE Rotate Z").value!==0 || v[0]===0 || v[1]<=0 ||
        r.width<8 || r.height<5 || b[4]-b[2]<12 || b[5]-b[3]<6) { return; }
    var sx=(b[4]-b[2])/r.width, sy=(b[5]-b[3])/r.height;
    var dx=sx*100/Math.abs(v[0]),dy=sy*100/v[1];
    // A small raster/outline discrepancy is normal. Outside the existing
    // Dodge correction, require a clear metrics mismatch on both axes.
    if (b[6]==="point" && (Math.abs(dx-1)<0.12 || Math.abs(dy-1)<0.05 ||
        Math.abs(r.width*Math.abs(v[0])/100-(b[4]-b[2]))<6)) { return; }
    if (dx<0.6 || dx>1.5 || dy<0.6 || dy>1.5 ||
        (Math.abs(dx-1)<0.06 && Math.abs(dy-1)<0.08)) { return; }
    if (v[0]<0) { sx=-sx; }
    s.setValue([100*sx,100*sy]);
    tg.property("ADBE Position").setValue([Number(b[sx<0?4:2])+(a[0]-r.left)*sx,Number(b[3])+(a[1]-r.top)*sy]);
    w("V3 TEXTBOX "+b[1]+" "+dx+" "+dy);
}
function v3Host(layer, row) {
    if (row[4] !== "1") { return layer; }
    var clip = layer.containingComp, parents = clip.usedIn, found = null;
    if (parents.length !== 1 || layer.index !== clip.numLayers) { return null; }
    for (var i = 1; i <= parents[0].numLayers; i++) {
        var p = parents[0].layer(i);
        if (p.source === clip && p.name === layer.name) {
            if (found) { return null; }
            found = p;
        }
    }
    return found;
}
function v3Styles(host, rows) {
    var tail = host;
    for (var i = 0; i < rows.length; i++) {
        var r = rows[i], target = host, kind = r[2];
        if (r[5] === "copy") {
            target = makeCopy(host, host.name + " \u00b7 \u6295\u5f71" + r[3], tail);
            tail = target;
        } else if (styleGroup(host, kind).canSetEnabled) {
            // Keep Adobe's own imported parameters, including opaque data.
            if (styleGroup(host, kind).enabled !== (r[4] === "1")) {
                throw new Error("native style state mismatch: " + kind);
            }
            continue;
        }
        var g = addStyle(target, kind), values = kvList(r[7]);
        for (var k = 0; k < values.length; k++) {
            setAny(g.property(kind + "/" + values[k][0]), values[k][1]);
        }
        if (target !== host) {
            fillOpacityProp(target).setValue(0);
            target.property("ADBE Transform Group").property("ADBE Opacity").expression =
                "thisLayer.parent.enabled ? thisLayer.parent.transform.opacity : 0";
        }
        if (r[4] !== "1") { g.enabled = false; }
    }
}
function v3CanIsolate(c) {
    // Only pass-through groups with ordinary children can be isolated. Preserve
    // the backdrop for non-normal layers and adjustments that affect the image.
    for (var i = 1; i <= c.numLayers; i++) {
        var l = c.layer(i);
        if (l.blendingMode !== BlendingMode.NORMAL) { return false; }
        if (l.adjustmentLayer) {
            var fx = l.property("ADBE Effect Parade");
            if (fx.numProperties !== 1 || fx.property(1).matchName !== "ADBE Brightness & Contrast 2" ||
                fx.property(1).property(1).value !== 0 || fx.property(1).property(2).value !== 0) { return false; }
        }
        if (l.source instanceof CompItem && l.collapseTransformation && !v3CanIsolate(l.source)) { return false; }
    }
    return true;
}
function v3OpacityGuards(host) {
    var c = host.containingComp, guards = [];
    while (c.usedIn.length) {
        var parents = c.usedIn, link = null;
        if (parents.length !== 1) { return null; }
        var p = parents[0];
        for (var j = 1; j <= p.numLayers; j++) {
            if (p.layer(j).source !== c) { continue; }
            if (link) { return null; }
            link = p.layer(j);
        }
        if (!link || !link.collapseTransformation) { break; }
        if (link.property("ADBE Transform Group").property("ADBE Opacity").value < 100) {
            if (!v3CanIsolate(c)) { return null; }
            guards.push(link);
        }
        c = p;
    }
    return guards;
}
function v3Upgrade(layer, row, styles, folder, placements, bounds, stripe, layout) {
    var name = decodeURIComponent(row[2]), id = row[1], c = layer.containingComp;
    if (row[3] === "type" && !MENU_COMMANDS) {
        w("V3 KEEP " + id + " headless text conversion unavailable"); return;
    }
    var host = v3Host(layer, row);
    var registered=layer.width===c.width && layer.height===c.height;
    if (row[5]==="native") {
        var tr=layer.property("ADBE Transform Group"), a=tr.property("ADBE Anchor Point").value;
        var p=tr.property("ADBE Position").value;
        registered=layer.width>=c.width && layer.height>=c.height && p[0]===a[0] && p[1]===a[1];
    }
    if (row[5]==="native" && (host!==layer || !registered)) {
        w("V3 KEEP " + id + " pattern mask registration"); return;
    }
    if (!host || layer.parent || layer.hasTrackMatte || layer.adjustmentLayer || layer.threeDLayer ||
        layer.property("ADBE Effect Parade").numProperties || layer.locked) {
        w("V3 KEEP " + id + " unsupported native structure"); return;
    }
    var tg = layer.property("ADBE Transform Group"), pos = tg.property("ADBE Position").value;
    if (row.length >= 14) {
        // A zero-fill PSD shape can be visible solely through its layer styles.
        // AE may have omitted the only style (e.g. Stroke). Restore the
        // style first, then apply Fill independently of the layer opacity.
        if (Math.abs(tg.property("ADBE Opacity").value - Number(row[13]) * 100 / 255) > 0.51) {
            w("V3 KEEP " + id + " native opacity " + tg.property("ADBE Opacity").value); return;
        }
    }
    var scale = tg.property("ADBE Scale").value;
    if (scale[0] !== 100 || scale[1] !== 100 || tg.property("ADBE Rotate Z").value !== 0) {
        w("V3 KEEP " + id + " native transform"); return;
    }
    var useBands=false;
    for (var i = 0; i < styles.length; i++) {
        var r = styles[i], g = styleGroup(host, r[2]);
        if (r[6] === "1" && !g.canSetEnabled) {
            if (stripe && r[2]==="patternFill" && host===layer) {
                styles=styles.slice(0,i).concat(styles.slice(i+1));
                useBands=true; i--; continue;
            }
            w("V3 KEEP " + id + " cannot transfer " + r[2]); return;
        }
        if (!MENU_COMMANDS) {
            if (r[5] === "copy" || !g.canSetEnabled) {
                w("V3 KEEP " + id + " headless style creation unavailable: " + r[2]); return;
            }
            if (g.enabled !== (r[4] === "1")) {
                w("V3 KEEP " + id + " imported style switch: " + r[2]); return;
            }
            if (r[2] === "patternFill" && r[8] && !styleGroup(host,"solidFill").canSetEnabled) {
                w("V3 KEEP " + id + " headless style creation unavailable: solidFill"); return;
            }
        }
    }
    var guards = styles.length ? v3OpacityGuards(host) : [];
    if (!guards) { w("V3 KEEP " + id + " backdrop or ambiguous parent"); return; }
    var body = app.project.items.addComp(name + " \u00b7 \u5185\u5bb9", c.width, c.height,
                                         c.pixelAspect, c.duration, c.frameRate);
    body.parentFolder = folder;
    try {
        if (row[3] === "type") {
            if (!v3Text(body, row, layer, bounds, layout)) {
                body.remove();
                w("V3 PAIR " + id + " " + name + " " + decodeURIComponent(row[7]));
                return;
            }
        }
        else {
            v3Shape(body, row, name);
            if (useBands) { v3Bands(body,stripe); }
        }
    } catch (err) {
        w("V3 KEEP " + id + " " + String(err) + " at " + err.line);
        body.remove();
        return;
    }
    if (row[3] === "shape" && styles.length===1 && styles[0][2]==="patternFill" &&
        host===layer && registered) {
        // Photoshop pattern data is opaque to the AE scripting API. Replacing
        // the native source can erase its tile even when the style reads enabled.
        var outline=c.layers.add(body);
        outline.name=name+" \u00b7 \u8f6e\u5ed3";
        outline.moveBefore(layer);
        layer.setTrackMatte(outline,TrackMatteType.ALPHA);
        outline.enabled=false;
        placements.push({holder:outline, body:body, row:row, consumer:layer});
        w("V3 OUTLINE " + id + " " + name);
        return;
    }
    // The imported vector mask, when present, represents the very path now
    // painted by the ShapeLayer. Applying it twice would clip the stroke.
    var masks = layer.property("ADBE Mask Parade");
    for (var m = masks.numProperties; m > 0; m--) { masks.property(m).remove(); }
    layer.replaceSource(body, false);
    layer.name = name;
    if (!setProp(layer, "ADBE Anchor Point", [pos[0], pos[1]]) ||
        !setProp(layer, "ADBE Position", [pos[0], pos[1]])) { throw new Error("source registration failed"); }
    for (var t = 0; t < guards.length; t++) {
        guards[t].collapseTransformation = false;
        w("V3 GROUP " + guards[t].name + " id=" + guards[t].id + " keep group opacity");
    }
    v3Styles(host, styles);
    for (i=0; i<styles.length; i++) {
        var paint=styles[i];
        if (MENU_COMMANDS && paint[2]==="patternFill" && paint[8] && !styleGroup(host,"solidFill").canSetEnabled) {
            var avg=numList(paint[8]), overlay=addStyle(host,"solidFill");
            overlay.property("solidFill/color").setValue([avg[0],avg[1],avg[2],1]);
            overlay.property("solidFill/mode2").setValue(16); // Overlay
            overlay.property("solidFill/opacity").setValue(avg[3]);
            styleGroup(host,"patternFill").enabled=false;
            w("V3 SUBPIXEL "+id+" "+avg[3]);
        }
    }
    if (row.length >= 14) {
        var blend = host.property("ADBE Layer Styles");
        if (styles.length && !blend.enabled) { blend.enabled = true; }
        if (blend.enabled) { fillOpacityProp(host).setValue(Number(row[12]) * 100 / 255); }
        else { setProp(body.layer(body.numLayers), "ADBE Opacity", Number(row[12]) * 100 / 255); }
    }
    placements.push({holder:layer, body:body, row:row, styles:styles});
    w("V3 EDIT " + id + " " + row[3] + " " + name);
}

// Stage conversion in isolation, then place the native layer at the original
// stack position. Only process our own bodies, never imported PSD groups.
function v3CopyStyleValues(src, dst) {
    for (var i=1; i<=src.numProperties; i++) {
        var a=src.property(i), b=dst.property(a.matchName);
        if (!b) { throw new Error("missing "+a.matchName); }
        if (a.propertyType!==PropertyType.PROPERTY) { v3CopyStyleValues(a,b); continue; }
        if (a.numKeys || a.expressionEnabled) { throw new Error("animated style"); }
        // A solid glow does not use the opaque gradient data.
        if (/^(outerGlow|innerGlow)\/gradient$/.test(a.matchName) &&
            src.property(a.matchName.split("/")[0]+"/AEColorChoice").value===1) { continue; }
        if (a.propertyValueType!==PropertyValueType.OneD && a.propertyValueType!==PropertyValueType.COLOR) {
            throw new Error("opaque "+a.matchName);
        }
        if (String(a.value)!==String(b.value)) { b.setValue(a.value); }
        if (String(a.value)!==String(b.value)) { throw new Error("changed "+a.matchName); }
    }
}
function v3PlaceStyles(holder, nativeLayer) {
    var from=holder.property("ADBE Layer Styles"), to=nativeLayer.property("ADBE Layer Styles");
    var i,g,kind,h;
    for (i=1; i<=from.numProperties; i++) {
        g=from.property(i);
        if (!/\/enabled$/.test(g.matchName) || !g.canSetEnabled) { continue; }
        kind=g.matchName.split("/")[0];
        if (!STYLE_MENU[kind] || kind==="gradientFill") { throw new Error("opaque "+kind); }
        h=styleGroup(nativeLayer,kind);
        if (!h.canSetEnabled) { h=addStyle(nativeLayer,kind); }
        v3CopyStyleValues(g,h);
        if (h.enabled!==g.enabled) { h.enabled=g.enabled; }
        if (h.enabled!==g.enabled || !h.canSetEnabled) { throw new Error("style switch "+kind); }
    }
    to=nativeLayer.property("ADBE Layer Styles");
    if (from.enabled && !to.canSetEnabled) {
        // AE can import an empty styles group just to carry Fill Opacity.
        if (fillOpacityProp(holder).value!==100) { addStyle(nativeLayer,"frameFX").enabled=false; }
        else {
            // A source can carry non-default blend options without a visible
            // effect. Keep the original if AE cannot reproduce these values.
            v3CopyStyleValues(from.property("ADBE Blend Options Group"),to.property("ADBE Blend Options Group"));
            return;
        }
    }
    if (to.enabled!==from.enabled) { to.enabled=from.enabled; }
    if (from.enabled || (from.canSetEnabled && to.canSetEnabled)) {
        v3CopyStyleValues(from.property("ADBE Blend Options Group"),to.property("ADBE Blend Options Group"));
    }
}
function v3PlaceNative(entry) {
    var old=entry.holder, body=entry.body, c=old.containingComp, i, l;
    for (i=0; entry.styles && i<entry.styles.length; i++) {
        if (entry.styles[i][6]==="1") { return "source style "+entry.styles[i][2]; }
    }
    if (body.usedIn.length!==1 || old.source!==body || old.parent || old.locked ||
        old.collapseTransformation || old.threeDLayer || old.adjustmentLayer ||
        old.property("ADBE Mask Parade").numProperties || old.timeRemapEnabled ||
        old.startTime!==0 || old.stretch!==100) { return "shared or transformed"; }
    for (i=1; i<=c.numLayers; i++) {
        l=c.layer(i);
        if (l!==old && (l.source===body || l.parent===old)) { return "linked copies"; }
        if (l.hasTrackMatte && l.trackMatteLayer===old && l!==entry.consumer) { return "shared matte"; }
    }
    var tr=old.property("ADBE Transform Group"), p=tr.property("ADBE Position").value;
    var a=tr.property("ADBE Anchor Point").value, scale=tr.property("ADBE Scale").value;
    if (Math.abs(p[0]-a[0])>0.00001 || Math.abs(p[1]-a[1])>0.00001 ||
        Math.abs(scale[0]-100)>0.00001 || Math.abs(scale[1]-100)>0.00001 ||
        Math.abs(tr.property("ADBE Rotate Z").value)>0.00001) {
        return "nonidentity placement "+p+" / "+a+" scale "+scale+" rotation "+tr.property("ADBE Rotate Z").value;
    }
    var inner=body.layer(body.numLayers), mask=inner.trackMatteLayer;
    if (!(inner instanceof TextLayer || inner instanceof ShapeLayer) || inner.parent ||
        (body.numLayers!==1 && !(body.numLayers===2 && mask===body.layer(1) && !old.hasTrackMatte))) {
        return "composite content";
    }
    var fx=old.property("ADBE Effect Parade");
    if (fx.numProperties && !(fx.numProperties===1 && fx.property(1).matchName==="ADBE Fill" &&
        fx.property(1).name==="\u7ec4\u586b\u5145\u5f3a\u5ea6")) { return "outer effects"; }
    var target=null, matte=null;
    try {
        target=v3CopyLayer(inner,c);
        target.moveBefore(old);
        target.name=old.name;
        target.label=old.label;
        target.enabled=old.enabled;
        target.shy=old.shy;
        target.blendingMode=old.blendingMode;
        target.preserveTransparency=old.preserveTransparency;
        target.inPoint=old.inPoint;
        target.outPoint=old.outPoint;
        var op=target.property("ADBE Transform Group").property("ADBE Opacity");
        op.setValue(op.value*tr.property("ADBE Opacity").value/100);
        v3PlaceStyles(old,target);
        if (fx.numProperties) { v3DodgeFill(target,1-v3FillMix(fx.property(1)).value/100); }
        if (mask) {
            matte=v3CopyLayer(mask,c);
            matte.moveBefore(target);
            target.setTrackMatte(matte,inner.trackMatteType);
            matte.enabled=false;
        } else if (old.hasTrackMatte) {
            target.setTrackMatte(old.trackMatteLayer,old.trackMatteType);
        }
        if (entry.consumer) {
            entry.consumer.setTrackMatte(target,TrackMatteType.ALPHA);
            target.enabled=false;
        }
    } catch (err) {
        if (entry.consumer && entry.consumer.trackMatteLayer!==old) {
            entry.consumer.setTrackMatte(old,TrackMatteType.ALPHA);
        }
        if (target) { target.remove(); }
        if (matte) { matte.remove(); }
        return String(err)+" at "+err.line;
    }
    old.remove();
    if (!body.usedIn.length) { body.remove(); }
    return "";
}
// AE can omit an adjustment clipped to a whole PSD group. Correct only a
// uniquely identified group with no existing adjustment layer or effects.
function v3GroupAdjustment(row) {
    var name = decodeURIComponent(row[2]), group = decodeURIComponent(row[3]);
    var target = null, i, j, item, l, fx;
    for (i = 1; i <= app.project.numItems; i++) {
        item = app.project.item(i);
        if (!(item instanceof CompItem)) { continue; }
        for (j = 1; j <= item.numLayers; j++) {
            l = item.layer(j);
            if (l.name === name) { w("V3 KEEP " + row[1] + " imported adjustment"); return; }
            if (l.name === group && l.source instanceof CompItem && l.source.name === group) {
                if (target) { w("V3 KEEP " + row[1] + " ambiguous group"); return; }
                target = l;
            }
        }
    }
    if (!target || target.locked || target.hasTrackMatte || target.adjustmentLayer ||
        target.blendingMode !== BlendingMode.NORMAL ||
        target.property("ADBE Effect Parade").numProperties ||
        (target.collapseTransformation && !v3CanIsolate(target.source))) {
        w("V3 KEEP " + row[1] + " unsupported group structure"); return;
    }
    var collapsed = target.collapseTransformation;
    try {
        if (collapsed) { target.collapseTransformation = false; }
        fx = target.property("ADBE Effect Parade").addProperty(row[4]);
        var kv = kvList(row[5]);
        for (i = 0; i < kv.length; i++) {
            var p = fx.property(Number(kv[i][0]));
            setAny(p, kv[i][1]);
            if (Math.abs(p.value - Number(kv[i][1])) > 0.01) { throw new Error("effect readback"); }
        }
        fx.name = name;
        w("V3 REPAIR " + row[1] + " " + name + " on " + group);
    } catch (err) {
        if (fx) { fx.remove(); }
        if (collapsed) { target.collapseTransformation = true; }
        w("V3 KEEP " + row[1] + " " + String(err));
    }
}
function v3RestoreFill(layer, r) {
    if (layer.locked || layer.adjustmentLayer || layer.hasTrackMatte) { return; }
    var op = layer.property("ADBE Transform Group").property("ADBE Opacity");
    var expected = Number(r[4]) * 100 / 255, fill = Number(r[3]) * 100 / 255;
    if (Math.abs(op.value - expected) > 0.51) { return; }
    var styles = layer.property("ADBE Layer Styles"), prop, wanted;
    if (styles.enabled) {
        prop = fillOpacityProp(layer);
        wanted = fill;
    } else { return; }
    if (!prop || Math.abs(prop.value - wanted) < 0.51) { return; }
    var before = prop.value;
    prop.setValue(wanted);
    w("V3 FILL " + r[1] + " " + before + " -> " + prop.value);
}
function v3Resolve(root, row, psd) {
    var c=root, hit;
    var start=2;
    if (row[0]==="L") { start=9; }
    else if (row[0]==="U") { start=4; }
    else if (row[0]==="H" || row[0]==="M") { start=5; }
    for(var i=start;i<row.length;i++){
        var part=row[i].split(","),name=decodeURIComponent(part[2]), found=[];
        if(!(c instanceof CompItem)){return null;}
        for(var j=1;j<=c.numLayers;j++){if(c.layer(j).name===name){found.push(c.layer(j));}}
        if(found.length!==Number(part[1])){return null;}
        hit=found[Number(part[0])]; c=hit.source;
    }
    if(row[0]==="K") { return hit; }
    if(row[0]==="U" || row[0]==="M" || (row[0]==="H" && row[2]==="group")){return c instanceof CompItem?hit:null;}
    return (c instanceof FootageItem && c.file && c.file.fsName===psd.fsName) ? hit : null;
}
function v3HostStyles(host,row,styles) {
    if (!host || host.locked || host.parent || host.hasTrackMatte || host.adjustmentLayer ||
        host.threeDLayer || host.property("ADBE Effect Parade").numProperties ||
        Math.abs(host.property("ADBE Transform Group").property("ADBE Opacity").value-Number(row[4])*100/255)>0.51) {
        w("V3 KEEP "+row[1]+" unmatched style host"); return;
    }
    var pass=host.collapseTransformation, rows=[],added=0;
    for (var i=0; i<styles.length; i++) {
        var s=styles[i].slice(0);
        if (pass && s[2]!=="dropShadow") { w("V3 KEEP "+row[1]+" pass-through style"); return; }
        if (pass && Number(row[3])!==255) { w("V3 KEEP "+row[1]+" pass-through fill"); return; }
        if (s[5]==="main" && styleGroup(host,s[2]).canSetEnabled) {
            if (styleGroup(host,s[2]).enabled!==(s[4]==="1")) {
                w("V3 KEEP "+row[1]+" imported style switch"); return;
            }
        } else {
            if (!MENU_COMMANDS) {
                w("V3 KEEP " + row[1] + " headless style creation unavailable: " + s[2]); return;
            }
            // Leave pass-through blending on the original. Only the shadow
            // copies get isolated, with their fill set to zero.
            if (pass) { s[5]="copy"; }
            added++;
        }
        rows.push(s);
    }
    if (!added) { return; }
    v3Styles(host,rows);
    if (!pass) { fillOpacityProp(host).setValue(Number(row[3])*100/255); }
    w("V3 HOSTSTYLE "+row[1]+" "+added+" "+host.name);
}
function v3FillMix(fx) {
    // Fill-0007 is All Masks. Fill-0005 changes alpha. Neither mixes the
    // original RGB with the result of the effect.
    return fx.property("ADBE Effect Built In Params").property("ADBE Effect Mask Opacity");
}
function v3DodgeFill(l, fraction) {
    // Black mixed into source RGB leaves alpha unchanged. AE then applies
    // Dodge to that result, matching PS Fill rather than layer Opacity.
    var fx=l.property("ADBE Effect Parade").addProperty("ADBE Fill");
    fx.name="\u7ec4\u586b\u5145\u5f3a\u5ea6";
    fx.property("ADBE Fill-0002").setValue([0,0,0,1]);
    var mix=v3FillMix(fx);
    mix.setValue(100*(1-fraction));
    if (Math.abs(mix.value-100*(1-fraction))>0.001) { throw new Error("Dodge fill readback"); }
}
// Import loses some user masks on pass-through folders. In an ordinary
// group apply coverage once to the composited result, including overlaps.
// Keep backdrop-dependent blends live. A nested pass-through branch can
// share its existing common matte instead of masking every text layer.
function v3GroupMask(root,r) {
    var host=v3Resolve(root,r,null), i,j,t,c,shared,targets=[],nested=[];
    function clean(l) {
        return !l.locked && !l.parent && !l.threeDLayer && !l.hasTrackMatte &&
            !l.adjustmentLayer && !l.property("ADBE Mask Parade").numProperties;
    }
    if (!host || !clean(host) ||
        host.blendingMode!==BlendingMode.NORMAL || host.property("ADBE Effect Parade").numProperties ||
        host.source.usedIn.length!==1 || host.source.width!==root.width || host.source.height!==root.height) {
        return false;
    }
    var opacity=host.property("ADBE Transform Group").property("ADBE Opacity").value;
    if (Math.abs(opacity-100*Number(r[4])/255)>0.51) { return false; }
    c=host.source;
    if (!host.collapseTransformation || v3CanIsolate(c)) {
        var outer=v3PixelMatte(host.containingComp,r[3],host.name);
        outer.moveBefore(host);
        host.collapseTransformation=false;
        host.setTrackMatte(outer,TrackMatteType.ALPHA);
        return true;
    }
    if (Number(r[4])!==255) { return false; }
    // The soft mask must not be multiplied separately into overlapping
    // glyphs. Only split across already composited groups with one shared
    // mask per collapsed branch and a single backdrop blend.
    for (i=1;i<=c.numLayers;i++) {
        t=c.layer(i);
        if (!(t.source instanceof CompItem) || !clean(t) ||
            t.source.width!==root.width || t.source.height!==root.height ||
            t.source.usedIn.length!==1) { return false; }
        if (!t.collapseTransformation) {
            if (t.blendingMode!==BlendingMode.COLOR_DODGE) { return false; }
            targets.push(t);
            continue;
        }
        shared=null;
        for (j=1;j<=t.source.numLayers;j++) {
            var ch=t.source.layer(j);
            if (!ch.enabled) { continue; }
            if (!ch.hasTrackMatte || ch.trackMatteType!==TrackMatteType.ALPHA ||
                (shared && shared!==ch.trackMatteLayer)) { return false; }
            shared=ch.trackMatteLayer;
        }
        if (!shared || !clean(shared) || shared.enabled || !(shared.source instanceof FootageItem)) { return false; }
        nested.push(shared);
    }
    if (targets.length!==1 || nested.length!==1) { return false; }
    var m=v3PixelMatte(c,r[3],host.name);
    targets[0].setTrackMatte(m,TrackMatteType.ALPHA);
    var sub=nested[0].containingComp.layers.add(m.source);
    sub.enabled=false;
    sub.name=m.name;
    nested[0].setTrackMatte(sub,TrackMatteType.ALPHA);
    return true;
}
function v3GroupFill(root,r) {
    var l=v3Resolve(root,r,null), frac=Number(r[2])/255;
    if(!l || l.locked || l.hasTrackMatte || l.property("ADBE Effect Parade").numProperties ||
        l.source.usedIn.length!==1 || l.source.width!==root.width || l.source.height!==root.height){return;}
    if(!r[3]){
        if(l.blendingMode!==BlendingMode.COLOR_DODGE || l.collapseTransformation)return;
        v3DodgeFill(l,frac);
    }else{
        var c=l.source,k,targets=[];
        if(!l.collapseTransformation || l.blendingMode!==BlendingMode.NORMAL)return;
        for(k=1;k<=c.numLayers;k++){
            var t=c.layer(k);
            if(t.hasTrackMatte || t.locked || t.adjustmentLayer || t.threeDLayer ||
               (t.blendingMode!==BlendingMode.NORMAL && t.blendingMode!==BlendingMode.COLOR_DODGE))return;
            targets.push(t);
        }
        var m=v3PixelMatte(c,r[3],l.name);
        for(k=0;k<targets.length;k++){
            t=targets[k];t.setTrackMatte(m,TrackMatteType.ALPHA);
            if(t.blendingMode===BlendingMode.COLOR_DODGE){v3DodgeFill(t,frac);}
            else{var op=t.property("ADBE Transform Group").property("ADBE Opacity");op.setValue(op.value*frac);}
        }
        m.enabled=false;
    }
    w("V3 GROUPFILL "+r[1]+" "+l.name);
}
// Tile dimensions are part of CC RepeTile's sampling grid. Find the
// smallest seamless whole-pixel period; clear padding belongs on its host.
var V3_TILES = {};
function v3Bands(body,row) {
    // A repeating strip tile needs no bitmap. The opaque bands share one
    // transform, one fill and one repeater, clipped to the shape below.
    var a=numList(row[2]), pitch=a[0], angle=a[1]*Math.PI/180;
    var span=Math.ceil(Math.sqrt(body.width*body.width+body.height*body.height))+4;
    var dx=body.width/2-a[2],dy=body.height/2-a[3];
    var phase=(-dx*Math.sin(angle)+dy*Math.cos(angle))%pitch;
    var count=Math.ceil(span/pitch)+4, start=-Math.floor(count/2)*pitch-phase;
    if (count>10000) { throw new Error("too many pattern repeats"); }
    var l=body.layers.addShape(),g=l.property("ADBE Root Vectors Group");
    l.name="\u6761\u7eb9";
    setProp(l,"ADBE Position",[body.width/2,body.height/2]);
    setProp(l,"ADBE Rotate Z",a[1]);
    for(var i=5;i<a.length;i+=2){
        var band=g.addProperty("ADBE Vector Shape - Rect");
        band.property("ADBE Vector Rect Size").setValue([span,a[i+1]]);
        band.property("ADBE Vector Rect Position").setValue([0,start+a[i]+a[i+1]/2]);
    }
    var f=g.addProperty("ADBE Vector Graphic - Fill"), v=a[4]/100;
    f.property("ADBE Vector Fill Color").setValue([v,v,v,1]);
    var rep=g.addProperty("ADBE Vector Filter - Repeater");
    rep.property("ADBE Vector Repeater Copies").setValue(count);
    rep.property("ADBE Vector Repeater Transform").property("ADBE Vector Repeater Position").setValue([0,pitch]);
    l.blendingMode=BlendingMode.COLOR_DODGE;
    l.preserveTransparency=true;
    w("V3 BANDS "+row[1]+" "+pitch);
}
function v3TileCopies(pitch, count) {
    for (var n=1; n<count; n++) {
        var size=pitch*n;
        if (size>=4 && count%n===0 && Math.abs(size-Math.round(size))<0.00001) { return n; }
    }
    return count;
}
function v3Dots(c, raw, folder) {
    var a=numList(raw), pitch=a[0], count=a[1], oldSide=Math.round(pitch*count);
    if (cfg("FIT_PADDING")!=="") { count=v3TileCopies(pitch,count); }
    var side=Math.round(pitch*count);
    var tile=app.project.items.addComp(c.name+" \u00b7 \u7f51\u70b9",side,side,1,c.duration,c.frameRate);
    tile.parentFolder=folder;
    var dot=tile.layers.addShape();
    dot.name="\u7f51\u70b9";
    setProp(dot,"ADBE Position",[0,0]);
    var g=dot.property("ADBE Root Vectors Group");
    var rect=g.addProperty("ADBE Vector Shape - Rect");
    rect.property("ADBE Vector Rect Size").setValue([a[7],a[8]]);
    rect.property("ADBE Vector Rect Position").setValue([a[5]+a[7]/2,a[6]+a[8]/2]);
    var fill=g.addProperty("ADBE Vector Graphic - Fill");
    var value=a[4]/100;
    fill.property("ADBE Vector Fill Color").setValue([value,value,value,1]);
    for(var i=0;i<2;i++){
        var rep=g.addProperty("ADBE Vector Filter - Repeater");
        rep.property("ADBE Vector Repeater Copies").setValue(count);
        rep.property("ADBE Vector Repeater Transform").property("ADBE Vector Repeater Position").setValue(i?[0,pitch]:[pitch,0]);
    }
    var dots=c.layers.add(tile);
    dots.name=dot.name;
    // Keep the original tile origin, even with fractional PSD reference points.
    setProp(dots,"ADBE Position",[a[2]+side/2+Math.round((c.width/2-a[2]-oldSide/2)/oldSide)*oldSide,
                                  a[3]+side/2+Math.round((c.height/2-a[3]-oldSide/2)/oldSide)*oldSide]);
    var fx=dots.property("ADBE Effect Parade").addProperty("CC RepeTile");
    for(i=1;i<=4;i++){fx.property(i).setValue(Math.ceil((i<=2?c.width:c.height)/2)+oldSide);}
    dots.blendingMode=BlendingMode.COLOR_DODGE;
    dots.preserveTransparency=true;
    V3_TILES[String(tile.id)]={before:oldSide,side:side,pitch:pitch};
    return dots;
}
function v3ClipPattern(root,r,folder) {
    var group=decodeURIComponent(r[4]),name=decodeURIComponent(r[2]),host=null,i,j;
    if (r.length > 13) {
        // Resolve the host group by address. A clipped layer may share its
        // name with a copy outside this clipping group, so a name is not a
        // unique identity and must not decide which layer is rebuilt.
        var row=["K",r[1]];
        for(i=13;i<r.length;i++){row.push(r[i]);}
        host=v3Resolve(root,row,null);
        if(!host || !(host.source instanceof CompItem) || host.source.name!==group){
            w("V3 KEEP "+r[1]+" clip address unmatched");return;
        }
    } else {
        for(i=1;i<=app.project.numItems;i++){
            var c=app.project.item(i);
            if(!(c instanceof CompItem))continue;
            for(j=1;j<=c.numLayers;j++){
                var l=c.layer(j);
                if(l.name===name){w("V3 KEEP "+r[1]+" existing clip");return;}
                if(l.name===group && l.source instanceof CompItem && l.source.name===group){
                    if(host){w("V3 KEEP "+r[1]+" ambiguous clip");return;}
                    host=l;
                }
            }
        }
    }
    if(!host || host.locked || host.hasTrackMatte || host.parent || host.source.usedIn.length!==1 ||
       host.source.numLayers!==1 || host.source.width!==root.width || host.source.height!==root.height){
        w("V3 KEEP "+r[1]+" unsupported clip group");return;
    }
    var base=host.source;
    var body=app.project.items.addComp(name+" \u00b7 \u5185\u5bb9",base.width,base.height,base.pixelAspect,base.duration,base.frameRate);
    body.parentFolder=folder;
    v3Shape(body,r,name);
    v3Dots(body,r[12],folder);
    // The clipped paint replaces the group's RGB, preserving its rendered
    // alpha (including styles). Never let it affect other groups.
    var wrapper=app.project.items.addComp(group+" \u00b7 \u526a\u8d34",base.width,base.height,base.pixelAspect,base.duration,base.frameRate);
    wrapper.parentFolder=folder;
    wrapper.layers.add(base);
    var paint=wrapper.layers.add(body);
    paint.name=name;
    paint.preserveTransparency=true;
    host.collapseTransformation=false;
    host.replaceSource(wrapper,false);
    host.name=group;
    w("V3 CLIP "+r[1]+" "+name);
}

// Reuse the native consumer and its blend mode. Only L rows address a
// separate PSD with the source layer's original, unmasked RGBA channels.
function v3Separate(root, rows, psd) {
    var donor=null, sources={}, i, j, r, l, s;
    for(i=1;i<rows.length;i++) {
        r=rows[i]; if (r[0]!=="L") { continue; }
        l=v3Resolve(root,r,psd);
        if (!l || l.parent || l.hasTrackMatte || l.locked || l.threeDLayer || l.adjustmentLayer ||
            l.property("ADBE Mask Parade").numProperties || l.property("ADBE Effect Parade").numProperties ||
            l.containingComp.width!==root.width || l.containingComp.height!==root.height) { w("V3 KEEP "+r[1]+" mask host"); continue; }
        var tr=l.property("ADBE Transform Group"), scale=tr.property("ADBE Scale").value;
        if (scale[0]!==100 || scale[1]!==100 || tr.property("ADBE Rotate Z").value!==0) { continue; }
        if (!donor) {
            var opts=new ImportOptions(new File(decodeURIComponent(r[4])));
            if (!opts.file.exists) { throw new Error("missing mask sources"); }
            opts.importAs=ImportAsType.COMP_CROPPED_LAYERS;
            donor=app.project.importFile(opts);
            if (!(donor instanceof CompItem)) { return; }
            for(j=1;j<=donor.numLayers;j++) {
                s=donor.layer(j);
                sources["$"+s.name]=s;
            }
        }
        s=sources["$PSP_"+r[1]];
        if (!s || !(s.source instanceof FootageItem) || s.hasTrackMatte ||
            s.property("ADBE Mask Parade").numProperties) { w("V3 KEEP "+r[1]+" mask source"); continue; }
        var pos=s.property("ADBE Transform Group").property("ADBE Position").value;
        var left=pos[0]-s.width/2, top=pos[1]-s.height/2;
        if (left<Number(r[5]) || top<Number(r[6]) ||
            left+s.width>Number(r[5])+Number(r[7]) || top+s.height>Number(r[6])+Number(r[8])) { w("V3 KEEP "+r[1]+" mask bounds "+left+","+top+" "+s.width+"x"+s.height); continue; }
        var name=l.name, m=v3PixelMatte(l.containingComp,r[3],name);
        m.moveBefore(l);
        l.replaceSource(s.source,false);
        l.name=name;
        if (!setProp(l,"ADBE Anchor Point",[s.width/2,s.height/2]) ||
            !setProp(l,"ADBE Position",[pos[0],pos[1]]) ||
            !setProp(m,"ADBE Position",[Number(r[5])+Number(r[7])/2,Number(r[6])+Number(r[8])/2])) {
            throw new Error("mask source registration failed");
        }
        l.setTrackMatte(m,TrackMatteType.ALPHA);
        if (!l.hasTrackMatte || l.trackMatteLayer!==m) { throw new Error("mask link failed"); }
        w("V3 SEPARATE "+r[1]+" "+r[2]+" "+name);
    }
    if (donor) { donor.remove(); }
}
// Set Matte reads source pixels before transforms. Keep the actual PSD pattern
// host, replace (never multiply) embedded alpha, and restore the solid color
// where the old zero-alpha footage has discarded RGB. The editable outline
// is still the host's final track matte.
function v3PatternMatte(entry, spec) {
    var l=entry.consumer, name=decodeURIComponent(entry.row[2]), m=null;
    if(!l || !l.hasTrackMatte || l.trackMatteType!==TrackMatteType.ALPHA ||
       !(l.trackMatteLayer instanceof ShapeLayer) || l.width!==Number(spec[3]) ||
       l.height!==Number(spec[4]) || !styleGroup(l,"patternFill").enabled ||
       l.property("ADBE Effect Parade").numProperties) { return false; }
    var fx=l.property("ADBE Effect Parade"), tg=l.property("ADBE Transform Group");
    var p=tg.property("ADBE Position").value, a=tg.property("ADBE Anchor Point").value;
    var color=numList(entry.row[10]);
    try {
        m=v3PixelMatte(l.containingComp,spec[2],name);
        m.moveBefore(l.trackMatteLayer);
        if (!setProp(m,"ADBE Position",[p[0]-a[0]+l.width/2,p[1]-a[1]+l.height/2])) {
            throw new Error("registration");
        }
        var sm=fx.addProperty("ADBE Set Matte3");
        sm.name="\u56fe\u6848\u8499\u7248";
        sm.property(1).setValue(m.index);
        sm.property(2).setValue(4);
        sm.property(4).setValue(0);
        sm.property(5).setValue(0);
        var fill=fx.addProperty("ADBE Fill");
        fill.property("ADBE Fill-0002").setValue([color[0],color[1],color[2],1]);
        fill.name="\u56fe\u6848\u5e95\u8272";
        if (fx.property(1).property(1).value!==m.index) { throw new Error("matte index"); }
        return true;
    } catch(e) {
        while(fx.numProperties) { fx.property(fx.numProperties).remove(); }
        if(m) { m.remove(); }
        return false;
    }
}
// Read the finished AE hierarchy, including nested/shared track mattes.
// A PSD id alone is not sufficient evidence: verify the actual consumer.
function v3Audit(root, row) {
    var host=v3Resolve(root,row,null), seen={}, track=0, uses=0, setMatte=false;
    if (!host) { return; }
    function inspect(l) {
        if (seen[l.id]) { return; }
        seen[l.id]=true;
        var m=l.hasTrackMatte ? l.trackMatteLayer : null, c=l.source;
        if (m && l.trackMatteType===TrackMatteType.ALPHA) {
            if (m.source instanceof FootageItem && m.source.file &&
                m.source.file.name==="matte_"+row[1]+".png") { track=m.id; uses++; }
            inspect(m);
        }
        if (c instanceof CompItem) {
            for(var j=1;j<=c.numLayers;j++) { inspect(c.layer(j)); }
        }
    }
    inspect(host);
    var fx=host.property("ADBE Effect Parade");
    for(var k=1;fx && k<=fx.numProperties;k++) {
        var sm=fx.property(k);
        if(sm.matchName!=="ADBE Set Matte3" || !sm.enabled || !sm.property(1).value ||
           sm.property(2).value!==4 || sm.property(3).value || sm.property(4).value || sm.property(5).value) { continue; }
        var src=host.containingComp.layer(sm.property(1).value);
        if (src.source instanceof FootageItem && src.source.file && src.source.file.name==="matte_"+row[1]+".png" &&
            src.width===host.width && src.height===host.height) { track=src.id; uses++; setMatte=true; }
    }
    if (setMatte) { w("V3 MATTEFX "+row[1]+" "+track); }
    w("V3 AUDIT "+[row[1],host.id,host.property("ADBE Mask Parade").numProperties,
       host instanceof ShapeLayer ? 1 : 0,track,uses].join(" "));
}
// The queue is disposable. Save the AEP before adding anything to it.
function v3PrepareComparison(root) {
    var dir=decodeURIComponent(cfg("AB_DIR")), log=new File(dir+"/compare_render.log");
    function report(line) {
        log.encoding="UTF-8";
        if(!log.open("a")) { throw new Error("comparison log"); }
        log.writeln(String(line).replace(/[\r\n]/g," "));
        log.close();
    }
    try {
        if (!app.project.file || app.project.file.fsName!==new File(cfg("AEP_OUT")).fsName ||
            app.project.renderQueue.numItems!==0) { throw new Error("unexpected comparison project"); }
        $.evalFile(new File(decodeURIComponent(cfg("AB_SCRIPT"))));
        psdRenderCompareFrame(app.project,root,new File(dir+"/compare_frame_[#####].tif"),report);
    } catch(e) {
        w("AB skipped "+String(e));
    }
}
// ---- Clip-matte flattening of Adobe's native clip-group precomps (AE 23.0+) ----
// Adobe imports a PS clipping group as a nested precomp whose layers carry
// Preserve Underlying Transparency. For the ordinary case we put those layers
// back into the parent comp, bind every clipped layer to ONE base layer with
// setTrackMatte(base, ALPHA), and keep the base's original visibility.
// Anything that cannot be proven safe stays as Adobe imported it, with a
// recorded reason - no guessed binding, no copy, no parent, no extra group.
// CompItem.usedIn holds the PARENT COMP, not the layer instance (AE scripting
// model); the layer must be looked up by source inside that comp.
function v3ClipGroupInstance(body) {
    var parent, i, hits = 0, layer = null;
    if (!body.usedIn || body.usedIn.length !== 1) { return null; }
    parent = body.usedIn[0];
    if (!(parent instanceof CompItem)) { return null; }
    for (i = 1; i <= parent.numLayers; i++) {
        if (parent.layer(i).source === body) { hits++; layer = parent.layer(i); }
    }
    return hits === 1 ? layer : null;
}
// "ADBE Layer Styles" always exposes 11 slots, even on a layer with no styles.
// numProperties is NOT an active-style test; each slot's enabled flag is.
function v3ActiveStyles(layer) {
    var g, k;
    try { g = layer.property("ADBE Layer Styles"); } catch (e) { return 0; }
    if (!g) { return 0; }
    for (k = 1; k <= g.numProperties; k++) {
        try { if (g.property(k).enabled) { return 1; } } catch (e2) { }
    }
    return 0;
}
function v3ClipGroupEligible(body, inst) {
    var c = inst.containingComp, i, l, tr, p, a, s, op;
    if (!HAS_TRACK_MATTE_API) { return "requires AE 23.0+"; }
    if (!c || !(c instanceof CompItem) || body.width !== c.width ||
        body.height !== c.height) { return "size mismatch"; }
    if (body.usedIn.length !== 1 || inst.source !== body || inst.parent || inst.locked ||
        inst.collapseTransformation || inst.threeDLayer || inst.adjustmentLayer ||
        inst.preserveTransparency || inst.timeRemapEnabled || inst.startTime !== 0 ||
        inst.stretch !== 100 || inst.hasTrackMatte) { return "transformed or shared instance"; }
    if (inst.property("ADBE Mask Parade").numProperties ||
        inst.property("ADBE Effect Parade").numProperties) { return "instance masks/effects"; }
    // Instance styles are NOT a blanket exception: v3FlattenOneClipGroup tries
    // to migrate them onto the new base and rolls back the whole flatten on any
    // opaque/animated style that cannot be cloned.
    // Real-AEP A/B (2026-12-28, quanxian sample): flattening a clip group whose
    // PS group opacity lives on the precomp INSTANCE raised the platform alpha
    // from 208 (PS / native precomp) to 227 (shared matte). One matte's alpha
    // does scale with opacity (P1/P2), but a group opacity multiplies the whole
    // STACK after compositing; per-layer mattes re-accumulate alpha instead
    // (0.6 -> 0.84 for two opaque layers). No group container => keep precomp.
    if (Math.abs(inst.property("ADBE Transform Group").property(
            "ADBE Opacity").value - 100) > 0.00001) {
        return "instance opacity < 100% (group opacity)";
    }
    // Measured on AE 27 with the production flatten layout (opaque base,
    // 100x100 clipped solid): dropping a SCREEN blend from the precomp
    // instance changed 10000 px (max 184), while the same blend on the base
    // or on a clipped layer is copied unchanged and matched native exactly.
    if (inst.blendingMode !== BlendingMode.NORMAL) {
        return "instance blend mode";
    }
    tr = inst.property("ADBE Transform Group");
    p = tr.property("ADBE Position").value;
    a = tr.property("ADBE Anchor Point").value;
    s = tr.property("ADBE Scale").value;
    if (Math.abs(p[0] - a[0]) > 0.00001 || Math.abs(p[1] - a[1]) > 0.00001 ||
        Math.abs(s[0] - 100) > 0.00001 || Math.abs(s[1] - 100) > 0.00001 ||
        Math.abs(tr.property("ADBE Rotate Z").value) > 0.00001) {
        return "nonidentity placement";
    }
    for (i = 1; i <= c.numLayers; i++) {
        l = c.layer(i);
        if (l !== inst && (l.source === body || l.parent === inst)) { return "linked copies"; }
        if (l.hasTrackMatte && l.trackMatteLayer === inst) { return "shared matte"; }
    }
    if (body.numLayers < 2) { return "empty clip group"; }
    for (i = 1; i <= body.numLayers - 1; i++) {
        l = body.layer(i);              // layers ABOVE the base
        if (!l.preserveTransparency) { return "not a clipping stack"; }
        if (l.hasTrackMatte || l.parent || l.threeDLayer || l.adjustmentLayer ||
            l.property("ADBE Mask Parade").numProperties ||
            l.property("ADBE Effect Parade").numProperties ||
            v3ActiveStyles(l)) {
            return "clipped layer owns matte/fx/styles";
        }
    }
    l = body.layer(body.numLayers);     // base
    if (!l.enabled) { return "base hidden"; }
    if (l.hasTrackMatte || l.parent || l.threeDLayer || l.adjustmentLayer ||
        l.preserveTransparency) { return "base is transformed or matted"; }
    if (l.property("ADBE Mask Parade").numProperties) { return "base has masks"; }
    if (l.property("ADBE Effect Parade").numProperties) { return "base has effects"; }
    if (v3ActiveStyles(l)) { return "base has active layer styles"; }
    if (Math.abs(l.property("ADBE Transform Group").property(
            "ADBE Opacity").value - 100) > 0.00001) {
        return "base opacity < 100% (group opacity)";
    }
    // Non-normal blends on the base or on a clipped layer are copied to the
    // flat stack and keep their final colour; only the group blend on the
    // instance is lost, and the check above rejects that case.
    return "";
}

function v3FlattenOneClipGroup(body, inst) {
    var c = inst.containingComp, n = body.numLayers, copies = [], i, inner, cp, io;
    try {
        for (i = 1; i <= n; i++) {     // top -> bottom: each copy lands above the
                                       // instance and below the previous copies
            inner = body.layer(i);
            cp = v3CopyLayer(inner, c);
            cp.moveBefore(inst);
            copies.push(cp);
            try { cp.name = inner.name; } catch (e1) { }
            try { cp.enabled = inner.enabled; } catch (e2) { }
            try { cp.label = inner.label; } catch (e3) { }
            try { cp.shy = inner.shy; } catch (e4) { }
            try { cp.blendingMode = inner.blendingMode; } catch (e5) { }
            try { cp.preserveTransparency = false; } catch (e6) { }
            try { cp.inPoint = inner.inPoint; cp.outPoint = inner.outPoint; } catch (e7) { }
        }
        var base = copies[copies.length - 1];
        // Instance opacity is a GROUP opacity and cannot be represented by a
        // shared matte (measured: 153 -> 214 -> 239 -> 249 for 0..3 clipped
        // layers at 60%). v3ClipGroupEligible rejects it, so io is always 100;
        // keep the readback as a fail-closed guard if that check is ever relaxed.
        io = inst.property("ADBE Transform Group").property("ADBE Opacity").value;
        if (Math.abs(io - 100) > 0.00001) {
            throw new Error("instance group opacity cannot be flattened");
        }
        // AE renders Layer Styles AFTER track mattes, so styles imported on the
        // precomp instance would be lost when the instance is deleted. Migrate
        // them to the copied base; v3PlaceStyles throws on opaque/animated
        // styles and the catch below removes every copy (fail-closed).
        if (v3ActiveStyles(inst)) {
            v3PlaceStyles(inst, base);
        }
        for (i = 0; i < copies.length - 1; i++) {
            cp = copies[i];
            cp.setTrackMatte(base, TrackMatteType.ALPHA);
            if (!cp.hasTrackMatte || cp.trackMatteLayer !== base) {
                throw new Error("clip matte readback failed");
            }
        }
        // AE switches the matte source's eye off by default; a PS base layer is
        // part of the picture, so restore its original visibility.
        base.enabled = body.layer(n).enabled;
        inst.remove();
        if (!body.usedIn.length) { body.remove(); }
    } catch (err) {
        for (i = 0; i < copies.length; i++) {
            try { copies[i].remove(); } catch (e8) { }
        }
        return String(err) + " at " + err.line;
    }
    return "";
}

function v3FlattenClipGroups(root, generatedFolder) {
    var bodies = [], names = [], flat = 0, kept = 0, failed = 0;
    var i, j, item, clip, reason, res, inst, nm;
    if (!HAS_TRACK_MATTE_API) {
        w("V3 CLIPMATTE skipped: requires AE 23.0+ (ae=" + String(P(app, "version", "NA")) + ")");
        return {flat: 0, kept: 0, failed: 0};
    }
    for (i = 1; i <= app.project.numItems; i++) {
        item = app.project.item(i);
        if (!(item instanceof CompItem) || item === root || item.usedIn.length !== 1) { continue; }
        // Enhancements build their own clipped comps (" ... clip", "... content")
        // to isolate a reconstructed pattern from other groups. Flattening those
        // would break that isolation; only Adobe-imported clip groups qualify.
        if ((generatedFolder && item.parentFolder === generatedFolder) ||
            item.name.indexOf(" \u00b7 \u526a\u8d34") >= 0 ||
            item.name.indexOf(" \u00b7 \u5185\u5bb9") >= 0) { continue; }
        clip = false;
        for (j = 1; j <= item.numLayers; j++) {
            try { if (item.layer(j).preserveTransparency) { clip = true; break; } } catch (e0) { }
        }
        if (clip) { bodies.push(item); names.push(item.name); }
    }
    for (i = 0; i < bodies.length; i++) {
        item = bodies[i];
        nm = names[i];
        // v3FlattenOneClipGroup removes the body when it becomes unused. Any
        // later use of that CompItem reference (even just .name for a log line)
        // raises "Object is invalid" in ExtendScript. Cache the name up front,
        // and skip bodies that a previous flatten already removed (nested
        // clip-group precomps can vanish together with their parent).
        try { if (!item.name) { continue; } } catch (eStale) { continue; }
        try { inst = v3ClipGroupInstance(item); }
        catch (eI) { kept++; w("V3 CLIPMATTE KEEP " + nm + " instance probe failed " + String(eI)); continue; }
        if (!inst) { kept++; w("V3 CLIPMATTE KEEP " + nm + " unique instance not found"); continue; }
        try { reason = v3ClipGroupEligible(item, inst); }
        catch (e9) { reason = "probe failed " + String(e9); }
        if (reason) { kept++; w("V3 CLIPMATTE KEEP " + nm + " " + reason); continue; }
        res = v3FlattenOneClipGroup(item, inst);
        if (res) { failed++; w("V3 CLIPMATTE FAIL " + nm + " " + res); }
        else { flat++; w("V3 CLIPMATTE FLAT " + nm); }
    }
    w("V3 CLIPMATTE flat=" + flat + " kept=" + kept + " failed=" + failed);
    return {flat: flat, kept: kept, failed: failed};
}

function v3Import(rows, aepOut) {
    if (!rows.length || rows[0][0] !== "V3") { throw new Error("expected a native plan"); }
    var psd = new File(cfg("PSD")), io = new ImportOptions(psd);
    io.importAs = ImportAsType.COMP_CROPPED_LAYERS;
    w("V3 IMPORT COMP_CROPPED_LAYERS");
    var root = app.project.importFile(io);
    if (!(root instanceof CompItem) || root.width !== Number(rows[0][1]) || root.height !== Number(rows[0][2])) {
        throw new Error("native composition does not match PSD");
    }
    w("V3 IMPORTED items=" + app.project.numItems + " root=" + root.width + "x" + root.height +
      " layers=" + root.numLayers);
    var folder = app.project.items.addFolder(root.name + " \u00b7 \u53ef\u7f16\u8f91\u5185\u5bb9");
    var layers = {}, styles = {}, resolved = {}, placements = [], hosts={}, boxes={}, stripes={}, patternMasks={}, layouts={}, i, j, item, r;
    for (i = 1; i <= app.project.numItems; i++) {
        item = app.project.item(i);
        if (!(item instanceof CompItem) || item.width !== root.width || item.height !== root.height) { continue; }
        for (j = 1; j <= item.numLayers; j++) {
            var l = item.layer(j), src = l.source;
            if (!(src instanceof FootageItem) || !src.file || src.file.fsName !== psd.fsName) { continue; }
            var key = "$" + l.name;
            if (!layers[key]) { layers[key] = []; }
            layers[key].push(l);
        }
    }
    for (i = 1; i < rows.length; i++) {
        r = rows[i];
        if (r[0] === "H") { hosts[r[1]]=v3Resolve(root,r,psd); }
        if (r[0] === "J") { patternMasks[r[1]]=r; }
        if (r[0] === "Y") { layouts[r[1]]=r; }
        if (r[0] === "Q") { boxes[r[1]]=r; }
        if (r[0] === "R") { stripes[r[1]]=r; }
        if (r[0] === "D") {
            var match=v3Resolve(root,r,psd);
            resolved[r[1]]=match?[match]:[];
        }
        if (r[0] === "G") { v3GroupAdjustment(r); }
        if (r[0] === "B") {
            var bases = resolved[r[1]] || layers["$" + decodeURIComponent(r[2])];
            if (bases && bases.length === 1) { v3RestoreFill(bases[0], r); }
        }
        if (r[0] === "S") {
            if (!styles[r[1]]) { styles[r[1]] = []; }
            styles[r[1]].push(r);
        }
    }
    if (MENU_COMMANDS) {
        // Avoid the menu warm-up on the source composition (it creates a solid).
        var scratch = app.project.items.addComp("__menu_init__", 16, 16, 1, 1, 25);
        warmMenus(scratch);
        scratch.remove();
        w("V3 menu ids " + STYLE_IDS.dropShadow + "," + STYLE_IDS.outerGlow + "," + STYLE_IDS.frameFX);
    } else {
        w("V3 headless menus disabled; retain PSD text and imported styles");
    }
    for (i = 1; i < rows.length; i++) {
        r = rows[i];
        if (r[0] !== "N") { continue; }
        var hits = resolved[r[1]] || layers["$" + decodeURIComponent(r[2])];
        if (!hits || hits.length !== 1) { w("V3 KEEP " + r[1] + " ambiguous or absent footage"); continue; }
        v3Upgrade(hits[0], r, styles[r[1]] || [], folder, placements,boxes[r[1]],stripes[r[1]],layouts[r[1]]);
    }
    for (i = 1; i < rows.length; i++) { if (rows[i][0] === "T") { v3ClipPattern(root, rows[i], folder); } }
    for (i = 1; i < rows.length; i++) { if (rows[i][0] === "U") { v3GroupFill(root, rows[i]); } }
    for (i=1; i<rows.length; i++) {
        r=rows[i];
        if (r[0]==="H") { v3HostStyles(hosts[r[1]],r,styles[r[1]] || []); }
    }
    for (i=0; i<placements.length; i++) {
        r=placements[i].row;
        var reason=v3PlaceNative(placements[i]);
        w("V3 "+(reason?"WRAP":"DIRECT")+" "+r[1]+" "+r[3]+" "+(reason || decodeURIComponent(r[2])));
    }
    for (i=rows.length-1; i>0; i--) {
        r=rows[i];
        if (r[0]==="M") {
            w("V3 "+(v3GroupMask(root,r)?"MASK ":"KEEP ")+r[1]+" group mask "+decodeURIComponent(r[2]));
        }
    }
    v3Separate(root,rows,psd);
    if (!folder.numItems) { folder.remove(); }
    if (cfg("FIT_PADDING") !== "") {
        var script = new File(decodeURIComponent(cfg("FIT_SCRIPT")));
        if (!script.exists) { throw new Error("Missing subcomp sizing script"); }
        $.evalFile(script);
        var result = psdSyncSubComps(true,false,false,"fit",Number(cfg("FIT_PADDING")),"",root,V3_TILES);
        if (result === "ERR_NOTHING_TO_SYNC|") { result = "OK|crop=0|same=0|skipped=0|nofit=0"; }
        w("V3 SIZE " + result);
        if (result.indexOf("OK|") !== 0 || !/\|nofit=0(\||$)/.test(result)) {
            throw new Error("Cannot compensate subcomp placement: " + result);
        }
        if (psdSyncSubComps.lastLog) { w("SIZE DETAILS\n" + psdSyncSubComps.lastLog); }
    }
    for (i=0;i<placements.length;i++) {
        var spec=patternMasks[placements[i].row[1]];
        if (spec && !v3PatternMatte(placements[i],spec)) { w("V3 KEEP "+spec[1]+" pattern matte"); }
    }
    for (i=1;i<rows.length;i++) {
        if (rows[i][0]==="K") {
            try { v3Audit(root,rows[i]); } catch (auditError) { w("AUDIT unavailable "+rows[i][1]); }
        }
    }
    // After all native enhancements: remove Adobe's clip-group precomps where
    // a shared ALPHA track matte is provably equivalent (fail-closed otherwise).
    v3FlattenClipGroups(root, folder);
    organizeGeneratedComps(root);
    psdLabelTree(root,w);
    root.openInViewer();
    if (new File(aepOut).exists) { throw new Error("output already exists"); }
    if (cfg("BPC") === "16") { checkDepth("before_save"); }
    app.project.save(new File(aepOut));
    w("SAVED " + aepOut);
    if (cfg("AB_DIR")) {
        w("AB start");
        v3PrepareComparison(root);
        w("AB end");
    }
    w("DONE");
}
function checkDepth(stage) {
    var actual = app.project.bitsPerChannel;
    w("BPC " + stage + "=" + actual);
    if (actual !== 16) { throw new Error("BPC verification failed"); }
}

// Z rows: PS clipping stacks -> shared AE ALPHA track mattes (AE 23.0+).
// Runs after pass 2 (L rows + own mattes) and pass 2b (G rows), so a layer that
// already owns a track matte is reported instead of silently overwritten.
function applyClipMattes(rows, LMAP, OWNM, LAYEREN) {
    var bound = 0, restored = 0, failed = 0, skipped = 0, i, r, key, srcKey, consumer, source;
    var OUTLINE = {}, oc, ol, oio, op;
    for (i = 0; i < rows.length; i++) {
        r = rows[i];
        if (r[0] !== "Z" || r.length < 5) { continue; }
        key = r[1] + ":" + r[2];
        srcKey = r[1] + ":" + r[3];
        consumer = LMAP[key];
        if (r[4] === "E") {
            // One hidden outline footage per masked base: alpha = base alpha x
            // pixel mask. Reused by every clipped layer of that stack.
            try {
                if (!OUTLINE[srcKey]) {
                    if (r.length < 6 || !consumer || !LMAP[srcKey]) {
                        throw new Error("outline png or base layer missing");
                    }
                    oio = new ImportOptions(new File(dec(r[5])));
                    oio.importAs = ImportAsType.FOOTAGE;
                    oc = consumer.containingComp;
                    ol = oc.layers.add(importMatteFootage(oio));
                    try { ol.name = LMAP[srcKey].name + " \u00b7 \u8f6e\u5ed3"; } catch (eN) { }
                    setProp(ol, "ADBE Position", [oc.width / 2.0, oc.height / 2.0]);
                    // Match the base's opacity: AE scales a matte source's alpha
                    // by its Transform Opacity (verified on AE 27 real renders).
                    try {
                        op = LMAP[srcKey].property("ADBE Transform Group").property("ADBE Opacity");
                        if (op) { setProp(ol, "ADBE Opacity", op.value); }
                    } catch (eO) { }
                    ol.enabled = false;
                    OUTLINE[srcKey] = ol;
                }
                source = OUTLINE[srcKey];
            } catch (eE) {
                failed++; w("WARN clip matte outline " + key + " " + String(eE)); continue;
            }
        } else {
            source = (r[4] === "M") ? OWNM[srcKey] : LMAP[srcKey];
        }
        if (!consumer || !source) {
            failed++; w("WARN clip matte missing layer " + key + " -> " + srcKey); continue;
        }
        if (!HAS_TRACK_MATTE_API || typeof consumer.setTrackMatte !== "function") {
            failed++;
            w("ERROR clip matte requires AE 23.0+ setTrackMatte (ae=" +
              String(P(app, "version", "NA")) + ")");
            continue;
        }
        if (consumer.hasTrackMatte || consumer === source) {
            skipped++; w("WARN clip matte conflict " + key); continue;
        }
        try {
            consumer.setTrackMatte(source, TrackMatteType.ALPHA);
            if (!consumer.hasTrackMatte || consumer.trackMatteLayer !== source) {
                failed++; w("WARN clip matte readback failed " + key); continue;
            }
            bound++;
            // AE switches the matte source's eye off by default. A Photoshop base
            // layer is usually part of the picture: restore its original state.
            if (r[4] === "L" && LAYEREN[srcKey] === true && source.enabled !== true) {
                source.enabled = true;
                restored++;
            }
        } catch (eZ) {
            failed++; w("WARN clip matte " + key + " " + String(eZ));
        }
    }
    w("CLIP_MATTES bound=" + bound + " restored=" + restored +
      " failed=" + failed + " skipped=" + skipped);
    return {bound: bound, restored: restored, failed: failed, skipped: skipped};
}

function MAIN() {
    OWNED = true;
    try { if (typeof app.beginSuppressDialogs === "function") { app.beginSuppressDialogs(); } } catch (e0) { }
    w("START ae=" + String(P(app, "version", "NA")) + " tag=" + cfg("TAG"));
    try {
        var planPath = cfg("PLAN_PATH"), aepOut = cfg("AEP_OUT");
        if (!planPath || !aepOut) { w("ERROR missing PLAN_PATH or AEP_OUT"); return; }
        if (!(new File(planPath)).exists) { w("ERROR plan not found " + planPath); return; }
        if ((new File(aepOut)).exists) { w("ERROR AEP_OUT already exists " + aepOut); return; }
        var rows = readPlan(planPath);
        w("PLAN rows=" + String(rows.length));
        if (cfg("BPC") === "16") {
            app.project.bitsPerChannel = 16;
            checkDepth("actual");
        }
        if (cfg("MODE") === "NATIVE_ENHANCE") { v3Import(rows, aepOut); return; }

        // W4: the C/L passes below ignore R rows, so scan them separately.
        var refPath = "", i, r;
        for (i = 0; i < rows.length; i++) {
            r = rows[i];
            if (r[0] === "R" && r.length >= 2 && r[1]) { refPath = dec(r[1]); }
        }

        // Pass 1: create every comp (top-level + one per group).
        var comps = {}, clipComps = {}, nComp = 0;
        for (i = 0; i < rows.length; i++) {
            r = rows[i];
            if (r[0] !== "C") { continue; }
            var c = app.project.items.addComp(dec(r[2]),
                num(r[3], 3840), num(r[4], 2160), 1, 0.04, 25);
            comps[r[1]] = c;
            if (r[7]==="clip") { clipComps[c.id]=true; }
            nComp++;
        }
        w("COMPS created=" + String(nComp));

        // Pass 2: layers in REVERSE order (back-to-front layer stack).
        var nLayer = 0, nPrecomp = 0, nFootage = 0, nPlaceholder = 0,
            nUnmappedBlend = 0, nPosFail = 0, nOpacityFail = 0,
            nMatteOK = 0, nMatteFail = 0, nAdjust = 0, nPT = 0, nXF = 0;
        var LMAP = {}, OWNM = {}, ROWCOL = {}, COMPKEYS = {}, LAYEREN = {};
        for (i = rows.length - 1; i >= 0; i--) {
            r = rows[i];
            // W2-2: accept both the 11-field W2-1 L row and the 12-field
            // matte-mode L row; anything shorter is malformed.
            if (r[0] !== "L" || r.length < 11) { continue; }
            var comp = comps[r[1]];
            if (!comp) { w("WARN no comp for L row " + String(r[1])); continue; }
            var name = dec(r[3]);
            var layer = null;
            var srcComp = num(r[10], 0);
            var kind = (r.length >= 16) ? r[12] : "";
            if (kind === "adjustment") {
                try {
                    layer = comp.layers.addSolid([1, 1, 1], name, num(comp.width, 1), num(comp.height, 1), 1);
                    layer.adjustmentLayer = true;
                    nAdjust++;
                } catch (eA) { w("WARN adjustment fail " + String(eA)); layer = null; }
            }
            if (!layer && srcComp > 0 && comps[r[10]]) {
                try { layer = comp.layers.add(comps[r[10]]); nPrecomp++; } catch (e1) { }
            }
            if (!layer && r[4]) {
                var png = dec(r[4]);
                if ((new File(png)).exists) {
                    try {
                        var io = new ImportOptions(new File(png));
                        io.importAs = ImportAsType.FOOTAGE;
                        var item = app.project.importFile(io);
                        layer = comp.layers.add(item);
                        nFootage++;
                    } catch (e2) { w("WARN footage fail " + String(e2)); }
                }
            }
            if (!layer) {
                try {
                    layer = comp.layers.addSolid([0, 0, 0], name,
                        num(comp.width, 1), num(comp.height, 1), 1);
                    nPlaceholder++;
                } catch (e3) { w("WARN solid fail " + String(e3)); continue; }
            }
            try { layer.name = name; } catch (e4) { }
            if (!setProp(layer, "ADBE Position", [num(r[5], 0), num(r[6], 0)])) { nPosFail++; }
            if (!setProp(layer, "ADBE Opacity", num(r[7], 255) / 255.0 * 100.0)) { nOpacityFail++; }
            var bm = blendFrom(r[8]);
            if (bm === null) { nUnmappedBlend++; }
            else { try { layer.blendingMode = bm; } catch (e5) { nUnmappedBlend++; } }
            try { layer.enabled = (r[9] === "1"); } catch (e6) { }
            if (r.length >= 16) {
                if (r[15] === "1") { try { layer.collapseTransformation = true; } catch (e7) { } }
                if (r[13] === "1") { try { layer.preserveTransparency = true; nPT++; } catch (e8) { } }
                if (r[14]) {
                    var xf = numList(r[14]);
                    if (!setProp(layer, "ADBE Scale", [xf[0], xf[1]])) { w("WARN scale fail " + name); }
                    if (xf.length > 2 && xf[2] !== 0) { setProp(layer, "ADBE Rotate Z", xf[2]); }
                    nXF++;
                }
            } else if (String(r[8]).indexOf("PASS_THROUGH") >= 0) {
                try { layer.collapseTransformation = true; } catch (e9) { }
            }
            LMAP[r[1] + ":" + r[2]] = layer;
            LAYEREN[r[1] + ":" + r[2]] = (r[9] === "1");
            ROWCOL[r[1] + ":" + r[2]] = (r.length >= 16 && r[15] === "1");
            if (!COMPKEYS[r[1]]) { COMPKEYS[r[1]] = []; }
            COMPKEYS[r[1]].push(r[1] + ":" + r[2]);
            nLayer++;

            // W2-2: optional editable ALPHA track matte for this fill layer.
            // r[11] is percent-encoded; an 11-field row has no matte at all.
            if (r.length >= 12 && r[11]) {
                var mattePng = dec(r[11]);
                var matteLayer = null;
                if ((new File(mattePng)).exists) {
                    try {
                        var mio = new ImportOptions(new File(mattePng));
                        mio.importAs = ImportAsType.FOOTAGE;
                        matteLayer = comp.layers.add(importMatteFootage(mio));
                    } catch (em0) { w("WARN matte footage fail " + String(em0)); }
                } else {
                    w("WARN matte png missing " + mattePng);
                }
                if (matteLayer) {
                    try { matteLayer.name = name + " MATTE"; } catch (em1) { }
                    // Rebuild masks are exported in document coordinates. A smart
                    // object's transformed center applies only to its content.
                    var mattePos = kind === "precomp" && r[14] ?
                        [comp.width / 2, comp.height / 2] : [num(r[5], 0), num(r[6], 0)];
                    if (!setProp(matteLayer, "ADBE Position", mattePos)) { nPosFail++; }
                    var fillLayer = layer, matteOK = false;
                    // New API first; the legacy property needs the matte layer
                    // to sit directly above the fill layer (it does, because
                    // layers.add() always lands at index 1).
                    try {
                        fillLayer.setTrackMatte(matteLayer, TrackMatteType.ALPHA);
                        matteOK = true;
                    } catch (em2) {
                        try {
                            fillLayer.trackMatteType = TrackMatteType.ALPHA;
                            matteOK = true;
                        } catch (em3) { }
                    }
                    // AE switches the matte's eye off; the matte still applies.
                    try { matteLayer.enabled = false; } catch (em4) { }
                    if (matteOK) { nMatteOK++; OWNM[r[1] + ":" + r[2]] = matteLayer; } else { nMatteFail++; }
                } else {
                    nMatteFail++;
                }
            }
        }
        w("LAYERS total=" + String(nLayer) + " precomp=" + String(nPrecomp) +
          " footage=" + String(nFootage) + " placeholder=" + String(nPlaceholder));
        w("MATTES mattes_created=" + String(nMatteOK) +
          " mattes_failed=" + String(nMatteFail));
        w("PROPS pos_fail=" + String(nPosFail) + " opacity_fail=" + String(nOpacityFail) +
          " blend_unmapped=" + String(nUnmappedBlend));

        w("REBUILD adjustments=" + String(nAdjust) + " preserve_transparency=" + String(nPT) +
          " transformed=" + String(nXF));

        // W4 pass 2b: group masks of distributed pass-through groups (G rows).
        var GIMP = {}, GL = {}, SMREF = [], nG = 0, nGTrack = 0, nGSet = 0, nGFail = 0, nGComp = 0;
        function gMaskComp(p, nm, cw, ch) {
            if (!GIMP[p]) {
                var gio = new ImportOptions(new File(p));
                gio.importAs = ImportAsType.FOOTAGE;
                var gitem = importMatteFootage(gio);
                var mc = app.project.items.addComp(nm, cw, ch, 1, 0.04, 25);
                var ml = mc.layers.add(gitem);
                setProp(ml, "ADBE Position", [cw / 2.0, ch / 2.0]);
                GIMP[p] = mc;
                nGComp++;
            }
            return GIMP[p];
        }
        function addSetMatte(target, src, label) {
            var sm = target.property("ADBE Effect Parade").addProperty("ADBE Set Matte3");
            sm.property(1).setValue(src.index);   // take matte from layer
            sm.property(2).setValue(4);           // use alpha channel
            try { sm.name = label; } catch (eN) { }
            SMREF.push([target, sm.propertyIndex, src]);
            nGSet++;
        }
        for (i = 0; i < rows.length; i++) {
            r = rows[i];
            if (r[0] !== "G" || r.length < 5 || !comps[r[1]]) { continue; }
            try {
                var gp = dec(r[4]);
                var gcw = num(comps[r[1]].width, 1), gch = num(comps[r[1]].height, 1);
                var gl = comps[r[1]].layers.add(gMaskComp(gp, dec(r[3]), gcw, gch));
                try { gl.name = dec(r[3]); } catch (eGn) { }
                setProp(gl, "ADBE Position", [num(comps[r[1]].width, 0) / 2.0, num(comps[r[1]].height, 0) / 2.0]);
                gl.enabled = false;
                if (!GL[r[1]]) { GL[r[1]] = []; }
                GL[r[1]][num(r[2], 0)] = gl;
                nG++;
            } catch (eG) { nGFail++; w("WARN group mask " + r[1] + " " + String(eG)); }
        }
        for (var gc in GL) {
            var glist = GL[gc], prim = glist[0];
            if (!prim) { nGFail++; continue; }
            for (var gk = 1; gk < glist.length; gk++) {
                try { addSetMatte(prim, glist[gk], glist[gk].name); } catch (eG1) { nGFail++; w("WARN group mask chain " + String(eG1)); }
            }
            var keys = COMPKEYS[gc] || [];
            for (var kk = 0; kk < keys.length; kk++) {
                if (ROWCOL[keys[kk]]) { continue; }
                var tl = LMAP[keys[kk]];
                try {
                    if (OWNM[keys[kk]]) {
                        for (var gm = 0; gm < glist.length; gm++) { addSetMatte(OWNM[keys[kk]], glist[gm], glist[gm].name); }
                    } else {
                        tl.setTrackMatte(prim, TrackMatteType.ALPHA);
                        nGTrack++;
                    }
                } catch (eG2) { nGFail++; w("WARN group mask apply " + keys[kk] + " " + String(eG2)); }
            }
        }
        w("GROUP_MASKS comps=" + String(nGComp) + " layers=" + String(nG) + " track=" + String(nGTrack) + " setmatte=" +
          String(nGSet) + " fail=" + String(nGFail));

        // Pass 2c: PS clipping stacks -> shared ALPHA track mattes (Z rows).
        applyClipMattes(rows, LMAP, OWNM, LAYEREN);

        // W3 pass 3: adjustment effects.
        var nA = 0, nAFail = 0;
        for (i = 0; i < rows.length; i++) {
            r = rows[i];
            if (r[0] !== "A" || r.length < 5) { continue; }
            var al = LMAP[r[1] + ":" + r[2]];
            if (!al) { nAFail++; w("WARN A row without layer " + r[1] + ":" + r[2]); continue; }
            try {
                var fx = al.property("ADBE Effect Parade").addProperty(dec(r[3]));
                var kv = kvList(dec(r[4]));
                for (var q = 0; q < kv.length; q++) { setAny(fx.property(Number(kv[q][0])), kv[q][1]); }
                // optional r[5] enabled flag and r[6] effect name (smart filters)
                if (r.length >= 6 && r[5] === "0") { try { fx.enabled = false; } catch (eAe) { } }
                if (r.length >= 7 && r[6]) { try { fx.name = dec(r[6]); } catch (eAn) { } }
                nA++;
            } catch (eAx) { nAFail++; w("WARN effect " + dec(r[3]) + " fail " + String(eAx)); }
        }
        w("ADJUST_FX ok=" + String(nA) + " fail=" + String(nAFail));

        // W3 pass 4: layer styles (S/F) and effect-stack copies (X).
        var nS = 0, nSFail = 0, nCopy = 0, nX = 0, nXFail = 0, nParam = 0, nParamFail = 0;
        var TAIL = {}, hasStyles = false;
        for (i = 0; i < rows.length; i++) { if (rows[i][0] === "S" || rows[i][0] === "X" || rows[i][0] === "F") { hasStyles = true; break; } }
        if (hasStyles) {
            warmMenus(comps["1"]);
            if (STYLE_IDS) { w("STYLE_IDS dropShadow=" + STYLE_IDS.dropShadow + " frameFX=" + STYLE_IDS.frameFX); }
        }
        for (i = 0; i < rows.length; i++) {
            r = rows[i];
            if (r[0] !== "S" && r[0] !== "X" && r[0] !== "F") { continue; }
            var key = r[1] + ":" + r[2], ml = LMAP[key];
            if (!ml) { w("WARN " + r[0] + " row without layer " + key); if (r[0] === "X") { nXFail++; } else { nSFail++; } continue; }
            if (!TAIL[key]) { TAIL[key] = ml; }
            try {
                if (r[0] === "F") {
                    var fkv = kvList(dec(r[3]));
                    for (var fq = 0; fq < fkv.length; fq++) {
                        if (fkv[fq][0] === "fillOpacity") {
                            if (MENU_COMMANDS || !ml.property("ADBE Layer Styles").enabled) { addStyle(ml, "dropShadow").enabled = false; }
                            fillOpacityProp(ml).setValue(Number(fkv[fq][1]));
                        }
                    }
                    continue;
                }
                if (r[0] === "S") {
                    var host = ml;
                    if (r[6] === "copy") {
                        if (!STYLE_IDS) { throw new Error("headless style creation unavailable: " + r[3]); }
                        host = makeCopy(ml, dec(r[7]), TAIL[key]);
                        TAIL[key] = host;
                        nCopy++;
                    }
                    var g = addStyle(host, r[3]);
                    var skv = kvList(dec(r[8]));
                    for (var sq = 0; sq < skv.length; sq++) {
                        try { setAny(g.property(r[3] + "/" + skv[sq][0]), skv[sq][1]); nParam++; }
                        catch (ep) { nParamFail++; w("WARN param " + r[3] + "/" + skv[sq][0] + " " + String(ep)); }
                    }
                    if (r[6] === "copy") {
                        fillOpacityProp(host).setValue(0);
                        try { host.property("ADBE Transform Group").property("ADBE Opacity").expression = "thisLayer.parent.transform.opacity"; } catch (ee) { w("WARN opacity expr " + String(ee)); }
                    }
                    if (r[5] !== "1") { g.enabled = false; }
                    nS++;
                } else {
                    var xc = makeCopy(ml, dec(r[6]), TAIL[key]);
                    TAIL[key] = xc;
                    var xb = blendFrom(dec(r[7]));
                    if (xb !== null) { try { xc.blendingMode = xb; } catch (exb) { } }
                    var fac = num(r[8], 1);
                    try { xc.property("ADBE Transform Group").property("ADBE Opacity").expression = "thisLayer.parent.transform.opacity * " + String(fac); } catch (exe) { }
                    var stacks = dec(r[9]).split("^");
                    for (var sk = 0; sk < stacks.length; sk++) {
                        var parts = stacks[sk].split("~");
                        var xfx = xc.property("ADBE Effect Parade").addProperty(parts[0]);
                        for (var pp = 1; pp < parts.length; pp++) {
                            var at = parts[pp].indexOf("=");
                            try { setAny(xfx.property(Number(parts[pp].substring(0, at))), parts[pp].substring(at + 1)); nParam++; }
                            catch (exp) { nParamFail++; w("WARN fx param " + parts[0] + " " + parts[pp] + " " + String(exp)); }
                        }
                    }
                    if (r[5] !== "1") { xc.enabled = false; }
                    nX++;
                }
            } catch (es) {
                if (r[0] === "X") { nXFail++; } else { nSFail++; }
                w("WARN " + r[0] + " " + key + " " + r[3] + " fail " + String(es));
            }
        }
        w("STYLES ok=" + String(nS) + " fail=" + String(nSFail) + " copies=" + String(nCopy) +
          " fx_copies=" + String(nX) + " fx_fail=" + String(nXFail) +
          " params=" + String(nParam) + " param_fail=" + String(nParamFail));

        // W4: strict-mode reference layer on top of the root comp (id 1).
        // layers.add() lands at index 1 = topmost, exactly what we want.
        // STRICT is a plain KEY (not in DEC/PATH_KEYS), so no decodeURI here.
        var strict = (cfg("STRICT") === "1"), refAdded = false;
        if (refPath && comps["1"]) {
            if ((new File(refPath)).exists) {
                try {
                    var rio = new ImportOptions(new File(refPath));
                    rio.importAs = ImportAsType.FOOTAGE;
                    var refItem = app.project.importFile(rio);
                    var refLayer = comps["1"].layers.add(refItem);
                    try { refLayer.name = "REFERENCE_DO_NOT_EDIT"; } catch (er0) { }
                    try { refLayer.blendingMode = BlendingMode.NORMAL; } catch (er1) { }
                    // Canvas centre of the root comp (was hard-coded 1920,1080).
                    if (!setProp(refLayer, "ADBE Position", [num(comps["1"].width, 0) / 2.0,
                                                             num(comps["1"].height, 0) / 2.0])) { nPosFail++; }
                    // Default hidden; only strict mode turns the eye on.
                    try { refLayer.enabled = strict; } catch (er2) { }
                    try { refLayer.locked = true; } catch (er3) { }
                    refAdded = true;
                } catch (er4) { w("WARN reference footage fail " + String(er4)); }
            } else {
                w("WARN reference png missing " + refPath);
            }
        }
        w("REFERENCE added=" + String(refAdded) + " strict=" + String(strict));
        // W4: Set Matte keeps a layer reference; check it still points at the group mask.
        var smOK = 0, smBad = 0;
        for (i = 0; i < SMREF.length; i++) {
            try {
                var smv = SMREF[i][0].property("ADBE Effect Parade").property(SMREF[i][1]).property(1).value;
                if (smv === SMREF[i][2].index) { smOK++; }
                else { smBad++; SMREF[i][0].property("ADBE Effect Parade").property(SMREF[i][1]).property(1).setValue(SMREF[i][2].index); }
            } catch (eSm) { smBad++; }
        }
        w("SETMATTE_REFS ok=" + String(smOK) + " fixed=" + String(smBad));
        w("ITEMS now=" + String(num(P(app.project, "numItems", 0), 0)));
        organizeGeneratedComps(comps["1"]);
        psdLabelTree(comps["1"],w,clipComps);
        if (cfg("BPC") === "16") { checkDepth("before_save"); }
        app.project.save(new File(aepOut));
        w("SAVED " + aepOut);
        w("DONE");
        SAFE_QUIT = true;
    } catch (err) {
        w("ERROR @line " + String(P(err, "line", "NA")) + " : " + String(err));
    }
}
CFG = readCfg();
var projFile = null, numIt = 0;
try { projFile = app.project.file; } catch (ep) { projFile = null; }
try { numIt = num(P(app.project, "numItems", 0), 0); } catch (en) { numIt = 0; }
if (projFile || numIt > 0) {
    var af = new File(cfg("LOG"));
    try { af.encoding = "UTF-8"; } catch (eA) { }
    try {
        if (af.open("w")) {
            af.write("ISOLATION_ABORT unexpected project file=" + String(projFile) +
                     " numItems=" + String(numIt));
            af.close();
        }
    } catch (eB) { }
} else {
    MAIN();
}
if (SAFE_QUIT || OWNED) {
    try { w("QUIT"); } catch (eq0) { }
    try { app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES); } catch (eq1) { }
    try { app.quit(); } catch (eq2) { }
}
