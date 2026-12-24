// PURE ASCII / ES3 / GENERATED TEMPLATE - CONFIG_PATH=__CONFIG_PATH__
// ---------------------------------------------------------------------------
// Unified config contract. This prologue is byte-identical in all 4 templates.
// 1) The runner rewrites line 1 above: __CONFIG_PATH__ becomes an ASCII
//    absolute path. No path or filename is hardcoded anywhere below.
// 2) That path may point to the KEY|VALUE payload directly, or to a boot
//    config file (pure ASCII, UTF-8, LF, one key=value line per line, no TAB,
//    no comments, no CJK) whose own line 1 is
//    CONFIG_PATH=<ASCII absolute path to the payload>.
// 3) The payload is pure ASCII, LF, one KEY|VALUE per line, no comments.
//    Path/name VALUEs are percent-encoded (quote(safe="/:")) and restored
//    with decodeURI(). ES3 has no native JSON parser, so the payload is NOT real JSON.
// 4) readCfg() reads only that bootstrap line, opens the payload with
//    File.open("r") + read(), splits each line on "|", fills CFG[KEY], and
//    decodeURI()s every path/name KEY. Extra KEYs are ignored by templates.
// 5) KEYs decoded: PSD AEP_IN AEP_OUT COMP OUTBASE LOG TSV MATTE PLAN_PATH
//    MATTE_NAME DISABLE_NAMES IMPORT_AS.
//    KEYs kept plain: COMP_ID TAG RUN_ID PARENT_COMP_ID SRC_COMP_ID
//    LAYER_INDEX MASK_INDEX X1 Y1 X2 Y2.
// ---------------------------------------------------------------------------
// HARD RAILS
// * Never create a blank project; a project is obtained only through
//   app.open(new File(...)). Before any AE work require project.file empty
//   AND numItems == 0, otherwise write ISOLATION_ABORT to LOG and stop at
//   once: nothing is closed, saved or quit in that branch.
// * Dialog suppression is switched on and never switched off.
// * On success only: close(CloseOptions.DO_NOT_SAVE_CHANGES), then quit().
// * AEP is saved with app.project.save(new File(AEP_OUT)); AEP_OUT must be
//   a NEW filename (the template refuses to overwrite an existing file).
// * ES3 only: no native JSON helpers; (new Date()).getTime();
//   String(e) for errors; Number()->String() for enums; every property read
//   and write wrapped in try/catch with "NA" as the fallback.
// ---------------------------------------------------------------------------

var CFG = {};
var LINES = [], ROWS = [], T0 = (new Date()).getTime();
var SAFE_QUIT = false, OWNED = false;

function tr(s) {
    try {
        var t = String(s);
        var a = 0, b = t.length;
        while (a < b && (t.charCodeAt(a) === 32 || t.charCodeAt(a) === 9 ||
                         t.charCodeAt(a) === 10 || t.charCodeAt(a) === 13)) { a++; }
        while (b > a && (t.charCodeAt(b - 1) === 32 || t.charCodeAt(b - 1) === 9 ||
                         t.charCodeAt(b - 1) === 10 || t.charCodeAt(b - 1) === 13)) { b--; }
        return t.substring(a, b);
    } catch (e) { return String(s); }
}
function nowS() { return (((new Date()).getTime() - T0) / 1000).toFixed(1) + "s"; }
function w(s) {
    LINES.push(nowS() + " | " + String(s));
    var f = new File(cfg("LOG"));
    try { f.encoding = "UTF-8"; } catch (eEnc) { }
    try {
        if (f.open("w")) { f.write(LINES.join("\n")); f.close(); }
    } catch (e) { }
}
function esc(s) {
    try { return String(s === null || s === undefined ? "NA" : s).replace(/[\t\r\n]/g, " "); }
    catch (e) { return "NA"; }
}
function num(v, d) {
    try { if (v === null || v === undefined || isNaN(Number(v))) { return d; } return Number(v); }
    catch (e) { return d; }
}
function P(o, p, d) {
    try { var v = o[p]; if (v === null || v === undefined) { return d; } return v; }
    catch (e) { return d; }
}
function enumStr(v) {
    try {
        if (v === null || v === undefined) { return "NA"; }
        var n = Number(v);
        if (!isNaN(n)) { return String(n); }
        return String(v);
    } catch (e) { return "NA"; }
}
function boolStr(v) {
    try { if (v === null || v === undefined || v === "NA") { return "NA"; } return v ? "1" : "0"; }
    catch (e) { return "NA"; }
}
function f3(v) {
    try { if (v === null || v === undefined || isNaN(Number(v))) { return "NA"; } return Number(v).toFixed(3); }
    catch (e) { return "NA"; }
}
function cfg(k) { return P(CFG, k, ""); }
function cfgN(k, d) { return num(P(CFG, k, undefined), d); }
function row(a) { ROWS.push(a.join("\t")); }
function writeTSV(path) {
    var f = new File(path);
    try { f.encoding = "UTF-8"; } catch (eEnc) { }
    try {
        if (f.open("w")) { f.write(ROWS.join("\n")); f.close(); w("WROTE " + esc(path) + " rows=" + String(ROWS.length)); return true; }
    } catch (e) { }
    w("ERROR cannot write TSV");
    return false;
}

