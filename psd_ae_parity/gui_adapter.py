# -*- coding: utf-8 -*-
"""GUI adapter: run the CLI, watch files for progress, aggregate a plain view.

Contract with the AE panel worker (gui_worker.StateMirror) or any queue consumer:

    adapter = GuiAdapter(pkg_parent, out_root, event_queue)
    adapter.start(psd_path, mode="rebuild")     # W5 panel default
    adapter.start(psd_path, repair=True)        # legacy: mode="native"
    adapter.start(psd_path)                     # legacy: mode="inspect"

Modes (MODES): "rebuild" = CLI `rebuild --allow-ae --passthrough auto` (structure
rebuild into a new .aep), "native" = CLI `run --allow-ae` (AE's own PSD import +
safe repair), "inspect" = CLI `inspect` (read-only, no AE).
    adapter.cancel()
    adapter.is_running()

Events put on event_queue (plain dicts):
    {"type": "stage",     "index": 1..4, "say": "...", "total": n}
    {"type": "note",      "say": "..."}
    {"type": "done",      "view": {...}}
    {"type": "error",     "say": "...", "next": "...", "lamp": "red", "detail": "..."}
    {"type": "cancelled", "say": "...", "next": "..."}

SAFETY CONTRACT (P0 incident, 2026-11-30):
    * cancel() terminates ONLY the python subprocess created here.
    * This module NEVER enumerates, filters or terminates any Adobe host
      process. The kernel's own preflight PID protection remains the sole
      owner of host-process cleanup.
    * Progress comes from FILE SYSTEM events, NEVER from intermediate stdout.
      The CLI emits one multi-line JSON at process exit (run --allow-ae emits
      nothing while working), so stdout is parsed exactly once, in full.
    * The CLI kernel, rules, gates and guardrails are NOT modified. This
      module is a pure presentation adapter.
"""
from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
PKG_PARENT = os.path.dirname(HERE)
RUNS_DIRNAME = "13_toolchain_runs"
MODES = ("rebuild", "native", "inspect")
DEFAULT_MODE = "rebuild"
AE_MODES = ("rebuild", "native")          # the only modes that pass --allow-ae
LAST_ERROR_NAME = "panel_last_error.txt"


def default_pkg_parent() -> str:
    return PKG_PARENT.replace("\\", "/")


def default_out_root() -> str:
    return os.path.join(PKG_PARENT, "output", "ae_parity").replace("\\", "/")


# --------------------------------------------------------------------------
# Plain language. Two sentences per outcome: (what happened, what to do next).
# --------------------------------------------------------------------------
PLAIN: Dict[str, Tuple[str, str]] = {
    "OK": ("我看清楚啦，这张图可以比",
           "选「照着 PS 图层重新搭工程」，再点「开始」"),
    "PASS": ("做好啦，我改了一处，没有让任何地方变差",
             "点「导入工程」看看结果"),
    "NO_ACTION_ACCEPTED": ("我检查过了，没找到能安全改的地方，所以没动它",
                           "点「看报告」看细节"),
    "FAIL_CLOSED": ("这张图里没有 PS 自己画的成品图，我没法比颜色",
                    "换一张用「最大兼容性」保存的 PSD"),
    "TRUTH_EXPORT_FAILED": ("这张 PSD 我读不出来",
                            "换一张 PSD 再试一次"),
    "IMPORT_FAILED": ("AE 这会儿读不动这个文件",
                      "先选「只看一眼」试试"),
    "BASELINE_RENDER_FAILED": ("AE 没能画出这一张",
                               "再试一次，或者点「看报告」"),
    "INSPECT_ONLY__AE_NOT_ALLOWED": ("我只看了图，没让 AE 画",
                                     "选「AE 自己的导入」再来一次"),
    "AE_NOT_FOUND": ("我没找到 After Effects",
                     "装好 After Effects 再试，或者先选「只看一眼」"),
    "IMPORT_ONLY__RENDER_SKIPPED": ("工程做好了，但没画出图",
                                    "再试一次"),
    # ---- W5 rebuild mode ----
    "REBUILT": ("做好啦，我照着 PS 的图层在 AE 里重新搭了一份工程",
                "点「导入工程」看看结果"),
    "REBUILT__RENDER_SKIPPED": ("工程搭好了，这次没让 AE 画一张来打分",
                                "点「导入工程」看看结果"),
    "REBUILT__RENDER_FAILED": ("工程搭好了，但 AE 没能画出这一张，所以没打分",
                               "点「导入工程」直接看；想知道原因点「看出错记录」"),
    "REBUILD_PLAN_ONLY__AE_NOT_ALLOWED": ("我只把图层拆好了，没让 AE 搭工程",
                                          "再点一次「开始」试试"),
    "PSD_NOT_FOUND": ("没找到这张 PSD",
                      "确认文件还在原来的位置，再拖一次"),
    "EXTRACT_FAILED": ("这张 PSD 我拆不开",
                       "点「看出错记录」看原因，或者选「AE 自己的导入」再试"),
    "PLAN_FAILED": ("图层拆出来了，但我没排好 AE 里的结构",
                    "点「看出错记录」看原因，或者选「AE 自己的导入」再试"),
    "BUILD_FAILED": ("AE 没能把工程搭起来",
                     "点「看出错记录」看原因，或者选「AE 自己的导入」再试"),
    "CLI_CRASHED": ("后台刚开始干活就出错停下了",
                    "点「看出错记录」看原因，再试一次"),
}


