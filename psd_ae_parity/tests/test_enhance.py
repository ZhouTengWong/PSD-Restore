"""Native import planning tests. No Adobe process or external PSD required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch
from urllib.parse import unquote
import numpy as np
from PIL import Image

from psd_ae_parity.rebuild import enhance
from psd_ae_parity.rebuild.native_patterns import _rectangles


def layer(kind="type", name="图层", layer_id=3):
    return Obj(name=name, layer_id=layer_id, kind=kind, mask=None, visible=True,
               blend_mode=Obj(name="NORMAL"), opacity=255, fill_opacity=255,
               clip_layers=[], clipping=False, has_effects=lambda: False,
               has_vector_mask=lambda: False)


class NativePlanTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "input.psd"
        self.source.write_bytes(b"unchanged")
        self.out = self.root / "trial"

    def plan(self, *nodes):
        psd = Obj(depth=8, color_mode=Obj(name="RGB"), descendants=lambda: iter(nodes))
        with (patch.object(enhance.PSDImage, "open", return_value=psd),
              patch.object(enhance.extract, "extract_document", return_value={"canvas": [60, 80]}),
              patch.object(enhance, "_styles", return_value=[]),
              patch.object(enhance.extract, "extract_text", return_value={
                  "runs": [{"font": "Example-Medium"}], "text": "A | B\r第二行%20"}),
              patch.object(enhance, "SerialHeadless") as host):
            report = enhance.enhance(self.source, self.out)
            host.assert_not_called()
        self.assertEqual(self.source.read_bytes(), b"unchanged")
        self.assertEqual(report["status"], "plan_only")
        self.assertEqual(json.loads((self.out / "result.json").read_text("utf8")), report)
        return report

    def test_plan_only_no_content_bitmaps_and_safe_text_encoding(self):
        self.plan(layer(name="字|幕%"))
        header, row = (self.out / "native_plan.txt").read_text("ascii").splitlines()
        self.assertEqual(header, "V3|60|80")
        self.assertEqual(list(map(unquote, row.split("|"))),
                         ["N", "3", "字|幕%", "type", "0", "", "A | B\r第二行%20", "Example-Medium"])
        self.assertFalse(list(self.out.glob("*.png")))

    def test_placement_report_counts_final_layers_not_conversion_steps(self):
        actions = ["V3 EDIT 10 type A", "V3 DIRECT 10 type A", "V3 PAIR 11 B Font",
                   "V3 EDIT 12 shape C", "V3 WRAP 12 shape linked copies",
                   "V3 OUTLINE 13 D", "V3 DIRECT 13 shape D", "V3 CLIP 14 E", "V3 KEEP 15 F"]
        self.assertEqual(enhance._placement_counts(actions),
                         {"type": 1, "shape": 1, "wrapped": 2, "paired": 1})

    def test_ambiguous_identity_stays_native(self):
        report = self.plan(layer(name="a"), layer(name="b"), layer(name="c", layer_id=4),
                           layer(name="c", layer_id=5), layer(name="old", layer_id=-1))
        self.assertEqual(len(report["retained"]), 5)
        self.assertEqual(report["candidates"], [])

    def test_same_format_ranges_are_accepted_but_mixed_fonts_are_not(self):
        runs = [{"length": 2, "font": "Bold"}, {"length": 1, "font": "Bold"}]
        with (patch.object(enhance, "_styles", return_value=[]),
              patch.object(enhance.extract, "extract_text", return_value={"text": "10s", "runs": runs})):
            row = enhance._candidate(layer(), {}, self.out)[0]
            self.assertEqual(row[-2:], ["10s", "Bold"])
            runs[1]["font"] = "Regular"
            with self.assertRaisesRegex(ValueError, "runs"):
                enhance._candidate(layer(), {}, self.out)

    def test_zero_fill_survives_unsupported_geometry_as_a_separate_correction(self):
        node = layer("shape")
        node.fill_opacity = 0
        node.has_effects = lambda: True
        report = self.plan(node)
        self.assertEqual(len(report["retained"]), 1)
        rows = (self.out / "native_plan.txt").read_text("ascii").splitlines()
        self.assertEqual(rows[1].split("|")[3:], ["0", "255", "1"])
        self.assertTrue(rows[1].startswith("B|3|"))

    def test_existing_output_is_not_reused(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            enhance.enhance(self.source, self.out, allow_ae=True)

    def test_resave_during_planning_stops_before_import(self):
        def changed(path, out):
            path.write_bytes(b"revised during planning")
            return {}
        with (patch.object(enhance, "prepare", side_effect=changed),
              patch.object(enhance, "SerialHeadless") as head):
            with self.assertRaisesRegex(RuntimeError, "源 PSD 已更改"):
                enhance.enhance(self.source, self.out, allow_ae=True)
            head.assert_not_called()

    def test_resave_during_ae_build_never_returns_a_mixed_project(self):
        def changed(template, config, *args):
            Path(config["AEP_OUT"]).touch()
            self.source.write_bytes(b"revised during import")
            return {"done": True, "returncode": 0, "gui_unchanged": True}
        with (patch.object(enhance, "prepare", return_value={}),
              patch.object(enhance, "_TrialHost"), patch.object(enhance, "load_config"),
              patch.object(enhance, "SerialHeadless") as head):
            head.return_value.run.side_effect = changed
            result = enhance.enhance(self.source, self.out, allow_ae=True)
        self.assertEqual(result["status"], "failed")
        self.assertIn("源 PSD 已更改", result["host"]["error"])
        self.assertNotIn("project", result)
        self.assertFalse(list(self.out.glob("*.aep")))

    def test_masked_or_clipped_text_is_not_replaced(self):
        a, b = layer(), layer(name="b", layer_id=4)
        a.mask, b.clipping = object(), True
        self.assertEqual(len(self.plan(a, b)["retained"]), 2)

    def test_cleanup_does_not_stop_another_process(self):
        with patch.object(enhance.AEHeadless, "cleanup") as cleanup:
            enhance._TrialHost.cleanup(None)
            cleanup.assert_not_called()

    def test_repeated_layer_address_uses_the_parent_and_top_first_ordinal(self):
        class Stack(list):
            parent = None
        root = Stack()
        group = Stack()
        group.name, group.parent = "重复组", root
        root.append(group)
        a, b = layer(name="a,|b"), layer(name="a,|b", layer_id=7)
        group.extend([a, b])
        a.parent = b.parent = group
        path = enhance._address(a)
        self.assertEqual(unquote(path[0]), "0,1,重复组")
        self.assertEqual(path[1], "1,2,a%2C%7Cb")
        self.assertEqual(enhance._address(b)[1], "0,2,a%2C%7Cb")

    def test_pixel_matte_preserves_grayscale_background_and_crop(self):
        mask = Obj(disabled=False, has_real=lambda: False, parameters=None,
                   flags=Obj(invert_mask=False), background_color=255,
                   bbox=(-1, 1, 3, 3),
                   topil=lambda *, real: Image.fromarray(
                       np.array([[0, 30, 100, 255], [255, 128, 1, 32]], dtype=np.uint8)))
        path = Path(unquote(enhance._pixel_matte(mask, (3, 3), self.root, 3)))
        self.assertEqual(path, self.root / "matte_3.png")
        with Image.open(path) as matte:
            self.assertEqual(matte.mode, "RGBA")
            np.testing.assert_array_equal(np.asarray(matte.getchannel("A")),
                                          [[255, 255, 255], [30, 100, 255], [128, 1, 32]])
            self.assertEqual(matte.getpixel((1, 1)), (255, 255, 255, 100))
        mask.has_real = lambda: True
        with self.assertRaisesRegex(ValueError, "unsupported mask"):
            enhance._pixel_matte(mask, (3, 3), self.root, 4)

    def test_mask_readback_requires_a_real_consumer(self):
        records = [dict(psd_id=i, kind=kind, status="unknown") for i, kind in enumerate(
            ["group_mask", "group_mask", "vector_mask", "layer_mask", "layer_mask"], 1)]
        enhance.mask_audit.apply_audit(records, [
            "V3 MASK 1 group mask example", "V3 AUDIT 1 101 0 0 0 0",
            "V3 AUDIT 2 102 0 0 702 3", "V3 AUDIT 3 103 2 0 0 0",
            "V3 AUDIT 4 104 2 0 0 0", "V3 AUDIT 5 invalid"])
        self.assertEqual([r["status"] for r in records],
                         ["mismatch", "matched", "matched", "unknown", "unknown"])
        self.assertEqual(records[1]["track_id"], 702)
        self.assertEqual(records[1]["uses"], 3)

    def test_pattern_matte_requires_matching_effect_and_source(self):
        records = [dict(psd_id=i, kind="layer_mask", status="unknown") for i in (1, 2, 3)]
        enhance.mask_audit.apply_audit(records, [
            "V3 MATTEFX 1 701", "V3 AUDIT 1 101 0 0 701 1",
            "V3 MATTEFX 2 700", "V3 AUDIT 2 102 0 0 702 1",
            "V3 MATTEFX 3 703"])
        self.assertEqual(records[0]["method"], "set_matte")
        self.assertEqual(records[1]["method"], "track_matte")
        self.assertEqual(records[2]["status"], "unknown")

    def test_masked_text_references_independent_matte_and_editable_text(self):
        node = layer()
        node.mask = Obj(disabled=False, has_real=lambda: False, parameters=None,
                        flags=Obj(invert_mask=False), background_color=0,
                        bbox=(6, 8, 7, 9), topil=lambda *, real: Image.new("L", (1, 1), 127))
        self.assertEqual(len(self.plan(node)["candidates"]), 1)
        _, row = (self.out / "native_plan.txt").read_text("ascii").splitlines()
        n = list(map(unquote, row.split("|")))
        self.assertEqual(n[-2:], ["A | B\r第二行%20", "Example-Medium"])
        self.assertEqual(Path(n[5]), self.out.resolve() / "matte_3.png")
        self.assertEqual(list(self.out.resolve().glob("*.png")), [Path(n[5])])
        with Image.open(n[5]) as matte:
            self.assertEqual(matte.size, (60, 80))
            alpha = matte.getchannel("A")
            self.assertEqual(alpha.getpixel((6, 8)), 127)
            self.assertEqual(alpha.getpixel((6, 9)), 0)

    def test_pass_through_group_only_distributes_binary_mask(self):
        class Group(Obj):
            def __iter__(self):
                return iter([layer()])

        group = Group(**vars(layer("group", layer_id=8)))
        group.fill_opacity = 128
        group.blend_mode.name = "PASS_THROUGH"
        group.mask = Obj(disabled=False, has_real=lambda: False, parameters=None,
                         flags=Obj(invert_mask=False), background_color=0, bbox=(0, 0, 1, 1),
                         topil=lambda *, real: Image.new("L", (1, 1), 100))
        self.assertIsNone(enhance._group_fill(group, (2, 2), self.root))
        self.assertFalse(list(self.root.glob("*.png")))
        group.mask.topil = lambda *, real: Image.new("L", (1, 1), 255)
        with patch.object(enhance, "_address", return_value=["0,1,group"]):
            row = enhance._group_fill(group, (2, 2), self.root)
        self.assertEqual(row[:3], ["U", 8, 128])
        self.assertTrue(Path(unquote(row[3])).is_file())

    def test_soft_pass_through_mask_is_saved_once_as_coverage(self):
        group = layer("group", layer_id=27)
        group.opacity = 209
        group.blend_mode.name = "PASS_THROUGH"
        group.mask = Obj(disabled=False, has_real=lambda: False, parameters=None,
                         flags=Obj(invert_mask=False), background_color=255, bbox=(1, 0, 3, 1),
                         topil=lambda *, real: Image.frombytes("L", (2, 1), bytes([63, 127])))
        with patch.object(enhance, "_address", return_value=["0,1,group"]):
            row = enhance._pass_through_mask(group, (4, 1), self.root)
        self.assertEqual(row[:3], ["M", 27, enhance._field(group.name)])
        self.assertEqual(row[4:], [209, "0,1,group"])
        with Image.open(unquote(row[3])) as m:
            self.assertEqual(m.getchannel("A").tobytes(), bytes([255, 63, 127, 255]))
        group.blend_mode.name = "NORMAL"
        with patch.object(enhance, "_address", return_value=["0,1,group"]):
            self.assertEqual(enhance._pass_through_mask(group, (4, 1), self.root), row)
        group.blend_mode.name = "SCREEN"
        self.assertIsNone(enhance._pass_through_mask(group, (4, 1), self.root))
        group.mask.parameters = Obj(user_mask_density=153)
        group.mask.background_color = 0
        path = enhance._pixel_matte(group.mask, (4, 1), self.root, 28)
        with Image.open(unquote(path)) as m:
            self.assertEqual(m.getchannel("A").tobytes(), bytes([102, 140, 178, 102]))
        group.has_vector_mask = lambda: True
        self.assertIsNone(enhance._pass_through_mask(group, (4, 1), self.root))

    def test_subpixel_overlay_uses_ink_area_and_preserves_visible_periods(self):
        paint = {"kind": "pattern_overlay", "blend_mode": "overlay", "repeat": [12, 12],
                 "enabled": True, "rectangles": [[2, 2, 8, 8, 255, 255, 255, 255]],
                 "opacity_pct": 90, "scale_pct": 1, "style_scale_pct": 100}
        with patch.object(enhance, "describe_patterns", return_value=[paint]):
            self.assertEqual(enhance._subpixel_overlay(layer()), "1,1,1,40")
            paint["scale_pct"] = 40
            self.assertIsNone(enhance._subpixel_overlay(layer()))

    def test_styles_on_original_group_and_footage_are_independent_of_geometry(self):
        styles = [["S", 8, "dropShadow", i, int(i != 3), "main" if i == 1 else "copy", 0, "blur=2"]
                  for i in range(1, 4)]
        for kind in ("group", "pixel"):
            host = layer(kind, "同名", 8)
            host.has_effects = lambda: True
            host.fill_opacity = 230
            with patch.object(enhance, "_styles", return_value=styles), \
                    patch.object(enhance, "_address", return_value=["1,2,host"]):
                self.assertEqual(enhance._host_styles(host, {}),
                                 [["H", 8, kind, 230, 255, "1,2,host"], *styles])
                host.mask = object()
                self.assertEqual(enhance._host_styles(host, {}), [])
                host.mask = None
                host.has_vector_mask = lambda: True
                self.assertEqual(enhance._host_styles(host, {}), [])

    def test_rotated_band_pattern_requires_full_width_and_opaque_white(self):
        paint = dict(kind="pattern_overlay", enabled=True, blend_mode="colorDodge",
                     align=True, rectangles=[[0, 300, 1, 100, 255, 255, 255, 255],
                                             [0, 600, 1, 100, 255, 255, 255, 255]],
                     repeat=[1, 1000], scale_pct=1, style_scale_pct=100, angle=-35,
                     anchor=[937, -12], opacity_pct=4)
        with patch.object(enhance, "describe_patterns", return_value=[paint]):
            node = layer("shape")
            self.assertEqual(enhance._stripe_pattern(node), ["R", 3, "10,35,937,-12,4,3,1,6,1"])
            paint["rectangles"][0][-1] = 128
            self.assertIsNone(enhance._stripe_pattern(node))
            paint["rectangles"][0][-1] = 255
            paint["repeat"][0] = 2
            self.assertIsNone(enhance._stripe_pattern(node))

    def test_vector_pattern_tile_and_fractional_spacing(self):
        tile = np.zeros((12, 12, 4))
        tile[2:10, 2:10] = 1
        boxes = _rectangles(tile)
        self.assertEqual(boxes, [[2, 2, 8, 8, 255, 255, 255, 255]])
        paint = dict(kind="pattern_overlay", enabled=True, angle=0, blend_mode="colorDodge",
                     rectangles=boxes, repeat=[12, 12], align=True, scale_pct=40,
                     anchor=[937, -12], opacity_pct=69)
        with patch.object(enhance, "describe_patterns", return_value=[paint]):
            self.assertEqual(enhance._tile(layer()), "4.8,20,937,-12,69,0.8,0.8,3.2,3.2")
            paint["angle"] = 35
            self.assertIsNone(enhance._tile(layer()))
        tile[4, 4, 3] = .5
        self.assertIsNone(_rectangles(tile))

    def test_clipped_pattern_survives_duplicate_layer_names(self):
        # A clipped layer can share its name with a copy outside the group;
        # its layer id, not its name, decides whether the pattern is rebuilt.
        base = layer("group", "组 4328", 10)
        top = layer("shape", "空白圖片副本 2", 11)
        top.clipping = True
        base.clip_layers = [top]
        twin = layer("shape", "空白圖片副本 2", 12)
        shape = {"supported": True, "fill": {"color": [.5, .5, .5], "opacity": 100}}
        with (patch.object(enhance, "_tile", return_value="4.8,20,937,-12,69,0.8,0.8,3.2,3.2"),
              patch.object(enhance, "describe_shape", return_value=shape),
              patch.object(enhance, "_shape_fields", return_value=list("123456")),
              patch.object(enhance, "_address", return_value=["0,1,base"])):
            self.plan(base, top, twin)
        rows = (self.out / "native_plan.txt").read_text("ascii").splitlines()
        tiles = [r.split("|") for r in rows if r.startswith("T|")]
        self.assertEqual(len(tiles), 1)
        self.assertEqual(tiles[0][1], "11")
        self.assertEqual(tiles[0][12], "4.8,20,937,-12,69,0.8,0.8,3.2,3.2")
        self.assertEqual(tiles[0][13:], ["0,1,base"])

    def test_clipped_group_correction_is_editable_and_scoped(self):
        group = layer("group", "文字", 1)
        hue = layer("huesaturation", "色相/饱和度", 2)
        hue.clipping, group.clip_layers = True, [hue]
        values = {"parsed": True, "master": {"hue": -153, "saturation": -27, "lightness": 0},
                  "colorize": False, "ranges": [{"hsl": [0, 0, 0]}]}
        with patch.object(enhance.extract, "extract_adjustment", return_value=values):
            self.plan(group, hue)
            record = (self.out / "native_plan.txt").read_text("ascii").splitlines()[1]
            self.assertEqual(list(map(unquote, record.split("|"))),
                             ["G", "2", hue.name, group.name, "ADBE HUE SATURATION", "3=-153;4=-27;5=0"])
            values["ranges"][0]["hsl"][1] = 9
            with self.assertRaisesRegex(ValueError, "selective"):
                enhance._group_adjustment(group, hue)
            hue.mask = Obj(width=1, height=1)
            with self.assertRaisesRegex(ValueError, "masked"):
                enhance._group_adjustment(group, hue)
            group.clip_layers.append(layer())
            with self.assertRaisesRegex(ValueError, "stack"):
                enhance._group_adjustment(group, hue)


if __name__ == "__main__":
    unittest.main()
