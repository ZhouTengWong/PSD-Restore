"""Session ownership, staged conversion and save/discard decisions without Adobe."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import time
import unittest
from unittest.mock import patch

from psd_ae_parity import panel_session as session, gui_worker as worker
from psd_ae_parity.rebuild import compare, enhance


class SessionTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.src = self.base / "封面 &= 01.psd"
        self.src.write_bytes(b"original")
        self.root = self.base / (self.src.stem + "_AE")
        self.root.mkdir()
        self.token = session.claim(self.root, self.src)
        self.marker = self.root / "05_Work/import.json"
        self.aep = self.root / "01_Project/封面.aep"
        self.aep.write_bytes(b"built")
        self.before = session.snapshot(self.root)
        self.started = time.time_ns() // 1000000 - 5000

    def tearDown(self):
        self.assertEqual(self.src.read_bytes(), b"original")

    def imported(self, file=""):
        self.marker.write_text(json.dumps(dict(status="imported", at=self.started + 1,
                                               file=str(file))), encoding="utf8")

    def discard(self, recent=()):
        with patch.object(session.windows, "recent_projects", return_value=recent):
            return session.disposable(self.root, self.token, self.before, set(), self.started)

    def test_existing_output_and_unrelated_folders_are_not_claimed(self):
        for bad in [self.root, self.base, self.src, self.base / "elsewhere"]:
            with self.assertRaises(ValueError):
                session.claim(bad, self.src)
        numbered = self.base / (self.root.name + " (2)")
        numbered.mkdir()
        self.assertNotEqual(self.token, session.claim(numbered, self.src))

    def test_no_import_and_discard_untitled(self):
        self.assertTrue(self.discard())
        self.imported()
        self.assertTrue(self.discard([self.aep]))
        self.assertFalse(self.discard(None))

    def test_new_user_files_and_changed_project_are_retained(self):
        self.imported()
        user = self.root / "notes.txt"
        user.write_text("keep")
        self.assertFalse(self.discard())
        user.unlink()
        self.aep.write_bytes(b"user save")
        self.assertFalse(self.discard())

    def test_user_file_added_during_build_is_not_owned(self):
        (self.root / "my-notes.txt").write_text("keep")
        self.before = session.snapshot(self.root)
        self.assertFalse(self.discard())

    def test_save_as_in_exit_dialog_and_existing_save(self):
        saved = self.base / "另存为.aep"
        saved.touch()
        self.imported()
        self.assertFalse(self.discard({saved}))
        self.imported(saved)
        self.assertFalse(self.discard())
        os.utime(saved, (1000, 1000))
        self.assertTrue(self.discard({saved}))

    def test_uncertain_or_unfinished_import_and_token_change(self):
        for data in ["{", "null", '{"status":"pending"}']:
            self.marker.write_text(data)
            self.assertFalse(self.discard())
        self.imported()
        (self.root / "05_Work/session.id").write_text("changed")
        self.assertFalse(self.discard())

    def test_comparison_can_finish_later(self):
        cache = self.root / "03_Comparison" / ("v1-" + "a" * 24)
        cache.mkdir()
        (cache / "overview.png").touch()
        self.assertTrue(self.discard())
        (cache / "user.png").touch()
        self.assertFalse(self.discard())

    def test_only_verified_normal_exit_recycles_exact_new_directory(self):
        for i, (pid, ok) in enumerate([(None, False), (55, False), (55, True)], 2):
            run = self.base / (self.root.name + f" ({i})")
            run.mkdir()
            def fake(args, **kwargs):
                state = Path(args[args.index("--state") + 1])
                self.assertEqual(state.parent, run / "05_Work")
                state.write_text("FINISHED=1\n")
                return 0
            with patch.object(session.windows, "ae_pid", return_value=pid), \
                    patch.object(session.windows, "wait_for_exit", return_value=ok), \
                    patch.object(session.windows, "recent_projects", return_value=set()), \
                    patch.object(session.windows, "recycle") as recycle, \
                    patch.object(session.subprocess, "call", side_effect=fake), \
                    patch.object(session.time, "sleep"):
                self.assertEqual(session.main([str(run), str(self.src), "--mode", "enhance"]), 0)
                if ok:
                    recycle.assert_called_once_with(run)
                else:
                    recycle.assert_not_called()

    def test_start_failure_publishes_error_in_its_own_folder(self):
        run = self.base / (self.root.name + " (2)")
        run.mkdir()
        with patch.object(session.windows, "ae_pid", return_value=None), \
                patch.object(session.windows, "recent_projects", return_value=None), \
                patch.object(session.subprocess, "call", side_effect=OSError()):
            self.assertEqual(session.main([str(run), str(self.src)]), 1)
        self.assertIn("PHASE=error", (run / "05_Work/panel_state.txt").read_text("utf8"))

    def test_workspace_build_and_compare_share_assets(self):
        def prepare(psd, out):
            self.assertEqual(out, self.root / "02_Footage")
            (out / "matte_1.png").write_bytes(b"matte")
            (out / "native_plan.txt").touch()
            return {"source": str(psd)}
        class MockHost:
            def run(inner, script, args, tag, log):
                self.assertEqual(Path(log).parent, self.root / "04_Reports")
                self.assertTrue(Path(args["PLAN_PATH"]).is_file())
                Path(args["AEP_OUT"]).touch()
                return dict(done=True, gui_unchanged=True, returncode=0, log_text="")
            def purge_temp(inner):
                pass
        with patch.object(enhance, "prepare", side_effect=prepare), \
                patch.object(enhance, "_TrialHost"), patch.object(enhance, "load_config"), \
                patch.object(enhance, "SerialHeadless", return_value=MockHost()), \
                patch.object(worker.time, "sleep"):
            state = self.root / "05_Work/panel_state.txt"
            worker.main(["--state", str(state), "--mode", "enhance", "--psd", str(self.src),
                         "--workspace", str(self.root)])
        rows = dict(s.split("=", 1) for s in state.read_text("utf8").splitlines())
        self.assertEqual(rows["PHASE"], "result", rows)
        aep = Path(rows["AEP"])
        self.assertEqual(aep.parent, self.root / "01_Project")
        self.assertEqual(Path(rows["REPORT"]).parent, self.root / "04_Reports")
        key = compare._key(self.src, aep)
        with patch.object(compare, "_cached", return_value={"regions": []}) as cache, \
                patch.object(compare, "_with_trace", return_value={}):
            compare.compare(self.src, aep)
            cache.assert_called_once_with(self.root / "03_Comparison" / ("v1-" + key))
        (self.root / "02_Footage/matte_1.png").write_bytes(b"modified")
        self.assertNotEqual(key, compare._key(self.src, aep))

    def test_legacy_exports_and_reports_stay_in_project(self):
        for mode in ["native", "rebuild"]:
            mirror = worker.StateMirror(str(self.root / "05_Work/panel_state.txt"))
            mirror.workspace = self.root
            mirror.state["MODE"] = mode
            mirror.source = self.src
            mirror.source_stamp = compare._stamp(self.src)
            legacy = self.root / "02_Footage" / (mode + ".aep")
            legacy.touch()
            mirror.apply({"type":"done", "view":{"final_aep_path":str(legacy)}})
            self.assertEqual(Path(mirror.state["AEP"]), self.root / "01_Project" / legacy.name)
            with patch.object(compare, "_cached", return_value={"regions": []}), \
                    patch.object(compare, "_with_trace", return_value={"ok": True}):
                self.assertTrue(compare.compare(self.src, mirror.state["AEP"])["ok"])
