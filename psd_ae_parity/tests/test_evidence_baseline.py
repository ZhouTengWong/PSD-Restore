# -*- coding: utf-8 -*-
"""W0-2: frozen AE-native import baseline, regression-checked in isolation.

Read-only: no AE, no PSD, no writes, no network, no historical evidence tree.
All paths are relative to ``Path(__file__).parent / "evidence"``.
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from PIL import Image

EVIDENCE = Path(__file__).parent / "evidence"

TIFF_NAME = "20261203_200237_752c80c3_baseline_00000.tif"
PNG_NAME = "truth_composite.png"
JSON_NAME = "parity_baseline.json"

# Golden values transcribed from psd_ae_parity/tests/evidence/parity_baseline.json,
# the frozen copy of 13_toolchain_runs/20261203_200237_752c80c3/report/parity_baseline.json.
GOLDEN_MAE = 0.5452                       # global.mae
GOLDEN_SSIM_LUM_GLOBAL = 0.99972          # global.ssim_lum_global
GOLDEN_GT48_PCT_MAX_CHANNEL = 0.0         # global.gt48_pct_max_channel
CANVAS = (3840, 2160)                     # canvas in that same JSON


@unittest.skipUnless(EVIDENCE.is_dir(), "local reference images were not distributed")
class EvidenceBaselineTests(unittest.TestCase):
    def test_evidence_files_exist_and_are_nonempty(self):
        for name in (TIFF_NAME, PNG_NAME, JSON_NAME):
            with self.subTest(file=name):
                path = EVIDENCE / name
                self.assertTrue(path.is_file(), f"missing evidence file: {path}")
                self.assertGreater(path.stat().st_size, 0, f"empty evidence file: {path}")

    def test_golden_parity_numbers(self):
        with (EVIDENCE / JSON_NAME).open("r", encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertEqual(tuple(report["canvas"]), CANVAS)
        g = report["global"]
        self.assertAlmostEqual(g["mae"], GOLDEN_MAE, places=4)
        self.assertAlmostEqual(g["ssim_lum_global"], GOLDEN_SSIM_LUM_GLOBAL, places=5)
        self.assertAlmostEqual(g["gt48_pct_max_channel"],
                               GOLDEN_GT48_PCT_MAX_CHANNEL, places=4)

    def test_tiff_decodes_with_expected_size_and_real_content(self):
        with Image.open(EVIDENCE / TIFF_NAME) as im:
            self.assertEqual(im.format, "TIFF")
            self.assertEqual(im.mode, "RGB")
            self.assertEqual(im.size, CANVAS)
            extrema = im.getextrema()
        # min != max per channel: rejects an all-black / all-white constant frame.
        for channel, (lo, hi) in enumerate(extrema):
            with self.subTest(channel=channel):
                self.assertNotEqual(lo, hi, "constant TIFF channel (blank frame)")

    def test_png_decodes_with_expected_size_and_real_content(self):
        with Image.open(EVIDENCE / PNG_NAME) as im:
            self.assertEqual(im.format, "PNG")
            self.assertEqual(im.mode, "RGBA")
            self.assertEqual(im.size, CANVAS)
            extrema = im.getextrema()
        # min != max per channel: rejects an all-black / all-white constant frame.
        for channel, (lo, hi) in enumerate(extrema):
            with self.subTest(channel=channel):
                self.assertNotEqual(lo, hi, "constant PNG channel (blank frame)")


if __name__ == "__main__":
    unittest.main()
