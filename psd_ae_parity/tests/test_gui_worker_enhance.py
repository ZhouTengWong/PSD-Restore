"""Exercise the V3 panel worker without launching After Effects."""
from contextlib import ExitStack, redirect_stderr
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from psd_ae_parity import gui_worker


class EnhanceWorkerTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.state_file = self.root / "panel_state.txt"
        self.out_root = self.root / "ae_parity"
        self.psd = self.root / "分层=样本.psd"
        self.psd.touch()
        self.args = ["--psd", str(self.psd), "--mode", "enhance", "--state", str(self.state_file)]
        config = self.root / "psd-ae-parity.config.json"
        config.touch()
        stack.enter_context(patch("psd_ae_parity.config.local_config_path", return_value=str(config)))
        stack.enter_context(patch.object(gui_worker.ga, "default_out_root", return_value=str(self.out_root)))
        stack.enter_context(patch.object(gui_worker.time, "sleep"))
        self.enhance = stack.enter_context(patch("psd_ae_parity.rebuild.enhance.enhance"))

    def read_state(self):
        return dict(line.split("=", 1) for line in self.state_file.read_text(encoding="utf-8").splitlines())

    def test_saved_project_and_report_are_available_in_panel(self):
        def save(psd, out, allow_ae, fit_padding):
            self.assertEqual(Path(psd), self.psd)
            self.assertTrue(allow_ae)
            self.assertFalse(out.exists())
            self.assertEqual(self.read_state()["PHASE"], "working")
            self.assertTrue(out.is_relative_to(self.out_root / gui_worker.ga.RUNS_DIRNAME))
            out.mkdir()
            aep = out / "分层=样本_V3.aep"
            aep.touch()
            (out / "build.log").touch()
            result = {"status": "saved", "project": str(aep),
                      "candidates": [{"id": 9, "name": "矩形副本"}],
                      "actions": ["V3 GROUPFILL 1978 组 4321", "V3 HOSTSTYLE 25 3 组 4286",
                                  "V3 MASK 2085 group mask 组 4323", "V3 SUBPIXEL 1788 44.44444444",
                                  "V3 KEEP 9 pattern mask registration"],
                      "placement": {"type": 11, "shape": 22, "paired": 3, "wrapped": 4}}
            if fit_padding is not None:
                result["fit"] = {"changed": 3, "unchanged": 1, "skipped": 2, "tiles": 5}
            return result

        self.enhance.side_effect = save
        dirs = set()
        for padding, expected in [(None, "原尺寸"), (0, "每边留白 0 像素"), (10000, "每边留白 10000 像素")]:
            with self.subTest(padding=padding):
                size_args = [] if padding is None else ["--fit-padding", str(padding)]
                self.assertEqual(gui_worker.main(self.args + size_args), 0)
                self.assertEqual(self.enhance.call_args.kwargs["fit_padding"], padding)
                state = self.read_state()
                self.assertEqual((state["MODE"], state["PHASE"], state["LAMP"], state["FINISHED"]),
                                 ("enhance", "result", "green", "1"))
                aep = Path(state["AEP"])
                self.assertTrue(aep.is_file())
                self.assertIn("=", aep.name)
                self.assertTrue(Path(state["LOG"]).is_file())
                report = Path(state["REPORT"]).read_text(encoding="utf-8")
                self.assertIn(expected, report)
                self.assertIn("11 个文字层、22 个形状层", report)
                self.assertIn("3 个缺字体", report)
                self.assertIn("4 个内容预合成", report)
                self.assertIn("组填充　组 4321", report)
                self.assertIn("补回样式　组 4286", report)
                self.assertIn("位图蒙版　组 4323（ID 2085）", report)
                self.assertIn("亚像素图案换算为颜色叠加", report)
                self.assertIn("矩形副本（ID 9）", report)
                if padding is not None:
                    self.assertIn("已调整 3 个", report)
                    self.assertIn("5 个网点单元", report)
                    self.assertIn("5 个网点单元", state["STRUCTURE"])
                dirs.add(aep.parent.parent)
        self.assertEqual(len(dirs), 3)

    def test_prepare_ab_flag_reaches_native_host(self):
        self.enhance.return_value = {"status": "failed"}
        gui_worker.main(self.args + ["--prepare-ab"])
        self.assertTrue(self.enhance.call_args.kwargs["prepare_ab"])

    def test_backend_exception_leaves_readable_report(self):
        self.enhance.side_effect = ValueError("不支持该 PSD 文件")
        self.assertEqual(gui_worker.main(self.args), 0)
        state = self.read_state()
        self.assertEqual((state["PHASE"], state["LAMP"], state["FINISHED"], state["AEP"]),
                         ("error", "red", "1", ""))
        self.assertEqual(state["ERROR"], "不支持该 PSD 文件")
        self.assertIn(state["ERROR"], Path(state["REPORT"]).read_text(encoding="utf-8"))

    def test_failed_host_project_is_not_exposed_for_import(self):
        def fail(psd, out, **kwargs):
            out.mkdir()
            aep = out / "incomplete.aep"
            aep.touch()
            (out / "build.log").touch()
            return {"status": "failed", "project": str(aep), "host": {"error": "后台未正常退出"}}

        self.enhance.side_effect = fail
        gui_worker.main(self.args)
        state = self.read_state()
        self.assertEqual((state["PHASE"], state["FINISHED"], state["AEP"]), ("error", "1", ""))
        self.assertEqual(state["ERROR"], "后台未正常退出")
        self.assertTrue(Path(state["LOG"]).is_file())

    def test_invalid_padding_is_rejected_before_build(self):
        for padding in ("-1", "10001", "0.5", "foo"):
            with self.subTest(padding=padding), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    gui_worker.main(self.args + ["--fit-padding", padding])
                self.assertEqual(exc.exception.code, 2)
        self.enhance.assert_not_called()
