# -*- coding: utf-8 -*-
"""W1 tests for psd_ae_parity.rebuild.extract (offline, no AE).

The sample-PSD cases run against the read-only acceptance sample and are
skipped when it is not present. The colour-bleed cases are synthetic.
"""
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from psd_tools.psd import descriptor as d

import numpy as np
from PIL import Image

from psd_ae_parity.rebuild import extract as ex

SAMPLE_PSD = os.environ.get("PSP_REBUILD_SAMPLE_PSD", "output/test_inputs/extract.psd")


class LevelsDescriptorTest(unittest.TestCase):
    def extract(self, *edits):
        blocks = Mock()
        blocks.get_data.return_value = {"filterFX": {"filterFXList": [
            {"filterID": d.Integer(int.from_bytes(b"Lvls", "big")),
             "Fltr": d.Descriptor({b"Adjs": d.List([a])})} for a in edits]}}
        return ex.extract_smart_filters(SimpleNamespace(tagged_blocks=blocks))["filters"]

    def test_composite_defaults(self):
        for black in (63, 89):
            adj = d.Descriptor({b"Chnl": d.Reference([d.EnumeratedReference(enum=b"Cmps")]),
                                b"Inpt": d.List([d.Integer(black), d.Integer(255)])})
            f, = self.extract(adj)
            self.assertEqual(f["type"], "levels")
            self.assertEqual(f["params"]["adjs"], [
                dict(channel="Cmps", input=[black, 255], gamma=1, output=[0, 255])])

    def test_explicit_values_and_malformed_sibling(self):
        bad, good = self.extract(d.Descriptor({b"Inpt": d.Integer(1)}), d.Descriptor({
            b"Chnl": d.Reference([d.EnumeratedReference(enum=b"Rd  ")]),
            b"Inpt": d.List([d.Integer(5), d.Integer(200)]), b"Gmm ": d.Double(1.5),
            b"Otpt": d.List([d.Integer(12), d.Integer(220)])}))
        self.assertEqual(bad["params"]["adjs"][0]["input"], [])
        self.assertEqual(good["params"]["adjs"], [
            dict(channel="Rd", input=[5, 200], gamma=1.5, output=[12, 220])])


class BleedSyntheticTest(unittest.TestCase):
    def test_bleed_keeps_alpha_and_fills_rgb(self):
        arr = np.zeros((40, 50, 4), np.uint8)
        arr[10:20, 10:20] = (200, 100, 50, 255)
        arr[20, 10:20] = (10, 20, 30, 128)  # semi-transparent edge row
        before = arr.copy()
        info = ex.bleed_rgb(arr, iterations=8)
        self.assertTrue(np.array_equal(before[..., 3], arr[..., 3]))
        nz = before[..., 3] > 0
        self.assertTrue(np.array_equal(before[nz], arr[nz]))
        z = before[..., 3] == 0
        self.assertGreater(int(arr[z][:, :3].max()), 0)
        # every transparent pixel got a colour (bleed + mean fill)
        self.assertTrue((arr[z][:, :3].sum(axis=1) > 0).all())
        self.assertEqual(info["bled_pixels"] + info["mean_filled_pixels"], int(z.sum()))
        # 6 px right of the opaque block (away from the semi-transparent
        # edge row), colour comes from bleed of the block, not the mean
        self.assertEqual(tuple(int(c) for c in arr[11, 25, :3]), (200, 100, 50))
        # beyond the 8 px bleed radius -> alpha-weighted mean colour
        self.assertEqual([int(c) for c in arr[0, 49, :3]], info["mean_rgb"])

    def test_bleed_empty_layer(self):
        arr = np.zeros((8, 8, 4), np.uint8)
        info = ex.bleed_rgb(arr)
        self.assertTrue(info["empty"])
        self.assertEqual(int(arr.max()), 0)


