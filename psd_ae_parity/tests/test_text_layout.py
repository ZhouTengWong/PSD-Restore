"""Small synthetic alpha targets, independent of Windows font installation."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from psd_ae_parity.rebuild import text_layout as layout


class TextLayoutTests(unittest.TestCase):
    def test_baseline_and_missing_ink(self):
        glyphs = [(0, 0, 0, -1, 1, 0, Image.new("L", (24, 24), 255))]
        ref = np.ones((10, 10), "f")
        self.assertEqual(layout._ink_error(glyphs, ref, 10, 10, 0, 10), 0)
        self.assertAlmostEqual(layout._ink_error(glyphs, ref, 10, 10, -4, 10), .8)
        self.assertAlmostEqual(layout._ink_error(glyphs, ref, 10, 10, 30, 10), 2)

    def test_registration_preserves_spaces_and_character_count(self):
        block = Image.new("L", (60, 100), 255)
        glyphs = [(idx, pen, 0, -1, .6, 0, block)
                  for idx, pen in [(0, 0), (1, 1.2), (4, 3), (5, 4.2)]]
        ref = np.zeros((10, 48), "f")
        for x in (0, 10, 32, 42):
            ref[:, x:x+6] = 1
        measured = layout._register(glyphs, ref, 6)
        tracking = measured[-1]
        self.assertEqual(len(tracking), 6)
        self.assertEqual(tracking[-1], 0)
        self.assertLessEqual(max(tracking[1:4]) - min(tracking[1:4]), 1)
        self.assertLess(layout._aligned_error(glyphs, ref, measured),
                        layout._ink_error(glyphs, ref, 10, 10, 0, 10))

    def test_avoid_ambiguous_or_marginal_substitutions(self):
        self.assertFalse(layout._close_match([], .5))
        self.assertFalse(layout._close_match([(.21,), (.22,)], .5))
        self.assertFalse(layout._close_match([(.25,)], .3))
        self.assertFalse(layout._close_match([(.4,)], .75))
        self.assertTrue(layout._close_match([(.2,), (.27,)], .4))

    def test_unavailable_fonts_preserve_text_plan(self):
        nodes = [SimpleNamespace(kind="type", layer_id=7)]
        rows = [["N", 7, "test", "type", "", "", "Test", "Example"]]
        report = {}
        with patch.object(layout, "_layout", side_effect=ImportError("fontTools")):
            layout.plan_layouts(nodes, rows, report)
        self.assertEqual(len(rows), 1)
        self.assertEqual(report["text_audit"], [])

    def test_actions_are_attributed_to_correct_psd_layer(self):
        report = {"text_audit": [{"psd_id": 7}, {"psd_id": 8}]}
        layout.read_layouts(report, ["V3 TYPEFACE 7 retained Original metrics",
                                     "V3 TYPEFACE 8 aligned Alternative", "V3 TYPEFACE broken"])
        self.assertEqual(report["text_audit"][0]["actual"], "Original")
        self.assertEqual(report["text_audit"][1]["status"], "aligned")
