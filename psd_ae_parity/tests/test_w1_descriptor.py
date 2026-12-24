# -*- coding: utf-8 -*-
"""W1 (descriptor + mask export) unit tests: pure mocks, no PSD / no AE / no net."""
from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageCms
from psd_tools.constants import Resource

from psd_ae_parity import descriptor, mask_export

MASK_FIELDS = (
    "mask_density", "mask_feather", "mask_real_flags", "mask_parameters",
    "mask_size", "mask_left", "mask_top", "mask_right", "mask_bottom",
)
NEW_FIELDS = MASK_FIELDS + ("effects_detail", "smart_object_source")

_LAYER_SPEC = ["name", "bbox", "is_visible", "visible", "is_group", "kind",
               "opacity", "fill_opacity", "blend_mode", "clipping", "effects",
               "mask", "vector_mask", "smart_object"]
_MASK_SPEC = ["parameters", "real_flags", "flags", "disabled",
              "background_color", "bbox", "size", "width", "height",
              "left", "top", "right", "bottom", "topil"]
_PARAM_SPEC = ["user_mask_density", "user_mask_feather",
               "vector_mask_density", "vector_mask_feather"]
_FLAG_SPEC = ["pos_relative_to_layer", "mask_disabled", "invert_mask",
              "user_mask_from_render", "parameters_applied"]


def make_layer(**kw):
    group = kw.pop("group", False)
    effective_visible = kw.pop("effective_visible", True)
    spec = kw.pop("spec", _LAYER_SPEC)
    layer = mock.Mock(spec=spec)
    defaults = dict(name="L", bbox=(0, 0, 10, 8), visible=True, kind="pixel",
                    opacity=255, fill_opacity=255, blend_mode="BlendMode.NORMAL",
                    clipping=False, effects=[], mask=None, vector_mask=None,
                    smart_object=None)
    defaults.update(kw)
    for key in spec:
        setattr(layer, key, defaults.get(key))
    if "is_visible" in spec:
        layer.is_visible = mock.Mock(return_value=effective_visible)
    if "is_group" in spec:
        layer.is_group = mock.Mock(return_value=group)
    return layer


def make_mask(**kw):
    mask = mock.Mock(spec=_MASK_SPEC)
    for key in _MASK_SPEC:
        setattr(mask, key, kw.get(key))
    return mask


def make_params(**kw):
    params = mock.Mock(spec=_PARAM_SPEC)
    for key in _PARAM_SPEC:
        setattr(params, key, kw.get(key))
    return params


def make_flags(**kw):
    flags = mock.Mock(spec=_FLAG_SPEC)
    for key in _FLAG_SPEC:
        setattr(flags, key, kw.get(key, False))
    return flags


def make_psd(layers=(), icc_bytes=None):
    psd = mock.MagicMock(spec=["image_resources", "color_mode", "width",
                               "height", "depth", "channels", "topil",
                               "__iter__"])
    def get_data(key, default=None):
        if key == Resource.ICC_PROFILE:
            return icc_bytes
        return default
    psd.image_resources.get_data.side_effect = get_data
    psd.color_mode = 3
    psd.width, psd.height = 10, 8
    psd.depth, psd.channels = 8, 3
    psd.topil.return_value = Image.new("RGB", (10, 8), (1, 2, 3))
    psd.__iter__.side_effect = lambda: iter(list(layers))
    return psd


def probe_fake(psd):
    with mock.patch.object(descriptor, "open_psd", return_value=psd), \
         mock.patch.object(descriptor.os.path, "isfile", return_value=True), \
         mock.patch.object(descriptor.os.path, "getsize", return_value=4096):
        return descriptor.probe("fake.psd")


class _FakeEffect:
    """Property-based stand-in for psd_tools.api.effects._Effect."""
    @property
    def enabled(self):
        return True

    @property
    def present(self):
        return True

    @property
    def opacity(self):
        return 62.5

    @property
    def blend_mode(self):
        return mock.Mock(spec=["value"], value=b"norm")

    @property
    def color(self):
        return mock.Mock(spec=[])  # Descriptor-like: must NOT be serialized