@unittest.skipUnless(os.path.isfile(SAMPLE_PSD), "sample PSD not available")
class SampleExtractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="psp_rebuild_extract_")
        before = os.stat(SAMPLE_PSD).st_mtime_ns
        cls.scene = ex.extract(SAMPLE_PSD, cls.tmp)
        cls.src_untouched = os.stat(SAMPLE_PSD).st_mtime_ns == before
        cls.nodes = list(ex.iter_nodes(cls.scene["layers"]))
        cls.by_name = {}
        for n in cls.nodes:
            cls.by_name.setdefault(n["name"], n)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_source_untouched_and_scene_written(self):
        self.assertTrue(self.src_untouched)
        with open(os.path.join(self.tmp, "scene.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["summary"]["layer_count"], 45)

    def test_document(self):
        doc = self.scene["document"]
        self.assertEqual(doc["canvas"], [1357, 387])
        self.assertEqual(doc["global_light_angle"], 90.0)
        self.assertTrue(doc["icc"]["present"])
        self.assertEqual(doc["icc"]["size_bytes"], 3144)
        self.assertEqual(os.path.getsize(os.path.join(self.tmp, "icc.icc")), 3144)

    def test_layer_counts(self):
        s = self.scene["summary"]
        self.assertEqual(s["layer_count"], 45)
        self.assertEqual(s["kinds"], {"group": 11, "smartobject": 11, "shape": 11,
                                      "type": 2, "brightnesscontrast": 6,
                                      "huesaturation": 2, "pixel": 2})
        self.assertEqual(s["pixel_masks"], 18)
        self.assertEqual(s["clipped_layers"], 9)

    def test_effect_distribution(self):
        fx = self.scene["summary"]["effects_by_type"]
        self.assertEqual(self.scene["summary"]["effect_instances"], 38)
        self.assertEqual(fx["drop_shadow"], {"enabled": 10, "disabled": 1})
        self.assertEqual(fx["inner_shadow"], {"enabled": 2, "disabled": 0})
        self.assertEqual(fx["outer_glow"], {"enabled": 11, "disabled": 1})
        self.assertEqual(fx["stroke"], {"enabled": 11, "disabled": 0})
        self.assertEqual(fx["bevel_emboss"], {"enabled": 1, "disabled": 0})

    def test_doc_number_layer_effects(self):
        n = self.by_name["\u6587\u6863\u7f16\u53f702"]  # 文档编号02
        shadows = [e for e in n["effects"] if e["type"] == "drop_shadow"]
        self.assertEqual([e["angle"] for e in shadows], [90.0, -90.0, -90.0, -90.0])
        self.assertTrue(all(e["layer_conceals"] for e in shadows))
        self.assertTrue(all(e["enabled"] for e in shadows))
        glow = [e for e in n["effects"] if e["type"] == "outer_glow"]
        self.assertEqual(len(glow), 1)
        self.assertFalse(glow[0]["enabled"])
        inner = [e for e in n["effects"] if e["type"] == "inner_shadow"][0]
        self.assertTrue(inner["global_light_used"])
        self.assertEqual(inner["angle"], 90.0)
        self.assertEqual(inner["angle_local"], 120.0)
        stroke = [e for e in n["effects"] if e["type"] == "stroke"][0]
        self.assertEqual((stroke["position"], stroke["stroke_size"]), ("outside", 1.0))
        bevel = [e for e in n["effects"] if e["type"] == "bevel_emboss"][0]
        self.assertTrue(bevel["use_texture"])
        self.assertTrue(bevel["texture"]["name"])

    def test_blank_rect_10_and_title(self):
        n = self.by_name["\u7a7a\u767d\u77e9\u5f62\u526f\u672c 10"]  # 空白矩形副本 10
        shadows = [e for e in n["effects"] if e["type"] == "drop_shadow"]
        self.assertEqual([e["enabled"] for e in shadows], [True, True, False])
        self.assertIn(28.0, [e["spread_choke"] for e in shadows])
        t = self.by_name["\u6743\u9650\u7ea7\u522b\u589e\u52a0"]  # 权限级别增加
        self.assertEqual([e["angle"] for e in t["effects"] if e["type"] == "drop_shadow"],
                         [-90.0, -90.0, -90.0])
        modes = {e.get("blend_mode") for n2 in self.nodes for e in n2["effects"]
                 if e["type"] == "drop_shadow"}
        self.assertTrue({"multiply", "normal"} <= modes)

    def test_masks_canvas_sized(self):
        masks = [n for n in self.nodes if n["mask"].get("has_pixel_mask")]
        self.assertEqual(len(masks), 18)
        for n in masks:
            with Image.open(os.path.join(self.tmp, n["mask"]["file"])) as im:
                self.assertEqual(im.size, (1357, 387))
                self.assertEqual(im.mode, "L")

    def test_pixels_alpha_preserved_and_bled(self):
        from psd_tools import PSDImage
        psd = PSDImage.open(SAMPLE_PSD, parse_limits=ex.LIMITS)
        layers = {l.layer_id: l for l in psd.descendants()}
        checked = 0
        for n in self.nodes:
            p = n.get("pixels")
            if not p or not p.get("file"):
                continue
            arr = np.array(Image.open(os.path.join(self.tmp, p["file"])))
            self.assertEqual(arr.shape, (387, 1357, 4))
            layer = layers[n["id"]]
            ref = Image.new("RGBA", (1357, 387), (0, 0, 0, 0))
            ref.paste(layer.topil().convert("RGBA"), layer.offset)
            ref = np.array(ref)
            self.assertTrue(np.array_equal(ref[..., 3], arr[..., 3]), n["name"])
            if not p["empty"]:
                z = arr[..., 3] == 0
                if z.any():
                    self.assertGreater(int(arr[z][:, :3].max()), 0, n["name"])
            checked += 1
        self.assertEqual(checked, 26)

    def test_smart_objects_and_adjustments(self):
        sos = [n for n in self.nodes if n.get("smartobject")]
        self.assertEqual(len(sos), 11)
        for n in sos:
            so = n["smartobject"]
            self.assertTrue(os.path.isfile(os.path.join(self.tmp, so["file"])))
            self.assertIsNotNone(so["nested"])
        adj = [n["adjustment"] for n in self.nodes if n.get("adjustment")]
        self.assertEqual(len(adj), 8)
        self.assertTrue(all(a["parsed"] for a in adj))
        bc30 = self.by_name["\u4eae\u5ea6/\u5bf9\u6bd4\u5ea6 30"]["adjustment"]
        self.assertEqual((bc30["brightness"], bc30["contrast"]), (54, -8))


if __name__ == "__main__":
    unittest.main()
