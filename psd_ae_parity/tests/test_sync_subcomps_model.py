# -*- coding: utf-8 -*-
"""W6 regression: behaviour of psdSyncSubComps against a small AE object model (node).

The model mimics the AE behaviours that the real AE 2027 headless runs showed
(output/rebuild/verify_w6): resizing a comp does not move the layers inside it,
AE re-computes the anchor of every layer that uses the comp as anchor * newSize/oldSize,
and project.selection/activeItem are the only way in. It checks the invariant that
matters for the user: after a size sync every instance shows the same picture
(world position of a content point is unchanged), for several parents, rotation,
anchors that are not centred, keyframed positions, parent links and scaled layers.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
JSX = os.path.join(os.path.dirname(HERE), "ae_panel", "jsx", "sync_subcomps.jsx")

HARNESS = r'''
var fs = require("fs");
var src = fs.readFileSync(process.argv[1], "utf8");
var nextId = 1;
function Prop(v) { this.value = v; this.keys = null; this.dimensionsSeparated = false; }
Object.defineProperty(Prop.prototype, "numKeys", { get: function () { return this.keys ? this.keys.length : 0; } });
Prop.prototype.setValue = function (v) {
  if (this.keys) { throw new Error("keyed"); }
  this.value = v.slice ? v.slice() : v;
};
Prop.prototype.keyValue = function (k) { return this.keys[k - 1].slice(); };
Prop.prototype.setValueAtKey = function (k, v) { this.keys[k - 1] = v.slice(); };
function Group(pos) { var g = { "ADBE Position": new Prop(pos), "ADBE Anchor Point": new Prop([0, 0, 0]) };
  this.g = g; }
Group.prototype.property = function (n) { return this.g[n]; };
function Layer(pos, source) {
  this.t = new Group(pos); this.source = source || null; this.parent = null;
  var self = this; this.property = function (n) { return n === "ADBE Transform Group" ? self.t : null; };
}
function CompItem(w, h) { this.id = nextId++; this.width_ = w; this.height_ = h; this.layers_ = [];
  this.frameRate = 24; this.duration = 5; this.displayStartTime = 0; this.users = []; }
Object.defineProperty(CompItem.prototype, "numLayers", { get: function () { return this.layers_.length; } });
Object.defineProperty(CompItem.prototype, "usedIn", { get: function () { return this.users; } });
CompItem.prototype.layer = function (i) { return this.layers_[i - 1]; };
CompItem.prototype.add = function (l) { this.layers_.push(l);
  if (l.source && l.source.users.indexOf(this) < 0) { l.source.users.push(this); } return l; };
Object.defineProperty(CompItem.prototype, "width", { get: function () { return this.width_; },
  set: function (v) { this.resize(v, this.height_); } });
Object.defineProperty(CompItem.prototype, "height", { get: function () { return this.height_; },
  set: function (v) { this.resize(this.width_, v); } });
CompItem.prototype.resize = function (w, h) {
  var kx = w / this.width_, ky = h / this.height_;
  this.users.forEach(function (u) { u.layers_.forEach(function (l) { if (l.source === this) {
    var a = l.t.g["ADBE Anchor Point"];
    if (a.keys) { a.keys = a.keys.map(function (v) { return [v[0] * kx, v[1] * ky, v[2]]; }); }
    else { a.value = [a.value[0] * kx, a.value[1] * ky, a.value[2]]; } } }, this); }, this);
  this.width_ = w; this.height_ = h;
};
global.CompItem = CompItem;
function CameraLayer(pos) { Layer.call(this, pos); }
function LightLayer(pos) { Layer.call(this, pos); }
global.CameraLayer = CameraLayer; global.LightLayer = LightLayer;
var log = [];
function run(sel, f) {
  var ug = 0;
  var app = { project: { selection: sel, activeItem: null }, beginUndoGroup: function () { ug++; }, endUndoGroup: function () { ug--; } };
  var fn = new Function("app", "CompItem", src + "\nreturn psdSyncSubComps(" + f + ");");
  var r = fn(app, CompItem);
  if (ug !== 0) { throw new Error("undo group unbalanced"); }
  return r;
}
// world position of content point (cx,cy) of `child` as seen through `layer` in a parent comp (2D, rotation deg, scale %)
function world(layer, cx, cy, rot, sc) {
  var pos = layer.t.g["ADBE Position"].value, anc = layer.t.g["ADBE Anchor Point"].value;
  var x = (cx - anc[0]) * sc / 100, y = (cy - anc[1]) * sc / 100, r = rot * Math.PI / 180;
  return [pos[0] + x * Math.cos(r) - y * Math.sin(r), pos[1] + x * Math.sin(r) + y * Math.cos(r)];
}
var out = {};
(function () {
  // ---- many parents, rotation, scale, non centred anchor, keyed anchor
  var base = new CompItem(200, 120), p1 = new CompItem(200, 120), p2 = new CompItem(200, 120), c = new CompItem(100, 80);
  var l1 = p1.add(new Layer([60, 50, 0], c)); l1.t.g["ADBE Anchor Point"].value = [50, 40, 0];
  var l1b = p1.add(new Layer([150, 90, 0], c)); l1b.t.g["ADBE Anchor Point"].value = [10, 10, 0];
  var l2 = p2.add(new Layer([140, 70, 0], c)); l2.t.g["ADBE Anchor Point"].value = [50, 40, 0];
  var lo = base.add(new Layer([100, 60, 0], p1)), lo2 = base.add(new Layer([100, 60, 0], p2));
  var other = new CompItem(300, 200); var lx = other.add(new Layer([200, 120, 0], c)); lx.t.g["ADBE Anchor Point"].value = [50, 40, 0];
  var inst = [[l1, 0, 100], [l1b, 0, 100], [l2, 0, 150], [lx, -20, 80]];
  var cx = 37, cy = 21;
  var before = inst.map(function (i) { return world(i[0], cx, cy, i[1], i[2]); });
  var rotAnc = l1.t.g["ADBE Anchor Point"];
  var inner = c.add(new Layer([50, 40, 0])), innerK = c.add(new Layer([10, 10, 0])), innerP = c.add(new Layer([5, 5, 0]));
  innerK.t.g["ADBE Position"].keys = [[10, 10, 0], [30, 30, 0]];
  innerP.parent = inner;
  var in3d = c.add(new Layer([20, 20, 5])); in3d.threeDLayer = true;
  var inCam = c.add(new CameraLayer([50, 40, -140])), inLight = c.add(new LightLayer([10, 10, -50]));
  var in3dKid = c.add(new Layer([3, 3, 0])); in3dKid.threeDLayer = true; in3dKid.parent = in3d;
  var res = run([base], "true,false,false");
  // content moved by +50,+20 inside C, so content point (cx,cy) is now (cx+50,cy+20)
  var after = inst.map(function (i) { return world(i[0], cx + 50, cy + 20, i[1], i[2]); });
  out.res = res;
  out.dw = before.map(function (b, k) { return Math.hypot(b[0] - after[k][0], b[1] - after[k][1]); });
  out.inner = inner.t.g["ADBE Position"].value;
  out.keyed = innerK.t.g["ADBE Position"].keys;
  out.parented = innerP.t.g["ADBE Position"].value;
  out.size = [c.width, c.height];
  out.p3d = in3d.t.g["ADBE Position"].value; out.cam = inCam.t.g["ADBE Position"].value;
  out.light = inLight.t.g["ADBE Position"].value;
})();
(function () {
  // ---- 3D layer under a 2D parent cannot be fixed exactly -> nofit
  var base = new CompItem(200, 120), c = new CompItem(100, 80);
  base.add(new Layer([100, 60, 0], c));
  var p2d = c.add(new Layer([10, 10, 0])), k3d = c.add(new Layer([4, 4, 0]));
  k3d.threeDLayer = true; k3d.parent = p2d;
  out.res3 = run([base], "true,false,false");
})();
(function () {
  // ---- cycle must not loop (AE refuses to build one, so the model builds it by hand)
  var a = new CompItem(100, 100), b = new CompItem(50, 50);
  a.add(new Layer([0, 0, 0], b)); b.add(new Layer([0, 0, 0], a));
  out.cycle = run([a], "true,true,true");
})();
(function () {
  // ---- selection rules
  var a = new CompItem(100, 100), b = new CompItem(50, 50); a.add(new Layer([0, 0, 0], b));
  var foot = { id: 99, name: "foot.png" };
  out.sel = [run([], "true,false,false"), run([foot], "true,false,false"), run([a], "false,false,false")];
})();
(function () {
  // ---- ext: instances of synced comps that live in comps outside base tree
  var base = new CompItem(200, 120), p1 = new CompItem(200, 120), c = new CompItem(100, 80);
  base.add(new Layer([0, 0, 0], p1)); p1.add(new Layer([0, 0, 0], c));
  var o1 = new CompItem(300, 200), o2 = new CompItem(300, 200);
  o1.add(new Layer([0, 0, 0], c)); o1.add(new Layer([0, 0, 0], c)); o2.add(new Layer([0, 0, 0], p1));
  out.ext = run([base], "false,true,true");
  var b2 = new CompItem(200, 120), c2 = new CompItem(100, 80); b2.add(new Layer([0, 0, 0], c2));
  out.ext0 = run([b2], "false,true,true");
})();
console.log(JSON.stringify(out));
'''


@unittest.skipUnless(shutil.which("node"), "node missing")
class TestSyncModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        done = subprocess.run(["node", "-e", HARNESS, JSX], capture_output=True, text=True,
                              timeout=60, encoding="utf-8", errors="replace")
        assert done.returncode == 0, done.stderr
        cls.r = json.loads(done.stdout.strip().splitlines()[-1])

    def test_3d_layers_camera_light_are_left_alone(self):
        # AE re-centres them itself when the comp is resized (measured in AE)
        self.assertEqual(self.r["p3d"], [20, 20, 5])
        self.assertEqual(self.r["cam"], [50, 40, -140])
        self.assertEqual(self.r["light"], [10, 10, -50])
        # a 3D layer under a 2D parent cannot be fixed exactly: reported as nofit
        self.assertRegex(self.r["res3"], r"nofit=[1-9]")

    def test_every_instance_keeps_its_picture(self):
        # four instances: two in one parent, one in another parent, one outside
        # the tree with rotation -20 and scale 80, one with a non centred anchor
        self.assertTrue(self.r["res"].startswith("OK|comps=3|size=1|"), self.r["res"])
        for d in self.r["dw"]:
            self.assertLess(d, 1e-9, self.r["dw"])
        self.assertEqual(self.r["size"], [200, 120])

    def test_inner_layers_move_by_exact_half_size_change(self):
        self.assertEqual(self.r["inner"], [100, 60, 0])           # no scale factor
        self.assertEqual(self.r["keyed"], [[60, 30, 0], [80, 50, 0]])  # keys moved
        self.assertEqual(self.r["parented"], [5, 5, 0])           # follows its parent
        self.assertTrue(self.r["res"].endswith("|nofit=0|ext=1"), self.r["res"])

    def test_ext_counts_references_outside_the_sync_set(self):
        # c used twice + p1 used once by comps outside base's tree
        self.assertTrue(self.r["ext"].endswith("|ext=3"), self.r["ext"])
        self.assertTrue(self.r["ext0"].endswith("|ext=0"), self.r["ext0"])

    def test_cycle_terminates(self):
        self.assertTrue(self.r["cycle"].startswith("OK|comps=1|"), self.r["cycle"])

    def test_selection_errors(self):
        self.assertEqual(self.r["sel"][0], "ERR_NO_SELECTION|")
        self.assertEqual(self.r["sel"][1], "ERR_NOT_COMP|foot.png")
        self.assertEqual(self.r["sel"][2], "ERR_NO_FLAG|")


PANEL_MAIN = os.path.join(os.path.dirname(HERE), "ae_panel", "js", "main.js")
WARN_HARNESS = r'''
var src = require("fs").readFileSync(process.argv[1], "utf8");
var a = src.indexOf("function syncMessage"), b = src.indexOf("function syncOut");
var syncMessage = new Function(src.slice(a, b) + "\nreturn syncMessage;")();
var ok = "OK|comps=2|size=1|fps=1|time=1|skipped=0|nofit=0|ext=4";
var none = "OK|comps=2|size=1|fps=1|time=1|skipped=0|nofit=0|ext=0";
console.log(JSON.stringify([
  syncMessage(ok, {size: true, fps: false, time: false}).warn,
  syncMessage(ok, {size: false, fps: true, time: false}).warn,
  syncMessage(ok, {size: false, fps: false, time: true}).warn,
  syncMessage(none, {size: true, fps: true, time: true}).warn]));
'''


@unittest.skipUnless(shutil.which("node"), "node missing")
class TestExtWarning(unittest.TestCase):
    def test_warning_only_for_fps_or_time_with_ext(self):
        out = subprocess.run(["node", "-e", WARN_HARNESS, PANEL_MAIN],
                             capture_output=True, text=True, encoding="utf8", check=True)
        w = json.loads(out.stdout)
        self.assertEqual(w[0], "")
        for warning in w[1:3]:
            self.assertIn("所选范围外有 4 处", warning)
            self.assertIn("帧率或时间变化", warning)
        self.assertEqual(w[3], "")


if __name__ == "__main__":
    unittest.main()
