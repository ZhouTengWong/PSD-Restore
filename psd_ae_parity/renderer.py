# -*- coding: utf-8 -*-
"""AEP -> one rendered frame via the AE render queue (never saveFrameToPng)."""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

from .ae_headless import AEHeadless
from .importer import _abs, find_rendered_frames


def render_frame(headless: AEHeadless, aep_path: str, comp: str,
                 outbase: str, log_path: str, run_id: str,
                 comp_id: Optional[int] = None) -> Dict[str, Any]:
    values = {
        "AEP_IN": _abs(aep_path),
        "COMP": str(comp),
        "OUTBASE": _abs(outbase),
        "LOG": _abs(log_path),
        "TAG": run_id,
        "RUN_ID": run_id,
    }
    if comp_id is not None:
        values["COMP_ID"] = int(comp_id)
    res = headless.run("render_frame.jsx", values, "render", log_path)
    frames = find_rendered_frames(outbase)
    res["frames"] = [_abs(f) for f in frames]
    res["frame"] = res["frames"][0] if res["frames"] else None
    res["ok"] = bool(res.get("done") and not res.get("isolation_abort")
                     and res["frame"] is not None)
    return res
