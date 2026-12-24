# -*- coding: utf-8 -*-
"""W3-1 / L2 结构比对器：把结构清单与真实工程导出的层级清单逐项核对。

Pure standard library + ``parity.census_from_tsv``. Nothing here opens AE/PS,
writes files, reads the registry or reaches the network: the descriptor is a
loaded dict, and both paths are supplied by the caller.

Conventions worth spelling out:
* ``census_from_tsv`` reports ``max_nesting_depth`` in NODE-COUNT terms (a
  root-only tree is 1), while ``descriptor.py::walk`` emits 0-based ``depth``.
  ``compare`` normalises the descriptor side with ``+1`` before comparing.
* W2 declares downgrades (track-matte footage layers, a strict-mode reference
  layer, placeholder solids, skipped masks, unmappable blend modes). Those
  extra layers make the AE side bigger, so a naive FAIL is wrong: a difference
  covered by the manifest is recorded as ``declared`` and does not fail the
  overall verdict, but it is always spelled out in the plain-Chinese report.

``report`` is meant for the panel: plain Chinese, no English technical
vocabulary (no descriptor / MAE / SSIM / TSV / census / precomp ...).
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Sequence

try:
    from .parity import census_from_tsv
except ImportError:  # pragma: no cover - direct-file execution
    from parity import census_from_tsv

__all__ = ["compare"]

# --------------------------------------------------------------------------
# AE BlendingMode numeric enums, aligned with jsx/psd2ae_build.jsx::blendFrom
# and mapping.BLEND_MAP. Only used to canonicalise the two vocabularies into
# one comparable set; no AE process is involved.
# --------------------------------------------------------------------------
_AE_BLEND_CODES: Dict[str, str] = {
    "NORMAL": "5212", "DISSOLVE": "5213", "DANCING_DISSOLVE": "5214",
    "DARKEN": "5215", "MULTIPLY": "5216", "LINEAR_BURN": "5217",
    "COLOR_BURN": "5218", "CLASSIC_COLOR_BURN": "5219", "ADD": "5220",
    "LIGHTEN": "5221", "SCREEN": "5222", "LINEAR_DODGE": "5223",
    "COLOR_DODGE": "5224", "CLASSIC_COLOR_DODGE": "5225",
    "OVERLAY": "5226", "SOFT_LIGHT": "5227", "HARD_LIGHT": "5228",
    "LINEAR_LIGHT": "5229", "VIVID_LIGHT": "5230", "PIN_LIGHT": "5231",
    "HARD_MIX": "5232", "DIFFERENCE": "5233", "EXCLUSION": "5235",
    "HUE": "5236", "SATURATION": "5237", "COLOR": "5238",
    "LUMINOSITY": "5239", "LIGHTER_COLOR": "5246", "DARKER_COLOR": "5245",
}
# psd-tools vocabulary -> AE vocabulary actually applied by the builder.
_BLEND_ALIASES: Dict[str, str] = {
    "PASS_THROUGH": "NORMAL",   # groups: collapseTransformation approximation
    "LINEAR_DODGE": "ADD",      # builder maps this one to BlendingMode.ADD
}
_KNOWN_BLEND_TOKENS = frozenset(
    set(_AE_BLEND_CODES) | set(_BLEND_ALIASES) |
    set(_AE_BLEND_CODES.values()))

_MASK_KEYS = ("skipped_masks", "declared_skipped_masks", "mask_skips",
              "masks_skipped", "declared_mask_skips")
_BLEND_LIST_KEYS = ("unmapped_blends", "declared_unmapped_blends",
                    "blend_downgrades")
_MASK_WORDS = ("蒙版", "mask", "matte", "跳过", "skip")
_BLEND_WORDS = ("混合", "blend", "叠加方式", "unmapped")


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _col(row: Sequence[str], index: int, default: str = "") -> str:
    return str(row[index]).strip() if index < len(row) else default


def _read_rows(tsv_path: str) -> Dict[str, List[List[str]]]:
    """C/L rows only; ``census_from_tsv`` remains the numeric authority."""
    comps: List[List[str]] = []
    layers: List[List[str]] = []
    with open(tsv_path, "r", encoding="utf-8") as handle:
        for raw in handle:
            row = raw.rstrip("\r\n").split("\t")
            if not row or not row[0]:
                continue
            if row[0] == "C" and len(row) >= 6:
                comps.append(row)
            elif row[0] == "L" and len(row) >= 12:
                layers.append(row)
    return {"comps": comps, "layers": layers}


def _entries(manifest: Dict[str, Any]) -> List[Any]:
    out: List[Any] = []
    for key in ("unmapped_effects", "downgrades"):
        value = manifest.get(key)
        if isinstance(value, (list, tuple, set)):
            out.extend(value)
        elif value is not None:
            out.append(value)
    return out


def _text(entry: Any) -> str:
    if isinstance(entry, dict):
        return " ".join(str(part) for part in list(entry.keys()) +
                        list(entry.values()))
    return str(entry)


def _has_word(text: str, words: Sequence[str]) -> bool:
    low = text.lower()
    return any(word.lower() in low for word in words)


def _declared_mask_skips(manifest: Dict[str, Any]) -> int:
    """How many skipped masks the manifest explicitly takes responsibility for."""
    for key in _MASK_KEYS:
        if key in manifest:
            return _int(manifest[key])
    total = 0
    for entry in _entries(manifest):
        text = _text(entry)
        if not _has_word(text, ("蒙版", "mask", "matte")):
            continue
        nums = re.findall(r"(\d+)\s*(?:个|处|块|张)?\s*"
                          r"(?:蒙版|masks?|mattes?|跳过|skip)", text, re.I)
        if not nums:
            nums = re.findall(r"\d+", text)
        total += max((int(n) for n in nums), default=10 ** 6)
    return total


def _canon_blend(value: Any) -> str:
    """BlendMode.X / BlendingMode.X / AE enum name / AE code -> one token."""
    token = str(value).strip()
    for prefix in ("BlendingMode.", "BlendMode."):
        if token.startswith(prefix):
            token = token.split(".", 1)[1]
            break
    token = token.upper()
    if token.isdigit():
        return token
    token = _BLEND_ALIASES.get(token, token)
    return _AE_BLEND_CODES.get(token, token)


def _declared_blend_items(manifest: Dict[str, Any]):
    """(declared tokens, quota) for blend modes known to be unmappable."""
    declared: set = set()
    quota = 0
    for key in _BLEND_LIST_KEYS:
        value = manifest.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            quota = max(quota, int(value))
        elif isinstance(value, (list, tuple, set)):
            for part in value:
                declared.add(_canon_blend(part))
        elif isinstance(value, str):
            parts = re.findall(r"BlendMode\.\w+|BlendingMode\.\w+|\b\d{4}\b",
                               value)
            for part in parts:
                declared.add(_canon_blend(part))
            if not parts and value.strip():
                quota = max(quota, 10 ** 6)
    for entry in _entries(manifest):
        text = _text(entry)
        if not _has_word(text, _BLEND_WORDS):
            continue
        parts = re.findall(r"BlendMode\.\w+|BlendingMode\.\w+|\b\d{4}\b|"
                           r"\b[A-Z][A-Z_]{2,}\b", text)
        found = False
        for part in parts:
            token = _canon_blend(part)
            if token in _KNOWN_BLEND_TOKENS:
                declared.add(token)
                found = True
        nums = re.findall(r"(\d+)\s*(?:个|种|处)", text)
        if nums:
            quota = max(quota, max(int(n) for n in nums))
        if not found and not nums:
            quota = max(quota, 10 ** 6)  # generic declaration covers the rest
    return declared, quota


def _is_extra_layer(row: Sequence[str]) -> bool:
    """W2-added layers: matte footage, strict-mode reference, placeholders."""
    name = _col(row, 3).upper()
    src = _col(row, 8).lower()
    if name.endswith(" MATTE") or os.path.basename(src).startswith("matte_"):
        return True
    if "REFERENCE_DO_NOT_EDIT" in name or src.endswith("reference.png"):
        return True
    return "PLACEHOLDER" in name or "placeholder" in src


def _item(key: str, label: str, expected: Any, actual: Any,
          ok: Optional[bool] = None, declared: bool = False,
          note: str = "") -> Dict[str, Any]:
    return {"key": key, "label": label, "expected": expected,
            "actual": actual, "ok": bool(expected == actual if ok is None else ok),
            "declared": bool(declared), "note": note}


def _align_phrase(item: Dict[str, Any], unit: str) -> str:
    if item["ok"]:
        return "%s %s %s对齐" % (item["label"], item["actual"], unit)
    tail = "已声明" if item["declared"] else "未声明差异"
    return "%s 原 %s / 实 %s %s，%s" % (
        item["label"], item["expected"], item["actual"], unit, tail)


def compare(descriptor: dict, tsv_path: str,
            manifest: Optional[dict] = None) -> dict:
    """Compare a loaded descriptor dict against a structure TSV dump.

    Returns ``{"items": [...], "pass": bool, "declared": {...},
    "report": "..."}``. Each item carries ``expected`` / ``actual`` / ``ok`` /
    ``declared`` (the difference is covered by the manifest and never fails).
    """
    if not isinstance(descriptor, dict):
        raise TypeError("descriptor must be a dict")
    m: Dict[str, Any] = dict(manifest or {})
    structure = descriptor.get("structure") or {}
    desc_layers: List[Dict[str, Any]] = [
        L for L in (descriptor.get("layers") or []) if isinstance(L, dict)]

    declared_mattes = _int(m.get("declared_mattes"))
    declared_reference = _int(m.get("reference_layer"))
    declared_placeholders = _int(m.get("placeholders"))
    declared_extra = m.get("declared_extra_layers")
    if declared_extra is None:
        declared_extra = (declared_mattes + declared_reference +
                          declared_placeholders)
    declared_extra = _int(declared_extra)

    census = census_from_tsv(tsv_path)
    rows = _read_rows(tsv_path)
    comps, layers = rows["comps"], rows["layers"]
    total_layers = _int(structure.get("total_layers"), len(desc_layers))
    groups = _int(structure.get("groups"))
    layer_masks = _int(structure.get("layer_pixel_masks"))
    group_masks = _int(structure.get("group_pixel_masks"))
    effective_visible = _int(structure.get("effective_visible_layers"),
                             sum(1 for L in desc_layers
                                 if L.get("effective_visible")))
    desc_depth = max((_int(L.get("depth")) for L in desc_layers), default=0)

    # ---- 1. compositions: one root comp + one comp per group ---------------
    items: List[Dict[str, Any]] = [
        _item("comps", "合成", groups + 1, len(comps), note="C 行数"),
    ]

    # ---- 2. layer count: main layers + declared extra layers ---------------
    expected_layers = total_layers + declared_extra
    actual_layers = len(layers)
    actual_extra = max(0, actual_layers - total_layers)
    layers_ok = expected_layers == actual_layers
    # An over-declaration (some declared extras never materialised) is a
    # declared difference; extra layers BEYOND the declaration are not.
    layers_declared = (not layers_ok and declared_extra > 0 and
                       0 <= actual_extra <= declared_extra)
    items.append(_item("layers", "层数", expected_layers, actual_layers,
                       declared=layers_declared, note="主层 + 声明的额外层"))

    # ---- 3. nesting: descriptor depth is 0-based, census is node-count -----
    expected_depth = desc_depth + 1
    actual_depth = _int(census.get("max_nesting_depth"))
    items.append(_item("nesting_depth", "组嵌套", expected_depth, actual_depth,
                       note="0 起算 +1 换成节点数口径"))

    # ---- 4. precomp links --------------------------------------------------
    items.append(_item("precomp_links", "预合成链接", groups,
                       _int(census.get("precomp_links")),
                       note="srcCompId 非空 L 行数"))

    # ---- 5. masks: pixel masks (+group masks) vs declared mattes + maskCount
    mask_count_sum = sum(_int(_col(r, 17), 0) for r in layers)
    expected_masks = layer_masks + group_masks
    actual_masks = declared_mattes + mask_count_sum
    unrealized_masks = max(0, layer_masks - actual_masks)
    declared_skips = _declared_mask_skips(m)
    masks_declared = (expected_masks > actual_masks and
                      declared_skips >= unrealized_masks and
                      declared_skips > 0)
    items.append(_item("masks", "蒙版", expected_masks, actual_masks,
                       declared=masks_declared,
                       note="遮罩层数 + maskCount 总和；跳过数=%d" %
                            unrealized_masks))

    # ---- 6. enabled distribution among MAIN layers ------------------------
    extras_idx = {i for i, r in enumerate(layers) if _is_extra_layer(r)}
    need = max(0, min(declared_extra, len(layers) - total_layers))
    if len(extras_idx) < need:
        for i in range(len(layers)):
            if len(extras_idx) >= need:
                break
            if i not in extras_idx:
                extras_idx.add(i)
    main_rows = [r for i, r in enumerate(layers) if i not in extras_idx]
    enabled_main = sum(1 for r in main_rows if _col(r, 5) == "1")
    items.append(_item("enabled", "可见主层", effective_visible, enabled_main,
                       note="排除声明的额外层后的 enabled=1 主层数"))

    # ---- 7. blend mode sets (allow declared unmappable items) --------------
    expected_blends = sorted({_canon_blend(L.get("blend_mode", "unknown"))
                              for L in desc_layers})
    actual_blends = sorted({_canon_blend(_col(r, 6)) for r in layers
                            if _col(r, 6) and _col(r, 6).upper() != "NA"})
    blend_declared_items, blend_quota = _declared_blend_items(m)
    missing = [b for b in expected_blends if b not in actual_blends]
    extra = [b for b in actual_blends if b not in expected_blends]
    undeclared: List[str] = []
    for token in missing + extra:
        if token in blend_declared_items:
            continue
        if blend_quota > 0:
            blend_quota -= 1
            continue
        undeclared.append(token)
    blend_ok = not undeclared
    items.append(_item("blend_modes", "混合模式", expected_blends, actual_blends,
                       ok=blend_ok,
                       declared=bool(missing or extra) and blend_ok,
                       note="未声明差异：%s" % (",".join(undeclared) or "无")))

    # ---- verdict: only UNDECLARED differences may fail ---------------------
    passed = all(it["ok"] or it["declared"] for it in items)
    declared_out = {
        "extra_layers": declared_extra,
        "mattes": declared_mattes,
        "reference_layer": declared_reference,
        "placeholders": declared_placeholders,
        "skipped_masks": declared_skips,
        "unmapped_effects": list(m.get("unmapped_effects") or []),
        "downgrades": list(m.get("downgrades") or []),
    }

    # ---- plain-Chinese report (panel-facing, no jargon) -------------------
    parts: List[str] = [_align_phrase(items[0], "个")]
    if layers_ok:
        parts.append("主层 %d 个对齐" % total_layers)
    elif layers_declared:
        parts.append("主层 %d 个对齐，实际 %d 层，声明的 %d 个额外层中"
                     "有 %d 个没有单独出现" %
                     (total_layers, actual_layers, declared_extra,
                      declared_extra - actual_extra))
    else:
        parts.append("层数 原 %d / 实 %d，未声明差异" %
                     (expected_layers, actual_layers))
    extra_names = []
    for n, label in ((declared_mattes, "遮罩层"),
                     (declared_reference, "参考层"),
                     (declared_placeholders, "占位层")):
        if n > 0:
            extra_names.append("%d 个%s" % (n, label))
    if extra_names:
        parts.append("另有 " + "、".join(extra_names) + "已声明")
    parts.append(_align_phrase(items[2], "级"))
    parts.append(_align_phrase(items[3], "个"))
    mask_item = items[4]
    if mask_item["ok"]:
        parts.append("蒙版 %d 个对齐" % actual_masks)
    else:
        tail = "已声明" if mask_item["declared"] else "未声明差异"
        parts.append("蒙版 %d 个对齐 / %d 个跳过%s" %
                     (actual_masks, unrealized_masks, tail))
    parts.append(_align_phrase(items[5], "个"))
    blend_item = items[6]
    if blend_item["ok"]:
        parts.append("混合模式 %d 种对齐" % len(actual_blends) +
                     ("（差异已声明）" if blend_item["declared"] else ""))
    else:
        parts.append("混合模式 原 %d 种 / 实 %d 种，未声明差异" %
                     (len(expected_blends), len(actual_blends)))
    if declared_out["downgrades"]:
        parts.append("已声明降级 %d 项" % len(declared_out["downgrades"]))
    failed = sum(1 for it in items if not (it["ok"] or it["declared"]))
    parts.append("结构 PASS" if passed else "结构 FAIL（%d 项未声明差异）" % failed)
    report = "；".join(parts) + "。"

    return {"items": items, "pass": passed, "declared": declared_out,
            "report": report}
