# -*- coding: utf-8 -*-
"""W3-1 / L2 结构比对器单测：临时 TSV + 内存描述子，无 AE / 无 PS / 无网络。"""
from __future__ import annotations

import os
import tempfile
import unittest

from psd_ae_parity import structure_check as sc


def crow(cid, n_layers=1):
    return ["C", str(cid), "合成%d" % cid, "10", "10", str(n_layers)]


def lrow(comp, idx, name, enabled="1", blend="5212", src="0",
         mask_count=0, src_name="素材.png"):
    """18-column L row with the same layout as jsx/dump_structure.jsx."""
    return ["L", str(comp), str(idx), name, "AVLayer", enabled, blend, "100",
            src_name, "10", "10", str(src), "0,0", "0,0", "100,100",
            "10", "10", str(mask_count)]


def write_tsv(path, comps, layers):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join("\t".join(r) for r in list(comps) + list(layers)))
        handle.write("\n")


def descriptor(total_layers=3, groups=2, max_depth=2,
               layer_masks=0, group_masks=0, effective_visible=2,
               blends=("BlendMode.NORMAL", "BlendMode.PASS_THROUGH")):
    layers = []
    for i in range(total_layers):
        layers.append({
            "id": i,
            "depth": min(i, max_depth),
            "blend_mode": blends[i % len(blends)],
            "effective_visible": i < effective_visible,
            "has_pixel_mask": i < layer_masks,
            "is_group": i < groups,
        })
    return {"layers": layers, "structure": {
        "total_layers": total_layers, "groups": groups,
        "layer_pixel_masks": layer_masks, "group_pixel_masks": group_masks,
        "effective_visible_layers": effective_visible,
    }}


def aligned_case():
    """3 comps chained 1->2->3, 3 main layers, 2 precomp links, depth 3 nodes."""
    comps = [crow(1), crow(2), crow(3)]
    layers = [lrow(1, 1, "主层甲", src="2"),
              lrow(2, 1, "主层乙", src="3"),
              lrow(3, 1, "主层丙", enabled="0")]
    return comps, layers


def item(result, key):
    return next(it for it in result["items"] if it["key"] == key)


class StructureCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tsv = os.path.join(self.tmp.name, "structure.tsv")

    def tearDown(self):
        self.tmp.cleanup()

    def compare(self, desc, comps, layers, manifest=None):
        write_tsv(self.tsv, comps, layers)
        return sc.compare(desc, self.tsv, manifest)

    def test_fully_aligned_passes_and_report_says_aligned(self):
        comps, layers = aligned_case()
        r = self.compare(descriptor(), comps, layers)
        self.assertTrue(r["pass"])
        self.assertIn("对齐", r["report"])
        self.assertIn("结构 PASS", r["report"])
        self.assertTrue(all(it["ok"] for it in r["items"]),
                        [it["key"] for it in r["items"] if not it["ok"]])
        self.assertEqual(len(r["items"]), 7)
        self.assertEqual(item(r, "comps")["expected"], 3)
        self.assertEqual(item(r, "precomp_links")["actual"], 2)

    def test_undeclared_layer_difference_really_fails(self):
        comps, layers = aligned_case()
        layers = layers + [lrow(3, 2, "多出来的一层", enabled="1")]
        r = self.compare(descriptor(), comps, layers)
        self.assertFalse(r["pass"])
        self.assertIn("结构 FAIL", r["report"])
        layers_item = item(r, "layers")
        self.assertEqual((layers_item["expected"], layers_item["actual"]), (3, 4))
        self.assertFalse(layers_item["ok"])
        self.assertFalse(layers_item["declared"])
        self.assertTrue(any(not (it["ok"] or it["declared"]) for it in r["items"]))

    def test_declared_extra_layers_do_not_fail_and_are_reported(self):
        comps, layers = aligned_case()
        layers = list(layers) + [lrow(3, 2, "主层丙 MATTE", enabled="0",
                                      src_name="matte_002.png"),
                                 lrow(3, 3, "主层乙 MATTE", enabled="0",
                                      src_name="matte_001.png")]
        desc = descriptor(layer_masks=2)
        manifest = {"declared_extra_layers": 2, "declared_mattes": 2,
                    "reference_layer": 0, "placeholders": 0}
        r = self.compare(desc, comps, layers, manifest)
        self.assertTrue(r["pass"], r["report"])
        self.assertIn("2 个遮罩层", r["report"])
        self.assertIn("已声明", r["report"])
        self.assertEqual(item(r, "layers")["ok"], True)
        self.assertEqual((item(r, "layers")["expected"],
                          item(r, "layers")["actual"]), (5, 5))
        self.assertEqual(item(r, "masks")["ok"], True)
        self.assertEqual(item(r, "enabled")["actual"], 2)
        self.assertEqual(r["declared"]["extra_layers"], 2)

    def test_nesting_depth_convention_is_converted(self):
        comps, layers = aligned_case()
        r = self.compare(descriptor(max_depth=2), comps, layers)
        depth = item(r, "nesting_depth")
        self.assertEqual((depth["expected"], depth["actual"]), (3, 3))
        self.assertTrue(depth["ok"])
        # One more comp in the chain -> 4 census nodes, still 3 expected.
        longer_comps = comps + [crow(4)]
        longer_layers = [lrow(1, 1, "主层甲", src="2"),
                         lrow(2, 1, "主层乙", src="3"),
                         lrow(3, 1, "主层丙", enabled="0", src="4"),
                         lrow(4, 1, "主层丁", enabled="1")]
        r2 = self.compare(descriptor(max_depth=2), longer_comps, longer_layers)
        self.assertEqual((item(r2, "nesting_depth")["expected"],
                          item(r2, "nesting_depth")["actual"]), (3, 4))
        self.assertFalse(item(r2, "nesting_depth")["ok"])
        self.assertFalse(r2["pass"])

    def test_report_has_no_panel_jargon(self):
        comps, layers = aligned_case()
        layers = list(layers) + [lrow(3, 2, "主层丙 MATTE", enabled="0",
                                      src_name="matte_002.png")]
        manifest = {"declared_extra_layers": 1, "declared_mattes": 1,
                    "reference_layer": 0, "placeholders": 0,
                    "downgrades": ["跳过 2 个蒙版"]}
        r = self.compare(descriptor(layer_masks=3), comps, layers, manifest)
        report = r["report"]
        self.assertTrue(report)
        for banned in ("descriptor", "MAE", "SSIM", "TSV", "census",
                       "precomp", "maskCount"):
            self.assertNotIn(banned.lower(), report.lower(), banned)
        self.assertIn("结构 PASS", report)
        self.assertIn("已声明", report)

    def test_declared_unmappable_blend_passes_but_undeclared_fails(self):
        comps, layers = aligned_case()
        desc = descriptor(blends=("BlendMode.NORMAL", "BlendMode.COLOR_DODGE"))
        bad = self.compare(desc, comps, layers)
        self.assertFalse(bad["pass"])
        self.assertFalse(item(bad, "blend_modes")["ok"])
        good = self.compare(desc, comps, layers,
                            {"unmapped_blends": ["BlendMode.COLOR_DODGE"]})
        self.assertTrue(good["pass"], good["report"])
        self.assertTrue(item(good, "blend_modes")["ok"])
        self.assertTrue(item(good, "blend_modes")["declared"])

    def test_mask_shortfall_needs_declaration(self):
        comps, layers = aligned_case()
        layers = list(layers) + [lrow(3, 2, "主层丙 MATTE", enabled="0",
                                      src_name="matte_002.png")]
        desc = descriptor(layer_masks=3, group_masks=1)
        base = {"declared_extra_layers": 1, "declared_mattes": 1,
                "reference_layer": 0, "placeholders": 0}
        undeclared = self.compare(desc, comps, layers, base)
        mask_item = item(undeclared, "masks")
        self.assertEqual((mask_item["expected"], mask_item["actual"]), (4, 1))
        self.assertFalse(mask_item["ok"])
        self.assertFalse(mask_item["declared"])
        self.assertFalse(undeclared["pass"])
        declared = self.compare(desc, comps, layers,
                                dict(base, downgrades=["跳过 2 个蒙版，"
                                                       "1 个分组蒙版不单独导出"]))
        self.assertTrue(declared["pass"], declared["report"])
        self.assertTrue(item(declared, "masks")["declared"])
        self.assertIn("2 个跳过已声明", declared["report"])


if __name__ == "__main__":
    unittest.main()
