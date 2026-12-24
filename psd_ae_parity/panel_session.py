"""Lightweight owner of one CEP conversion. Remains alive after the panel closes."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from threading import Thread, Event

from . import panel_windows as windows

FOLDERS = ("01_Project", "02_Footage", "03_Comparison", "04_Reports", "05_Work")
CACHE = re.compile(r"03_Comparison/v1-[a-f0-9]{24}/(?:(?:overview|psd|ae|\d+-(?:psd|ae|diff))\.png|preview\.json|trace(?:_seed)?\.json|trace\.txt)")


def claim(root, source):
    # CEP reserves an empty sibling atomically. Never adopt an existing run.
    if (not root.is_absolute() or not source.is_absolute() or source.suffix.lower() != ".psd" or not source.is_file() or
            root.parent.resolve() != source.parent.resolve() or
            not re.fullmatch(re.escape(source.stem) + r"_AE(?: \(\d+\))?", root.name) or
            root.resolve() != root or any(root.iterdir())):
        raise ValueError("invalid project folder")
    for name in FOLDERS:
        (root / name).mkdir()
    token = secrets.token_hex(20)
    (root / "05_Work/session.id").write_text(token, encoding="ascii")
    return token


def snapshot(root):
    result = {}
    def propagate(exc):
        raise exc
    for here, folders, files in os.walk(root, onerror=propagate):
        for name in folders + files:
            path = Path(here) / name
            rel = path.relative_to(root).as_posix()
            st = path.lstat()
            if path.is_symlink() or getattr(st, "st_file_attributes", 0) & 1024:
                raise ValueError("linked output")
            if rel == "05_Work/import.json" or CACHE.fullmatch(rel):
                continue
            if name in folders and re.fullmatch(r"03_Comparison/v1-[a-f0-9]{24}", rel):
                continue
            result[rel] = (st.st_ino, st.st_mtime_ns, st.st_size) if name in files else st.st_ino
    return result


def disposable(root, token, before, recent, started):
    """Any missing evidence, new user file or possible Save As keeps the project."""
    try:
        # A user may already have added a file while AE was still building.
        if {p.name for p in root.iterdir()} != set(FOLDERS):
            return False
        projects = list((root / "01_Project").iterdir())
        if len(projects) > 1 or any(not p.is_file() or p.suffix.lower() != ".aep" for p in projects):
            return False
        if (root.resolve() != root or (root / "05_Work/session.id").read_text("ascii") != token
                or snapshot(root) != before):
            return False
        marker = root / "05_Work/import.json"
        try:
            record = json.loads(marker.read_text("utf8"))
            if not isinstance(record, dict):
                return False
        except FileNotFoundError:
            record = None
        since = started
        if record is not None:
            if record.get("status") != "imported":
                return False
            since = record["at"]
            if type(since) is not int or not started <= since <= time.time_ns() // 1000000:
                return False
            if not isinstance(record["file"], str):
                return False
            if record["file"]:
                original = Path(record["file"])
                if not original.is_absolute() or original.stat().st_mtime_ns // 1000000 >= since:
                    return False
        # Final preferences include Save As performed in AE's exit dialog.
        current = windows.recent_projects()
        if recent is None or current is None:
            return record is None
        for path in current:
            if path.is_relative_to(root):
                # Only our own unchanged background project is expected here.
                if path.relative_to(root).as_posix() not in before:
                    return False
                continue
            try:
                if path.stat().st_mtime_ns // 1000000 >= since:
                    return False
            except OSError:
                if path not in recent:
                    return False
        return True
    except (OSError, KeyError, TypeError, ValueError):
        return False


def main(argv):
    root, source = map(Path, argv[:2])
    token = claim(root, source)
    started = time.time_ns() // 1000000
    try:
        pid = windows.ae_pid()
        recent = windows.recent_projects()
    except OSError:
        pid = None
    # Acquire the handle while the GUI still exists, even if the user exits
    # during conversion. Never recycle until the independent writer finishes.
    clean_exit = Event()

    def observe():
        if windows.wait_for_exit(pid):
            clean_exit.set()

    if pid:
        watcher = Thread(target=observe, daemon=True)
        watcher.start()
    state = root / "05_Work/panel_state.txt"
    args = [sys.executable, "-X", "utf8", "-B", "-m", "psd_ae_parity.gui_worker",
            "--psd", str(source), "--state", str(state), "--workspace", str(root), *argv[2:]]
    try:
        rc = subprocess.call(args, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    except OSError:
        rc = 1
    if not state.is_file() or "FINISHED=1" not in state.read_text("utf8").splitlines():
        # The panel polls the result even while this session is waiting for AE.
        state.write_text("PHASE=error\nSAY=转换后台提前退出\nFINISHED=1\n", encoding="utf8")
    if not pid:
        return rc
    try:
        before = snapshot(root)
        watcher.join()
        if clean_exit.is_set():
            time.sleep(1)
            if disposable(root, token, before, recent, started):
                windows.recycle(root)
    except (OSError, ValueError):
        pass  # A locked folder or unknown host is retained.
    return rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
