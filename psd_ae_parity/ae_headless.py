# -*- coding: utf-8 -*-
"""Shared AE headless isolation layer.

Replaces the six copy-pasted q()/clean_headless()/run_ae()/append_log()
implementations in the old experiment runners with ONE guarded implementation,
and replaces nine different JSX config layouts with ONE ASCII `KEY|VALUE`
contract.

Hard rails (non-negotiable, verified in prior stages):
  * AfterFX.exe -m -noui -r <pure-ASCII temp JSX>
  * Chinese / space paths percent-encoded, decoded by JSX decodeURI()
  * JSX must never call app.newProject(); ISOLATION_ABORT on non-empty project
  * cleanup kills ONLY NEW, windowless, title-less processes launched by
    THIS session. Every PID present at the pinned preflight, and every PID
    ever observed with a main window/title, is protected unconditionally.
    (P0 incident: a GUI AE with unsaved work transiently reported handle 0
     and was killed by the legacy handle-only heuristic.)
  * stdout/stderr DEVNULL (64 KB pipe deadlock was observed in the old runs)
  * try/finally removes temp artifacts; the FROZEN protected PID set is
    compared before/after, never a live handle-filtered read
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.parse
from typing import Any, Dict, List, Optional

# Keys whose values are paths/names and MUST be percent-encoded.
PATH_KEYS = {
    "PSD", "AEP_IN", "AEP_OUT", "COMP", "OUTBASE", "LOG", "TSV",
    "MATTE", "PLAN_PATH", "MATTE_NAME", "DISABLE_NAMES", "IMPORT_AS",
}
BOOTSTRAP_TOKEN = "@@BOOTSTRAP@@"
# Both token spellings are accepted: the earlier JSX contract used
# __CONFIG_PATH__ inside the first-line comment and reads $.fileName.
BOOTSTRAP_TOKENS = (BOOTSTRAP_TOKEN, "__CONFIG_PATH__")


def q(value: str) -> str:
    """Percent-encode a path, keeping '/' and ':' readable for JSX decodeURI."""
    return urllib.parse.quote(str(value), safe="/:")


def ascii_only(text: str, label: str) -> None:
    bad = [(i, ord(c)) for i, c in enumerate(text) if ord(c) >= 128]
    if bad:
        raise ValueError(f"{label} is not pure ASCII: first non-ASCII at "
                         f"index {bad[0][0]} (code {bad[0][1]})")


class AEHeadless:
    def __init__(self, cfg: Dict[str, Any], run_id: str,
                 jsx_dir: Optional[str] = None):
        self.cfg = cfg
        self.run_id = str(run_id)
        self.afterfx = str(cfg["env"]["afterfx_path"])
        self.powershell = str(cfg["env"]["powershell_path"])
        self.temp_root = str(cfg["env"]["temp_root"])
        self.headless_args = list(cfg["env"]["headless_args"])
        self.launch_timeout = int(cfg["env"]["launch_timeout_s"])
        self.clean_timeout = int(cfg["env"]["cleanup_timeout_s"])
        self.devnull = bool(cfg["env"].get("stdio_devnull", True))
        self.guardrails = cfg.get("guardrails", {})
        self.jsx_dir = jsx_dir or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "jsx")
        self.temp_files: List[str] = []
        self.events: List[str] = []
        # P0 FIX (2026-11-30): MainWindowHandle alone is NOT a safe kill
        # criterion. A GUI instance can transiently report handle 0 (it did,
        # and was killed by the legacy cleanup logic). Protect every PID that
        # existed BEFORE our launch, plus every PID that ever had a window.
        self.protected_pids: set = set()
        self.before_pids: set = set()
        self._preflight_done = False
        self._pinned = False
        self.before_snapshot: List[Dict[str, Any]] = []
        self.protected_snapshot: List[Dict[str, Any]] = []
        self._ever_windowed: set = set()
        for mandatory in ("require_isolation_abort", "kill_only_windowless",
                          "kill_only_new_windowless", "protect_preexisting_pids"):
            if self.guardrails.get(mandatory, True) is False:
                raise ValueError(mandatory + " cannot be disabled")
        if self.headless_args != ["-m", "-noui", "-r"]:
            raise ValueError("headless_args must be exactly ['-m','-noui','-r']")
        # Freeze ONE protection set for the whole session at construction
        # time. Re-reading per launch is exactly what lost the GUI PID in the
        # P0 incident when its window handle transiently read 0.
        self.pin_preflight()

    # ------------------------------------------------------------------ PS
    def _ps(self, script: str, timeout: int = 30) -> str:
        try:
            proc = subprocess.run(
                [self.powershell, "-NoProfile", "-NonInteractive",
                 "-Command", script],
                capture_output=True, timeout=timeout)
            return ((proc.stdout or b"") + (proc.stderr or b"")).decode(
                "utf-8", errors="replace")
        except Exception as exc:
            return "PS_ERROR " + str(exc)

    def snapshot_all(self) -> List[Dict[str, Any]]:
        """READ-ONLY: ALL AfterFX processes, including temporary handle==0."""
        script = ("$p = @(Get-Process -Name AfterFX -ErrorAction SilentlyContinue);"
                  "if($p.Count -eq 0){'[]'}else{"
                  "$p | Select-Object Id,MainWindowHandle,MainWindowTitle | "
                  "ConvertTo-Json -Compress}")
        out = self._ps(script, 20).strip()
        try:
            data = json.loads(out)
        except Exception:
            return []
        if isinstance(data, dict):
            data = [data]
        rows = [{"id": int(d.get("Id", 0)),
                 "handle": int(d.get("MainWindowHandle", 0)),
                 "title": str(d.get("MainWindowTitle", ""))}
                for d in data if isinstance(d, dict)]
        # Any PID ever seen with a window OR a title is a GUI instance and
        # stays protected for the whole session, even if a later read shows
        # handle 0 / empty title.
        for row in rows:
            if row["handle"] != 0 or row["title"].strip():
                self._ever_windowed.add(row["id"])
        return rows

    def snapshot_gui(self) -> List[Dict[str, Any]]:
        """Backward-compatible alias for ALL processes (no handle filtering)."""
        return self.snapshot_all()

    def gui_entries(self) -> List[Dict[str, Any]]:
        return [p for p in self.snapshot_all() if p["handle"] != 0]

    def preflight(self, force: bool = False) -> Dict[str, Any]:
        """Freeze the set of PIDs that must NEVER be killed by this run.

        Once pinned, EVERY launch reuses the frozen snapshot. Re-reading a
        live, handle-filtered process list per launch is precisely what let a
        pre-existing GUI PID drop out of protection in the P0 incident.
        """
        if self._pinned and not force:
            return {"all": list(self.before_snapshot),
                    "protected": sorted(self.protected_pids),
                    "before": sorted(self.before_pids), "pinned": True}
        now = self.snapshot_all()
        self.before_snapshot = list(now)
        self.before_pids = {p["id"] for p in now}
        self.protected_snapshot = [p for p in now if p["handle"] != 0]
        self.protected_pids = {p["id"] for p in self.protected_snapshot}
        self._preflight_done = True
        snap = {"all": now, "protected": sorted(self.protected_pids),
                "before": sorted(self.before_pids), "pinned": self._pinned}
        self.events.append("PREFLIGHT protected=" + str(snap["protected"]))
        return snap

    def pin_preflight(self) -> Dict[str, Any]:
        """Freeze ONE protection set for the entire multi-launch session."""
        self._pinned = False
        snap = self.preflight(force=True)
        self._pinned = True
        self.events.append("PINNED_PREFLIGHT before=" +
                           str(sorted(self.before_pids)))
        return snap

    @staticmethod
    def _ps_array(values) -> str:
        nums = sorted(int(v) for v in values)
        return "@(" + ",".join(str(n) for n in nums) + ")"

    def cleanup(self, phase: str = "run") -> str:
        """Kill ONLY NEW, windowless, title-less instances launched by us.

        Never kills any PID that existed at the pinned preflight, nor any PID
        that ever had a main window/title, even if a later read shows handle 0.
        """
        if not self._preflight_done:
            self.preflight()
        # Union of three independent protection sources; any one is enough.
        protect = self._ps_array(self.protected_pids | self._ever_windowed |
                                 self.before_pids)
        before = self._ps_array(self.before_pids)
        script = (
            f"$protect = {protect}; $before = {before};"
            "$ps = @(Get-Process -Name AfterFX -ErrorAction SilentlyContinue);"
            "$kill = @($ps | Where-Object { ($_.Id -notin $protect) "
            "-and ($_.Id -notin $before) -and ($_.MainWindowHandle -eq 0) "
            "-and (-not $_.MainWindowTitle) });"
            "foreach($p in $kill){ try { Stop-Process -Id $p.Id -Force "
            "-ErrorAction Stop; Write-Output ('KILLED_OWN_HEADLESS ' + $p.Id) } "
            "catch { Write-Output ('KILL_FAILED ' + $p.Id) } };"
            "foreach($p in $ps){ if(($p.Id -in $protect) -or ($p.Id -in $before))"
            "{ Write-Output ('PROTECTED ' + $p.Id + ' hwnd=' + "
            "$p.MainWindowHandle) } };"
            "if($kill.Count -eq 0){ Write-Output 'NO_NEW_HEADLESS' }")
        out = self._ps(script, self.clean_timeout).strip()
        self.events.append(f"cleanup[{phase}]: {out[:400]}")
        return out

    def postflight(self, before: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Compare by PROTECTED PID, not by a transient window handle."""
        after_all = self.snapshot_all()
        after_by_id = {p["id"]: p for p in after_all}
        missing = [p for p in before if p["id"] not in after_by_id]
        changed = [p for p in before
                   if p["id"] in after_by_id
                   and after_by_id[p["id"]]["title"] != p["title"]]
        return {"gui_before": before, "gui_after_all": after_all,
                "missing_pids": [p["id"] for p in missing],
                "title_changed_pids": [p["id"] for p in changed],
                "gui_unchanged": not missing and not changed}

    # -------------------------------------------------------------- config
    def _write(self, path: str, text: str, label: str) -> str:
        ascii_only(text, label)
        with open(path, "w", encoding="ascii", newline="\n") as handle:
            handle.write(text)
        self.temp_files.append(path)
        return path

    def write_config(self, values: Dict[str, Any], tag: str,
                     extra_path_keys=()) -> Dict[str, str]:
        """ONE config format: `KEY|VALUE` lines + a one-line bootstrap."""
        keys = set(PATH_KEYS) | set(extra_path_keys)
        lines: List[str] = []
        for key, value in values.items():
            if value is None:
                continue
            text = str(value).replace("\\", "/")
            if key in keys:
                text = q(text)
            lines.append(f"{key}|{text}")
        cfg_text = "\n".join(lines) + "\n"
        cfg_path = os.path.join(self.temp_root,
                                f"psp_{self.run_id}_{tag}_cfg.txt").replace("\\", "/")
        boot_path = os.path.join(self.temp_root,
                                 f"psp_{self.run_id}_{tag}_boot.txt").replace("\\", "/")
        self._write(cfg_path, cfg_text, f"cfg[{tag}]")
        self._write(boot_path, f"CONFIG_PATH={cfg_path}\n", f"boot[{tag}]")
        return {"config": cfg_path, "bootstrap": boot_path}

    def stage_jsx(self, template_name: str, tag: str,
                  bootstrap_path: str) -> str:
        src = os.path.join(self.jsx_dir, template_name)
        with open(src, "r", encoding="ascii") as handle:
            text = handle.read()
        # Bundle the same ES3 classifier used by the interactive panel. Keep
        # the first-line bootstrap and avoid a second script path in the AEP.
        marker = "// @include-psd-layer-labels"
        if marker in text:
            labels = os.path.join(os.path.dirname(__file__), "ae_panel", "jsx", "label_links.jsx")
            with open(labels, encoding="ascii") as shared:
                text = text.replace(marker, shared.read())
        ascii_only(text, f"template[{template_name}]")
        found = [t for t in BOOTSTRAP_TOKENS if t in text]
        if not found:
            raise ValueError(f"{template_name} lacks a bootstrap token "
                             f"{BOOTSTRAP_TOKENS}")
        if "app.newProject" in text:
            raise ValueError(f"{template_name} violates never_new_project guard")
        for token in found:
            text = text.replace(token, bootstrap_path.replace("\\", "/"))
        ascii_only(text, f"staged[{template_name}]")
        dest = os.path.join(self.temp_root,
                            f"psp_{self.run_id}_{tag}_{template_name}").replace("\\", "/")
        return self._write(dest, text, f"jsx[{tag}]")

    # --------------------------------------------------------------- launch
    def run(self, template_name: str, values: Dict[str, Any], tag: str,
            log_path: Optional[str] = None) -> Dict[str, Any]:
        """Full guarded invocation. Returns structured evidence, never raises."""
        pre = self.preflight()
        # Use the FROZEN protected snapshot. A live handle-filtered read can
        # silently drop a GUI PID whose handle transiently reads 0 (P0).
        gui_before = (list(self.protected_snapshot) if self._pinned else
                      [p for p in pre["all"] if p["id"] in self.protected_pids])
        result: Dict[str, Any] = {"template": template_name, "tag": tag,
                                  "gui_before": gui_before,
                                  "protected_pids": sorted(self.protected_pids),
                                  "before_pids": sorted(self.before_pids),
                                  "pinned_preflight": self._pinned,
                                  "isolation_abort": False,
                                  "gui_unchanged": None}
        try:
            paths = self.write_config(values, tag)
            jsx = self.stage_jsx(template_name, tag, paths["bootstrap"])
            cmd = [self.afterfx] + self.headless_args + [jsx]
            t0 = time.time()
            proc = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL if self.devnull else None,
                stderr=subprocess.DEVNULL if self.devnull else None,
                timeout=self.launch_timeout)
            result["returncode"] = int(proc.returncode)
            result["elapsed_s"] = round(time.time() - t0, 2)
            result["cmd"] = cmd[:4] + ["<ascii-temp-jsx>"]
            result["jsx_path"] = jsx
            result["config_path"] = paths["config"]
            log_text = ""
            log_file = log_path or values.get("LOG")
            if log_file and os.path.isfile(str(log_file)):
                with open(str(log_file), "r", encoding="utf-8",
                          errors="replace") as handle:
                    log_text = handle.read()
            result["log_text"] = log_text
            result["isolation_abort"] = "ISOLATION_ABORT" in log_text
            result["done"] = "DONE" in log_text
        except Exception as exc:
            result["error"] = str(exc)
            result["returncode"] = -1
            result["log_text"] = ""
        finally:
            self.cleanup(tag)
            if log_path and os.path.isdir(os.path.dirname(log_path)):
                try:
                    with open(log_path + ".headless.json", "w",
                              encoding="utf-8") as handle:
                        json.dump({"events": self.events,
                                   "gui_before": gui_before},
                                  handle, ensure_ascii=False, indent=1)
                except OSError:
                    pass
            post = self.postflight(gui_before)
            result["gui_after"] = post["gui_after_all"]
            result["missing_pids"] = post["missing_pids"]
            result["title_changed_pids"] = post["title_changed_pids"]
            result["gui_unchanged"] = post["gui_unchanged"]
            if not result["gui_unchanged"]:
                self.events.append("CRITICAL: protected GUI AE process changed "
                                   + str(post["missing_pids"]))
        return result

    def purge_temp(self) -> int:
        removed = 0
        for path in self.temp_files:
            try:
                if os.path.isfile(path):
                    os.remove(path)
                    removed += 1
            except OSError:
                pass
        self.temp_files = []
        return removed
