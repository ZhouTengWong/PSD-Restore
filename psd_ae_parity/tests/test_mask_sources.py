"""Exercise separated mask channels on a second PSD, including duplicate names."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import PixelLayer
from psd_tools.constants import Tag

from psd_ae_parity.rebuild import enhance, compare


class MaskSourcesTest(unittest.TestCase):
    def test_independent_sources_and_alpha_survive_round_trip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = PSDImage.new("RGB", (128, 80), color=0)
            psd = root / "重复.psd"
            for key, pos, gray in [(27, -3, 115), (33, 48, 49)]:
                layer = PixelLayer.frompil(Image.new("RGB", (40, 26), (99, 50, 11)),
                                           source, name="Layer", left=pos, top=2)
                layer.name = "同名"
                layer.tagged_blocks.set_data(Tag.LAYER_ID, key)
                layer.create_mask(Image.new("L", (23, 14), gray), left=pos + 5, top=6)
            source.save(psd)
            original = psd.read_bytes()
            out = root / "new"
            report = enhance.enhance(psd, out)
            self.assertEqual(report["mask_sources"], [27, 33])
            self.assertEqual(psd.read_bytes(), original)
            sidecar = out / "mask_sources.psd"
            donors = PSDImage.open(sidecar)
            self.assertEqual(len(donors), 2)
            for node, donor, gray in zip(PSDImage.open(psd), donors, [115, 49]):
                self.assertEqual(donor.bbox, node.bbox)
                self.assertIsNone(donor.mask)
                self.assertEqual(donor.name, f"PSP_{node.layer_id}")
                self.assertEqual(donor.topil().tobytes(), node.topil().tobytes())
                with Image.open(out / f"matte_{node.layer_id}.png") as m:
                    self.assertEqual(m.size, (40, 26))
                    self.assertEqual(m.getpixel((5, 4))[3], gray)
                    self.assertEqual(m.getpixel((4, 4))[3], node.mask.background_color)
            rows = [s.split("|") for s in (out / "native_plan.txt").read_text("ascii").splitlines()
                    if s.startswith("L|")]
            self.assertEqual([s[9].split(",")[0] for s in rows], ["1", "0"])
            aep = out / "demo.aep"
            aep.touch()
            key = compare._key(psd, aep)
            sidecar.write_bytes(b"new")
            self.assertNotEqual(key, compare._key(psd, aep))
