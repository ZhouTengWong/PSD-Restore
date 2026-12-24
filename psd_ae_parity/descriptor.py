# -*- coding: utf-8 -*-
"""PSD -> canonical layer descriptor (read-only, psd-tools 1.27.x).

Canonicalises the two competing descriptor vocabularies used by the older
experiments: ``has_mask`` vs ``has_pixel_mask``, ``effects`` vs
``effect_classes``. Also records EFFECTIVE visibility (``is_visible()``),
which the earlier attribution scripts got wrong by using ``visible`` only.

Source PSDs are always opened read-only; nothing in this module writes.
"""
from __future__ import annotations

import hashlib
import io
import os
from typing import Any, Dict, List, Optional, Tuple

from psd_tools import PSDImage
from psd_tools.psd.parse_limits import ParseLimits

try:
    from psd_tools.constants import Resource
except ImportError:  # pragma: no cover - defensive for older layouts
    Resource = None  # type: ignore

LIMITS = ParseLimits(max_objects=20_000_000, max_nesting_depth=1024)

# Photoshop color_mode numeric values (PSD spec).
COLOR_MODE_NAMES = {0: "BITMAP", 1: "GRAYSCALE", 2: "INDEXED", 3: "RGB",
                    4: "CMYK", 7: "MULTICHANNEL", 8: "DUOTONE", 9: "LAB"}


def sha256_file(path: str, block: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(block)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def open_psd(path: str) -> PSDImage:
    """Open strictly read-only with limits generous enough for real design files."""
    return PSDImage.open(path, parse_limits=LIMITS)


def composite_available(psd: PSDImage) -> bool:
    """Read Resource.VERSION_INFO.has_composite (string keys do NOT work)."""
    if Resource is None:
        return False
    try:
        info = psd.image_resources.get_data(Resource.VERSION_INFO)
        return bool(getattr(info, "has_composite", False))
    except Exception:
        return False


def _rect(obj: Any) -> Optional[List[int]]:
    for attr in ("bbox", "rect"):
        value = getattr(obj, attr, None)
        if value is None:
            continue
        try:
            nums = [int(v) for v in value]
            if len(nums) == 4:
                return nums  # (left, top, right, bottom) per psd-tools bbox
        except (TypeError, ValueError):
            continue
    return None


# W1-1: attributes of psd-tools MaskParameters / MaskFlags we can serialize.
_MASK_PARAMETER_KEYS = (
    "user_mask_density", "user_mask_feather",
    "vector_mask_density", "vector_mask_feather",
)
_MASK_FLAG_KEYS = (
    "pos_relative_to_layer", "mask_disabled", "invert_mask",
    "user_mask_from_render", "parameters_applied",
    "undocumented_1", "undocumented_2", "undocumented_3",
)
# psd-tools objects (or mock stand-ins) must never leak into the JSON.
_SKIP_KEYS = frozenset((
    "value", "descriptor", "name", "class", "enabled",
    "called", "call_count", "call_args", "call_args_list",
    "method_calls", "mock_calls", "return_value", "side_effect",
))


def _safe_scalar(value: Any, _depth: int = 0) -> Any:
    """Return a JSON-safe scalar, or None for psd-tools objects/enums-of-objects."""
    if _depth > 2 or value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, str)):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode("utf-8", "replace")
    # Enum-like (BlendMode, ...): expose the underlying scalar, not the object.
    inner = getattr(value, "value", None)
    if inner is not None and inner is not value and not callable(inner):
        return _safe_scalar(inner, _depth + 1)
    return None


def _scalar_attributes(obj: Any, keys: Tuple[str, ...],
                       skip: frozenset = _SKIP_KEYS) -> Dict[str, Any]:
    """Read named attributes plus readable properties, keeping only scalars."""
    found: Dict[str, Any] = {}
    candidates = list(keys)
    for cls in type(obj).__mro__:
        for attr, member in vars(cls).items():
            if isinstance(member, property) and not attr.startswith("_"):
                if attr not in candidates:
                    candidates.append(attr)
    for attr in candidates:
        if attr in skip or attr.startswith("_"):
            continue
        try:
            scalar = _safe_scalar(getattr(obj, attr))
        except Exception:
            continue
        # A missing value stays missing; never fabricate 0 / False / "".
        if scalar is not None:
            found[attr] = scalar
    return found


