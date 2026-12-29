# -*- coding: utf-8 -*-
"""PS clipping stacks -> shared AE ALPHA track mattes (Z rows), offline contract.

Strategy contract (rebuild/plan.py + jsx/psd2ae_build.jsx):
  * ordinary clipping stack: no extra precomp, no copied layer, no T switch,
    no parent; every clipped layer points to ONE base layer via setTrackMatte;
  * cases whose fidelity cannot be guaranteed keep the isolated precomp and
    are reported as explicit conversion exceptions;
  * AE 23.0+ is required (setTrackMatte); older hosts fail closed.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.parse

import numpy as np
from PIL import Image

from psd_ae_parity.rebuild import plan as pl

JSX = os.path.join(os.path.dirname(__file__), "..", "jsx", "psd2ae_build.jsx")


def node(nid, name, *, clipping=False, **kw):
    base = {"id": nid, "name": name, "kind": "pixel", "is_group": False,
            "visible": True, "effective_visible": True, "opacity": 255,
            "fill_opacity": 255, "blend_mode": "normal", "clipping": clipping,
            "mask": {"has_pixel_mask": False},
            "effects_meta": {"master_switch": True}, "effects": [],
            "pixels": {"file": "layers/%d.png" % nid}}
    base.update(kw)
    return base


def style():
    return {"type": "dropShadow", "index_in_type": 0, "enabled": True,
            "blend_mode": "normal", "opacity": 75, "angle": 120,
            "distance": 4.0, "size": 2.0, "color": {"rgb": [0, 0, 0]}}


class ClipMattePlanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(os.path.join(self.root, "layers"))
        for i in range(1, 7):
            Image.new("RGBA", (60, 40)).save(
                os.path.join(self.root, "layers", "%d.png" % i))
        Image.new("L", (60, 40), 200).save(os.path.join(self.root, "layers", "mask.png"))
        self.scene = {"document": {"canvas": [60, 40]}, "source_psd": "clip.psd",
                      "layers": [node(6, "bg"), node(1, "base"),
                                 node(2, "gradient", clipping=True),
                                 node(3, "texture", clipping=True),
                                 node(4, "highlight", clipping=True)]}
        self.sp = os.path.join(self.root, "scene.json")

    def _rows(self, **kw):
        with open(self.sp, "w", encoding="utf8") as fh:
            json.dump(self.scene, fh, ensure_ascii=False)
        st = pl.make_plan(self.sp, os.path.join(self.root, "out"), **kw)
        with open(st["plan_path"], "rb") as fh:
            raw = fh.read()
        raw.decode("ascii")  # plan grammar stays pure ASCII
        return st, [ln.split("|") for ln in raw.decode("ascii").splitlines()]

    def lrows(self, rows):
        return [r for r in rows if r[0] == "L"]

    def test_ordinary_stack_has_no_extra_precomp_and_shares_one_source(self):
        st, rows = self._rows()
        self.assertEqual(st["comps"], 1)                     # no " . clip group" comp
        self.assertEqual(st["counts"]["clip_comps"], 0)
        self.assertEqual(st["counts"]["clip_matte_stacks"], 1)
        self.assertEqual(st["counts"]["clip_matte_links"], 3)
        self.assertFalse(any(len(c) > 7 and c[7] == "clip" for c in rows if c[0] == "C"))
        L = self.lrows(rows)
        self.assertEqual([urllib.parse.unquote(r[3]) for r in L],
                         ["highlight", "texture", "gradient", "base", "bg"])
        z = [r for r in rows if r[0] == "Z"]
        self.assertEqual(len(z), 3)
        self.assertEqual({r[3] for r in z}, {L[3][2]})     # all -> same base
        self.assertEqual({r[4] for r in z}, {"L"})
        self.assertEqual({r[1] for r in z}, {L[3][1]})     # same comp
        self.assertEqual({r[2] for r in z}, {L[0][2], L[1][2], L[2][2]})
        self.assertTrue(all(r[13] == "0" for r in L))       # no T switch anywhere
        self.assertEqual(st["counts"]["clip_matte_fallbacks"], 0)
        self.assertTrue(st["clip_mattes"])

    def test_names_blend_opacity_visibility_and_order_are_preserved(self):
        self.scene["layers"][3]["blend_mode"] = "screen"
        self.scene["layers"][3]["opacity"] = 128
        self.scene["layers"][4]["effective_visible"] = False
        st, rows = self._rows()
        L = {urllib.parse.unquote(r[3]): r for r in self.lrows(rows)}
        self.assertEqual(L["texture"][8], "BlendMode.SCREEN")
        self.assertEqual(float(L["texture"][7]), 128)
        self.assertEqual(L["highlight"][9], "0")
        self.assertEqual(L["base"][9], "1")                 # base stays visible
        self.assertEqual(L["bg"][9], "1")                  # full-screen background kept
        self.assertEqual([r[2] for r in self.lrows(rows)], ["1", "2", "3", "4", "5"])
        z = [r for r in rows if r[0] == "Z"]
        self.assertEqual({r[3] for r in z}, {L["base"][2]})

    def test_masked_base_binds_to_effective_outline_not_a_matte_chain(self):
        # Base alpha 128 on the left half, 0 on the right; mask is constant 200.
        base = Image.new("RGBA", (60, 40))
        base.paste((255, 255, 255, 128), (0, 0, 30, 40))
        base.save(os.path.join(self.root, "layers", "1.png"))
        self.scene["layers"][1]["mask"] = {"has_pixel_mask": True,
                                           "file": "layers/mask.png"}
        st, rows = self._rows()
        L = {urllib.parse.unquote(r[3]): r for r in self.lrows(rows)}
        self.assertTrue(L["base"][11])                      # base owns a matte PNG
        z = [r for r in rows if r[0] == "Z"]
        self.assertEqual(len(z), 3)
        self.assertEqual({r[4] for r in z}, {"E"})          # effective outline, not M
        self.assertEqual({r[3] for r in z}, {L["base"][2]})
        self.assertEqual(st["counts"]["clip_matte_fallbacks"], 0)
        outline = urllib.parse.unquote(z[0][5])
        a = np.asarray(Image.open(outline).convert("RGBA"))[..., 3]
        self.assertEqual(int(a[0, 0]), 128 * 200 // 255)
        self.assertEqual(int(a[0, 45]), 0)                  # base's own transparency
        self.assertNotEqual(int(a[0, 0]), 200)              # mask-only M would be 200

    def test_no_preserve_transparency_rows_and_no_extra_row_types(self):
        _, rows = self._rows()
        self.assertFalse(any(r[0] == "L" and len(r) >= 14 and r[13] == "1" for r in rows))
        self.assertEqual({r[0] for r in rows}, {"C", "L", "Z"})

    def test_internal_ab_switch_restores_legacy_isolated_precomp(self):
        st, rows = self._rows(clip_mattes=False)
        self.assertEqual(st["comps"], 2)
        self.assertEqual(st["counts"]["clip_comps"], 1)
        self.assertFalse(any(r[0] == "Z" for r in rows))
        self.assertTrue(any(len(c) > 7 and c[7] == "clip" for c in rows if c[0] == "C"))
        inner = [r for r in self.lrows(rows) if r[1] == "2"]
        self.assertEqual([r[13] for r in inner], ["1", "1", "1", "0"])

    def test_counterexamples_keep_precomp_and_are_reported(self):
        cases = [
            ("base hidden", lambda n: n.update(effective_visible=False)),
            ("base styles", lambda n: n.update(effects=[style()])),
            ("base group", lambda n: n.update(is_group=True, kind="group",
                                              children=[node(9, "child")])),
            ("base no pixels", lambda n: n.update(pixels={"file": "missing.png"})),
        ]
        for label, mutate in cases:
            with self.subTest(label=label):
                self.setUp()
                mutate(self.scene["layers"][1])
                st, rows = self._rows()
                self.assertEqual(st["counts"]["clip_matte_fallbacks"], 1, st["notes"])
                self.assertEqual(st["counts"]["clip_matte_links"], 0)
                self.assertEqual(st["counts"]["clip_comps"], 1)
                self.assertFalse(any(r[0] == "Z" for r in rows))
                d = [d for d in st["clip_decisions"] if d["mode"] == "isolate"]
                self.assertEqual(len(d), 1)
                self.assertTrue(d[0]["reason"])
                self.assertTrue(any("isolated precomp kept" in n for n in st["notes"]))
        for label, mutate in [
            ("clipped mask", lambda n: n.update(mask={"has_pixel_mask": True,
                                                     "file": "layers/mask.png"})),
            ("clipped group", lambda n: n.update(is_group=True, kind="group",
                                                 children=[node(9, "child")])),
            ("clipped adjustment", lambda n: n.update(adjustment={"type": "invert",
                                                                   "parsed": True})),
            ("clipped styles", lambda n: n.update(effects=[style()])),
        ]:
            with self.subTest(label=label):
                self.setUp()
                mutate(self.scene["layers"][2])
                st, rows = self._rows()
                self.assertEqual(st["counts"]["clip_matte_fallbacks"], 1, st["notes"])
                self.assertEqual(st["counts"]["clip_matte_links"], 0)
                self.assertFalse(any(r[0] == "Z" for r in rows))

    def test_semi_transparent_base_falls_back_but_blend_does_not(self):
        # Real-AEP A/B (2026-12-28): a 60% PS base opacity made the platform
        # alpha go 208 -> 227 with 4065 new >24 pixels INSIDE the platform.
        # Group opacity applies after the stack is composited; per-layer mattes
        # re-accumulate alpha. Blend mode is still safe (SCREEN vs NORMAL: 0 diff).
        self.scene["layers"][1].update(opacity=128)
        st, rows = self._rows()
        self.assertEqual(st["counts"]["clip_matte_fallbacks"], 1)
        self.assertEqual(st["counts"]["clip_matte_links"], 0)
        self.assertFalse(any(r[0] == "Z" for r in rows))
        d = [d for d in st["clip_decisions"] if d["mode"] == "isolate"]
        self.assertIn("group opacity", d[0]["reason"])

        self.setUp()
        self.scene["layers"][1].update(blend_mode="multiply")
        st, rows = self._rows()
        self.assertEqual(st["counts"]["clip_matte_fallbacks"], 0)
        self.assertEqual(st["counts"]["clip_matte_links"], 3)
        self.assertEqual(len([r for r in rows if r[0] == "Z"]), 3)
        L = {urllib.parse.unquote(r[3]): r for r in self.lrows(rows)}
        self.assertIn("MULTIPLY", urllib.parse.unquote(L["base"][8]))

    def test_long_continuous_stack_shares_one_base_no_chain(self):
        # A base followed by 4 consecutive clipped layers is ONE stack: no
        # per-layer chaining, no intermediate matte sources.
        self.scene["layers"][1]["clipping"] = True
        st, rows = self._rows()
        L = self.lrows(rows)
        z = [r for r in rows if r[0] == "Z"]
        self.assertEqual(len(z), 4)
        self.assertEqual({r[3] for r in z}, {L[-1][2]})    # all -> bg
        self.assertEqual({r[2] for r in z}, {r[2] for r in L[:-1]})
        self.assertEqual(st["counts"]["clip_matte_stacks"], 1)
        self.assertFalse(any(r[0] == "L" and r[13] == "1" for r in L))

    def test_missing_clipped_pixels_is_a_declared_exception(self):
        # _emit_ref_ok guards the whole stack before anything is emitted.
        self.scene["layers"][2]["pixels"] = {"file": "missing.png"}
        st, rows = self._rows()
        self.assertEqual(st["counts"]["clip_matte_fallbacks"], 1)
        self.assertFalse(any(r[0] == "Z" for r in rows))
        self.assertTrue(any("isolated precomp kept" in n for n in st["notes"]))

    def test_z_rows_refer_to_real_l_rows(self):
        st, rows = self._rows()
        keys = {(r[1], r[2]) for r in self.lrows(rows)}
        for z in [r for r in rows if r[0] == "Z"]:
            self.assertIn((z[1], z[2]), keys)
            self.assertIn((z[1], z[3]), keys)
            self.assertNotEqual(z[2], z[3])                 # no self / chain binding


class ClipMatteJsxTest(unittest.TestCase):
    """Run the production JSX helper with AE-like fakes (same pattern as
    tests/test_direct_layers.py)."""
    def run_fixture(self, fixture):
        with open(JSX, encoding="ascii") as fh:
            source = fh.read()
        program = source[source.index("function applyClipMattes"):
                         source.index("function MAIN")]
        result = subprocess.run(["node", "-"], input=program + fixture, text=True,
                                capture_output=True, encoding="utf8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    HEAD = r"""
