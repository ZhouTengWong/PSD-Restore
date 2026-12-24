# -*- coding: utf-8 -*-
"""Serialised launches on top of AEHeadless (wrapper layer; ae_headless.py is unchanged).

Problem: launching AfterFX.exe -m -noui -r while a previous headless instance that we
started is still shutting down makes the new launch fail (observed returncode -1).
AEHeadless has no waiting mechanism, so this wrapper adds one:

  * Before every launch it WAITS (read-only polling, never kills) until every headless
    AfterFX process that this tool launched earlier has exited. "Launched by us" is
    recorded in a small ledger (pid + process start time, so a recycled PID is never
    mistaken for ours) shared across Python sessions.
  * A PID that has (or ever had) a main window / title is a GUI instance and is never
    waited on, recorded or touched. Pre-existing processes not in the ledger are
    ignored (the GUI AE of the user, or anything we did not start).
  * After every launch, new windowless AfterFX processes that appeared during the run
    are added to the ledger and waited on until they exit (AEHeadless.cleanup() already
    kills only NEW windowless processes of its own session; this wrapper only waits).
  * If our previous instance does not exit within wait_timeout_s, the launch is
    refused with a structured error instead of colliding.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Callable, Dict, List, Optional

LEDGER_NAME = "psp_headless_ledger.json"
LEDGER_TTL_S = 2 * 24 * 3600

_QUERY_PS = ("$p = @(Get-Process -Name AfterFX -ErrorAction SilentlyContinue);"
             "if($p.Count -eq 0){'[]'}else{"
             "$p | Select-Object Id,MainWindowHandle,MainWindowTitle,"
             "@{n='Start';e={try{$_.StartTime.ToUniversalTime().ToString('o')}catch{''}}} | "
             "ConvertTo-Json -Compress}")


def parse_query(text: str) -> List[Dict[str, Any]]:
    """PowerShell JSON (object or array) -> [{id, handle, title, start}]."""
    try:
        data = json.loads((text or "").strip() or "[]")
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for d in data if isinstance(data, list) else []:
        if not isinstance(d, dict):
            continue
        out.append({"id": int(d.get("Id", 0) or 0),
                    "handle": int(d.get("MainWindowHandle", 0) or 0),
                    "title": str(d.get("MainWindowTitle", "") or ""),
                    "start": str(d.get("Start", "") or "")})
    return out


class SerialHeadless:
    """Wrap an AEHeadless session: one background AE at a time, own processes only."""

    def __init__(self, headless: Any, *, wait_timeout_s: float = 180.0,
                 poll_s: float = 2.0, ledger_path: Optional[str] = None,
                 query: Optional[Callable[[], List[Dict[str, Any]]]] = None,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.time) -> None:
        self.h = headless
        self.wait_timeout_s = float(wait_timeout_s)
        self.poll_s = float(poll_s)
        root = getattr(headless, "temp_root", None) or os.environ.get("TEMP", ".")
        self.ledger_path = ledger_path or os.path.join(root, LEDGER_NAME)
        self._query = query or self._ps_query
        self._sleep = sleep
        self._clock = clock
        self.gui_pids: set = set(getattr(headless, "_ever_windowed", set()) or set())
        self.gui_pids |= set(getattr(headless, "protected_pids", set()) or set())
        self.events: List[str] = []

    # ------------------------------------------------------------ processes
    def _ps_query(self) -> List[Dict[str, Any]]:
        return parse_query(self.h._ps(_QUERY_PS, 20))

    def processes(self) -> List[Dict[str, Any]]:
        rows = self._query()
        for r in rows:  # anything that ever shows a window/title is GUI forever
            if r["handle"] != 0 or r["title"].strip():
                self.gui_pids.add(r["id"])
        return rows

    def _is_gui(self, row: Dict[str, Any]) -> bool:
        return row["id"] in self.gui_pids or row["handle"] != 0 or bool(row["title"].strip())

    # --------------------------------------------------------------- ledger
    def load_ledger(self) -> List[Dict[str, Any]]:
        try:
            with open(self.ledger_path, encoding="utf-8") as fh:
                data = json.load(fh)
            return [e for e in data if isinstance(e, dict) and "pid" in e]
        except (OSError, ValueError):
            return []

    def _save_ledger(self, entries: List[Dict[str, Any]]) -> None:
        now = self._clock()
        keep = [e for e in entries if now - float(e.get("t", now)) < LEDGER_TTL_S]
        try:
            with open(self.ledger_path, "w", encoding="utf-8") as fh:
                json.dump(keep, fh)
        except OSError as exc:
            self.events.append("LEDGER_WRITE_FAILED " + str(exc))

    def record(self, rows: List[Dict[str, Any]]) -> None:
        if not rows:
            return
        led = self.load_ledger()
        known = {(e["pid"], e.get("start", "")) for e in led}
        for r in rows:
            if (r["id"], r["start"]) not in known:
                led.append({"pid": r["id"], "start": r["start"], "t": self._clock()})
        self._save_ledger(led)

    def own_alive(self, rows: Optional[List[Dict[str, Any]]] = None,
                  extra: Optional[List[Dict[str, Any]]] = None) -> List[int]:
        """PIDs of still-running windowless AfterFX processes that WE launched."""
        rows = self.processes() if rows is None else rows
        mine = {(e["pid"], e.get("start", "")) for e in self.load_ledger()}
        mine |= {(e["id"], e["start"]) for e in (extra or [])}
        return sorted(r["id"] for r in rows
                      if (r["id"], r["start"]) in mine and not self._is_gui(r))

    def wait_own_exit(self, extra: Optional[List[Dict[str, Any]]] = None,
                      timeout_s: Optional[float] = None) -> Dict[str, Any]:
        """Poll (read-only) until our previously launched headless AE has exited."""
        limit = self.wait_timeout_s if timeout_s is None else float(timeout_s)
        t0 = self._clock()
        first = None
        while True:
            alive = self.own_alive(extra=extra)
            if first is None:
                first = list(alive)
            if not alive:
                waited = round(self._clock() - t0, 2)
                if first:
                    self.events.append("WAITED %.1fs for own headless %s" % (waited, first))
                self.prune()
                return {"ok": True, "waited_s": waited, "initial": first, "alive": []}
            if self._clock() - t0 >= limit:
                self.events.append("WAIT_TIMEOUT own headless still alive %s" % alive)
                return {"ok": False, "waited_s": round(self._clock() - t0, 2),
                        "initial": first, "alive": alive}
            self._sleep(self.poll_s)

    def prune(self) -> None:
        """Drop ledger entries whose process no longer exists."""
        led = self.load_ledger()
        if not led:
            return
        live = {(r["id"], r["start"]) for r in self.processes()}
        self._save_ledger([e for e in led if (e["pid"], e.get("start", "")) in live])

    # ---------------------------------------------------------------- launch
    def run(self, template_name: str, values: Dict[str, Any], tag: str,
            log_path: Optional[str] = None) -> Dict[str, Any]:
        pre = self.wait_own_exit()
        if not pre["ok"]:
            return {"template": template_name, "tag": tag, "returncode": -1,
                    "error": "previous headless AfterFX still running: %s" % pre["alive"],
                    "log_text": "", "done": False, "isolation_abort": False,
                    "gui_unchanged": None, "serial_wait": pre}
        before = {(r["id"], r["start"]) for r in self.processes()}
        res = self.h.run(template_name, values, tag, log_path)
        after = self.processes()
        new = [r for r in after if (r["id"], r["start"]) not in before and not self._is_gui(r)]
        self.record(new)
        post = self.wait_own_exit(extra=new)
        res["serial_wait"] = {"before": pre, "after": post,
                              "new_headless": [r["id"] for r in new]}
        if not post["ok"]:
            res.setdefault("warnings", []).append(
                "own headless AfterFX did not exit within %ss: %s" % (self.wait_timeout_s,
                                                                      post["alive"]))
        return res

    def __getattr__(self, name: str) -> Any:  # delegate everything else (purge_temp...)
        if name == "h":
            raise AttributeError(name)
        return getattr(self.h, name)
