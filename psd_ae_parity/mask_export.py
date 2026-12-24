# -*- coding: utf-8 -*-
"""W1-3: export pixel masks as layer-sized grayscale PNGs (read-only PSD).

``psd_tools`` ``Mask.topil(real=True, layer_sized=True)`` aligns the mask to
the layer box, but the pixels outside ``mask.bbox`` must be exactly
``mask.background_color`` (0 for some masks, 255 for others). Filling the
outside with the wrong value silently changes the composite, so every export
is verified with numpy before being reported as OK.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Iterator, List, Tuple

import numpy as np

from . import descriptor

__all__ = ["export_mask", "export_all_masks"]


def _rect_of(obj: Any) -> List[int] | None:
    for attr in ("bbox", "rect"):
        try:
            value = getattr(obj, attr)
        except Exception:
            continue
        if value is None:
            continue
        try:
            nums = [int(v) for v in value]
        except Exception:
            continue
        if len(nums) == 4:
            return nums
    try:
        return [int(getattr(obj, key))
                for key in ("left", "top", "right", "bottom")]
    except Exception:
        return None


def _layer_size(layer: Any) -> List[int] | None:
    rect = _rect_of(layer)
    if rect is None:
        size = getattr(layer, "size", None)
        try:
            return [int(size[0]), int(size[1])]
        except Exception:
            return None
    return [rect[2] - rect[0], rect[3] - rect[1]]


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except Exception:
        return None


def _empty_result(out_path: str, skipped_reason: str) -> Dict[str, Any]:
    return {
        "path": os.fspath(out_path),
        "size": None,
        "layer_size": None,
        "background_color": None,
        "outside_fill_ok": False,
        "outside_ratio": None,
        "outside_pixels": 0,
        "size_ok": False,
        "skipped_reason": skipped_reason,
    }


def export_mask(layer: Any, out_path: str) -> Dict[str, Any]:
    """Export one mask to ``out_path`` and verify size + outside fill.

    Returns a JSON-safe dict; ``outside_fill_ok`` is True only when the saved
    image is exactly layer-sized AND every pixel outside ``mask.bbox`` equals
    ``mask.background_color``. Disabled masks are skipped with a reason.
    """
    result = _empty_result(out_path, None)
    mask = getattr(layer, "mask", None)
    if mask is None:
        result["skipped_reason"] = "NO_MASK"
        return result
    try:
        disabled = bool(getattr(mask, "disabled", False))
    except Exception:
        disabled = False
    if disabled:
        result["skipped_reason"] = "MASK_DISABLED"
        return result

    layer_size = _layer_size(layer)
    rect = _rect_of(layer)
    result["layer_size"] = layer_size
    background = _int_or_none(getattr(mask, "background_color", None))
    result["background_color"] = background
    if layer_size is None or rect is None:
        result["skipped_reason"] = "LAYER_BBOX_UNAVAILABLE"
        return result
    try:
        image = mask.topil(real=True, layer_sized=True)
    except Exception as exc:
        result["skipped_reason"] = "MASK_TOPIL_FAILED: " + str(exc)
        return result
    if image is None:
        result["skipped_reason"] = "MASK_TOPIL_NONE"
        return result

    try:
        parent = os.path.dirname(os.path.abspath(out_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        image.save(out_path, format="PNG")
    except Exception as exc:
        result["skipped_reason"] = "PNG_SAVE_FAILED: " + str(exc)
        return result

    size = [int(image.size[0]), int(image.size[1])]
    result["size"] = size
    result["size_ok"] = size == layer_size
    mask_rect = _rect_of(mask)
    if background is None:
        result["skipped_reason"] = "MASK_BACKGROUND_COLOR_UNAVAILABLE"
        return result
    if mask_rect is None:
        result["skipped_reason"] = "MASK_BBOX_UNAVAILABLE"
        return result

    # Full-image check (not a sampling assertion): abs canvas coords of every
    # pixel are layer.left/top + local x/y; outside mask.bbox must be `background`.
    arr = np.asarray(image.convert("L"))
    if arr.ndim != 2:
        result["skipped_reason"] = "MASK_NOT_GRAYSCALE"
        return result
    ys, xs = np.indices(arr.shape, dtype=np.int64)
    abs_x = xs + rect[0]
    abs_y = ys + rect[1]
    inside = ((abs_x >= mask_rect[0]) & (abs_x < mask_rect[2]) &
              (abs_y >= mask_rect[1]) & (abs_y < mask_rect[3]))
    outside = ~inside
    count = int(outside.sum())
    result["outside_pixels"] = count
    result["outside_ratio"] = (round(float(outside.mean()), 6)
                               if outside.size else None)
    fill_ok = bool(np.all(arr[outside] == background)) if count else True
    result["outside_fill_ok"] = bool(result["size_ok"] and fill_ok)
    return result


def _iter_layer_records(container: Any,
                        records: List[Dict[str, Any]]
                        ) -> Iterator[Tuple[Dict[str, Any], Any]]:
    """Zip ``descriptor.walk`` records with their live layer objects.

    Descriptor.walk is pre-order and recurses into a group before moving to
    the next sibling; an explicit iterator stack reproduces that order exactly
    without changing descriptor.py's public API.
    """
    stack = [iter(container)]
    index = 0
    while stack:
        try:
            layer = next(stack[-1])
        except StopIteration:
            stack.pop()
            continue
        if index >= len(records):
            return
        rec = records[index]
        index += 1
        yield rec, layer
        if rec["is_group"]:
            stack.append(iter(layer))


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]+", "_", str(name))
    return cleaned.strip("._")[:60] or "layer"


def export_all_masks(psd_path: str, out_dir: str) -> List[Dict[str, Any]]:
    """Export every pixel mask of ``psd_path`` into ``out_dir``.

    The PSD is opened strictly read-only through ``descriptor.open_psd``.
    """
    psd = descriptor.open_psd(psd_path)
    records = descriptor.walk(psd, 0, "", [])
    os.makedirs(out_dir, exist_ok=True)
    results: List[Dict[str, Any]] = []
    for rec, layer in _iter_layer_records(psd, records):
        if getattr(layer, "mask", None) is None:
            continue
        filename = "%03d_%s.png" % (rec["id"], _safe_name(rec["name"]))
        info = export_mask(layer, os.path.join(out_dir, filename))
        info["layer_id"] = rec["id"]
        info["layer_name"] = rec["name"]
        info["layer_path"] = rec["path"]
        results.append(info)
    return results