const assert = require('node:assert/strict');
const TrackMatteType = {ALPHA: 5013};
const app = {version: "27.0"};
var HAS_TRACK_MATTE_API = parseFloat(app.version) >= 23;
function P(o,k,d){ return o && o[k] !== undefined ? o[k] : d; }
const lines = [];
function w(s){ lines.push(s); }
function layer(name){
    return {name:name, enabled:true, hasTrackMatte:false, trackMatteLayer:null,
            setTrackMatte(m,t){
                this.hasTrackMatte=true; this.trackMatteLayer=m; this.trackMatteType=t;
                m.enabled=false;                       // AE switches the eye off
            }};
}
const base=layer("base"), a=layer("a"), b=layer("b"), c=layer("c"), bg=layer("bg");
const LMAP={"1:1":c,"1:2":b,"1:3":a,"1:4":base,"1:5":bg};
const LAYEREN={"1:1":true,"1:2":true,"1:3":true,"1:4":true,"1:5":true};
const OWNM={};
"""

    def test_shared_matte_no_chain_and_base_eye_restored(self):
        self.run_fixture(self.HEAD + r"""
const rows=[["C","1","root"],["Z","1","1","4","L"],["Z","1","2","4","L"],
            ["Z","1","3","4","L"]];
const r=applyClipMattes(rows,LMAP,OWNM,LAYEREN);
assert.deepEqual(r,{bound:3,restored:3,failed:0,skipped:0});
assert.equal(a.trackMatteLayer,base);
assert.equal(b.trackMatteLayer,base);
assert.equal(c.trackMatteLayer,base);
assert.equal(a.trackMatteType,5013);
assert.equal(base.enabled,true);           // base still visible in the comp
assert.equal(bg.hasTrackMatte,false);     // full-screen background untouched
assert.equal(a.parent,undefined);         // no parent-child binding
assert.equal(lines.pop(),"CLIP_MATTES bound=3 restored=3 failed=0 skipped=0");
""")

    def test_effective_outline_source_kind(self):
        self.run_fixture(self.HEAD + r"""
