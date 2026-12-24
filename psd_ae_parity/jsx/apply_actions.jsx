// PURE ASCII / ES3 / GENERATED TEMPLATE - CONFIG_PATH=__CONFIG_PATH__
// ---------------------------------------------------------------------------
// Unified config contract. No path or filename is hardcoded anywhere below.
// Line 1 keeps the legacy CONFIG_PATH token only as a fallback marker for
// runners that inject the path there; BOOT below is the primary mechanism.
// 1) BOOT below is replaced by the runner, when copying this template to an
//    ASCII Temp folder, with the ASCII absolute path of the BOOTSTRAP file.
// 2) The BOOTSTRAP file contains EXACTLY ONE line:
//    CONFIG_PATH=<ASCII absolute path of the cfg file>.
// 3) The cfg file is pure ASCII, UTF-8, LF, one KEY|VALUE per line, no TAB,
//    no comments, no CJK. Path/name VALUEs are percent-encoded
//    (quote(safe="/:")) and restored with decodeURI(). ES3 has no native JSON
//    parser, so the cfg file is NOT real JSON.
// 4) JSX opens BOOT -> reads its first line -> takes CONFIG_PATH -> opens
//    that cfg file with File.open("r") + read(), splits each line on "|",
//    fills CFG[KEY], and decodeURI()s every path/name KEY. Extra KEYs ignored.
//    Backward compatible: if BOOT was not substituted, readCfg() falls back
//    to a CONFIG_PATH= line injected on line 1 of this script.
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

// Runner substitutes this token with the ASCII absolute path of BOOTSTRAP.
var BOOT = "@@BOOTSTRAP@@";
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

