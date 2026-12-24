# -*- coding: utf-8 -*-
"""psd_ae_parity - single CLI entry point.

    python -m psd_ae_parity.psd_ae_parity inspect --psd <any path> --out <dir>
    python -m psd_ae_parity.psd_ae_parity run      --psd <any path> --out <dir> --allow-ae
    python -m psd_ae_parity.psd_ae_parity rebuild  --psd <any path> --out <dir> --allow-ae [--passthrough auto]
    python -m psd_ae_parity.psd_ae_parity verify   --truth <png> --ref-frame <tif> --new-frame <tif>
    python -m psd_ae_parity.psd_ae_parity manifest --ae-root <dir> --out <json>
    python -m psd_ae_parity.psd_ae_parity init [--out <config.json>] [--dry-run]

`init` is the one-time setup on a NEW machine: it detects the local AE 2027,
PowerShell and Temp paths and writes ./psd-ae-parity.config.json, which every
later command reads automatically. No AI model and no MCP server needed.

No hardcoded PSD path, tag, comp name, AEP path or baseline metric.
All machine paths come from config.json / PSP_* env / CLI flags.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import uuid
from typing import Any, Dict, List, Optional

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from psd_ae_parity import config as cfgmod          # noqa: E402
from psd_ae_parity import descriptor, geometry, parity, rules  # noqa: E402
from psd_ae_parity import ae_headless, importer, renderer  # noqa: E402

try:
    from psd_ae_parity import manifest as manifestmod
except Exception:  # manifest module may be delivered separately
    manifestmod = None


def _abs(path: str) -> str:
    return os.path.abspath(path).replace("\\", "/")


def _write_json(path: str, obj: Any) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=1)
    return _abs(path)


def _new_run_dir(out_root: str) -> str:
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    run_id = stamp + "_" + uuid.uuid4().hex[:8]
    path = _abs(os.path.join(out_root, "13_toolchain_runs", run_id))
    for sub in ("probe", "aep", "renders", "report", "log"):
        os.makedirs(os.path.join(path, sub), exist_ok=True)
    return path


def _overrides(args) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if getattr(args, "afterfx", None):
        out["env.afterfx_path"] = args.afterfx
    if getattr(args, "temp_root", None):
        out["env.temp_root"] = args.temp_root
    if getattr(args, "profile", None):
        out["rules.default_profile"] = args.profile
    return out


def _print(obj: Any) -> None:
    try:
        print(json.dumps(obj, ensure_ascii=False, indent=1))
    except UnicodeEncodeError:
        print(json.dumps(obj, ensure_ascii=True, indent=1))


# --------------------------------------------------------------------------
def cmd_inspect(args) -> int:
    cfg = cfgmod.load_config(args.config, _overrides(args))
    run_dir = _new_run_dir(args.out)
    result: Dict[str, Any] = {
        "command": "inspect", "config_version": cfg.get("version"),
        "profile": args.profile or cfgmod.get(cfg, "rules.default_profile", "safe"),
        "run_dir": run_dir, "ae_launched": False,
    }
    probe_result = descriptor.probe(args.psd, hash_source=args.hash_source)
    result["probe"] = {k: v for k, v in probe_result.items() if k != "layers"}
    _write_json(os.path.join(run_dir, "probe", "descriptor_full.json"), probe_result)
    ctx = rules.RuleContext(probe_result=probe_result, evidence={},
                            config=cfg, profile="detect")
    evaluation = rules.evaluate(ctx)
    result["rules"] = evaluation
    _write_json(os.path.join(run_dir, "probe", "rules.json"), evaluation)

    if args.ae_tsv and probe_result["status"] == "OK":
        plan = geometry.plan_from_sources(args.psd, probe_result, args.ae_tsv)
        result["geometry"] = {k: v for k, v in plan.items() if k != "candidates"}
        result["geometry"]["candidate_count"] = len(plan["candidates"])
        _write_json(os.path.join(run_dir, "probe", "geometry.json"), plan)
    report = _write_json(os.path.join(run_dir, "report", "inspect.json"), result)
    _print({"status": probe_result["status"], "report": report,
            "layers": probe_result.get("structure", {}).get("total_layers", 0),
            "fail_closed_reasons": probe_result["fail_closed_reasons"],
            "rule_hits": {r["id"]: r["hit_count"] for r in evaluation["records"]},
            "geometry_status": result.get("geometry", {}).get("status"),
            "ae_launched": False})
    return 0 if probe_result["status"] == "OK" else 2


# --------------------------------------------------------------------------
def cmd_run(args) -> int:
    cfg = cfgmod.load_config(args.config, _overrides(args))
    run_dir = _new_run_dir(args.out)
    run_id = os.path.basename(run_dir)
    report: Dict[str, Any] = {
        "command": "run", "run_id": run_id, "run_dir": run_dir,
        "psd": _abs(args.psd), "allow_ae": bool(args.allow_ae),
        "profile": args.profile or cfgmod.get(cfg, "rules.default_profile", "safe"),
        "steps": [], "verdict": "NOT_RUN",
    }
    probe_result = descriptor.probe(args.psd)
    _write_json(os.path.join(run_dir, "probe", "descriptor_full.json"), probe_result)
    report["probe_status"] = probe_result["status"]
    report["fail_closed_reasons"] = probe_result["fail_closed_reasons"]
    if probe_result["status"] != "OK":
        report["verdict"] = "FAIL_CLOSED"
        _write_json(os.path.join(run_dir, "report", "run_result.json"), report)
        _print({"verdict": "FAIL_CLOSED",
                "reasons": probe_result["fail_closed_reasons"]})
        return 2

    if not args.allow_ae:
        ctx = rules.RuleContext(probe_result=probe_result, config=cfg,
                                profile="detect")
        report["rules"] = rules.evaluate(ctx)
        report["verdict"] = "INSPECT_ONLY__AE_NOT_ALLOWED"
        report["note"] = ("--allow-ae is required to launch After Effects. "
                          "GUI AE instances with unsaved work are protected by "
                          "the -m -noui -r + windowless-only cleanup rails.")
        _write_json(os.path.join(run_dir, "report", "run_result.json"), report)
        _print({"verdict": report["verdict"], "run_dir": run_dir})
        return 0

    # ---- AE pipeline ------------------------------------------------------
    from psd_tools import PSDImage
    truth_path = os.path.join(run_dir, "probe", "truth_composite.png")
    try:
        psd = PSDImage.open(args.psd, parse_limits=descriptor.LIMITS)
        psd.topil().save(truth_path)
        report["truth"] = _abs(truth_path)
    except Exception as exc:
        report["verdict"] = "TRUTH_EXPORT_FAILED"
        report["error"] = str(exc)
        _write_json(os.path.join(run_dir, "report", "run_result.json"), report)
        _print({"verdict": report["verdict"], "error": str(exc)})
        return 3

    head = ae_headless.AEHeadless(cfg, run_id)
    aep_in = os.path.join(run_dir, "aep", run_id + "_import.aep")
    tsv_in = os.path.join(run_dir, "probe", run_id + "_structure.tsv")
    log_in = os.path.join(run_dir, "log", run_id + "_import.log")
    imp = importer.import_psd(head, args.psd, aep_in, tsv_in, log_in, run_id,
                              cfgmod.get(cfg, "ae.import_as", "COMP_CROPPED_LAYERS"))
    report["steps"].append({"step": "import_psd", "ok": imp["ok"],
                            "returncode": imp.get("returncode"),
                            "isolation_abort": imp.get("isolation_abort"),
                            "gui_unchanged": imp.get("gui_unchanged")})
    if not imp["ok"]:
        report["verdict"] = "IMPORT_FAILED"
        head.purge_temp()
        _write_json(os.path.join(run_dir, "report", "run_result.json"), report)
        _print({"verdict": report["verdict"], "log_tail": imp.get("log_text", "")[-800:]})
        return 4

    dump = importer.dump_structure(head, aep_in, tsv_in,
                                   os.path.join(run_dir, "log", run_id + "_dump.log"),
                                   run_id)
    report["steps"].append({"step": "dump_structure", "ok": dump["ok"]})
    geom = geometry.plan_from_sources(args.psd, probe_result, tsv_in) if dump["ok"] else {}
    _write_json(os.path.join(run_dir, "probe", "geometry.json"), geom)
    evidence = {"geometry_plan": geom.get("primary_plan") or {}}
    ctx = rules.RuleContext(probe_result=probe_result, evidence=evidence,
                            config=cfg, profile=report["profile"])
    evaluation = rules.evaluate(ctx)
    report["rules"] = evaluation
    _write_json(os.path.join(run_dir, "probe", "rules.json"), evaluation)

    comp = args.comp or os.path.splitext(os.path.basename(args.psd))[0]
    base_out = os.path.join(run_dir, "renders", run_id + "_baseline")
    if args.skip_render:
        report["verdict"] = "IMPORT_ONLY__RENDER_SKIPPED"
        report["final_aep"] = _abs(aep_in)
        head.purge_temp()
        _write_json(os.path.join(run_dir, "report", "run_result.json"), report)
        _print({"verdict": report["verdict"], "run_dir": run_dir,
                "final_aep": report["final_aep"]})
        return 0

    base_render = renderer.render_frame(
        head, aep_in, comp, base_out,
        os.path.join(run_dir, "log", run_id + "_render_baseline.log"), run_id)
    report["steps"].append({"step": "render_baseline", "ok": base_render["ok"]})

    current_aep = aep_in
    accepted: List[Dict[str, Any]] = []
    if not base_render["frame"]:
        report["verdict"] = "BASELINE_RENDER_FAILED"
    if base_render["frame"]:
        base_parity = parity.compute_parity(truth_path, base_render["frame"],
                                            "baseline")
        _write_json(os.path.join(run_dir, "report", "parity_baseline.json"),
                    base_parity)
        for rec in evaluation["records"]:
            plan = rec.get("action_plan")
            if not plan:
                continue
            tag = rec["id"].lower()
            out_aep = os.path.join(run_dir, "aep", run_id + "_" + tag + ".aep")
            applied: Dict[str, Any] = {"ok": False}
            if plan["kind"] == "geometry_mask_intersect":
                gp = geom.get("primary_plan") or {}
                applied = importer.apply_geometry(
                    head, current_aep, out_aep, gp.get("comp_id", 0),
                    gp.get("layer_index", 0), gp.get("mask_index", 0),
                    gp.get("x1", 0), gp.get("y1", 0),
                    gp.get("x2", 0), gp.get("y2", 0),
                    os.path.join(run_dir, "log", run_id + "_" + tag + ".log"),
                    run_id)
            elif plan["kind"] == "disable_layers":
                names = []
                by_id = {L["id"]: L for L in probe_result["layers"]}
                for target in plan["targets"]:
                    layer = by_id.get(target if isinstance(target, int) else -1)
                    if layer:
                        names.append({"kind": "DISABLE_BY_NAME",
                                      "name": layer["name"]})
                plan_path = os.path.join(run_dir, "probe", run_id + "_actions.txt")
                importer.write_action_plan(plan_path, names)
                applied = importer.apply_actions(
                    head, current_aep, out_aep, plan_path,
                    os.path.join(run_dir, "log", run_id + "_" + tag + ".log"),
                    run_id)
            if not applied.get("ok"):
                report["steps"].append({"step": "apply_" + tag, "ok": False,
                                        "reason": "JSX_FAILED_OR_SKIPPED"})
                continue
            out_frame = os.path.join(run_dir, "renders", run_id + "_" + tag)
            rr = renderer.render_frame(
                head, out_aep, comp, out_frame,
                os.path.join(run_dir, "log", run_id + "_render_" + tag + ".log"),
                run_id)
            if not rr["frame"]:
                report["steps"].append({"step": "render_" + tag, "ok": False})
                continue
            pr = parity.compute_parity(truth_path, rr["frame"], tag)
            zr = parity.zero_regression(truth_path, base_render["frame"],
                                        rr["frame"])
            _write_json(os.path.join(run_dir, "report", "parity_" + tag + ".json"), pr)
            accepted_ok = bool(zr["pass"] and
                               pr["global"]["mae"] < base_parity["global"]["mae"] and
                               pr["global"]["ssim_lum_global"] >
                               base_parity["global"]["ssim_lum_global"])
            report["steps"].append({
                "step": "ab_" + tag, "ok": accepted_ok,
                "mae_before": base_parity["global"]["mae"],
                "mae_after": pr["global"]["mae"],
                "ssim_before": base_parity["global"]["ssim_lum_global"],
                "ssim_after": pr["global"]["ssim_lum_global"],
                "degraded_px": zr["mean_channel"]["degraded_px"],
                "skip_reason": None if accepted_ok else "GATE_FAIL"})
            if accepted_ok:
                current_aep = out_aep
                accepted.append({"rule": rec["id"], "aep": _abs(out_aep),
                                 "frame": _abs(rr["frame"])})
    report["accepted_actions"] = accepted
    report["final_aep"] = _abs(current_aep)
    if report["verdict"] != "BASELINE_RENDER_FAILED":
        report["verdict"] = "PASS" if accepted else "NO_ACTION_ACCEPTED"
    head.purge_temp()
    _write_json(os.path.join(run_dir, "report", "run_result.json"), report)
    _print({"verdict": report["verdict"], "run_dir": run_dir,
            "final_aep": report["final_aep"],
            "accepted": [a["rule"] for a in accepted],
            "steps": report["steps"]})
    return 0


# --------------------------------------------------------------------------
def cmd_rebuild(args) -> int:
    """W5: structure rebuild (extract -> plan -> psd2ae_build.jsx) - the panel default."""
    from psd_ae_parity.rebuild import pipeline
    cfg = cfgmod.load_config(args.config, _overrides(args))
    report = pipeline.run_rebuild(args.psd, args.out, cfg,
                                  passthrough=args.passthrough,
                                  allow_ae=bool(args.allow_ae),
                                  skip_render=bool(args.skip_render))
    _print(pipeline.cli_summary(report))
    return int(report.get("exit_code", 1))


# --------------------------------------------------------------------------
def cmd_verify(args) -> int:
    pr = parity.compute_parity(args.truth, args.new_frame, "verify")
    zr = parity.zero_regression(args.truth, args.ref_frame, args.new_frame)
    out = {"parity": pr, "zero_regression": zr, "pass": zr["pass"]}
    path = _write_json(args.out or os.path.join(
        os.path.dirname(_abs(args.new_frame)), "verify.json"), out)
    _print({"report": path, "mae": pr["global"]["mae"],
            "ssim": pr["global"]["ssim_lum_global"],
            "degraded_px": zr["mean_channel"]["degraded_px"],
            "degraded_px_max_channel": zr["max_channel"]["degraded_px"],
            "pass": zr["pass"]})
    return 0 if zr["pass"] else 1


def cmd_init(args) -> int:
    """One-time per-machine setup: detect AE/PowerShell/Temp, write config."""
    detected = cfgmod.detect_runtime()
    cfg = cfgmod.build_local_config()
    out = _abs(args.out or cfgmod.local_config_path())
    result: Dict[str, Any] = {
        "command": "init",
        "detected": detected,
        "afterfx_found": bool(detected["env.afterfx_path"]),
        "config_path": None if args.dry_run else out,
        "written": False,
        "hint": ("Every later command reads ./psd-ae-parity.config.json "
                 "automatically. Put the file elsewhere only if you also "
                 "pass --config <path>."),
    }
    if not args.dry_run:
        path, size = cfgmod.write_config_file(out, cfg)
        loaded = cfgmod.load_config(path)
        result["written"] = True
        result["bytes"] = size
        result["config_valid_json"] = True
        result["loaded_afterfx"] = cfgmod.get(loaded, "env.afterfx_path")
        result["loaded_powershell"] = cfgmod.get(loaded, "env.powershell_path")
        result["loaded_temp_root"] = cfgmod.get(loaded, "env.temp_root")
    _print(result)
    return 0 if result["afterfx_found"] else 3


def cmd_manifest(args) -> int:
    if manifestmod is None:
        _print({"error": "manifest.py unavailable"})
        return 5
    data = manifestmod.build_manifest(_abs(args.ae_root))
    path = _write_json(_abs(args.out), data)
    _print({"report": path, "summary": data["summary"]})
    return 0


# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="psd_ae_parity",
        description="Descriptor-driven PSD -> After Effects render parity toolkit")
    parser.add_argument("--config", default=None, help="config.json path")
    parser.add_argument("--afterfx", default=None, help="override AfterFX.exe path")
    parser.add_argument("--temp-root", dest="temp_root", default=None)
    parser.add_argument("--profile", default=None,
                        help="rules profile: detect / safe / strict")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="read-only descriptor + rule probe, no AE")
    p.add_argument("--psd", required=True)
    p.add_argument("--out", required=True, help="output ROOT dir")
    p.add_argument("--ae-tsv", dest="ae_tsv", default=None,
                   help="optional existing AE C/L/M dump for geometry gate")
    p.add_argument("--hash-source", dest="hash_source", action="store_true")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("run", help="full pipeline (requires --allow-ae)")
    p.add_argument("--psd", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--comp", default=None, help="top comp name (default: PSD stem)")
    p.add_argument("--allow-ae", dest="allow_ae", action="store_true")
    p.add_argument("--skip-render", dest="skip_render", action="store_true")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("rebuild",
                       help="structure rebuild into a new .aep (requires --allow-ae to launch AE)")
    p.add_argument("--psd", required=True)
    p.add_argument("--out", required=True, help="output ROOT dir")
    p.add_argument("--passthrough", default="auto",
                   choices=("auto", "isolate", "collapse", "distribute"),
                   help="pass-through group strategy (default: auto)")
    p.add_argument("--allow-ae", dest="allow_ae", action="store_true")
    p.add_argument("--skip-render", dest="skip_render", action="store_true")
    p.set_defaults(func=cmd_rebuild)

    p = sub.add_parser("verify", help="zero-regression A/B on existing frames")
    p.add_argument("--truth", required=True)
    p.add_argument("--ref-frame", dest="ref_frame", required=True)
    p.add_argument("--new-frame", dest="new_frame", required=True)
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("manifest", help="classify all AEP artifacts")
    p.add_argument("--ae-root", dest="ae_root", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_manifest)

    p = sub.add_parser("init", help="one-time setup: detect this machine and write a local config")
    p.add_argument("--out", default=None,
                   help="config path (default: ./psd-ae-parity.config.json)")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="show detected paths without writing a file")
    p.set_defaults(func=cmd_init)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
