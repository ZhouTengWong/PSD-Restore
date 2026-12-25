# -*- coding: utf-8 -*-
"""W3 tests for psd_ae_parity.rebuild.plan (offline, no AE): style rows, angle
conversion, instance counting, smart transforms/filters, pass-through handling."""
import json
import os
import shutil
import tempfile
import unittest
import urllib.parse

import numpy as np
from PIL import Image

from psd_ae_parity.rebuild import plan as pl


def _ds(i, enabled=True, angle=90.0):
    return {"type": "drop_shadow", "index_in_type": i, "enabled": enabled,
            "blend_mode": "multiply", "color": {"rgb": [0, 0, 0]}, "opacity_pct": 50.0,
            "angle": angle, "distance": 5.0, "spread_choke": 0.0, "size": 3.0,
            "noise_pct": 0.0, "layer_conceals": True}


class AngleTest(unittest.TestCase):
    def test_drop_shadow_direction_formula(self):
        # (-90 - a) mod 360, verified in AE (S2 synthetic squares 30/135/-60).
        self.assertEqual(pl.ae_drop_shadow_direction(30), 240.0)
        self.assertEqual(pl.ae_drop_shadow_direction(135), 135.0)
        self.assertEqual(pl.ae_drop_shadow_direction(-60), 330.0)
        self.assertEqual(pl.ae_drop_shadow_direction(90), 180.0)
        self.assertEqual(pl.ae_drop_shadow_direction(-90), 0.0)

    def test_layer_style_keeps_ps_angle(self):
        p, _ = pl.style_params(_ds(0, angle=-90.0))
        self.assertEqual(p["localLightingAngle"], "-90")
        self.assertEqual(p["useGlobalAngle"], "0")
        self.assertEqual(p["mode2"], "5")
        self.assertEqual(p["distance"], "5")


class InstanceTest(unittest.TestCase):
    def setUp(self):
        self.fx = [_ds(0), _ds(1), _ds(2, enabled=False), _ds(3),
                   {"type": "outer_glow", "index_in_type": 0, "enabled": False,
                    "blend_mode": "screen", "opacity_pct": 75.0},
                   {"type": "stroke", "index_in_type": 0, "enabled": True,
                    "blend_mode": "normal", "stroke_size": 1.0, "position": "outside"}]

    def test_count_instances(self):
        c = pl.count_instances(self.fx)
        self.assertEqual(c["dropShadow"], {"enabled": 3, "disabled": 1})
        self.assertEqual(c["outerGlow"], {"enabled": 0, "disabled": 1})
        self.assertEqual(c["frameFX"], {"enabled": 1, "disabled": 0})

    def test_first_instance_on_main_rest_on_copies(self):
        recs = [r for r in pl.plan_style_instances(self.fx) if r["kind"] == "dropShadow"]
        self.assertEqual([r["host"] for r in recs], ["main", "copy", "copy", "copy"])
        self.assertEqual([r["inst"] for r in recs], [1, 2, 3, 4])
        self.assertEqual([r["enabled"] for r in recs], [True, True, False, True])
        rev = [r for r in pl.plan_style_instances(self.fx, "last_on_top") if r["kind"] == "dropShadow"]
        self.assertEqual([r["inst"] for r in rev], [4, 3, 2, 1])

    def test_disabled_instances_are_built_switched_off(self):
        recs = pl.plan_style_instances(self.fx)
        self.assertEqual(len(recs), 6)
        og = [r for r in recs if r["kind"] == "outerGlow"][0]
        self.assertFalse(og["enabled"])
        self.assertEqual(og["host"], "main")


def _levels(black=63, **overrides):
    edit = dict(channel="Cmps", input=[black, 255], gamma=1, output=[0, 255])
    edit.update(overrides)
    return dict(type="levels", enabled=True, code="Lvls", params={"adjs": [edit]})


