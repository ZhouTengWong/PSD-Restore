# -*- coding: utf-8 -*-
"""W5: CLI `rebuild` entry (panel default) - arguments, defaults, failure paths.

Offline: extract / make_plan are patched where needed and AE is replaced by a fake
headless session, so no Adobe process is ever launched by these tests.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(os.path.dirname(HERE))
if PARENT not in sys.path:
    sys.path.insert(0, PARENT)

from psd_ae_parity import gui_adapter as ga  # noqa: E402
from psd_ae_parity import gui_worker  # noqa: E402
from psd_ae_parity import psd_ae_parity as cli  # noqa: E402
from psd_ae_parity.rebuild import pipeline  # noqa: E402
from psd_ae_parity.rebuild import extract as rb_extract  # noqa: E402
from psd_ae_parity.rebuild import plan as rb_plan  # noqa: E402


def fake_extract(psd, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    scene = {"summary": {"layers": 1}, "problems": [], "layers": []}
    with open(os.path.join(out_dir, "scene.json"), "w", encoding="utf-8") as fh:
        json.dump(scene, fh)
    return scene


CALLS = {}


def fake_make_plan(scene_path, out_dir, **kw):
    CALLS["make_plan"] = kw
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "build_plan.txt")
    with open(path, "w", encoding="ascii") as fh:
        fh.write("C|1|root|8|8|0|0\n")
    return {"plan_path": path, "root_comp": "root", "comps": 3, "layers": 7,
            "counts": {"L": 7}, "passthrough_decisions": [
                {"id": 5, "name": "g", "mode": "distribute", "reason": "r"}]}


class FakeHead:
    """Stands in for SerialHeadless(AEHeadless). Never starts any process."""

    def __init__(self, build_ok=True, render_ok=True, gui_unchanged=True,
                 log_text="DONE\n"):
        self.build_ok, self.render_ok = build_ok, render_ok
        self.gui_unchanged, self.log_text = gui_unchanged, log_text
        self.calls, self.purged = [], 0

    def run(self, template, values, tag, log_path=None):
        self.calls.append((template, dict(values)))
        if template == "psd2ae_build.jsx" and self.build_ok:
            with open(values["AEP_OUT"], "wb") as fh:
                fh.write(b"aep")
        if template == "render_frame.jsx" and self.render_ok:
            Image.new("RGBA", (8, 8), (10, 20, 30, 255)).save(
                values["OUTBASE"] + "_00000.png")
        ok = self.build_ok if template == "psd2ae_build.jsx" else self.render_ok
        return {"returncode": 0, "done": ok, "isolation_abort": False,
                "gui_unchanged": self.gui_unchanged, "missing_pids": [],
                "log_text": self.log_text if template == "psd2ae_build.jsx" else
                ("DONE\n" if ok else "")}

    def purge_temp(self):
        self.purged += 1
        return 0


def _cfg(afterfx=""):
    return {"env": {"afterfx_path": afterfx}}


class RebuildArgsTest(unittest.TestCase):
    def test_defaults(self):
        args = cli.build_parser().parse_args(["rebuild", "--psd", "a.psd", "--out", "o"])
        self.assertIs(args.func, cli.cmd_rebuild)
        self.assertEqual(args.passthrough, "auto")
        self.assertFalse(args.allow_ae)
        self.assertFalse(args.skip_render)
        self.assertEqual(pipeline.DEFAULT_PASSTHROUGH, "auto")

    def test_all_strategies_accepted(self):
        for mode in ("auto", "isolate", "collapse", "distribute"):
            args = cli.build_parser().parse_args(
                ["rebuild", "--psd", "a", "--out", "o", "--passthrough", mode,
                 "--allow-ae", "--skip-render"])
            self.assertEqual(args.passthrough, mode)
            self.assertTrue(args.allow_ae and args.skip_render)

    def test_bad_arguments_exit(self):
        bad = (["rebuild", "--out", "o"], ["rebuild", "--psd", "a"],
               ["rebuild", "--psd", "a", "--out", "o", "--passthrough", "nope"])
        for argv in bad:
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit, msg=argv):
                    cli.build_parser().parse_args(argv)

    def test_pipeline_rejects_bad_strategy(self):
        with self.assertRaises(ValueError):
            pipeline.run_rebuild("x.psd", "o", _cfg(), passthrough="nope")


class RebuildPipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="psp_w5_")
        self.psd = os.path.join(self.tmp, "fake.psd")
        with open(self.psd, "wb") as fh:
            fh.write(b"not a psd")   # composite export fails -> non-fatal
        self.out = os.path.join(self.tmp, "out")
        CALLS.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _main(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(argv)
        return rc, json.loads(buf.getvalue())

    def _stored(self, rep):
        with open(rep["report"], encoding="utf-8") as fh:
            return json.load(fh)

    def test_missing_psd_cli(self):
        rc, out = self._main(["rebuild", "--psd", os.path.join(self.tmp, "nope.psd"),
                              "--out", self.out])
        self.assertEqual(rc, 2)
        self.assertEqual(out["verdict"], "PSD_NOT_FOUND")
        self.assertIn("nope.psd", out["error"])
        self.assertTrue(os.path.isfile(out["report"]))

    def test_plan_only_without_allow_ae_cli(self):
        with mock.patch.object(rb_extract, "extract", fake_extract), \
                mock.patch.object(rb_plan, "make_plan", fake_make_plan), \
                mock.patch.object(pipeline, "default_headless_factory",
                                  side_effect=AssertionError("AE launched")):
            rc, out = self._main(["rebuild", "--psd", self.psd, "--out", self.out])
        self.assertEqual(rc, 0)
        self.assertEqual(out["verdict"], "REBUILD_PLAN_ONLY__AE_NOT_ALLOWED")
        self.assertEqual(CALLS["make_plan"]["passthrough"], "auto")
        self.assertEqual(out["structure"]["comps"], 3)
        self.assertNotIn("final_aep", out)

    def test_strategy_is_forwarded(self):
        with mock.patch.object(rb_extract, "extract", fake_extract), \
                mock.patch.object(rb_plan, "make_plan", fake_make_plan):
            rep = pipeline.run_rebuild(self.psd, self.out, _cfg(), passthrough="isolate")
        self.assertEqual(CALLS["make_plan"]["passthrough"], "isolate")
        self.assertEqual(rep["passthrough"], "isolate")

    def test_extract_failure_is_reported_with_log(self):
        def boom(psd, out):
            raise RuntimeError("bad layer record")
        with mock.patch.object(rb_extract, "extract", boom):
            rep = pipeline.run_rebuild(self.psd, self.out, _cfg(), allow_ae=True,
                                       headless_factory=lambda c, r: FakeHead())
        self.assertEqual(rep["verdict"], "EXTRACT_FAILED")
        self.assertEqual(rep["exit_code"], 3)
        self.assertIn("bad layer record", rep["error"])
        with open(rep["log"], encoding="utf-8") as fh:
            self.assertIn("bad layer record", fh.read())
        self.assertEqual(self._stored(rep)["verdict"], "EXTRACT_FAILED")

    def test_plan_failure_is_reported(self):
        def boom(*a, **k):
            raise ValueError("plan exploded")
        with mock.patch.object(rb_extract, "extract", fake_extract), \
                mock.patch.object(rb_plan, "make_plan", boom):
            rep = pipeline.run_rebuild(self.psd, self.out, _cfg(), allow_ae=True,
                                       headless_factory=lambda c, r: FakeHead())
        self.assertEqual(rep["verdict"], "PLAN_FAILED")
        self.assertEqual(rep["exit_code"], 3)
        self.assertTrue(os.path.isfile(rep["log"]))

    def test_ae_not_found(self):
        with mock.patch.object(rb_extract, "extract", fake_extract), \
                mock.patch.object(rb_plan, "make_plan", fake_make_plan):
            rep = pipeline.run_rebuild(self.psd, self.out,
                                       _cfg(os.path.join(self.tmp, "AfterFX.exe")),
                                       allow_ae=True)
        self.assertEqual(rep["verdict"], "AE_NOT_FOUND")
        self.assertEqual(rep["exit_code"], 5)

    def test_build_failure_keeps_log_path_and_error_line(self):
        head = FakeHead(build_ok=False, log_text="START\nERROR @line 9 : boom\n")
        with mock.patch.object(rb_extract, "extract", fake_extract), \
                mock.patch.object(rb_plan, "make_plan", fake_make_plan):
            rep = pipeline.run_rebuild(self.psd, self.out, _cfg(), allow_ae=True,
                                       headless_factory=lambda c, r: head)
        self.assertEqual(rep["verdict"], "BUILD_FAILED")
        self.assertEqual(rep["exit_code"], 4)
        self.assertIn("ERROR @line 9", rep["error"])
        self.assertTrue(rep["log"].endswith("_build.log"))
        self.assertIsNone(rep["final_aep"])
        self.assertEqual(head.purged, 1)
        self.assertEqual([c[0] for c in head.calls], ["psd2ae_build.jsx"])
        self.assertEqual(head.calls[0][1]["STRICT"], "0")

    def test_build_ok_skip_render(self):
        head = FakeHead()
        with mock.patch.object(rb_extract, "extract", fake_extract), \
                mock.patch.object(rb_plan, "make_plan", fake_make_plan):
            rep = pipeline.run_rebuild(self.psd, self.out, _cfg(), allow_ae=True,
                                       skip_render=True,
                                       headless_factory=lambda c, r: head)
        self.assertEqual(rep["verdict"], "REBUILT__RENDER_SKIPPED")
        self.assertTrue(os.path.isfile(rep["final_aep"]))
        self.assertEqual(len(head.calls), 1)

    def test_render_failure_still_delivers_aep(self):
        head = FakeHead(render_ok=False)
        with mock.patch.object(rb_extract, "extract", fake_extract), \
                mock.patch.object(rb_plan, "make_plan", fake_make_plan):
            rep = pipeline.run_rebuild(self.psd, self.out, _cfg(), allow_ae=True,
                                       headless_factory=lambda c, r: head)
        self.assertEqual(rep["verdict"], "REBUILT__RENDER_FAILED")
        self.assertEqual(rep["exit_code"], 0)
        self.assertTrue(os.path.isfile(rep["final_aep"]))

    def test_full_success_and_gui_change_flagged(self):
        head = FakeHead(gui_unchanged=False)
        with mock.patch.object(rb_extract, "extract", fake_extract), \
                mock.patch.object(rb_plan, "make_plan", fake_make_plan):
            rep = pipeline.run_rebuild(self.psd, self.out, _cfg(), allow_ae=True,
                                       headless_factory=lambda c, r: head)
        self.assertEqual(rep["verdict"], "REBUILT")
        self.assertTrue(rep["frame"] and os.path.isfile(rep["frame"]))
        self.assertIn("critical", rep)
        self.assertEqual([c[0] for c in head.calls],
                         ["psd2ae_build.jsx", "render_frame.jsx"])
        self.assertEqual(head.calls[1][1]["COMP"], "root")
        summary = pipeline.cli_summary(rep)
        self.assertEqual(summary["verdict"], "REBUILT")
        self.assertEqual(summary["structure"]["layers"], 7)


class ContentMetricTest(unittest.TestCase):
    def test_premultiplied_content_mae(self):
        tmp = tempfile.mkdtemp(prefix="psp_w5m_")
        try:
            ref = np.zeros((4, 4, 4), np.uint8)
            ref[:2] = (200, 100, 0, 255)          # opaque top half, bottom empty
            ae = np.zeros((4, 4, 4), np.uint8)
            ae[:2] = (190, 100, 0, 255)           # 10 off in red only
            ae[2:] = (50, 50, 50, 255)            # outside the content area
            Image.fromarray(ref, "RGBA").save(os.path.join(tmp, "r.png"))
            Image.fromarray(ae, "RGBA").save(os.path.join(tmp, "a.png"))
            m = pipeline.content_metrics(os.path.join(tmp, "a.png"),
                                         os.path.join(tmp, "r.png"))
            self.assertAlmostEqual(m["content_rgb_mae"], 10 / 3.0, places=3)
            self.assertEqual(m["content_px"], 8)
            self.assertEqual(m["content_gt16_pct"], 0.0)
            self.assertGreater(m["full_rgb_mae"], m["content_rgb_mae"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


    def test_score_uses_premultiplied_reference(self):
        self.assertEqual(pipeline.score_from_metrics({"content_gt16_pct": 1.97}), 98)
        self.assertEqual(pipeline.score_from_metrics({"content_gt16_pct": 250}), 0)
        self.assertIsNone(pipeline.score_from_metrics({}))
        tmp = tempfile.mkdtemp(prefix="psp_w5p_")
        try:
            ref = np.zeros((4, 4, 4), np.uint8)
            ref[...] = (255, 255, 255, 0)          # transparent but white RGB
            ref[0, 0] = (100, 50, 0, 255)
            ae = np.zeros((4, 4, 4), np.uint8)
            ae[0, 0] = (100, 50, 0, 255)
            Image.fromarray(ref, "RGBA").save(os.path.join(tmp, "r.png"))
            Image.fromarray(ae, "RGBA").save(os.path.join(tmp, "a.png"))
            m = pipeline.content_metrics(os.path.join(tmp, "a.png"),
                                         os.path.join(tmp, "r.png"))
            # transparent-but-white reference pixels must not count as content
            self.assertEqual(m["content_px"], 1)
            self.assertEqual(m["content_gt16_pct"], 0.0)
            self.assertEqual(pipeline.score_from_metrics(m), 100)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class PanelModeTest(unittest.TestCase):
    def test_worker_mode_mapping(self):
        self.assertEqual(gui_worker.normalize_mode(None), "rebuild")
        self.assertEqual(gui_worker.normalize_mode(""), "rebuild")
        self.assertEqual(gui_worker.normalize_mode("0"), "rebuild")   # old panel default
        self.assertEqual(gui_worker.normalize_mode("rebuild"), "rebuild")
        self.assertEqual(gui_worker.normalize_mode("1"), "native")    # old repair box
        self.assertEqual(gui_worker.normalize_mode("native"), "native")
        self.assertEqual(gui_worker.normalize_mode("inspect"), "inspect")

    def test_bat_passes_mode(self):
        with open(os.path.join(PARENT, "psd_ae_parity", "panel_worker.bat"),
                  encoding="ascii") as fh:
            src = fh.read()
        self.assertIn('--mode "%~2"', src)

    def test_panel_default_is_enhance_with_original_size_and_legacy_modes(self):
        pkg = os.path.join(PARENT, "psd_ae_parity", "ae_panel")
        with open(os.path.join(pkg, "index.html"), encoding="utf-8") as fh:
            html = fh.read()
        with open(os.path.join(pkg, "js", "main.js"), encoding="utf-8") as fh:
            main = fh.read()
        self.assertIn('id="modeEnhance" value="enhance" checked', html)
        self.assertIn('id="buildSizeOriginal" value="original" checked', html)
        self.assertIn('id="modeRebuild" value="rebuild"', html)
        self.assertNotIn('value="rebuild" checked', html)
        self.assertIn("return 'enhance';", main)
        self.assertIn("if (fitPadding !== null)", main)
        self.assertIn('id="modeNative" value="native"', html)
        self.assertNotIn('value="native" checked', html)
        self.assertIn("return 'rebuild';", main)
        self.assertIn("pickMode()", main)
        self.assertIn("s.LOG", main)
        self.assertIn('id="openLog"', html)

    def test_state_mirror_carries_log_and_structure(self):
        tmp = tempfile.mkdtemp(prefix="psp_w5s_")
        try:
            path = os.path.join(tmp, "state.txt")
            mirror = gui_worker.StateMirror(path)
            mirror.put_nowait({"type": "done", "view": {
                "say": "AE 没能把工程搭起来", "next": "x", "lamp": "red",
                "final_aep_path": None, "report_path": "D:/r/run_result.json",
                "log_path": "D:/r/log/x_build.log", "structure": "AE 里搭了 3 个合成、7 层"}})
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("LOG=D:/r/log/x_build.log", text)
            self.assertIn("STRUCTURE=AE 里搭了 3 个合成、7 层", text)
            self.assertIn("PHASE=result", text)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class AdapterRebuildAggregationTest(unittest.TestCase):
    def setUp(self):
        import queue
        self.tmp = tempfile.mkdtemp(prefix="psp_w5a_")
        self.ad = ga.GuiAdapter(ga.default_pkg_parent(), self.tmp, queue.Queue())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_build_failure_shows_log_path(self):
        out = json.dumps({"verdict": "BUILD_FAILED", "report": self.tmp + "/r.json",
                          "log": self.tmp + "/b.log", "error": "ERROR x",
                          "structure": {"comps": 2, "layers": 5}})
        view = self.ad._aggregate("rebuild", out, "", 4, self.tmp, set())
        self.assertEqual(view["lamp"], "red")
        self.assertIn("b.log", view["next"])
        self.assertTrue(view["log_path"].endswith("b.log"))
        self.assertIn("2", view["structure"])
        self.assertIsNone(view["final_aep_path"])

    def test_cli_crash_is_not_silent(self):
        view = self.ad._aggregate("rebuild", "", "Traceback: ImportError boom", 1,
                                  self.tmp, set())
        self.assertEqual(view["verdict"], "CLI_CRASHED")
        self.assertEqual(view["lamp"], "red")
        with open(view["log_path"], encoding="utf-8") as fh:
            self.assertIn("ImportError boom", fh.read())

    def test_success_gives_aep_and_score_and_no_images(self):
        truth = os.path.join(self.tmp, "t.png")
        frame = os.path.join(self.tmp, "renders", "f_00000.png")
        os.makedirs(os.path.dirname(frame))
        os.makedirs(os.path.join(self.tmp, "report"))
        Image.new("RGB", (8, 8), (1, 2, 3)).save(truth)
        Image.new("RGBA", (8, 8), (1, 2, 4, 255)).save(frame)
        out = json.dumps({"verdict": "REBUILT", "final_aep": self.tmp + "/a.aep",
                          "report": self.tmp + "/r.json", "log": self.tmp + "/b.log",
                          "truth": truth, "frame": frame, "score_0_100": 98,
                          "run_dir": self.tmp})
        view = self.ad._aggregate("rebuild", out, "", 0, self.tmp, set())
        self.assertEqual(view["lamp"], "green")
        self.assertEqual(view["score_0_100"], 98)
        self.assertEqual(view["score_label"], "很像")
        self.assertTrue(view["final_aep_path"].endswith("a.aep"))
        self.assertNotIn("image_paths", view)

    def test_plain_text_for_every_rebuild_verdict(self):
        for v in ("REBUILT", "REBUILT__RENDER_FAILED", "REBUILT__RENDER_SKIPPED",
                  "PSD_NOT_FOUND", "EXTRACT_FAILED", "PLAN_FAILED", "BUILD_FAILED",
                  "CLI_CRASHED", "REBUILD_PLAN_ONLY__AE_NOT_ALLOWED"):
            self.assertIn(v, ga.PLAIN, v)

    def test_rebuild_progress_stages(self):
        self.assertEqual([s[0] for s in ga.STAGE_DEFS["rebuild"]], [1, 2, 3, 4])


if __name__ == "__main__":
    unittest.main(verbosity=2)
