# -*- coding: utf-8 -*-
"""Pixel parity + zero-regression + census, with the SAME conventions as the
verified experiments (10_oos_junei/03_report/pixel_diff_oos.py and
run_render_param_ab.py::zero_regression).

Conventions (do not change):
  E       = |truth - render|.mean(2)   float64
  M       = |truth - render|.max(2)    float64
  improved  = E_new < E_ref - 1
  degraded  = E_new > E_ref + 1      (NOT dE > 1)
  gt16/gt48 = max-channel tolerance
  le2..le32 = mean-channel tolerance
"""
from __future__ import annotations

import os
from collections import defaultdict
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

TOLERANCES = (2, 4, 8, 16, 32)
HIST_EDGES = (0, 0.5, 1, 2, 4, 6, 8, 10, 12, 16, 24, 32, 48, 64, 128, 256)


def load_rgb(path: str) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB")).astype(np.float64)


def load_rgba(path: str):
    with Image.open(path) as im:
        return np.asarray(im.convert("RGBA")).astype(np.float64)


def ssim_lum(x: np.ndarray, y: np.ndarray) -> float:
    def grey(a):
        return 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]
    X, Y = grey(x), grey(y)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    mx, my = float(X.mean()), float(Y.mean())
    vx, vy = float(X.var()), float(Y.var())
    cxy = float(((X - mx) * (Y - my)).mean())
    return float(((2 * mx * my + c1) * (2 * cxy + c2)) /
                 ((mx * mx + my * my + c1) * (vx + vy + c2)))


def error_maps(truth_path: str, frame_path: str):
    ref = load_rgb(truth_path)
    rgba = load_rgba(frame_path)
    rgb, alpha = rgba[..., :3], rgba[..., 3]
    if rgb.shape != ref.shape:
        raise ValueError(f"shape mismatch: truth={ref.shape} frame={rgb.shape}")
    d = np.abs(ref - rgb)
    return ref, rgb, d.max(2), d.mean(2), (rgb - ref).mean(2), alpha


def compute_parity(truth_path: str, frame_path: str,
                   tag: str = "", truth_sha256: str = "") -> Dict[str, Any]:
    """Same field names as pixel_diff_oos.py::global."""
    ref, rgb, dmax, dmean, signed, alpha = error_maps(truth_path, frame_path)
    hist = []
    for lo, hi in zip(HIST_EDGES, HIST_EDGES[1:]):
        mask = (dmean >= lo) & (dmean < hi)
        hist.append({"lo": lo, "hi": hi, "n": int(mask.sum()),
                     "pct": round(float(mask.mean() * 100), 4),
                     "mean_signed": (round(float(signed[mask].mean()), 2)
                                     if mask.any() else None)})
    return {
        "tag": tag,
        "reference": os.path.abspath(truth_path).replace("\\", "/"),
        "frame": os.path.abspath(frame_path).replace("\\", "/"),
        "truth_sha256": truth_sha256,
        "canvas": [int(ref.shape[1]), int(ref.shape[0])],
        "global": {
            "mae": round(float(np.abs(ref - rgb).mean()), 4),
            "ssim_lum_global": round(ssim_lum(ref, rgb), 5),
            "gt16_pct_max_channel": round(float((dmax > 16).mean() * 100), 3),
            "gt48_pct_max_channel": round(float((dmax > 48).mean() * 100), 3),
            "alpha_min": float(alpha.min()),
            "alpha_mean": round(float(alpha.mean()), 2),
            "mean_signed": round(float(signed.mean()), 4),
            "signed_std": round(float(signed.std()), 3),
            "tolerance_mean_channel_pct": {
                "le" + str(t): round(float((dmean <= t).mean() * 100), 4)
                for t in TOLERANCES
            },
        },
        "histogram_mean_channel": hist,
        "sparse_signal": {
            "E_eq_0_pct": round(float((dmean == 0).mean() * 100), 4),
            "E_le_1_pct": round(float((dmean <= 1).mean() * 100), 4),
            "E_gt_2_px": int((dmean > 2).sum()),
            "E_gt_2_pct": round(float((dmean > 2).mean() * 100), 4),
        },
    }


