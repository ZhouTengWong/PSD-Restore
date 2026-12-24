# -*- coding: utf-8 -*-
"""W0-3: retention policy for toolchain run directories.

``output/ae_parity/13_toolchain_runs/`` accumulates one ~33 MB TIFF bundle per
run, named ``YYYYMMDD_HHMMSS_<8 hex>``. The policy keeps the newest ``keep``
runs in place and MOVES (never deletes) the older ones into the sibling
``output/ae_parity/_archive/`` directory.

Pure standard library. No Adobe host is launched, no registry access, no
network. ``plan()`` and ``--list`` are strictly read-only; the only mutation
performed by ``apply()`` / ``--apply`` is ``shutil.move`` of a matched run
directory into the archive folder next to ``root``.

Usage::

    python -m psd_ae_parity.prune_runs --list                 # default, read-only
    python -m psd_ae_parity.prune_runs --list --keep 5
    python -m psd_ae_parity.prune_runs --apply --root <dir>

All path operations are confined to ``root`` and ``root.parent/_archive``.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(HERE)
DEFAULT_ROOT = os.path.join(PARENT, "output", "ae_parity", "13_toolchain_runs")

RUN_DIR_RE = re.compile(r"^\d{8}_\d{6}_[0-9a-f]{8}$")
ARCHIVE_NAME = "_archive"


def _norm(path: str) -> str:
    """Absolute, forward-slash normalised path (no I/O, no writes)."""
    return os.path.abspath(os.fspath(path)).replace("\\", "/")


def _default_archive(root_abs: str) -> str:
    """The sibling ``_archive`` folder of ``root_abs``."""
    return _norm(os.path.join(os.path.dirname(root_abs), ARCHIVE_NAME))


def _within(path: str, base: str) -> bool:
    """True when real ``path`` is ``base`` itself or lives underneath it."""
    try:
        rp, rb = os.path.realpath(path), os.path.realpath(base)
        return os.path.commonpath([rp, rb]) == rb
    except ValueError:  # different drives on Windows
        return False


def _run_names(root_abs: str) -> List[str]:
    """Direct child directories whose *name* matches RUN_DIR_RE, sorted."""
    names: List[str] = []
    with os.scandir(root_abs) as entries:
        for entry in entries:
            if RUN_DIR_RE.match(entry.name) and entry.is_dir(follow_symlinks=False):
                names.append(entry.name)
    return sorted(names)


def plan(root: str, keep: int = 3) -> Dict[str, Any]:
    """Read-only retention plan.

    Returns ``{"keep": [...], "archive": [...], "root": ...}`` where the two
    lists hold **directory names** (relative to ``root``), ``keep`` being the
    newest ``keep`` names by string order and ``archive`` the older remainder.
    Ordinary files, symlinks and directories with non-matching names are never
    inspected or returned.
    """
    root_abs = _norm(root)
    if not os.path.isdir(root_abs):
        raise FileNotFoundError("run root does not exist: " + root_abs)
    keep_n = int(keep)
    if keep_n < 0:
        raise ValueError("keep must be >= 0")
    names = _run_names(root_abs)
    cut = max(0, len(names) - keep_n)
    return {
        "keep": names[cut:],
        "archive": names[:cut],
        "root": root_abs,
    }


def _unique_target(path: str) -> str:
    """Append ``_1``, ``_2`` ... until the destination does not exist."""
    if not os.path.lexists(path):
        return path
    suffix = 1
    while True:
        candidate = "%s_%d" % (path, suffix)
        if not os.path.lexists(candidate):
            return candidate
        suffix += 1


def apply(root: str, keep: int = 3,
          archive_dir: Optional[str] = None) -> List[Dict[str, str]]:
    """Move the planned ``archive`` directories, never delete anything.

    ``archive_dir`` defaults to ``root.parent/_archive`` and, when supplied,
    is rejected unless it lies inside that default folder. Returns the move
    manifest: ``[{"name", "from", "to"}, ...]`` with absolute paths.
    """
    result = plan(root, keep)
    root_abs = result["root"]
    allowed = _default_archive(root_abs)
    dest_root = _norm(archive_dir) if archive_dir is not None else allowed
    if not _within(dest_root, allowed) or _within(dest_root, root_abs):
        raise ValueError("archive_dir must be inside " + allowed)

    moved: List[Dict[str, str]] = []
    for name in result["archive"]:
        src = _norm(os.path.join(root_abs, name))
        dst = _unique_target(_norm(os.path.join(dest_root, name)))
        os.makedirs(dest_root, exist_ok=True)
        shutil.move(src, dst)
        moved.append({"name": name, "from": src, "to": dst})
    return moved


def _print_plan(result: Dict[str, Any]) -> None:
    print("root: " + result["root"])
    print("keep (%d):" % len(result["keep"]))
    for name in result["keep"]:
        print("  " + name)
    print("archive (%d):" % len(result["archive"]))
    for name in result["archive"]:
        print("  " + name)
    print("summary: keep=%d archive=%d" %
          (len(result["keep"]), len(result["archive"])))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Keep the newest N toolchain runs, archive (move) the rest.")
    parser.add_argument("--list", dest="do_list", action="store_true",
                        help="read-only plan printout (default)")
    parser.add_argument("--apply", action="store_true",
                        help="move archived runs into the sibling _archive dir")
    parser.add_argument("--root", default=DEFAULT_ROOT,
                        help="run root (default: %(default)s)")
    parser.add_argument("--keep", type=int, default=3,
                        help="number of newest runs to keep (default: 3)")
    args = parser.parse_args(argv)
    if args.apply and args.do_list:
        parser.error("--list and --apply are mutually exclusive")
    try:
        result = plan(args.root, args.keep)
        if args.apply:
            moved = apply(args.root, args.keep)
            print("moved (%d):" % len(moved))
            for item in moved:
                print("  " + item["name"] + " -> " + item["to"])
            _print_plan(plan(args.root, args.keep))
        else:
            _print_plan(result)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