// ---- shared readCfg(): byte-identical in import_psd / render_frame /
// ---- dump_structure / geometry_v5. ES3: pipe-delimited ASCII only. ----
function readCfg() {
    var out = {};
    var first = "";
    try {
        var me = new File($.fileName);
        if (me.open("r")) { first = me.readln(); me.close(); }
    } catch (e0) { first = ""; }
    var at = first.indexOf("CONFIG_PATH=");
    var boot = (at >= 0) ? tr(first.substring(at + 12)) : "";

    // Boot file: read ONLY line 1. If it is CONFIG_PATH=<p>, hop to <p>.
    var cfgPath = boot;
    var bLine = "";
    try {
        var bf = new File(boot);
        if (bf.open("r")) { bLine = bf.readln(); bf.close(); }
    } catch (e1) { bLine = ""; }
    bLine = tr(bLine);
    if (bLine.indexOf("CONFIG_PATH=") === 0) { cfgPath = tr(bLine.substring(12)); }

    out.CONFIG_PATH = cfgPath;
    var f = new File(cfgPath);
    var txt = "";
    try { if (f.open("r")) { txt = f.read(); f.close(); } } catch (e2) { txt = ""; }
    var arr = txt.split("\n");
    var DEC = "|PSD|AEP_IN|AEP_OUT|COMP|OUTBASE|LOG|TSV|MATTE|PLAN_PATH|MATTE_NAME|DISABLE_NAMES|IMPORT_AS|";
    for (var i = 0; i < arr.length; i++) {
        var ln = tr(arr[i]);
        if (ln.length === 0) { continue; }
        if (ln.charAt(0) === "#" || ln.indexOf("//") === 0) { continue; }
        var parts = ln.split("|");
        var sep = "|";
        if (parts.length < 2) { parts = ln.split("="); sep = "="; }
        if (parts.length < 2) { continue; }
        var k = tr(parts[0]);
        var v = parts.slice(1).join(sep);
        if (k.length === 0 || k === "CONFIG_PATH") { continue; }
        if (DEC.indexOf("|" + k + "|") >= 0) {
            try { v = decodeURI(v); } catch (e3) { }
        }
        out[k] = v;
    }
    return out;
}

