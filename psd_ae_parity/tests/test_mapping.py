# -*- coding: utf-8 -*-
"""W2-3 / W2-5 映射清单单测：纯标准库、只读、不启 AE/PS、不写项目文件。

Coverage is checked against the real descriptor when the local evidence tree
exists, and against a frozen transcription of its vocabulary otherwise (same
pattern as test_evidence_baseline.py), so the suite stays green on a clean
handoff without silently weakening the assertions.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

TESTS_DIR = Path(__file__).resolve().parents[0]
REPO_ROOT = TESTS_DIR.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from psd_ae_parity import mapping

DESCRIPTOR_PATH = (REPO_ROOT / "output" / "ae_parity" / "13_toolchain_runs" /
                   "20261203_200237_752c80c3" / "probe" / "descriptor_full.json")
MAPPING_SOURCE = TESTS_DIR.parent / "mapping.py"

# Frozen transcription of the real descriptor vocabulary (51 layers).
FROZEN_EFFECTS = {"ColorOverlay"}
FROZEN_KINDS = {"pixel", "group", "smartobject", "solidcolorfill",
                "huesaturation"}
FROZEN_BLINDS = {"BlendMode.NORMAL", "BlendMode.PASS_THROUGH",
                 "BlendMode.COLOR_DODGE", "BlendMode.LINEAR_DODGE",
                 "BlendMode.LIGHTER_COLOR"}
FROZEN_KIND_COUNTS = {"pixel": 29, "group": 16, "smartobject": 4,
                      "solidcolorfill": 1, "huesaturation": 1}
FROZEN_BLEND_COUNTS = {"BlendMode.NORMAL": 17,
                       "BlendMode.PASS_THROUGH": 16,
                       "BlendMode.COLOR_DODGE": 11,
                       "BlendMode.LINEAR_DODGE": 4,
                       "BlendMode.LIGHTER_COLOR": 3}

STAGE_EFFECTS = ("PatternOverlay", "GradientMap", "InnerShadow", "Satin",
                 "DropShadow", "Stroke")


def real_descriptor():
    if not DESCRIPTOR_PATH.is_file():
        return None
    with DESCRIPTOR_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def vocabulary():
    """(effects, kinds, blends) sets from the real file, else frozen sets."""
    d = real_descriptor()
    if d is None:
        return FROZEN_EFFECTS, FROZEN_KINDS, FROZEN_BLINDS
    layers = d["layers"]
    effects = {c for L in layers for c in (L.get("effect_classes") or
                                           L.get("effects") or [])}
    kinds = {L["kind"] for L in layers}
    blends = {L["blend_mode"] for L in layers}
    return effects, kinds, blends


def fake_descriptor(layers):
    return {"layers": layers}


def layer(kind="pixel", blend="BlendMode.NORMAL", effects=()):
    return {"kind": kind, "blend_mode": blend, "effect_classes": list(effects)}


class TableCoverageTests(unittest.TestCase):
    def test_tables_cover_every_real_effect_kind_blend(self):
        effects, kinds, blends = vocabulary()
        self.assertEqual(FROZEN_EFFECTS, effects,
                         "frozen effect vocabulary drifted from real file")
        self.assertEqual(FROZEN_KINDS, kinds,
                         "frozen kind vocabulary drifted from real file")
        self.assertEqual(FROZEN_BLINDS, blends,
                         "frozen blend vocabulary drifted from real file")
        self.assertEqual(set(), effects - set(mapping.EFFECT_MAP))
        self.assertEqual(set(), kinds - set(mapping.KIND_MAP))
        self.assertEqual(set(), blends - set(mapping.BLEND_MAP))

    def test_table_shapes_are_consistent(self):
        for name, entry in mapping.EFFECT_MAP.items():
            with self.subTest(effect=name):
                self.assertEqual({"ae_effect", "status", "note"},
                                 set(entry))
                self.assertIn(entry["status"], ("MAPPED", "UNMAPPABLE"))
                self.assertTrue(entry["note"].strip())
                if entry["status"] == "MAPPED":
                    self.assertTrue(entry["ae_effect"])
                else:
                    self.assertIsNone(entry["ae_effect"])
        for name, entry in mapping.KIND_MAP.items():
            with self.subTest(kind=name):
                self.assertEqual({"ae_object", "status", "note"}, set(entry))
                self.assertIn(entry["ae_object"], mapping.AE_OBJECTS)
                self.assertIn(entry["status"],
                              ("MAPPED", "UNSUPPORTED", "DEGRADED"))
                self.assertTrue(entry["note"].strip())
        for name, entry in mapping.BLEND_MAP.items():
            with self.subTest(blend=name):
                self.assertEqual({"ae_enum", "status", "note"}, set(entry))
                self.assertIn(entry["status"],
                              ("MAPPED", "UNMAPPABLE", "DEGRADED"))
                self.assertTrue(entry["ae_enum"])
                self.assertTrue(entry["note"].strip())

    def test_no_case_specific_constants_in_mapping_source(self):
        src = MAPPING_SOURCE.read_text(encoding="utf-8")
        for token in ("6549", "血雾", "红色背景中的光晕", "3840", "2160",
                      "2283", "1866", "受击UI"):
            with self.subTest(token=token):
                self.assertNotIn(token, src,
                                 "层名 / 坐标被写死在映射表里: " + token)


class EffectMapTests(unittest.TestCase):
    def test_color_overlay_is_mapped_one_to_one(self):
        entry = mapping.EFFECT_MAP["ColorOverlay"]
        self.assertEqual("MAPPED", entry["status"])
        self.assertEqual("ADBE Fill", entry["ae_effect"])
        self.assertIn("真机", entry["note"])
        d = real_descriptor()
        if d is None:
            d = fake_descriptor([layer(effects=["ColorOverlay"])])
        s = mapping.summarize(d)
        self.assertEqual(1, s["effect_counts"]["ColorOverlay"])
        self.assertEqual(1, sum(s["effect_counts"].values()))
        self.assertEqual(1, s["totals"]["mapped_effects"])
        self.assertEqual(["ColorOverlay"], s["mapped_effects"])
        self.assertEqual([], s["unmappable_effects"])

    def test_stage_adapter_effects_are_all_unmappable(self):
        for name in STAGE_EFFECTS:
            with self.subTest(effect=name):
                entry = mapping.EFFECT_MAP[name]
                self.assertEqual("UNMAPPABLE", entry["status"])
                self.assertIn("REQUIRES_STAGE_ADAPTER", entry["note"])
        known_bad = [n for n, e in mapping.EFFECT_MAP.items()
                     if e["status"] == "UNMAPPABLE"]
        self.assertTrue(set(STAGE_EFFECTS).issubset(set(known_bad)))
        self.assertGreater(len(known_bad), len(STAGE_EFFECTS))
        self.assertNotIn("ColorOverlay", known_bad)


class KindMapTests(unittest.TestCase):
    def test_smartobject_is_nested_precomp(self):
        entry = mapping.KIND_MAP["smartobject"]
        self.assertEqual("nested_precomp", entry["ae_object"])
        self.assertEqual("MAPPED", entry["status"])
        for word in ("共享", "八点", "外层", "不合并"):
            with self.subTest(word=word):
                self.assertIn(word, entry["note"])

    def test_special_kinds_have_distinct_native_objects(self):
        self.assertEqual("footage", mapping.KIND_MAP["pixel"]["ae_object"])
        self.assertEqual("precomp", mapping.KIND_MAP["group"]["ae_object"])
        self.assertEqual("solid",
                         mapping.KIND_MAP["solidcolorfill"]["ae_object"])
        self.assertEqual("adjustment",
                         mapping.KIND_MAP["huesaturation"]["ae_object"])
        self.assertEqual(5, len({mapping.KIND_MAP[k]["ae_object"]
                                 for k in FROZEN_KINDS}))

    def test_text_kind_is_unsupported_and_zero_in_this_figure(self):
        self.assertEqual("UNSUPPORTED", mapping.KIND_MAP["type"]["status"])
        self.assertIn("0 个", mapping.KIND_MAP["type"]["note"])
        d = real_descriptor()
        if d is not None:
            self.assertEqual(0, mapping.summarize(d)["kind_counts"].get("type", 0))


class BlendMapTests(unittest.TestCase):
    def test_all_five_blends_and_pass_through_note(self):
        for key in FROZEN_BLINDS:
            with self.subTest(blend=key):
                self.assertIn(key, mapping.BLEND_MAP)
        note = mapping.BLEND_MAP["BlendMode.PASS_THROUGH"]["note"]
        self.assertIn("AE 无直接等价", note)
        self.assertIn("collapseTransformation", note)
        self.assertEqual("DEGRADED",
                         mapping.BLEND_MAP["BlendMode.PASS_THROUGH"]["status"])
        self.assertEqual("BlendingMode.ADD",
                         mapping.BLEND_MAP["BlendMode.LINEAR_DODGE"]["ae_enum"])
        self.assertEqual("BlendingMode.LIGHTER_COLOR",
                         mapping.BLEND_MAP["BlendMode.LIGHTER_COLOR"]["ae_enum"])


class SummarizeTests(unittest.TestCase):
    def test_real_descriptor_counts(self):
        d = real_descriptor()
        if d is None:
            # Rebuild a 51-layer input with the frozen kind/blend distribution.
            counts = list(FROZEN_KIND_COUNTS.items())
            blends = [b for b, n in FROZEN_BLEND_COUNTS.items()
                      for _ in range(n)]
            layers = []
            for i, blend in enumerate(blends):
                kind = next(k for k, n in counts
                            if sum(1 for L in layers if L["kind"] == k) < n)
                layers.append(layer(kind=kind, blend=blend))
            layers[0]["effect_classes"] = ["ColorOverlay"]
            d = fake_descriptor(layers)
        s = mapping.summarize(d)
        self.assertEqual(51, s["layer_count"])
        self.assertEqual({"ColorOverlay": 1}, s["effect_counts"])
        self.assertEqual(FROZEN_KIND_COUNTS, s["kind_counts"])
        self.assertEqual(FROZEN_BLEND_COUNTS, s["blend_counts"])
        self.assertEqual(1, s["totals"]["effect_occurrences"])
        self.assertEqual(51, s["totals"]["kind_occurrences"])
        self.assertEqual(51, s["totals"]["blend_occurrences"])

    def test_counts_come_from_layers_not_from_structure_field(self):
        d = fake_descriptor([
            layer(kind="pixel", blend="BlendMode.NORMAL",
                  effects=["ColorOverlay", "ColorOverlay"]),
            layer(kind="smartobject", blend="BlendMode.COLOR_DODGE",
                  effects=["ColorOverlay"]),
            layer(kind="group", blend="BlendMode.COLOR_DODGE"),
        ])
        s = mapping.summarize(d)
        self.assertEqual(3, s["layer_count"])
        self.assertEqual({"ColorOverlay": 2}, s["effect_counts"])
        self.assertEqual({"pixel": 1, "smartobject": 1, "group": 1},
                         s["kind_counts"])
        self.assertEqual({"BlendMode.NORMAL": 1,
                          "BlendMode.COLOR_DODGE": 2}, s["blend_counts"])
        self.assertEqual({"ColorOverlay": "MAPPED"}, s["statuses"]["effects"])
        self.assertEqual(["ColorOverlay"], s["mapped_effects"])

    def test_statuses_and_json_safety(self):
        d = fake_descriptor([layer(kind=k, blend=b)
                             for k in FROZEN_KINDS for b in FROZEN_BLINDS])
        s = mapping.summarize(d)
        self.assertEqual({"MAPPED"}, set(s["statuses"]["kinds"].values()))
        self.assertEqual("DEGRADED",
                         s["statuses"]["blends"]["BlendMode.PASS_THROUGH"])
        self.assertEqual("MAPPED",
                         s["statuses"]["blends"]["BlendMode.NORMAL"])
        self.assertEqual([], s["unsupported_kinds"])
        self.assertEqual([], s["unknown_kinds"])
        dumped = json.dumps(s, ensure_ascii=False)
        self.assertEqual(s, json.loads(dumped))

    def test_unknown_kind_really_fails_into_unsupported(self):
        known = fake_descriptor([layer(kind="pixel")])
        self.assertEqual([], mapping.summarize(known)["unsupported_kinds"])
        d = fake_descriptor([layer(kind="imaginary_kind"), layer(kind="pixel")])
        s = mapping.summarize(d)
        self.assertIn("imaginary_kind", s["unsupported_kinds"])
        self.assertIn("imaginary_kind", s["unknown_kinds"])
        self.assertEqual("UNSUPPORTED", s["statuses"]["kinds"]["imaginary_kind"])
        self.assertEqual(["pixel"], s["mapped_kinds"])
        self.assertEqual(1, s["totals"]["unsupported_kinds"])

    def test_unknown_effect_and_blend_are_not_counted_as_mapped(self):
        d = fake_descriptor([layer(effects=["FutureStyle"],
                                   blend="BlendMode.FUTURE")])
        s = mapping.summarize(d)
        self.assertIn("FutureStyle", s["unmappable_effects"])
        self.assertIn("FutureStyle", s["unknown_effects"])
        self.assertIn("BlendMode.FUTURE", s["unmappable_blends"])
        self.assertIn("BlendMode.FUTURE", s["unknown_blends"])
        self.assertEqual(0, s["totals"]["mapped_effects"])
        self.assertEqual([], s["mapped_blends"])

    def test_non_dict_descriptor_is_rejected(self):
        with self.assertRaises(TypeError):
            mapping.summarize([layer()])


class ReportTests(unittest.TestCase):
    def test_report_is_plain_chinese_and_reports_the_real_figure(self):
        d = real_descriptor()
        if d is None:
            layers = [layer(kind=k, blend=b)
                      for k, b in zip(FROZEN_KINDS, FROZEN_BLINDS)]
            layers[0]["effect_classes"] = ["ColorOverlay"]
            d = fake_descriptor(layers)
        text = mapping.mapping_report(d)
        self.assertGreater(len(text), 200)
        for word in ("颜色叠加", "智能对象", "嵌套合成", "已知无法还原",
                     "可以直接对应"):
            with self.subTest(word=word):
                self.assertIn(word, text)
        self.assertIn("1 处样式里，有 1 处可以按原样还原", text)
        forbidden = ("descriptor", "mae", "ssim", "effect", "precomp",
                     "matchname", "jsx", "json", "mask", "blend", "kind",
                     "status", "adbe", "blendingmode",
                     "collapsetransformation", "unmappable", "mapped",
                     "unsupported")
        lowered = text.lower()
        for word in forbidden:
            with self.subTest(term=word):
                self.assertNotIn(word, lowered,
                                 "人话报告混入了术语: " + word)

    def test_report_mentions_unsupported_and_degraded_items(self):
        d = fake_descriptor([layer(kind="type", blend="BlendMode.PASS_THROUGH",
                                   effects=["FutureStyle"])])
        text = mapping.mapping_report(d)
        self.assertIn("暂时不支持", text)
        self.assertIn("还要在本机软件里确认", text)
        self.assertIn("未登记的这一类", text)
        self.assertNotIn("REQUIRES_STAGE_ADAPTER", text)


if __name__ == "__main__":
    unittest.main()