def zero_regression(truth_path: str, ref_frame_path: str,
                    new_frame_path: str, threshold: float = 1.0) -> Dict[str, Any]:
    """Strict zero-regression A/B. Returns mean + max channel verdicts."""
    ref = load_rgb(truth_path)
    a = load_rgb(ref_frame_path)
    b = load_rgb(new_frame_path)
    if not (ref.shape == a.shape == b.shape):
        raise ValueError("truth/ref/new shapes must match")
    da, db = np.abs(ref - a), np.abs(ref - b)
    out: Dict[str, Any] = {"threshold": threshold,
                           "total_px": int(ref.shape[0] * ref.shape[1])}
    for label, e_ref, e_new in (("mean_channel", da.mean(2), db.mean(2)),
                                ("max_channel", da.max(2), db.max(2))):
        improved = e_new < e_ref - threshold
        degraded = e_new > e_ref + threshold
        deg_vals = (e_new - e_ref)[degraded]
        ys, xs = np.where(degraded)
        out[label] = {
            "improved_px": int(improved.sum()),
            "degraded_px": int(degraded.sum()),
            "unchanged_px": int((~(improved | degraded)).sum()),
            "exact_equal_px": int((e_new == e_ref).sum()),
            "max_degradation": round(float(deg_vals.max()), 4) if deg_vals.size else 0.0,
            "degraded_bbox_xyxy": ([int(xs.min()), int(ys.min()),
                                    int(xs.max()) + 1, int(ys.max()) + 1]
                                   if deg_vals.size else None),
        }
    out["bit_exact_frames"] = bool(np.array_equal(a, b))
    out["pass"] = bool(out["mean_channel"]["degraded_px"] == 0 and
                       out["max_channel"]["degraded_px"] == 0)
    return out


def census_from_tsv(tsv_path: str) -> Dict[str, Any]:
    """Read C/L/M rows produced by jsx/dump_structure.jsx.

    L row columns: compId, idx, name, class, enabled, blend, opacity,
    srcName, srcW, srcH, srcCompId, pos, anchor, scale, compW, compH, maskCount
    """
    comps: Dict[int, Dict[str, Any]] = {}
    layers: List[Dict[str, Any]] = []
    masks = 0
    with open(tsv_path, "r", encoding="utf-8") as handle:
        for raw in handle:
            row = raw.rstrip("\n").split("\t")
            if not row:
                continue
            if row[0] == "C" and len(row) >= 6:
                comps[int(row[1])] = {"name": row[2], "w": int(row[3]),
                                      "h": int(row[4]), "n": int(row[5])}
            elif row[0] == "L" and len(row) >= 12:
                def _int(col):
                    try:
                        return int(row[col])
                    except (ValueError, IndexError):
                        return 0
                layers.append({"comp": _int(1), "idx": _int(2),
                               "name": row[3], "enabled": row[5],
                               "src_comp": _int(11),
                               "mask_count": _int(17) if len(row) > 17 else 0})
            elif row[0] == "M":
                masks += 1
    referenced = {L["src_comp"] for L in layers if L["src_comp"]}
    roots = [cid for cid in comps if cid not in referenced] or list(comps)
    children = defaultdict(list)
    for L in layers:
        if L["src_comp"]:
            children[L["comp"]].append(L["src_comp"])

    def depth(cid, seen):
        if cid in seen or not children.get(cid):
            return 1
        return 1 + max(depth(c, seen | {cid}) for c in children[cid])

    max_depth = max((depth(r, set()) for r in roots), default=0)
    return {
        "comps": len(comps),
        "layers": len(layers),
        "precomp_links": sum(1 for L in layers if L["src_comp"]),
        "max_nesting_depth": max_depth,
        "total_masks": masks,
        "track_matte_layers": 0,
        "disabled_layers": sum(1 for L in layers if str(L["enabled"]) == "0"),
        "root_comps": roots,
    }


def census_delta(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, int]:
    keys = ("comps", "layers", "precomp_links", "max_nesting_depth",
            "total_masks", "track_matte_layers", "disabled_layers")
    return {k: int(after.get(k, 0)) - int(before.get(k, 0)) for k in keys}