def _mask_parameters(parameters: Any) -> Optional[Dict[str, Any]]:
    if parameters is None:
        return None
    return _scalar_attributes(parameters, _MASK_PARAMETER_KEYS)


def _mask_real_flags(real_flags: Any) -> Optional[Dict[str, Any]]:
    if real_flags is None:
        return None
    return _scalar_attributes(real_flags, _MASK_FLAG_KEYS)


def _effects_detail(raw_effects: List[Any]) -> List[Dict[str, Any]]:
    """Full effect list: class / enabled plus every safely serializable scalar."""
    detail: List[Dict[str, Any]] = []
    for effect in raw_effects:
        entry: Dict[str, Any] = {
            "class": type(effect).__name__,
            "enabled": bool(getattr(effect, "enabled", False)),
        }
        entry.update(_scalar_attributes(effect, ()))
        detail.append(entry)
    return detail


def _smart_object_source(layer: Any) -> Optional[str]:
    """Embedded smart-object source name, or None when unreadable/absent."""
    smart = getattr(layer, "smart_object", None)
    if smart is None:
        return None
    try:
        filename = getattr(smart, "filename", None)
    except Exception:
        return None
    if not isinstance(filename, str) or not filename.strip("\x00 "):
        return None
    return filename.strip("\x00")


def _mask_fields(mask: Any) -> Dict[str, Any]:
    """W1-1 mask density / feather / flags / parameters / rect; None when absent."""
    out: Dict[str, Any] = {
        "mask_density": None,
        "mask_feather": None,
        "mask_real_flags": None,
        "mask_parameters": None,
        "mask_size": None,
        "mask_left": None,
        "mask_top": None,
        "mask_right": None,
        "mask_bottom": None,
    }
    if mask is None:
        return out
    params = _mask_parameters(getattr(mask, "parameters", None))
    out["mask_parameters"] = params
    if params:
        out["mask_density"] = params.get("user_mask_density",
                                         params.get("vector_mask_density"))
        out["mask_feather"] = params.get("user_mask_feather",
                                         params.get("vector_mask_feather"))
    flags = _mask_real_flags(getattr(mask, "real_flags", None))
    out["mask_real_flags"] = flags if flags else None
    size = getattr(mask, "size", None)
    if size is not None:
        try:
            out["mask_size"] = [int(size[0]), int(size[1])]
        except Exception:
            pass
    rect = _rect(mask)
    if rect is not None:
        out["mask_left"], out["mask_top"], out["mask_right"], out["mask_bottom"] = rect
    else:
        for key in ("left", "top", "right", "bottom"):
            try:
                out["mask_" + key] = int(getattr(mask, key))
            except Exception:
                pass
    return out


