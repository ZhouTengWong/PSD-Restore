# -*- coding: utf-8 -*-
"""Descriptor-driven geometry-only group-mask plan (generalisation of stage 13).

NO case constants: every coordinate, comp id and boundary comes from the PSD
descriptor or the AE structure dump. The applicability gates are the same two
that were verified on 局内.psd (only group 362 of 8 passed):

  G1  the existing AE mask is a CLOSED axis-aligned rectangle
  G2  visible := (alpha == mask.background_color) inside the mask bbox is
      EXACTLY its own bounding box V (no holes, no non-rect contour)
  G3  the precomp has the same canvas size as the PSD (local == global coords)

Additional structural gate: PSD group -> AE precomp mapping must be UNIQUELY
resolved by comp-path suffix match; ambiguous or missing mappings are skipped
with an explicit reason.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from psd_tools import PSDImage
from psd_tools.psd.parse_limits import ParseLimits

LIMITS = ParseLimits(max_objects=20_000_000, max_nesting_depth=1024)


def _rows(tsv_path: str) -> List[List[str]]:
    with open(tsv_path, "r", encoding="utf-8", errors="replace") as handle:
        return [line.rstrip("\r\n").split("\t") for line in handle if line.strip()]


def _i(row: List[str], col: int, default: int = 0) -> int:
    try:
        return int(row[col])
    except (IndexError, ValueError):
        return default


def _append_unique(path_tuple: Tuple[str, ...], name: str) -> Tuple[str, ...]:
    """AE comp paths repeat each segment twice (CompItem.name + AVLayer.name).
    PSD group paths contain each segment once. Collapse consecutive duplicates
    so suffix matching compares like with like (generic rule, no constants)."""
    if path_tuple and path_tuple[-1] == name:
        return path_tuple
    return path_tuple + (name,)


def comp_index(rows: List[List[str]]):
    comps = {_i(r, 1): {"name": r[2], "w": _i(r, 3), "h": _i(r, 4),
                        "n": _i(r, 5)}
             for r in rows if r[0] == "C" and len(r) >= 6}
    layers = [r for r in rows if r[0] == "L" and len(r) >= 12]
    masks = [r for r in rows if r[0] == "M" and len(r) >= 9]
    refs = defaultdict(list)
    referenced = set()
    for r in layers:
        src = _i(r, 11)
        if src:
            refs[_i(r, 1)].append((src, r[3]))
            referenced.add(src)
    roots = [cid for cid in comps if cid not in referenced] or list(comps)
    paths: Dict[int, Tuple[str, ...]] = {}
    queue: List[Tuple[int, Tuple[str, ...]]] = [(c, ()) for c in roots]
    while queue:
        cid, prefix = queue.pop(0)
        if cid in paths:
            continue
        name = comps.get(cid, {}).get("name", "")
        full = _append_unique(prefix, name)
        paths[cid] = full
        for child, layer_name in refs.get(cid, []):
            queue.append((child, _append_unique(full, layer_name)))
    return comps, layers, masks, paths


def resolve_precomp(group_path: str, comps, paths):
    parts = [p for p in str(group_path).split("/") if p]
    scored = []
    for cid, cpath in paths.items():
        tail = list(cpath)
        k = 0
        for a, b in zip(reversed(tail), reversed(parts)):
            if a != b:
                break
            k += 1
        if k > 0:
            scored.append((k, cid, tail))
    if not scored:
        return None, "NO_COMP_PATH_SUFFIX_MATCH", []
    best = max(s[0] for s in scored)
    winners = [s for s in scored if s[0] == best]
    if len(winners) != 1:
        return None, "AMBIGUOUS_COMP_PATH_MATCH:%d" % len(winners), \
            [s[1] for s in winners]
    k, cid, tail = winners[0]
    return cid, "OK", {"suffix_len": k, "comp_path": tail,
                       "comp_name": comps.get(cid, {}).get("name", "")}


def _alpha_canvas(psd: PSDImage, layer: Any, canvas: Tuple[int, int]):
    mask = getattr(layer, "mask", None)
    if mask is None:
        return None, "NO_MASK"
    bg = int(getattr(mask, "background_color", 255) or 0)
    W, H = canvas
    alpha = np.full((H, W), bg, dtype=np.uint8)
    try:
        left, top, right, bottom = [int(v) for v in mask.bbox]
        grey = np.asarray(mask.topil().convert("L"))
    except Exception as exc:
        return None, "MASK_PIXELS_UNREADABLE:" + str(exc)
    x0, y0 = max(0, left), max(0, top)
    x1, y1 = min(W, right), min(H, bottom)
    if x1 <= x0 or y1 <= y0:
        return alpha, "MASK_RECT_OUTSIDE_CANVAS"
    sub = grey[: y1 - y0, : x1 - x0]
    alpha[y0:y1, x0:x1] = sub
    return alpha, "OK"


def _rect_gate(mrow: List[str]):
    try:
        verts = [tuple(float(p) for p in seg.split(","))
                 for seg in mrow[8].split(";")]
    except Exception:
        return False, [], []
    ux, uy = sorted({v[0] for v in verts}), sorted({v[1] for v in verts})
    closed = len(mrow) > 7 and mrow[7] == "1"
    full_corners = set(verts) == {(x, y) for x in ux for y in uy}
    ok = (len(verts) == 4 and len(ux) == 2 and len(uy) == 2
          and closed and full_corners)
    return ok, ux, uy


def plan_from_sources(psd_path: str, probe_result: Dict[str, Any],
                      ae_tsv: str) -> Dict[str, Any]:
    """Read-only. Returns full candidate evidence + primary plan for rules.R7."""
    out: Dict[str, Any] = {"source_psd": psd_path, "ae_tsv": ae_tsv,
                           "status": "GEOMETRY_SKIP", "candidates": [],
                           "applicable": [], "summary": {}, "primary_plan": None}
    rows = _rows(ae_tsv)
    comps, layers, mask_rows, paths = comp_index(rows)
    out["summary"]["comps"] = len(comps)
    out["summary"]["layers"] = len(layers)
    out["summary"]["mask_rows"] = len(mask_rows)
    canvas = (int(probe_result["canvas"][0]), int(probe_result["canvas"][1]))
    try:
        psd = PSDImage.open(psd_path, parse_limits=LIMITS)
        desc = list(psd.descendants())
    except Exception as exc:
        out["summary"]["error"] = "PSD_OPEN_FAILED:" + str(exc)
        return out
    if len(desc) != len(probe_result.get("layers", [])):
        out["summary"]["descriptor_alignment"] = "MISMATCH"

    candidates = [L for L in probe_result["layers"]
                  if L["is_group"] and L["has_pixel_mask"]
                  and not L["mask_disabled"] and L["visible"]]
    out["summary"]["candidates"] = len(candidates)
    by_comp_masks = defaultdict(list)
    for m in mask_rows:
        by_comp_masks[_i(m, 1)].append(m)

    for group in candidates:
        rec: Dict[str, Any] = {"group_id": group["id"], "path": group["path"],
                               "mask_rect_xyxy": group["mask_rect_xyxy"],
                               "background_color": group["mask_background_color"],
                               "skip_reason": None, "verdict": "NOT_APPLICABLE"}
        cid, why, match = resolve_precomp(group["path"], comps, paths)
        rec["ae_precomp_id"] = cid
        rec["mapping"] = {"status": why, "detail": match}
        if cid is None:
            rec["skip_reason"] = why
            out["candidates"].append(rec)
            continue
        rec["comp_size"] = [comps[cid]["w"], comps[cid]["h"]]
        if [comps[cid]["w"], comps[cid]["h"]] != [canvas[0], canvas[1]]:
            rec["skip_reason"] = "PRECOMP_CANVAS_MISMATCH"
            out["candidates"].append(rec)
            continue
        mrows = by_comp_masks.get(cid, [])
        rec["ae_masks_in_precomp"] = len(mrows)
        rec["geometry_carrier"] = bool(mrows)
        if not mrows:
            rec["skip_reason"] = "NO_AE_VECTOR_MASK_CARRIER"
            out["candidates"].append(rec)
            continue

        alpha, astatus = _alpha_canvas(psd, desc[group["id"]], canvas)
        if alpha is None or astatus != "OK":
            rec["skip_reason"] = astatus
            out["candidates"].append(rec)
            continue
        bg = int(group["mask_background_color"] or 255)
        visible = alpha == bg
        # binarisability: all hidden alpha must be in the low half (relative)
        hidden_vals = alpha[~visible]
        rec["binarizable"] = bool((hidden_vals <= bg / 2).all()) \
            if hidden_vals.size else False
        if not rec["binarizable"]:
            rec["skip_reason"] = "SEMI_TRANSPARENT_MASK_NOT_BINARISABLE"
            out["candidates"].append(rec)
            continue

        for mrow in mrows:
            ok, ux, uy = _rect_gate(mrow)
            if not ok:
                rec["skip_reason"] = "AE_MASK_NOT_CLOSED_AXIS_ALIGNED_RECT"
                continue
            xmin, xmax, ymin, ymax = ux[0], ux[-1], uy[0], uy[-1]
            px0, py0 = max(0, int(math.floor(xmin))), max(0, int(math.floor(ymin)))
            px1, py1 = min(canvas[0], int(math.ceil(xmax))), \
                min(canvas[1], int(math.ceil(ymax)))
            sub = visible[py0:py1, px0:px1]
            yy, xx = np.where(sub)
            if not len(xx):
                rec["skip_reason"] = "NO_VISIBLE_PIXEL_IN_MASK_BBOX"
                continue
            vx0, vy0 = px0 + int(xx.min()), py0 + int(yy.min())
            vx1, vy1 = px0 + int(xx.max()) + 1, py0 + int(yy.max()) + 1
            Vpx = np.zeros_like(sub)
            Vpx[vy0 - py0:vy1 - py0, vx0 - px0:vx1 - px0] = True
            unmatched = int((sub != Vpx).sum())
            rec["unmatched"] = unmatched
            if unmatched:
                rec["skip_reason"] = "VISIBLE_SET_NOT_EXACT_RECT"
                continue
            new_xmin = xmin if vx0 == px0 else float(vx0)
            new_xmax = xmax if vx1 == px1 else float(vx1)
            new_ymin = ymin if vy0 == py0 else float(vy0)
            new_ymax = ymax if vy1 == py1 else float(vy1)
            plan = {
                "status": "PASS", "unmatched": 0,
                "geometry_carrier": True,
                "group_id": group["id"], "group_path": group["path"],
                "ae_precomp_id": cid,
                "comp_id": cid,
                "layer_index": _i(mrow, 2), "mask_index": _i(mrow, 3),
                "original_vertices": mrow[8],
                "V_pixel_bbox_xyxy": [vx0, vy0, vx1, vy1],
                "x1": new_xmin, "y1": new_ymin,
                "x2": new_xmax, "y2": new_ymax,
                "derived_x_upper_bound": new_xmax,
                "background_color": bg,
                "visible_rule": "alpha == background_color (exact equality)",
            }
            rec["plan"] = plan
            rec["verdict"] = "APPLICABLE"
            rec["skip_reason"] = None
            out["applicable"].append(rec)
            if out["primary_plan"] is None:
                out["primary_plan"] = plan
            break
        out["candidates"].append(rec)

    out["summary"]["applicable"] = len(out["applicable"])
    out["summary"]["with_geometry_carrier"] = sum(
        1 for c in out["candidates"] if c.get("geometry_carrier"))
    out["summary"]["binarizable"] = sum(
        1 for c in out["candidates"] if c.get("binarizable"))
    out["status"] = "PASS" if out["primary_plan"] else "GEOMETRY_SKIP"
    return out
