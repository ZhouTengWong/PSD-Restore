"""Panel host selection across in-process and subprocess builds."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from psd_ae_parity import config, gui_adapter, gui_worker, panel_windows
from psd_ae_parity.rebuild import compare


class PanelHostTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.exe = self.root / "AfterFX.exe"
        self.render = self.root / "aerender.exe"
        self.exe.touch()
        self.render.touch()
        self.cfg = self.root / "psd-ae-parity.config.json"
        self.cfg.write_text('{"env":{"afterfx_path":"absent","aerender_path":"old"}}', "utf8")
        self.args = ["--state", str(self.root / "state.txt"), "--psd", "input.psd"]

    def check_host(self, env):
        paths = config.load_config(str(self.cfg), environ=env)["env"]
        self.assertEqual(Path(paths["afterfx_path"]), self.exe)
        self.assertEqual(Path(paths["aerender_path"]), self.render)

    def test_adapter_inherits_host_before_start(self):
        def start(adapter, psd, mode):
            self.assertEqual(adapter._ensure_config(), (True, True))
            self.check_host(adapter._popen_kw()["env"])
            self.assertIn("--allow-ae", adapter.cli_command(mode, psd))

        for flag, value in [("--mode", "rebuild"), ("--mode", "native"), ("--repair", "1")]:
            with self.subTest(value=value), patch.dict(os.environ, PSP_AFTERFX_PATH="old",
                    PSP_AERENDER_PATH="old"), patch.object(panel_windows, "ae_exe_path",
                    return_value=str(self.exe)) as lookup, patch.object(gui_adapter,
                    "default_pkg_parent", return_value=str(self.root)), patch.object(
                    gui_adapter.GuiAdapter, "start", start), patch.object(gui_worker.time, "sleep"):
                gui_worker.main(self.args + [flag, value])
                lookup.assert_called_once()

    def test_enhance_with_ab_loads_host_in_process(self):
        captured = {}

        def build(*args, **kwargs):
            captured.update(os.environ)
            return {"status": "failed"}

        with patch.dict(os.environ), patch.object(panel_windows, "ae_exe_path",
                return_value=str(self.exe)), patch.object(config, "local_config_path",
                return_value=str(self.cfg)), patch.object(gui_worker.time, "sleep"), patch(
                "psd_ae_parity.rebuild.enhance.enhance", side_effect=build) as enhance:
            gui_worker.main(self.args + ["--workspace", str(self.root), "--mode", "enhance", "--prepare-ab"])
            enhance.assert_called_once()
            self.check_host(captured)

    def test_comparison_aligns_before_render(self):
        with patch.dict(os.environ), patch.object(panel_windows, "ae_exe_path",
                return_value=str(self.exe)), patch("psd_ae_parity.rebuild.compare_frame.render_frame",
                side_effect=lambda *args: self.check_host(os.environ)):
            compare._render("aep", "stem", "folder")

    def test_no_host_preserves_defaults_and_overrides(self):
        with patch.object(panel_windows, "ae_pid", return_value=None):
            before = dict(os.environ)
            self.assertEqual(panel_windows.align_headless_to_gui(), "")
            self.assertEqual(dict(os.environ), before)
