# -*- coding: utf-8 -*-
"""W2-1 / W2-2 Python side: rebuild-able structure plan (read-only PSD).

Two modes are supported via ``build_plan(..., mask_mode=...)``:

* ``"baked"`` (W2-1): every non-group layer gets ONE RGBA PNG whose alpha
  already carries the verified identity::

    alpha = orig_alpha/255 * mask/255 * opacity/255   (as uint8, rounded)

  The manifest has 7-field C rows and 11-field L rows.
* W4 "strict mode": an optional ``reference_png`` is exported to
  ``png_dir/reference.png`` as RGBA with alpha forced to 255 (fully opaque),
  and one trailing 2-field ``R`` row points at that exported PNG. The JSX
  builder imports it as the locked, topmost, hidden-unless-STRICT reference
  layer of comp 1. When ``reference_png`` is None no R row is emitted.
* ``"matte"`` (W2-2, default): every non-group layer gets a fill PNG with
  RGB = ``layer.topil()`` RGB and alpha = the layer's OWN alpha (no mask, no
  opacity), plus - when the layer has an enabled pixel mask - a second RGBA
  PNG whose RGB is all 255 and whose alpha is the layer-sized mask grayscale.
  The mask is applied in AE as an editable Alpha Track Matte instead of being
  baked into pixels. The L row gains a 12th field (percent-encoded matte PNG
  path, empty when there is no usable mask); fields 1..11 keep their meaning
  so the old JSX can still read either an 11- or 12-field L row.

Pure-ASCII ``build_plan.txt`` lines::

    C|<comp_id>|<name>|<width>|<height>|<parent_comp_id>|<depth>
    L|<comp_id>|<index_in_comp>|<name>|<png_path>|<pos_x>|<pos_y>|<opacity>|<blend_mode>|<enabled>|<src_comp_id>[|<matte_png>]
    R|<reference_png_percent_encoded>        (W4, optional, always LAST)

All string fields are ``urllib.parse.quote(s, safe="/:")`` encoded, matching
``ae_headless.quote_path`` / ``decodeURI()`` on the JSX side. Nothing in this
module starts AE/PS, writes the registry, or touches the source PSD.

All comps share one canvas coordinate system (C rows use the PSD canvas size,
``comp_origin`` is ``(0, 0)``), so a precomp layer must sit at the canvas
centre; precise group-bbox semantics are deferred to W2-5.

W2-5 ``smart_as_comp=True`` (default): a ``smartobject`` layer becomes a
nested precomp instead of a baked footage layer ("不合并，不独立，作为合成").
``layer.smart_object.open()`` yields a BytesIO (psd-tools 1.27 exposes it as a
context manager); the bytes are re-opened with ``PSDImage.open(io.BytesIO(raw))``.
Embedded sources are de-duplicated by ``sha256(raw)``: one C row (sized from the
embedded PSD's ``size``) and one PNG per embedded non-group layer per unique
source. The original smartobject L row keeps pos/opacity/blend/enabled, drops
png + matte fields and points ``src_comp_id`` at the new comp. The per-instance
eight-point ``transform_box`` is NOT mapped in this version; ``notes`` says so.
On any read failure the original footage behaviour is restored and ``failures``
records the reason.
"""
from __future__ import annotations

import hashlib
import io
import os
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import quote

import numpy as np
from PIL import Image
from psd_tools import PSDImage

from . import descriptor, mask_export

__all__ = ["build_plan", "compose_alpha", "layer_mask_array",
           "export_layer_png", "export_matte_png",
           "export_reference_png"]

MASK_MODES = ("matte", "baked")


def _q(value: Any) -> str:
    """ASCII-only percent encoding; '/' and ':' stay literal for decodeURI()."""
    return quote(str(value), safe="/:")


