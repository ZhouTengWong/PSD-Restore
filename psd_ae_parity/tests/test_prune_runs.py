# -*- coding: utf-8 -*-
"""W0-3 retention policy tests - every assertion can genuinely fail.

Uses only tempfile sandboxes; never touches output/ae_parity, never launches
an Adobe host, never writes the registry.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
PARENT = os.path.dirname(PKG)
if PARENT not in sys.path:
    sys.path.insert(0, PARENT)

from psd_ae_parity import prune_runs as pr  # noqa: E402

SCRIPT = os.path.join(PKG, "prune_runs.py")
RUNS = (
    "20260101_000001_aaaaaaaa",
    "20260102_000002_bbbbbbbb",
    "20260103_000003_cccccccc",
    "20260104_000004_dddddddd",
    "20260105_000005_eeeeeeee",
)
OLDEST = RUNS[:2]
NEWEST = list(RUNS[-3:])


def snapshot(base: str):
    """Full recursive snapshot of directory entries and file bytes."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(base):
        rel = os.path.relpath(dirpath, base).replace("\\", "/")
        for name in dirnames:
            out[("d", rel, name)] = None
        for name in filenames:
            with open(os.path.join(dirpath, name), "rb") as handle:
                out[("f", rel, name)] = handle.read()
    return out


class PruneRunsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = self.tmp.name
        self.root = os.path.join(self.base, "13_toolchain_runs")
        self.archive = os.path.join(self.base, "_archive")
        os.makedirs(self.root)
        for name in RUNS:
            os.makedirs(os.path.join(self.root, name))
            with open(os.path.join(self.root, name, "marker.txt"), "w",
                      encoding="ascii") as handle:
                handle.write(name)
        # Ordinary files and directories that must never be touched.
        with open(os.path.join(self.root, "panel_state.txt"), "w",
                  encoding="ascii") as handle:
            handle.write("state")
        with open(os.path.join(self.root, "panel_install.json"), "w",
                  encoding="ascii") as handle:
            handle.write("{}")
        os.makedirs(os.path.join(self.root, "not_a_run"))
        os.makedirs(os.path.join(self.root, "20260106_000006_ZZZZZZZZ"))

    def test_1_plan_keeps_newest_three_archives_two(self):
        result = pr.plan(self.root)
        self.assertEqual(result["keep"], NEWEST)
        self.assertEqual(result["archive"], list(OLDEST))
        self.assertEqual(os.path.normpath(result["root"]),
                         os.path.normpath(os.path.abspath(self.root)))
        self.assertEqual(set(result), {"keep", "archive", "root"})

    def test_2_plan_excludes_files_and_nonmatching_dirs(self):
        result = pr.plan(self.root)
        all_names = sorted(result["keep"] + result["archive"])
        self.assertEqual(all_names, list(RUNS))
        for forbidden in ("panel_state.txt", "panel_install.json",
                          "not_a_run", "20260106_000006_ZZZZZZZZ"):
            self.assertNotIn(forbidden, all_names)
        self.assertNotIn("root", all_names)
        # A file whose name looks exactly like a run must also be ignored.
        fake = "20260107_000007_12345678"
        with open(os.path.join(self.root, fake), "w", encoding="ascii") as h:
            h.write("decoy")
        self.assertEqual(pr.plan(self.root)["keep"], NEWEST)

    def test_3_apply_moves_without_deleting_and_preserves_kept_runs(self):
        kept_before = {n: snapshot(os.path.join(self.root, n)) for n in NEWEST}
        moved = pr.apply(self.root)
        self.assertEqual([item["name"] for item in moved], list(OLDEST))
        self.assertTrue(os.path.isdir(self.archive))
        self.assertEqual(sorted(os.listdir(self.archive)), list(OLDEST))
        for item in moved:
            self.assertFalse(os.path.exists(item["from"]))
            self.assertTrue(os.path.isdir(item["to"]))
            self.assertEqual(item["to"].rsplit("/", 1)[0],
                             os.path.abspath(self.archive).replace("\\", "/"))
        for name in OLDEST:
            with open(os.path.join(self.archive, name, "marker.txt"),
                      encoding="ascii") as handle:
                self.assertEqual(handle.read(), name)
        for name in NEWEST:
            self.assertEqual(snapshot(os.path.join(self.root, name)),
                             kept_before[name])
        for untouched in ("panel_state.txt", "panel_install.json",
                          "not_a_run", "20260106_000006_ZZZZZZZZ"):
            self.assertTrue(os.path.exists(os.path.join(self.root, untouched)))
        self.assertEqual(pr.plan(self.root)["keep"], NEWEST)

    def test_4_plan_after_apply_is_idempotent(self):
        self.assertEqual(len(pr.apply(self.root)), 2)
        after = pr.plan(self.root)
        self.assertEqual(after["archive"], [])
        self.assertEqual(after["keep"], NEWEST)
        self.assertEqual(pr.apply(self.root), [])
        self.assertEqual(pr.plan(self.root)["keep"], NEWEST)

    def test_5_cli_list_writes_nothing(self):
        before = snapshot(self.base)
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, SCRIPT, "--list", "--root", self.root, "--keep", "3"],
            capture_output=True, text=True, env=env, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("summary: keep=3 archive=2", proc.stdout)
        self.assertEqual(snapshot(self.base), before)
        self.assertFalse(os.path.exists(self.archive))
        # Implicit default mode is --list and equally read-only.
        proc2 = subprocess.run(
            [sys.executable, SCRIPT, "--root", self.root],
            capture_output=True, text=True, env=env, check=False,
        )
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertEqual(snapshot(self.base), before)

    def test_6_archive_collision_gets_numeric_suffix(self):
        os.makedirs(os.path.join(self.archive, OLDEST[0]))
        with open(os.path.join(self.archive, OLDEST[0], "original.txt"), "w",
                  encoding="ascii") as handle:
            handle.write("pre-existing")
        moved = pr.apply(self.root)
        self.assertEqual(len(moved), 2)
        self.assertTrue(moved[0]["to"].endswith(OLDEST[0] + "_1"))
        with open(os.path.join(self.archive, OLDEST[0], "original.txt"),
                  encoding="ascii") as handle:
            self.assertEqual(handle.read(), "pre-existing")
        with open(os.path.join(self.archive, OLDEST[0] + "_1", "marker.txt"),
                  encoding="ascii") as handle:
            self.assertEqual(handle.read(), OLDEST[0])

    def test_7_keep_boundaries_and_archive_dir_guard(self):
        self.assertEqual(pr.plan(self.root, keep=1)["archive"], list(RUNS[:4]))
        self.assertEqual(pr.plan(self.root, keep=5)["archive"], [])
        self.assertEqual(pr.plan(self.root, keep=0)["keep"], [])
        with self.assertRaises(ValueError):
            pr.apply(self.root, archive_dir=os.path.join(self.base, "elsewhere"))
        self.assertEqual(pr.plan(self.root)["archive"], list(OLDEST))


if __name__ == "__main__":
    unittest.main()
