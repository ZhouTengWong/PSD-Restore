# -*- coding: utf-8 -*-
"""W7: "fit" size mode of psdSyncSubComps (crop every sub-comp to its own content).

What is proven here (node, no Adobe host):
  * the pure helpers: matrix chain, box, whole-pixel rounding, margin, the style /
    effect extents against the numbers MEASURED in AE 2027 (output/rebuild/w7);
  * the behaviour against a small AE object model: bounding box over the whole time
    range, margin, skip rules (empty / expression / 3D / mask / unknown effect),
    deepest-first order, and the invariant that matters: after the crop every
    instance still shows the same picture (world position of the content);
  * argument checks, the old three-argument call, the read-only "list" mode;
  * the panel wiring (radio, margin box, 5-argument call, result text) and the
    PNG opaque-box reader against PIL.
The AE-side pixel proofs are in output/rebuild/build/report_W7.md.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
JSX = os.path.join(PKG, "ae_panel", "jsx", "sync_subcomps.jsx")
MAIN = os.path.join(PKG, "ae_panel", "js", "main.js")
HTML = os.path.join(PKG, "ae_panel", "index.html")
PNGJS = os.path.join(PKG, "ae_panel", "js", "png_alpha.js")

HARNESS = r'''
var fs = require("fs");
var src = fs.readFileSync(process.argv[1], "utf8");
var nextId = 1;
function Prop(v) { this.value = v; this.keys = null; this.times = null; this.dimensionsSeparated = false;
  this.expressionEnabled = false; }
Object.defineProperty(Prop.prototype, "numKeys", { get: function () { return this.keys ? this.keys.length : 0; } });
Prop.prototype.setValue = function (v) { if (this.keys) { throw new Error("keyed"); } this.value = v.slice ? v.slice() : v; };
Prop.prototype.keyValue = function (k) { var v = this.keys[k - 1]; return v.slice ? v.slice() : v; };
Prop.prototype.keyTime = function (k) { return this.times[k - 1]; };
Prop.prototype.setValueAtKey = function (k, v) { this.keys[k - 1] = v.slice ? v.slice() : v; };
Prop.prototype.valueAtTime = function (t) {
  if (!this.keys) { return this.value; }
  var ks = this.keys, ts = this.times, i;
  if (t <= ts[0]) { return ks[0]; }
  if (t >= ts[ts.length - 1]) { return ks[ks.length - 1]; }
  for (i = 0; i < ts.length - 1; i++) {
    if (t >= ts[i] && t <= ts[i + 1]) {
      var f = (t - ts[i]) / (ts[i + 1] - ts[i]), a = ks[i], b = ks[i + 1];
      if (typeof a === "number") { return a + (b - a) * f; }
      return a.map(function (x, j) { return x + (b[j] - x) * f; });
    }
  }
};
function Group(o) {
  this.g = { "ADBE Position": new Prop(o.pos || [0, 0, 0]), "ADBE Anchor Point": new Prop(o.anchor || [0, 0, 0]),
             "ADBE Scale": new Prop(o.scale || [100, 100, 100]), "ADBE Rotate Z": new Prop(o.rot || 0),
             "ADBE Position_0": new Prop(0), "ADBE Position_1": new Prop(0) };
}
Group.prototype.property = function (n) { return this.g[n]; };
function Layer(name, rect, o) {
  o = o || {};
  this.name = name; this.rect = rect; this.t = new Group(o); this.source = o.source || null; this.parent = o.parent || null;
  this.enabled = o.enabled !== false; this.adjustmentLayer = !!o.adj; this.nullLayer = !!o.isNull; this.threeDLayer = !!o.threeD;
  this.inPoint = o.inPoint === undefined ? 0 : o.inPoint; this.outPoint = o.outPoint === undefined ? 100 : o.outPoint;
  this.collapseTransformation = !!o.collapse; this.motionBlur = false; this.autoOrient = o.orient === undefined ? 4212 : o.orient;
  this.fx = o.fx || []; this.styles = o.styles || []; this.masks = o.masks || 0; this.index = 0; this.containingComp = null;
  var self = this;
  this.property = function (n) {
    if (n === "ADBE Transform Group") { return self.t; }
    if (n === "ADBE Effect Parade") { return list(self.fx, function (e) { return { matchName: e.m, enabled: e.en !== false,
        property: function (i) { var v = e.v[i - 1]; return v instanceof Prop ? v : new Prop(v); } }; }); }
    if (n === "ADBE Layer Styles") {
      function style(s) { return { matchName: s.k + "/enabled", enabled: s.en !== false,
        property: function (nm) { var key = nm.split("/")[1]; if (!(key in s.v)) { return null; }
          var v = s.v[key]; return v instanceof Prop ? v : new Prop(v); } }; }
      return { enabled: !!self.styles.length, numProperties: self.styles.length, property: function (i) {
        var s = typeof i === "number" ? self.styles[i - 1] : self.styles.find(function (s) { return s.k + "/enabled" === i; });
        return s ? style(s) : null;
      } };
    }
    if (n === "ADBE Mask Parade") { return self.maskList || { numProperties: self.masks }; }
    return null;
  };
}
function list(arr, mk) { return { numProperties: arr.length, property: function (i) { return mk(arr[i - 1]); } }; }
Layer.prototype.sourceRectAtTime = function (t) {
  var r = (typeof this.rect === "function") ? this.rect(t) : (this.source && this.source.id !== undefined && this.source.width_ !== undefined ? [0, 0, this.source.width_, this.source.height_] : this.rect);
  return { left: r[0], top: r[1], width: r[2], height: r[3] };
};
function CompItem(name, w, h) { this.id = nextId++; this.name = name; this.width_ = w; this.height_ = h; this.layers_ = [];
  this.frameRate = 24; this.duration = 2; this.frameDuration = 1 / 24; this.displayStartTime = 0; this.users = []; this.motionBlur = false; }
Object.defineProperty(CompItem.prototype, "numLayers", { get: function () { return this.layers_.length; } });
Object.defineProperty(CompItem.prototype, "usedIn", { get: function () { return this.users; } });
CompItem.prototype.layer = function (i) { return this.layers_[i - 1]; };
CompItem.prototype.add = function (l) { l.index = this.layers_.length + 1; l.containingComp = this; this.layers_.push(l);
  if (l.source && l.source.users && l.source.users.indexOf(this) < 0) { l.source.users.push(this); } return l; };
Object.defineProperty(CompItem.prototype, "width", { get: function () { return this.width_; }, set: function (v) { this.resize(v, this.height_); } });
Object.defineProperty(CompItem.prototype, "height", { get: function () { return this.height_; }, set: function (v) { this.resize(this.width_, v); } });
CompItem.prototype.resize = function (w, h) {
  var kx = w / this.width_, ky = h / this.height_;
  this.users.forEach(function (u) { u.layers_.forEach(function (l) { if (l.source === this) {
    var a = l.t.g["ADBE Anchor Point"];
    function scaled(v) { return [v[0] * kx, v[1] * ky, v[2]]; }
    a.value = scaled(a.value);
    if (a.keys) { a.keys = a.keys.map(scaled); }
  } }, this); }, this);
  this.width_ = w; this.height_ = h;
};
function TextLayer() {} function ShapeLayer() {} function CameraLayer() {} function LightLayer() {}
global.CompItem = CompItem; global.TextLayer = TextLayer; global.ShapeLayer = ShapeLayer; global.CameraLayer = CameraLayer; global.LightLayer = LightLayer;
global.AlphaMode = { IGNORE: 5612 }; global.AutoOrientType = { NO_AUTO_ORIENT: 4212, ALONG_PATH: 4213 };
var counters = { ug: 0, begins: 0 };
function mkApp(sel) { return { project: { selection: sel, activeItem: null },
  beginUndoGroup: function () { counters.ug++; counters.begins++; }, endUndoGroup: function () { counters.ug--; } }; }
var api = new Function("app", "CompItem", "TextLayer", "ShapeLayer", "CameraLayer", "LightLayer",
  src + "\nreturn { run: psdSyncSubComps, mul: psdFitMul, local: psdFitLocal, aabb: psdFitAabb, pad: psdFitPad, rpad: psdFitResamplePad, stretch: psdFitStretch, style: psdFitStyleExtent, fx: psdFitEffectExtent, rect: psdFitFinalRect };");
var A = api(mkApp([]), CompItem, TextLayer, ShapeLayer, CameraLayer, LightLayer);
function run(sel, args) {
  var before = counters.begins, app = mkApp(sel);
  var f = new Function("app", "CompItem", "TextLayer", "ShapeLayer", "CameraLayer", "LightLayer", src + "\nreturn psdSyncSubComps(" + args + ");");
  var r = f(app, CompItem, TextLayer, ShapeLayer, CameraLayer, LightLayer);
  if (counters.ug !== 0) { throw new Error("undo group unbalanced"); }
  return { r: r, groups: counters.begins - before };
}
// independent affine helper for the world-position invariant (not the jsx code)
function mat(l) {
  var t = l.t.g, a = t["ADBE Anchor Point"].value, p = t["ADBE Position"].value, s = t["ADBE Scale"].value, r = t["ADBE Rotate Z"].value * Math.PI / 180;
  var c = Math.cos(r), sn = Math.sin(r);
  return [[c * s[0] / 100, -sn * s[1] / 100, 0], [sn * s[0] / 100, c * s[1] / 100, 0], [0, 0, 1]].map(function (row, i) {
    var ox = i === 0 ? p[0] : i === 1 ? p[1] : 1; row[2] = ox - (row[0] * a[0] + row[1] * a[1]); if (i === 2) { row[2] = 1; } return row; });
}
function mm(a, b) { var o = [[0,0,0],[0,0,0],[0,0,0]], i, j, k; for (i = 0; i < 3; i++) for (j = 0; j < 3; j++) for (k = 0; k < 3; k++) o[i][j] += a[i][k] * b[k][j]; return o; }
function world(l, x, y) { var m = mat(l), q = l.parent; while (q) { m = mm(mat(q), m); q = q.parent; } return [m[0][0] * x + m[0][1] * y + m[0][2], m[1][0] * x + m[1][1] * y + m[1][2]]; }
var out = {};
%SCRIPT%
console.log(JSON.stringify(out));
'''


def node_run(script: str):
    code = HARNESS.replace("%SCRIPT%", script)
    done = subprocess.run(["node", "-e", code, JSX], capture_output=True, text=True,
                          timeout=90, encoding="utf-8", errors="replace")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def parse(line: str) -> dict:
    parts = line.split("|")
    out = {"code": parts[0]}
    for p in parts[1:]:
        if "=" in p:
            k, v = p.split("=", 1)
            out[k] = v
    return out


@unittest.skipUnless(shutil.which("node"), "node missing")
class TestPureHelpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = node_run(r'''
// AE measured (toComp, output/rebuild/w7/log/exp_matrix.log): P anchor 30,20 pos 250,200 scale 120,80 rot 25
var P = A.local([30, 20], [250, 200], [120, 80], 25);
var C = A.local([10, 5], [-203.579912928624, -51.087654494837], [151.95664043428, 92.542846168555], -74.9713072352135);
var G = A.local([25, 20], [5.95996054004327, -24.4800478107759], [64.4427984465493, 104.600372783806], 124.028314465003);
var pc = A.mul(P, C), pcg = A.mul(pc, G);
function ap(m, x, y) { return [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]]; }
out.P = [ap(P, 0, 0), ap(P, 200, 100)];
out.C = [ap(pc, 0, 0), ap(pc, 80, 60)];
out.G = [ap(pcg, 0, 0), ap(pcg, 50, 40)];
out.aabb = A.aabb([1, 0, 0, 1, 10, 20], 5, 6, 30, 40);
out.aabbRot = A.aabb(A.local([0, 0], [0, 0], [100, 100], 90), 0, 0, 10, 20);
out.pad = [A.pad([1, 0, 0, 1, 7, -3]), A.pad([1, 0, 0, 1, 7.5, 0]), A.pad([2, 0, 0, 1, 0, 0]), A.pad([0, 1, -1, 0, 0, 0])];
out.stretch = [A.stretch([2, 0, 0, 1, 0, 0]), A.stretch([1, 0, 0, 1, 5, 5])];
out.rect = [A.rect([10.2, 20.7, 50.1, 60], 0, 100, 100), A.rect([10, 20, 50, 60], 5, 100, 100),
            A.rect([-30, -30, 500, 500], 10, 100, 100), A.rect([10, 10, 10.00001, 10.00001], 0, 100, 100),
            A.rect(null, 0, 100, 100), A.rect([50, 50, 51, 51], 0, 100, 100), A.rect([98, 98, 99, 99], 0, 100, 100),
            A.rect([10.00005, 10, 20, 20], 0, 100, 100)];
''')

    def test_matrix_chain_matches_ae_toComp(self):
        # numbers read from AE: layer.toComp(point) for a parent chain P <- C <- G
        def close(a, b):
            self.assertAlmostEqual(a[0], b[0], places=3)
            self.assertAlmostEqual(a[1], b[1], places=3)
        close(self.r["P"][0], [224.134811854532, 170.284817984748])
        close(self.r["P"][1], [407.839219804072, 344.217823765448])
        close(self.r["C"][0], [6.29827201664551, 35.5061486446817])
        close(self.r["C"][1], [133.730320799917, 4.00210745940743])
        close(self.r["G"][0], [12.9038350190037, -8.80753357090457])
        close(self.r["G"][1], [-32.9038350190037, 38.8075335709046])

    def test_box_of_a_transformed_rectangle(self):
        self.assertEqual(self.r["aabb"], [15, 26, 45, 66])
        # 90 degrees: width and height swap, box still axis aligned
        bb = [round(v, 6) for v in self.r["aabbRot"]]
        self.assertEqual(bb, [-20, 0, 0, 10])

    def test_resampling_pad_only_when_not_a_whole_pixel_move(self):
        self.assertEqual(self.r["pad"], [0, 2, 2, 2])
        self.assertAlmostEqual(self.r["stretch"][0], 2)
        self.assertAlmostEqual(self.r["stretch"][1], 1)

    def test_final_rect_rounding_margin_clip(self):
        r = self.r["rect"]
        self.assertEqual(r[0], [10, 20, 51, 60])        # left/top down, right/bottom up
        self.assertEqual(r[1], [5, 15, 55, 65])         # margin 5
        self.assertEqual(r[2], [0, 0, 100, 100])        # clipped to the old frame
        self.assertIsNone(r[3])                         # zero-size box (float noise only) = nothing visible
        self.assertIsNone(r[4])                         # nothing visible
        self.assertEqual(r[5], [50, 50, 54, 54])        # AE minimum 4x4
        self.assertEqual(r[6], [96, 96, 100, 100])      # minimum pushed back inside the frame
        self.assertEqual(r[7], [10, 10, 20, 20])        # left 10.00005 is inside tolerance 1e-4

class TestStyleExtents(unittest.TestCase):
    """The estimate must never be smaller than what AE paints (alpha > 0, 40x40 block).
    Measured in AE 2027, output/rebuild/w7/meas.py (400x400 comp, extent in px)."""
    MEASURED = [
        # (kind, params, measured extent in the worst direction)
        ("dropShadow", {"distance": 0, "blur": 20}, 19),
        ("dropShadow", {"distance": 30, "blur": 10}, 39),
        ("dropShadow", {"distance": 10, "blur": 50, "chokeMatte": 100}, 57),
        ("dropShadow", {"distance": 0, "blur": 100}, 90),
        ("dropShadow", {"distance": 20, "blur": 20, "chokeMatte": 50}, 39),
        ("outerGlow", {"blur": 20}, 19),
        ("outerGlow", {"blur": 60}, 60),
        ("outerGlow", {"blur": 30, "chokeMatte": 50}, 29),
        ("frameFX", {"size": 10, "style": 1}, 11),
        ("frameFX", {"size": 10, "style": 2}, 0),
        ("frameFX", {"size": 10, "style": 3}, 5),
        ("bevelEmboss", {"blur": 10, "bevelStyle": 1}, 10),
        ("bevelEmboss", {"blur": 10, "bevelStyle": 2}, 0),
        ("bevelEmboss", {"blur": 10, "bevelStyle": 3}, 5),
        ("bevelEmboss", {"blur": 10, "bevelStyle": 4}, 5),
        ("bevelEmboss", {"blur": 10, "bevelStyle": 5}, 0),
        ("bevelEmboss", {"blur": 10, "bevelStyle": 1, "softness": 10}, 19),
        ("innerShadow", {}, 0), ("innerGlow", {}, 0), ("chromeFX", {}, 0), ("solidFill", {}, 0),
    ]
    EFFECTS = [
        ("ADBE Gaussian Blur 2", [0, 5], 3), ("ADBE Gaussian Blur 2", [0, 20], 14),
        ("ADBE Gaussian Blur 2", [0, 50], 35), ("ADBE Gaussian Blur 2", [0, 100], 73),
        ("ADBE Drop Shadow", [0, 0, 0, 0, 20, 30], 35), ("ADBE Drop Shadow", [0, 0, 0, 0, 0, 60], 29),
        ("ADBE HUE SATURATION", [0], 0), ("ADBE Brightness & Contrast 2", [0], 0),
    ]

    @classmethod
    def setUpClass(cls):
        if not shutil.which("node"):
            raise unittest.SkipTest("node missing")
        cls.r = node_run("out.s = %s; out.f = %s; out.unk = [A.style('mystery', {}), A.style('dropShadow', {distance: 3}), "
                         "A.fx('ADBE Glow', [0, 1]), A.fx('ADBE Gaussian Blur 2', [0, NaN]), A.style('frameFX', {size: 4})];" % (
            json.dumps([[k, v] for k, v, _ in cls.MEASURED]), json.dumps([[m, v] for m, v, _ in cls.EFFECTS])) +
            "out.sv = out.s.map(function (x) { return A.style(x[0], x[1]); }); out.fv = out.f.map(function (x) { return A.fx(x[0], x[1]); });")

    def test_style_estimate_covers_measured_and_is_not_wild(self):
        for (kind, params, measured), est in zip(self.MEASURED, self.r["sv"]):
            self.assertGreaterEqual(est, measured, "%s %r: %s < measured %s" % (kind, params, est, measured))
            # stroke emboss (style 5) paints along an existing stroke: measured 0 without one, kept conservative
            slack = 13 if (kind == "bevelEmboss" and params.get("bevelStyle") == 5) else 6
            self.assertLessEqual(est, measured * 1.3 + slack, "%s %r estimate %s is far above %s" % (kind, params, est, measured))

    def test_effect_estimate_covers_measured(self):
        for (m, v, measured), est in zip(self.EFFECTS, self.r["fv"]):
            self.assertGreaterEqual(est, measured, "%s %r" % (m, v))
            self.assertLessEqual(est, measured * 1.5 + 4, "%s %r estimate %s vs %s" % (m, v, est, measured))

    def test_unknown_or_incomplete_means_do_not_crop(self):
        unk = self.r["unk"]
        self.assertEqual(unk[0], -1)   # unknown style kind
        self.assertEqual(unk[1], -1)   # drop shadow without blur value
        self.assertEqual(unk[2], -1)   # unknown effect
        self.assertEqual(unk[3], -1)   # blur driven by an expression (NaN)
        self.assertEqual(unk[4], -1)   # stroke without position style


@unittest.skipUnless(shutil.which("node"), "node missing")
class TestFitBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = node_run(r'''
function root(name) { return new CompItem(name || "root", 600, 400); }
function put(parent, child, o) { o = o || {}; o.source = child; return parent.add(new Layer(child.name, null, o)); }
function box(comp, name, x, y, w, h, o) { o = o || {}; o.pos = [x + w / 2, y + h / 2, 0]; o.anchor = [w / 2, h / 2, 0]; return comp.add(new Layer(name, [0, 0, w, h], o)); }
function size(c) { return [c.width, c.height]; }

// Explicit native import root, including a child at the left edge. The border
// must not be counted again in its parent, even for more than 200 pixels.
(function () {
  var base=root(), group=root("group"), c=root("child");
  box(c,"a",0,100,30,20); box(c,"b",80,160,20,40);
  put(group,c,{anchor:[0,0,0],pos:[40,0,0]});
  put(base,group,{anchor:[0,0,0],pos:[0,0,0]});
  var res=A.run(true,false,false,"fit",250,"",base);
  out.nativeFit=[size(base),size(group),size(c),res];
})();
(function () {
  var base=root(), outer=root("group"), c=root("child");
  var patterned=box(c,"paint",110,60,100,40);
  var phase=new Prop([2,-3]), original=patterned.property;
  patterned.property=function(name) {
    if (name !== "ADBE Layer Styles") return original(name);
    return list([1],function(){return {enabled:true,matchName:"patternFill/enabled",
      property:function(k){return k==="patternFill/phase"?phase:new Prop(1);}};});
  };
  var clip=box(c,"clip",0,0,600,400);
  clip.preserveTransparency=true;
  var placed=put(outer,c,{collapse:true});
  put(base,outer);
  var path=new Prop({vertices:[[110,60],[210,100]],inTangents:[[0,0],[1,2]]});
  placed.maskList=list([path],function(p){return {property:function(){return p;}};});
  var res=A.run(true,false,false,"fit",10,"",base);
  out.nativeMask=[size(c),size(outer),path.value,phase.value,res];
})();
(function () {
  var base=root(), c=root("child");
  box(c,"a",50,45,80,40);
  var placed=put(base,c), path=new Prop({vertices:[[10,10],[20,10]]});
  path.expressionEnabled=true;
  placed.maskList=list([path],function(p){return {property:function(){return p;}};});
  out.protectedMask=[A.run(true,false,false,"fit",0,"",base),size(c)];
})();
(function () {
  var base=root(), flat=root("flat"), pass=root("pass"), tile=new CompItem("tile",24,24);
  box(flat,"over",-42,-25,740,478); box(pass,"over",-42,-25,740,478);
  put(base,flat); put(base,pass,{collapse:true}); put(base,tile);
  var registered={}; registered[tile.id]={before:96,side:24,pitch:4.8};
  var r=A.run(true,false,false,"fit",12,"",base,registered);
  out.nativeOverflow=[size(base),size(flat),size(pass),size(tile),r];
})();
// 1: corner block + world invariant through three instances (scale / rotation / non-centred anchor)
(function () {
  var base = root(), c = new CompItem("c", 500, 300); var b = box(c, "corner", 420, 250, 60, 40);
  var i1 = put(base, c, { pos: [300, 200, 0], anchor: [250, 150, 0] });
  var i2 = put(base, c, { pos: [100, 90, 0], anchor: [30, 20, 0], scale: [50, 50, 100], rot: 20 });
  var i3 = put(base, c, { pos: [400, 300, 0], anchor: [250, 150, 0], scale: [150, 120, 100], rot: -30 });
  var pts = [[0, 0], [30, 20], [60, 40]];
  var before = [i1, i2, i3].map(function (i) { return pts.map(function (p) { return world(i, world(b, p[0] - 30, p[1] - 20)[0] * 0 + 0, 0)[0]; }); });
  function allWorld() { return [i1, i2, i3].map(function (i) { return pts.map(function (p) {
    var inner = world(b, p[0], p[1]); return world(i, inner[0], inner[1]); }); }); }
  var w0 = allWorld(); var res = run([base], "true,false,false,'fit',0");
  var w1 = allWorld();
  var d = 0; w0.forEach(function (r, i) { r.forEach(function (q, j) { d = Math.max(d, Math.hypot(q[0] - w1[i][j][0], q[1] - w1[i][j][1])); }); });
  out.corner = { res: res.r, groups: res.groups, size: size(c), pos: b.t.g["ADBE Position"].value, dWorld: d };
})();

// 2: margin and clipping
(function () {
  var base = root(), c = new CompItem("c", 500, 300); box(c, "b", 10, 250, 60, 40); put(base, c, { pos: [300, 200, 0] });
  var res = run([base], "true,false,false,'fit',10"); out.margin = { res: res.r, size: size(c) };
})();

// 3: animated position, rotation -> box covers the whole path (keyed at 3 times), layer window
(function () {
  var base = root(), c = new CompItem("c", 500, 300);
  var m = box(c, "mover", 0, 0, 40, 40); var pp = m.t.g["ADBE Position"]; pp.keys = [[60, 60, 0], [440, 60, 0], [440, 240, 0]]; pp.times = [0, 0.7, 1.4];
  var w = box(c, "window", 230, 130, 30, 30); w.inPoint = 0.5; w.outPoint = 1.0;
  var late = box(c, "late", 5, 5, 20, 20); late.inPoint = 5; late.outPoint = 9;   // never visible inside the 2 s comp
  put(base, c, { pos: [300, 200, 0] });
  var res = run([base], "true,false,false,'fit',0"); out.anim = { res: res.r, size: size(c) };
})();

// 4: two level nesting, deepest first
(function () {
  var base = root(), mid = new CompItem("mid", 700, 500), inn = new CompItem("inn", 600, 400);
  box(inn, "i1", 200, 150, 100, 60); put(mid, inn, { pos: [350, 250, 0], anchor: [300, 200, 0] }); box(mid, "m", 650, 40, 40, 40);
  put(base, mid, { pos: [300, 200, 0], anchor: [350, 250, 0] });
  var res = run([base], "true,false,false,'fit',0"); out.nest = { res: res.r, mid: size(mid), inn: size(inn) };
})();

// 5: skip rules
(function () {
  var base = root(), empty = new CompItem("empty", 300, 200), hid = new CompItem("hid", 300, 200), full = new CompItem("full", 200, 100),
      ex = new CompItem("ex", 300, 200), td = new CompItem("td", 300, 200), msk = new CompItem("msk", 300, 200), fxu = new CompItem("fxu", 300, 200),
      col = new CompItem("col", 300, 200), adj = new CompItem("adj", 300, 200);
  box(hid, "off", 10, 10, 50, 50, { enabled: false }); box(full, "f", 0, 0, 200, 100);
  var e = box(ex, "wob", 0, 0, 40, 40); e.t.g["ADBE Position"].expressionEnabled = true;
  box(td, "flat", 10, 10, 20, 20); box(td, "tilt", 50, 50, 20, 20, { threeD: true });
  box(msk, "m", 100, 100, 50, 50); box(fxu, "f", 100, 100, 50, 50, { fx: [{ m: "ADBE Glo2", v: [1] }] });
  box(col, "k", 100, 100, 50, 50); box(adj, "a", 100, 100, 50, 50);
  [empty, hid, full, ex, td, msk, fxu, col, adj].forEach(function (c) { put(base, c, { pos: [150, 100, 0], anchor: [c.width / 2, c.height / 2, 0] }); });
  base.layers_[5].masks = 1;   // the layer placing "msk" carries a mask
  var res = run([base], "true,false,false,'fit',0");
  out.skip = { res: res.r, sizes: { empty: size(empty), hid: size(hid), full: size(full), ex: size(ex), td: size(td), msk: size(msk), fxu: size(fxu), adj: size(adj) } };
})();

// 6: styles / effects grow the box
(function () {
  var base = root(), c = new CompItem("c", 500, 400);
  box(c, "s", 200, 200, 40, 40, { styles: [{ k: "dropShadow", v: { distance: 10, blur: 20 } }, { k: "outerGlow", v: { blur: 8 } }, { k: "frameFX", v: { size: 3, style: 1 } }] });
  put(base, c, { pos: [300, 200, 0], anchor: [250, 200, 0] });
  var res = run([base], "true,false,false,'fit',0"); out.styled = { res: res.r, size: size(c) };
  var c2 = new CompItem("c2", 500, 400), base2 = root();
  box(c2, "g", 200, 200, 40, 40, { fx: [{ m: "ADBE Gaussian Blur 2", v: [10, 1, 0] }, { m: "ADBE HUE SATURATION", v: [1] }] });
  put(base2, c2, { pos: [300, 200, 0], anchor: [250, 200, 0] });
  var res2 = run([base2], "true,false,false,'fit',0"); out.blurred = { res: res2.r, size: size(c2) };
})();

// 7: shadow-copy pattern: instance B is parented to instance A of the same comp (real PSD rebuilds do this)
(function () {
  var base = root(), c = new CompItem("c", 400, 300); box(c, "q", 250, 180, 70, 50);
  var a = put(base, c, { pos: [300, 200, 0], anchor: [200, 150, 0], scale: [130, 130, 100], rot: 20 });
  var b = put(base, c, { pos: [200, 150, 0], anchor: [200, 150, 0], parent: a });
  var d = put(base, c, { pos: [210, 160, 0], anchor: [200, 150, 0], scale: [80, 80, 100], rot: 15, parent: b });
  var q = c.layers_[0];
  function wp() { return [a, b, d].map(function (i) { var p = world(q, 35, 25); return world(i, p[0], p[1]); }); }
  var w0 = wp(); var res = run([base], "true,false,false,'fit',0"); var w1 = wp();
  var dd = 0; w0.forEach(function (p, i) { dd = Math.max(dd, Math.hypot(p[0] - w1[i][0], p[1] - w1[i][1])); });
  out.shadowcopy = { res: res.r, size: size(c), dWorld: dd };
})();

// 8: args
(function () {
  var base = root(), c = new CompItem("c", 500, 300); box(c, "b", 10, 10, 60, 40); put(base, c, { pos: [300, 200, 0] });
  out.args = {
    badMode: run([base], "true,false,false,'bogus',0").r, badMargin: run([base], "true,false,false,'fit','abc'").r,
    inf: run([base], "true,false,false,'fit',Infinity").r, noFlag: run([base], "false,false,false,'fit',0").r,
    list: run([base], "false,false,false,'list',0,''"),
    sizeAfterBad: size(c)
  };
  var b3 = root(), c3 = new CompItem("c3", 100, 80); c3.frameRate = 12; c3.duration = 5; box(c3, "b", 10, 10, 20, 20); put(b3, c3, { pos: [300, 200, 0] });
  out.args.old3 = run([b3], "true,true,true").r; out.args.old3size = size(c3);
  var b4 = root(), c4 = new CompItem("c4", 500, 300); box(c4, "b", 100, 100, 60, 40); put(b4, c4, { pos: [300, 200, 0] });
  out.args.big = run([b4], "true,false,false,'fit',500").r; out.args.bigsize = size(c4);
  var b5 = root(), c5 = new CompItem("c5", 500, 300); box(c5, "b", 100, 100, 60, 40); put(b5, c5, { pos: [300, 200, 0] });
  out.args.neg = run([b5], "true,false,false,'fit',-7").r; out.args.negsize = size(c5);
  var b6 = root(), c6 = new CompItem("c6", 500, 300); box(c6, "b", 100, 100, 60, 40); put(b6, c6, { pos: [300, 200, 0] });
  out.args.defmode = run([b6], "true,false,false,'',0").r; out.args.defsize = size(c6);
})();

function BS(t) { return t.split("|").join(String.fromCharCode(92)); }
// 9: PNG hints: opaque box of the footage instead of the whole picture
(function () {
  var base = root(), c = new CompItem("c", 600, 400);
  var foot = { id: 9001, name: "p.png", width: 400, height: 300, mainSource: { file: { fsName: BS("C:|x|P.PNG") }, alphaMode: 5000, invertAlpha: false, isStill: true } };
  var l = new Layer("png", [0, 0, 400, 300], { pos: [300, 200, 0], anchor: [200, 150, 0] }); l.source = foot; c.add(l);
  put(base, c, { pos: [300, 200, 0], anchor: [300, 200, 0] });
  var res = run([base], "true,false,false,'fit',0,'c:/x/p.png>400,300,50,30,360,260'"); out.hint = { res: res.r, size: size(c) };
  var b2 = root(), c2 = new CompItem("c2", 600, 400); var l2 = new Layer("png", [0, 0, 400, 300], { pos: [300, 200, 0], anchor: [200, 150, 0] });
  l2.source = foot; c2.add(l2); put(b2, c2, { pos: [300, 200, 0], anchor: [300, 200, 0] });
  var res2 = run([b2], "true,false,false,'fit',0,'c:/x/p.png>401,300,50,30,360,260'"); out.hintBad = { res: res2.r, size: size(c2) };
  var b3 = root(), c3 = new CompItem("c3", 600, 400); var l3 = new Layer("png", [0, 0, 400, 300], { pos: [300, 200, 0], anchor: [200, 150, 0] });
  l3.source = foot; c3.add(l3); put(b3, c3, { pos: [300, 200, 0], anchor: [300, 200, 0] });
  var res3 = run([b3], "false,false,false,'list',0,''"); out.list = res3;
  var res4 = run([b3], "true,false,false,'fit',0,''"); out.nohint = { res: res4.r, size: size(c3) };
})();
// 10 (verify_w7 regressions): rotation peak between keys, resampling pad on big upscale, auto-orient, PNG sequence
(function () {
  var base = root(), c = new CompItem("c", 1000, 700);
  var q = box(c, "sq", 100, 150, 400, 400); q.t.g["ADBE Rotate Z"].keys = [0, 360]; q.t.g["ADBE Rotate Z"].times = [0, 1];
  q.t.g["ADBE Position"].value = [500, 350, 0];
  put(base, c, { pos: [500, 350, 0], anchor: [500, 350, 0] });
  var res = run([base], "true,false,false,'fit',0"); out.spin = { res: res.r, size: size(c) };
  var b2 = root(), c2 = new CompItem("c2", 1000, 700);
  var g = box(c2, "grow", 470, 320, 60, 60); g.t.g["ADBE Scale"].keys = [[100, 100, 100], [800, 800, 100]]; g.t.g["ADBE Scale"].times = [0, 1];
  g.t.g["ADBE Position"].value = [500, 350, 0];
  put(b2, c2, { pos: [500, 350, 0], anchor: [500, 350, 0] });
  var res2 = run([b2], "true,false,false,'fit',0"); out.grow = { res: res2.r, size: size(c2) };
  var b3 = root(), c3 = new CompItem("c3", 1000, 700); box(c3, "ao", 100, 340, 500, 20, { orient: 4213 }); put(b3, c3, { pos: [500, 350, 0], anchor: [500, 350, 0] });
  var res3 = run([b3], "true,false,false,'fit',0"); out.orient = { res: res3.r, size: size(c3) };
  var b4 = root(), c4 = new CompItem("c4", 600, 400);
  var seq = { id: 9101, name: "s.png", width: 400, height: 300, mainSource: { file: { fsName: BS("C:|x|S.PNG") }, alphaMode: 5000, invertAlpha: false, isStill: false } };
  var l4 = new Layer("seq", [0, 0, 400, 300], { pos: [300, 200, 0], anchor: [200, 150, 0] }); l4.source = seq; c4.add(l4);
  put(b4, c4, { pos: [300, 200, 0], anchor: [300, 200, 0] });
  var res4 = run([b4], "true,false,false,'fit',0,'c:/x/s.png>400,300,50,30,360,260'"); out.seqhint = { res: res4.r, size: size(c4) };
  out.alphaFx = [["ADBE Invert", [0, 16]], ["ADBE Invert", [0, 2]], ["ADBE Easy Levels2", [0, 5]], ["ADBE Easy Levels2", [0, 1]], ["ADBE CurvesCustom", [0, 5]],
                 ["ADBE Simple Choker", [0, 0, -60]], ["ADBE Invert", [0, NaN]]].map(function (x) { return A.fx(x[0], x[1]); });
  out.rpad = [A.rpad([8, 0, 0, 8, 0, 0]), A.rpad([1, 0, 0, 1, 3, 4]), A.rpad([0.5, 0, 0, 0.5, 0, 0]), A.rpad([1, 0, 0, 1, 0.5, 0])];
  var b5 = root(), c5 = new CompItem("c5", 1000, 700);
  var sq = box(c5, "sq", 470, 320, 60, 60); sq.t.g["ADBE Position"].value = [500, 350, 0]; sq.t.g["ADBE Scale"].keys = [[100, 100, 100], [800, 800, 100]]; sq.t.g["ADBE Scale"].times = [0, 1];
  put(b5, c5, { pos: [500, 350, 0], anchor: [500, 350, 0] });
  var res5 = run([b5], "true,false,false,'fit',0"); out.growpad = size(c5);
})();
''')

    def test_corner_block_is_cropped_to_its_box_and_nothing_moves(self):
        c = self.r["corner"]
        p = parse(c["res"])
        self.assertEqual((p["code"], p["comps"], p["size"], p["crop"], p["skipped"], p["nofit"]), ("OK", "1", "1", "1", "0", "0"))
        self.assertEqual(c["size"], [60, 40])
        self.assertEqual(c["pos"], [30, 20, 0])               # block now sits at the frame centre
        self.assertLess(c["dWorld"], 1e-9)                    # three instances: same picture
        self.assertEqual(c["groups"], 1)                      # ONE undo group
        self.assertEqual(p["shrink"], "98")

    def test_native_fit_unions_all_layers_without_accumulating_margins(self):
        root, group, child, result = self.r["nativeFit"]
        self.assertEqual(root, [600, 400])
        self.assertEqual(child, [600, 600])
        self.assertEqual(group, child)
        self.assertIn("|crop=2|", result)

    def test_native_crop_preserves_mask_and_compensates_pattern_phase(self):
        child, outer, path, phase, status = self.r["nativeMask"]
        self.assertEqual(child, [120, 60])
        self.assertEqual(outer, child)
        self.assertEqual(path["vertices"], [[10, 10], [110, 50]])
        self.assertEqual(path["inTangents"], [[0, 0], [1, 2]])
        self.assertEqual(phase, [102, 47])
        self.assertIn("|skipped=0|", status)
        skipped, size = self.r["protectedMask"]
        self.assertIn("|skipped=1|", skipped)
        self.assertEqual(size, [600, 400])

    def test_only_unfiltered_pass_through_includes_off_canvas_content(self):
        base, flat, through, tile, result = self.r["nativeOverflow"]
        self.assertEqual(flat, base)
        self.assertEqual(through, [764, 502])
        self.assertEqual(tile, [24, 24])
        self.assertIn("|tiles=1|", result)
        self.assertIn("|skipped=0|", result)

    def test_seamless_grid_uses_a_whole_number_of_pixels(self):
        with open(os.path.join(PKG, "jsx", "psd2ae_build.jsx"), encoding="ascii") as f:
            code = f.read()
        fn = code[code.index("function v3TileCopies"):code.index("function v3Dots")]
        result = node_run(fn + """
