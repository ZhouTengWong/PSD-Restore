# -*- coding: utf-8 -*-
"""W5: one-shot rebuild pipeline used by the CLI `rebuild` sub-command (and the AE panel).

    python -m psd_ae_parity.psd_ae_parity rebuild --psd <psd> --out <root> --allow-ae
           [--passthrough auto|isolate|collapse|distribute] [--skip-render]

Steps (each writes into ONE run dir  <out>/13_toolchain_runs/<run_id>/):
  probe/truth_composite.png   psd_tools composite (optional; only for the score)
  probe/extract/scene.json    rebuild.extract  (read-only PSD)
  probe/plan/build_plan.txt   rebuild.plan.make_plan(passthrough=auto by default)
  aep/<run_id>_rebuild.aep    psd2ae_build.jsx in ONE headless AE (SerialHeadless)
  renders/<run_id>_rebuild_*  render_frame.jsx (same SerialHeadless session)
  report/run_result.json      everything above + verdict + metrics

Safety: AE is only launched through ae_serial.SerialHeadless wrapping ae_headless.AEHeadless
(pinned preflight PID protection, -m -noui -r, kills only NEW windowless processes of
its own session). This module itself never enumerates or terminates any process.

Verdicts / exit codes:
  REBUILT 0, REBUILT__RENDER_SKIPPED 0, REBUILT__RENDER_FAILED 0 (the .aep is usable),
  REBUILD_PLAN_ONLY__AE_NOT_ALLOWED 0, PSD_NOT_FOUND 2, EXTRACT_FAILED 3, PLAN_FAILED 3,
  BUILD_FAILED 4, AE_NOT_FOUND 5.
"""
from __future__ import annotations

import datetime
import json
import os
import traceback
import uuid
from typing import Any, Callable, Dict, List, Optional

PASSTHROUGH_CHOICES = ("auto", "isolate", "collapse", "distribute")
DEFAULT_PASSTHROUGH = "auto"
RUNS_DIRNAME = "13_toolchain_runs"

EXIT = {
    "REBUILT": 0, "REBUILT__RENDER_SKIPPED": 0, "REBUILT__RENDER_FAILED": 0,
    "REBUILD_PLAN_ONLY__AE_NOT_ALLOWED": 0, "PSD_NOT_FOUND": 2,
    "EXTRACT_FAILED": 3, "PLAN_FAILED": 3, "BUILD_FAILED": 4, "AE_NOT_FOUND": 5,
}


def _abs(path: str) -> str:
    return os.path.abspath(path).replace("\\", "/")


def _write_json(path: str, obj: Any) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=1, default=str)
    return _abs(path)


def new_run_dir(out_root: str) -> str:
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = _abs(os.path.join(out_root, RUNS_DIRNAME,
                             stamp + "_" + uuid.uuid4().hex[:8]))
    for sub in ("probe", "aep", "renders", "report", "log"):
        os.makedirs(os.path.join(path, sub), exist_ok=True)
    return path


def _tail(text: str, n: int = 14) -> List[str]:
    return (text or "").strip().splitlines()[-n:]


# --------------------------------------------------------------- metrics
def load_rgba(path: str):
    """RGBA float array. AE TIFFs carry ExtraSamples=0, so read the raw strip."""
    import numpy as np
    from PIL import Image
    with Image.open(path) as im:
        if im.format == "TIFF":
            tags = im.tag_v2
            spp, comp = int(tags.get(277, 3)), int(tags.get(259, 1))
            offs = tags.get(273)
            if spp == 4 and comp == 1 and offs and len(offs) == 1:
                width, height = im.size
                with open(path, "rb") as fh:
                    fh.seek(int(offs[0]))
                    raw = fh.read(width * height * 4)
                if len(raw) == width * height * 4:
                    return np.frombuffer(raw, np.uint8).reshape(
                        height, width, 4).astype(np.float64)
        return np.asarray(im.convert("RGBA")).astype(np.float64)


def content_metrics(frame_path: str, ref_path: str) -> Dict[str, Any]:
    """W4/VERIFY convention: both premultiplied onto black (AE frame already is),
    content = reference alpha > 0, RGB abs diff averaged without rounding."""
    import numpy as np
    a, r = load_rgba(frame_path), load_rgba(ref_path)
    if a.shape != r.shape:
        return {"error": "shape mismatch %s vs %s" % (a.shape, r.shape)}
    ar = a[..., :3]
    rr = r[..., :3] * r[..., 3:4] / 255.0
    d = np.abs(ar - rr)
    per = d.max(axis=-1)
    content = r[..., 3] > 0
    out: Dict[str, Any] = {"convention": "premult-black, content=ref alpha>0, noround",
                           "full_rgb_mae": round(float(d.mean()), 4),
                           "full_gt16_pct": round(100.0 * float((per > 16).mean()), 4)}
    if content.any():
        out["content_rgb_mae"] = round(float(d[content].mean()), 4)
        out["content_gt16_pct"] = round(100.0 * float((per[content] > 16).mean()), 4)
        out["content_max"] = int(round(float(per[content].max())))
        out["content_px"] = int(content.sum())
    return out


