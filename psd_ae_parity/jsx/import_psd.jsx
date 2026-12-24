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

// ---- import_psd.jsx specific helpers -------------------------------------
function importAsFromCfg() {
    var d = null;
    try { d = ImportAsType.COMP_CROPPED_LAYERS; } catch (e0) { d = null; }
    var n = tr(cfg("IMPORT_AS"));
    try {
        if (n === "COMP") { d = ImportAsType.COMP; }
        else if (n === "FOOTAGE") { d = ImportAsType.FOOTAGE; }
        else if (n === "COMP_CROPPED_LAYERS") { d = ImportAsType.COMP_CROPPED_LAYERS; }
        else if (n === "PROJECT") { d = ImportAsType.PROJECT; }
    } catch (e1) { }
    return d;
}
// Full comp/layer stack dump, same C/L idea as ae_import_junei.jsx.
// Everything is parameterized: TSV path comes from CFG, no fixed name/id.
function dumpStack() {
    ROWS = [];
    var nItems = num(P(app.project, "numItems", 0), 0);
    var comps = [], nComp = 0, nLayer = 0;
    for (var i = 1; i <= nItems; i++) {
        var it = null;
        try { it = app.project.item(i); } catch (ei) { it = null; }
        if (it instanceof CompItem) { comps.push(it); }
    }
    for (var k = 0; k < comps.length; k++) {
        var comp = comps[k];
        var cid = num(P(comp, "id", 0), 0);
        var nl = num(P(comp, "numLayers", 0), 0);
        row(["C", String(cid), esc(P(comp, "name", "NA")),
             String(num(P(comp, "width", 0), 0)), String(num(P(comp, "height", 0), 0)),
             String(nl), String(num(P(comp, "duration", 0), 0)).substring(0, 12)]);
        nComp++;
        for (var j = 1; j <= nl; j++) {
            var ly = null;
            try { ly = comp.layer(j); } catch (el) { continue; }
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
            } catch (es) { srcName = "NA"; }
            var cls = "NA", enabled = "NA", blend = "NA", opacity = "NA", masks = 0;
            try {
                cls = (ly instanceof ShapeLayer) ? "ShapeLayer" :
                      ((ly instanceof TextLayer) ? "TextLayer" :
                       ((ly instanceof AVLayer) ? "AVLayer" : "Layer"));
            } catch (ec) { }
            try { enabled = boolStr(ly.enabled); } catch (e2) { }
            try { blend = enumStr(ly.blendingMode); } catch (e3) { }
            try { opacity = String(num(ly.transform.opacity.value, "NA")); } catch (e4) { }
            try { masks = num(ly.property("ADBE Mask Parade").numProperties, 0); } catch (e5) { }
            row(["L", String(cid), String(j), esc(P(ly, "name", "NA")), cls, enabled,
                 blend, opacity, srcName, srcKind, String(srcW), String(srcH),
                 String(srcCompId), String(masks)]);
            nLayer++;
        }
    }
    var tsv = cfg("TSV");
    if (tsv.length === 0) {
        w("TSV_SKIPPED comps=" + String(nComp) + " layers=" + String(nLayer));
        return;
    }
    writeTSV(tsv);
}

// @include-psd-layer-labels
function MAIN() {
    OWNED = true;
    try { if (typeof app.beginSuppressDialogs === "function") { app.beginSuppressDialogs(); } } catch (e0) { }
    w("START ae=" + String(P(app, "version", "NA")) + " tag=" + cfg("TAG") + " run=" + cfg("RUN_ID"));
    try {
        var psd = cfg("PSD");
        var aepOut = cfg("AEP_OUT");
        if (psd.length === 0 || aepOut.length === 0) { w("ERROR missing PSD or AEP_OUT"); return; }
        var psdF = new File(psd);
        var psdExists = false;
        try { psdExists = psdF.exists; } catch (e1) { }
        if (!psdExists) { w("ERROR PSD not found " + esc(psd)); return; }
        var outF = new File(aepOut);
        var outExists = false;
        try { outExists = outF.exists; } catch (e2) { }
        if (outExists) { w("ERROR AEP_OUT already exists " + esc(aepOut)); return; }

        // The isolation rail guarantees an empty project here; importing
        // a PSD is ImportOptions + importFile, NOT a project creation call.
        var io = new ImportOptions(new File(psd));
        try { io.importAs = importAsFromCfg(); } catch (eIa) { }
        w("OPENED " + esc(psd));
        var imported = app.project.importFile(io);
        w("IMPORTED " + String(num(P(app.project, "numItems", 0), 0)) + " items");
        w("IMPORT_AS " + enumStr(P(io, "importAs", "NA")) + " name=" + esc(P(imported, "name", "NA")));
        dumpStack();
        if (imported instanceof CompItem) { psdLabelTree(imported,w); }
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