def plain_for(verdict: str) -> Tuple[str, str]:
    return PLAIN.get(verdict, ("出了点小问题，我停下来了",
                              "点「看报告」看细节，或者再试一次"))


def score_label(score: Optional[int]) -> str:
    if score is None:
        return "还没比"
    if score >= 95:
        return "很像"
    if score >= 80:
        return "有点不一样"
    return "差得有点多"


# --------------------------------------------------------------------------
# Progress: file-system predicates only. No stdout is read for progress.
# --------------------------------------------------------------------------
def _has(run_dir: str, sub: str, pattern: str) -> bool:
    return bool(glob.glob(os.path.join(run_dir, sub, pattern)))


STAGE_DEFS: Dict[str, List[Tuple[int, str, Any]]] = {
    "rebuild": [
        (1, "正在把图层一层层拆出来",
         lambda d: os.path.isfile(os.path.join(d, "probe", "extract", "scene.json"))),
        (2, "正在排好 AE 里的结构，然后让 After Effects 在后台搭工程",
         lambda d: os.path.isfile(os.path.join(d, "probe", "plan", "build_plan.txt"))),
        (3, "工程搭好了，正在让 After Effects 画一张来对一对",
         lambda d: _has(d, "aep", "*_rebuild.aep")),
        (4, "正在把结果收好",
         lambda d: os.path.isfile(os.path.join(d, "report", "run_result.json"))),
    ],
    "inspect": [
        (1, "正在看图里有什么",
         lambda d: os.path.isfile(os.path.join(d, "probe", "descriptor_full.json"))),
        (4, "正在把结果收好",
         lambda d: os.path.isfile(os.path.join(d, "report", "inspect.json"))),
    ],
    "run": [
        (1, "正在看图里有什么",
         lambda d: os.path.isfile(os.path.join(d, "probe", "descriptor_full.json"))),
        (2, "正在让 After Effects 画一张",
         lambda d: (_has(d, "log", "*_import.log") and
                    _has(d, "log", "*_render_baseline.log"))),
        (3, "正在两张图对一对",
         lambda d: _has(d, "report", "parity_*.json")),
        (4, "正在把结果收好",
         lambda d: os.path.isfile(os.path.join(d, "report", "run_result.json"))),
    ],
}


def _parse_json(text: str) -> Optional[Dict[str, Any]]:
    if not text or not text.strip():
        return None
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except (ValueError, TypeError):
        pass
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(text[start:end + 1])
            return obj if isinstance(obj, dict) else None
        except (ValueError, TypeError):
            return None
    return None