class SmartTest(unittest.TestCase):
    def test_levels_order_and_switches(self):
        hue = dict(type="huesaturation", enabled=True, params={"adjs": [{"saturation": -100}]})
        sf = dict(filters=[hue, _levels(), dict(_levels(89), enabled=False)])
        rows = pl.smart_filter_rows(sf)["rows"]
        self.assertEqual([r["match"] for r in rows],
                         ["ADBE HUE SATURATION", "ADBE Easy Levels2", "ADBE Easy Levels2"])
        self.assertEqual([r["params"] for r in rows],
                         ["3=0;4=-100;5=0;6=0", "3=0.247058824;4=1", "3=0.349019608;4=1"])
        self.assertEqual([r["enabled"] for r in rows], [True, True, False])
        self.assertEqual(pl.smart_filter_rows(sf, "stored_last")["rows"], rows[::-1])
        sf["enabled"] = False
        self.assertEqual([r["enabled"] for r in pl.smart_filter_rows(sf)["rows"]], [False]*3)

    def test_levels_explicit_values(self):
        f = _levels(input=[51, 204], gamma=1.5, output=[102, 153])
        row, = pl.smart_filter_rows(dict(filters=[f]))["rows"]
        self.assertEqual(row["params"], "3=0.2;4=0.8;5=1.5;6=0.4;7=0.6")

    def test_levels_invalid(self):
        multiple = _levels()
        multiple["params"]["adjs"].append({"channel": "Rd"})
        for f in [multiple, dict(_levels(), params={}), _levels(channel="Rd"),
                  _levels(channel="????"), _levels(channel=None), _levels(input=[]),
                  _levels(input=[20, 12]), _levels(input=[False, 255]), _levels(gamma=0),
                  _levels(gamma=float("nan")), _levels(output=[0, 256]), _levels(output=["0"])]:
            with self.subTest(f=f):
                result = pl.smart_filter_rows(dict(filters=[f]))
                self.assertFalse(result["rows"])
                self.assertIn("Lvls", result["notes"][0])

    def test_axis_aligned_and_rotated(self):
        t = pl.smart_transform([10, 20, 110, 20, 110, 70, 10, 70], 200, 100)
        self.assertAlmostEqual(t["cx"], 60.0)
        self.assertAlmostEqual(t["cy"], 45.0)
        self.assertAlmostEqual(t["sx"], 50.0)
        self.assertAlmostEqual(t["sy"], 50.0)
        self.assertAlmostEqual(t["rot"], 0.0)
        r = pl.smart_transform([0, 0, 0, 100, -50, 100, -50, 0], 100, 50)
        self.assertAlmostEqual(r["rot"], 90.0)
        self.assertIsNone(pl.smart_transform([0, 0, 100, 0, 120, 50, 0, 50], 100, 50))

    def test_smart_filter_rows(self):
        sf = {"enabled": True, "filters": [
            {"type": "gaussian_blur", "enabled": False, "name": "blur", "code": "GsnB",
             "blend_mode": "normal", "opacity_pct": 100.0, "params": {"radius": 1.7}},
            {"type": "huesaturation", "enabled": True, "name": "hs", "code": "HStr",
             "blend_mode": "normal", "opacity_pct": 100.0,
             "params": {"colorize": False, "adjs": [{"hue": -136, "saturation": 0,
                                                     "lightness": 0, "has_range": False}]}}]}
        out = pl.smart_filter_rows(sf)
        self.assertEqual([r["match"] for r in out["rows"]],
                         ["ADBE Gaussian Blur 2", "ADBE HUE SATURATION"])
        self.assertFalse(out["rows"][0]["enabled"])
        self.assertEqual(out["rows"][1]["params"], "3=-136;4=0;5=0;6=0")
        self.assertEqual([r["name"] for r in pl.smart_filter_rows(sf, "stored_last")["rows"]],
                         ["hs", "blur"])
        self.assertEqual(pl.smart_filter_rows(None)["rows"], [])


class MakePlanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rb_plan_")
        os.makedirs(os.path.join(self.tmp, "layers"))
        os.makedirs(os.path.join(self.tmp, "masks"))
        a = np.zeros((40, 60, 4), np.uint8)
        a[10:30, 10:50] = (200, 100, 50, 255)
        Image.fromarray(a, "RGBA").save(os.path.join(self.tmp, "layers", "1.png"))
        Image.fromarray(a, "RGBA").save(os.path.join(self.tmp, "layers", "3.png"))
        m = np.zeros((40, 60), np.uint8)
        m[:, :30] = 255
        Image.fromarray(m, "L").save(os.path.join(self.tmp, "masks", "3.png"))
        base = {"kind": "pixel", "is_group": False, "visible": True, "effective_visible": True,
                "opacity": 255, "fill_opacity": 255, "blend_mode": "normal", "clipping": False,
                "mask": {"has_pixel_mask": False}, "effects_meta": {"master_switch": True}}
        l1 = dict(base, id=1, name="\u6587\u5b57", fill_opacity=0, pixels={"file": "layers/1.png"},
                  effects=[_ds(0), _ds(1), _ds(2, enabled=False), _ds(3)])
        l3 = dict(base, id=3, name="\u5f62\u72b6", pixels={"file": "layers/3.png"},
                  mask={"has_pixel_mask": True, "file": "masks/3.png"},
                  effects=[{"type": "stroke", "index_in_type": 0, "enabled": True,
                            "blend_mode": "normal", "stroke_size": 1.0, "position": "outside"}])
        g = dict(base, id=2, name="\u7ec4", kind="group", is_group=True,
                 blend_mode="pass_through", opacity=128, children=[l3], effects=[])
        self.scene = {"document": {"canvas": [60, 40]}, "source_psd": "t.psd", "layers": [g, l1]}
        self.sp = os.path.join(self.tmp, "scene.json")
        with open(self.sp, "w", encoding="utf-8") as fh:
            json.dump(self.scene, fh, ensure_ascii=False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _rows(self, **kw):
        st = pl.make_plan(self.sp, os.path.join(self.tmp, "out"), **kw)
        with open(st["plan_path"], "rb") as fh:
            raw = fh.read()
        raw.decode("ascii")  # plan must be pure ASCII
        return st, [ln.split("|") for ln in raw.decode("ascii").splitlines()]

    def test_shared_source_keeps_levels_on_instance(self):
        so = dict(file="layers/1.png", filename="source.png",
                  transform_box=[0, 0, 60, 0, 60, 40, 0, 40])
        hue = dict(type="huesaturation", enabled=True, params={"adjs": [{"saturation": -100}]})
        self.scene["layers"] = [
            dict(self.scene["layers"][1], kind="smartobject", id=i, effects=[], fill_opacity=255,
                 smartobject=dict(so, smart_filters=dict(filters=filters)))
            for i, filters in enumerate(([hue], [hue, _levels()]), 1)]
        with open(self.sp, "w", encoding="utf8") as fh:
            json.dump(self.scene, fh)
        stats, rows = self._rows()
        self.assertEqual(stats["counts"]["smart_comps"], 1)
        a, b = [r for r in rows if r[0] == "L" and r[12] == "precomp"]
        self.assertEqual(a[10], b[10])
        self.assertEqual([(r[1:3], urllib.parse.unquote(r[3])) for r in rows if r[0] == "A"],
                         [(b[1:3], "ADBE HUE SATURATION"), (a[1:3], "ADBE HUE SATURATION"),
                          (a[1:3], "ADBE Easy Levels2")])

    def test_style_rows_and_copy_names(self):
        st, rows = self._rows()
        s = [r for r in rows if r[0] == "S"]
        ds = [r for r in s if r[3] == "dropShadow"]
        self.assertEqual(len(ds), 4)
        self.assertEqual([r[6] for r in ds], ["main", "copy", "copy", "copy"])
        self.assertEqual([r[5] for r in ds], ["1", "1", "0", "1"])
        names = [urllib.parse.unquote(r[7]) for r in ds if r[6] == "copy"]
        self.assertEqual(names, ["\u6587\u5b57 \u00b7 \u6295\u5f71%d" % i for i in (2, 3, 4)])
        self.assertTrue(any(r[0] == "F" and urllib.parse.unquote(r[3]) == "fillOpacity=0" for r in rows))
        self.assertEqual(st["counts"]["styles_copy"], 3)
        self.assertEqual(st["counts"]["mattes"], 1)
        self.assertEqual(st["counts"]["mask_wrappers"], 1)

    def test_pass_through_isolate_default_and_collapse_option(self):
        _, rows = self._rows()
        grp = [r for r in rows if r[0] == "L" and urllib.parse.unquote(r[3]) == "\u7ec4"][0]
        self.assertEqual(grp[15], "0")
        _, rows = self._rows(passthrough="collapse")
        grp = [r for r in rows if r[0] == "L" and urllib.parse.unquote(r[3]) == "\u7ec4"][0]
        self.assertEqual(grp[15], "1")
        with self.assertRaises(ValueError):
            pl.make_plan(self.sp, os.path.join(self.tmp, "bad"), passthrough="x")

    def test_effects_impl_has_no_style_rows(self):
        _, rows = self._rows(style_impl="effects")
        self.assertFalse(any(r[0] == "S" for r in rows))
        self.assertTrue(any(r[0] == "X" for r in rows))


class PassThroughAutoTest(unittest.TestCase):
    """W4: per-group pass-through strategy (auto / distribute with pushed-down masks)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rb_pt_")
        os.makedirs(os.path.join(self.tmp, "layers"))
        os.makedirs(os.path.join(self.tmp, "masks"))
        a = np.zeros((40, 60, 4), np.uint8)
        a[5:35, 5:55] = (120, 80, 200, 255)
        for i in (1, 2, 3, 4):
            Image.fromarray(a, "RGBA").save(os.path.join(self.tmp, "layers", "%d.png" % i))
        m = np.zeros((40, 60), np.uint8)
        m[:, :30] = 255
        for i in (3, 10, 11):
            Image.fromarray(m, "L").save(os.path.join(self.tmp, "masks", "%d.png" % i))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def px(i, name, blend="normal", opacity=255, mask=None, **kw):
        n = {"id": i, "name": name, "kind": "pixel", "is_group": False, "visible": True,
             "effective_visible": True, "opacity": opacity, "fill_opacity": 255,
             "blend_mode": blend, "clipping": False, "pixels": {"file": "layers/%d.png" % i},
             "mask": {"has_pixel_mask": bool(mask), "file": mask} if mask else
             {"has_pixel_mask": False}, "effects_meta": {"master_switch": True}, "effects": []}
        n.update(kw)
        return n

    @staticmethod
    def grp(i, name, children, opacity=255, mask=None, blend="pass_through", **kw):
        n = PassThroughAutoTest.px(i, name, blend=blend, opacity=opacity, mask=mask, **kw)
        n.update({"kind": "group", "is_group": True, "children": children})
        n.pop("pixels")
        return n

    def plan(self, layers, **kw):
        scene = {"document": {"canvas": [60, 40]}, "source_psd": "t.psd", "layers": layers}
        sp = os.path.join(self.tmp, "scene.json")
        with open(sp, "w", encoding="utf-8") as fh:
            json.dump(scene, fh, ensure_ascii=False)
        st = pl.make_plan(sp, os.path.join(self.tmp, "out"), **kw)
        with open(st["plan_path"], encoding="ascii") as fh:
            rows = [ln.split("|") for ln in fh.read().splitlines()]
        return st, rows

    @staticmethod
    def L(rows, name):
        return [r for r in rows if r[0] == "L" and urllib.parse.unquote(r[3]) == name][0]

    def test_identity_adjustment(self):
        self.assertTrue(pl.adjustment_is_identity(
            {"type": "brightnesscontrast", "parsed": True, "brightness": 0, "contrast": 0}))
        self.assertFalse(pl.adjustment_is_identity(
            {"type": "brightnesscontrast", "parsed": True, "brightness": 5, "contrast": 0}))
        self.assertFalse(pl.adjustment_is_identity(
            {"type": "brightnesscontrast", "parsed": False}))
        hs = {"type": "huesaturation", "parsed": True, "colorize": False,
              "master": {"hue": 0, "saturation": 0, "lightness": 0},
              "ranges": [{"hsl": [0, 0, 0]}]}
        self.assertTrue(pl.adjustment_is_identity(hs))
        self.assertFalse(pl.adjustment_is_identity(dict(hs, ranges=[{"hsl": [0, 4, 0]}])))
        self.assertFalse(pl.adjustment_is_identity({"type": "curves", "parsed": True}))

    def test_blend_child_masked_group_is_distributed(self):
        g = self.grp(10, "G", [self.px(1, "base"), self.px(2, "dodge", "color_dodge", 102,
                                                              mask="masks/3.png")],
                     opacity=128, mask="masks/10.png")
        st, rows = self.plan([self.px(4, "bg"), g])
        gr = self.L(rows, "G")
        self.assertEqual(gr[15], "1")          # collapsed
        self.assertEqual(gr[11], "")           # group mask NOT on the collapsed layer
        self.assertEqual(gr[7], "255")         # opacity moved to the children
        self.assertEqual(float(self.L(rows, "dodge")[7]), round(102 * 128 / 255.0, 3))
        self.assertEqual(float(self.L(rows, "base")[7]), round(255 * 128 / 255.0, 3))
        self.assertTrue(self.L(rows, "dodge")[11])  # own mask kept
        g_rows = [r for r in rows if r[0] == "G"]
        self.assertEqual(len(g_rows), 1)
        self.assertEqual(g_rows[0][1], gr[10])  # lives in the group's own comp
        self.assertTrue(urllib.parse.unquote(g_rows[0][4]).endswith("matte_10.png"))
        d = st["passthrough_decisions"][0]
        self.assertEqual((d["id"], d["mode"]), (10, "distribute"))
        self.assertEqual(st["counts"]["pt_distribute"], 1)
        self.assertEqual(float(self.L(rows, "bg")[7]), 255)  # outside rows untouched

    def test_normal_only_group_with_opacity_or_mask_is_isolated(self):
        g = self.grp(10, "G", [self.px(1, "a"), self.px(2, "b", opacity=100)], opacity=128,
                     mask="masks/10.png")
        st, rows = self.plan([g])
        gr = self.L(rows, "G")
        self.assertEqual(gr[15], "0")
        self.assertTrue(gr[11])
        self.assertEqual(gr[7], "128")
        self.assertFalse(any(r[0] == "G" for r in rows))
        self.assertEqual(float(self.L(rows, "b")[7]), 100)

    def test_full_opacity_unmasked_group_collapses(self):
        st, rows = self.plan([self.grp(10, "G", [self.px(1, "a")])])
        self.assertEqual(self.L(rows, "G")[15], "1")
        self.assertEqual(st["passthrough_decisions"][0]["mode"], "distribute")

    def test_group_with_styles_or_identity_adjustment(self):
        fx = [{"type": "stroke", "index_in_type": 0, "enabled": True, "blend_mode": "normal"}]
        g = self.grp(10, "G", [self.px(1, "d", "screen")], opacity=200, effects=fx)
        st, rows = self.plan([g])
        self.assertEqual(st["passthrough_decisions"][0]["mode"], "isolate")
        adj = self.px(2, "bc", adjustment={"type": "brightnesscontrast", "parsed": True,
                                           "brightness": 0, "contrast": 0})
        st, _ = self.plan([self.grp(11, "H", [self.px(1, "a"), adj], opacity=100)])
        self.assertEqual(st["passthrough_decisions"][0]["mode"], "isolate")
        adj["adjustment"]["contrast"] = 10
        st, _ = self.plan([self.grp(11, "H", [self.px(1, "a"), adj], opacity=100)])
        self.assertEqual(st["passthrough_decisions"][0]["mode"], "distribute")
        self.assertIn("adjustment", st["passthrough_decisions"][0]["reason"])

    def test_nested_masked_groups_push_both_masks_down(self):
        inner = self.grp(11, "In", [self.px(1, "dodge", "color_dodge")], opacity=128,
                         mask="masks/11.png")
        outer = self.grp(10, "Out", [inner, self.px(2, "add", "linear_dodge")], opacity=204,
                         mask="masks/10.png")
        st, rows = self.plan([outer])
        g = [r for r in rows if r[0] == "G"]
        comp_out, comp_in = self.L(rows, "Out")[10], self.L(rows, "In")[10]
        self.assertEqual(sorted((r[1], r[2]) for r in g),
                         sorted([(comp_out, "0"), (comp_in, "0"), (comp_in, "1")]))
        pngs = {(r[1], r[2]): urllib.parse.unquote(r[4]) for r in g}
        self.assertEqual(pngs[(comp_in, "0")], pngs[(comp_out, "0")])  # same bitmap reused
        self.assertTrue(pngs[(comp_in, "1")].endswith("matte_11.png"))
        self.assertEqual(self.L(rows, "In")[7], "255")
        self.assertEqual(self.L(rows, "In")[11], "")
        self.assertAlmostEqual(float(self.L(rows, "dodge")[7]), 255 * 0.8 * 128 / 255.0, places=2)
        self.assertEqual(st["counts"]["group_mask_layers"], 3)

    def test_legacy_collapse_and_overrides(self):
        g = self.grp(10, "G", [self.px(1, "d", "color_dodge")], opacity=128, mask="masks/10.png")
        _, rows = self.plan([g], passthrough="collapse")
        gr = self.L(rows, "G")
        self.assertEqual((gr[15], gr[7]), ("1", "128"))
        self.assertTrue(gr[11])
        _, rows = self.plan([g], passthrough_overrides={10: "isolate"})
        self.assertEqual(self.L(rows, "G")[15], "0")
        with self.assertRaises(ValueError):
            self.plan([g], passthrough_overrides={10: "auto"})

    def test_jsx_handles_group_mask_rows(self):
        p = os.path.join(os.path.dirname(pl.__file__), "..", "jsx", "psd2ae_build.jsx")
        with open(p, "rb") as fh:
            src = fh.read()
        src.decode("ascii")
        src = src.decode("ascii")
        self.assertIn('r[0] !== "G"', src)
        self.assertIn("ADBE Set Matte3", src)
        self.assertIn("setTrackMatte(prim, TrackMatteType.ALPHA)", src)
        self.assertIn("SETMATTE_REFS", src)


class ClippedAdjustmentTest(unittest.TestCase):
    """Regression (verifier 2026-12-08): AE renders an adjustment layer whose
    Preserve Underlying Transparency (T) switch is on as a no-op, so a clipped PS
    adjustment must be emitted with pt=0 while clipped pixel layers keep pt=1."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rb_adj_")
        os.makedirs(os.path.join(self.tmp, "layers"))
        a = np.zeros((40, 60, 4), np.uint8)
        a[10:30, 10:50] = (200, 100, 50, 255)
        for i in (1, 3):
            Image.fromarray(a, "RGBA").save(os.path.join(self.tmp, "layers", "%d.png" % i))
        base = {"kind": "pixel", "is_group": False, "visible": True, "effective_visible": True,
                "opacity": 255, "fill_opacity": 255, "blend_mode": "normal", "clipping": False,
                "mask": {"has_pixel_mask": False}, "effects_meta": {"master_switch": True},
                "effects": []}
        l1 = dict(base, id=1, name="base", pixels={"file": "layers/1.png"})
        adj = dict(base, id=2, name="hs", kind="huesaturation", clipping=True, pixels=None,
                   adjustment={"type": "huesaturation", "parsed": True, "colorize": False,
                               "master": {"hue": -20, "saturation": 0, "lightness": 0},
                               "colorization": {"hue": 0, "saturation": 25, "lightness": 0},
                               "ranges": []})
        l3 = dict(base, id=3, name="clipped", clipping=True, pixels={"file": "layers/3.png"})
        scene = {"document": {"canvas": [60, 40]}, "source_psd": "t.psd", "layers": [l1, adj, l3]}
        self.sp = os.path.join(self.tmp, "scene.json")
        with open(self.sp, "w", encoding="utf-8") as fh:
            json.dump(scene, fh)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_clipped_adjustment_has_no_preserve_transparency(self):
        st = pl.make_plan(self.sp, os.path.join(self.tmp, "out"))
        with open(st["plan_path"], "r", encoding="ascii") as fh:
            rows = [ln.split("|") for ln in fh.read().splitlines()]
        lrows = {urllib.parse.unquote(r[3]): r for r in rows if r[0] == "L"}
        self.assertEqual(lrows["hs"][12], "adjustment")
        self.assertEqual(lrows["hs"][13], "0")
        self.assertEqual(lrows["clipped"][13], "1")
        self.assertTrue(any(r[0] == "A" and urllib.parse.unquote(r[3]) == "ADBE HUE SATURATION"
                            for r in rows))


if __name__ == "__main__":
    unittest.main()