// ---- geometry_v5.jsx specific helpers -------------------------------------
// GEOMETRY-ONLY: modify ONE existing mask shape. Coordinates are NOT derived
// inside this template: X1/Y1/X2/Y2 are supplied by the runner from the
// external descriptor plan (PLAN_PATH is logged only for traceability).
// ES3 PITFALL: shape.vertices is a COPY. Changing elements one by one has no
// effect. The WHOLE array must be re-assigned (sh.vertices = newArr) before
// sp.setValue(sh). Three proven methods (A/B/C) are tried in that order.
// Clone an array of [x,y] pairs (Shape.vertices / inTangents / outTangents).
function arr2(v) {
    var out = [];
    try {
        if (!v || v.length === undefined) { return out; }
        for (var i = 0; i < v.length; i++) {
            out.push([num(P(v[i], 0, 0), 0), num(P(v[i], 1, 0), 0)]);
        }
    } catch (e) { }
    return out;
}
function vertsStr(v) {
    var a = arr2(v);
    if (a.length === 0) { return "EMPTY"; }
    var out = [];
    for (var i = 0; i < a.length; i++) {
        out.push(f3(a[i][0]) + "," + f3(a[i][1]));
    }
    return out.join(";");
}
function mn(a) { var m = a[0]; for (var i = 1; i < a.length; i++) { if (a[i] < m) { m = a[i]; } } return m; }
function mx(a) { var m = a[0]; for (var i = 1; i < a.length; i++) { if (a[i] > m) { m = a[i]; } } return m; }
function findCompById(pid) {
    var n = num(P(app.project, "numItems", 0), 0);
    for (var i = 1; i <= n; i++) {
        var it = null;
        try { it = app.project.item(i); } catch (e0) { it = null; }
        if (it instanceof CompItem && num(P(it, "id", 0), 0) === pid) { return it; }
    }
    return null;
}
// Optional read-only census of the whole project stack (same C/L layout as
// ae_import_junei.jsx). Only emitted when TSV is present in CFG.
function dumpStack() {
    ROWS = [];
    var nItems = num(P(app.project, "numItems", 0), 0);
    var comps = [];
    for (var i = 1; i <= nItems; i++) {
        var it = null;
        try { it = app.project.item(i); } catch (e0) { it = null; }
        if (it instanceof CompItem) { comps.push(it); }
    }
    for (var k = 0; k < comps.length; k++) {
        var comp = comps[k];
        var cid = num(P(comp, "id", 0), 0);
        var nl = num(P(comp, "numLayers", 0), 0);
        row(["C", String(cid), esc(P(comp, "name", "NA")),
             String(num(P(comp, "width", 0), 0)), String(num(P(comp, "height", 0), 0)),
             String(nl), String(num(P(comp, "duration", 0), 0)).substring(0, 12)]);
        for (var j = 1; j <= nl; j++) {
            var ly = null;
            try { ly = comp.layer(j); } catch (e1) { continue; }
            if (!ly) { continue; }
            var srcName = "NA", srcKind = "NA", srcW = 0, srcH = 0, srcCompId = 0;
            try {
                var s = ly.source;
                if (s) {
                    srcName = esc(P(s, "name", "NA"));
                    srcKind = (s instanceof CompItem) ? "COMP" :
                              ((s instanceof FootageItem) ? "FOOTAGE" : "OTHER");
                    if (srcKind === "COMP") { srcCompId = num(P(s, "id", 0), 0); }
                    srcW = num(P(s, "width", 0), 0);
                    srcH = num(P(s, "height", 0), 0);
                }
            } catch (e2) { srcName = "NA"; }
            var cls = "NA", enabled = "NA", blend = "NA", opacity = "NA", masks = 0;
            try {
                cls = (ly instanceof ShapeLayer) ? "ShapeLayer" :
                      ((ly instanceof TextLayer) ? "TextLayer" :
                       ((ly instanceof AVLayer) ? "AVLayer" : "Layer"));
            } catch (e3) { }
            try { enabled = boolStr(ly.enabled); } catch (e4) { }
            try { blend = enumStr(ly.blendingMode); } catch (e5) { }
            try { opacity = String(num(ly.transform.opacity.value, "NA")); } catch (e6) { }
            try { masks = num(ly.property("ADBE Mask Parade").numProperties, 0); } catch (e7) { }
            row(["L", String(cid), String(j), esc(P(ly, "name", "NA")), cls, enabled,
                 blend, opacity, srcName, srcKind, String(srcW), String(srcH),
                 String(srcCompId), String(masks)]);
        }
    }
}

