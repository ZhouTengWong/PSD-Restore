# -*- coding: utf-8 -*-
"""W1 offline extractor: PSD -> scene.json + canvas-aligned assets.

Pure Python (psd-tools / Pillow / numpy); never starts After Effects and
never writes to the source PSD. Output layout (all under --out):

    scene.json            document + full layer tree (psd-tools order,
                          i.e. children listed bottom -> top)
    icc.icc               embedded ICC profile (verbatim), if any
    layers/<id>.png       RGBA, canvas-sized, raw layer pixels (no mask,
                          no layer style), colour-bled into alpha=0 areas
    masks/<id>.png        L, canvas-sized user (pixel) mask, outside the
                          mask rect filled with background_color
    smart/<id>.<ext>      embedded smart-object source file

CLI:

    python -m psd_ae_parity.rebuild.extract --psd <path> --out <dir>
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from psd_tools import PSDImage
from psd_tools.constants import Resource, Tag
from psd_tools.psd.descriptor import List as DescriptorList
from psd_tools.psd.parse_limits import ParseLimits

LIMITS = ParseLimits(max_objects=20_000_000, max_nesting_depth=1024)
SCHEMA_VERSION = 1
BLEED_ITERATIONS = 16  # >= 8 px colour bleed; rest filled with mean colour

# --------------------------------------------------------------------------
# descriptor -> JSON
# --------------------------------------------------------------------------

def _key(k: Any) -> str:
    if isinstance(k, bytes):
        k = k.decode("latin-1")
    return str(k).strip()


def _clean_str(s: str) -> str:
    return s.replace("\x00", "")


def desc_to_json(v: Any, _depth: int = 0) -> Any:
    """Generic, lossless-enough conversion of a psd-tools descriptor value."""
    if _depth > 64:
        return "<depth-limit>"
    name = type(v).__name__
    if v is None or isinstance(v, (bool, int, float)) and not hasattr(v, "value"):
        return v
    if isinstance(v, str):
        return _clean_str(v)
    if isinstance(v, (bytes, bytearray)):
        return {"_bytes_hex": bytes(v).hex()}
    if name == "Enumerated":
        return {"_enum": _key(v.typeID), "value": _key(v.enum)}
    if name == "UnitFloat":
        unit = getattr(v, "unit", None)
        return {"value": float(v.value),
                "unit": getattr(unit, "name", str(unit))}
    if name in ("Bool",):
        return bool(v.value)
    if name in ("Integer", "LargeInteger"):
        return int(v.value)
    if name in ("Double",):
        return float(v.value)
    if name in ("String",):
        return _clean_str(str(v.value))
    if hasattr(v, "items") and callable(v.items):
        return {_key(k): desc_to_json(x, _depth + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [desc_to_json(x, _depth + 1) for x in v]
    if hasattr(v, "value"):
        return desc_to_json(v.value, _depth + 1)
    return repr(v)


def _scalar(v: Any) -> Any:
    """Plain number/bool/str of a descriptor leaf (UnitFloat -> value)."""
    if v is None:
        return None
    name = type(v).__name__
    if name == "Enumerated":
        return _key(v.enum)
    if name == "UnitFloat":
        return float(v.value)
    if name == "Bool":
        return bool(v.value)
    if name in ("Integer", "LargeInteger"):
        return int(v.value)
    if name == "Double":
        return float(v.value)
    if name == "String":
        return _clean_str(str(v.value))
    if hasattr(v, "value"):
        return _scalar(v.value)
    if isinstance(v, str):
        return _clean_str(v)
    return v


def _get(d: Any, key: str, default: Any = None) -> Any:
    if d is None:
        return default
    bkey = key.encode("latin-1")
    for k in (bkey, bkey.ljust(4), key):
        try:
            if k in d:
                return d[k]
        except TypeError:
            continue
    return default


# --------------------------------------------------------------------------
# enum vocabularies
# --------------------------------------------------------------------------
BLEND_ENUM = {
    # legacy 4-char codes -> modern names
    "Nrml": "normal", "Dslv": "dissolve", "Drkn": "darken", "Mltp": "multiply",
    "CBrn": "colorBurn", "Lghn": "lighten", "Scrn": "screen",
    "CDdg": "colorDodge", "Ovrl": "overlay", "SftL": "softLight",
    "HrdL": "hardLight", "Dfrn": "difference", "Xclu": "exclusion",
    "H": "hue", "Strt": "saturation", "Clr": "color", "Lmns": "luminosity",
}
STROKE_POSITION = {"OutF": "outside", "InsF": "inside", "CtrF": "center"}
STROKE_FILL = {"SClr": "color", "GrFl": "gradient", "Ptrn": "pattern"}
GLOW_TECHNIQUE = {"SfBL": "softer", "PrBL": "precise"}
GLOW_SOURCE = {"SrcE": "edge", "SrcC": "center"}
BEVEL_STYLE = {"OtrB": "outer_bevel", "InrB": "inner_bevel", "Embs": "emboss",
               "PlEb": "pillow_emboss", "strokeEmboss": "stroke_emboss"}
BEVEL_TECHNIQUE = {"SfBL": "smooth", "PrBL": "chisel_hard", "Slmt": "chisel_soft"}
BEVEL_DIRECTION = {"In": "up", "Out": "down"}

# descriptor key -> canonical effect type
EFFECT_KEYS = {
    "DrSh": "drop_shadow", "dropShadowMulti": "drop_shadow",
    "IrSh": "inner_shadow", "innerShadowMulti": "inner_shadow",
    "OrGl": "outer_glow", "IrGl": "inner_glow",
    "ebbl": "bevel_emboss", "ChFX": "satin",
    "SoFi": "color_overlay", "solidFillMulti": "color_overlay",
    "GrFl": "gradient_overlay", "gradientFillMulti": "gradient_overlay",
    "patternFill": "pattern_overlay", "patternFillMulti": "pattern_overlay",
    "FrFX": "stroke", "frameFXMulti": "stroke",
}


def _blend(v: Any) -> Optional[str]:
    s = _scalar(v)
    if s is None:
        return None
    s = str(s).strip()
    return BLEND_ENUM.get(s, s)


def _color(d: Any) -> Optional[Dict[str, Any]]:
    if d is None:
        return None
    r, g, b = (_scalar(_get(d, k)) for k in ("Rd", "Grn", "Bl"))
    if r is None or g is None or b is None:
        return {"unparsed": desc_to_json(d)}
    rgbf = [float(r), float(g), float(b)]
    return {"rgb": [int(round(max(0.0, min(255.0, c)))) for c in rgbf],
            "rgb_float": rgbf}


def _pct_fields(out: Dict[str, Any], name: str, pct: Any) -> None:
    pct = _scalar(pct)
    if pct is None:
        return
    out[name + "_pct"] = float(pct)
    out[name] = int(round(float(pct) * 2.55))  # 0-255


def parse_effect(etype: str, d: Any, idx: int, global_angle: Optional[float],
                 global_altitude: Optional[float]) -> Dict[str, Any]:
    e: Dict[str, Any] = {
        "type": etype,
        "index_in_type": idx,
        "enabled": bool(_scalar(_get(d, "enab", False))),
        "present": bool(_scalar(_get(d, "present", True))),
        "show_in_dialog": bool(_scalar(_get(d, "showInDialog", True))),
    }
    md = _get(d, "Md")
    if md is not None:
        e["blend_mode"] = _blend(md)
    clr = _get(d, "Clr")
    if clr is not None:
        e["color"] = _color(clr)
    _pct_fields(e, "opacity", _get(d, "Opct"))
    # angle / global light
    lagl = _get(d, "lagl")
    if lagl is not None:
        e["angle_local"] = float(_scalar(lagl))
        uglg = bool(_scalar(_get(d, "uglg", False)))
        e["use_global_light"] = uglg
        if uglg and global_angle is not None:
            e["angle"] = float(global_angle)
            e["global_light_used"] = True
        else:
            e["angle"] = e["angle_local"]
            e["global_light_used"] = False
    for src, dst in (("Dstn", "distance"), ("Ckmt", "spread_choke"),
                     ("blur", "size"), ("Nose", "noise_pct"),
                     ("ShdN", "jitter_pct"), ("Inpr", "range_pct"),
                     ("Sz", "stroke_size"), ("Sftn", "soften"),
                     ("srgR", "depth_pct"), ("Scl", "scale_pct")):
        v = _get(d, src)
        if v is not None:
            e[dst] = _scalar(v)
    for src, dst in (("AntA", "anti_alias"), ("layerConceals", "layer_conceals"),
                     ("Invr", "invert"), ("overprint", "overprint"),
                     ("Rvrs", "reverse"), ("Dthr", "dither"), ("Algn", "align")):
        v = _get(d, src)
        if v is not None:
            e[dst] = bool(_scalar(v))
    trns = _get(d, "TrnS") or _get(d, "MpgS")
    if trns is not None:
        e["contour"] = _scalar(_get(trns, "Nm"))
    if _get(d, "GlwT") is not None:
        raw = _scalar(_get(d, "GlwT"))
        e["technique"] = GLOW_TECHNIQUE.get(raw, raw)
    if _get(d, "glwS") is not None:
        raw = _scalar(_get(d, "glwS"))
        e["glow_source"] = GLOW_SOURCE.get(raw, raw)
    if etype == "stroke":
        raw = _scalar(_get(d, "Styl"))
        e["position"] = STROKE_POSITION.get(raw, raw)
        e["position_raw"] = raw
        raw = _scalar(_get(d, "PntT"))
        e["fill_type"] = STROKE_FILL.get(raw, raw)
    if etype == "bevel_emboss":
        raw = _scalar(_get(d, "bvlS"))
        e["style"] = BEVEL_STYLE.get(raw, raw)
        raw = _scalar(_get(d, "bvlT"))
        e["technique"] = BEVEL_TECHNIQUE.get(raw, raw)
        raw = _scalar(_get(d, "bvlD"))
        e["direction"] = BEVEL_DIRECTION.get(raw, raw)
        lald = _get(d, "Lald")
        if lald is not None:
            e["altitude_local"] = float(_scalar(lald))
            if e.get("use_global_light") and global_altitude is not None:
                e["altitude"] = float(global_altitude)
            else:
                e["altitude"] = e["altitude_local"]
        e["highlight"] = {"blend_mode": _blend(_get(d, "hglM")),
                          "color": _color(_get(d, "hglC"))}
        _pct_fields(e["highlight"], "opacity", _get(d, "hglO"))
        e["shadow"] = {"blend_mode": _blend(_get(d, "sdwM")),
                       "color": _color(_get(d, "sdwC"))}
        _pct_fields(e["shadow"], "opacity", _get(d, "sdwO"))
        e["use_contour"] = bool(_scalar(_get(d, "useShape", False)))
        e["use_texture"] = bool(_scalar(_get(d, "useTexture", False)))
        ptrn = _get(d, "Ptrn")
        if e["use_texture"] or ptrn is not None:
            e["texture"] = {
                "name": _scalar(_get(ptrn, "Nm")) if ptrn is not None else None,
                "id": _scalar(_get(ptrn, "Idnt")) if ptrn is not None else None,
                "scale_pct": _scalar(_get(d, "Scl")),
                "depth_pct": _scalar(_get(d, "textureDepth")),
                "invert": _scalar(_get(d, "InvT")),
                "link_with_layer": _scalar(_get(d, "Algn")),
            }
    if etype == "pattern_overlay":
        ptrn = _get(d, "Ptrn")
        if ptrn is not None:
            e["pattern"] = {"name": _scalar(_get(ptrn, "Nm")),
                            "id": _scalar(_get(ptrn, "Idnt"))}
    if etype == "gradient_overlay" or (etype == "stroke" and _get(d, "Grad") is not None):
        ang = _get(d, "Angl")
        if ang is not None:
            e["gradient_angle"] = _scalar(ang)
        gt = _get(d, "Type")
        if gt is not None:
            e["gradient_type"] = _scalar(gt)
        grad = _get(d, "Grad")
        if grad is not None:
            e["gradient_name"] = _scalar(_get(grad, "Nm"))
    e["raw"] = desc_to_json(d)
    return e


def _effects_block(layer: Any) -> Tuple[Optional[str], Any]:
    # Same precedence as psd_tools.api.effects
    for tag in (Tag.OBJECT_BASED_EFFECTS_LAYER_INFO,
                Tag.OBJECT_BASED_EFFECTS_LAYER_INFO_V0,
                Tag.OBJECT_BASED_EFFECTS_LAYER_INFO_V1):
        if tag in layer.tagged_blocks:
            return _key(tag.value), layer.tagged_blocks.get_data(tag)
    return None, None


def extract_effects(layer: Any, global_angle: Optional[float],
                    global_altitude: Optional[float]) -> Dict[str, Any]:
    tag, block = _effects_block(layer)
    result: Dict[str, Any] = {"source_tag": tag, "master_switch": None,
                              "scale_pct": None, "instances": [],
                              "placeholders_skipped": 0, "unknown_keys": []}
    if block is None:
        return result
    result["master_switch"] = _scalar(_get(block, "masterFXSwitch"))
    result["scale_pct"] = _scalar(_get(block, "Scl"))
    counters: Dict[str, int] = {}
    for k, v in block.items():
        key = _key(k)
        if key in ("Scl", "masterFXSwitch", "numModifyingFX"):
            continue
        etype = EFFECT_KEYS.get(key)
        if etype is None:
            result["unknown_keys"].append(key)
            continue
        items = list(v) if key.endswith("Multi") else [v]
        for item in items:
            # Same rule as psd-tools: entries with present=False are dialog
            # placeholders, not real effects in the Layers panel.
            if not bool(_scalar(_get(item, "present", False))):
                result["placeholders_skipped"] += 1
                continue
            idx = counters.get(etype, 0)
            counters[etype] = idx + 1
            eff = parse_effect(etype, item, idx, global_angle, global_altitude)
            eff["source_key"] = key
            result["instances"].append(eff)
    return result


# --------------------------------------------------------------------------
# pixels / masks
# --------------------------------------------------------------------------

def _to_canvas(img: Image.Image, offset: Tuple[int, int],
               canvas: Tuple[int, int], mode: str, fill: Any) -> Image.Image:
    base = Image.new(mode, canvas, fill)
    if img.mode != mode:
        img = img.convert(mode)
    base.paste(img, (int(offset[0]), int(offset[1])))
    return base


def bleed_rgb(arr: np.ndarray, iterations: int = BLEED_ITERATIONS) -> Dict[str, Any]:
    """In-place colour bleed into alpha==0 pixels (RGB only; alpha untouched).

    Iterative 8-neighbour dilation for 'iterations' px, then the remaining
    transparent pixels get the alpha-weighted mean colour of the layer.
    """
    alpha = arr[..., 3]
    known = alpha > 0
    info = {"empty": not bool(known.any()), "bleed_px": iterations,
            "bled_pixels": 0, "mean_filled_pixels": 0, "mean_rgb": None}
    if info["empty"] or known.all():
        return info
    w = alpha.astype(np.float64)
    mean = (arr[..., :3].astype(np.float64) * w[..., None]).sum((0, 1)) / w.sum()
    info["mean_rgb"] = [int(round(c)) for c in mean]
    ys, xs = np.nonzero(known)
    h, wd = alpha.shape
    y0 = max(0, int(ys.min()) - iterations - 1)
    y1 = min(h, int(ys.max()) + iterations + 2)
    x0 = max(0, int(xs.min()) - iterations - 1)
    x1 = min(wd, int(xs.max()) + iterations + 2)
    rgb = arr[y0:y1, x0:x1, :3].astype(np.float64)
    kn = known[y0:y1, x0:x1].copy()
    orig_unknown = ~kn
    hh, ww = kn.shape
    for _ in range(iterations):
        kp = np.pad(kn, 1)
        rp = np.pad(rgb * kn[..., None], ((1, 1), (1, 1), (0, 0)))
        cnt = np.zeros(kn.shape, np.float64)
        acc = np.zeros(rgb.shape, np.float64)
        for dy in (0, 1, 2):
            for dx in (0, 1, 2):
                if dy == 1 and dx == 1:
                    continue
                cnt += kp[dy:dy + hh, dx:dx + ww]
                acc += rp[dy:dy + hh, dx:dx + ww]
        new = (~kn) & (cnt > 0)
        if not new.any():
            break
        rgb[new] = acc[new] / cnt[new][:, None]
        kn |= new
    filled = orig_unknown & kn
    info["bled_pixels"] = int(filled.sum())
    region = arr[y0:y1, x0:x1, :3]
    region[filled] = np.clip(np.round(rgb[filled]), 0, 255).astype(np.uint8)
    # everything still transparent & not bled -> mean colour
    rest = ~known
    rest[y0:y1, x0:x1] &= ~filled
    info["mean_filled_pixels"] = int(rest.sum())
    arr[rest, :3] = np.array(info["mean_rgb"], np.uint8)
    return info


def export_pixels(layer: Any, canvas: Tuple[int, int], path: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"file": None, "source": "topil", "error": None}
    try:
        img = layer.topil()
    except Exception as exc:  # pragma: no cover - defensive
        img = None
        out["error"] = "topil failed: %r" % (exc,)
    if img is None:
        out["source"] = None
        out["empty"] = True
        if out["error"] is None:
            out["error"] = "no pixel data (topil returned None)"
        return out
    out["layer_size"] = [img.width, img.height]
    out["layer_offset"] = [int(layer.offset[0]), int(layer.offset[1])]
    out["source_mode"] = img.mode
    rgba = _to_canvas(img.convert("RGBA"), layer.offset, canvas, "RGBA", (0, 0, 0, 0))
    arr = np.array(rgba)
    before_alpha = arr[..., 3].copy()
    info = bleed_rgb(arr)
    if not np.array_equal(before_alpha, arr[..., 3]):  # pragma: no cover
        raise RuntimeError("colour bleed changed alpha")
    out.update(info)
    out["alpha_nonzero_pixels"] = int((before_alpha > 0).sum())
    lx, ly = out["layer_offset"]
    cw, ch = canvas
    out["cropped_by_canvas"] = bool(lx < 0 or ly < 0 or lx + img.width > cw
                                    or ly + img.height > ch)
    Image.fromarray(arr, "RGBA").save(path)
    out["file"] = path
    return out


def _flag(obj: Any, name: str) -> Any:
    try:
        return getattr(obj, name)
    except Exception:
        return None


def export_mask(layer: Any, canvas: Tuple[int, int], path: str) -> Optional[Dict[str, Any]]:
    mask = layer.mask
    if mask is None:
        return None
    flags = _flag(mask, "flags")
    params = _flag(mask, "parameters")
    info: Dict[str, Any] = {
        "has_pixel_mask": True,
        "disabled": bool(_flag(mask, "disabled")),
        "invert": bool(_flag(flags, "invert_mask")) if flags is not None else False,
        "pos_relative_to_layer": bool(_flag(flags, "pos_relative_to_layer"))
        if flags is not None else False,
        "density": 255, "feather": 0.0,
        "density_feather_source": "default (no mask parameters block)",
        "background_color": int(_flag(mask, "background_color") or 0),
        "bbox": [int(v) for v in mask.bbox],
        "file": None,
    }
    if params is not None:
        d = _flag(params, "user_mask_density")
        f = _flag(params, "user_mask_feather")
        if d is not None:
            info["density"] = int(d)
        if f is not None:
            info["feather"] = float(f)
        info["density_feather_source"] = "mask parameters"
    try:
        img = mask.topil()
    except Exception as exc:
        img = None
        info["topil_error"] = repr(exc)
    l, t, r, b = info["bbox"]
    canvas_img = Image.new("L", canvas, info["background_color"])
    if img is not None and r > l and b > t:
        canvas_img.paste(img.convert("L"), (l, t))
        info["mask_rect_empty"] = False
    else:
        info["mask_rect_empty"] = True  # whole mask == background_color
    canvas_img.save(path)
    info["file"] = path
    arr = np.asarray(canvas_img)
    info["stats"] = {"min": int(arr.min()), "max": int(arr.max()),
                     "mean": round(float(arr.mean()), 3)}
    return info


# --------------------------------------------------------------------------
# smart objects / adjustments / text
# --------------------------------------------------------------------------
SO_EXT = {"8bps": "psd", "8bpb": "psb", "giff": "gif", "png": "png",
          "JPEG": "jpg", "jpeg": "jpg", "TIFF": "tif", "PDF": "pdf"}


FILTER_TYPES = {"HStr": "huesaturation", "GsnB": "gaussian_blur", "Lvls": "levels"}


def _levels_params(flt: Any) -> Dict[str, Any]:
    def sequence(v):
        return v if isinstance(v, (DescriptorList, list, tuple)) else []

    def number(v):
        value = _scalar(v)
        return value if type(value) in (int, float) else None

    edits = []
    for adj in sequence(_get(flt, "Adjs")):
        refs = sequence(_get(adj, "Chnl"))
        channel = getattr(refs[0], "enum", None) if len(refs) == 1 else None
        edits.append({
            "channel": _key(channel) if channel is not None else None,
            "input": [number(v) for v in sequence(_get(adj, "Inpt"))],
            "gamma": number(_get(adj, "Gmm", 1)),
            "output": [number(v) for v in sequence(_get(adj, "Otpt", [0, 255]))],
        })
    return {"adjs": edits}


def _fourcc(v: Any) -> Optional[str]:
    try:
        n = int(v)
        return n.to_bytes(4, "big").decode("latin-1")
    except Exception:
        return None


def extract_smart_filters(layer: Any) -> Optional[Dict[str, Any]]:
    """Smart filters (SoLd/SoLE 'filterFX'). The list is kept in stored order
    (filterFXList index 0 first); typed params for Hue/Saturation, Levels and Gaussian Blur,
    the raw descriptor for everything else."""
    data = None
    for tag in ("SMART_OBJECT_LAYER_DATA1", "SMART_OBJECT_LAYER_DATA2"):
        t = getattr(Tag, tag, None)
        if t is None:
            continue
        try:
            data = layer.tagged_blocks.get_data(t)
        except Exception:
            data = None
        if data is not None:
            break
    dd = getattr(data, "data", data)
    fx = _get(dd, "filterFX") if dd is not None else None
    if fx is None:
        return None
    out: Dict[str, Any] = {"enabled": bool(_scalar(_get(fx, "enab", True))),
                           "mask_enabled": _scalar(_get(fx, "filterMaskEnable")),
                           "order": "stored filterFXList order (index 0 first)",
                           "filters": []}
    for it in _get(fx, "filterFXList") or []:
        fid = _scalar(_get(it, "filterID"))
        code = _fourcc(fid)
        flt = _get(it, "Fltr")
        bo = _get(it, "blendOptions")
        rec: Dict[str, Any] = {"name": _scalar(_get(it, "Nm")), "filter_id": fid,
                               "code": code, "type": FILTER_TYPES.get(code or "", "unknown"),
                               "enabled": bool(_scalar(_get(it, "enab", True))),
                               "blend_mode": _blend(_get(bo, "Md")) if bo is not None else None,
                               "opacity_pct": _scalar(_get(bo, "Opct")) if bo is not None else None,
                               "params": {}, "raw": desc_to_json(flt)}
        if rec["type"] == "huesaturation":
            adjs = []
            for a in _get(flt, "Adjs") or []:
                adjs.append({"hue": _scalar(_get(a, "H")), "saturation": _scalar(_get(a, "Strt")),
                             "lightness": _scalar(_get(a, "Lght")),
                             "has_range": _get(a, "LclR") is not None})
            rec["params"] = {"colorize": bool(_scalar(_get(flt, "Clrz", False))), "adjs": adjs}
        elif rec["type"] == "levels":
            rec["params"] = _levels_params(flt)
        elif rec["type"] == "gaussian_blur":
            rec["params"] = {"radius": _scalar(_get(flt, "Rds"))}
        out["filters"].append(rec)
    return out


def export_smart(layer: Any, lid: int, out_dir: str) -> Dict[str, Any]:
    so = layer.smart_object
    info: Dict[str, Any] = {"kind": _flag(so, "kind"),
                            "filename": _flag(so, "filename"),
                            "filetype": None, "unique_id": _flag(so, "unique_id"),
                            "file": None, "size_bytes": None, "nested": None,
                            "error": None}
    ft = _flag(so, "filetype")
    info["filetype"] = ft.decode("latin-1") if isinstance(ft, bytes) else ft
    try:
        tb = so.transform_box
        info["transform_box"] = [float(v) for v in tb] if tb is not None else None
    except Exception:
        info["transform_box"] = None
    try:
        info["smart_filters"] = extract_smart_filters(layer)
    except Exception as exc:
        info["smart_filters"] = {"error": repr(exc)}
    try:
        data = so.data
    except Exception as exc:
        data = None
        info["error"] = "data unavailable: %r" % (exc,)
    if not data:
        info["error"] = info["error"] or "no embedded data (kind=%s)" % info["kind"]
        return info
    fname = info["filename"] or ""
    ext = os.path.splitext(fname)[1].lstrip(".").lower()
    if not ext:
        ext = SO_EXT.get((info["filetype"] or "").strip(), "bin")
    path = os.path.join(out_dir, "%d.%s" % (lid, ext))
    with open(path, "wb") as fh:
        fh.write(data)
    info["file"] = path
    info["size_bytes"] = len(data)
    info["ext"] = ext
    ftype = (info["filetype"] or "").strip()
    try:
        if ftype in ("8bps", "8bpb") or ext in ("psd", "psb"):
            sub = PSDImage.open(io.BytesIO(data), parse_limits=LIMITS)
            info["nested"] = {
                "format": "psb" if sub.version == 2 else "psd",
                "width": sub.width, "height": sub.height,
                "depth": sub.depth,
                "color_mode": getattr(sub.color_mode, "name", str(sub.color_mode)),
                "top_level_layers": [{"name": c.name, "kind": c.kind,
                                      "visible": bool(c.visible),
                                      "bbox": [int(v) for v in c.bbox]}
                                     for c in sub],
                "descendant_count": sum(1 for _ in sub.descendants()),
            }
        else:
            with Image.open(io.BytesIO(data)) as im:
                info["nested"] = {"format": im.format, "width": im.width,
                                  "height": im.height, "mode": im.mode,
                                  "n_frames": getattr(im, "n_frames", 1)}
    except Exception as exc:
        info["nested_error"] = repr(exc)
    return info


def _raw_hex(layer: Any, tag: Any) -> Optional[str]:
    try:
        data = layer.tagged_blocks[tag].data
        if hasattr(data, "tobytes"):
            return data.tobytes().hex()
        if isinstance(data, (bytes, bytearray)):
            return bytes(data).hex()
    except Exception:
        return None
    return None


def extract_adjustment(layer: Any) -> Dict[str, Any]:
    kind = layer.kind
    out: Dict[str, Any] = {"type": kind, "parsed": False}
    try:
        if kind == "brightnesscontrast":
            cg = None
            if Tag.CONTENT_GENERATOR_EXTRA_DATA in layer.tagged_blocks:
                cg = layer.tagged_blocks.get_data(Tag.CONTENT_GENERATOR_EXTRA_DATA)
            legacy = layer.tagged_blocks.get_data(Tag.BRIGHTNESS_AND_CONTRAST) \
                if Tag.BRIGHTNESS_AND_CONTRAST in layer.tagged_blocks else None
            if cg is not None:
                out.update({
                    "source": "CgEd (CONTENT_GENERATOR_EXTRA_DATA)",
                    "brightness": _scalar(_get(cg, "Brgh")),
                    "contrast": _scalar(_get(cg, "Cntr")),
                    "use_legacy": bool(_scalar(_get(cg, "useLegacy", False))),
                    "mean": _scalar(_get(cg, "means")),
                    "lab": _scalar(_get(cg, "Lab")),
                    "auto": _scalar(_get(cg, "Auto")),
                    "raw": desc_to_json(cg),
                })
                out["parsed"] = out["brightness"] is not None and out["contrast"] is not None
            if legacy is not None:
                out["legacy_brit_block"] = {
                    "brightness": _flag(legacy, "brightness"),
                    "contrast": _flag(legacy, "contrast"),
                    "mean": _flag(legacy, "mean"),
                    "hex": _raw_hex(layer, Tag.BRIGHTNESS_AND_CONTRAST)}
                if cg is None:
                    out.update({"source": "brit block (legacy)",
                                "brightness": _flag(legacy, "brightness"),
                                "contrast": _flag(legacy, "contrast"),
                                "use_legacy": True})
                    out["parsed"] = True
            if not out["parsed"]:
                out["reason"] = "neither CgEd nor brit block found"
        elif kind == "huesaturation":
            hs = layer.tagged_blocks.get_data(Tag.HUE_SATURATION)
            master = list(_flag(hs, "master") or [])
            colz = list(_flag(hs, "colorization") or [])
            out.update({
                "source": "hue2 block",
                "version": _flag(hs, "version"),
                "colorize": bool(_flag(hs, "enable")),
                "master": {"hue": master[0], "saturation": master[1],
                           "lightness": master[2]} if len(master) == 3 else None,
                "colorization": {"hue": colz[0], "saturation": colz[1],
                                 "lightness": colz[2]} if len(colz) == 3 else None,
                "ranges": [{"range": list(it[0]), "hsl": list(it[1])}
                           for it in (_flag(hs, "items") or [])],
                "hex": _raw_hex(layer, Tag.HUE_SATURATION),
            })
            out["parsed"] = out["master"] is not None
            if not out["parsed"]:
                out["reason"] = "hue2 master tuple missing"
        else:
            out["reason"] = "adjustment kind not handled by W1"
    except Exception as exc:
        out["parsed"] = False
        out["reason"] = "parse error: %r" % (exc,)
    if not out["parsed"]:
        for tag in (Tag.BRIGHTNESS_AND_CONTRAST, Tag.HUE_SATURATION,
                    Tag.CONTENT_GENERATOR_EXTRA_DATA):
            if tag in layer.tagged_blocks:
                out.setdefault("raw_hex", {})[_key(tag.value)] = _raw_hex(layer, tag)
    return out


def extract_text(layer: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {"text": None}
    try:
        out["text"] = _clean_str(str(layer.text))
    except Exception as exc:
        out["error"] = repr(exc)
        return out
    scale_y = 1.0
    try:
        tr = [float(v) for v in layer.transform]
        out["transform"] = tr
        scale_y = (tr[2] ** 2 + tr[3] ** 2) ** 0.5
    except Exception:
        pass
    try:
        fonts = [_clean_str(str(getattr(f.get("Name"), "value", f.get("Name"))))
                 for f in layer.resource_dict.get("FontSet", [])]
        out["font_set"] = fonts
        runs = []
        run_arr = layer.engine_dict["StyleRun"]["RunArray"]
        lengths = list(layer.engine_dict["StyleRun"].get("RunLengthArray", []))
        for i, run in enumerate(run_arr):
            ssd = run["StyleSheet"]["StyleSheetData"]
            fidx = ssd.get("Font")
            size = ssd.get("FontSize")
            fc = ssd.get("FillColor")
            color = None
            if fc is not None:
                vals = [float(v) for v in fc.get("Values", [])]
                if len(vals) == 4:
                    color = {"argb_float": vals,
                             "rgb": [int(round(v * 255)) for v in vals[1:]]}

            def _plain(x: Any) -> Any:
                if x is None or isinstance(x, (bool, int, float, str)):
                    return x
                try:
                    return float(x)
                except Exception:
                    return str(x)
            runs.append({
                "length": int(lengths[i]) if i < len(lengths) else None,
                "font": fonts[int(fidx)] if fidx is not None and int(fidx) < len(fonts) else None,
                "font_size": float(size) if size is not None else None,
                "font_size_px_effective": round(float(size) * scale_y, 3)
                if size is not None else None,
                "fill_color": color,
                "tracking": _plain(ssd.get("Tracking")),
                "faux_bold": _plain(ssd.get("FauxBold")),
                "faux_italic": _plain(ssd.get("FauxItalic")),
            })
        out["runs"] = runs
    except Exception as exc:
        out["style_error"] = repr(exc)
    return out


# --------------------------------------------------------------------------
# document / tree
# --------------------------------------------------------------------------

def _resource(psd: PSDImage, res: Any) -> Any:
    try:
        if res in psd.image_resources:
            return psd.image_resources.get_data(res)
    except Exception:
        return None
    return None


def extract_document(psd: PSDImage, out_dir: str) -> Dict[str, Any]:
    angle = _resource(psd, Resource.GLOBAL_ANGLE)
    alt = _resource(psd, Resource.GLOBAL_ALTITUDE)
    doc: Dict[str, Any] = {
        "canvas": [psd.width, psd.height],
        "color_mode": getattr(psd.color_mode, "name", str(psd.color_mode)),
        "depth": psd.depth,
        "global_light_angle": float(angle) if angle is not None else None,
        "global_light_altitude": float(alt) if alt is not None else None,
        "icc": {"present": False},
    }
    icc = _resource(psd, Resource.ICC_PROFILE)
    if icc:
        data = bytes(icc)
        p = os.path.join(out_dir, "icc.icc")
        with open(p, "wb") as fh:
            fh.write(data)
        info: Dict[str, Any] = {"present": True, "file": p, "size_bytes": len(data)}
        try:
            from PIL import ImageCms
            prof = ImageCms.ImageCmsProfile(io.BytesIO(data))
            info["description"] = ImageCms.getProfileDescription(prof).strip()
        except Exception as exc:
            info["description_error"] = repr(exc)
        doc["icc"] = info
    return doc


def _blend_name(layer: Any) -> str:
    bm = layer.blend_mode
    return getattr(bm, "name", str(bm)).lower()


ADJUSTMENT_KINDS = ("brightnesscontrast", "huesaturation", "levels", "curves",
                    "exposure", "vibrance", "colorbalance", "blackandwhite",
                    "photofilter", "channelmixer", "colorlookup", "invert",
                    "posterize", "threshold", "selectivecolor", "gradientmap")


class _Ctx:
    def __init__(self, psd: PSDImage, out_dir: str) -> None:
        self.psd = psd
        self.canvas = (psd.width, psd.height)
        self.out = out_dir
        self.dirs = {k: os.path.join(out_dir, k) for k in ("layers", "masks", "smart")}
        for d in self.dirs.values():
            os.makedirs(d, exist_ok=True)
        self.global_angle: Optional[float] = None
        self.global_altitude: Optional[float] = None
        self.counter = 0
        self.problems: List[Dict[str, Any]] = []


def _rel(ctx: _Ctx, path: Optional[str]) -> Optional[str]:
    if not path:
        return path
    return os.path.relpath(path, ctx.out).replace("\\", "/")


def describe(ctx: _Ctx, layer: Any, parent_id: Optional[int],
             clip_base_id: Optional[int]) -> Dict[str, Any]:
    ctx.counter += 1
    lid = int(layer.layer_id)
    fill = layer.fill_opacity
    node: Dict[str, Any] = {
        "id": lid,
        "order_index": ctx.counter,  # 1-based depth-first traversal order
        "name": layer.name,
        "kind": layer.kind,
        "is_group": bool(layer.is_group()),
        "parent_id": parent_id,
        "visible": bool(layer.visible),
        "effective_visible": bool(layer.is_visible()),
        "opacity": int(layer.opacity),
        "fill_opacity": int(fill) if fill is not None else 255,
        "blend_mode": _blend_name(layer),
        "clipping": bool(layer.clipping),
        "clip_base_id": clip_base_id,
        "bbox": [int(v) for v in layer.bbox],
        "has_vector_mask": bool(layer.has_vector_mask()),
    }
    fx = extract_effects(layer, ctx.global_angle, ctx.global_altitude)
    node["effects_meta"] = {k: fx[k] for k in ("source_tag", "master_switch",
                                               "scale_pct", "placeholders_skipped",
                                               "unknown_keys")}
    node["effects"] = fx["instances"]
    if fx["unknown_keys"]:
        ctx.problems.append({"id": lid, "name": layer.name,
                             "what": "unknown effect keys",
                             "detail": fx["unknown_keys"]})
    m = export_mask(layer, ctx.canvas, os.path.join(ctx.dirs["masks"], "%d.png" % lid))
    if m is not None:
        m["file"] = _rel(ctx, m["file"])
    node["mask"] = m if m is not None else {"has_pixel_mask": False}
    if node["is_group"]:
        node["children"] = []
        base: Optional[int] = None
        for child in layer:  # bottom -> top
            cb = base if child.clipping else None
            node["children"].append(describe(ctx, child, lid, cb))
            if not child.clipping:
                base = int(child.layer_id)
        return node
    if layer.kind in ADJUSTMENT_KINDS:
        node["adjustment"] = extract_adjustment(layer)
        if not node["adjustment"].get("parsed"):
            ctx.problems.append({"id": lid, "name": layer.name,
                                 "what": "adjustment not parsed",
                                 "detail": node["adjustment"].get("reason")})
        node["pixels"] = None
        return node
    px = export_pixels(layer, ctx.canvas, os.path.join(ctx.dirs["layers"], "%d.png" % lid))
    px["file"] = _rel(ctx, px.get("file"))
    node["pixels"] = px
    if px.get("error"):
        ctx.problems.append({"id": lid, "name": layer.name,
                             "what": "pixels", "detail": px["error"]})
    elif px.get("empty"):
        ctx.problems.append({"id": lid, "name": layer.name, "what": "pixels",
                             "detail": "alpha all zero inside canvas "
                                       "(layer_offset=%s, size=%s)"
                                       % (px.get("layer_offset"), px.get("layer_size"))})
    if layer.kind == "smartobject":
        so = export_smart(layer, lid, ctx.dirs["smart"])
        so["file"] = _rel(ctx, so.get("file"))
        node["smartobject"] = so
        if so.get("error") or so.get("nested_error"):
            ctx.problems.append({"id": lid, "name": layer.name, "what": "smartobject",
                                 "detail": so.get("error") or so.get("nested_error")})
    if layer.kind == "type":
        node["text"] = extract_text(layer)
    return node


def iter_nodes(nodes: List[Dict[str, Any]]):
    for n in nodes:
        yield n
        if n.get("children"):
            yield from iter_nodes(n["children"])


def summarize(layers: List[Dict[str, Any]]) -> Dict[str, Any]:
    flat = list(iter_nodes(layers))
    kinds: Dict[str, int] = {}
    fx: Dict[str, Dict[str, int]] = {}
    for n in flat:
        kinds[n["kind"]] = kinds.get(n["kind"], 0) + 1
        for e in n["effects"]:
            slot = fx.setdefault(e["type"], {"enabled": 0, "disabled": 0})
            slot["enabled" if e["enabled"] else "disabled"] += 1
    return {
        "layer_count": len(flat),
        "kinds": kinds,
        "pixel_masks": sum(1 for n in flat if n["mask"].get("has_pixel_mask")),
        "disabled_masks": sum(1 for n in flat if n["mask"].get("disabled")),
        "clipped_layers": sum(1 for n in flat if n["clipping"]),
        "effect_instances": sum(len(n["effects"]) for n in flat),
        "effects_by_type": fx,
        "layers_with_effects": sum(1 for n in flat if n["effects"]),
        "pixel_files": sum(1 for n in flat if (n.get("pixels") or {}).get("file")),
        "empty_pixel_layers": [n["id"] for n in flat
                               if n.get("pixels") and n["pixels"].get("empty")],
        "smart_objects": sum(1 for n in flat if n.get("smartobject")),
    }


def extract(psd_path: str, out_dir: str) -> Dict[str, Any]:
    psd_path = os.path.abspath(psd_path)
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    psd = PSDImage.open(psd_path, parse_limits=LIMITS)  # read-only
    ctx = _Ctx(psd, out_dir)
    doc = extract_document(psd, out_dir)
    if doc.get("icc", {}).get("file"):
        doc["icc"]["file"] = _rel(ctx, doc["icc"]["file"])
    ctx.global_angle = doc["global_light_angle"]
    ctx.global_altitude = doc["global_light_altitude"]
    layers: List[Dict[str, Any]] = []
    base: Optional[int] = None
    for top in psd:  # bottom -> top
        cb = base if top.clipping else None
        layers.append(describe(ctx, top, None, cb))
        if not top.clipping:
            base = int(top.layer_id)
    scene = {
        "schema_version": SCHEMA_VERSION,
        "generator": "psd_ae_parity.rebuild.extract",
        "source_psd": psd_path,
        "order": "children listed bottom_to_top (psd-tools order); "
                 "order_index is depth-first traversal order",
        "coordinate_space": "canvas pixels, origin top-left; bbox=[l,t,r,b]",
        "document": doc,
        "summary": summarize(layers),
        "problems": ctx.problems,
        "layers": layers,
    }
    with open(os.path.join(out_dir, "scene.json"), "w", encoding="utf-8") as fh:
        json.dump(scene, fh, ensure_ascii=False, indent=1)
    return scene


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m psd_ae_parity.rebuild.extract",
                                 description="PSD -> scene.json + assets (offline)")
    ap.add_argument("--psd", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if not os.path.isfile(a.psd):
        print("PSD not found: %s" % a.psd, file=sys.stderr)
        return 2
    scene = extract(a.psd, a.out)
    print(json.dumps({"out": os.path.abspath(a.out), "summary": scene["summary"],
                      "problems": scene["problems"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
