# -*- coding: utf-8 -*-
"""W2-1 build_plan unit tests: pure mocks, no real PSD / no AE / no net."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from unittest import mock
from urllib.parse import unquote

import numpy as np
from PIL import Image

from psd_ae_parity import descriptor
from psd_ae_parity import build_plan as bp

_LAYER_SPEC = ["name", "bbox", "is_visible", "visible", "is_group", "kind",
               "opacity", "fill_opacity", "blend_mode", "clipping", "effects",
               "mask", "vector_mask", "smart_object", "topil"]
_MASK_SPEC = ["parameters", "real_flags", "flags", "disabled",
              "background_color", "bbox", "size", "width", "height",
              "left", "top", "right", "bottom", "topil"]


def make_mask(image=None, disabled=False, bbox=(0, 0, 4, 4),
              background_color=0, **kw):
    mask = mock.Mock(spec=_MASK_SPEC)
    values = dict(parameters=None, real_flags=None, flags=None,
                  disabled=disabled, background_color=background_color,
                  bbox=bbox, size=(bbox[2] - bbox[0], bbox[3] - bbox[1]),
                  width=bbox[2] - bbox[0], height=bbox[3] - bbox[1],
                  left=bbox[0], top=bbox[1], right=bbox[2], bottom=bbox[3])
    values.update(kw)
    for key in _MASK_SPEC:
        setattr(mask, key, values.get(key))
    mask.topil = mock.Mock(return_value=image)
    return mask


def make_layer(name="L", bbox=(0, 0, 10, 8), opacity=255, mask=None,
               alpha=255, group=False, visible=True, **kw):
    layer = mock.Mock(spec=_LAYER_SPEC)
    defaults = dict(name=name, bbox=bbox, visible=visible, kind="pixel",
                    opacity=opacity, fill_opacity=255,
                    blend_mode="BlendMode.NORMAL", clipping=False,
                    effects=[], mask=mask, vector_mask=None,
                    smart_object=None)
    defaults.update(kw)
    for key in _LAYER_SPEC:
        setattr(layer, key, defaults.get(key))
    layer.is_visible = mock.Mock(return_value=visible)
    layer.is_group = mock.Mock(return_value=group)
    image = Image.new("RGBA", (bbox[2] - bbox[0], bbox[3] - bbox[1]),
                      (10, 20, 30, alpha))
    layer.topil = mock.Mock(return_value=image)
    return layer


def make_group(name, children, bbox=(0, 0, 10, 8)):
    base = make_layer(name=name, bbox=bbox, group=True)
    group = mock.MagicMock(spec=_LAYER_SPEC + ["__iter__"])
    for key in _LAYER_SPEC:
        setattr(group, key, getattr(base, key))
    group.is_group = mock.Mock(return_value=True)
    group.is_visible = mock.Mock(return_value=True)
    group.__iter__.side_effect = lambda: iter(list(children))
    return group


def make_psd(layers, width=100, height=60):
    psd = mock.MagicMock(spec=["width", "height", "__iter__"])
    psd.width, psd.height = width, height
    psd.__iter__.side_effect = lambda: iter(list(layers))
    return psd


# --- W2-5 smartobject mocks ------------------------------------------------
_SMART_SPEC = ["filename", "open", "transform_box"]
_SMART_BOX = (0.0, 0.0, 40.0, 0.0, 40.0, 24.0, 0.0, 24.0)


def make_smart_object(raw=b"EMBEDDED_PSD_BYTES_6549",
                      filename="图层 6549.psb",
                      transform_box=_SMART_BOX, ctx=False):
    """psd-tools 1.27 opens an embedded source as BytesIO (ctx manager form
    is also exercised); bytes are always independent per open() call."""
    smart = mock.Mock(spec=_SMART_SPEC)
    smart.filename = filename
    smart.transform_box = transform_box
    factory = lambda: io.BytesIO(raw)
    if ctx:
        import contextlib

        @contextlib.contextmanager
        def _open():
            yield factory()
        smart.open = mock.Mock(side_effect=_open)
    else:
        smart.open = mock.Mock(side_effect=factory)
    return smart


def make_smart_layer(name="智能对象 6549", smart=None, **kw):
    return make_layer(name=name, kind="smartobject",
                      smart_object=smart or make_smart_object(), **kw)


def make_smart_psd(layers, width=2283, height=1866):
    psd = mock.MagicMock(spec=["width", "height", "size", "__iter__"])
    psd.width, psd.height = width, height
    psd.size = (width, height)
    psd.__iter__.side_effect = lambda: iter(list(layers))
    return psd


class ComposeAlphaTests(unittest.TestCase):
    def test_identity_orig_alpha_times_mask_times_opacity(self):
        alpha = np.array([[255, 200], [100, 0]], dtype=np.uint8)
        mask = np.array([[128, 64], [255, 0]], dtype=np.uint8)
        opacity = 128
        expected = np.rint(alpha.astype(np.float64) / 255.0 *
                           mask.astype(np.float64) / 255.0 *
                           opacity / 255.0 * 255.0).astype(np.uint8)
        np.testing.assert_array_equal(bp.compose_alpha(alpha, mask, opacity),
                                      expected)
        self.assertEqual(int(expected[0, 0]), 64)
        self.assertEqual(int(expected[0, 1]), 25)

    def test_without_mask_only_opacity_applies(self):
        alpha = np.array([[255, 200], [100, 0]], dtype=np.uint8)
        expected = np.rint(alpha.astype(np.float64) * 128.0 / 255.0)
        np.testing.assert_array_equal(
            bp.compose_alpha(alpha, None, 128), expected.astype(np.uint8))
        self.assertEqual(int(expected[0, 0]), 128)
        self.assertEqual(int(expected[1, 0]), 50)


class ExportLayerPngTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_disabled_mask_does_not_participate(self):
        image = Image.new("L", (10, 8), 64)
        mask = make_mask(image=image, disabled=True)
        layer = make_layer(mask=mask, alpha=200)
        out = os.path.join(self.tmp.name, "disabled.png")
        info = bp.export_layer_png(layer, {"opacity": 128}, out)
        self.assertIsNone(info["skipped_reason"], info)
        self.assertEqual(info["size"], [10, 8])
        mask.topil.assert_not_called()
        saved = np.asarray(Image.open(out).convert("RGBA"))
        np.testing.assert_array_equal(
            saved[:, :, 3],
            np.full((8, 10), int(np.rint(200.0 * 128.0 / 255.0)),
                    dtype=np.uint8))
        self.assertEqual(int(saved[0, 0, 3]), 100)

    def test_matte_mode_fill_png_keeps_own_alpha_and_rgb(self):
        image = Image.new("L", (10, 8), 64)
        mask = make_mask(image=image)
        layer = make_layer(mask=mask, alpha=200)
        out = os.path.join(self.tmp.name, "fill.png")
        info = bp.export_layer_png(layer, {"opacity": 128}, out,
                                   mask_mode="matte")
        self.assertIsNone(info["skipped_reason"], info)
        self.assertEqual(info["size"], [10, 8])
        mask.topil.assert_not_called()
        saved = np.asarray(Image.open(out).convert("RGBA"))
        np.testing.assert_array_equal(saved[:, :, 3],
                                      np.full((8, 10), 200, dtype=np.uint8))
        np.testing.assert_array_equal(saved[:, :, 0],
                                      np.full((8, 10), 10, dtype=np.uint8))

    def test_export_matte_png_white_rgb_gray_alpha(self):
        image = Image.new("L", (10, 8), 64)
        mask = make_mask(image=image)
        layer = make_layer(mask=mask)
        out = os.path.join(self.tmp.name, "matte.png")
        info = bp.export_matte_png(layer, out, (8, 10))
        self.assertIsNone(info["skipped_reason"], info)
        self.assertEqual(info["size"], [10, 8])
        mask.topil.assert_called_once_with(real=True, layer_sized=True)
        saved = np.asarray(Image.open(out).convert("RGBA"))
        self.assertEqual(saved.shape, (8, 10, 4))
        np.testing.assert_array_equal(saved[:, :, 0:3],
                                      np.full((8, 10, 3), 255,
                                              dtype=np.uint8))
        np.testing.assert_array_equal(saved[:, :, 3],
                                      np.full((8, 10), 64, dtype=np.uint8))

    def test_export_matte_png_disabled_and_missing_mask_write_nothing(self):
        disabled = make_layer(mask=make_mask(
            image=Image.new("L", (10, 8), 64), disabled=True))
        missing = make_layer(mask=None)
        for tag, layer, reason in (("disabled", disabled, "MASK_DISABLED"),
                                   ("missing", missing, "NO_MASK")):
            out = os.path.join(self.tmp.name, "no_" + tag + ".png")
            info = bp.export_matte_png(layer, out, (8, 10))
            self.assertEqual(info["skipped_reason"], reason)
            self.assertFalse(os.path.isfile(out))

    def test_export_matte_png_unreadable_mask_is_a_failure(self):
        mask = make_mask(image=None)
        layer = make_layer(mask=mask)
        out = os.path.join(self.tmp.name, "none_matte.png")
        info = bp.export_matte_png(layer, out, (8, 10))
        self.assertIn("MASK_TOPIL_NONE", str(info["skipped_reason"]))
        self.assertFalse(os.path.isfile(out))

    def test_mask_with_offset_bbox_is_aligned(self):
        # mask bbox is inset relative to the layer bbox; topil returns only
        # the mask-sized 4x4 image, so build_plan must paste it at (2, 2).
        image = Image.new("L", (4, 4), 128)
        mask = make_mask(image=image, bbox=(2, 2, 6, 6), background_color=0)
        layer = make_layer(mask=mask, alpha=255)
        out = os.path.join(self.tmp.name, "offset.png")
        info = bp.export_layer_png(layer, {"opacity": 255}, out)
        self.assertIsNone(info["skipped_reason"], info)
        self.assertEqual(info["size"], [10, 8])
        mask.topil.assert_called_once_with(real=True, layer_sized=True)
        saved = np.asarray(Image.open(out).convert("RGBA"))
        self.assertEqual(saved.shape, (8, 10, 4))
        self.assertEqual(int(saved[3, 3, 3]), 128)
        self.assertEqual(int(saved[0, 0, 3]), 0)
        self.assertEqual(int(saved[7, 9, 3]), 0)
        np.testing.assert_array_equal(saved[:, :, 0], np.full((8, 10), 10))


class BuildPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out_dir = os.path.join(self.tmp.name, "输出 目录")
        self.disabled_image = Image.new("L", (10, 8), 64)
        self.disabled_mask = make_mask(image=self.disabled_image,
                                       disabled=True)
        self.offset_image = Image.new("L", (4, 4), 128)
        self.offset_mask = make_mask(image=self.offset_image,
                                     bbox=(2, 2, 6, 6), background_color=0)
        child = make_layer(name="受击 光晕", opacity=128, alpha=255)
        group = make_group("组 外壳", [child], bbox=(4, 4, 24, 20))
        disabled = make_layer(name="disabled mask", opacity=128, alpha=200,
                              mask=self.disabled_mask)
        offset = make_layer(name="offset mask", mask=self.offset_mask)
        self.psd = make_psd([group, disabled, offset])
        # The W2-1 assertions below are kept verbatim, so pin the legacy
        # "baked" mode explicitly (build_plan now defaults to "matte").
        with mock.patch.object(descriptor, "open_psd", return_value=self.psd):
            self.result = bp.build_plan("fake.psd", self.out_dir,
                                        mask_mode="baked")
        with open(self.result["plan_path"], "rb") as handle:
            self.data = handle.read()
        self.lines = self.data.decode("ascii").splitlines()
        self.c_lines = [x.split("|") for x in self.lines if x.startswith("C|")]
        self.l_lines = [x.split("|") for x in self.lines if x.startswith("L|")]

    def test_manifest_is_pure_ascii_lf_and_well_formed(self):
        self.assertFalse([b for b in self.data if b > 127])
        self.assertNotIn(b"\t", self.data)
        self.assertNotIn(b"\r", self.data)
        self.assertTrue(self.data.endswith(b"\n"))
        self.assertEqual(len(self.lines), len(self.c_lines) + len(self.l_lines))
        self.assertEqual(len(self.c_lines), 2)
        self.assertEqual(len(self.l_lines), 4)
        for fields in self.c_lines:
            self.assertEqual(len(fields), 7)
            self.assertEqual(fields[0], "C")
            for value in fields[3:7]:
                float(value)
        for fields in self.l_lines:
            self.assertEqual(len(fields), 11)
            self.assertEqual(fields[0], "L")
            int(fields[1]); int(fields[2])
            float(fields[5]); float(fields[6]); int(fields[7])
            self.assertIn(fields[9], ("0", "1"))
            int(fields[10])

    def test_counts_and_depth(self):
        r = self.result
        self.assertEqual(r["comps"], 2)
        self.assertEqual(r["comps"], len(self.c_lines))
        self.assertEqual(r["layers"], 4)
        self.assertEqual(r["layers"], len(self.l_lines))
        self.assertEqual(r["groups"], 1)
        self.assertEqual(r["png_count"], 3)
        self.assertEqual(r["max_depth"], 1)
        self.assertEqual(r["bytes"], len(self.data))
        self.assertEqual(r["bytes"], os.path.getsize(r["plan_path"]))
        self.assertEqual(r["failures"], [])
        self.assertEqual(r["mask_mode"], "baked")
        self.assertEqual(r["matte_count"], 0)
        self.assertFalse([f for f in os.listdir(r["png_dir"])
                          if f.startswith("matte_")])
        self.assertEqual(r["plan_path"],
                         os.path.join(self.out_dir, "build_plan.txt"))
        self.assertEqual(r["png_dir"], os.path.join(self.out_dir, "png"))
        self.assertEqual(json.loads(json.dumps(r, ensure_ascii=False)), r)

    def test_comp_hierarchy_and_precomp_rows(self):
        root = self.c_lines[0]
        self.assertEqual(root[1], "1")
        self.assertEqual(root[3:], ["100", "60", "0", "0"])
        sub = self.c_lines[1]
        self.assertEqual(sub[1], "2")
        # All comps share the canvas coordinate system: same size, origin (0,0).
        self.assertEqual(sub[3:], ["100", "60", "1", "0"])
        group_rows = [f for f in self.l_lines if f[10] == "2"]
        self.assertEqual(len(group_rows), 1)
        self.assertEqual(group_rows[0][1], "1")
        self.assertEqual(group_rows[0][2], "1")
        child_rows = [f for f in self.l_lines if f[1] == "2"]
        self.assertEqual(len(child_rows), 1)
        self.assertEqual(child_rows[0][10], "0")
        self.assertEqual(child_rows[0][2], "1")
        self.assertEqual([int(f[2]) for f in self.l_lines if f[1] == "1"],
                         [1, 2, 3])
        # child pos is bbox centre (5, 4) minus the sub-comp origin (0, 0)
        self.assertEqual(child_rows[0][5], "5.0")
        self.assertEqual(child_rows[0][6], "4.0")

    def test_canvas_coordinate_system_comp_sizes_and_precomp_centres(self):
        canvas = (self.psd.width, self.psd.height)
        centre = ("%.1f" % (canvas[0] / 2.0), "%.1f" % (canvas[1] / 2.0))
        # (1) every C row has exactly the caller's canvas size.
        self.assertEqual(len(self.c_lines), self.result["comps"])
        for fields in self.c_lines:
            self.assertEqual([int(fields[3]), int(fields[4])],
                             [canvas[0], canvas[1]])
        # (2) every precomp (src_comp_id != 0) L row sits at the canvas centre.
        precomp = [f for f in self.l_lines if f[10] != "0"]
        self.assertTrue(precomp)
        self.assertEqual(len(precomp), self.result["groups"])
        for fields in precomp:
            self.assertEqual((fields[5], fields[6]), centre)
        # Guard against the old bug: the group bbox centre is (14.0, 12.0).
        self.assertNotEqual((precomp[0][5], precomp[0][6]),
                            ("14.0", "12.0"))
        # (3) non-precomp layers still use bbox centre - comp_origin[comp_id].
        child = [f for f in self.l_lines if f[1] == "2"][0]
        self.assertEqual(child[10], "0")
        self.assertEqual((child[5], child[6]), ("5.0", "4.0"))
        self.assertNotEqual((child[5], child[6]), centre)

    def test_percent_encoded_names_and_png_paths_round_trip(self):
        names = ([unquote(f[2]) for f in self.c_lines] +
                 [unquote(f[3]) for f in self.l_lines])
        self.assertIn("组 外壳", names)
        self.assertIn("受击 光晕", names)
        self.assertIn("fake", names)
        png_fields = [f[4] for f in self.l_lines if f[4]]
        self.assertEqual(len(png_fields), 3)
        for field in png_fields:
            self.assertTrue(all(ord(c) < 128 for c in field))
            path = unquote(field)
            self.assertTrue(os.path.isfile(path), path)
            self.assertIn("输出 目录", path)
            self.assertRegex(os.path.basename(path), r"^layer_\d{3}\.png$")
        self.assertTrue(os.path.isfile(
            os.path.join(self.result["png_dir"], "layer_001.png")))

    def test_disabled_mask_and_offset_mask_in_real_plan_pngs(self):
        self.disabled_mask.topil.assert_not_called()
        self.offset_mask.topil.assert_called_once_with(real=True,
                                                       layer_sized=True)
        disabled = np.asarray(Image.open(
            os.path.join(self.result["png_dir"], "layer_002.png")))
        self.assertEqual(disabled.shape, (8, 10, 4))
        np.testing.assert_array_equal(
            disabled[:, :, 3],
            np.full((8, 10), int(np.rint(200.0 * 128.0 / 255.0)),
                    dtype=np.uint8))
        offset = np.asarray(Image.open(
            os.path.join(self.result["png_dir"], "layer_003.png")))
        self.assertEqual(int(offset[3, 3, 3]), 128)
        self.assertEqual(int(offset[0, 0, 3]), 0)


class BuildPlanMatteTests(unittest.TestCase):
    """W2-2: fill PNG keeps its own alpha, mask becomes a separate matte PNG."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out_dir = os.path.join(self.tmp.name, "输出 目录")
        self.disabled_image = Image.new("L", (10, 8), 64)
        self.disabled_mask = make_mask(image=self.disabled_image,
                                       disabled=True)
        self.offset_image = Image.new("L", (4, 4), 128)
        self.offset_mask = make_mask(image=self.offset_image,
                                     bbox=(2, 2, 6, 6), background_color=0)
        child = make_layer(name="受击 光晕", opacity=128, alpha=255)
        group = make_group("组 外壳", [child], bbox=(4, 4, 24, 20))
        disabled = make_layer(name="disabled mask", opacity=128, alpha=200,
                              mask=self.disabled_mask)
        offset = make_layer(name="offset mask", mask=self.offset_mask)
        self.psd = make_psd([group, disabled, offset])
        with mock.patch.object(descriptor, "open_psd", return_value=self.psd):
            self.result = bp.build_plan("fake.psd", self.out_dir,
                                        mask_mode="matte")
        with open(self.result["plan_path"], "rb") as handle:
            self.data = handle.read()
        self.lines = self.data.decode("ascii").splitlines()
        self.c_lines = [x.split("|") for x in self.lines if x.startswith("C|")]
        self.l_lines = [x.split("|") for x in self.lines if x.startswith("L|")]
        self.png_dir = self.result["png_dir"]

    def test_default_mode_is_matte(self):
        import inspect
        self.assertEqual(inspect.signature(bp.build_plan).parameters[
            "mask_mode"].default, "matte")
        self.assertEqual(self.result["mask_mode"], "matte")
        self.assertEqual(self.result["matte_count"], 1)
        self.assertEqual(self.result["png_count"], 3)
        self.assertEqual(self.result["failures"], [])
        self.assertEqual(json.loads(json.dumps(self.result,
                                               ensure_ascii=False)),
                         self.result)

    def test_c_rows_unchanged_and_l_rows_have_12_fields(self):
        self.assertFalse([b for b in self.data if b > 127])
        self.assertNotIn(b"\r", self.data)
        self.assertTrue(self.data.endswith(b"\n"))
        self.assertEqual(len(self.c_lines), 2)
        self.assertEqual(len(self.l_lines), 4)
        for fields in self.c_lines:
            self.assertEqual(len(fields), 7)
        self.assertEqual(self.c_lines[0][3:], ["100", "60", "0", "0"])
        self.assertEqual(self.c_lines[1][3:], ["100", "60", "1", "0"])
        for fields in self.l_lines:
            self.assertEqual(len(fields), 12)
            self.assertEqual(fields[0], "L")
            int(fields[1]); int(fields[2])
            float(fields[5]); float(fields[6]); int(fields[7])
            self.assertIn(fields[9], ("0", "1"))
            int(fields[10])
            self.assertTrue(all(ord(c) < 128 for c in fields[11]))
            if fields[11]:
                path = unquote(fields[11])
                self.assertTrue(os.path.isfile(path), path)
                self.assertRegex(os.path.basename(path),
                                 r"^matte_\d{3}\.png$")
        # Fields 1..11 keep their meaning; positions follow the shared canvas
        # coordinate system (precomp at centre, others at bbox centre).
        child_row = [f for f in self.l_lines if f[1] == "2"][0]
        self.assertEqual(child_row[5], "5.0")
        self.assertEqual(child_row[6], "4.0")
        self.assertEqual(child_row[10], "0")
        self.assertEqual([f[10] for f in self.l_lines if f[10] == "2"],
                         ["2"])
        precomp = [f for f in self.l_lines if f[10] != "0"]
        self.assertEqual(len(precomp), 1)
        self.assertEqual((precomp[0][5], precomp[0][6]), ("50.0", "30.0"))

    def test_two_pngs_and_alpha_is_not_multiplied_twice(self):
        self.assertTrue(os.path.isfile(
            os.path.join(self.png_dir, "layer_002.png")))
        self.assertTrue(os.path.isfile(
            os.path.join(self.png_dir, "layer_003.png")))
        self.assertTrue(os.path.isfile(
            os.path.join(self.png_dir, "matte_003.png")))
        disabled = np.asarray(Image.open(
            os.path.join(self.png_dir, "layer_002.png")).convert("RGBA"))
        # baked mode would have produced 100 (=200*128/255); matte mode 200.
        np.testing.assert_array_equal(disabled[:, :, 3],
                                      np.full((8, 10), 200, dtype=np.uint8))
        np.testing.assert_array_equal(disabled[:, :, 0],
                                      np.full((8, 10), 10, dtype=np.uint8))
        offset = np.asarray(Image.open(
            os.path.join(self.png_dir, "layer_003.png")).convert("RGBA"))
        np.testing.assert_array_equal(offset[:, :, 3],
                                      np.full((8, 10), 255, dtype=np.uint8))

    def test_matte_png_is_white_rgb_with_aligned_gray_alpha(self):
        self.offset_mask.topil.assert_called_once_with(real=True,
                                                       layer_sized=True)
        matte = np.asarray(Image.open(
            os.path.join(self.png_dir, "matte_003.png")).convert("RGBA"))
        self.assertEqual(matte.shape, (8, 10, 4))
        np.testing.assert_array_equal(matte[:, :, 0:3],
                                      np.full((8, 10, 3), 255,
                                              dtype=np.uint8))
        self.assertEqual(int(matte[3, 3, 3]), 128)
        self.assertEqual(int(matte[0, 0, 3]), 0)
        self.assertEqual(int(matte[7, 9, 3]), 0)
        self.assertEqual(int(matte[:, :, 3].min()), 0)
        self.assertEqual(int(matte[:, :, 3].max()), 128)
        rows = [f for f in self.l_lines if f[11]]
        self.assertEqual(len(rows), 1)
        self.assertTrue(unquote(rows[0][11]).endswith("matte_003.png"))

    def test_disabled_mask_has_no_matte_file_and_empty_field(self):
        self.disabled_mask.topil.assert_not_called()
        self.assertFalse(os.path.isfile(
            os.path.join(self.png_dir, "matte_002.png")))
        row = [f for f in self.l_lines if unquote(f[3]) == "disabled mask"][0]
        self.assertEqual(row[11], "")
        self.assertEqual(self.result["matte_count"], 1)

    def test_baked_mode_is_still_available_and_11_fields(self):
        baked_dir = os.path.join(self.tmp.name, "baked")
        with mock.patch.object(descriptor, "open_psd", return_value=self.psd):
            result = bp.build_plan("fake.psd", baked_dir, mask_mode="baked")
        self.assertEqual(result["mask_mode"], "baked")
        self.assertEqual(result["matte_count"], 0)
        with open(result["plan_path"], "rb") as handle:
            lines = handle.read().decode("ascii").splitlines()
        self.assertTrue(all(len(x.split("|")) == 11
                            for x in lines if x.startswith("L|")))
        saved = np.asarray(Image.open(
            os.path.join(result["png_dir"], "layer_002.png")))
        np.testing.assert_array_equal(
            saved[:, :, 3],
            np.full((8, 10), int(np.rint(200.0 * 128.0 / 255.0)),
                    dtype=np.uint8))

    def test_invalid_mask_mode_raises(self):
        with self.assertRaises(ValueError):
            bp.build_plan("fake.psd", self.out_dir, mask_mode="unknown")

    def test_matte_failures_are_recorded_not_hidden(self):
        broken = make_layer(name="broken mask", mask=make_mask(image=None))
        psd = make_psd([broken])
        out_dir = os.path.join(self.tmp.name, "broken")
        with mock.patch.object(descriptor, "open_psd", return_value=psd):
            result = bp.build_plan("fake.psd", out_dir, mask_mode="matte")
        self.assertEqual(result["matte_count"], 0)
        self.assertEqual(result["png_count"], 1)
        self.assertEqual(len(result["failures"]), 1)
        failure = result["failures"][0]
        self.assertEqual(failure["kind"], "matte")
        self.assertIn("MASK_TOPIL_NONE", failure["reason"])
        with open(result["plan_path"], "rb") as handle:
            lines = handle.read().decode("ascii").splitlines()
        row = [x.split("|") for x in lines if x.startswith("L|")][0]
        self.assertEqual(len(row), 12)
        self.assertEqual(row[11], "")
        self.assertFalse([f for f in os.listdir(result["png_dir"])
                          if f.startswith("matte_")])


