from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer
from psd_tools.api.mask import Mask
from psd_tools.constants import Tag

from psd_ae_parity.rebuild import compare, compare_trace
from psd_ae_parity.rebuild.compare_preview import make_preview


class CompareTraceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.psd = self.root / "案例.psd"
        self.aep = self.root / "案例_V3.aep"
        self.frame = self.root / "saved-frame.tif"
        self.aep.write_bytes(b"fixture project")
        self.out = self.root / "preview"
        self.out.mkdir()

    def source(self):
        source = PSDImage.new("RGB", (2560, 320), color=0)
        group = Group.new(source)
        group.name = "图稿"
        self.layer(group, "同名", 701, 60, 75)
        self.layer(group, "同名", 702, 66, 165)
        self.layer(group, "重复编号", 705, 61, 80)
        self.layer(group, "也是重复编号", 705, 64, 79)
        hidden = Group.new(source)
        hidden.name = "隐藏组"
        hidden.visible = False
        self.layer(hidden, "隐藏候选", 703, 60, 75)
        transparent = Group.new(source)
        transparent.name = "无不透明度"
        transparent.opacity = 0
        self.layer(transparent, "透明候选", 704, 60, 75)
        return source

    @staticmethod
    def layer(parent, name, psd_id, x, y):
        layer = PixelLayer.frompil(Image.new("RGB", (20, 20), (30, 50, 70)), parent, top=y, left=x)
        layer.name = name
        layer.tagged_blocks.set_data(Tag.LAYER_ID, psd_id)
        return layer

    def write_report(self):
        report = {
            "source": str(self.psd), "project": str(self.aep), "status": "saved",
            "actions": ["V3 EDIT 701 shape 同名", "V3 DIRECT 702 shape 同名",
                        "V3 EDIT 705 shape 重复编号", "V3 FIT 701 .8 .9"],
            "retained": [{"id": 701, "reason": "保留原图层"}],
            "mask_audit": [{"psd_id": 701, "status": "matched", "kind": "pixel_mask", "ae_masks": 1},
                           {"psd_id": 703, "status": "mismatch", "kind": "group_mask", "message": "隐藏区蒙版待核对"}],
        }
        (self.root / "result.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        return report

    def write_assets(self):
        source = self.source()
        source.save(self.psd)
        frame = source.topil(apply_icc=False).convert("RGB")
        frame.putpixel((68, 87), (254, 255, 255))
        frame.save(self.frame)
        return self.write_report()

    def test_exact_difference_overlap_and_reliable_id_matching(self):
        report = self.write_assets()
        with patch.object(PixelLayer, "topil", side_effect=AssertionError("layer pixels decoded")), \
                patch.object(Mask, "topil", side_effect=AssertionError("mask pixels decoded")):
            preview = make_preview(self.psd, self.frame, self.out)
            path = compare_trace.ensure_trace(self.out, self.psd, preview, report)
        data = json.loads((self.out / "trace.json").read_text("utf-8"))
        region = data["regions"][0]
        self.assertEqual(region["statistics"]["peak_xy"], [68, 87])
        matches = {tuple(layer["path"]): layer for layer in region["candidates"]}
        layer = matches[("图稿", "同名")]
        self.assertEqual(layer["psd_id"], 701)
        self.assertEqual(layer["overlap"]["in_layer_bbox"], 1)
        self.assertNotIn(702, [m["psd_id"] for m in matches.values()])
        self.assertNotIn(703, [m["psd_id"] for m in matches.values()])
        self.assertNotIn(704, [m["psd_id"] for m in matches.values()])
        self.assertEqual(layer["conversion_facts"]["actions"], ["V3 EDIT 701 shape 同名"])
        self.assertEqual(layer["conversion_facts"]["retained"], report["retained"])
        self.assertEqual(layer["conversion_facts"]["mask_audit"], report["mask_audit"][:1])
        self.assertEqual(data["unlinked_actions"], ["V3 FIT 701 .8 .9"])
        duplicate = matches[("图稿", "重复编号")]
        self.assertFalse(duplicate["unique_psd_id"])
        self.assertEqual(duplicate["conversion_facts"]["actions"], [])
        self.assertIn("隐藏区蒙版待核对", path.read_text("utf-8"))

    def test_more_than_five_source_resolution_regions_and_bounded(self):
        peak = np.zeros((1080, 3000), np.uint8)
        for y in (120, 560, 990):
            for x in (120, 620, 1120, 1620, 2120, 2620):
                peak[y:y + 11, x:x + 13] = 180
        positions = compare_trace._locations(peak, [])
        self.assertGreater(len(positions), 5)
        self.assertLessEqual(len(positions), compare_trace.MAX_REGIONS)
        self.assertEqual(positions[0][0], "peak")

    def test_legacy_cache_backfills_and_report_refresh_does_not_reopen_psd(self):
        report = self.write_assets()
        cache = self.root / "comparison" / ("v1-" + compare._key(self.psd, self.aep))
        cache.mkdir(parents=True)
        preview = make_preview(self.psd, self.frame, cache)
        (cache / compare_trace.SEED).unlink()
        (cache / "preview.json").write_text(json.dumps(preview), encoding="utf-8")
        with patch.object(compare, "_render", side_effect=AssertionError("AE should stay closed")):
            result = compare.compare(self.psd, self.aep)
            self.assertTrue(result["cached"])
            self.assertEqual(result["traceUrl"], (cache / "trace.txt").as_uri())
            old = json.loads((cache / "trace.json").read_text("utf-8"))
            self.assertEqual(old["mode"], "cached_regions")
            self.assertIsNone(old["regions"][0]["statistics"]["peak"])
            self.assertEqual(old["regions"][0]["candidates"][0]["overlap"]["unit"], "bbox_area")
            report["mask_audit"][1]["message"] = "补充复核"
            (self.root / "result.json").write_text(json.dumps(report), encoding="utf-8")
            with patch.object(PSDImage, "open", side_effect=AssertionError("cache must use trace seed")):
                self.assertTrue(compare.compare(self.psd, self.aep)["cached"])
            self.assertIn("补充复核", (cache / "trace.txt").read_text("utf-8"))

    def test_trace_generation_failure_preserves_main_comparison(self):
        self.write_assets()
        with patch.object(compare, "_render", return_value=self.frame), \
                patch.object(compare_trace, "save_peak_seed", side_effect=OSError("unavailable")), \
                patch.object(compare_trace, "ensure_trace", side_effect=OSError("unavailable")):
            result = compare.compare(self.psd, self.aep)
        self.assertEqual(result["changed"], 1)
        self.assertNotIn("traceUrl", result)


if __name__ == "__main__":
    unittest.main()
