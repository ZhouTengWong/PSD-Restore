from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from psd_ae_parity.rebuild import compare_frame


JSX = Path(__file__).resolve().parents[1] / "jsx" / "compare_frame.jsx"
HARNESS = r'''
var script = require("fs").readFileSync(require("path").join(require("path").dirname(process.argv[1]), "compare_render.jsxinc"), "ascii")
           + require("fs").readFileSync(process.argv[1], "ascii");
function test(hasToken, blank, ambiguous) {
    var trace = [], rootFolder = {id: 1}, innerFolder = {id: 2};
    function CompItem(folder) { this.id = 17; this.parentFolder = folder; this.name = "art";
        this.frameDuration = 1/24; this.duration = 1; this.displayStartTime = 12;
        this.width = 4; this.height = 6; }
    var root = new CompItem(rootFolder), comps = [new CompItem(innerFolder), root];
    if (ambiguous) { comps.push(new CompItem(rootFolder)); }
    function File(path) { this.path = path; this.exists = true; this.parent = {exists: true}; }
    File.prototype.open = function () { return true; };
    File.prototype.close = function () {};
    File.prototype.readln = function () { return "CONFIG_PATH=payload"; };
    File.prototype.read = function () { return "RUN_ID|token\nAEP_IN|project.aep\nCOMP|art\nOUTBASE|frame\nLOG|log"; };
    File.prototype.writeln = function (line) { trace.push(line); };
    var pending = 2, queued;
    var module = {templates: ["TIFF Alpha"], applyTemplate: function () {},
        getSettings: function () { return {Format: "TIFF Sequence", Channels: "RGB + Alpha", Color: "Premultiplied (Matted)"}; }};
    var queue = {get numItems() { return pending; }, item: function (i) { return {remove: function () {
        trace.push("remove " + i); pending--;
    }}; }, items: {add: function (comp) {
        if (pending || comp !== root) { throw Error("wrong queue or composition"); }
        queued = {status: 5, outputModule: function () { return module; },
                  getSettings: function () { return {Quality: "Best", Resolution: "Full"}; }};
        return queued;
    }}, render: function () { trace.push([queued.timeSpanStart, queued.timeSpanDuration, queued.render]); }};
    var app = {project: {file: null, numItems: blank ? 0 : 1}, beginSuppressDialogs: function () {},
        open: function () { trace.push("open"); this.project = {numItems: comps.length, rootFolder: rootFolder,
            item: function (i) { return comps[i-1]; }, renderQueue: queue,
            close: function (how) { trace.push("close " + how); }}; }, quit: function () { trace.push("quit"); }};
    new Function("File", "app", "CompItem", "$", "GetSettingsFormat", "RQItemStatus", "CloseOptions", script)(
        File, app, CompItem, {evalFile: function () {}, getenv: function () { return hasToken ? "token" : ""; }},
        {STRING: 1}, {DONE: 5}, {DO_NOT_SAVE_CHANGES: 2});
    return trace;
}
console.log(JSON.stringify([test(false, true, false), test(true, false, false),
                            test(true, true, true), test(true, true, false)]));
'''


class TestCompareFrame(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.aep = self.folder / "native_V3.aep"
        self.aep.touch()

    def run_with_frame(self, mode="RGBX", size=(4, 6), stop="DONE", count=1):
        host = Mock()

        def run(_, values, tag, log_path):
            self.assertEqual(values["AEP_IN"], self.aep.as_posix())
            self.assertEqual(values["COMP"], "字稿")
            for frame in range(count):
                Image.new(mode, size).save(self.folder / f"compare_frame_{frame:05}.tif")
            return {"returncode": 0, "log_text": "COMP 2 4x6\n" + stop}

        host.run.side_effect = run
        with patch.object(compare_frame, "_CompareHost"), patch.object(compare_frame, "SerialHeadless", return_value=host):
            try:
                return compare_frame.render_frame(self.aep, "字稿", self.folder)
            finally:
                host.purge_temp.assert_called_once_with()

    def test_four_channel_tiff_is_accepted_without_alpha_label(self):
        path = self.run_with_frame()
        self.assertEqual(path, self.folder / "compare_frame_00000.tif")
        with Image.open(path) as image:
            self.assertEqual(image.tag_v2.get(277), 4)
            self.assertEqual(image.tag_v2.get(338), (0,))

    def test_rejects_tiff_at_the_wrong_resolution(self):
        with self.assertRaisesRegex(RuntimeError, "full-resolution"):
            self.run_with_frame(size=(3, 4))

    def test_rejects_multiple_frames(self):
        with self.assertRaisesRegex(RuntimeError, "exactly one"):
            self.run_with_frame(count=2)

    def test_rejects_an_existing_render_artifact(self):
        (self.folder / "compare_frame_00000.tif").touch()
        with patch.object(compare_frame, "_CompareHost") as factory:
            with self.assertRaises(FileExistsError):
                compare_frame.render_frame(self.aep, "字稿", self.folder)
            factory.assert_not_called()

    def test_rejects_an_isolation_abort_even_if_a_tiff_exists(self):
        with self.assertRaisesRegex(RuntimeError, "ISOLATION_ABORT"):
            self.run_with_frame(stop="ISOLATION_ABORT")

    def test_only_new_process_gets_the_session_token(self):
        host = compare_frame._CompareHost.__new__(compare_frame._CompareHost)
        host.run_id = "unique-token"
        host.afterfx = "AfterFX.exe"
        host.headless_args = ["-m", "-noui", "-r"]
        host.launch_timeout = 12
        host.write_config = Mock(return_value={"bootstrap": "bootstrap.txt"})
        host.stage_jsx = Mock(return_value="dedicated.jsx")
        host.cleanup = Mock(side_effect=AssertionError("must not inspect or clean other instances"))
        log = self.folder / "compare_render.log"
        log.write_text("DONE\n", encoding="utf-8")
        with patch.object(compare_frame.subprocess, "run", return_value=Mock(returncode=0)) as spawn:
            result = host.run("compare_frame.jsx", {}, "compare", log)
        self.assertEqual(result, {"returncode": 0, "log_text": "DONE\n"})
        self.assertEqual(spawn.call_args.args[0], ["AfterFX.exe", "-m", "-noui", "-r", "dedicated.jsx"])
        self.assertEqual(spawn.call_args.kwargs["env"]["PSP_COMPARE_HOST"], "unique-token")
        self.assertNotEqual(compare_frame.os.environ.get("PSP_COMPARE_HOST"), "unique-token")
        host.cleanup.assert_not_called()


@unittest.skipUnless(shutil.which("node"), "node missing")
class TestCompareScript(unittest.TestCase):
    def test_isolation_root_selection_and_render_queue(self):
        proc = subprocess.run(["node", "-e", HARNESS, str(JSX)], capture_output=True,
                              text=True, encoding="utf-8", check=True)
        missing_token, nonempty, duplicate, valid = json.loads(proc.stdout)
        for trace in (missing_token, nonempty):
            self.assertEqual(len(trace), 1)
            self.assertTrue(trace[0].startswith("ISOLATION_ABORT"))
        self.assertIn("ambiguous V3 root composition", duplicate[1])
        self.assertEqual(duplicate[-2:], ["close 2", "quit"])
        self.assertEqual(valid[:4], ["open", "COMP 17 4x6", "remove 2", "remove 1"])
        self.assertEqual(valid[-4:], [[0, 1/24, True], "DONE", "close 2", "quit"])


if __name__ == "__main__":
    unittest.main()