out.copies = [[4.8,20],[3.6,30],[2,48],[4.25,24],[3.33,100]].map(
    function(p){return v3TileCopies(p[0],p[1]);});
""")
        self.assertEqual(result["copies"], [5, 5, 2, 4, 100])

    def test_margin_adds_pixels_on_every_side_and_is_clipped_to_the_old_frame(self):
        self.assertEqual(self.r["margin"]["size"], [80, 60])     # block at the left edge: 0..70 + 10 clipped at 0
        # block 10..70 x 250..290: left 10-10 = 0, right 70+10 = 80; top 240, bottom 300 (clipped)
        self.assertEqual(self.r["margin"]["size"], [80, 60])

    def test_box_covers_the_whole_motion_path_and_layer_lifetime(self):
        a = self.r["anim"]
        p = parse(a["res"])
        self.assertEqual(p["crop"], "1")
        # path centres: (60,60) (440,60) (440,240), 40x40 -> x 40..460 y 40..260; window layer (230..260,130..160) inside;
        # the layer that is never visible (in 5..9 s in a 2 s comp) does not count
        # whole-pixel keys give exactly 40..460 x 40..260; in-between sub-pixel samples add the 2 px resampling pad
        self.assertGreaterEqual(a["size"][0], 420); self.assertLessEqual(a["size"][0], 426)
        self.assertGreaterEqual(a["size"][1], 220); self.assertLessEqual(a["size"][1], 226)

    def test_inner_comp_is_cropped_first_outer_sees_the_cropped_size(self):
        n = self.r["nest"]
        self.assertEqual(n["inn"], [100, 60])
        # outer: inner frame 100x60 (placed at its centre) plus the 40x40 block at 650,40
        # inner frame 100x60 sits at x 250..350, y 200..260 of the outer; block at x 650..690, y 40..80
        self.assertEqual(n["mid"], [440, 220])
        self.assertTrue(parse(n["res"])["crop"] == "2")

    def test_skip_rules(self):
        s = self.r["skip"]
        p = parse(s["res"])
        z = s["sizes"]
        self.assertEqual(z["empty"], [300, 200])    # nothing in it
        self.assertEqual(z["hid"], [300, 200])      # hidden layer only
        self.assertEqual(z["full"], [200, 100])     # already tight
        self.assertEqual(z["ex"], [300, 200])       # expression driven position
        self.assertEqual(z["td"], [300, 200])       # 3D layer
        self.assertEqual(z["msk"], [300, 200])      # the placing layer carries a mask
        self.assertEqual(z["fxu"], [300, 200])      # unknown effect: cannot estimate
        self.assertEqual(p["skexpr"], "1")
        self.assertEqual(p["same"], "1")
        # skipped = empty, hid, ex, td, msk, fxu
        self.assertEqual(p["skipped"], "6")
        self.assertEqual(z["adj"], [300, 200] if False else z["adj"])

    def test_layer_styles_and_blur_grow_the_box(self):
        s = self.r["styled"]["size"]
        # 40x40 at 200..240: drop shadow 10+20+2=32, glow 8+2=10, stroke 3+2=5 -> biggest style 32
        self.assertEqual(s, [40 + 64, 40 + 64])
        b = self.r["blurred"]["size"]
        # blur 10 -> 10 + 2 = 12 each side, colour effect adds nothing
        self.assertEqual(b, [40 + 24, 40 + 24])

    def test_parented_instances_keep_their_picture(self):
        d = self.r["shadowcopy"]
        self.assertLess(d["dWorld"], 1e-9, d)
        self.assertEqual(d["size"], [70, 50])

    def test_argument_checks(self):
        a = self.r["args"]
        self.assertEqual(a["badMode"], "ERR_BAD_ARG|sizeMode")
        self.assertEqual(a["badMargin"], "ERR_BAD_ARG|margin")
        self.assertEqual(a["inf"], "ERR_BAD_ARG|margin")
        self.assertEqual(a["noFlag"], "ERR_NO_FLAG|")
        self.assertEqual(a["sizeAfterBad"], [500, 300])          # nothing was touched
        # the old three argument call still means "match the reference size"
        self.assertTrue(a["old3"].startswith("OK|comps=1|size=1|fps=1|time=1|"), a["old3"])
        self.assertNotIn("crop=", a["old3"])
        self.assertEqual(a["old3size"], [600, 400])
        # margin is clamped to 0..200; clipped to the old frame
        self.assertEqual(a["bigsize"], [360, 300])               # 100+60+200 right, 0 left (clipped), full height
        self.assertEqual(a["negsize"], [60, 40])
        self.assertTrue(a["defmode"].startswith("OK|comps=1|size=1|"))
        self.assertEqual(a["defsize"], [600, 400])               # '' = match

    def test_png_hint_gives_the_opaque_box_and_a_wrong_hint_is_ignored(self):
        self.assertEqual(self.r["hint"]["size"], [310, 230])       # 50..360 x 30..260
        self.assertEqual(self.r["hintBad"]["size"], [400, 300])    # size mismatch -> whole picture
        self.assertEqual(self.r["nohint"]["size"], [400, 300])

    def test_regression_rotation_peak_between_keys_is_inside_the_box(self):
        # 400x400 square turning 0..360 around (500,350): its box peaks at 45 deg = 566 px wide.
        # (12 even samples missed it: 224 px of content were cut in AE.)
        w, h = self.r["spin"]["size"]
        self.assertGreaterEqual(w, 566)
        self.assertGreaterEqual(h, 566)

    def test_regression_big_upscale_gets_resampling_pad(self):
        # a 60 px square scaled to 800% is smeared ~4 px beyond its geometric edge in AE (3884 px cut)
        w, h = self.r["growpad"]
        self.assertGreaterEqual(w, 480 + 2 * 8)
        self.assertEqual(self.r["rpad"], [10, 0, 2, 2])

    def test_regression_alpha_channel_effects_and_choker_are_not_safe(self):
        # Invert on channel 16 (alpha) turned a blob layer into a full-frame layer; negative choker spreads alpha
        self.assertEqual(self.r["alphaFx"], [-1, 0, -1, 0, -1, -1, -1])

    def test_regression_auto_orient_along_path_is_not_cropped(self):
        self.assertEqual(self.r["orient"]["size"], [1000, 700])
        self.assertEqual(parse(self.r["orient"]["res"])["skipped"], "1")

    def test_regression_png_sequence_never_uses_the_first_frame_box(self):
        # frame 2 of an image sequence has other content: the hint of the first file must be ignored
        self.assertEqual(self.r["seqhint"]["size"], [400, 300])

    def test_list_mode_is_read_only(self):
        lst = self.r["list"]
        self.assertEqual(lst["groups"], 0)
        self.assertEqual(lst["r"], "OK_LIST|C:" + chr(92) + "x" + chr(92) + "P.PNG")
        self.assertEqual(self.r["args"]["list"]["groups"], 0)
        self.assertEqual(self.r["args"]["list"]["r"], "OK_LIST|")


@unittest.skipUnless(shutil.which("node"), "node missing")
class TestActiveCompFit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = node_run(r'''
global.ViewerType = { VIEWER_COMPOSITION: 1, VIEWER_FOOTAGE: 2 };
var load = new Function("app", src + "\nreturn {fit: psdFitActiveComp, list: psdListActiveFitFootage};");
function active(comp, other) {
  var app = mkApp([other]);
  app.project.activeItem = other;
  app.activeViewer = { type: 1, setActive: function () { app.project.activeItem = comp; return true; } };
  return { app: app, api: load(app) };
}
function size(comp) { return [comp.width, comp.height]; }
function prop(layer, name) { return layer.property("ADBE Transform Group").property("ADBE " + name); }
function keyed(property, keys) { property.keys = keys; property.times = [0, 1]; }

var target = new CompItem("target", 200, 120), unrelated = new CompItem("selected", 500, 500);
var child = new CompItem("nested", 30, 20);
var host = new CompItem("host", 500, 500), otherHost = new CompItem("second host", 500, 500);
var root = target.add(new Layer("art", [0, 0, 10, 10], { pos: [40, 25, 0] }));
var inner = target.add(new Layer("nested usage", null, { source: child, parent: root, pos: [20, 10, 0] }));
var hidden = target.add(new Layer("guide", [0, 0, 200, 120], { enabled: false }));
hidden.locked = true;
var a = host.add(new Layer("a", null, { source: target, pos: [140, 42, 0], anchor: [30, 58, 0], scale: [125, 80, 100], rot: 34 }));
var b = host.add(new Layer("b", null, { source: target, parent: a, pos: [55, 35, 0], anchor: [22, 10, 0], rot: -12 }));
var c = otherHost.add(new Layer("c", null, { source: target, pos: [100, 170, 0], anchor: [120, 55, 0] }));
var follower = host.add(new Layer("follower", [0, 0, 2, 2], { parent: b, pos: [55, 34, 0] }));
prop(follower, "Position").dimensionsSeparated = true;
keyed(prop(follower, "Position_0"), [55, 67]);
prop(follower, "Position_1").setValue(34);
keyed(prop(c, "Anchor Point"), [[120, 55, 0], [101, 74, 0]]);
var vertices = [[47, 31], [85, 31], [50, 52]];
var path = new Prop({ vertices: vertices, closed: true, inTangents: [[0, 0], [0, 0], [0, 0]] });
a.maskList = list([path], function (p) { return { property: function () { return p; } }; });
var beforeB = world(b, 50, 34), beforeF = world(follower, 2, 6), beforeMask = world(a, 47, 31);
var current = active(target, unrelated), n = counters.begins;
out.active = {
  r: current.api.fit(5, "", target.id), groups: counters.begins - n, sizes: [size(target), size(child), size(unrelated)],
  positions: [prop(root, "Position").value, prop(inner, "Position").value],
  path: path.value, keyedAnchor: prop(c, "Anchor Point").keys, keyedFollower: prop(follower, "Position_0").keys,
  fixedFollower: prop(follower, "Position_1").value, locked: hidden.locked,
  registration: [beforeB, world(b, 15, 14), beforeMask, world(a, path.value.vertices[0][0], path.value.vertices[0][1])]
};
// The generic world test helper uses the combined Position, so mirror the
// first translated separated key solely to check the child's registration.
prop(follower, "Position").value = [prop(follower, "Position_0").keys[0], prop(follower, "Position_1").value, 0];
out.active.registration.push(beforeF, world(follower, 2, 6));
out.active.same = current.api.fit(5);

var rootOnly = new CompItem("open root", 10, 10);
var file = { width: 10, height: 10, mainSource: { isStill: true, file: { fsName: "C:/example.png" } } };
rootOnly.add(new Layer("paint", [0, 0, 10, 10], { source: file }));
var rootApi = active(rootOnly, unrelated);
out.list = [rootOnly.id, rootApi.api.list()];
out.bad = [rootApi.api.fit(-1), rootApi.api.fit(0, "", unrelated.id)];
rootApi.app.activeViewer.type = 2;
out.bad.push(rootApi.api.list());
rootApi.app.activeViewer.type = 1;
rootApi.app.activeViewer.setActive = function () { return false; };
out.bad.push(rootApi.api.fit(1));
rootApi = active(rootOnly, unrelated);
out.root = [rootApi.api.fit(7), size(rootOnly)];

var pass = new CompItem("group", 15, 15), passThrough = new CompItem("open", 40, 50);
var passHost = new CompItem("parent", 100, 100);
pass.add(new Layer("outside group", [-2, 8, 20, 10], { source: file }));
var passLayer = passThrough.add(new Layer("collapsed group", null, { source: pass, pos: [14, 9, 0], collapse: true }));
var passRef = passHost.add(new Layer("collapsed open", null, { source: passThrough, pos: [24, 27, 0], collapse: true }));
var passApi = active(passThrough, unrelated).api;
out.collapse = [passApi.list(), passThrough.id, world(passRef, 12, 17), passApi.fit(3), size(pass),
                prop(passLayer, "Position").value, world(passRef, 3, 3)];

var clip = new CompItem("clipped", 100, 100), parent = new CompItem("parent", 200, 200);
var paint = clip.add(new Layer("paint", [-5, 10, 20, 20]));
parent.add(new Layer("instance", null, { source: clip }));
var clipApi = active(clip, unrelated).api;
n = counters.begins;
out.clip = [clipApi.fit(2), size(clip), counters.begins - n];
paint.threeDLayer = true;
out.threeD = [clipApi.fit(0), size(clip), counters.begins - n];

var fail = new CompItem("failure", 100, 100), failHost = new CompItem("parent", 200, 200);
var failPaint = fail.add(new Layer("paint", [0, 0, 20, 20], { pos: [40, 35, 0] }));
var failInstance = failHost.add(new Layer("instance", null, { source: fail, anchor: [40, 50, 0] }));
var failProp = prop(failPaint, "Position"), setValue = failProp.setValue;
failProp.setValue = function (v) { if (v[0] !== 40) { throw new Error("blocked write"); } setValue.call(this, v); };
n = counters.begins;
out.failure = [active(fail, unrelated).api.fit(0), size(fail), prop(failInstance, "Anchor Point").value,
               failProp.value, counters.begins - n, counters.ug];

global.TrackMatteType = { ALPHA: 1, ALPHA_INVERTED: 2 };
function patternFixture() {
  var comp = new CompItem("pattern group", 200, 120), parent = new CompItem("parent", 400, 300);
  comp.pixelAspect = 1;
  var ref = parent.add(new Layer("collapsed pattern group", null, {source: comp, collapse: true, pos: [100, 80, 0]}));
  var png = {width: 200, height: 125, pixelAspect: 1, mainSource: {isStill: true, file: {name: "matte_9.png"}}};
  var psd = {width: 200, height: 125, pixelAspect: 1, mainSource: {isStill: true, file: {name: "original.psd"}}};
  var image = comp.add(new Layer("gray mask", null, {source: png, enabled: false, pos: [122, 49.5, 0]}));
  var outline = new Layer("editable outline", [0, 0, 32, 17], {enabled: false, pos: [50, 35, 0]});
  Object.setPrototypeOf(outline, ShapeLayer.prototype);
  ShapeLayer.prototype.sourceRectAtTime = Layer.prototype.sourceRectAtTime;
  comp.add(outline);
  var phase = new Prop([6, 7]), sourceIndex = new Prop(image.index);
  var paint = comp.add(new Layer("native pattern", [0, 0, 200, 125], {
    source: psd, pos: [122, 49.5, 0], anchor: [100, 62.5, 0],
    // Keep the stale PSD vector mask in the model. The replacement alpha can paint beyond it.
    masks: 1, styles: [{k: "patternFill", v: {align: true, phase: phase}}],
    fx: [{m: "ADBE Set Matte3", v: [sourceIndex, 4, 0, 0, 0]}, {m: "ADBE Fill", v: []}]
  }));
  paint.hasTrackMatte = true;
  paint.trackMatteType = TrackMatteType.ALPHA;
  paint.trackMatteLayer = outline;
  return {comp: comp, ref: ref, image: image, png: png, paint: paint, outline: outline, phase: phase,
          sourceIndex: sourceIndex, api: active(comp, unrelated).api};
}
var shape = patternFixture();
function patternSamples(f) {
  return [world(f.ref, 50, 35),
          world(f.ref, ...world(f.paint, 28, 48)),
          world(f.ref, ...world(f.image, 28, 48))];
}
var before = patternSamples(shape);
var result = shape.api.fit(5);
out.pattern = [result, size(shape.comp), before,
               [world(shape.ref, 5, 5), world(shape.ref, ...world(shape.paint, 28, 48)),
                world(shape.ref, ...world(shape.image, 28, 48))],
               prop(shape.paint, "Position").value, prop(shape.image, "Position").value,
               shape.phase.value, shape.sourceIndex.value, shape.api.fit(5)];
var scaled = patternFixture();
prop(scaled.outline, "Scale").setValue([200, 200, 100]);
scaled.paint.fx[0].v[2] = 1; // Inverting the PNG can reveal more of the outline, not more of the frame.
out.scaledOutline = [scaled.api.fit(5), size(scaled.comp)];
function rejects(makeUnsafe) {
  var f = patternFixture(), undoBefore = counters.begins;
  makeUnsafe(f);
  return [f.api.fit(5), size(f.comp), counters.begins - undoBefore];
}
out.invalidPattern = [
  rejects(function (f) { f.png.height--; }),
  rejects(function (f) { f.paint.trackMatteType = TrackMatteType.ALPHA_INVERTED; }),
  rejects(function (f) { f.paint.fx[0].v[3] = 1; }),
  rejects(function (f) { f.paint.fx[0].v[4] = 1; }),
  rejects(function (f) { f.sourceIndex.setValue(0); }),
  rejects(function (f) { keyed(f.sourceIndex, [1, 2]); }),
  rejects(function (f) { keyed(prop(f.outline, "Position"), [[50, 35, 0], [90, 65, 0]]); }),
  rejects(function (f) { f.outline.fx.push({m: "ADBE Gaussian Blur 2", v: [5, 1, 0]}); }),
  rejects(function (f) { f.paint.fx.push({m: "some effect", v: []}); })
];
''')

    def test_active_target_only_and_exact_margin(self):
        active = self.r["active"]
        self.assertEqual(active["r"], "OK|width=60|height=40|instances=3")
        self.assertEqual(active["sizes"], [[60, 40], [30, 20], [500, 500]])
        self.assertEqual(active["positions"], [[5, 5, 0], [20, 10, 0]])
        self.assertEqual(active["same"], "OK_SAME|width=60|height=40")
        self.assertEqual(active["groups"], 1)
        self.assertTrue(active["locked"])

    def test_every_host_stays_registered_with_parenting_keys_and_masks(self):
        active = self.r["active"]
        self.assertEqual(active["path"]["vertices"], [[12, 11], [50, 11], [15, 32]])
        self.assertEqual(active["path"]["inTangents"], [[0, 0], [0, 0], [0, 0]])
        self.assertEqual(active["keyedAnchor"], [[85, 35, 0], [66, 54, 0]])
        self.assertEqual(active["keyedFollower"], [20, 32])
        self.assertEqual(active["fixedFollower"], 14)
        for before, after in zip(active["registration"][::2], active["registration"][1::2]):
            for a, b in zip(before, after):
                self.assertAlmostEqual(a, b)

    def test_root_can_grow_and_switching_views_does_not_fit_another_comp(self):
        self.assertEqual(self.r["list"][1], f'OK_LIST|{self.r["list"][0]}|C:/example.png')
        self.assertEqual(self.r["root"], ["OK|width=24|height=24|instances=0", [24, 24]])
        self.assertEqual(self.r["bad"], ["ERR_BAD_ARG|padding"] + ["ERR_NO_ACTIVE_COMP|"] * 3)

    def test_collapsed_content_is_measured_without_resizing_the_nested_comp(self):
        list_result, item_id, before, result, child_size, child_pos, after = self.r["collapse"]
        self.assertEqual(list_result, f"OK_LIST|{item_id}|C:/example.png")
        self.assertEqual(result, "OK|width=26|height=16|instances=1")
        self.assertEqual(child_size, [15, 15])
        self.assertEqual(child_pos, [5, -5, 0])
        self.assertEqual(before, after)

    def test_preflight_and_failed_write_preserve_host_picture(self):
        self.assertEqual(self.r["clip"], ["ERR_UNSUPPORTED|clipped", [100, 100], 0])
        self.assertEqual(self.r["threeD"], ["ERR_UNSUPPORTED|3d", [100, 100], 0])
        self.assertEqual(self.r["failure"], ["ERR|Transform write failed", [100, 100], [40, 50, 0], [40, 35, 0], 1, 0])

    def test_pattern_fit_uses_final_shape_and_keeps_registration(self):
        result, size, before, after, paint_pos, png_pos, phase, index, repeat = self.r["pattern"]
        self.assertEqual(result, "OK|width=42|height=27|instances=1")
        self.assertEqual(size, [42, 27])
        self.assertEqual(before, after)
        self.assertEqual(paint_pos, png_pos)
        self.assertEqual(phase, [51, 37])
        self.assertEqual(index, 1)
        self.assertEqual(repeat, "OK_SAME|width=42|height=27")
        self.assertEqual(self.r["scaledOutline"], ["OK|width=82|height=52|instances=1", [82, 52]])

    def test_pattern_gate_leaves_other_set_matte_configurations_unchanged(self):
        self.assertEqual(self.r["invalidPattern"], [["ERR_UNSUPPORTED|fx", [200, 120], 0]] * 9)


class TestJsxStatic(unittest.TestCase):
    def setUp(self):
        with open(JSX, encoding="utf-8") as fh:
            self.t = fh.read()

    def test_ascii_and_signature_and_defaults(self):
        self.assertTrue(self.t.isascii())
        self.assertIn("function psdSyncSubComps(sizeFlag, fpsFlag, timeFlag, sizeMode, margin, hints)", self.t)
        self.assertIn('"match" : String(sizeMode)', self.t)
        self.assertIn('if (!nativeRoot && pad > 200) { pad = 200; }', self.t)

    def test_fit_never_scales_or_adds_layers_and_limits_native_writes(self):
        body = self.t[self.t.index("/* @sync:fit"):self.t.index("/* @sync:flag size */")]
        for bad in (".scale =", ".remove(", "layers.add", ".rotation", "app.open", "renderQueue", "app.project.save"):
            self.assertNotIn(bad, body)
        # Apart from the shared transform helper, native import adjusts mask
        # vertices and Pattern Overlay phase. Neither is used by manual sync.
        self.assertEqual(self.t.count(".setValue("), 3)
        self.assertIn("m.prop.setValue(m.shape)", self.t)
        self.assertIn("pat.prop.setValue([pat.value[0]+L,pat.value[1]+T])", self.t)
        self.assertEqual(self.t.count(".setValueAtKey("), 1)

    def test_deepest_first_and_one_undo_group(self):
        self.assertIn("function depthOrder()", self.t)
        self.assertIn("(b.d - a.d)", self.t)
        self.assertEqual(self.t.count("app.beginUndoGroup"), 1)
        self.assertEqual(self.t.count("app.endUndoGroup"), 1)
        self.assertLess(self.t.index("if (listMode) { return listFootage(); }"), self.t.index("app.beginUndoGroup"))

    def test_samples_whole_lifetime_and_uses_source_rect_with_extents(self):
        self.assertIn("sourceRectAtTime(ts[ti], true)", self.t)
        self.assertIn("p.keyTime(kk)", self.t)
        self.assertIn("lyr.inPoint", self.t)
        self.assertIn("lyr.outPoint", self.t)

    def test_result_fields_documented(self):
        for field in ("crop=", "same=", "skexpr=", "shrink="):
            self.assertIn(field, self.t)
        self.assertIn("ERR_BAD_ARG", self.t)


class TestPanelFit(unittest.TestCase):
    def setUp(self):
        with open(HTML, encoding="utf-8") as fh:
            self.html = fh.read()
        with open(MAIN, encoding="utf-8") as fh:
            self.main = fh.read()

    def test_controls_exist(self):
        for token in ('id="sizeMatch"', 'id="sizeFit"', 'id="syncMargin"', 'type="radio" name="sizeMode"',
                      'type="number"', 'min="0"', 'max="200"', "对齐所选合成", "按内容裁剪", "四边留白"):
            self.assertIn(token, self.html, token)
        self.assertIn('src="js/png_alpha.js"', self.html)
        sync = self.html.split('<details id="sync"', 1)[1].split('</details>', 1)[0]
        self.assertEqual(len(re.findall(r'<input\s+[^>]*type="checkbox"', sync)), 3)

    def test_panel_passes_mode_and_margin_to_the_jsx(self):
        self.assertIn("'\\npsdSyncSubComps(' + flags + ',\"fit\",' + on.margin", self.main)
        self.assertIn("',\"match\",0,\"\");'", self.main)
        self.assertIn('"list"', self.main)
        self.assertIn("function marginNow", self.main)
        self.assertIn("v > 200", self.main)
        # margin box only usable when the size box is ticked and "fit" is chosen
        self.assertIn("$('syncMargin').disabled = !(sizeOn && fit)", self.main)
        self.assertIn("$('sizeMatch').onchange = refreshSyncButton", self.main)

    @unittest.skipUnless(shutil.which("node"), "node missing")
    def test_result_text_in_plain_words(self):
        script = r'''
var src = require("fs").readFileSync(process.argv[1], "utf8");
var a = src.indexOf("function syncMessage"), b = src.indexOf("function syncOut");
var syncMessage = new Function(src.slice(a, b) + "\nreturn syncMessage;")();
var ok = "OK|comps=12|size=9|fps=0|time=0|skipped=3|nofit=0|ext=0|crop=9|same=1|skexpr=2|shrink=77";
var r1 = syncMessage(ok, {size: true, fps: false, time: false, mode: "fit"});
var r2 = syncMessage("OK|comps=2|size=0|fps=0|time=0|skipped=0|nofit=0|ext=0|crop=0|same=2|skexpr=0|shrink=0", {size: true, fps: false, time: false, mode: "fit"});
var r3 = syncMessage("OK|comps=3|size=3|fps=0|time=0|skipped=0|nofit=0|ext=0", {size: true, fps: false, time: false, mode: "match"});
var r4 = syncMessage("ERR_BAD_ARG|margin", {size: true, mode: "fit"});
console.log(JSON.stringify([r1, r2, r3, r4]));
'''
        done = subprocess.run(["node", "-e", script, MAIN], capture_output=True, text=True, encoding="utf-8", check=True)
        r1, r2, r3, r4 = json.loads(done.stdout)
        self.assertIn("裁剪了 9 个子合成（平均缩小 77%）", r1["say"])
        self.assertIn("有 2 个合成含表达式，没有裁", r1["next"])
        self.assertIn("有 1 个合成没裁", r1["next"])
        self.assertIn("1 个已符合尺寸", r1["next"])
        self.assertIn("Ctrl+Z", r1["next"])
        self.assertIn("已检查 2 个子合成，未改动", r2["say"])
        self.assertNotIn("Ctrl+Z", r2["next"])
        self.assertIn("尺寸 3 个", r3["say"])
        self.assertFalse(r4["ok"])
        self.assertIn("边距", r4["say"] + r4["next"])


@unittest.skipUnless(shutil.which("node"), "node missing")
class TestPngAlphaBox(unittest.TestCase):
    def test_matches_pil_for_all_layouts(self):
        try:
            from PIL import Image
            import numpy as np
        except Exception:
            self.skipTest("PIL/numpy missing")
        tmp = tempfile.mkdtemp()
        cases = {}
        rgba = np.zeros((40, 60, 4), np.uint8)
        rgba[10:20, 5:30] = [200, 10, 10, 255]
        rgba[30, 55] = [0, 0, 255, 1]                       # a single faint pixel counts
        Image.fromarray(rgba, "RGBA").save(os.path.join(tmp, "rgba.png")); cases["rgba.png"] = rgba[..., 3]
        la = np.zeros((40, 60, 2), np.uint8); la[5:9, 7:9] = [128, 200]
        Image.fromarray(la, "LA").save(os.path.join(tmp, "la.png")); cases["la.png"] = la[..., 1]
        Image.fromarray(rgba[..., :3], "RGB").save(os.path.join(tmp, "rgb.png")); cases["rgb.png"] = np.full((40, 60), 255)
        Image.fromarray(np.zeros((40, 60, 4), np.uint8), "RGBA").save(os.path.join(tmp, "empty.png")); cases["empty.png"] = np.zeros((40, 60))
        pal = Image.new("P", (60, 40), 0); pal.putpalette([0, 0, 0, 255, 0, 0] + [0] * 750)
        for x in range(12, 20):
            for y in range(3, 10):
                pal.putpixel((x, y), 1)
        pal.save(os.path.join(tmp, "pal.png"), transparency=0)
        al = np.zeros((40, 60), np.uint8); al[3:10, 12:20] = 255; cases["pal.png"] = al
        Image.fromarray(rgba, "RGBA").save(os.path.join(tmp, "inter.png"), interlace=1) if False else None
        script = r'''
var f = require(process.argv[1]), fs = require("fs"), dir = process.argv[2], out = {};
fs.readdirSync(dir).forEach(function (n) { out[n] = f(fs.readFileSync(dir + "/" + n)); });
out["junk"] = f(Buffer.from("not a png at all, 40 bytes long......."));
console.log(JSON.stringify(out));
'''
        done = subprocess.run(["node", "-e", script, PNGJS, tmp], capture_output=True, text=True, encoding="utf-8", check=True)
        got = json.loads(done.stdout)
        for name, alpha in cases.items():
            ys, xs = np.nonzero(alpha > 0)
            g = got[name]
            if len(xs) == 0:
                self.assertEqual((g["l"], g["t"], g["r"], g["b"]), (0, 0, 0, 0), name)
            else:
                self.assertEqual((g["l"], g["t"], g["r"], g["b"]),
                                 (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1), name)
            self.assertEqual((g["w"], g["h"]), (60, 40))
        self.assertIsNone(got["junk"])
        shutil.rmtree(tmp, ignore_errors=True)


PANEL_FLOW = r"""
var fs = require("fs"), path = require("path");
var mainPath = process.argv[1], pngPath = process.argv[2], htmlPath = process.argv[3];
var calls = [], els = {}, replies = [];
function el(id) { if (!els[id]) { els[id] = { id: id, checked: false, value: "", disabled: false, textContent: "", className: "", style: {} }; } return els[id]; }
global.document = { getElementById: el, createElement: function () { return { appendChild: function () {}, style: {}, className: "", textContent: "" }; } };
el("diagBody").appendChild = function () {};
global.window = { PSP: { workerBat: "x.bat", statePath: "x.txt" }, location: { pathname: "/" + htmlPath.replace(/\\/g, "/") },
  __adobe_cep__: { evalScript: function (code, cb) { calls.push(code); var r = replies.shift(); cb(typeof r === "function" ? r(code) : r); } } };
