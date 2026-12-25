"""Rebuild clipping regression tests, including a real embedded PSD.

The pre-fix psd2ae_build.jsx.bak snapshot was not distributed with the
adaptation package, so only the shipped build script is checked.
"""
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer

from psd_ae_parity.rebuild.plan import _Planner


class ClipStackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = _Planner({"document": {"canvas": [80, 60]}}, tmp.name,
                             tmp.name, "layer_style", "first_on_top", True, None)
        self.main = self.plan.new_comp("main", 80, 60, 0, 0)

    def test_embedded_group_is_clipping_base_even_when_hidden(self):
        doc = PSDImage.new("RGB", (10, 8))
        group = Group.new(doc, "hidden")
        img = Image.new("RGB", (6, 4), "red")
        PixelLayer.frompil(img, group, name="child")
        group.visible = False
        clipped = PixelLayer.frompil(img, doc, name="paint")
        clipped.clipping = True
        clipped.create_mask(Image.new("L", (2, 2), 123), left=3, top=4)
        PixelLayer.frompil(img, doc, name="next")
        doc.save(self.root / "embedded.psd")
        p = self.plan
        p.include = {77}
        sid, size = p.smart_comp({"file": "embedded.psd"}, self.main, 0)
        self.assertEqual(size, (10, 8), p.notes)
        self.assertEqual((p.W, p.H, p.include), (80, 60, {77}))
        wrapper, neighbour = p.rows[sid]
        self.assertEqual(wrapper[5:7], ["5", "4"])
        self.assertEqual((wrapper[9], neighbour[9]), ("0", "1"))
        base, paint = p.rows[int(wrapper[10])]
        self.assertEqual((base[9], base[13], paint[9], paint[13]), ("1", "0", "1", "1"))
        from urllib.parse import unquote
        with Image.open(unquote(paint[11])) as matte:
            self.assertEqual(matte.size, size)
            self.assertEqual(matte.getpixel((3, 4))[3], 123)
        self.assertEqual(p.rows[int(base[10])][0][9], "0")
        self.assertEqual(p.smart_comp({"file": "embedded.psd"}, self.main, 0)[0], sid)

    def test_mixed_clip_stack_preserves_order_and_own_mattes(self):
        Image.new("L", (80, 60), 128).save(self.root / "mask.png")
        Image.new("RGBA", (80, 60)).save(self.root / "paint.png")
        nodes = [dict(id=i, name=str(i), opacity=255, blend_mode="normal",
                      kind="pixel", pixels={"file": "paint.png"}, clipping=i != 1,
                      effective_visible=i != 4) for i in range(1, 5)]
        for node in nodes[1:3]:
            node["mask"] = dict(has_pixel_mask=True, file="mask.png")
        nodes[2]["adjustment"] = dict(type="brightnesscontrast", parsed=True,
                                      brightness=5, contrast=2)
        p = self.plan
        p.walk(nodes, self.main, 0)
        rows = [r.split("|") for r in p.finish(None) if r.startswith("L|2|")]
        self.assertEqual([(r[3], r[9], bool(r[11]), r[12], r[13]) for r in rows], [
            ("4", "0", False, "footage", "1"),
            ("3", "1", True, "adjustment", "0"),
            ("2", "1", True, "footage", "1"),
            ("1", "1", False, "footage", "0")])
        self.assertNotEqual(rows[1][11], rows[2][11])

    def test_smart_mask_uses_document_center_in_build_script(self):
        folder = Path(__file__).resolve().parents[1] / "jsx"
        for ext in ("jsx",):
            source = (folder / ("psd2ae_build." + ext)).read_text("utf8")
            self.assertIn('kind === "precomp" && r[14] ?', source)
            self.assertIn("[comp.width / 2, comp.height / 2] :", source)
            self.assertIn('setProp(matteLayer, "ADBE Position", mattePos)', source)
