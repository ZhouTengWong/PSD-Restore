"""Depth contracts without an Adobe host."""
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

from PIL import Image, ImageCms
from psd_ae_parity import gui_adapter, gui_worker
from psd_ae_parity.rebuild import enhance, pipeline, extract, plan, compare_preview
from psd_ae_parity.tests.test_rebuild_cli import FakeHead, fake_extract, fake_make_plan

ROOT = Path(__file__).resolve().parents[1]
READS = "0s | BPC actual=16\n1s | BPC before_save=16\n"


class DepthTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.psd = self.root / "source.psd"
        self.psd.write_bytes(b"test")

    def test_reject_depth_or_mode(self):
        for depth, mode in [(32, "RGB"), (16, "CMYK")]:
            source = Obj(depth=depth, color_mode=Obj(name=mode))
            with patch.object(enhance.PSDImage, "open", return_value=source):
                with self.assertRaisesRegex(ValueError, "8 位或 16 位"):
                    enhance.prepare(self.psd, self.root)

    def test_enhance_config_and_readback(self):
        for i, (depth, logs, ok) in enumerate([(8, "", True), (16, READS, True),
                                                (16, READS.replace("save=16", "save=8"), False)]):
            source = Obj(depth=depth, color_mode=Obj(name="RGB"), descendants=lambda: iter([]))
            head = FakeHead(log_text=logs)
            with (patch.object(enhance.PSDImage, "open", return_value=source),
                  patch.object(extract, "extract_document", return_value={"canvas": [1, 1]}),
                  patch.object(enhance, "SerialHeadless", return_value=head),
                  patch.object(enhance, "_TrialHost")):
                rep = enhance.enhance(self.psd, self.root / str(i), allow_ae=True)
            self.assertEqual(rep["status"] == "saved", ok)
            self.assertEqual(head.calls[0][1].get("BPC"), 16 if depth == 16 else None)
            self.assertEqual(rep.get("project_bpc"), 16 if depth == 16 and ok else None)

    def test_rebuild_main_document_only(self):
        for i, (depth, logs, ok) in enumerate([(8, "", True), (16, READS, True), (16, "", False)]):
            head = FakeHead(log_text=logs)

            def scene(*args):
                return dict(fake_extract(*args), document=dict(color_mode="RGB", depth=depth),
                            layers=[dict(depth=24-depth)])

            with patch.object(extract, "extract", scene), patch.object(plan, "make_plan", fake_make_plan):
                rep = pipeline.run_rebuild(str(self.psd), str(self.root / str(i)), {"env": {}},
                                           allow_ae=True, skip_render=True, headless_factory=lambda *_: head)
            self.assertEqual(bool(rep["final_aep"]), ok)
            self.assertEqual(head.calls[0][1].get("BPC"), 16 if depth == 16 else None)
            self.assertEqual(rep.get("raster_asset_bpc"), 8 if depth == 16 else None)

    def test_jsx_order(self):
        js = (ROOT / "jsx/psd2ae_build.jsx").read_text("ascii")
        self.assertLess(js.index('checkDepth("actual")'), js.index('if (cfg("MODE")'))
        self.assertEqual(js.count('if (cfg("BPC") === "16") { checkDepth("before_save"); }'), 2)
        self.assertEqual(js.count('app.project.bitsPerChannel = '), 1)

    def test_preview_untagged_frame(self):
        frame = self.root / "frame.tif"
        image = Image.new("RGB", (40, 40))
        image.save(frame)
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        source = Obj(has_preview=lambda: True, color_mode=Obj(name="RGB"),
                     image_resources=Obj(get_data=lambda _: profile),
                     topil=lambda **kw: image, depth=16)
        with patch.object(compare_preview.PSDImage, "open", return_value=source):
            result = compare_preview.make_preview(self.psd, frame, self.root)
            self.assertIn("sRGB", result["profile_note"])
            source.depth = 8
            with self.assertRaisesRegex(ValueError, "ICC"):
                compare_preview.make_preview(self.psd, frame, self.root)
            source.depth = 16
            image.save(frame, icc_profile=b"different")
            with self.assertRaisesRegex(ValueError, "ICC"):
                compare_preview.make_preview(self.psd, frame, self.root)

    def test_result_notice(self):
        data = dict(verdict="REBUILT", final_aep="done.aep", structure=dict(comps=2, layers=3))
        for depth in (8, 16):
            if depth == 16:
                data.update(source_depth=16, requested_bpc=16, project_bpc=16,
                            precision_mode="raster_8bit", raster_asset_bpc=8)
            view = gui_adapter.GuiAdapter._aggregate_rebuild(
                None, data, lambda verdict, lamp, **kwargs: dict(lamp=lamp, **kwargs), "")
            state = gui_worker.StateMirror(str(self.root / "state.txt"))
            state.put_nowait(dict(type="done", view=view))
            self.assertEqual(state.state["FINISHED"], "1")
            self.assertEqual(state.state["LAMP"], "green")
            self.assertEqual(state.state["PROJECT_BPC"], "16" if depth == 16 else "")
            self.assertEqual("PNG 素材 8 位" in state.state["STRUCTURE"], depth == 16)

    @unittest.skipUnless(shutil.which("node"), "node required")
    def test_cep_and_jsx(self):
        run = subprocess.run(["node", str(ROOT / "tests/depth_panel.js")],
                             text=True, capture_output=True, encoding="utf8")
        self.assertEqual(run.returncode, 0, run.stderr)

