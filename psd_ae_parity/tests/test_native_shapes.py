import unittest
from types import SimpleNamespace

from psd_tools.api.shape import VectorMask
from psd_tools.constants import Tag
from psd_tools.psd.descriptor import Bool, Descriptor, Double, Enumerated, List, UnitFloat
from psd_tools.psd.vector import (
    ClosedKnotLinked, ClosedPath, InitialFillRule, OpenKnotLinked, OpenPath,
    Path, VectorMaskSetting, VectorStrokeContentSetting,
)
from psd_tools.terminology import Unit

from psd_ae_parity.rebuild.native_shapes import describe_shape


def color():
    return Descriptor({b"Rd  ": Double(255), b"Grn ": Double(127.5), b"Bl  ": Double(0)},
                      classID=b"RGBC")


def stroke_style(fill=True, stroke=True):
    return Descriptor({
        b"fillEnabled": Bool(fill),
        b"strokeEnabled": Bool(stroke),
        b"strokeStyleLineAlignment": Enumerated(enum=b"strokeStyleAlignCenter"),
        b"strokeStyleBlendMode": Enumerated(enum=b"normal"),
        b"strokeStyleLineDashSet": List([]),
        b"strokeStyleStrokeAdjust": Bool(False),
        b"strokeStyleContent": Descriptor({b"Clr ": color()}, classID=b"solidColorLayer"),
        b"strokeStyleLineWidth": UnitFloat(2, unit=Unit.Pixels),
        b"strokeStyleOpacity": UnitFloat(42, unit=Unit.Percent),
        b"strokeStyleLineCapType": Enumerated(enum=b"strokeStyleRoundCap"),
        b"strokeStyleLineJoinType": Enumerated(enum=b"strokeStyleBevelJoin"),
        b"strokeStyleMiterLimit": Double(100),
    })


def make_path(closed=True, operation=1):
    knot = ClosedKnotLinked if closed else OpenKnotLinked
    path = ClosedPath if closed else OpenPath
    return path([
        knot(preceding=(0.125, 0.125), anchor=(0.25, 0.25), leaving=(0.375, 0.5)),
        knot(preceding=(0.375, 0.875), anchor=(0.5, 1.125), leaving=(0.625, 1.25)),
        knot(preceding=(0.625, 0.75), anchor=(0.75, 0.75), leaving=(0.875, 0.75)),
    ], operation=operation)


class TaggedBlocks(dict):
    get_data = dict.get


def shape(*paths, closed=True, initial_fill=0, flags=0):
    mask = VectorMask(VectorMaskSetting(
        flags=flags, path=Path([InitialFillRule(initial_fill), *(paths or (make_path(closed),))]),
    ))
    return SimpleNamespace(kind="shape", vector_mask=mask, mask=None, tagged_blocks=TaggedBlocks({
        Tag.VECTOR_STROKE_CONTENT_DATA: VectorStrokeContentSetting({b"Clr ": color()}, key=b"SoCo"),
        Tag.VECTOR_STROKE_DATA: stroke_style(),
    }))