def _int_or(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _bbox(obj: Any) -> List[int]:
    for attr in ("bbox", "rect"):
        value = getattr(obj, attr, None)
        if value is None:
            continue
        try:
            nums = [int(v) for v in value]
            if len(nums) == 4:
                return nums
        except (TypeError, ValueError):
            continue
    return [0, 0, 0, 0]


def _as_u8_2d(array: Any) -> "np.ndarray":
    arr = np.asarray(array)
    if arr.ndim == 3:
        arr = arr[:, :, 0]
    return arr.astype(np.uint8, copy=False)


def compose_alpha(alpha: Any, mask_array: Any,
                  opacity: float) -> "np.ndarray":
    """Verified identity: orig_alpha/255 * mask/255 * opacity/255 -> uint8.

    ``alpha`` and ``mask_array`` (or None) are HxW uint8 arrays of equal shape.
    Computed in float32, then rounded to the nearest byte.
    """
    a = np.asarray(alpha, dtype=np.float32) / np.float32(255.0)
    out = a * (np.float32(opacity) / np.float32(255.0))
    if mask_array is not None:
        m = np.asarray(mask_array, dtype=np.float32) / np.float32(255.0)
        out = out * m
    out = out * np.float32(255.0)
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def layer_mask_array(mask: Any, layer: Any,
                     shape: Tuple[int, int]) -> "np.ndarray":
    """Grayscale, layer-sized mask array aligned to ``layer.bbox``.

    ``Mask.topil(real=True, layer_sized=True)`` normally returns exactly the
    layer size. When it does not (offset / differently framed mask), the mask
    is pasted at ``mask.bbox - layer.bbox`` onto a canvas filled with
    ``mask.background_color`` so no pixel is silently stretched.
    """
    image = mask.topil(real=True, layer_sized=True)
    if image is None:
        raise ValueError("MASK_TOPIL_NONE")
    arr = _as_u8_2d(np.asarray(image.convert("L")))
    if arr.shape == shape:
        return arr
    background = _int_or(getattr(mask, "background_color", 0), 0)
    canvas = np.full(shape, background, dtype=np.uint8)
    lb, mb = _bbox(layer), _bbox(mask)
    dx, dy = mb[0] - lb[0], mb[1] - lb[1]
    x0, y0 = max(dx, 0), max(dy, 0)
    x1 = min(dx + arr.shape[1], shape[1])
    y1 = min(dy + arr.shape[0], shape[0])
    if x1 > x0 and y1 > y0:
        canvas[y0:y1, x0:x1] = arr[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
    return canvas


def export_layer_png(layer: Any, rec: Dict[str, Any],
                     out_path: str,
                     mask_mode: str = "baked") -> Dict[str, Any]:
    """Export one layer's RGBA pixels, with alpha composed in (baked) or not.

    ``mask_mode="matte"`` keeps ``layer.topil()`` RGB untouched and leaves the
    layer's OWN alpha in the PNG: mask grayscale and opacity are applied in AE
    (track matte + Opacity), never baked into the pixels twice. The default
    ``"baked"`` reproduces the W2-1 identity exactly.

    Returns a JSON-safe dict: ``path`` (absolute), ``size`` and
    ``skipped_reason`` (None on success). Failures are reported, never hidden.
    """
    path = os.path.abspath(out_path)
    info: Dict[str, Any] = {"path": path, "size": None,
                            "skipped_reason": None}
    try:
        image = layer.topil()
    except Exception as exc:
        info["skipped_reason"] = "LAYER_TOPIL_FAILED: " + str(exc)
        return info
    if image is None:
        info["skipped_reason"] = "LAYER_TOPIL_NONE"
        return info
    try:
        rgba = image.convert("RGBA")
        pixels = np.array(rgba, dtype=np.uint8, copy=True)
    except Exception as exc:
        info["skipped_reason"] = "RGBA_CONVERSION_FAILED: " + str(exc)
        return info

    mask_arr: Optional["np.ndarray"] = None
    if mask_mode != "matte":
        mask = getattr(layer, "mask", None)
        if mask is not None and not bool(getattr(mask, "disabled", False)):
            try:
                mask_arr = layer_mask_array(mask, layer, pixels.shape[:2])
            except Exception as exc:
                info["skipped_reason"] = "MASK_TOPIL_FAILED: " + str(exc)
                return info
            if mask_arr.shape != pixels.shape[:2]:
                info["skipped_reason"] = "MASK_SIZE_MISMATCH"
                return info

    try:
        if mask_mode != "matte":
            pixels[:, :, 3] = compose_alpha(pixels[:, :, 3], mask_arr,
                                            rec["opacity"])
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        Image.fromarray(pixels, mode="RGBA").save(path, format="PNG")
    except Exception as exc:
        info["skipped_reason"] = "PNG_SAVE_FAILED: " + str(exc)
        return info
    info["size"] = [int(rgba.size[0]), int(rgba.size[1])]
    return info


def export_matte_png(layer: Any, out_path: str,
                     shape: Optional[Tuple[int, int]] = None
                     ) -> Dict[str, Any]:
    """Export one layer's enabled pixel mask as a white RGBA matte PNG.

    RGB is all 255; alpha is the L grayscale of
    ``mask.topil(real=True, layer_sized=True)`` aligned to the layer box by
    :func:`layer_mask_array`. Disabled / missing / unreadable masks are NOT
    written: the JSON-safe ``skipped_reason`` says why. ``shape`` (H, W) may
    be supplied by the caller to avoid re-rendering ``layer.topil()``.
    """
    path = os.path.abspath(out_path)
    info: Dict[str, Any] = {"path": path, "size": None,
                            "skipped_reason": None}
    mask = getattr(layer, "mask", None)
    if mask is None:
        info["skipped_reason"] = "NO_MASK"
        return info
    if bool(getattr(mask, "disabled", False)):
        info["skipped_reason"] = "MASK_DISABLED"
        return info

    try:
        if shape is None:
            image = layer.topil()
            if image is None:
                info["skipped_reason"] = "LAYER_TOPIL_NONE"
                return info
            shape = tuple(np.asarray(image.convert("RGBA")).shape[:2])
        if int(shape[0]) <= 0 or int(shape[1]) <= 0:
            info["skipped_reason"] = "LAYER_SIZE_UNAVAILABLE"
            return info
        gray = layer_mask_array(mask, layer, (int(shape[0]), int(shape[1])))
    except Exception as exc:
        info["skipped_reason"] = "MASK_TOPIL_FAILED: " + str(exc)
        return info
    if gray.shape != (int(shape[0]), int(shape[1])):
        info["skipped_reason"] = "MASK_SIZE_MISMATCH"
        return info

    try:
        pixels = np.full((int(shape[0]), int(shape[1]), 4), 255,
                         dtype=np.uint8)
        pixels[:, :, 3] = gray
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        Image.fromarray(pixels, mode="RGBA").save(path, format="PNG")
    except Exception as exc:
        info["skipped_reason"] = "PNG_SAVE_FAILED: " + str(exc)
        return info
    info["size"] = [int(shape[1]), int(shape[0])]
    return info


def export_reference_png(src_path: str, out_path: str) -> Dict[str, Any]:
    """W4: copy the truth composite to an RGBA PNG with alpha forced to 255.

    RGB is taken from ``src_path`` unchanged (``convert("RGBA")`` on an RGB
    source yields 255 alpha, which we still set explicitly); any source alpha
    is discarded so AE composites a fully opaque reference when strict mode
    is enabled. Returns a JSON-safe dict: ``path`` and ``size``.
    """
    path = os.path.abspath(out_path)
    info: Dict[str, Any] = {"path": path, "size": None}
    with Image.open(src_path) as image:
        rgba = image.convert("RGBA")
        pixels = np.array(rgba, dtype=np.uint8, copy=True)
    pixels[:, :, 3] = 255
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    Image.fromarray(pixels, mode="RGBA").save(path, format="PNG")
    info["size"] = [int(rgba.size[0]), int(rgba.size[1])]
    return info


def _iter_pairs(psd: Any,
                records: List[Dict[str, Any]]
                ) -> Iterator[Tuple[Dict[str, Any], Any]]:
    """Same pre-order pairing as ``mask_export._iter_layer_records``."""
    return mask_export._iter_layer_records(psd, records)


def _fmt1(value: float) -> str:
    return "%.1f" % float(value)


def _smart_object_bytes(smart: Any) -> Tuple[bytes, str]:
    """Read the embedded PSD/PSB bytes and its source filename.

    psd-tools 1.27's ``SmartObject.open()`` is a context manager yielding a
    BytesIO; older shapes (raw bytes / a plain file-like object) are accepted
    too. Anything unreadable raises so the caller can fail over to footage.
    """
    if smart is None:
        raise ValueError("NO_SMART_OBJECT")
    filename = str(getattr(smart, "filename", "") or "").strip("\x00 ")
    stream = smart.open()
    if isinstance(stream, (bytes, bytearray)):
        raw = bytes(stream)
    elif hasattr(stream, "__enter__") and hasattr(stream, "__exit__"):
        with stream as handle:
            raw = handle.read() if hasattr(handle, "read") else bytes(handle)
    elif hasattr(stream, "read"):
        raw = stream.read()
    else:
        raise ValueError("SMART_OPEN_UNSUPPORTED_TYPE:" +
                         type(stream).__name__)
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        raise ValueError("SMART_OPEN_EMPTY_OR_INVALID")
    return bytes(raw), (filename or "smart_object.psb")


def _embedded_size(embedded: Any) -> List[int]:
    """Embedded comp dimensions from ``PSDImage.size`` (fallback w/h)."""
    size = getattr(embedded, "size", None)
    try:
        return [int(size[0]), int(size[1])]
    except (TypeError, ValueError, IndexError, AttributeError):
        return [int(getattr(embedded, "width", 0) or 0),
                int(getattr(embedded, "height", 0) or 0)]


def _transform_box_points(smart: Any, layer: Any) -> Optional[List[float]]:
    """JSON-safe eight-point transform_box values, or None when unreadable."""
    box = getattr(smart, "transform_box", None)
    if box is None:
        box = getattr(layer, "transform_box", None)
    if box is None:
        return None
    try:
        points = [round(float(v), 3) for v in box]
    except (TypeError, ValueError):
        return None
    return points or None


def _smart_layer_rows(embedded: Any, records: List[Dict[str, Any]],
                      comp_id: int, png_dir: str, mask_mode: str,
                      index_in_comp: Dict[int, int],
                      comp_origin: Dict[int, Tuple[int, int]]
                      ) -> Tuple[List[str], List[Dict[str, Any]],
                                 List[Dict[str, Any]]]:
    """One PNG + one L row per non-group layer of an embedded PSD.

    Position is the embedded layer's bbox centre (comp origin is (0, 0));
    opacity / blend / enabled come from the embedded layer itself. The matte
    field is always empty: embedded layers export exactly one fill PNG here.
    """
    rows: List[str] = []
    infos: List[Dict[str, Any]] = []
    problems: List[Dict[str, Any]] = []
    for rec, layer in _iter_pairs(embedded, records):
        if rec["is_group"]:
            continue
        filename = "smart_%02d_layer_%03d.png" % (comp_id, int(rec["id"]))
        info = export_layer_png(layer, rec, os.path.join(png_dir, filename),
                                mask_mode)
        infos.append(info)
        if info["skipped_reason"] is not None:
            problems.append({"layer_id": int(rec["id"]),
                             "name": str(rec["name"]),
                             "kind": "smart_layer",
                             "reason": str(info["skipped_reason"])})
            png_field = ""
        else:
            png_field = _q(info["path"].replace("\\", "/"))
        index_in_comp[comp_id] = index_in_comp.get(comp_id, 0) + 1
        ox, oy = comp_origin.get(comp_id, (0, 0))
        box = rec["bbox"]
        fields = [
            "L", str(comp_id), str(index_in_comp[comp_id]), _q(rec["name"]),
            png_field,
            _fmt1((box[0] + box[2]) / 2.0 - ox),
            _fmt1((box[1] + box[3]) / 2.0 - oy),
            str(int(rec["opacity"])), _q(rec["blend_mode"]),
            "1" if rec["effective_visible"] else "0", "0"]
        if mask_mode == "matte":
            fields.append("")  # 12th field, always empty for embedded layers
        rows.append("|".join(fields))
    return rows, infos, problems


def _build_plan_rebuild(psd_path: str, out_dir: str,
                        reference_png: Optional[str],
                        style_impl: str) -> Dict[str, Any]:
    """W3 rebuild path: rebuild.extract (scene.json + canvas-aligned assets) followed by
    rebuild.plan.make_plan (top-to-bottom L rows, clip/mask wrapper precomps, adjustment
    layers with A rows, smart objects as transformed nested comps, editable layer-style
    S rows incl. one copy layer per extra same-type instance). Matte mode only."""
    from .rebuild import extract as rb_extract
    from .rebuild import plan as rb_plan
    out_abs = os.path.abspath(out_dir)
    scene_dir = os.path.join(out_abs, "extract")
    rb_extract.extract(psd_path, scene_dir)
    stats = rb_plan.make_plan(os.path.join(scene_dir, "scene.json"), out_abs,
                              style_impl=style_impl, reference_png=reference_png)
    stats["mask_mode"] = "matte"
    stats["rebuild"] = True
    stats["scene_path"] = os.path.join(scene_dir, "scene.json")
    return stats


def build_plan(psd_path: str, out_dir: str,
               mask_mode: str = "matte",
               reference_png: str | None = None,
               smart_as_comp: bool = True,
               rebuild: bool = False,
               style_impl: str = "layer_style") -> Dict[str, Any]:
    """Build PNG exports + the ASCII structure manifest, return JSON-safe stats.

    ``mask_mode="matte"`` (default) emits a fill PNG (own alpha only) plus a
    separate white/grayscale matte PNG for enabled masks, and 12-field L rows;
    ``"baked"`` keeps the W2-1 single-baked-PNG / 11-field behaviour.

    ``reference_png`` (W4, optional) is a truth composite path: it is exported
    as ``png_dir/reference.png`` (RGBA, alpha all 255) and a trailing 2-field
    ``R`` row carries the percent-encoded exported path. C/L rows never change.

    ``smart_as_comp`` (W2-5, default True) turns each ``smartobject`` layer
    into a nested precomp. Embedded sources are shared by content hash; the
    eight-point ``transform_box`` is reported in ``notes`` but not mapped.

    ``rebuild=True`` (W3) switches to the scene.json based generator
    (psd_ae_parity.rebuild.plan); ``style_impl`` is "layer_style" (default, AE Layer
    Styles, chosen by the S2 experiment) or "effects".
    """
    if mask_mode not in MASK_MODES:
        raise ValueError("mask_mode must be one of %r" % (MASK_MODES,))
    if rebuild:
        return _build_plan_rebuild(psd_path, out_dir, reference_png, style_impl)
    psd = descriptor.open_psd(psd_path)
    records = descriptor.walk(psd, 0, "", [])
    canvas = [int(getattr(psd, "width", 0) or 0),
              int(getattr(psd, "height", 0) or 0)]

    out_abs = os.path.abspath(out_dir)
    png_dir = os.path.join(out_abs, "png")
    plan_path = os.path.join(out_abs, "build_plan.txt")
    os.makedirs(png_dir, exist_ok=True)

    root_name = os.path.splitext(os.path.basename(str(psd_path)))[0] or "root"
    c_lines: List[str] = ["|".join([
        "C", "1", _q(root_name), str(canvas[0]), str(canvas[1]), "0", "0"])]
    l_lines: List[str] = []
    comp_origin: Dict[int, Tuple[int, int]] = {1: (0, 0)}
    index_in_comp: Dict[int, int] = {}
    png_info: List[Dict[str, Any]] = []
    matte_info: List[Dict[str, Any]] = []
    failures: List[Dict[str, Any]] = []
    groups = 0
    max_depth = max((int(r["depth"]) for r in records), default=0)
    # W2-5: one comp per distinct embedded source (sha256 of its raw bytes).
    # Smart comps are appended AFTER the existing group comps so their ids
    # (2..1+group_comps) stay untouched; the new comp gets 2+group_comps.
    smart_c_lines: List[str] = []
    smart_l_lines: List[str] = []
    smart_sources: Dict[str, int] = {}
    smart_details: List[Dict[str, Any]] = []
    notes: List[str] = []
    smart_instances = 0
    group_comps = sum(1 for r in records if r["is_group"])
    next_smart_id = 2 + group_comps

    # ancestors[d] = comp id of the group at descriptor depth d enclosing the
    # current record; truncation to the record's depth reproduces walk order.
    ancestors: List[int] = []
    for rec, layer in _iter_pairs(psd, records):
        depth = int(rec["depth"])
        ancestors = ancestors[:depth]
        comp_id = ancestors[-1] if ancestors else 1
        src_comp_id = 0
        if rec["is_group"]:
            groups += 1
            src_comp_id = len(c_lines) + 1  # root comp already occupies id 1
            # All comps share the canvas coordinate system: same size and same
            # origin, no bbox-derived crop/offset (group bbox semantics: W2-5).
            width, height = canvas
            comp_origin[src_comp_id] = (0, 0)
            c_lines.append("|".join([
                "C", str(src_comp_id), _q(rec["name"]), str(width),
                str(height), str(comp_id), str(depth)]))
            ancestors.append(src_comp_id)

        # W2-5: one shared nested comp per distinct embedded smart-object
        # source. "不合并，不独立，作为合成": no merging, no standalone footage.
        smart_src_id = 0
        if (smart_as_comp and not rec["is_group"] and
                rec["kind"] == "smartobject"):
            smart_instances += 1
            smart = getattr(layer, "smart_object", None)
            try:
                raw, src_name = _smart_object_bytes(smart)
                key = hashlib.sha256(raw).hexdigest()
                # A repeated source is only hashed, never re-parsed/re-exported.
                if key not in smart_sources:
                    embedded = PSDImage.open(io.BytesIO(raw))
                    emb_size = _embedded_size(embedded)
                    if int(emb_size[0]) <= 0 or int(emb_size[1]) <= 0:
                        raise ValueError("EMBEDDED_SIZE_UNAVAILABLE")
                    emb_records = descriptor.walk(embedded, 0, "", [])
                    new_id = next_smart_id
                    next_smart_id += 1
                    smart_sources[key] = new_id
                    comp_origin[new_id] = (0, 0)
                    smart_c_lines.append("|".join([
                        "C", str(new_id), _q(src_name), str(emb_size[0]),
                        str(emb_size[1]), str(comp_id), str(depth + 1)]))
                    rows, infos, problems = _smart_layer_rows(
                        embedded, emb_records, new_id, png_dir, mask_mode,
                        index_in_comp, comp_origin)
                    smart_l_lines.extend(rows)
                    png_info.extend(infos)
                    failures.extend(problems)
                    smart_details.append({
                        "comp_id": new_id, "name": src_name,
                        "size": emb_size, "bytes": len(raw),
                        "sha256": key, "embedded_layers": len(rows),
                        "parent_comp_id": comp_id, "depth": depth + 1})
                smart_src_id = smart_sources[key]
                points = _transform_box_points(smart, layer)
                # V1 does NOT map the eight-point transform (no corner-pin /
                # warp); record the exact situation instead of hiding it.
                notes.append(
                    "W2-5 smartobject layer_id=%d name=%s -> comp %d "
                    "source=%s transform_box=%s; eight-point transform_box "
                    "NOT mapped in V1 (no corner-pin/warp); outer precomp "
                    "layer keeps pos/opacity/blend/enabled only." % (
                        int(rec["id"]), str(rec["name"]), smart_src_id,
                        src_name, ("8 points " + repr(points))
                        if points is not None else "UNAVAILABLE"))
            except Exception as exc:
                # Fail OPEN about the reason, then use the old footage path.
                smart_src_id = 0
                failures.append({
                    "layer_id": int(rec["id"]), "name": str(rec["name"]),
                    "kind": "smartobject",
                    "reason": "SMART_SOURCE_FAILED: %s: %s" % (
                        type(exc).__name__, str(exc))})
        if smart_src_id:
            src_comp_id = smart_src_id

        png_field = ""
        matte_field = ""
        if not rec["is_group"] and smart_src_id == 0:
            filename = "layer_%03d.png" % int(rec["id"])
            png_path = os.path.join(png_dir, filename)
            info = export_layer_png(layer, rec, png_path, mask_mode)
            png_info.append(info)
            if info["skipped_reason"] is not None:
                failures.append({"layer_id": int(rec["id"]),
                                 "name": str(rec["name"]),
                                 "kind": "layer",
                                 "reason": str(info["skipped_reason"])})
            else:
                png_field = _q(info["path"].replace("\\", "/"))

            if mask_mode == "matte":
                matte_path = os.path.join(
                    png_dir, "matte_%03d.png" % int(rec["id"]))
                shape = None
                if info["size"] is not None:
                    shape = (int(info["size"][1]), int(info["size"][0]))
                minfo = export_matte_png(layer, matte_path, shape)
                # NO_MASK / MASK_DISABLED are the expected "no matte" cases;
                # real failures are recorded, never silently swallowed.
                if minfo["skipped_reason"] not in (None, "NO_MASK",
                                                   "MASK_DISABLED"):
                    matte_info.append(minfo)
                    failures.append({"layer_id": int(rec["id"]),
                                     "name": str(rec["name"]),
                                     "kind": "matte",
                                     "reason": str(minfo["skipped_reason"])})
                elif minfo["skipped_reason"] is None:
                    matte_info.append(minfo)
                    # Only reference a matte when its fill layer exists.
                    if png_field:
                        matte_field = _q(minfo["path"].replace("\\", "/"))

        index_in_comp[comp_id] = index_in_comp.get(comp_id, 0) + 1
        box = rec["bbox"]
        if src_comp_id != 0 and smart_src_id == 0:
            # All comps share the canvas coordinate system, so the GROUP
            # precomp layer belongs at the canvas centre; a smart-object
            # precomp layer instead keeps its original bbox-centre position.
            pos_x = _fmt1(canvas[0] / 2.0)
            pos_y = _fmt1(canvas[1] / 2.0)
        else:
            ox, oy = comp_origin.get(comp_id, (0, 0))
            pos_x = _fmt1((box[0] + box[2]) / 2.0 - ox)
            pos_y = _fmt1((box[1] + box[3]) / 2.0 - oy)
        fields = [
            "L", str(comp_id), str(index_in_comp[comp_id]), _q(rec["name"]),
            png_field, pos_x, pos_y, str(int(rec["opacity"])),
            _q(rec["blend_mode"]), "1" if rec["effective_visible"] else "0",
            str(src_comp_id)]
        if mask_mode == "matte":
            fields.append(matte_field)  # 12th field, empty when no matte
        l_lines.append("|".join(fields))

    # W4 strict-mode reference layer: optional, always the LAST manifest row.
    r_lines: List[str] = []
    ref_out: Optional[str] = None
    ref_source: Optional[str] = None
    if reference_png is not None:
        ref_info = export_reference_png(
            reference_png, os.path.join(png_dir, "reference.png"))
        ref_out = ref_info["path"]
        ref_source = os.path.abspath(reference_png)
        r_lines.append("R|" + _q(ref_out.replace("\\", "/")))

    notes.append(
        "W2-5 smart_as_comp=%s: %d smartobject instance(s) -> %d nested "
        "comp(s) from %d unique embedded source(s); eight-point "
        "transform_box NOT mapped in V1." % (
            bool(smart_as_comp), smart_instances, len(smart_sources),
            len(smart_sources)))

    # W2-5: smart C rows go after the original C rows and smart L rows after
    # the original L rows, so existing ids / layer order (and hence the JSX
    # reverse-order stack) are untouched.
    content = "\n".join(c_lines + smart_c_lines + l_lines + smart_l_lines +
                        r_lines) + "\n"
    content.encode("ascii")  # fail loudly instead of emitting non-ASCII bytes
    with open(plan_path, "w", encoding="ascii", newline="\n") as handle:
        handle.write(content)

    return {
        "plan_path": plan_path,
        "png_dir": png_dir,
        "comps": len(c_lines) + len(smart_c_lines),
        "layers": len(l_lines) + len(smart_l_lines),
        "groups": groups,
        "png_count": sum(1 for i in png_info if i["skipped_reason"] is None),
        "matte_count": sum(1 for i in matte_info
                           if i["skipped_reason"] is None),
        "mask_mode": mask_mode,
        # W4: exported fully-opaque reference PNG (None when not requested).
        "reference_png": ref_out,
        "reference_source": ref_source,
        "bytes": os.path.getsize(plan_path),
        "max_depth": max_depth,
        # W2-5: smartobject -> nested precomp diagnostics.
        "smart_comps": len(smart_sources),
        "smart_source_count": len(smart_sources),
        "smart_instances": smart_instances,
        "smart_sources": smart_details,
        "notes": notes,
        # Extra JSON-safe diagnostics: never a silent skip.
        "failures": failures,
    }