def score_from_metrics(metrics: Dict[str, Any]) -> Optional[int]:
    """Panel score 0-100 = share of content pixels with no visible difference
    (max channel diff <= 16). None when there is nothing to compare."""
    pct = (metrics or {}).get("content_gt16_pct")
    if not isinstance(pct, (int, float)):
        return None
    return max(0, min(100, int(round(100.0 - float(pct)))))


# --------------------------------------------------------------- pipeline
def default_headless_factory(cfg: Dict[str, Any], run_id: str):
    from psd_ae_parity.ae_headless import AEHeadless
    from psd_ae_parity.ae_serial import SerialHeadless
    return SerialHeadless(AEHeadless(cfg, run_id), wait_timeout_s=240)


def run_rebuild(psd: str, out_root: str, cfg: Dict[str, Any], *,
                passthrough: str = DEFAULT_PASSTHROUGH, allow_ae: bool = False,
                skip_render: bool = False,
                headless_factory: Optional[Callable[[Dict[str, Any], str], Any]] = None,
                ) -> Dict[str, Any]:
    """Run the whole rebuild; never raises. Returns the report (also on disk)."""
    if passthrough not in PASSTHROUGH_CHOICES:
        raise ValueError("passthrough must be one of %s" % (PASSTHROUGH_CHOICES,))
    run_dir = new_run_dir(out_root)
    run_id = os.path.basename(run_dir)
    result_path = os.path.join(run_dir, "report", "run_result.json")
    report: Dict[str, Any] = {
        "command": "rebuild", "run_id": run_id, "run_dir": run_dir,
        "psd": _abs(psd), "passthrough": passthrough, "allow_ae": bool(allow_ae),
        "skip_render": bool(skip_render), "steps": [], "verdict": "NOT_RUN",
        "final_aep": None, "log": None, "error": None,
        "report": _abs(result_path),
    }

    def finish(verdict: str, **extra) -> Dict[str, Any]:
        report.update(extra)
        report["verdict"] = verdict
        report["exit_code"] = EXIT.get(verdict, 1)
        _write_json(result_path, report)
        return report

    if not os.path.isfile(psd):
        return finish("PSD_NOT_FOUND", error="PSD not found: %s" % psd)

    # 1) reference composite (optional, only used for the score / reference layer)
    truth = os.path.join(run_dir, "probe", "truth_composite.png")
    try:
        from psd_tools import PSDImage
        from psd_ae_parity import descriptor
        PSDImage.open(psd, parse_limits=descriptor.LIMITS).topil().convert("RGBA").save(truth)
        report["truth"] = _abs(truth)
    except Exception as exc:  # non-fatal
        truth = ""
        report["steps"].append({"step": "truth", "ok": False, "error": repr(exc)})

    # 2) extract (read-only PSD)
    from psd_ae_parity.rebuild import extract as rb_extract
    from psd_ae_parity.rebuild import plan as rb_plan
    scene_dir = os.path.join(run_dir, "probe", "extract")
    try:
        scene = rb_extract.extract(psd, scene_dir)
        doc = scene.get("document") or {}
        if doc.get("depth") == 16 and doc.get("color_mode") == "RGB":
            report.update(source_depth=16, requested_bpc=16, precision_mode="raster_8bit",
                          raster_asset_bpc=8)
        report["steps"].append({"step": "extract", "ok": True,
                                "summary": scene.get("summary"),
                                "problems": len(scene.get("problems") or [])})
    except Exception as exc:
        tb = os.path.join(run_dir, "log", "extract_error.txt")
        with open(tb, "w", encoding="utf-8") as fh:
            fh.write(traceback.format_exc())
        report["steps"].append({"step": "extract", "ok": False})
        return finish("EXTRACT_FAILED", error=repr(exc), log=_abs(tb))

    # 3) plan
    plan_dir = os.path.join(run_dir, "probe", "plan")
    try:
        stats = rb_plan.make_plan(os.path.join(scene_dir, "scene.json"), plan_dir,
                                  reference_png=truth or None, passthrough=passthrough)
        report["plan"] = {"plan_path": _abs(stats["plan_path"]),
                          "root_comp": stats["root_comp"], "comps": stats["comps"],
                          "layers": stats["layers"], "counts": stats["counts"],
                          "passthrough_decisions": [
                              {k: d.get(k) for k in ("id", "name", "mode", "reason")}
                              for d in stats.get("passthrough_decisions") or []]}
        report["steps"].append({"step": "plan", "ok": True})
    except Exception as exc:
        tb = os.path.join(run_dir, "log", "plan_error.txt")
        with open(tb, "w", encoding="utf-8") as fh:
            fh.write(traceback.format_exc())
        report["steps"].append({"step": "plan", "ok": False})
        return finish("PLAN_FAILED", error=repr(exc), log=_abs(tb))

    if not allow_ae:
        return finish("REBUILD_PLAN_ONLY__AE_NOT_ALLOWED",
                      note="--allow-ae is required to launch the background After Effects.")

    afterfx = str((cfg.get("env") or {}).get("afterfx_path") or "")
    if headless_factory is None and not (afterfx and os.path.isfile(afterfx)):
        return finish("AE_NOT_FOUND", error="AfterFX.exe not found: %r" % afterfx)

    # 4) build in ONE background AE (serialised, GUI PIDs protected)
    factory = headless_factory or default_headless_factory
    aep = os.path.join(run_dir, "aep", run_id + "_rebuild.aep")
    build_log = os.path.join(run_dir, "log", run_id + "_build.log")
    report["log"] = _abs(build_log)
    try:
        head = factory(cfg, run_id)
    except Exception as exc:
        report["steps"].append({"step": "build", "ok": False})
        return finish("BUILD_FAILED", error="headless AE session failed: %r" % exc)
    try:
        res = head.run("psd2ae_build.jsx",
                       {**({"BPC": 16} if report.get("requested_bpc") == 16 else {}),
                        "PLAN_PATH": _abs(stats["plan_path"]), "AEP_OUT": _abs(aep),
                        "STRICT": "0", "LOG": _abs(build_log), "TAG": "build",
                        "RUN_ID": run_id}, "build", _abs(build_log))
        log_text = res.get("log_text") or ""
        ok = bool(res.get("done") and not res.get("isolation_abort")
                  and os.path.isfile(aep))
        report["steps"].append({
            "step": "build", "ok": ok, "returncode": res.get("returncode"),
            "elapsed_s": res.get("elapsed_s"), "gui_unchanged": res.get("gui_unchanged"),
            "isolation_abort": res.get("isolation_abort"),
            "serial_wait": res.get("serial_wait"), "log_tail": _tail(log_text)})
        if res.get("gui_unchanged") is False:
            report["critical"] = "protected GUI AE process changed: %s" % res.get("missing_pids")
        if not ok:
            errs = [ln for ln in log_text.splitlines() if "ERROR" in ln]
            why = (res.get("error") or (errs[-1] if errs else "")
                   or ("no build log written" if not log_text else "build did not finish"))
            return finish("BUILD_FAILED", error=why)
        if report.get("requested_bpc") == 16:
            from .bpc import verify_depth
            if not verify_depth(report, log_text.splitlines()):
                return finish("BUILD_FAILED", error="未确认 AE 工程位深为 16 位")
        report["final_aep"] = _abs(aep)
        if skip_render:
            return finish("REBUILT__RENDER_SKIPPED")

        # 5) render one frame for the score
        from psd_ae_parity import renderer
        outbase = os.path.join(run_dir, "renders", run_id + "_rebuild")
        rr = renderer.render_frame(head, aep, stats["root_comp"], outbase,
                                   os.path.join(run_dir, "log", run_id + "_render.log"),
                                   run_id)
        report["steps"].append({"step": "render", "ok": bool(rr.get("ok")),
                                "returncode": rr.get("returncode"),
                                "gui_unchanged": rr.get("gui_unchanged"),
                                "frame": rr.get("frame")})
        if rr.get("gui_unchanged") is False:
            report["critical"] = "protected GUI AE process changed: %s" % rr.get("missing_pids")
        frame = rr.get("frame")
        if not frame:
            return finish("REBUILT__RENDER_FAILED",
                          error="render produced no frame (see %s)" %
                          _abs(os.path.join(run_dir, "log", run_id + "_render.log")))
        report["frame"] = frame
        if truth:
            try:
                report["metrics"] = content_metrics(frame, truth)
                report["score_0_100"] = score_from_metrics(report["metrics"])
            except Exception as exc:
                report["metrics"] = {"error": repr(exc)}
        return finish("REBUILT")
    finally:
        try:
            head.purge_temp()
        except Exception:
            pass


def cli_summary(report: Dict[str, Any]) -> Dict[str, Any]:
    """The single JSON object printed on stdout (parsed once by gui_adapter)."""
    keys = ("verdict", "exit_code", "run_dir", "report", "final_aep", "log", "error",
            "passthrough", "frame", "truth", "metrics", "score_0_100",
            "critical", "source_depth", "requested_bpc", "project_bpc", "precision_mode", "raster_asset_bpc")
    out = {k: report.get(k) for k in keys if report.get(k) is not None}
    plan = report.get("plan") or {}
    if plan:
        out["structure"] = {"comps": plan.get("comps"), "layers": plan.get("layers"),
                            "root_comp": plan.get("root_comp")}
    return out