// ---- shared readCfg() contract, BOOT-aware variant for apply_actions.jsx.
// ---- ES3: pipe-delimited ASCII only, no native JSON helpers. -------------
function readCfg() {
    var out = {};
    // BOOT holds the ASCII absolute path of the BOOTSTRAP file. The runner
    // substitutes the token when it copies this template to ASCII Temp.
    var bootPath = BOOT;
    if (bootPath === "@@BOOTSTRAP@@" || bootPath.length === 0) {
        // Backward compatible fallback: older runners inject CONFIG_PATH=
        // on line 1 of this script instead of substituting BOOT.
        var first = "";
        try {
            var me = new File($.fileName);
            if (me.open("r")) { first = me.readln(); me.close(); }
        } catch (e0) { first = ""; }
        var at = first.indexOf("CONFIG_PATH=");
        bootPath = (at >= 0) ? tr(first.substring(at + 12)) : "";
    }

    // BOOTSTRAP file holds EXACTLY ONE line: CONFIG_PATH=<cfg abs path>.
    // readCfg() reads only that line, then opens the cfg file.
    var cfgPath = bootPath;
    var bLine = "";
    try {
        var bf = new File(bootPath);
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

// ---- apply_actions.jsx specific helpers ----------------------------------
// Every property read/write is wrapped in try/catch; unreadable -> NA / false.
function findCompById(pid) {
    var n = num(P(app.project, "numItems", 0), 0);
    for (var i = 1; i <= n; i++) {
        var it = null;
        try { it = app.project.item(i); } catch (e0) { it = null; }
        if (it instanceof CompItem && num(P(it, "id", 0), 0) === pid) { return it; }
    }
    return null;
}
function disableLayer(ly) {
    try { ly.enabled = false; return (boolStr(P(ly, "enabled", "NA")) === "0"); }
    catch (e) { return false; }
}
// Returns "" on success, otherwise a short ASCII reason token.
function applyDisable(pid, lidx) {
    var comp = findCompById(pid);
    if (!comp) { return "COMP_NOT_FOUND"; }
    var nl = num(P(comp, "numLayers", 0), 0);
    if (lidx < 1 || lidx > nl) { return "LAYER_OUT_OF_RANGE"; }
    var ly = null;
    try { ly = comp.layer(lidx); } catch (e1) { ly = null; }
    if (!ly) { return "LAYER_NOT_FOUND"; }
    if (!disableLayer(ly)) { return "WRITE_FAILED"; }
    return "";
}
// Scans every CompItem / Layer, matches decoded name, disables, returns hits.
function applyDisableByName(nm) {
    var hit = 0;
    var n = num(P(app.project, "numItems", 0), 0);
    for (var ci = 1; ci <= n; ci++) {
        var it = null;
        try { it = app.project.item(ci); } catch (e0) { it = null; }
        if (!(it instanceof CompItem)) { continue; }
        var nl = num(P(it, "numLayers", 0), 0);
        for (var li = 1; li <= nl; li++) {
            var ly = null;
            try { ly = it.layer(li); } catch (e1) { ly = null; }
            if (!ly) { continue; }
            var lname = String(P(ly, "name", "NA"));
            if (lname === nm && disableLayer(ly)) { hit++; }
        }
    }
    return hit;
}

function MAIN() {
    OWNED = true;
    try { if (typeof app.beginSuppressDialogs === "function") { app.beginSuppressDialogs(); } } catch (e0) { }
    w("START ae=" + String(P(app, "version", "NA")) + " tag=" + cfg("TAG") + " run=" + cfg("RUN_ID"));
    try {
        var aepIn = cfg("AEP_IN"), aepOut = cfg("AEP_OUT"), planPath = cfg("PLAN_PATH");
        if (aepIn.length === 0 || aepOut.length === 0 || planPath.length === 0) {
            w("ERROR missing AEP_IN or AEP_OUT or PLAN_PATH"); return;
        }
        var outF = new File(aepOut);
        var outExists = false;
        try { outExists = outF.exists; } catch (e1) { }
        if (outExists) { w("ERROR AEP_OUT already exists; refusing to overwrite " + esc(aepOut)); return; }

        app.open(new File(aepIn));
        w("OPENED " + esc(aepIn));

        // PLAN_PATH: pure ASCII action file, one action per line, '|' split.
        var pf = new File(planPath);
        var raw = "";
        var planOpened = false;
        try { if (pf.open("r")) { raw = pf.read(); pf.close(); planOpened = true; } }
        catch (e2) { planOpened = false; }
        if (!planOpened) { w("ERROR cannot open PLAN_PATH " + esc(planPath)); return; }
        w("PLAN " + esc(planPath));

        var acts = String(raw).split("\n");
        var nOk = 0, nFail = 0;
        for (var i = 0; i < acts.length; i++) {
            var ln = tr(acts[i]);
            if (ln.length === 0) { continue; }
            if (ln.charAt(0) === "#" || ln.indexOf("//") === 0) { continue; }
            var f = ln.split("|");
            var op = f[0];
            var okFlag = false, why = "NA";
            try {
                if (op === "DISABLE") {
                    var cid = num(f[1], 0), lidx = num(f[2], 0);
                    if (cid < 1 || lidx < 1) { why = "BAD_TARGET " + String(cid) + "/" + String(lidx); }
                    else {
                        var r = applyDisable(cid, lidx);
                        if (r.length === 0) { okFlag = true; } else { why = r; }
                    }
                } else if (op === "DISABLE_BY_NAME") {
                    var nm = "";
                    try { nm = decodeURI(f.length > 1 ? f[1] : ""); }
                    catch (eD) { nm = f.length > 1 ? f[1] : ""; }
                    var hit = applyDisableByName(nm);
                    if (hit > 0) {
                        okFlag = true;
                        w("ACTION_OK DISABLE_BY_NAME " + esc(nm) + " n=" + String(hit));
                    } else { why = "NAME_NOT_FOUND " + esc(nm); }
                } else { why = "UNKNOWN_ACTION " + esc(op); }
            } catch (eA) { why = "EXCEPTION " + String(eA); }
            if (okFlag) {
                nOk++;
                if (op !== "DISABLE_BY_NAME") { w("ACTION_OK DISABLE " + ln); }
            } else {
                nFail++;
                w("ACTION_FAIL:" + why + " " + ln);
            }
        }
        w("ACTIONS ok=" + String(nOk) + " fail=" + String(nFail));
        app.project.save(new File(aepOut));
        w("SAVED " + esc(aepOut));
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