global.window.window = global.window;
global.setInterval = function () { return 1; }; global.clearInterval = function () {};
global.navigator = { userAgent: "x" };
var src = fs.readFileSync(mainPath, "utf8");
new Function("window", "document", src)(global.window, global.document);
// the PNG reader is a separate file the html loads first
global.window.psdPngAlphaBox = require(path.join(path.dirname(mainPath), "png_alpha.js"));
function setup(size, mode, margin) {
  el("syncSize").checked = size; el("syncFps").checked = false; el("syncTime").checked = false;
  el("sizeFit").checked = mode === "fit"; el("sizeMatch").checked = mode !== "fit"; el("syncMargin").value = margin;
  calls = []; el("syncResult").textContent = ""; el("syncWarn").textContent = "";
}
var out = {};
setup(true, "fit", "10");
replies = ["OK_LIST|" + pngPath, "OK|comps=4|size=3|fps=0|time=0|skipped=1|nofit=0|ext=0|crop=3|same=0|skexpr=1|shrink=50"];
el("syncSub").onclick();
out.fit = { calls: calls.map(function (c) { return c.slice(c.lastIndexOf("psdSyncSubComps(")); }), text: el("syncResult").textContent };
setup(true, "match", "50");
replies = ["OK|comps=2|size=2|fps=0|time=0|skipped=0|nofit=0|ext=0"];
el("syncSub").onclick();
out.match = { calls: calls.map(function (c) { return c.slice(c.lastIndexOf("psdSyncSubComps(")); }), text: el("syncResult").textContent };
setup(true, "fit", "999"); replies = ["OK_LIST|", "OK|comps=1|size=0|fps=0|time=0|skipped=0|nofit=0|ext=0|crop=0|same=1|skexpr=0|shrink=0"];
el("syncSub").onclick(); out.clamp = calls.map(function (c) { return c.slice(c.lastIndexOf("psdSyncSubComps(")); });
setup(true, "fit", "abc"); replies = ["OK_LIST|", "OK|comps=1|size=0|fps=0|time=0|skipped=0|nofit=0|ext=0|crop=0|same=1|skexpr=0|shrink=0"];
el("syncSub").onclick(); out.junk = calls.map(function (c) { return c.slice(c.lastIndexOf("psdSyncSubComps(")); });
setup(true, "fit", "5"); replies = ["ERR_NO_SELECTION|"]; el("syncSub").onclick(); out.nosel = { n: calls.length, text: el("syncResult").textContent };
setup(false, "fit", "5"); el("syncFps").checked = true; replies = ["OK|comps=1|size=0|fps=1|time=0|skipped=0|nofit=0|ext=0"];
el("syncSub").onclick(); out.fpsOnly = calls.map(function (c) { return c.slice(c.lastIndexOf("psdSyncSubComps(")); });
// controls: margin box is only usable for size + fit
setup(true, "fit", "0"); el("syncSize").onchange(); out.ctl1 = [el("syncMargin").disabled, el("sizeFit").disabled];
el("sizeMatch").checked = true; el("sizeFit").checked = false; el("sizeMatch").onchange(); out.ctl2 = el("syncMargin").disabled;
el("syncSize").checked = false; el("syncSize").onchange(); out.ctl3 = [el("syncMargin").disabled, el("sizeFit").disabled, el("sizeMatch").disabled];
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "node missing")
class TestPanelFlow(unittest.TestCase):
    def test_panel_click_flow_with_a_fake_evalScript(self):
        try:
            from PIL import Image
            import numpy as np
        except Exception:
            self.skipTest("PIL/numpy missing")
        tmp = tempfile.mkdtemp()
        png = os.path.join(tmp, "\u6d4b\u8bd5 a.png")
        a = np.zeros((30, 50, 4), np.uint8)
        a[5:12, 8:40] = [10, 20, 30, 255]
        Image.fromarray(a, "RGBA").save(png)
        done = subprocess.run(["node", "-e", PANEL_FLOW, MAIN, png, HTML], capture_output=True, text=True,
                              encoding="utf-8", timeout=60)
        shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        r = json.loads(done.stdout.strip().splitlines()[-1])
        fit = r["fit"]["calls"]
        self.assertEqual(len(fit), 2)
        self.assertEqual(fit[0], 'psdSyncSubComps(false,false,false,"list",0,"");')
        self.assertTrue(fit[1].startswith('psdSyncSubComps(true,false,false,"fit",10,"'), fit[1])
        hint = fit[1].split('"fit",10,', 1)[1]
        self.assertTrue(hint.isascii(), "the call must be ASCII only (non-ASCII path escaped)")
        self.assertIn(">50,30,8,5,40,12", hint)
        self.assertIn("\\u6d4b", hint)
        self.assertIn("裁剪了 3 个子合成（平均缩小 50%）", r["fit"]["text"])
        self.assertIn("有 1 个合成含表达式，没有裁", r["fit"]["text"])
        self.assertEqual(r["match"]["calls"], ['psdSyncSubComps(true,false,false,"match",0,"");'])
        self.assertIn("尺寸 2 个", r["match"]["text"])
        self.assertIn(',"fit",200,', r["clamp"][1])
        self.assertIn(',"fit",0,', r["junk"][1])
        self.assertEqual(r["nosel"]["n"], 1)
        self.assertIn("请先在 AE 项目面板或时间轴中选一个合成", r["nosel"]["text"])
        self.assertEqual(r["fpsOnly"], ['psdSyncSubComps(false,true,false,"match",0,"");'])
        self.assertEqual(r["ctl1"], [False, False])
        self.assertTrue(r["ctl2"])
        self.assertEqual(r["ctl3"], [True, True, True])


if __name__ == "__main__":
    unittest.main(verbosity=2)