class DescriptorW1Tests(unittest.TestCase):
    def test_new_fields_are_none_when_data_absent(self):
        layer = make_layer(spec=[k for k in _LAYER_SPEC
                                 if k not in ("effects", "smart_object")])
        rec = descriptor.describe_layer(layer, 0, 0, "")
        for key in NEW_FIELDS:
            self.assertIn(key, rec)
            self.assertIsNone(rec[key], key)
        # old fields untouched
        self.assertFalse(rec["has_mask"])
        self.assertFalse(rec["has_pixel_mask"])
        self.assertEqual(rec["bbox"], [0, 0, 10, 8])
        self.assertEqual(rec["effects"], [])

    def test_mask_fields_populated(self):
        mask = make_mask(
            parameters=make_params(user_mask_density=200, user_mask_feather=1.5),
            real_flags=make_flags(parameters_applied=True, invert_mask=True),
            bbox=(10, 20, 50, 80), size=(40, 60), background_color=0)
        rec = descriptor.describe_layer(make_layer(mask=mask), 3, 1, "/g")
        self.assertEqual(rec["mask_density"], 200)
        self.assertEqual(rec["mask_feather"], 1.5)
        self.assertEqual(rec["mask_parameters"],
                         {"user_mask_density": 200, "user_mask_feather": 1.5})
        self.assertNotIn("vector_mask_density", rec["mask_parameters"])
        self.assertEqual(rec["mask_real_flags"]["parameters_applied"], True)
        self.assertEqual(rec["mask_real_flags"]["invert_mask"], True)
        self.assertEqual(rec["mask_size"], [40, 60])
        self.assertEqual([rec["mask_left"], rec["mask_top"],
                          rec["mask_right"], rec["mask_bottom"]],
                         [10, 20, 50, 80])
        self.assertEqual(rec["mask_rect_xyxy"], [10, 20, 50, 80])

    def test_vector_parameter_fallback_and_no_fake_defaults(self):
        mask = make_mask(parameters=make_params(vector_mask_density=77),
                        bbox=(0, 0, 4, 4), size=(4, 4))
        rec = descriptor.describe_layer(make_layer(mask=mask), 0, 0, "")
        self.assertEqual(rec["mask_density"], 77)
        self.assertIsNone(rec["mask_feather"])
        self.assertEqual(rec["mask_parameters"], {"vector_mask_density": 77})
        self.assertIsNone(rec["mask_real_flags"])
        self.assertIsNone(rec["smart_object_source"])

    def test_effects_detail_scalars_only(self):
        rec = descriptor.describe_layer(
            make_layer(effects=[_FakeEffect()]), 0, 0, "")
        detail = rec["effects_detail"]
        self.assertEqual(len(detail), 1)
        entry = detail[0]
        self.assertEqual(entry["class"], "_FakeEffect")
        self.assertIs(entry["enabled"], True)
        self.assertEqual(entry["opacity"], 62.5)
        self.assertEqual(entry["blend_mode"], "norm")
        self.assertNotIn("color", entry)
        for value in entry.values():
            self.assertIsInstance(value, (bool, int, float, str, type(None)))
        self.assertEqual(rec["effect_classes"], ["_FakeEffect"])

    def test_smart_object_source(self):
        smart = mock.Mock(spec=["filename"], filename="图层 6549.psb")
        rec = descriptor.describe_layer(
            make_layer(smart_object=smart), 0, 0, "")
        self.assertEqual(rec["smart_object_source"], "图层 6549.psb")
        empty = mock.Mock(spec=["filename"], filename="")
        rec = descriptor.describe_layer(
            make_layer(smart_object=empty), 0, 0, "")
        self.assertIsNone(rec["smart_object_source"])

    def test_icc_absent_and_fail_closed_logic_intact(self):
        result = probe_fake(make_psd())
        icc = result["icc_profile"]
        self.assertEqual(set(icc), {"present", "bytes", "sha256", "description"})
        self.assertIs(icc["present"], False)
        self.assertIsNone(icc["bytes"])
        self.assertIsNone(icc["sha256"])
        self.assertIsNone(icc["description"])
        self.assertIsNone(result["icc_source"])
        self.assertEqual(result["fail_closed_reasons"],
                         ["NO_EMBEDDED_COMPOSITE_ORACLE"])
        self.assertEqual(result["status"], "FAIL_CLOSED")
        self.assertFalse(result["ae_import_supported"])
        self.assertEqual(result["structure"]["total_layers"], 0)

    def test_icc_present_from_image_resources(self):
        blob = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        result = probe_fake(make_psd(icc_bytes=blob))
        icc = result["icc_profile"]
        self.assertIs(icc["present"], True)
        self.assertEqual(icc["bytes"], len(blob))
        self.assertEqual(len(icc["sha256"]), 64)
        self.assertEqual(icc["sha256"], hashlib.sha256(blob).hexdigest())
        self.assertIsInstance(icc["description"], str)
        self.assertIn("Resource.ICC_PROFILE", result["icc_source"])


