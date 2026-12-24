"""On-demand panel comparison must be cheap on a hit and tied to one result."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from PIL import Image

from psd_ae_parity.rebuild import compare


class CompareWorkerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.psd = base / "地图 #1.psd"
        self.aep = base / "地图 #1_V3.aep"
        self.psd.write_bytes(b"psd")
        self.aep.write_bytes(b"aep")
        self.out = base / "comparison"
        (base / "result.json").write_text(json.dumps({
            "status": "saved", "source": str(self.psd), "project": str(self.aep),
            "source_stamp": compare._stamp(self.psd),
        }), encoding="utf8")

    def fake_preview(self, source, frame, output):
        self.assertEqual(source, self.psd)
        for part in ("ae", "psd", "overview", "0-ae", "0-psd", "0-diff"):
            (output / (part + ".png")).write_bytes(b"preview")
        return {"regions": [{}], "changed": 1}

    def run_check(self, events=None):
        return compare.compare(self.psd, self.aep, (events if events is not None else []).append)

    def test_repeat_does_not_open_ae_or_parse_source_pixels(self):
        events = []
        with patch.object(compare, "_render") as render, patch.object(
                compare, "_preview", self.fake_preview):
            first = self.run_check(events)
            self.assertFalse(first["cached"])
            self.assertIn("file:", first["url"])
            self.assertTrue(self.run_check(events)["cached"])
            self.assertEqual(events, ["render", "compare"])
            self.assertEqual(render.call_count, 1)
            next(self.out.rglob("0-psd.png")).unlink()
            self.assertFalse(self.run_check()["cached"])
            (self.aep.parent / "matte_4.png").write_bytes(b"changed mask")
            self.assertFalse(self.run_check()["cached"])
            self.aep.write_bytes(b"changed project")
            self.assertFalse(self.run_check()["cached"])
            self.assertEqual(render.call_count, 4)
        self.assertFalse(list(self.out.glob("frame-*")))

    def test_changed_psd_is_rejected_before_render(self):
        self.psd.write_bytes(b"changed source")
        with patch.object(compare, "_render") as render, self.assertRaisesRegex(ValueError, "改动"):
            self.run_check()
        render.assert_not_called()

    def test_mid_render_changes_cannot_publish_stale_results(self):
        def render(aep, stem, folder):
            self.assertEqual(stem, self.psd.stem)
            aep.write_bytes(b"changed project")
            return folder / "frame.tif"

        with patch.object(compare, "_render", render), patch.object(
                compare, "_preview", self.fake_preview), self.assertRaisesRegex(ValueError, "改动"):
            self.run_check()
        self.assertFalse(list(self.out.iterdir()))

    def test_failure_leaves_no_partial_preview(self):
        with patch.object(compare, "_render", side_effect=RuntimeError("failure")), \
                self.assertRaisesRegex(RuntimeError, "failure"):
            self.run_check()
        self.assertFalse(list(self.out.iterdir()))


    def test_build_preview_reused_and_invalidated_without_retaining_tiff(self):
        def host(options):
            work = Path(unquote(options["AB_DIR"]))
            self.assertTrue(Path(unquote(options["AB_SCRIPT"])).is_file())
            Image.new("RGBX", (4, 6)).save(work / "compare_frame_00000.tif")
            (work / "compare_render.log").write_text("COMP 1 4x6\nDONE\n")
            return {"done": True}

        with patch.object(compare, "_preview", self.fake_preview), patch.object(compare, "_render") as render:
            result, ready = compare.prepare_during_build(self.psd, self.aep, host)
            self.assertTrue(ready and result["done"])
            self.assertFalse(list(self.aep.parent.glob("ab-*")))
            self.assertTrue(self.run_check()["cached"])
            render.assert_not_called()
            (self.aep.parent / "matte_21.png").write_bytes(b"edited")
            self.assertFalse(self.run_check()["cached"])
            render.assert_called_once()

    def test_bad_optional_frame_preserves_build_and_does_not_publish(self):
        def host(options):
            work = Path(unquote(options["AB_DIR"]))
            (work / "compare_render.log").write_text("COMP 1 4x6\nDONE\n")
            return {"done": True}

        result, ready = compare.prepare_during_build(self.psd, self.aep, host)
        self.assertTrue(result["done"])
        self.assertFalse(ready or self.out.exists())
        self.assertFalse(list(self.aep.parent.glob("ab-*")))

    def test_build_exception_propagates_without_waiting_for_missing_frame(self):
        def fail(options):
            raise RuntimeError("host failed")

        with self.assertRaisesRegex(RuntimeError, "host failed"):
            compare.prepare_during_build(self.psd, self.aep, fail)
        self.assertFalse(list(self.aep.parent.glob("ab-*")))