function MAIN() {
    OWNED = true;
    try { if (typeof app.beginSuppressDialogs === "function") { app.beginSuppressDialogs(); } } catch (e0) { }
    w("START ae=" + String(P(app, "version", "NA")) + " tag=" + cfg("TAG") + " run=" + cfg("RUN_ID"));

    var COMP_ID = cfgN("COMP_ID", -1);
    var LAYER_IDX = cfgN("LAYER_INDEX", -1);
    var MASK_IDX = cfgN("MASK_INDEX", -1);
    var X1 = cfgN("X1", NaN), Y1 = cfgN("Y1", NaN);
    var X2 = cfgN("X2", NaN), Y2 = cfgN("Y2", NaN);
    if (isNaN(COMP_ID) || isNaN(LAYER_IDX) || isNaN(MASK_IDX) ||
        isNaN(X1) || isNaN(Y1) || isNaN(X2) || isNaN(Y2)) {
        w("ERROR non-numeric config field"); return;
    }
    w("CONFIG compId=" + String(COMP_ID) + " layerIndex=" + String(LAYER_IDX) +
      " maskIndex=" + String(MASK_IDX) + " x1=" + f3(X1) + " y1=" + f3(Y1) +
      " x2=" + f3(X2) + " y2=" + f3(Y2));
    var plan = cfg("PLAN_PATH");
    if (plan.length > 0) { w("PLAN " + esc(plan)); }

    try {
        var aepIn = cfg("AEP_IN");
        var aepOut = cfg("AEP_OUT");
        if (aepIn.length === 0 || aepOut.length === 0) { w("ERROR missing AEP_IN or AEP_OUT"); return; }
        var fOut = new File(aepOut);
        var outExists = false;
        try { outExists = fOut.exists; } catch (e1) { }
        if (outExists) { w("ERROR AEP_OUT already exists; refusing to overwrite " + esc(aepOut)); return; }

        app.open(new File(aepIn));
        w("OPENED " + esc(aepIn));
        w("NUM_ITEMS " + String(num(P(app.project, "numItems", 0), 0)));

        var comp = findCompById(COMP_ID);
        if (!comp) { w("ERROR compId not found: " + String(COMP_ID)); return; }
        var ly = null;
        try { ly = comp.layer(LAYER_IDX); } catch (eL) { ly = null; }
        if (!ly) { w("ERROR layerIndex not found: " + String(LAYER_IDX)); return; }
        var mp = null;
        try { mp = ly.property("ADBE Mask Parade"); } catch (eM) { mp = null; }
        var mask = null;
        try { mask = mp ? mp.property(MASK_IDX) : null; } catch (eMp) { mask = null; }
        if (!mask) { w("ERROR maskIndex not found: " + String(MASK_IDX)); return; }
        var sp = null;
        try { sp = mask.property("ADBE Mask Shape"); } catch (eS) { sp = null; }
        if (!sp) { w("ERROR ADBE Mask Shape property not found"); return; }

        w("TARGET comp=" + esc(P(comp, "name", "NA")) + " layer=" + esc(P(ly, "name", "NA")) +
          " mask=" + esc(P(mask, "name", "NA")) +
          " maskMode=" + enumStr(P(mask, "maskMode", "NA")) +
          " inverted=" + boolStr(P(mask, "inverted", "NA")) +
          " numKeys=" + String(num(P(sp, "numKeys", -1), -1)));

        var sh0 = null;
        try { sh0 = sp.value; } catch (eS0) { sh0 = null; }
        var oldV = arr2(P(sh0, "vertices", []));
        var oldIn = arr2(P(sh0, "inTangents", []));
        var oldOut = arr2(P(sh0, "outTangents", []));
        var oldClosed = P(sh0, "closed", true);
        if (oldV.length < 1) { w("ERROR empty shape vertices"); return; }
        w("VERTICES_BEFORE " + vertsStr(oldV));
        w("BEFORE_SHAPE inTangents=" + vertsStr(oldIn) +
          " outTangents=" + vertsStr(oldOut) + " closed=" + boolStr(oldClosed));

        // Map each existing corner onto the bounds supplied by the runner.
        // X2 replaces the x upper bound; everything else comes from X1/Y1/Y2
        // and the old vertices themselves (no hardcoded coordinate here).
        var xs = [], ys = [];
        for (var i = 0; i < oldV.length; i++) { xs.push(oldV[i][0]); ys.push(oldV[i][1]); }
        var oxmin = mn(xs), oxmax = mx(xs), oymin = mn(ys), oymax = mx(ys);
        var newArr = [];
        for (var j = 0; j < oldV.length; j++) {
            var vx = oldV[j][0], vy = oldV[j][1];
            var nx = (Math.abs(vx - oxmin) <= Math.abs(vx - oxmax)) ? X1 : X2;
            var ny = (Math.abs(vy - oymin) <= Math.abs(vy - oymax)) ? Y1 : Y2;
            newArr.push([nx, ny]);
        }
        var expected = vertsStr(newArr);
        w("EXPECTED_VERTS " + expected);

        var method = "NONE";
        // METHOD A: clone property.value, WHOLE-ARRAY assign, then setValue.
        try {
            var shA = sp.value;
            shA.vertices = newArr;              // whole re-assignment (ES3 pitfall)
            sp.setValue(shA);
            var vA = vertsStr(sp.value.vertices);
            w("METHOD_A sh.vertices=newArr; sp.setValue(sh) -> READBACK " + vA);
            if (vA === expected) { method = "A"; }
        } catch (eA) { w("METHOD_A_EXC " + String(eA)); }

        // METHOD B: fresh Shape object with cloned tangent fields.
        if (method === "NONE") {
            try {
                var shB = new Shape();
                shB.vertices = newArr;
                shB.inTangents = oldIn;
                shB.outTangents = oldOut;
                shB.closed = oldClosed;
                sp.setValue(shB);
                var vB = vertsStr(sp.value.vertices);
                w("METHOD_B new Shape(); sp.setValue(newShape) -> READBACK " + vB);
                if (vB === expected) { method = "B"; }
            } catch (eB) { w("METHOD_B_EXC " + String(eB)); }
        }

        // METHOD C: plain object cloned from property.value fields.
        if (method === "NONE") {
            try {
                var src = sp.value;
                var obj = {};
                obj.vertices = newArr;
                obj.inTangents = arr2(P(src, "inTangents", []));
                obj.outTangents = arr2(P(src, "outTangents", []));
                obj.closed = P(src, "closed", true);
                sp.setValue(obj);
                var vC = vertsStr(sp.value.vertices);
                w("METHOD_C cloned Shape fields; sp.setValue(obj) -> READBACK " + vC);
                if (vC === expected) { method = "C"; }
            } catch (eC) { w("METHOD_C_EXC " + String(eC)); }
        }

        if (method === "NONE") {
            w("ERROR setValue did not yield the expected vertices; NOT saving AEP");
            return;
        }
        var shAfter = null;
        try { shAfter = sp.value; } catch (eS2) { shAfter = null; }
        var afterV = vertsStr(P(shAfter, "vertices", []));
        w("VERTICES_AFTER " + afterV);
        w("METHOD_EFFECTIVE " + method + " setValue_applied=1 readback_matches_expected=" +
          (afterV === expected ? "1" : "0"));
        w("AFTER_SHAPE inTangents=" + vertsStr(P(shAfter, "inTangents", [])) +
          " outTangents=" + vertsStr(P(shAfter, "outTangents", [])) +
          " closed=" + boolStr(P(shAfter, "closed", "NA")));
        w("SHAPE_FIELDS_PRESERVED inTangents_same=" +
          (vertsStr(oldIn) === vertsStr(P(shAfter, "inTangents", []))) +
          " outTangents_same=" + (vertsStr(oldOut) === vertsStr(P(shAfter, "outTangents", []))) +
          " closed_same=" + (boolStr(oldClosed) === boolStr(P(shAfter, "closed", "NA"))));
        w("GEOMETRY_ONLY +0 layer / +0 precomp / +0 nesting / +0 track matte");

        var tsv = cfg("TSV");
        if (tsv.length > 0) {
            dumpStack();
            if (!writeTSV(tsv)) { return; }
        }
        app.project.save(new File(aepOut));
        w("SAVED " + esc(aepOut));
        w("DONE");
        SAFE_QUIT = true;
    } catch (err) {
        w("ERROR @line " + String(P(err, "line", "NA")) + " : " + String(err));
    }
}

// ---- HARD SAFETY RAIL: startup isolation check, before any AE work -------
CFG = readCfg();
var projFile = null, numIt = 0;
try { projFile = app.project.file; } catch (ep) { projFile = null; }
try { numIt = num(P(app.project, "numItems", 0), 0); } catch (en) { numIt = 0; }
if (projFile || numIt > 0) {
    var af = new File(cfg("LOG"));
    try { af.encoding = "UTF-8"; } catch (eAEnc) { }
    try {
        if (af.open("w")) {
            af.write("ISOLATION_ABORT unexpected project: file=" + String(projFile) +
                     " numItems=" + String(numIt) +
                     " ; refusing to open; nothing closed, saved or quit");
            af.close();
        }
    } catch (ea) { }
    // no close(), no save(), no quit() in this branch
} else {
    MAIN();
}
if (SAFE_QUIT || OWNED) {
    try { w("QUIT"); } catch (eqw) { }
    try { app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES); } catch (eq1) { }
    try { app.quit(); } catch (eq2) { }
}