const matte=layer("MATTE"); matte.enabled=false; OWNM["1:4"]=matte;
const rows=[["Z","1","3","4","M"],["Z","1","2","4","M"]];
const r=applyClipMattes(rows,LMAP,OWNM,LAYEREN);
assert.deepEqual(r,{bound:2,restored:0,failed:0,skipped:0});
assert.equal(a.trackMatteLayer,matte);
assert.equal(b.trackMatteLayer,matte);
assert.equal(base.hasTrackMatte,false);   // no chain: base -> own matte -> clipped
assert.equal(matte.enabled,false);
""")

    def test_conflict_and_missing_layer_are_not_silently_bound(self):
        self.run_fixture(self.HEAD + r"""
a.hasTrackMatte=true;                       // e.g. an own pixel mask / group mask
const rows=[["Z","1","3","4","L"],["Z","1","9","4","L"],["Z","1","1","4","L"]];
const r=applyClipMattes(rows,LMAP,OWNM,LAYEREN);
assert.deepEqual(r,{bound:1,restored:1,failed:1,skipped:1});
assert.equal(c.trackMatteLayer,base);
assert.ok(lines.some(s=>s.indexOf("WARN clip matte conflict")===0));
assert.ok(lines.some(s=>s.indexOf("WARN clip matte missing layer")===0));
""")

    def test_older_ae_fails_closed_without_legacy_index_minus_one(self):
        self.run_fixture(self.HEAD + r"""