def _read_json(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            obj = json.load(handle)
        return obj if isinstance(obj, dict) else None
    except (OSError, ValueError, UnicodeError):
        return None


def _norm(path: str) -> str:
    return os.path.abspath(path).replace("\\", "/")


# --------------------------------------------------------------------------
class GuiAdapter:
    """Owns exactly one CLI subprocess and one file watcher thread."""

    def __init__(self, pkg_parent: str, out_root: str, event_queue) -> None:
        self.pkg_parent = _norm(pkg_parent)
        self.out_root = _norm(out_root)
        self.q = event_queue
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
        self._stop = threading.Event()
        self._cancelled = False

    # -- public API ---------------------------------------------------------
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self, psd_path: str, repair: bool = False,
              mode: Optional[str] = None) -> None:
        if self.is_running():
            return
        if mode is None:                      # legacy API: repair flag only
            mode = "native" if repair else "inspect"
        if mode not in MODES:
            raise ValueError("mode must be one of %s" % (MODES,))
        self._cancelled = False
        self._proc = None
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._work, args=(_norm(psd_path), mode),
            daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        """Stop waiting. Terminate ONLY the python process created here.

        No Adobe host process is ever enumerated, filtered or terminated by
        the UI layer. Host cleanup belongs exclusively to ae_headless.py.
        """
        if not self.is_running():
            return
        self._cancelled = True
        self._stop.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
        self._emit({"type": "cancelled",
                    "say": "已经停下来啦。",
                    "next": "可以再点一次「开始」，或者点「再来一张」。"})

    # -- internals ----------------------------------------------------------
    def _emit(self, event: Dict[str, Any]) -> None:
        try:
            self.q.put_nowait(event)
        except Exception:
            pass

    def _base_cmd(self) -> List[str]:
        return [sys.executable, "-m", "psd_ae_parity.psd_ae_parity"]

    def _env(self) -> Dict[str, str]:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONPATH"] = (self.pkg_parent + os.pathsep +
                             env.get("PYTHONPATH", ""))
        return env

    def _popen_kw(self) -> Dict[str, Any]:
        kw: Dict[str, Any] = {
            "cwd": self.pkg_parent,
            "env": self._env(),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if os.name == "nt":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return kw

    def _run_cli(self, argv: List[str]) -> str:
        """Synchronous helper for short commands (init / verify)."""
        try:
            done = subprocess.run(self._base_cmd() + argv,
                                  **self._popen_kw())
            return done.stdout or ""
        except (OSError, subprocess.SubprocessError):
            return ""

    def _ensure_config(self) -> Tuple[bool, bool]:
        """Silently create the per-machine config once; report AE presence."""
        cfg_path = os.path.join(self.pkg_parent, "psd-ae-parity.config.json")
        if not os.path.isfile(cfg_path):
            self._run_cli(["init", "--out", _norm(cfg_path)])
        cfg = _read_json(cfg_path)
        if not cfg:
            return False, False
        ae = os.environ.get("PSP_ENV_AFTERFX_PATH") or str((cfg.get("env") or {}).get("afterfx_path") or "")
        return True, bool(ae) and os.path.isfile(ae)

    def _run_dirs(self, runs_root: str) -> List[str]:
        try:
            return [os.path.join(runs_root, name)
                    for name in os.listdir(runs_root)
                    if os.path.isdir(os.path.join(runs_root, name))]
        except OSError:
            return []

    def _newest_run_dir(self, runs_root: str,
                        before: set) -> Optional[str]:
        fresh = [d for d in self._run_dirs(runs_root)
                 if os.path.basename(d) not in before]
        if not fresh:
            return None
        return _norm(max(fresh, key=lambda p: os.path.getmtime(p)))

    def _watch(self, runs_root: str, before: set, sub: str) -> None:
        defs = STAGE_DEFS[sub]
        seen = set()
        deadline = time.time() + 1800
        while not self._stop.is_set() and time.time() < deadline:
            for run_dir in self._run_dirs(runs_root):
                if os.path.basename(run_dir) in before:
                    continue
                for index, say, test in defs:
                    key = (run_dir, index)
                    if key in seen:
                        continue
                    try:
                        ready = test(run_dir)
                    except OSError:
                        ready = False
                    if ready:
                        seen.add(key)
                        self._emit({"type": "stage", "index": index,
                                    "say": say, "total": len(defs)})
            time.sleep(0.4)

    def cli_command(self, mode: str, psd: str) -> List[str]:
        """argv for one panel run. Only AE_MODES may add --allow-ae."""
        cmd = self._base_cmd()
        if mode == "native":
            cmd += ["--profile", "safe"]
        sub = {"rebuild": "rebuild", "native": "run"}.get(mode, "inspect")
        cmd += [sub, "--psd", psd, "--out", self.out_root]
        if mode == "rebuild":
            cmd += ["--passthrough", "auto"]
        if mode in AE_MODES:
            cmd += ["--allow-ae"]
        return cmd

    def _work(self, psd: str, mode: str) -> None:
        try:
            _, ae_found = self._ensure_config()
            if mode in AE_MODES and not ae_found:
                say, nxt = plain_for("AE_NOT_FOUND")
                self._emit({"type": "error", "say": say, "next": nxt,
                            "lamp": "red", "detail": "afterfx_path missing"})
                return

            sub = {"rebuild": "rebuild", "native": "run"}.get(mode, "inspect")
            runs_root = os.path.join(self.out_root, RUNS_DIRNAME)
            os.makedirs(runs_root, exist_ok=True)
            before = {os.path.basename(d) for d in self._run_dirs(runs_root)}

            cmd = self.cli_command(mode, psd)

            self._emit({"type": "note", "say": ("我开始拆图层啦" if mode == "rebuild"
                                                else "我开始看啦")})
            proc = subprocess.Popen(cmd, **self._popen_kw())
            self._proc = proc
            watcher = threading.Thread(
                target=self._watch, args=(runs_root, before, sub),
                daemon=True)
            watcher.start()
            stdout, stderr = proc.communicate()
            self._stop.set()
            watcher.join(timeout=2.0)

            if self._cancelled:
                return
            view = self._aggregate(sub, stdout or "", stderr or "",
                                   proc.returncode, runs_root, before)
            self._emit({"type": "done", "view": view})
        except Exception as exc:                       # pragma: no cover
            say, nxt = plain_for("UNKNOWN")
            log = self._save_last_error("worker exception", repr(exc), "")
            self._emit({"type": "error", "say": say, "next": nxt,
                        "lamp": "red", "detail": repr(exc), "log_path": log})

    def _save_last_error(self, title: str, stdout: str, stderr: str) -> Optional[str]:
        """Never fail silently: keep what the CLI said in a readable text file."""
        path = os.path.join(self.out_root, RUNS_DIRNAME, LAST_ERROR_NAME)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("== %s ==\n%s\n\n== stdout ==\n%s\n\n== stderr ==\n%s\n" % (
                    title, time.strftime("%Y-%m-%d %H:%M:%S"),
                    stdout or "", stderr or ""))
            return _norm(path)
        except OSError:
            return None

    # -- result aggregation -------------------------------------------------
    def _aggregate_rebuild(self, data: Dict[str, Any], make, run_dir: str) -> Dict[str, Any]:
        verdict = str(data.get("verdict") or "UNKNOWN")
        report = data.get("report")
        report = _norm(report) if report else None
        log = data.get("log")
        log = _norm(log) if log else None
        struct = data.get("structure") or {}
        structure = ""
        if struct.get("comps") is not None:
            structure = "AE 里搭了 %s 个合成、%s 层" % (struct.get("comps"),
                                                   struct.get("layers"))
        aep = data.get("final_aep")
        if verdict in ("PSD_NOT_FOUND", "EXTRACT_FAILED", "PLAN_FAILED",
                       "BUILD_FAILED", "AE_NOT_FOUND") or not aep:
            say, nxt = plain_for(verdict)
            if not log:
                log = report
            if log:
                nxt = nxt + "。出错记录在：" + log
            return make(verdict, "red", say=say, next=nxt, report_path=report,
                        log_path=log, structure=structure)
        score: Optional[int] = None
        if isinstance(data.get("score_0_100"), (int, float)):
            score = int(data["score_0_100"])
        lamp = "green" if verdict == "REBUILT" else "yellow"
        extra = {}
        if data.get("project_bpc") == 16:
            structure = "工程 16 位（16 bpc）· PNG 素材 8 位 · " + structure
            extra["depth_info"] = {k: data[k] for k in (
                "source_depth", "requested_bpc", "project_bpc", "precision_mode", "raster_asset_bpc")}
        return make(verdict, lamp, score_0_100=score, score_label=score_label(score), **extra,
                    final_aep_path=_norm(aep),
                    report_path=report, log_path=log, structure=structure)

    def _frames(self, run_dir: str) -> List[str]:
        found: List[str] = []
        for pattern in ("*.tif", "*.tiff", "*.png", "*.TIF", "*.PNG"):
            found.extend(glob.glob(os.path.join(run_dir, "renders", pattern)))
        return sorted({_norm(p) for p in found})

    def _aggregate(self, sub: str, stdout: str, stderr: str, rc: int,
                   runs_root: str, before: set) -> Dict[str, Any]:
        data = _parse_json(stdout) or {}
        report_path = data.get("report")
        if data.get("run_dir"):
            run_dir = _norm(data["run_dir"])
        elif report_path:
            run_dir = _norm(os.path.dirname(os.path.dirname(report_path)))
        else:
            run_dir = self._newest_run_dir(runs_root, before) or ""
        detail: Dict[str, Any] = {"stdout": data,
                                  "stderr_tail": stderr[-600:],
                                  "returncode": rc}

        def make(verdict: str, lamp: str, **extra) -> Dict[str, Any]:
            say, nxt = plain_for(verdict)
            base = {"verdict": verdict, "score_0_100": None,
                    "score_label": score_label(None), "lamp": lamp,
                    "say": say, "next": nxt, "layers": None,
                    "final_aep_path": None,
                    "report_path": None, "run_dir": run_dir or None,
                    "log_path": None, "structure": "", "detail": detail}
            base.update(extra)
            return base

        if not data:
            log = self._save_last_error("CLI %s returncode=%s" % (sub, rc),
                                        stdout, stderr)
            if sub == "rebuild":
                return make("CLI_CRASHED", "red", log_path=log)
            return make("UNKNOWN", "red",
                        say="我没看懂这次的结果，先停下来了",
                        next="点「看报告」看细节，或者再试一次",
                        log_path=log)

        # ---- W5 structure rebuild -----------------------------------------
        if sub == "rebuild":
            return self._aggregate_rebuild(data, make, run_dir)

        # ---- read-only inspection -----------------------------------------
        if sub == "inspect":
            if data.get("status") != "OK":
                return make("FAIL_CLOSED", "red",
                            report_path=_norm(report_path) if report_path else None)
            layers = int(data.get("layers") or 0)
            say = "我看清楚啦，一共 %d 层，这张图可以比" % layers
            _, nxt = plain_for("OK")
            return make("OK", "green", say=say, layers=layers,
                        report_path=_norm(report_path) if report_path else None)

        # ---- full AE run ---------------------------------------------------
        verdict = str(data.get("verdict") or "UNKNOWN")
        run_result_path = (os.path.join(run_dir, "report", "run_result.json")
                           if run_dir else "")
        run_result = _read_json(run_result_path) if run_result_path else None
        if run_result:
            detail["run_result"] = run_result

        if verdict in ("FAIL_CLOSED", "TRUTH_EXPORT_FAILED",
                       "IMPORT_FAILED", "BASELINE_RENDER_FAILED",
                       "IMPORT_ONLY__RENDER_SKIPPED",
                       "INSPECT_ONLY__AE_NOT_ALLOWED"):
            return make(verdict, "red",
                        report_path=_norm(run_result_path) if run_result_path else None)

        truth = os.path.join(run_dir, "probe", "truth_composite.png") if run_dir else ""
        frames = self._frames(run_dir) if run_dir else []
        score: Optional[int] = None
        if truth and os.path.isfile(truth) and frames:
            baseline = next((f for f in frames
                             if "baseline" in os.path.basename(f).lower()),
                            frames[0])
            accepted = (run_result or {}).get("accepted_actions") or []
            candidate = accepted[-1].get("frame") if accepted else None
            final = (_norm(candidate) if candidate and os.path.isfile(candidate)
                     else baseline)
            vout = self._run_cli([
                "verify", "--truth", _norm(truth),
                "--ref-frame", baseline, "--new-frame", final,
                "--out", _norm(os.path.join(run_dir, "report", "verify_gui.json"))])
            vdata = _parse_json(vout) or {}
            if vdata:
                detail["verify"] = vdata
            ssim = vdata.get("ssim")
            if isinstance(ssim, (int, float)):
                score = int(round(float(ssim) * 100))

        lamp = "green" if verdict == "PASS" else "yellow"
        return make(verdict, lamp,
                    score_0_100=score, score_label=score_label(score),
                    final_aep_path=data.get("final_aep"),
                    report_path=_norm(run_result_path) if run_result_path else None)