def describe_layer(layer: Any, index: int, depth: int,
                   parent_path: str) -> Dict[str, Any]:
    """One canonical descriptor. All reads are defensive (psd-tools varies)."""
    name = str(getattr(layer, "name", ""))
    path = parent_path + "/" + name
    try:
        raw_effects: Optional[List[Any]] = list(layer.effects)
    except Exception:
        raw_effects = None
    effects = [{"class": type(e).__name__,
                "enabled": bool(getattr(e, "enabled", False))}
               for e in (raw_effects or [])]
    mask = getattr(layer, "mask", None)
    vmask = getattr(layer, "vector_mask", None)
    try:
        bbox = [int(v) for v in layer.bbox]
    except Exception:
        bbox = [0, 0, 0, 0]
    try:
        effective_visible = bool(layer.is_visible())
    except Exception:
        effective_visible = bool(getattr(layer, "visible", False))
    try:
        is_group = bool(layer.is_group())
    except Exception:
        is_group = False
    return {
        "id": index,
        "name": name,
        "path": path,
        "depth": depth,
        "kind": str(getattr(layer, "kind", "unknown")),
        "bbox": bbox,
        "visible": bool(getattr(layer, "visible", False)),
        "effective_visible": effective_visible,
        "opacity": int(getattr(layer, "opacity", 255) or 0),
        "fill_opacity": int(getattr(layer, "fill_opacity", 255) or 0),
        "blend_mode": str(getattr(layer, "blend_mode", "unknown")),
        "is_group": is_group,
        "clipping": bool(getattr(layer, "clipping", False)),
        # canonical mask vocabulary; aliases kept so old predicates still work
        "has_pixel_mask": mask is not None,
        "has_mask": mask is not None,
        "mask_disabled": (bool(getattr(mask, "disabled", False))
                          if mask is not None else None),
        "mask_inverted": (bool(getattr(mask, "inverted", False))
                          if mask is not None else None),
        "mask_rect_xyxy": _rect(mask) if mask is not None else None,
        "mask_background_color": int(getattr(mask, "background_color", 255) or 0)
                                 if mask is not None else None,
        "has_vector_mask": vmask is not None,
        "effect_classes": sorted({e["class"] for e in effects}),
        "effects": sorted({e["class"] for e in effects}),
        "effects_enabled_classes": sorted({e["class"] for e in effects
                                           if e["enabled"]}),
        "effects_disabled_classes": sorted({e["class"] for e in effects
                                            if not e["enabled"]}),
        # W1-1 additions. All values are None when the underlying data is
        # absent; never 0 / False / "" standing in for "read successfully".
        **_mask_fields(mask),
        "effects_detail": (_effects_detail(raw_effects)
                           if raw_effects is not None else None),
        "smart_object_source": _smart_object_source(layer),
    }


