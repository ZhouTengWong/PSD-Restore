"""Exact channel arithmetic and region reporting without an Adobe session."""
import unittest
from types import SimpleNamespace

import numpy as np
from PIL import Image

from psd_ae_parity.rebuild.pixel_audit import _describe, _opaque, _regions, difference


class PixelAuditTests(unittest.TestCase):
    def test_strict_threshold_unsigned_subtraction_and_edge_cluster(self):
        a = np.zeros((27, 29, 3), dtype=np.uint8)
        b = a.copy()
        b[0, 2, 0] = 10
        b[0, 3, 2] = 11
        b[-5:, -7:, 1] = 255
        peak, stats = difference(a, b)
        self.assertEqual(stats["exact"], 27*29-37)
        self.assertEqual(sum(stats["histogram"][11:]), 36)
        self.assertEqual(stats["peak"], 255)
        self.assertEqual(_regions(peak)[0], ("strong", (12, 12, 29, 27)))
        self.assertTrue(np.array_equal(peak, difference(b, a)[0]))

    def test_same_frame_has_no_candidates_and_low_contrast_area_is_ranked(self):
        delta = np.zeros((216, 500), dtype=np.uint8)
        self.assertEqual(_regions(delta), [])
        delta[:168, :288] = 9
        self.assertEqual(_regions(delta)[0], ("broad", (0, 0, 288, 168)))

    def test_spatial_overlap_is_a_hint_not_a_unique_layer_match(self):
        d = np.full((20, 20), 80, dtype=np.uint8)
        root = SimpleNamespace(parent=None)
        def layer(n, side):
            return SimpleNamespace(name=n, layer_id=side, kind="type", parent=root,
                                   width=side, height=side, bbox=(0, 0, side, side))
        rec = _describe(d, (0, 0, 20, 20), "strong", [layer("背景", 100), layer("文字", 20)])
        self.assertEqual([l["name"] for l in rec["candidates"]], ["文字", "背景"])

    def test_no_resampling_or_silent_alpha_drop(self):
        with self.assertRaises(ValueError):
            difference(np.zeros((5, 6, 3)), np.zeros((6, 5, 3)))
        with self.assertRaises(ValueError):
            _opaque(Image.new("RGBA", (2, 2), (255, 0, 0, 254)))