class MaskExportW1Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _mask_with_image(self, image, **kw):
        values = dict(bbox=(2, 2, 6, 6), background_color=0,
                      disabled=False, size=(4, 4),
                      left=2, top=2, right=6, bottom=6)
        values.update(kw)
        mask = make_mask(**values)
        mask.topil = mock.Mock(return_value=image)
        return mask

    def test_export_mask_ok_and_outside_fill_verified(self):
        img = Image.new("L", (10, 8), 0)
        img.paste(128, (2, 2, 6, 6))
        layer = make_layer(mask=self._mask_with_image(img))
        out = os.path.join(self.tmp.name, "ok.png")
        info = mask_export.export_mask(layer, out)
        self.assertIs(info["outside_fill_ok"], True, info)
        self.assertEqual(info["size"], [10, 8])
        self.assertEqual(info["layer_size"], [10, 8])
        self.assertIs(info["size_ok"], True)
        self.assertEqual(info["background_color"], 0)
        self.assertGreater(info["outside_ratio"], 0.5)
        self.assertGreater(info["outside_pixels"], 0)
        self.assertIsNone(info["skipped_reason"])
        self.assertTrue(os.path.isfile(out))
        layer.mask.topil.assert_called_once_with(real=True, layer_sized=True)
        saved = np.asarray(Image.open(out).convert("L"))
        self.assertEqual(int(saved[0, 0]), 0)
        self.assertEqual(int(saved[3, 3]), 128)

    def test_wrong_outside_fill_really_fails(self):
        img = Image.new("L", (10, 8), 255)  # background_color is 0 -> wrong
        layer = make_layer(mask=self._mask_with_image(img))
        info = mask_export.export_mask(
            layer, os.path.join(self.tmp.name, "wrong.png"))
        self.assertIs(info["outside_fill_ok"], False)
        self.assertGreater(info["outside_pixels"], 0)
        self.assertGreater(info["outside_ratio"], 0.0)
        self.assertIs(info["size_ok"], True)

    def test_wrong_size_really_fails(self):
        img = Image.new("L", (9, 8), 0)
        layer = make_layer(mask=self._mask_with_image(img))
        info = mask_export.export_mask(
            layer, os.path.join(self.tmp.name, "small.png"))
        self.assertEqual(info["size"], [9, 8])
        self.assertIs(info["size_ok"], False)
        self.assertIs(info["outside_fill_ok"], False)

    def test_disabled_mask_skipped(self):
        img = Image.new("L", (10, 8), 0)
        mask = self._mask_with_image(img, disabled=True)
        out = os.path.join(self.tmp.name, "disabled.png")
        info = mask_export.export_mask(make_layer(mask=mask), out)
        self.assertEqual(info["skipped_reason"], "MASK_DISABLED")
        self.assertIs(info["outside_fill_ok"], False)
        self.assertIsNone(info["size"])
        mask.topil.assert_not_called()
        self.assertFalse(os.path.exists(out))

    def test_export_all_masks_uses_walk_records_and_layer_objects(self):
        child = make_layer(name="child", bbox=(0, 0, 4, 4),
                           mask=self._mask_with_image(Image.new("L", (4, 4), 0),
                                                      bbox=(0, 0, 4, 4),
                                                      size=(4, 4), left=0, top=0,
                                                      right=4, bottom=4))
        base_group = make_layer(name="G", group=True, bbox=(0, 0, 4, 4))
        group = mock.MagicMock(spec=_LAYER_SPEC + ["__iter__"])
        for key in _LAYER_SPEC:
            setattr(group, key, getattr(base_group, key))
        group.is_group = mock.Mock(return_value=True)
        group.__iter__.side_effect = lambda: iter([child])
        top = make_layer(name="top", mask=None)
        psd = make_psd([group, top])
        with mock.patch.object(descriptor, "open_psd", return_value=psd):
            results = mask_export.export_all_masks("fake.psd", self.tmp.name)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["layer_name"], "child")
        self.assertEqual(results[0]["layer_path"], "/G/child")
        self.assertEqual(results[0]["layer_id"], 1)
        self.assertIs(results[0]["outside_fill_ok"], True)


if __name__ == "__main__":
    unittest.main()