def walk(container: Any, depth: int, parent_path: str,
         out: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    for layer in container:
        rec = describe_layer(layer, len(out), depth, parent_path)
        out.append(rec)
        if rec["is_group"]:
            walk(layer, depth + 1, rec["path"], out)
    return out


def _empty_icc() -> Dict[str, Any]:
    return {"present": False, "bytes": None, "sha256": None,
            "description": None}


def icc_info(psd: PSDImage) -> Tuple[Dict[str, Any], Optional[str]]:
    """W1-2: read embedded ICC from ``Resource.ICC_PROFILE`` (1039).

    Uses only psd-tools + Pillow's built-in ``ImageCms``. ``icc_source`` says
    which Resource was read; it is None when no profile was found.
    """
    if Resource is None:
        return _empty_icc(), None
    try:
        data = psd.image_resources.get_data(Resource.ICC_PROFILE)
    except Exception:
        return _empty_icc(), None
    blob: Optional[bytes] = None
    if isinstance(data, (bytes, bytearray, memoryview)):
        blob = bytes(data)
    else:
        inner = getattr(data, "value", None)
        if isinstance(inner, (bytes, bytearray, memoryview)):
            blob = bytes(inner)
    if not blob:
        return _empty_icc(), None
    profile = {
        "present": True,
        "bytes": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "description": None,
    }
    try:
        from PIL import ImageCms
        cms = ImageCms.ImageCmsProfile(io.BytesIO(blob))
        description = str(ImageCms.getProfileDescription(cms)).strip()
        profile["description"] = description or None
    except Exception:
        pass  # unreadable profile: bytes/hash still reported
    return profile, "psd.image_resources.get_data(Resource.ICC_PROFILE)"


def structure_summary(layers: List[Dict[str, Any]]) -> Dict[str, Any]:
    kinds: Dict[str, int] = {}
    eff: Dict[str, int] = {}
    for layer in layers:
        kinds[layer["kind"]] = kinds.get(layer["kind"], 0) + 1
        for cls in layer["effect_classes"]:
            eff[cls] = eff.get(cls, 0) + 1
    return {
        "total_layers": len(layers),
        "self_visible_layers": sum(1 for L in layers if L["visible"]),
        "effective_visible_layers": sum(1 for L in layers if L["effective_visible"]),
        "self_visible_but_effective_hidden": sum(
            1 for L in layers if L["visible"] and not L["effective_visible"]),
        "groups": sum(1 for L in layers if L["is_group"]),
        "clipping_layers": sum(1 for L in layers if L["clipping"]),
        "effect_classes": dict(sorted(eff.items())),
        "layer_pixel_masks": sum(1 for L in layers if L["has_pixel_mask"]),
        "group_pixel_masks": sum(1 for L in layers
                                 if L["is_group"] and L["has_pixel_mask"]),
        "visible_fill_opacity_zero_layers": sum(
            1 for L in layers if L["visible"] and L["fill_opacity"] == 0),
        "kinds": dict(sorted(kinds.items())),
    }


def probe(psd_path: str, hash_source: bool = False,
          read_truth_pixels: bool = False) -> Dict[str, Any]:
    """Full read-only probe. Never raises for unsupported/malformed files."""
    result: Dict[str, Any] = {
        "psd_path": os.path.abspath(psd_path).replace("\\", "/"),
        "exists": os.path.isfile(psd_path),
        "bytes": os.path.getsize(psd_path) if os.path.isfile(psd_path) else 0,
        "status": "OK",
        "fail_closed_reasons": [],
        "icc_profile": _empty_icc(),
        "icc_source": None,
    }
    if not result["exists"]:
        result["status"] = "FAIL_CLOSED"
        result["fail_closed_reasons"].append("PSD_NOT_FOUND")
        return result
    if hash_source:
        result["sha256"] = sha256_file(psd_path)
    try:
        psd = open_psd(psd_path)
    except Exception as exc:
        result["status"] = "FAIL_CLOSED"
        result["fail_closed_reasons"].append("PSD_OPEN_FAILED: " + str(exc))
        return result

    try:
        mode_raw = int(psd.color_mode)
    except Exception:
        mode_raw = -1
    result["canvas"] = [int(psd.width), int(psd.height)]
    result["color_mode_raw"] = mode_raw
    result["color_mode"] = COLOR_MODE_NAMES.get(mode_raw, "UNKNOWN")
    result["depth"] = int(getattr(psd, "depth", -1) or -1)
    result["channels"] = int(getattr(psd, "channels", -1) or -1)
    result["has_composite"] = composite_available(psd)
    try:
        icc, icc_source = icc_info(psd)
        result["icc_profile"] = icc
        result["icc_source"] = icc_source
    except Exception:
        pass  # ICC is informational; never breaks the probe / fail-closed gates

    oracle_ok = False
    try:
        topil = psd.topil()
        oracle_ok = topil is not None
        result["truth_mode"] = str(topil.mode)
        result["truth_size"] = list(topil.size)
        if read_truth_pixels:
            import numpy as np
            arr = np.asarray(topil.convert("RGB"))
            result["truth_mean"] = round(float(arr.mean()), 4)
    except Exception as exc:
        result["truth_error"] = str(exc)
    result["oracle_available"] = bool(result["has_composite"] and oracle_ok)

    layers = walk(psd, 0, "", [])
    result["layers"] = layers
    result["structure"] = structure_summary(layers)

    # fail-closed gates for AE composition import
    if not result["oracle_available"]:
        result["fail_closed_reasons"].append("NO_EMBEDDED_COMPOSITE_ORACLE")
    if result["color_mode"] not in ("RGB", "GRAYSCALE"):
        result["fail_closed_reasons"].append(
            "AE_FLATTENS_NON_RGB_COLOR_MODE:" + result["color_mode"])
    if result["depth"] != 8:
        result["fail_closed_reasons"].append(
            "NON_8BIT_DEPTH:" + str(result["depth"]))
    if result["fail_closed_reasons"]:
        result["status"] = "FAIL_CLOSED"
    result["ae_import_supported"] = not result["fail_closed_reasons"]
    return result
