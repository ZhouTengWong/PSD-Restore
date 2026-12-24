# -*- coding: utf-8 -*-
"""Offline tests for psd_ae_parity.ae_serial (no AE is launched)."""
import json
import os
import tempfile
import unittest

from psd_ae_parity import ae_serial as s


def P(pid, start="2026-12-08T00:00:00", handle=0, title=""):
    return {"id": pid, "handle": handle, "title": title, "start": start}


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d


class FakeHeadless:
    def __init__(self, world, during=None, after=None):
        self.world = world          # list of process rows (mutated by the test)
        self.during = during        # rows that exist while "AE" runs
        self.after = after          # rows left behind after run()
        self.calls = []
        self.temp_root = tempfile.gettempdir()
        self.protected_pids = set()
        self._ever_windowed = set()

    def run(self, template, values, tag, log_path=None):
        self.calls.append((tag, [r["id"] for r in self.world]))
        if self.after is not None:
            self.world[:] = list(self.after)
        return {"returncode": 0, "done": True, "tag": tag}

    def purge_temp(self):
        return 7


class SerialTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ledger = os.path.join(self.tmp, "ledger.json")
        self.clock = FakeClock()

    def seed(self, entries):
        with open(self.ledger, "w", encoding="utf-8") as fh:
            json.dump(entries, fh)

    def make(self, h, world_fn, timeout=30.0):
        return s.SerialHeadless(h, wait_timeout_s=timeout, poll_s=2.0, ledger_path=self.ledger,
                                query=world_fn, sleep=self.clock.sleep, clock=self.clock)

    def test_parse_query_object_and_array(self):
        one = s.parse_query('{"Id":5,"MainWindowHandle":0,"MainWindowTitle":"","Start":"x"}')
        self.assertEqual(one, [P(5, "x")])
        two = s.parse_query('[{"Id":5,"MainWindowHandle":9,"MainWindowTitle":"AE"},{"Id":6}]')
        self.assertEqual([r["id"] for r in two], [5, 6])
        self.assertEqual(s.parse_query("garbage"), [])
        self.assertEqual(s.parse_query(""), [])

    def test_no_wait_when_nothing_of_ours_runs(self):
        world = [P(1, handle=77, title="Adobe After Effects"), P(2)]  # GUI + foreign headless
        h = FakeHeadless(world)
        sh = self.make(h, lambda: list(world))
        res = sh.run("x.jsx", {}, "t1")
        self.assertEqual(res["returncode"], 0)
        self.assertEqual(res["serial_wait"]["before"]["waited_s"], 0)
        self.assertEqual(h.calls, [("t1", [1, 2])])

    def test_waits_for_own_previous_instance_then_launches(self):
        world = [P(10, "s10")]
        self.seed([{"pid": 10, "start": "s10", "t": 1000.0}])
        h = FakeHeadless(world)
        polls = {"n": 0}

        def q():
            polls["n"] += 1
            if polls["n"] >= 4:   # exits after a few polls
                world[:] = []
            return list(world)
        sh = self.make(h, q)
        res = sh.run("x.jsx", {}, "t2")
        self.assertEqual(res["returncode"], 0)
        self.assertEqual(h.calls, [("t2", [])])  # launched only after pid 10 was gone
        self.assertGreater(res["serial_wait"]["before"]["waited_s"], 0)
        self.assertEqual(res["serial_wait"]["before"]["initial"], [10])

    def test_refuses_launch_on_timeout_and_never_kills(self):
        world = [P(10, "s10")]
        self.seed([{"pid": 10, "start": "s10", "t": 1000.0}])
        h = FakeHeadless(world)
        sh = self.make(h, lambda: list(world), timeout=10.0)
        res = sh.run("x.jsx", {}, "t3")
        self.assertEqual(res["returncode"], -1)
        self.assertIn("still running", res["error"])
        self.assertEqual(h.calls, [])
        self.assertEqual([r["id"] for r in world], [10])  # untouched

    def test_gui_and_recycled_pid_are_never_waited_on(self):
        # ledger pid 10 now belongs to a GUI window; pid 11 was recycled (other start time)
        world = [P(10, "s10", handle=5, title="AE"), P(11, "other")]
        self.seed([{"pid": 10, "start": "s10", "t": 1000.0},
                   {"pid": 11, "start": "s11", "t": 1000.0}])
        h = FakeHeadless(world)
        sh = self.make(h, lambda: list(world))
        self.assertEqual(sh.own_alive(), [])
        self.assertEqual(sh.run("x.jsx", {}, "t4")["returncode"], 0)

    def test_gui_pid_stays_protected_after_handle_reads_zero(self):
        world = [P(20, "s20", handle=3, title="AE")]
        self.seed([{"pid": 20, "start": "s20", "t": 1000.0}])
        h = FakeHeadless(world)
        sh = self.make(h, lambda: list(world))
        sh.processes()
        world[:] = [P(20, "s20")]  # transient handle 0 (P0 incident pattern)
        self.assertEqual(sh.own_alive(), [])

    def test_new_windowless_process_after_run_is_recorded_and_waited(self):
        world = [P(1, handle=77, title="GUI")]
        h = FakeHeadless(world, after=[P(1, handle=77, title="GUI"), P(30, "s30")])
        polls = {"n": 0}

        def q():
            polls["n"] += 1
            if polls["n"] >= 6:
                world[:] = [P(1, handle=77, title="GUI")]
            return list(world)
        sh = self.make(h, q)
        res = sh.run("x.jsx", {}, "t5")
        self.assertEqual(res["serial_wait"]["new_headless"], [30])
        self.assertTrue(res["serial_wait"]["after"]["ok"])
        self.assertEqual(res["serial_wait"]["after"]["initial"], [30])
        # exited -> pruned from the ledger
        self.assertEqual(sh.load_ledger(), [])

    def test_ledger_survives_sessions_and_ttl(self):
        world = [P(40, "s40")]
        h = FakeHeadless(world)
        sh = self.make(h, lambda: list(world))
        sh.record([P(40, "s40")])
        sh2 = self.make(FakeHeadless(world), lambda: list(world))
        self.assertEqual(sh2.own_alive(), [40])
        self.clock.t += s.LEDGER_TTL_S + 1
        sh2.record([P(41, "s41")])
        self.assertEqual([e["pid"] for e in sh2.load_ledger()], [41])

    def test_delegates_other_attributes(self):
        h = FakeHeadless([])
        sh = self.make(h, lambda: [])
        self.assertEqual(sh.purge_temp(), 7)


if __name__ == "__main__":
    unittest.main()