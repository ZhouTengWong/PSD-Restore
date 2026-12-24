# -*- coding: utf-8 -*-
"""L0 smoke tests / golden fixtures for the psd_ae_parity toolkit.

Hard rules honoured here:
  * no After Effects process is ever launched by the L0 suite;
  * nothing under output/ is written, every input is opened read-only;
  * no network access, no dependency installation;
  * the two large external PSD absolute paths live ONLY in fixtures.json;
  * stdout is ASCII (or falls back through UnicodeEncodeError);
  * L1 tests are skipped unless PSP_ALLOW_AE=1.
  * The whole L0 class is skipped when the output/ae_parity golden evidence
    tree is absent (clean handoff / another machine), so `unittest discover`
    stays green without shipping ~77 MB of frames and 54 AEPs.

All golden numbers come from existing artifacts under output/ae_parity and
are stored in fixtures.json together with their source field paths.
"""
from __future__ import annotations

import glob
import json
import os
import sys
import unittest
from pathlib import Path
from urllib.parse import unquote

TESTS_DIR = Path(__file__).resolve().parents[0]
PACKAGE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PACKAGE_ROOT.parent                       # parents[1] 的父 = 包父目录
AE_ROOT = Path(__file__).resolve().parents[2] / "output" / "ae_parity"

# Insert the package's parent directory (parents[1].parent) so the package is
# importable when unittest discover uses tests/ as its top-level directory.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from psd_ae_parity import (config, descriptor, rules, geometry, parity,
                           ae_headless, manifest)

FIXTURES_PATH = TESTS_DIR / "fixtures.json"
with FIXTURES_PATH.open("r", encoding="utf-8-sig") as _fh:
    FIX = json.load(_fh)
GOLDEN = FIX["golden"]
PSD = FIX["inputs"]["psd"]
REL = FIX["inputs"]["ae_root_relative"]

ALLOW_AE = os.environ.get("PSP_ALLOW_AE") == "1"
RULE_IDS_IN_CORPUS_GOLDEN = ("R1", "R2", "R3", "R4", "R5", "R6")


def _ascii(text) -> str:
    """Force an ASCII-only string (non-ASCII becomes \\uXXXX / \\xNN escapes)."""
    return str(text).encode("ascii", "backslashreplace").decode("ascii")


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _safe_print(text) -> None:
    try:
        print(text)
    except UnicodeEncodeError:
        print(_ascii(text))


def _p(rel: str) -> str:
    return str(AE_ROOT.joinpath(rel))