HAS_TRACK_MATTE_API = false;
const rows=[["Z","1","1","4","L"]];
const r=applyClipMattes(rows,LMAP,OWNM,LAYEREN);
assert.deepEqual(r,{bound:0,restored:0,failed:1,skipped:0});
assert.equal(c.hasTrackMatte,false);
assert.ok(lines.some(s=>s.indexOf("ERROR clip matte requires AE 23.0+")===0));
""")

    def test_js_helper_is_ascii(self):
        with open(JSX, "rb") as fh:
            fh.read().decode("ascii")


class NativeClipMatteJsxTest(unittest.TestCase):
    """The default V3 product path: Adobe's clip-group precomp -> shared matte."""
    def run_fixture(self, fixture):
        with open(JSX, encoding="ascii") as fh:
            source = fh.read()
        program = (source[source.index("function v3CopyLayer"):
                          source.index("function v3ApplyLayout")]
                   + source[source.index("// ---- Clip-matte flattening"):
                            source.index("function v3Import")])
        result = subprocess.run(["node", "-"], input=program + self.HEAD + fixture,
                                text=True, capture_output=True, encoding="utf8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    HEAD = r"""
const assert = require('node:assert/strict');
const TrackMatteType = {ALPHA: 5013};
const BlendingMode = {NORMAL: 1, MULTIPLY: 2};
const app = {version:"27.0", project:{numItems:0, item(){}}};
var HAS_TRACK_MATTE_API = true;
function P(o,k,d){ return o && o[k] !== undefined ? o[k] : d; }
const lines = []; function w(s){ lines.push(s); }
const styleMigrations = [];
function v3PlaceStyles(holder,target){
    if(holder.__opaqueStyle){ throw new Error("opaque "+holder.__opaqueStyle); }
    styleMigrations.push(holder.name+"->"+target.name);
}
class CompItem {}
class TextLayer {}
class ShapeLayer {}
function val(v){ return {value:v, setValue(x){this.value=x}}; }
let nextId = 100;
function props(opacity){
    const t = {"ADBE Position":val([400,300]),"ADBE Anchor Point":val([400,300]),
               "ADBE Scale":val([100,100]),"ADBE Rotate Z":val(0),
               "ADBE Opacity":val(opacity === undefined ? 100 : opacity)};
    return {"ADBE Transform Group":{property(k){return t[k]}},
            "ADBE Mask Parade":{numProperties:0},
            "ADBE Effect Parade":{numProperties:0},
            "ADBE Layer Styles":{numProperties:0}};
}
class Comp extends CompItem {
    constructor(name, w, h){ super(); this.name=name; this.width=w||800; this.height=h||600;
        this.layers=[]; this.usedIn=[]; this.removed=false; }
    get numLayers(){ return this.layers.length; }
    layer(i){ return this.layers[i-1]; }
    remove(){ this.removed=true; }
}
class Layer {
    constructor(name, opts){
        Object.assign(this,{id:++nextId,name:name,enabled:true,label:0,shy:false,
            blendingMode:BlendingMode.NORMAL,preserveTransparency:false,
            hasTrackMatte:false,trackMatteLayer:null,parent:null,locked:false,
            collapseTransformation:false,threeDLayer:false,adjustmentLayer:false,
            timeRemapEnabled:false,startTime:0,stretch:100,inPoint:0,outPoint:1,
            source:null,containingComp:null,removed:false},opts||{});
        this.p=props(opts && opts.opacity);
    }
    property(k){ return this.p[k]; }
    setTrackMatte(m,t){ this.hasTrackMatte=true; this.trackMatteLayer=m;
        this.trackMatteType=t; m.enabled=false; }
    copyToComp(c){
        const clone=new Layer(this.name,{enabled:this.enabled,label:this.label,
            blendingMode:this.blendingMode,preserveTransparency:this.preserveTransparency,
            opacity:this.p['ADBE Transform Group'].property('ADBE Opacity').value,
            source:this.source,containingComp:c});
        c.layers.unshift(clone); return clone;
    }
    moveBefore(target){
        const c=this.containingComp, from=c.layers.indexOf(this);
        c.layers.splice(from,1);
        c.layers.splice(c.layers.indexOf(target),0,this);
    }
    remove(){
        const c=this.containingComp;
        if(c){ const i=c.layers.indexOf(this); if(i>=0){ c.layers.splice(i,1); } }
        if(this.source instanceof Comp){
            // AE: CompItem.usedIn holds PARENT COMPS, not layer instances.
            // It goes empty only when the last referencing layer is gone.
            const still = c.layers.some(l => l !== this && l.source === this.source);
            if(!still){
                const k=this.source.usedIn.indexOf(c);
                if(k>=0){ this.source.usedIn.splice(k,1); }
            }
        }
        this.removed=true;
    }
}
function fixture(){
    const root=new Comp("root"), body=new Comp("clip group");
    const bg=new Layer("bg",{containingComp:root});
    const base=new Layer("base",{containingComp:body});
    const a=new Layer("gradient",{containingComp:body,preserveTransparency:true});
    const b=new Layer("texture",{containingComp:body,preserveTransparency:true});
    const c=new Layer("highlight",{containingComp:body,preserveTransparency:true});
    body.layers=[c,b,a,base];       // index 1 = topmost
    const inst=new Layer("inst",{containingComp:root,source:body});
    body.usedIn=[root];             // AE scripting model: parent CompItem
    root.layers=[inst,bg];
    const items=[root,body];
    app.project.numItems=items.length;
    app.project.item=function(i){ return items[i-1]; };
    return {root,body,inst,base,a,b,c,bg,items};
}
"""

    def test_native_clip_group_is_flattened_to_one_shared_matte(self):
        self.run_fixture(r"""
const f=fixture();
const r=v3FlattenClipGroups(f.root);
assert.deepEqual(r,{flat:1,kept:0,failed:0});
assert.equal(f.inst.removed,true);
assert.equal(f.body.removed,true);
assert.deepEqual(f.root.layers.map(l=>l.name),
                 ["highlight","texture","gradient","base","bg"]);
const base=f.root.layers[3];
for(const l of f.root.layers.slice(0,3)){
    assert.equal(l.hasTrackMatte,true);
    assert.equal(l.trackMatteLayer,base);
    assert.equal(l.trackMatteType,5013);
    assert.equal(l.preserveTransparency,false);
    assert.equal(l.parent,null);
}
assert.equal(base.enabled,true);        // eye restored
assert.equal(base.hasTrackMatte,false); // no chain
assert.equal(f.bg.hasTrackMatte,false);
assert.equal(lines.pop(),"V3 CLIPMATTE flat=1 kept=0 failed=0");
""")

    def test_group_opacity_is_kept_but_blend_is_flattened(self):
        # Real-AEP A/B (2026-12-28): flattening a group whose opacity lives on
        # the precomp instance makes the result too opaque (alpha 208 -> 227).
        self.run_fixture(r"""
const f=fixture();
f.inst.p['ADBE Transform Group'].property('ADBE Opacity').setValue(60);
assert.deepEqual(v3FlattenClipGroups(f.root),{flat:0,kept:1,failed:0});
assert.ok(lines.some(s=>s.indexOf("instance opacity < 100% (group opacity)")>0));
""")
        self.run_fixture(r"""
const f=fixture();
f.base.p['ADBE Transform Group'].property('ADBE Opacity').setValue(50);
assert.deepEqual(v3FlattenClipGroups(f.root),{flat:0,kept:1,failed:0});
assert.ok(lines.some(s=>s.indexOf("base opacity < 100% (group opacity)")>0));
""")
        self.run_fixture(r"""
const f=fixture();
f.base.blendingMode=BlendingMode.SCREEN;
assert.deepEqual(v3FlattenClipGroups(f.root),{flat:1,kept:0,failed:0});
""")
        # Measured on AE 27 with the production flatten layout (opaque base,
        # 100x100 clipped solid): a SCREEN blend on the precomp INSTANCE is a
        # group blend that the flat copies never carry (10000 px, max 184),
        # so it keeps the isolated precomp.
        self.run_fixture(r"""
const f=fixture();
f.inst.blendingMode=BlendingMode.SCREEN;
assert.deepEqual(v3FlattenClipGroups(f.root),{flat:0,kept:1,failed:0});
assert.ok(lines.some(s=>s.indexOf("instance blend mode")>0));
""")
        # Same blend on a clipped layer (and on the base above) survives the
        # copy with 0 diff against native in the same probe, so it may flatten.
        self.run_fixture(r"""
const f=fixture();
f.a.blendingMode=BlendingMode.SCREEN;
assert.deepEqual(v3FlattenClipGroups(f.root),{flat:1,kept:0,failed:0});
assert.equal(f.a.blendingMode,BlendingMode.SCREEN);
""")

    def test_instance_styles_are_migrated_onto_the_copied_base(self):
        # Instance styles are no longer a blanket exception: the flatten moves
        # them onto the new base with v3PlaceStyles before deleting the instance.
        self.run_fixture(r"""
const f=fixture();
f.inst.p['ADBE Layer Styles']={numProperties:1,property(){return {enabled:true}}};
assert.deepEqual(v3FlattenClipGroups(f.root),{flat:1,kept:0,failed:0});
assert.deepEqual(styleMigrations,["inst->base"]);
assert.equal(f.inst.removed,true);
assert.equal(f.body.removed,true);
""")

    def test_uncloneable_instance_style_rolls_back_every_copy(self):
        self.run_fixture(r"""
const f=fixture();
const before=f.root.layers.slice();
f.inst.p['ADBE Layer Styles']={numProperties:1,property(){return {enabled:true}}};
f.inst.__opaqueStyle="gradientFill";
assert.deepEqual(v3FlattenClipGroups(f.root),{flat:0,kept:0,failed:1});
assert.deepEqual(f.root.layers,before);
assert.equal(f.inst.removed,false);
assert.equal(f.body.removed,false);
assert.ok(lines.some(s=>s.indexOf("V3 CLIPMATTE FAIL")===0));
""")

    def test_counterexamples_are_kept_with_a_reason(self):
        for label, js in [
            ("hidden base", "f.base.enabled=false;"),
            ("clipped matte", "f.b.hasTrackMatte=true;"),
            ("clipped styles", "f.b.p['ADBE Layer Styles']={numProperties:1,property(){return {enabled:true}}};"),
            ("base masks", "f.base.p['ADBE Mask Parade'].numProperties=1;"),
            ("transformed instance", "f.inst.startTime=0.5;"),
            ("not a clipping stack", "f.b.preserveTransparency=false;"),
            ("linked copies", "f.inst.parent=f.bg;"),
            ("size mismatch", "f.body.width=400;"),
        ]:
            with self.subTest(label=label):
                self.run_fixture("""
const f=fixture();
""" + js + r"""
const before=f.root.layers.slice();
const r=v3FlattenClipGroups(f.root);
assert.deepEqual(r,{flat:0,kept:1,failed:0});
assert.equal(f.inst.removed,false);
assert.equal(f.body.removed,false);
assert.deepEqual(f.root.layers,before);
assert.ok(lines.some(s=>s.indexOf("V3 CLIPMATTE KEEP")===0));
""")

    def test_generated_pattern_clip_comps_keep_their_isolation(self):
        self.run_fixture(r"""
const f=fixture();
f.body.name="group \u00b7 \u526a\u8d34";
let r=v3FlattenClipGroups(f.root);
assert.deepEqual(r,{flat:0,kept:0,failed:0});
assert.equal(f.inst.removed,false);
f.body.name="clip group";
const folder={}; f.body.parentFolder=folder;
r=v3FlattenClipGroups(f.root,folder);
assert.deepEqual(r,{flat:0,kept:0,failed:0});
assert.equal(f.inst.removed,false);
""")

    def test_old_ae_keeps_adobe_structure(self):
        self.run_fixture(r"""
const f=fixture();
HAS_TRACK_MATTE_API=false;
const r=v3FlattenClipGroups(f.root);
assert.deepEqual(r,{flat:0,kept:0,failed:0});
assert.equal(f.inst.removed,false);
assert.ok(lines.some(s=>s.indexOf("V3 CLIPMATTE skipped: requires AE 23.0+")===0));
""")

    def test_removed_body_is_never_read_again_for_logging(self):
        # AE ExtendScript raises "Object is invalid" on ANY property of a
        # removed CompItem, including .name. The FLAT log used to read it after
        # v3FlattenOneClipGroup had already removed the body, aborting the build.
        self.run_fixture(r"""
Object.defineProperty(Comp.prototype,"name",{
    configurable:true,
    get(){ if(this.removed){ throw new Error("Object is invalid"); } return this._name; },
    set(v){ this._name=v; }
});
const f=fixture();
const r=v3FlattenClipGroups(f.root);
assert.deepEqual(r,{flat:1,kept:0,failed:0});
assert.ok(lines.some(s=>s==="V3 CLIPMATTE FLAT clip group"));
assert.equal(lines.pop(),"V3 CLIPMATTE flat=1 kept=0 failed=0");
""")

    def test_body_removed_by_a_previous_flatten_is_skipped(self):
        self.run_fixture(r"""
Object.defineProperty(Comp.prototype,"name",{
    configurable:true,
    get(){ if(this.removed){ throw new Error("Object is invalid"); } return this._name; },
    set(v){ this._name=v; }
});
const f=fixture();
const other=new Comp("nested clip group");
const ob=new Layer("other base",{containingComp:other});
const oa=new Layer("other clipped",{containingComp:other,preserveTransparency:true});
other.layers=[oa,ob];
const oi=new Layer("other inst",{containingComp:f.root,source:other});
other.usedIn=[f.root];
f.root.layers.push(oi);
f.items.push(other);
app.project.numItems=f.items.length;
const origRemove=f.body.remove.bind(f.body);
f.body.remove=function(){ origRemove(); other.remove(); };
const r=v3FlattenClipGroups(f.root);
assert.deepEqual(r,{flat:1,kept:0,failed:0});
assert.equal(f.body.removed,true);
assert.equal(other.removed,true);
""")

    def test_failed_binding_rolls_back_every_copied_layer(self):
        self.run_fixture(r"""
const f=fixture();
Layer.prototype.setTrackMatte=function(){ throw new Error("no api"); };
const before=f.root.layers.slice();
const r=v3FlattenClipGroups(f.root);
assert.deepEqual(r,{flat:0,kept:0,failed:1});
assert.deepEqual(f.root.layers,before);
assert.equal(f.inst.removed,false);
assert.equal(f.body.removed,false);
assert.ok(lines.some(s=>s.indexOf("V3 CLIPMATTE FAIL")===0));
""")


class VersionGateTest(unittest.TestCase):
    def test_panel_manifest_matches_settrackmatte_minimum(self):
        import xml.etree.ElementTree as ET
        path = os.path.join(os.path.dirname(__file__), "..", "ae_panel", "CSXS",
                            "manifest.xml")
        root = ET.parse(path).getroot()
        hosts = [h for h in root.iter("Host") if h.get("Name") == "AEFT"]
        self.assertEqual(len(hosts), 1)
        low = float(hosts[0].get("Version").strip("[]").split(",")[0])
        self.assertGreaterEqual(low, 23.0)
        with open(JSX, encoding="ascii") as fh:
            src = fh.read()
        self.assertIn("var HAS_TRACK_MATTE_API = parseFloat(app.version) >= 23;", src)
        self.assertIn("v3FlattenClipGroups(root, folder);", src)
        self.assertIn("applyClipMattes(rows, LMAP, OWNM, LAYEREN);", src)


if __name__ == "__main__":
    unittest.main()