class BuildPlanReferenceTests(unittest.TestCase):
    """W4: optional strict-mode reference layer data in the ASCII manifest."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # Non-ASCII out dir proves _q() keeps the manifest pure ASCII and
        # unquote() restores the reference.png path exactly.
        self.out_dir = os.path.join(self.tmp.name, "输出 目录")
        self.psd = make_psd([make_layer(name="L", alpha=200)])
        self.src_rgba = os.path.join(self.tmp.name, "truth rgba.png")
        Image.new("RGBA", (6, 4), (7, 8, 9, 128)).save(self.src_rgba)
        self.src_rgb = os.path.join(self.tmp.name, "truth rgb.png")
        Image.new("RGB", (5, 3), (1, 2, 3)).save(self.src_rgb)

    def _build(self, out_dir, **kw):
        with mock.patch.object(descriptor, "open_psd", return_value=self.psd):
            return bp.build_plan("fake.psd", out_dir, **kw)

    def _lines(self, result):
        with open(result["plan_path"], "rb") as handle:
            data = handle.read()
        lines = data.decode("ascii").splitlines()
        return data, lines

    def test_reference_row_is_last_two_fields_and_round_trips(self):
        result = self._build(self.out_dir, mask_mode="matte",
                             reference_png=self.src_rgba)
        data, lines = self._lines(result)
        r_lines = [x for x in lines if x.startswith("R|")]
        self.assertEqual(len(r_lines), 1)
        self.assertEqual(lines[-1], r_lines[0])
        fields = r_lines[0].split("|")
        self.assertEqual(len(fields), 2)
        self.assertEqual(fields[0], "R")
        self.assertTrue(all(ord(c) < 128 for c in fields[1]))
        path = unquote(fields[1])
        expected = os.path.join(result["png_dir"], "reference.png")
        self.assertEqual(os.path.abspath(path), os.path.abspath(expected))
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(result["reference_png"], os.path.abspath(expected))
        self.assertEqual(os.path.abspath(result["reference_source"]),
                         os.path.abspath(self.src_rgba))
        # C/L geometry is untouched by the W4 addition.
        self.assertFalse([b for b in data if b > 127])
        self.assertTrue(all(len(x.split("|")) == 7
                            for x in lines if x.startswith("C|")))
        self.assertTrue(all(len(x.split("|")) == 12
                            for x in lines if x.startswith("L|")))
        self.assertEqual(len(lines), 1 + 1 + 1)  # 1 C + 1 L + 1 R
        self.assertEqual(len([x for x in lines if x.startswith("L|")]), 1)
        self.assertEqual(json.loads(json.dumps(result, ensure_ascii=False)),
                         result)

    def test_reference_png_is_rgba_with_alpha_255(self):
        result = self._build(self.out_dir, reference_png=self.src_rgba)
        path = os.path.join(result["png_dir"], "reference.png")
        with Image.open(path) as image:
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(image.size, (6, 4))
            saved = np.asarray(image.convert("RGBA"))
        self.assertEqual(saved.shape, (4, 6, 4))
        np.testing.assert_array_equal(saved[:, :, 3],
                                      np.full((4, 6), 255, dtype=np.uint8))
        np.testing.assert_array_equal(saved[:, :, 0],
                                      np.full((4, 6), 7, dtype=np.uint8))
        np.testing.assert_array_equal(saved[:, :, 1],
                                      np.full((4, 6), 8, dtype=np.uint8))
        np.testing.assert_array_equal(saved[:, :, 2],
                                      np.full((4, 6), 9, dtype=np.uint8))

    def test_rgb_reference_source_also_gets_opaque_alpha(self):
        result = self._build(os.path.join(self.tmp.name, "rgb"),
                             reference_png=self.src_rgb)
        _, lines = self._lines(result)
        self.assertEqual(len([x for x in lines if x.startswith("R|")]), 1)
        with Image.open(unquote(lines[-1].split("|")[1])) as image:
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(image.size, (5, 3))
            saved = np.asarray(image.convert("RGBA"))
        np.testing.assert_array_equal(saved[:, :, 3],
                                      np.full((3, 5), 255, dtype=np.uint8))
        self.assertEqual(int(saved[0, 0, 0]), 1)

    def test_no_reference_png_means_no_r_row_and_no_file(self):
        for tag, kw in (("default", {}),
                        ("explicit_none", {"reference_png": None}),
                        ("baked", {"mask_mode": "baked"})):
            result = self._build(os.path.join(self.tmp.name, tag), **kw)
            data, lines = self._lines(result)
            with self.subTest(tag=tag):
                self.assertFalse([x for x in lines if x.startswith("R|")])
                self.assertFalse([b for b in data if b > 127])
                self.assertIsNone(result["reference_png"])
                self.assertFalse(os.path.isfile(
                    os.path.join(result["png_dir"], "reference.png")))


class BuildPlanSmartCompTests(unittest.TestCase):
    """W2-5: smartobject -> nested precomp. Pure mocks, no E: PSD / no AE."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out_dir = os.path.join(self.tmp.name, "输出 目录")
        self.embedded = make_smart_psd([
            make_layer(name="内嵌 pixel", bbox=(0, 0, 40, 24), opacity=200)])

    def _build(self, psd, out_dir=None, embedded=None, **kw):
        with mock.patch.object(descriptor, "open_psd", return_value=psd), \
                mock.patch.object(bp, "PSDImage") as image_cls:
            image_cls.open.return_value = embedded or self.embedded
            result = bp.build_plan("fake.psd", out_dir or self.out_dir, **kw)
        return result, image_cls

    def _rows(self, result):
        with open(result["plan_path"], "rb") as handle:
            data = handle.read()
        lines = data.decode("ascii").splitlines()
        c_rows = [x.split("|") for x in lines if x.startswith("C|")]
        l_rows = [x.split("|") for x in lines if x.startswith("L|")]
        return data, lines, c_rows, l_rows

    def test_smartobject_creates_one_extra_comp_and_precomp_row(self):
        so = make_smart_layer(name="智能对象 6549", bbox=(10, 20, 50, 44))
        psd = make_psd([make_layer(name="pixel A", bbox=(0, 0, 10, 8)), so])
        result, image_cls = self._build(psd, mask_mode="matte")
        data, lines, c_rows, l_rows = self._rows(result)
        self.assertEqual(image_cls.open.call_count, 1)
        self.assertEqual(len(c_rows), 2)
        extra = c_rows[1]
        self.assertEqual(len(extra), 7)
        self.assertEqual(unquote(extra[2]), "图层 6549.psb")
        self.assertEqual(extra[3:5], ["2283", "1866"])
        self.assertEqual(extra[5], "1")   # parent = the smartobject's comp
        self.assertEqual(extra[6], "1")   # depth = layer depth (0) + 1
        new_id = extra[1]
        self.assertEqual(new_id, "2")
        smart = [f for f in l_rows if unquote(f[3]) == "智能对象 6549"]
        self.assertEqual(len(smart), 1)
        self.assertEqual(smart[0][10], new_id)
        self.assertEqual(smart[0][4], "")       # png field empty
        self.assertEqual(smart[0][11], "")      # matte field empty
        self.assertEqual((smart[0][5], smart[0][6]), ("30.0", "32.0"))
        self.assertEqual(smart[0][7], "255")
        self.assertEqual(smart[0][9], "1")
        inner = [f for f in l_rows if f[1] == new_id]
        self.assertEqual(len(inner), 1)
        self.assertEqual(unquote(inner[0][3]), "内嵌 pixel")
        self.assertTrue(inner[0][4])
        self.assertTrue(os.path.isfile(unquote(inner[0][4])))
        self.assertEqual((inner[0][5], inner[0][6]), ("20.0", "12.0"))
        self.assertEqual(inner[0][7], "200")
        self.assertEqual(inner[0][9], "1")
        self.assertEqual(inner[0][10], "0")
        self.assertEqual(inner[0][11], "")
        self.assertEqual(result["comps"], 2)
        self.assertEqual(result["layers"], 3)
        self.assertEqual(result["groups"], 0)
        self.assertEqual(result["smart_comps"], 1)
        self.assertEqual(result["smart_source_count"], 1)
        self.assertEqual(result["smart_instances"], 1)
        self.assertEqual(result["failures"], [])
        self.assertTrue(all(len(f) == 7 for f in c_rows))
        self.assertTrue(all(len(f) == 12 for f in l_rows))
        self.assertFalse([b for b in data if b > 127])
        self.assertTrue(any("transform_box" in n and "NOT mapped" in n
                            for n in result["notes"]))
        self.assertTrue(any("8 points" in n for n in result["notes"]))
        self.assertEqual(json.loads(json.dumps(result, ensure_ascii=False)),
                         result)

    def test_two_instances_sharing_one_source_build_one_comp(self):
        raw = b"SHARED_EMBEDDED_SOURCE_6549"
        s1 = make_smart_object(raw=raw)
        s2 = make_smart_object(raw=raw, filename="另一个名字.psb")
        psd = make_psd([make_smart_layer(name="实例 A", smart=s1),
                        make_smart_layer(name="实例 B", smart=s2)])
        out_dir = os.path.join(self.tmp.name, "shared")
        result, image_cls = self._build(psd, out_dir=out_dir)
        _, _, c_rows, l_rows = self._rows(result)
        self.assertEqual(image_cls.open.call_count, 1)
        self.assertEqual(len(c_rows), 2)
        new_id = c_rows[1][1]
        self.assertEqual(result["smart_comps"], 1)
        self.assertEqual(result["smart_source_count"], 1)
        self.assertEqual(result["smart_instances"], 2)
        outer = [f for f in l_rows if f[10] == new_id]
        self.assertEqual(len(outer), 2)
        self.assertEqual([f[10] for f in outer], [new_id, new_id])
        inner = [f for f in l_rows if f[1] == new_id]
        self.assertEqual(len(inner), 1)
        smart_pngs = [f for f in os.listdir(result["png_dir"])
                      if f.startswith("smart_")]
        self.assertEqual(len(smart_pngs), 1)
        self.assertEqual(result["failures"], [])

    def test_unreadable_embedded_source_falls_back_to_footage(self):
        smart = make_smart_object()
        smart.open.side_effect = OSError("embedded source unreadable")
        psd = make_psd([make_smart_layer(name="坏掉的智能对象", smart=smart)])
        out_dir = os.path.join(self.tmp.name, "fallback")
        result, image_cls = self._build(psd, out_dir=out_dir,
                                        mask_mode="matte")
        _, _, c_rows, l_rows = self._rows(result)
        self.assertEqual(image_cls.open.call_count, 0)
        self.assertEqual(len(c_rows), 1)
        self.assertEqual(result["comps"], 1)
        self.assertEqual(result["smart_comps"], 0)
        self.assertEqual(result["smart_source_count"], 0)
        self.assertEqual(len(result["failures"]), 1)
        failure = result["failures"][0]
        self.assertEqual(failure["kind"], "smartobject")
        self.assertIn("SMART_SOURCE_FAILED", failure["reason"])
        self.assertIn("OSError", failure["reason"])
        row = [f for f in l_rows if unquote(f[3]) == "坏掉的智能对象"][0]
        self.assertEqual(row[10], "0")     # footage, not a precomp
        self.assertTrue(row[4])            # its own PNG was exported
        self.assertTrue(os.path.isfile(unquote(row[4])))
        self.assertEqual(row[11], "")
        self.assertFalse([f for f in os.listdir(result["png_dir"])
                          if f.startswith("smart_")])

    def test_missing_smart_object_falls_back_and_is_recorded(self):
        psd = make_psd([make_layer(name="无内嵌源", kind="smartobject",
                                   smart_object=None)])
        out_dir = os.path.join(self.tmp.name, "nosmart")
        result, image_cls = self._build(psd, out_dir=out_dir)
        _, _, c_rows, l_rows = self._rows(result)
        self.assertEqual(image_cls.open.call_count, 0)
        self.assertEqual(len(c_rows), 1)
        self.assertEqual(result["smart_comps"], 0)
        self.assertEqual(len(result["failures"]), 1)
        self.assertEqual(result["failures"][0]["kind"], "smartobject")
        self.assertIn("NO_SMART_OBJECT", result["failures"][0]["reason"])
        row = [f for f in l_rows if unquote(f[3]) == "无内嵌源"][0]
        self.assertEqual(row[10], "0")
        self.assertTrue(os.path.isfile(unquote(row[4])))

    def test_smart_comp_id_is_appended_after_group_comps(self):
        group = make_group("组 X", [make_layer(name="子层")])
        psd = make_psd([group, make_smart_layer(name="智能对象 Y")])
        result, _ = self._build(psd)
        _, _, c_rows, l_rows = self._rows(result)
        self.assertEqual([f[1] for f in c_rows], ["1", "2", "3"])
        self.assertEqual(c_rows[1][3:], ["100", "60", "1", "0"])
        self.assertEqual(unquote(c_rows[2][2]), "图层 6549.psb")
        self.assertEqual(c_rows[2][3:5], ["2283", "1866"])
        self.assertEqual(c_rows[2][5], "1")
        self.assertEqual(c_rows[2][6], "1")
        smart = [f for f in l_rows if unquote(f[3]) == "智能对象 Y"][0]
        self.assertEqual(smart[10], "3")
        self.assertTrue(all(len(f) == 12 for f in l_rows))

    def test_baked_mode_smart_comp_keeps_11_field_l_rows(self):
        psd = make_psd([make_smart_layer(name="智能对象 baked")])
        result, _ = self._build(
            psd, out_dir=os.path.join(self.tmp.name, "baked"),
            mask_mode="baked")
        _, _, c_rows, l_rows = self._rows(result)
        self.assertEqual(result["mask_mode"], "baked")
        self.assertEqual(result["smart_comps"], 1)
        self.assertEqual(len(c_rows), 2)
        self.assertTrue(all(len(f) == 7 for f in c_rows))
        self.assertTrue(all(len(f) == 11 for f in l_rows))
        self.assertEqual(result["matte_count"], 0)

    def test_contextmanager_open_shape_and_opt_out(self):
        # psd-tools 1.27 actually yields BytesIO from a context manager.
        smart = make_smart_object(ctx=True)
        psd = make_psd([make_smart_layer(name="ctx 智能对象", smart=smart)])
        result, image_cls = self._build(
            psd, out_dir=os.path.join(self.tmp.name, "ctx"))
        _, _, c_rows, l_rows = self._rows(result)
        self.assertEqual(image_cls.open.call_count, 1)
        self.assertEqual(result["smart_comps"], 1)
        self.assertEqual([f[10] for f in l_rows if f[10] != "0"],
                         [c_rows[1][1]])
        # Explicit opt-out keeps the original footage behaviour.
        opt_out, _ = self._build(
            psd, out_dir=os.path.join(self.tmp.name, "optout"),
            smart_as_comp=False)
        _, _, c2, l2 = self._rows(opt_out)
        self.assertEqual(len(c2), 1)
        self.assertEqual(opt_out["comps"], 1)
        self.assertEqual(opt_out["smart_comps"], 0)
        self.assertEqual(opt_out["failures"], [])
        self.assertEqual([f[10] for f in l2], ["0"])
        self.assertTrue(l2[0][4])
        self.assertTrue(os.path.isfile(unquote(l2[0][4])))


if __name__ == "__main__":
    unittest.main()
