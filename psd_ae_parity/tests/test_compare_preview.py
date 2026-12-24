"""Exercise preview pixels and metadata without starting After Effects."""

from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from PIL import Image
from psd_tools import PSDImage

from psd_ae_parity.rebuild.compare_preview import _difference, _frame, make_preview


class ComparePreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.psd = self.root / "source.psd"
        self.frame = self.root / "frame.tif"
        self.out = self.root / "preview"
        self.out.mkdir()

    def test_overview_preserves_small_hotspots_and_regions_stay_at_source_size(self):
        source = Image.new("RGB", (1920, 600), (60, 80, 100))
        PSDImage.frompil(source).save(self.psd)
        frame = source.copy()
        frame.putpixel((601, 300), (60, 80, 125))
        frame.putpixel((11, 300), (60, 104, 100))
        frame.save(self.frame)
        report = make_preview(self.psd, self.frame, self.out)
        self.assertEqual(report["threshold"], 24)
        self.assertEqual((report["width"], report["height"]), source.size)
        self.assertEqual((report["changed"], report["total"]), (1, 1920 * 600))
        self.assertEqual(len(report["regions"]), 1)
        region = report["regions"][0]
        self.assertEqual(region["changed"], 1)
        self.assertTrue(region["x"] <= 601 < region["x"] + region["w"])
        self.assertTrue(region["y"] <= 300 < region["y"] + region["h"])
        for filename in ("psd.png", "ae.png", "overview.png"):
            with Image.open(self.out / filename) as image:
                self.assertEqual(image.size, (960, 300))
        with Image.open(self.out / "overview.png") as overview:
            self.assertGreater(overview.getpixel((300, 150))[0], 100)
            self.assertLess(overview.getpixel((5, 150))[0], 60)
        for filename in ("0-psd.png", "0-ae.png", "0-diff.png"):
            with Image.open(self.out / filename) as crop:
                self.assertEqual(crop.size, (region["w"], region["h"]))
        with Image.open(self.out / "0-ae.png") as crop:
            self.assertEqual(crop.getpixel((601 - region["x"], 300 - region["y"])), (60, 80, 125))

    def test_black_and_white_compositing_ignore_hidden_rgb_and_reveal_opacity(self):
        reference = np.array([[[50, 90, 30, 0], [255, 0, 0, 128], [0, 0, 0, 128]]], np.uint8)
        straight = np.array([[[250, 190, 3, 0], [255, 0, 0, 128], [0, 0, 0, 255]]], np.uint8)
        associated = np.array([[[0, 0, 0, 0], [128, 0, 0, 128], [0, 0, 0, 255]]], np.uint8)
        np.testing.assert_array_equal(_difference(reference, straight, False), [[0, 0, 127]])
        np.testing.assert_array_equal(_difference(reference, associated, True), [[0, 0, 127]])

    def test_banded_difference_matches_compositing_for_all_rgb_and_alpha_modes(self):
        rng = np.random.default_rng(172)
        # Include a partial final band and the strided RGB view of an opaque TIFF.
        source, frame = rng.integers(0, 256, size=(2, 129, 17, 4), dtype=np.uint8)
        associated_frame = frame.copy()
        associated_frame[..., :3] = np.minimum(frame[..., :3], frame[..., 3:4])

        def composite(pixels, background, associated=False):
            rgb = pixels[..., :3].astype(np.int32)
            alpha = pixels[..., 3:4].astype(np.int32) if pixels.shape[2] == 4 else 255
            return rgb * (255 if associated else alpha) + background * (255 - alpha)

        cases = (
            (source[..., :3], frame[..., :3], False),
            (source, frame[..., :3], False),
            (source[..., :3], frame, False),
            (source, frame, False),
            (source[..., :3], associated_frame, True),
            (source, associated_frame, True),
        )
        for psd, ae, associated in cases:
            with self.subTest(psd_channels=psd.shape[2], ae_channels=ae.shape[2], associated=associated):
                black = np.abs(composite(psd, 0) - composite(ae, 0, associated))
                white = np.abs(composite(psd, 255) - composite(ae, 255, associated))
                expected = (np.maximum(black, white).max(axis=2) + 254) // 255
                np.testing.assert_array_equal(_difference(psd, ae, associated), expected)

    def test_transparent_saved_psd_compares_to_straight_tiff(self):
        # PSD's progressive composite stores a white-matted RGB preview.
        source = Image.new("RGBA", (2, 1), (127, 127, 127, 128))
        source.putpixel((1, 0), (255, 255, 255, 0))
        PSDImage.frompil(source).save(self.psd)
        frame = Image.new("RGBA", (2, 1), (0, 0, 0, 128))
        frame.putpixel((1, 0), (240, 30, 90, 0))
        frame.save(self.frame)
        report = make_preview(self.psd, self.frame, self.out)
        self.assertEqual((report["changed"], report["total"], report["regions"]), (0, 2, []))
        with Image.open(self.out / "psd.png") as psd, Image.open(self.out / "ae.png") as ae:
            self.assertEqual(psd.tobytes(), ae.tobytes())

    def test_untagged_partial_alpha_is_rejected_and_associated_alpha_is_raw(self):
        Image.new("RGBA", (2, 1), (60, 50, 40, 128)).save(self.frame)
        decoded, _, associated = _frame(self.frame)
        self.assertFalse(associated)
        self.assertEqual(decoded[0, 0].tolist(), [60, 50, 40, 128])
        # Change only the existing TIFF ExtraSamples field to emulate AE's
        # unspecified output and a tagged associated-alpha TIFF.
        raw = bytearray(self.frame.read_bytes())
        endian = "<" if raw.startswith(b"II") else ">"
        first_ifd = struct.unpack_from(endian + "I", raw, 4)[0]
        count = struct.unpack_from(endian + "H", raw, first_ifd)[0]
        extra_sample_entry = next(
            entry for entry in range(first_ifd + 2, first_ifd + 2 + count * 12, 12)
            if struct.unpack_from(endian + "H", raw, entry)[0] == 338
        )
        struct.pack_into(endian + "H", raw, extra_sample_entry + 8, 0)
        self.frame.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "何种 Alpha"):
            _frame(self.frame)
        self.assertTrue(_frame(self.frame, "Premultiplied (Matted)")[2])
        self.assertFalse(_frame(self.frame, "Straight (Unmatted)")[2])
        struct.pack_into(endian + "H", raw, extra_sample_entry + 8, 1)
        self.frame.write_bytes(raw)
        decoded, _, associated = _frame(self.frame)
        self.assertTrue(associated)
        self.assertEqual(decoded[0, 0].tolist(), [60, 50, 40, 128])

    def test_color_profile_mismatch_rejected_before_writing_previews(self):
        source = Image.new("RGB", (3, 3), (100, 100, 100))
        PSDImage.frompil(source).save(self.psd)
        source.save(self.frame, icc_profile=b"different-profile")
        with self.assertRaisesRegex(ValueError, "ICC"):
            make_preview(self.psd, self.frame, self.out)
        self.assertEqual(list(self.out.iterdir()), [])
