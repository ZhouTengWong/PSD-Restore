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

// ---- render_frame.jsx specific helpers ------------------------------------
// Hand-rolled serializer. ES3 has no native JSON helpers; never use one here.
function ser(o, d) {
    d = d || 0;
    if (d > 3) { return "..."; }
    if (o === null || o === undefined) { return String(o); }
    if (typeof o !== "object") { return String(o); }
    var a = [];
    for (var k in o) {
        try { a.push(String(k) + "=" + ser(o[k], d + 1)); } catch (e) { a.push(String(k) + "=NA"); }
    }
    return "{" + a.join("; ") + "}";
}
// Prefer the built-in TIFF output module template, same discovery loop as
// ae_render_junei.jsx (om.templates + regex). TIFF first, PNG as fallback.
function pickTemplate(om) {
    var tpls = [];
    try { tpls = om.templates; } catch (e0) { return ""; }
    if (!tpls) { return ""; }
    var i;
    for (i = 0; i < tpls.length; i++) { try { if (/tiff/i.test(tpls[i])) { return String(tpls[i]); } } catch (e1) { } }
    for (i = 0; i < tpls.length; i++) { try { if (/png/i.test(tpls[i])) { return String(tpls[i]); } } catch (e2) { } }
    return "";
}
// Find a CompItem by COMP (decoded name) or by COMP_ID (plain integer).
function findComp() {
    var wantName = cfg("COMP");
    var wantId = cfgN("COMP_ID", 0);
    var n = num(P(app.project, "numItems", 0), 0);
    for (var i = 1; i <= n; i++) {
        var it = null;
        try { it = app.project.item(i); } catch (e0) { it = null; }
        if (!it) { continue; }
        if (!(it instanceof CompItem)) { continue; }
        try { if (wantName.length > 0 && String(P(it, "name", "")) === wantName) { return it; } } catch (e1) { }
        try { if (wantId > 0 && num(P(it, "id", 0), 0) === wantId) { return it; } } catch (e2) { }
    }
    return null;
}

function MAIN() {
    OWNED = true;
    try { if (typeof app.beginSuppressDialogs === "function") { app.beginSuppressDialogs(); } } catch (e0) { }
    w("START ae=" + String(P(app, "version", "NA")) + " tag=" + cfg("TAG") + " run=" + cfg("RUN_ID"));
    try {
        var aep = cfg("AEP_IN");
        var outbase = cfg("OUTBASE");
        if (aep.length === 0 || outbase.length === 0) { w("ERROR missing AEP_IN or OUTBASE"); return; }
        app.open(new File(aep));
        w("OPENED " + esc(aep));
        var comp = findComp();
        if (!comp) {
            w("COMP_NOT_FOUND id=" + String(cfgN("COMP_ID", 0)) + " name=" + esc(cfg("COMP")));
            return;
        }
        w("COMP id=" + String(num(P(comp, "id", 0), 0)) + " name=" + esc(P(comp, "name", "NA")) +
          " size=" + String(num(P(comp, "width", 0), 0)) + "x" + String(num(P(comp, "height", 0), 0)) +
          " layers=" + String(num(P(comp, "numLayers", 0), 0)) +
          " fd=" + String(num(P(comp, "frameDuration", 0), 0)));
        var rq = app.project.renderQueue;
        var nq = num(P(rq, "numItems", 0), 0);
        for (var r = nq; r >= 1; r--) { try { rq.item(r).remove(); } catch (er) { } }
        var rqi = rq.items.add(comp);
        try { rqi.timeSpanStart = 0; } catch (e3) { }
        try { rqi.timeSpanDuration = num(P(comp, "frameDuration", 0), 0); } catch (e4) { }
        var om = rqi.outputModule(1);
        var pick = pickTemplate(om);
        if (pick.length > 0) {
            try { om.applyTemplate(pick); w("APPLIED " + pick); }
            catch (e5) { w("APPLY_FAIL " + pick); }
        } else {
            try { om.setSettings({ "Format": "TIFF Sequence" }); w("SETSETTINGS TIFF Sequence"); }
            catch (e6) { w("SETSETTINGS_FAIL"); }
        }
        try {
            w("OM_SETTINGS " + ser(om.getSettings(GetSettingsFormat.STRING)).substring(0, 1200));
        } catch (e7) { w("OM_SETTINGS {}"); }
        try { om.file = new File(outbase + "_[#####]"); } catch (e8) { w("ERROR cannot set om.file"); return; }
        w("OM_FILE " + esc(P(om.file, "fsName", "NA")));
        rq.render();
        w("RENDERED status=" + enumStr(P(rqi, "status", "NA")));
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