def _read_json(rel: str):
    with open(_p(rel), "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def _msg(label, measured, golden, path=None) -> str:
    return _ascii("%s: measured=%r golden=%r%s" % (
        label, measured, golden, (" path=%s" % path) if path else ""))


class L0SmokeTests(unittest.TestCase):
    """T1..T8: default-executed L0 checks. No AE, no writes."""

    @classmethod
    def setUpClass(cls):
        # PORTABILITY: the L0 golden evidence tree (large TIF/PNG frames, 54
        # AEPs, corpus PSDs) is deliberately NOT part of a clean handoff. When
        # it is absent, skip the whole class instead of erroring on missing
        # read-only inputs. Machines that HAVE output/ae_parity still run all
        # L0 checks exactly as before.
        evidence = AE_ROOT / "13_toolchain_runs" / "artifacts_manifest.json"
        if not evidence.is_file():
            raise unittest.SkipTest(
                "L0 golden evidence tree absent at %s" % AE_ROOT)
        # Large PSDs are slow to probe: parse each ONCE per test process.
        cls.probes = {}
        for key, psd_path in PSD.items():
            cls.probes[key] = (descriptor.probe(psd_path)
                               if os.path.isfile(psd_path) else None)
        cls.corpus_files = sorted(
            glob.glob(_p(REL["corpus_psd_glob"]), recursive=True))

    def _require(self, path, label):
        if not os.path.isfile(path):
            self.skipTest(_ascii("missing read-only input %s: %s" % (label, path)))
        return path

    def _require_psd(self, key):
        if self.probes.get(key) is None:
            self.skipTest(_ascii("external PSD not present: %s" % PSD[key]))
        return PSD[key]

    # ------------------------------------------------------------------ T1
    def test_descriptor_integrity(self):
        g = GOLDEN["psd"]
        for key in ("biaodian", "junei"):
            psd_path = self._require_psd(key)
            r = self.probes[key]
            measured = {
                "status": r["status"],
                "descendants": r["structure"]["total_layers"],
                "canvas": r["canvas"],
                "bytes": r["bytes"],
                "has_composite": r["has_composite"],
                "oracle_available": r["oracle_available"],
                "fail_closed_reasons": r["fail_closed_reasons"],
            }
            golden = {
                "status": "OK",
                "descendants": g[key]["descendants"],
                "canvas": g[key]["canvas"],
                "bytes": g[key]["bytes"],
                "has_composite": True,
                "oracle_available": True,
                "fail_closed_reasons": [],
            }
            for field, golden_value in golden.items():
                with self.subTest(sample=key, field=field, psd=_ascii(psd_path)):
                    self.assertEqual(
                        measured[field], golden_value,
                        _msg("%s.%s" % (key, field), measured[field],
                             golden_value, psd_path))
            _safe_print("T1 %s measured=%s golden=%s" % (
                _ascii(key), _ascii(_json(measured)), _ascii(_json(golden))))

        # stage-12 visibility bug regression sentinel: a layer that is
        # self-visible but effectively hidden by its parent group MUST exist.
        with self.subTest(sample="junei", field="self_visible_but_effective_hidden"):
            junei = self.probes["junei"]
            value = junei["structure"]["self_visible_but_effective_hidden"]
            self.assertGreater(
                value, 0,
                _msg("junei.self_visible_but_effective_hidden", value, ">0",
                     PSD["junei"]))
            _safe_print("T1 visibility sentinel measured=%s golden=%s" % (
                value, ">0"))

    # ------------------------------------------------------------------ T2
    def test_rule_zero_false_trigger(self):
        doc = _read_json(REL["summary_corpus"])
        rf = doc["rule_firings"]
        table = rf["rules"]                 # summary_corpus.json has no key literally
                                            # named "rule_table"; this IS the rule table.
        by_id = {}
        for key, entry in table.items():
            by_id[str(key).split("_", 1)[0]] = (key, entry)

        g_counts = GOLDEN["corpus"]["rule_hit_counts"]
        g_expected = GOLDEN["corpus"]["expected_positive_files"]
        g_false = int(GOLDEN["corpus"]["false_trigger_count"])

        with self.subTest(check="corpus_file_count"):
            self.assertEqual(len(self.corpus_files), 16,
                             _msg("corpus PSD count", len(self.corpus_files), 16,
                                  _p(REL["corpus_psd_glob"])))

        observed = {rid: 0 for rid in rules.RULES}
        hits_by_file = {rid: [] for rid in rules.RULES}
        corpus_root = str(AE_ROOT / "12_corpus_oos" / "psd")
        for f in self.corpus_files:
            rel = os.path.relpath(f, corpus_root).replace("\\", "/")
            with self.subTest(sample=rel):
                pr = descriptor.probe(f)
                h = rules.rule_hits(pr.get("layers") or [])
                self.assertEqual(sorted(h), sorted(rules.RULES),
                                 _msg("rule_hits keys", sorted(h),
                                      sorted(rules.RULES), f))
                for rid, paths in h.items():
                    if paths:
                        observed[rid] += 1
                        hits_by_file[rid].append(rel)
                _safe_print("T2 %s hits=%s" % (
                    _ascii(rel),
                    _ascii(_json({rid: len(paths) for rid, paths in h.items()}))))

        for rid in RULE_IDS_IN_CORPUS_GOLDEN:
            key, entry = by_id[rid]
            with self.subTest(rule=rid, golden_source=key):
                g_doc = int(entry["files_with_hits"])
                g_fix = int(g_counts[rid])
                self.assertEqual(g_doc, g_fix,
                                 _msg("%s summary.vs.fixtures" % rid, g_doc, g_fix))
                self.assertEqual(observed[rid], g_fix,
                                 _msg("%s files_with_hits" % rid,
                                      observed[rid], g_fix))
                self.assertEqual(len(entry.get("true_positive_files") or []),
                                 g_fix, _msg("%s true_positive_files" % rid,
                                             len(entry.get("true_positive_files") or []),
                                             g_fix))
                self.assertEqual(int(entry["false_trigger_count"]), 0,
                                 _msg("%s false_trigger_count" % rid,
                                      int(entry["false_trigger_count"]), 0))
                self.assertEqual(sorted(g_expected[rid]),
                                 sorted(entry["expected_positive_files"]),
                                 _msg("%s expected_positive_files" % rid,
                                      sorted(g_expected[rid]),
                                      sorted(entry["expected_positive_files"])))

        false_triggers = []
        for rid in rules.RULES:
            expected = set(g_expected.get(rid, []))   # R7 has NO entry in the
                                                     # corpus golden -> all negative
            for rel in hits_by_file[rid]:
                if rel not in expected:
                    false_triggers.append({
                        "rule": rid, "file": rel,
                        "expected_positive": sorted(expected)})
        with self.subTest(check="false_trigger_count"):
            self.assertEqual(
                len(false_triggers), 0,
                _ascii("false triggers measured=%s golden=0" % _json(false_triggers)))
            self.assertEqual(len(false_triggers), g_false,
                             _msg("false_trigger_count", len(false_triggers), g_false))
            self.assertEqual(int(rf["false_trigger_count_all_rules"]), g_false,
                             _msg("summary.false_trigger_count_all_rules",
                                  int(rf["false_trigger_count_all_rules"]), g_false))
        _safe_print("T2 measured=%s golden=%s false_triggers=%s" % (
            _ascii(_json(observed)), _ascii(_json(g_counts)),
            _ascii(_json(false_triggers))))

    # ------------------------------------------------------------------ T3
    def test_geometry_gate(self):
        psd_path = self._require_psd("junei")
        tsv = self._require(_p(REL["ae_tsv"]), "ae_tsv")
        boundary = _read_json(REL["geometry_boundary"])
        v5 = _read_json(REL["geometry_v5_result"])
        plan = geometry.plan_from_sources(psd_path, self.probes["junei"], tsv)
        g = GOLDEN["geometry"]
        meta = boundary["meta"]
        with self.subTest(check="primary_plan_present"):
            self.assertIsNotNone(plan["primary_plan"],
                                 _msg("primary_plan", plan["primary_plan"],
                                      "not None", psd_path))
        pp = plan["primary_plan"] or {}
        gp = v5["geometry_plan"]
        checks = [
            ("status", plan["status"], "PASS"),
            ("summary.applicable", plan["summary"]["applicable"], g["applicable"]),
            ("summary.with_geometry_carrier",
             plan["summary"]["with_geometry_carrier"], g["with_geometry_carrier"]),
            ("primary_plan.derived_x_upper_bound",
             pp.get("derived_x_upper_bound"), g["derived_x_upper_bound"]),
            ("primary_plan.unmatched", pp.get("unmatched"), g["unmatched"]),
            ("primary_plan.status", pp.get("status"), "PASS"),
            ("geometry_boundary.meta.applicable", meta["applicable"], g["applicable"]),
            ("geometry_boundary.meta.with_geometry_carrier",
             meta["with_geometry_carrier"], g["with_geometry_carrier"]),
            ("geometry_v5_result.V.derived_x_upper_bound",
             gp["V"]["derived_x_upper_bound"], g["derived_x_upper_bound"]),
            ("geometry_v5_result.unmatched_px",
             gp["unmatched_px"], g["unmatched"]),
        ]
        for label, measured, golden in checks:
            with self.subTest(check=label):
                self.assertEqual(measured, golden,
                                 _msg(label, measured, golden, psd_path))
        with self.subTest(check="plan_vs_boundary_meta"):
            self.assertEqual(
                plan["summary"]["with_geometry_carrier"],
                meta["with_geometry_carrier"],
                _msg("with_geometry_carrier plan.vs.boundary.meta",
                     plan["summary"]["with_geometry_carrier"],
                     meta["with_geometry_carrier"], psd_path))
        _safe_print("T3 measured=%s golden=%s" % (
            _ascii(_json({"status": plan["status"],
                          "summary": plan["summary"],
                          "derived_x_upper_bound": pp.get("derived_x_upper_bound"),
                          "unmatched": pp.get("unmatched")})),
            _ascii(_json(g))))

    # ------------------------------------------------------------------ T4
    def test_parity_golden(self):
        truth = self._require(_p(REL["truth_junei"]), "truth_junei")
        frame_v5 = self._require(_p(REL["frame_v5"]), "frame_v5")
        frame_base = self._require(_p(REL["frame_baseline"]), "frame_baseline")
        g = GOLDEN["parity_v5"]
        p = parity.compute_parity(truth, frame_v5, "L0_v5")
        glob_ = p["global"]
        measured = {
            "mae": glob_["mae"],
            "ssim_lum_global": glob_["ssim_lum_global"],
            "le8_pct": glob_["tolerance_mean_channel_pct"]["le8"],
            "gt48_pct": glob_["gt48_pct_max_channel"],
        }
        for metric, golden in (("mae", g["mae"]),
                               ("ssim_lum_global", g["ssim_lum_global"]),
                               ("le8_pct", g["le8_pct"]),
                               ("gt48_pct", g["gt48_pct"])):
            with self.subTest(sample="junei_v5", metric=metric):
                self.assertAlmostEqual(
                    measured[metric], golden, places=4,
                    msg=_msg("junei_v5.%s" % metric, measured[metric],
                             golden, frame_v5))
        z = parity.zero_regression(truth, frame_base, frame_v5)
        zr_checks = [
            ("mean_channel.degraded_px", z["mean_channel"]["degraded_px"],
             g["degraded_px"]),
            ("max_channel.degraded_px", z["max_channel"]["degraded_px"], 0),
            ("mean_channel.improved_px", z["mean_channel"]["improved_px"],
             g["improved_px"]),
            ("pass", z["pass"], True),
        ]
        for label, value, golden in zr_checks:
            with self.subTest(sample="junei_v5", metric=label):
                self.assertEqual(value, golden,
                                 _msg(label, value, golden, frame_v5))
        with self.subTest(sample="junei_v5", metric="improved_px>0"):
            self.assertGreater(z["mean_channel"]["improved_px"], 0,
                               _msg("mean_channel.improved_px",
                                    z["mean_channel"]["improved_px"], ">0",
                                    frame_v5))

        # Second sample: primary PSD truth/v19a frame. Smoke-only (no golden
        # numbers published for this pair); proves the reader handles it too.
        truth_p = self._require(_p(REL["truth_primary"]), "truth_primary")
        frame_p = self._require(_p(REL["frame_primary"]), "frame_primary")
        with self.subTest(sample="primary_v19a", check="parity_parses"):
            pp = parity.compute_parity(truth_p, frame_p, "L0_primary")
            self.assertEqual(pp["canvas"], GOLDEN["psd"]["biaodian"]["canvas"],
                             _msg("primary.canvas", pp["canvas"],
                                  GOLDEN["psd"]["biaodian"]["canvas"], frame_p))
            self.assertGreaterEqual(pp["global"]["mae"], 0.0,
                                    _msg("primary.mae", pp["global"]["mae"],
                                         ">=0", frame_p))
        _safe_print("T4 measured=%s golden=%s zero_regression=%s" % (
            _ascii(_json(measured)),
            _ascii(_json({k: g[k] for k in ("mae", "ssim_lum_global",
                                            "le8_pct", "gt48_pct")})),
            _ascii(_json({"mean_channel": z["mean_channel"],
                          "max_channel": z["max_channel"], "pass": z["pass"]}))))

    # ------------------------------------------------------------------ T5
    def test_chinese_space_path(self):
        samples = [
            PSD["biaodian"],
            PSD["junei"],
            _p(REL["truth_junei"]),
            "D:/AE PS 工具/含 空格/中文 图层 复件.psd",
        ]
        for s in samples:
            with self.subTest(sample=_ascii(s)):
                encoded = ae_headless.q(s)
                self.assertEqual(unquote(encoded), s,
                                 _msg("q round-trip", unquote(encoded), s))
                self.assertTrue(
                    all(ord(c) < 128 for c in encoded),
                    _ascii("q output not pure ASCII: %s" % encoded))
                _safe_print("T5 q(%s)=%s" % (_ascii(s), encoded))

        # config.json is the ONLY place allowed to carry machine absolute
        # paths; scan every new module's source (package-root *.py).
        py_files = sorted(PACKAGE_ROOT.glob("*.py"))
        with self.subTest(check="python_sources_found"):
            self.assertGreater(len(py_files), 0,
                               _msg("scanned *.py count", len(py_files), ">0"))
        for py in py_files:
            with self.subTest(source=_ascii(str(py))):
                text = py.read_text(encoding="utf-8", errors="replace")
                self.assertNotIn(
                    "E:/2026/", text,
                    _ascii("measured=contains literal E:/2026/ golden=absent "
                           "file=%s" % py))
        with self.subTest(check="config_json_is_not_a_module"):
            self.assertFalse((PACKAGE_ROOT / "config.json") in py_files,
                             "config.json must stay outside the *.py scan")
        _safe_print("T5 scanned=%d .py files, literal E:/2026/ absent" % len(py_files))

    # ------------------------------------------------------------------ T6
    def test_fail_closed(self):
        missing = [
            str(AE_ROOT / "__l0_absent__" / "no such 文件.psd"),
            str(AE_ROOT / "definitely_absent_L0.psd"),
        ]
        for p in missing:
            with self.subTest(sample=_ascii(p)):
                r = descriptor.probe(p)
                self.assertEqual(r["status"], "FAIL_CLOSED",
                                 _msg("status", r["status"], "FAIL_CLOSED", p))
                self.assertIn("PSD_NOT_FOUND", r["fail_closed_reasons"],
                              _msg("fail_closed_reasons",
                                   r["fail_closed_reasons"],
                                   "contains PSD_NOT_FOUND", p))
                _safe_print("T6 %s measured=%s golden=%s" % (
                    _ascii(p), _ascii(_json(r)),
                    "status=FAIL_CLOSED reasons=[PSD_NOT_FOUND]"))

        cfg = config.load_config(environ={})
        pr = self.probes.get("junei") or {"layers": []}
        ctx = rules.RuleContext(probe_result=pr, evidence={},
                                config=cfg, profile="detect")
        out = rules.evaluate(ctx)
        with self.subTest(check="registry_size"):
            self.assertEqual(out["total_rules"], len(rules.RULES),
                             _msg("total_rules", out["total_rules"],
                                  len(rules.RULES)))
            self.assertEqual(len(out["records"]), len(rules.RULES),
                             _msg("records", len(out["records"]),
                                  len(rules.RULES)))
        for rec in out["records"]:
            with self.subTest(rule=rec["id"], profile=out["profile"]):
                self.assertIsNone(
                    rec["action_plan"],
                    _msg("%s.action_plan" % rec["id"], rec["action_plan"],
                         None))
                self.assertTrue(
                    bool(rec["skip_reason"]),
                    _msg("%s.skip_reason" % rec["id"], rec["skip_reason"],
                         "non-empty"))
        _safe_print("T6 detect skip_reasons=%s" % _ascii(_json(
            {r["id"]: r["skip_reason"] for r in out["records"]})))

    # ------------------------------------------------------------------ T7
    def test_config_precedence(self):
        file_cfg = json.loads(
            (PACKAGE_ROOT / "config.json").read_text(encoding="utf-8-sig"))
        file_value = config.get(file_cfg, "env.afterfx_path")
        cases = [
            ("cli_over_env",
             {"overrides": {"env.afterfx_path": "CLI"},
              "environ": {"PSP_AFTERFX_PATH": "ENV"}}, "CLI"),
            ("env_over_file",
             {"environ": {"PSP_AFTERFX_PATH": "ENV"}}, "ENV"),
            ("file_default", {"environ": {}}, file_value),
        ]
        for label, kwargs, golden in cases:
            with self.subTest(case=label):
                measured = config.get(config.load_config(**kwargs),
                                      "env.afterfx_path")
                self.assertEqual(measured, golden,
                                 _msg("env.afterfx_path[%s]" % label,
                                      measured, golden))
                _safe_print("T7 %s measured=%s golden=%s" % (
                    label, _ascii(measured), _ascii(golden)))

    # ------------------------------------------------------------------ T8
    def test_manifest_coverage(self):
        g = GOLDEN["manifest"]
        m = manifest.build_manifest(str(AE_ROOT))
        s = m["summary"]
        prior = _read_json(REL["artifacts_manifest"])
        ps = prior["summary"]
        # The golden number is a 54-AEP SNAPSHOT (artifacts_manifest.json).
        # Other runs may add AEPs to the tree afterwards; those are detected
        # and printed explicitly, never silently folded into the golden count.
        prior_paths = [a["path"].replace("\\", "/") for a in prior["artifacts"]]
        cur_paths = [a["path"].replace("\\", "/") for a in m["artifacts"]]
        added = sorted(set(cur_paths) - set(prior_paths))
        removed = sorted(set(prior_paths) - set(cur_paths))
        golden_set = set(prior_paths)
        subset = [a for a in m["artifacts"]
                  if a["path"].replace("\\", "/") in golden_set]
        subset_status = {}
        for a in subset:
            subset_status[a["status"]] = subset_status.get(a["status"], 0) + 1

        checks = [
            ("artifacts_manifest.total_aep", ps["total_aep"], g["total_aep"]),
            ("artifacts_manifest.recommended", ps["by_status"]["recommended"],
             g["recommended"]),
            ("artifacts_manifest.rejected", ps["by_status"]["rejected"],
             g["rejected"]),
            ("artifacts_manifest.sha256_failures",
             len(ps["sha256_failures"]), g["sha256_failures"]),
            ("summary.by_status.recommended", s["by_status"]["recommended"],
             g["recommended"]),
            ("summary.by_status.rejected", s["by_status"]["rejected"],
             g["rejected"]),
            ("summary.sha256_failures", len(s["sha256_failures"]),
             g["sha256_failures"]),
            ("golden_scope.total_aep", len(subset), g["total_aep"]),
            ("golden_scope.removed", removed, []),
            ("golden_scope.by_status", subset_status, ps["by_status"]),
            ("summary.total_aep(live)", s["total_aep"],
             g["total_aep"] + len(added)),
        ]
        for label, measured, golden in checks:
            with self.subTest(check=label):
                self.assertEqual(
                    measured, golden,
                    _ascii("%s: measured=%r golden=%r added=%s path=%s" % (
                        label, measured, golden, _ascii(_json(added)),
                        str(AE_ROOT))))
        if added:
            _safe_print("T8 ENV DRIFT: %d AEP(s) added after golden snapshot "
                        "(excluded from the 54-AEP golden scope): %s" % (
                            len(added), _ascii(_json(added))))
        _safe_print("T8 measured=%s golden=%s added=%s" % (
            _ascii(_json({"total_aep_live": s["total_aep"],
                          "total_aep_golden_scope": len(subset),
                          "by_status": s["by_status"],
                          "sha256_failures": len(s["sha256_failures"])})),
            _ascii(_json(g)), _ascii(_json(added))))


class L1AEOnlyTests(unittest.TestCase):
    """L1: default SKIPPED. Never starts AfterFX when skipped."""

    @unittest.skipUnless(ALLOW_AE, "L1 requires PSP_ALLOW_AE=1 (read-only GUI AE process snapshot)")
    def test_l1_gui_process_snapshot(self):
        cfg = config.load_config(environ={})
        # READ-ONLY Get-Process via the package helper; run() is never called,
        # so no AfterFX process is launched by this test.
        runner = ae_headless.AEHeadless(cfg, "L0_L1_SNAPSHOT")
        snap = runner.snapshot_gui()
        self.assertIsInstance(snap, list, _msg("snapshot type", type(snap), list))
        for entry in snap:
            with self.subTest(pid=entry.get("id")):
                self.assertIn("handle", entry)
        _safe_print("L1 GUI AE process snapshot: %d process(es)" % len(snap))

    @unittest.skipUnless(ALLOW_AE, "L1 requires PSP_ALLOW_AE=1 (cold-start run by controller)")
    def test_l1_cold_start_placeholder(self):
        self.assertEqual(os.environ.get("PSP_ALLOW_AE"), "1",
                         "cold-start placeholder requires PSP_ALLOW_AE=1")
        _safe_print("L1 cold-start run requires --allow-ae; executed by the "
                    "controller under guardrails. This test never starts AfterFX.")


if __name__ == "__main__":
    unittest.main()