class NativeShapeTests(unittest.TestCase):
    def test_feathered_solid_fill_requires_a_vector_cache(self):
        layer = shape()
        layer.tagged_blocks[Tag.VECTOR_STROKE_DATA] = stroke_style(stroke=False)
        layer.mask = SimpleNamespace(parameters=SimpleNamespace(vector_mask_feather=4.9),
                                     flags=SimpleNamespace(user_mask_from_render=True),
                                     has_real=lambda: False, disabled=False)
        result = describe_shape(layer, 200, 80)
        self.assertEqual(result["fill"]["feather"], 4.9)
        layer.mask.has_real = lambda: True
        self.assertFalse(describe_shape(layer, 200, 80)["supported"])

    def test_dashed_stroke_keeps_zero_fill_separate_from_feather(self):
        layer = shape()
        layer.fill_opacity = 0
        style = layer.tagged_blocks[Tag.VECTOR_STROKE_DATA]
        style[b"strokeStyleLineDashSet"] = List([Double(1.75), Double(1.49)])
        layer.mask = SimpleNamespace(parameters=SimpleNamespace(vector_mask_feather=4.4),
                                     flags=SimpleNamespace(user_mask_from_render=True),
                                     has_real=lambda: False, disabled=False)
        result = describe_shape(layer, 200, 80)
        self.assertTrue(result["supported"], result["reason"])
        self.assertEqual(result["fill"]["opacity"], 0)
        self.assertEqual(result["stroke"]["dashes"], [3.5, 2.98])
        self.assertEqual(result["stroke"]["feather"], 4.4)
        layer.mask.flags.user_mask_from_render = False
        self.assertFalse(describe_shape(layer, 200, 80)["supported"])
        layer.mask = None
        style[b"strokeStyleLineDashOffset"] = Double(2)
        self.assertFalse(describe_shape(layer, 200, 80)["supported"])

    def test_document_pixels_relative_tangents_and_solid_paint(self):
        layer = shape()
        # The caller retains any independent pixel mask.
        layer.mask = SimpleNamespace(parameters=SimpleNamespace(user_mask_density=40))
        result = describe_shape(layer, 200, 80)
        self.assertEqual(result, {
            "supported": True, "reason": "", "closed": True,
            "vertices": [[50, 20], [225, 40], [150, 60]],
            "inTangents": [[-25, -10], [-50, -10], [0, -10]],
            "outTangents": [[50, 10], [25, 10], [0, 10]],
            "fill": {"color": [1, 0.5, 0], "opacity": 100},
            "stroke": {"color": [1, 0.5, 0], "width": 2, "opacity": 42,
                       "join": 3, "cap": 2, "miter": 100},
        })

    def test_stroke_only_open_path_and_points_to_pixels(self):
        layer = shape(closed=False)
        style = layer.tagged_blocks[Tag.VECTOR_STROKE_DATA]
        style[b"fillEnabled"] = Bool(False)
        style[b"strokeStyleLineWidth"] = UnitFloat(1.5, unit=Unit.Points)
        style[b"strokeStyleResolution"] = Double(144)
        style[b"strokeStyleLineCapType"] = Enumerated(enum=b"strokeStyleSquareCap")
        style[b"strokeStyleLineJoinType"] = Enumerated(enum=b"strokeStyleRoundJoin")
        result = describe_shape(layer, 200, 80)
        self.assertTrue(result["supported"], result["reason"])
        self.assertIsNone(result["fill"])
        self.assertFalse(result["closed"])
        self.assertEqual(result["stroke"]["width"], 3)
        self.assertEqual(result["stroke"]["cap"], 3)
        self.assertEqual(result["stroke"]["join"], 2)

    def test_legacy_solid_fill_only(self):
        layer = shape()
        layer.tagged_blocks = TaggedBlocks({
            Tag.SOLID_COLOR_SHEET_SETTING: Descriptor({b"Clr ": color()}),
        })
        result = describe_shape(layer, 200, 80)
        self.assertTrue(result["supported"], result["reason"])
        self.assertEqual(result["fill"], {"color": [1, 0.5, 0], "opacity": 100})
        self.assertIsNone(result["stroke"])

    def test_disabled_stroke_with_unsupported_values_does_not_block_fill(self):
        layer = shape()
        layer.tagged_blocks[Tag.VECTOR_STROKE_DATA] = stroke_style(stroke=False)
        style = layer.tagged_blocks[Tag.VECTOR_STROKE_DATA]
        del style[b"strokeStyleLineAlignment"]
        result = describe_shape(layer, 200, 80)
        self.assertTrue(result["supported"], result["reason"])
        self.assertIsNone(result["stroke"])

    def test_compound_components_keep_contours_and_boolean_order(self):
        layer = shape(*(make_path(operation=operation) for operation in (1, -1, 2, -1, 1)))
        result = describe_shape(layer, 200, 80)
        self.assertTrue(result["supported"], result["reason"])
        self.assertEqual([c["operation"] for c in result["components"]], [1, 2, 1])
        self.assertEqual([len(c["paths"]) for c in result["components"]], [2, 2, 1])
        self.assertEqual(result["components"][1]["paths"][1], {
            "closed": True, "vertices": [[50, 20], [225, 40], [150, 60]],
            "inTangents": [[-25, -10], [-50, -10], [0, -10]],
            "outTangents": [[50, 10], [25, 10], [0, 10]],
        })
        self.assertEqual(result["vertices"], [])
        self.assertIsNotNone(result["fill"])
        self.assertIsNotNone(result["stroke"])

    def test_compound_open_paths_can_share_stroke(self):
        layer = shape(make_path(closed=False), make_path(closed=False))
        layer.tagged_blocks[Tag.VECTOR_STROKE_DATA][b"fillEnabled"] = Bool(False)
        result = describe_shape(layer, 200, 80)
        self.assertTrue(result["supported"], result["reason"])
        self.assertEqual([c["operation"] for c in result["components"]], [1, 1])
        self.assertEqual([c["paths"][0]["closed"] for c in result["components"]], [False, False])
        self.assertIsNone(result["fill"])
        self.assertIsNotNone(result["stroke"])

    def test_unsupported_geometry_returns_no_partial_payload(self):
        feathered = shape()
        feathered.mask = SimpleNamespace(parameters=SimpleNamespace(vector_mask_feather=2))
        stroke_only_subtraction = shape(make_path(), make_path(operation=2))
        stroke_only_subtraction.tagged_blocks[Tag.VECTOR_STROKE_DATA][b"fillEnabled"] = Bool(False)
        cases = ((shape(make_path(operation=-1), make_path()), "merged contour"),
                 (shape(make_path(operation=2)), "Boolean"),
                 (shape(make_path(), make_path(operation=3)), "Boolean"),
                 (stroke_only_subtraction, "Boolean"),
                 (shape(make_path(), make_path(closed=False)), "open path"),
                 (shape(initial_fill=1), "inverted"),
                 (shape(flags=4), "disabled"),
                 (shape(closed=False), "open path"),
                 (feathered, "feather"))
        for layer, reason in cases:
            with self.subTest(reason=reason):
                result = describe_shape(layer, 200, 80)
                self.assertFalse(result["supported"])
                self.assertIn(reason, result["reason"])
                self.assertEqual(result["vertices"], [])
                self.assertNotIn("components", result)
                self.assertIsNone(result["fill"])
                self.assertIsNone(result["stroke"])

    def test_unsupported_strokes_are_not_approximated(self):
        cases = ((b"strokeStyleLineAlignment", Enumerated(enum=b"strokeStyleAlignInside"), "center"),
                 (b"strokeStyleLineDashSet", List([Double(2)]), "dashed"),
                 (b"strokeStyleBlendMode", Enumerated(enum=b"multiply"), "blend mode"),
                 (b"strokeStyleStrokeAdjust", Bool(True), "pixel adjustment"),
                 (b"strokeStyleLineWidth", UnitFloat(2, unit=Unit.Percent), "width unit"),
                 (b"strokeStyleOpacity", UnitFloat(101, unit=Unit.Percent), "opacity"),
                 (b"strokeStyleLineJoinType", Enumerated(enum=b"unknown"), "cap or join"),
                 (b"strokeStyleContent", Descriptor({b"Clr ": color()}, classID=b"gradientLayer"), "solid"))
        for field, value, reason in cases:
            with self.subTest(field=field):
                layer = shape()
                layer.tagged_blocks[Tag.VECTOR_STROKE_DATA][field] = value
                result = describe_shape(layer, 200, 80)
                self.assertFalse(result["supported"])
                self.assertIn(reason, result["reason"])

    def test_non_solid_fill_and_missing_paint_are_rejected(self):
        layer = shape()
        layer.tagged_blocks[Tag.VECTOR_STROKE_CONTENT_DATA].key = b"GdFl"
        result = describe_shape(layer, 200, 80)
        self.assertFalse(result["supported"])
        self.assertIn("not solid", result["reason"])
        layer.tagged_blocks[Tag.VECTOR_STROKE_DATA] = stroke_style(fill=False, stroke=False)
        result = describe_shape(layer, 200, 80)
        self.assertFalse(result["supported"])
        self.assertIn("no enabled paint", result["reason"])


if __name__ == "__main__":
    unittest.main()
