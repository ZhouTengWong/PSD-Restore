# -*- coding: utf-8 -*-
"""PSD -> AEP import, structure dump and action application.

Thin wrappers over AEHeadless: this module owns NO machine paths, NO config
layout knowledge and NO hardcoded tags beyond the caller-provided run_id.
"""
from __future__ import annotations

import glob
import os
from typing import Any, Dict, List, Optional

from .ae_headless import AEHeadless, q


def _abs(path: str) -> str:
    return os.path.abspath(path).replace("\\", "/")


def import_psd(headless: AEHeadless, psd_path: str, aep_out: str,
               tsv_out: str, log_path: str, run_id: str,
               import_as: str = "COMP_CROPPED_LAYERS") -> Dict[str, Any]:
    values = {
        "PSD": _abs(psd_path), "AEP_OUT": _abs(aep_out),
        "TSV": _abs(tsv_out), "LOG": _abs(log_path),
        "TAG": run_id, "RUN_ID": run_id, "IMPORT_AS": import_as,
    }
    res = headless.run("import_psd.jsx", values, "import", log_path)
    res["aep"] = _abs(aep_out)
    res["tsv"] = _abs(tsv_out)
    res["ok"] = bool(res.get("done") and not res.get("isolation_abort")
                     and os.path.isfile(aep_out))
    return res


def dump_structure(headless: AEHeadless, aep_path: str, tsv_out: str,
                   log_path: str, run_id: str) -> Dict[str, Any]:
    values = {"AEP_IN": _abs(aep_path), "TSV": _abs(tsv_out),
              "LOG": _abs(log_path), "TAG": run_id, "RUN_ID": run_id}
    res = headless.run("dump_structure.jsx", values, "dump", log_path)
    res["tsv"] = _abs(tsv_out)
    res["ok"] = bool(res.get("done") and not res.get("isolation_abort")
                     and os.path.isfile(tsv_out))
    return res


def write_action_plan(path: str, actions: List[Dict[str, Any]]) -> str:
    """Pure-ASCII `ACTION|arg|arg` lines consumed by apply_actions.jsx."""
    lines: List[str] = []
    for action in actions:
        kind = str(action.get("kind", ""))
        if kind == "DISABLE_BY_NAME":
            lines.append("DISABLE_BY_NAME|" + q(str(action["name"])))
        elif kind == "DISABLE":
            lines.append("DISABLE|%d|%d" % (int(action["comp_id"]),
                                            int(action["layer_index"])))
        else:
            lines.append("UNKNOWN|" + kind)
    with open(path, "w", encoding="ascii", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")
    return _abs(path)


def apply_actions(headless: AEHeadless, aep_in: str, aep_out: str,
                  plan_path: str, log_path: str, run_id: str) -> Dict[str, Any]:
    values = {"AEP_IN": _abs(aep_in), "AEP_OUT": _abs(aep_out),
              "PLAN_PATH": _abs(plan_path), "LOG": _abs(log_path),
              "TAG": run_id, "RUN_ID": run_id}
    res = headless.run("apply_actions.jsx", values, "actions", log_path)
    res["aep"] = _abs(aep_out)
    res["ok"] = bool(res.get("done") and not res.get("isolation_abort")
                     and os.path.isfile(aep_out))
    return res


def apply_geometry(headless: AEHeadless, aep_in: str, aep_out: str,
                   comp_id: int, layer_index: int, mask_index: int,
                   x1: float, y1: float, x2: float, y2: float,
                   log_path: str, run_id: str) -> Dict[str, Any]:
    values = {"AEP_IN": _abs(aep_in), "AEP_OUT": _abs(aep_out),
              "COMP_ID": int(comp_id), "LAYER_INDEX": int(layer_index),
              "MASK_INDEX": int(mask_index),
              "X1": "%.3f" % x1, "Y1": "%.3f" % y1,
              "X2": "%.3f" % x2, "Y2": "%.3f" % y2,
              "LOG": _abs(log_path), "TAG": run_id, "RUN_ID": run_id}
    res = headless.run("geometry_v5.jsx", values, "geometry", log_path)
    res["aep"] = _abs(aep_out)
    res["ok"] = bool(res.get("done") and not res.get("isolation_abort")
                     and os.path.isfile(aep_out))
    return res


def find_rendered_frames(outbase: str) -> List[str]:
    return sorted(glob.glob(outbase + "_*"))
