"""Locate PSD layers whose recorded geometry overlaps measured A/B differences."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


VERSION = 2
SEED = "trace_seed.json"
MAX_REGIONS = 16
MAX_CANDIDATES = 6
ACTION_ID = re.compile(r"^V3 ([A-Z][A-Z0-9_]*) ([1-9][0-9]*)(?:\s|$)")
PSD_ID_ACTIONS = frozenset("BANDS CLIP DIRECT EDIT FILL GROUPFILL HOSTSTYLE KEEP MASK MATTEFX OUTLINE PAIR REPAIR SEPARATE SUBPIXEL TEXTBOX TYPEFACE WRAP".split())
KINDS = {
    "panel": "面板差异区域", "peak": "全图最大差异附近", "strong": "强差异连通区域",
    "broad": "累计差异集中区域", "legacy": "旧对照的局部预览",
}
PASSING_AUDIT = {"matched", "ok", "pass", "passed", "verified", "exact", "expected"}


def _id(value):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        value = int(value)
    except ValueError:
        return None
    return value if value > 0 else None


def _items(report, key):
    items = report.get(key)
    return items if isinstance(items, list) else []


def _bounds(a, b):
    box = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return box if box[0] < box[2] and box[1] < box[3] else None


def _area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def _shape_mask(layer, width, height):
    mask = layer.vector_mask
    if mask is None:
        return None
    left, top, right, bottom = mask.bbox
    return dict(bbox=[math.floor(left * width), math.floor(top * height),
                      math.ceil(right * width), math.ceil(bottom * height)],
                disabled=bool(mask.disabled), inverted=bool(mask.inverted),
                initial_fill=bool(mask.initial_fill_rule))


def _masks(layer, width, height):
    mask = layer.mask
    pixel = None
    if mask is not None:
        pixel = dict(bbox=list(mask.bbox), disabled=bool(mask.disabled),
                     background=int(mask.background_color),
                     inverted=bool(getattr(mask.flags, "invert_mask", False)))
        params = mask.parameters
        if params is not None:
            if params.user_mask_feather is not None and math.isfinite(params.user_mask_feather):
                pixel["feather"] = float(params.user_mask_feather)
            if params.user_mask_density is not None:
                pixel["density"] = int(params.user_mask_density)
    vector = _shape_mask(layer, width, height)
    if (vector and mask is not None and getattr(mask.flags, "user_mask_from_render", False)
            and not mask.has_real()):
        pixel = None  # Rendered vector coverage is not a second user mask.
    if vector and mask is not None and mask.parameters is not None:
        params = mask.parameters
        if params.vector_mask_feather is not None and math.isfinite(params.vector_mask_feather):
            vector["feather"] = float(params.vector_mask_feather)
        if params.vector_mask_density is not None:
            vector["density"] = int(params.vector_mask_density)
    return dict(pixel=pixel, vector=vector)


def _effects(layer):
    effects = layer.effects
    if not len(effects):
        return [], 0
    scale = float(effects.scale or 100) / 100
    if not math.isfinite(scale) or scale < 0:
        scale = 1
    details, reach = [], 0
    for item in effects:
        effect = dict(kind=item.name, enabled=bool(effects.enabled and item.enabled))
        for attr in ("size", "distance", "opacity"):
            value = getattr(item, attr, None)
            if isinstance(value, (int, float)) and math.isfinite(value):
                effect[attr] = value
        details.append(effect)
        if effect["enabled"] and item.name in ("DropShadow", "OuterGlow", "Stroke", "BevelEmboss"):
            reach = max(reach, abs(effect.get("distance", 0)) + abs(effect.get("size", 0)))
    return details, min(4096, math.ceil(reach * scale))


def _layers(source):
    from psd_tools.api.layers import AdjustmentLayer, FillLayer

    width, height = source.size
    canvas = (0, 0, width, height)
    tree = list(source.descendants())
    counts = Counter(_id(layer.layer_id) for layer in tree)
    visible, hidden = [], 0
    visible_parents = {id(source): True}
    for layer in tree:
        effective = bool(layer.visible and layer.opacity and visible_parents.get(id(layer.parent), True))
        visible_parents[id(layer)] = effective
        if not effective:
            hidden += 1
            continue
        bbox = tuple(layer.bbox)
        adjustment = isinstance(layer, AdjustmentLayer)
        no_bbox = bbox[0] >= bbox[2] or bbox[1] >= bbox[3]
        fill = no_bbox and isinstance(layer, FillLayer)
        if no_bbox and not (adjustment or fill):
            continue
        entries = []
        current = layer
        while current is not source and current is not None:
            entries.append(dict(name=current.name, psd_id=_id(current.layer_id)))
            current = current.parent
        entries.reverse()
        psd_id = _id(layer.layer_id)
        unavailable = []
        try:
            effects, reach = _effects(layer)
        except (AttributeError, TypeError, ValueError, OverflowError):
            effects, reach = [], 0
            unavailable.append("effects")
        try:
            masks = _masks(layer, width, height)
        except (AttributeError, TypeError, ValueError, OverflowError):
            masks = {}
            unavailable.append("masks")
        extent = bbox
        basis = "layer_bbox"
        if adjustment or fill:
            extent = canvas
            if layer.parent is not source:
                extent = _bounds(canvas, layer.parent.bbox) or canvas
            basis = "possible_adjustment_scope" if adjustment else "possible_fill_scope"
        elif reach:
            extent = (bbox[0] - reach, bbox[1] - reach, bbox[2] + reach, bbox[3] + reach)
        if not _bounds(canvas, extent):
            continue
        visible.append(dict(psd_id=psd_id, unique_psd_id=bool(psd_id and counts[psd_id] == 1),
                            path=[entry["name"] for entry in entries], hierarchy=entries,
                            kind=layer.kind, is_group=layer.is_group(), visible=True,
                            opacity=int(layer.opacity), fill_opacity=int(layer.fill_opacity),
                            blend_mode=layer.blend_mode.name, clipping=bool(layer.clipping),
                            bbox=bbox, extent=extent, basis=basis, masks=masks, effects=effects,
                            estimated_effect_reach=reach, metadata_unavailable=unavailable))
    return visible, dict(visible_candidates=len(visible), hidden_or_zero_opacity=hidden, total=len(tree))


def _counter(box, signal):
    if signal is None:
        return lambda rect: _area(rect)
    import numpy as np

    table = np.pad(signal, ((1, 0), (1, 0))).cumsum(0, dtype=np.int64).cumsum(1)

    def count(rect):
        x0, y0, x1, y1 = [v - box[i % 2] for i, v in enumerate(rect)]
        return int(table[y1, x1] - table[y0, x1] - table[y1, x0] + table[y0, x0])

    return count


def _candidates(box, signal, layers):
    count = _counter(box, signal)
    total = count(box)
    if not total:
        return []
    ranked = []
    for layer in layers:
        extent = _bounds(box, layer["extent"])
        if extent is None:
            continue
        overlap = count(extent)
        if not overlap or overlap / total < .025:
            continue
        overlap_box = _bounds(box, layer["bbox"])
        inside = count(overlap_box) if overlap_box else 0
        score = (inside + .4 * (overlap - inside)) / total
        score /= (1 + _area(layer["extent"]) / _area(box)) ** .55
        if layer["basis"] != "layer_bbox":
            score *= .5
        if layer["is_group"]:
            score *= .72
        coverage = {}
        for name, mask in layer["masks"].items():
            if mask and not mask["disabled"]:
                rect = _bounds(box, mask["bbox"])
                coverage[name] = count(rect) if rect else 0
        ranked.append((score, dict(layer, overlap=dict(
            unit="difference_pixels" if signal is not None else "bbox_area",
            in_layer_bbox=inside, in_candidate_extent=overlap, region_total=total,
            in_mask_bounds=coverage))))
    return [item for _, item in sorted(ranked, key=lambda pair: pair[0], reverse=True)[:MAX_CANDIDATES]]


def _preview_box(region):
    x, y, w, h = (int(region[key]) for key in ("x", "y", "w", "h"))
    return x, y, x + w, y + h


def _window(x, y, width, height):
    w, h = min(288, width), min(168, height)
    left = max(0, min(width - w, x - w // 2))
    top = max(0, min(height - h, y - h // 2))
    return left, top, left + w, top + h


def _locations(peak, panel_regions):
    import numpy as np

    from .pixel_audit import _regions

    height, width = peak.shape
    y, x = map(int, np.unravel_index(peak.argmax(), peak.shape))
    if not peak[y, x]:
        return []
    proposals = [("peak", _window(x, y, width, height))]
    proposals += [("panel", _preview_box(region)) for region in panel_regions]
    proposals += _regions(peak)
    result = []
    for kind, box in proposals:
        left, top, right, bottom = box
        if kind == "strong" and _area(box) > 720 * 480:
            patch = peak[top:bottom, left:right]
            py, px = map(int, np.unravel_index(patch.argmax(), patch.shape))
            box = _window(left + px, top + py, width, height)
            kind = "peak"
        for _, prior in result:
            intersect = _bounds(box, prior)
            if intersect and _area(intersect) / min(_area(box), _area(prior)) >= .6:
                break
        else:
            result.append((kind, box))
            if len(result) == MAX_REGIONS:
                break
    return result


def _seed(source, locations, mode, threshold, peak=None, legacy_changed=()):
    import numpy as np

    layers, census = _layers(source)
    width, height = source.size
    regions = []
    for index, (kind, box) in enumerate(locations):
        if _bounds(box, (0, 0, width, height)) != tuple(box):
            continue
        x, y, r, b = box
        stats = dict(peak=None, changed_gt_threshold=None, changed_gt64=None)
        signal = None
        signal_threshold = None
        if peak is not None:
            patch = peak[y:b, x:r]
            color_peak = int(patch.max())
            if not color_peak:
                continue
            py, px = map(int, np.unravel_index(patch.argmax(), patch.shape))
            stats = dict(peak=color_peak, peak_xy=[x + px, y + py],
                         changed_gt_threshold=int(np.count_nonzero(patch > threshold)),
                         changed_gt64=int(np.count_nonzero(patch > 64)),
                         mean_peak=round(float(patch.mean()), 3))
            signal_threshold = 64 if kind == "strong" else threshold
            if not stats["changed_gt_threshold"]:
                signal_threshold = 0
            signal = patch > signal_threshold
        elif index < len(legacy_changed):
            stats["changed_gt_threshold"] = legacy_changed[index]
        regions.append(dict(kind=kind, box=box, statistics=stats, signal_threshold=signal_threshold,
                            candidates=_candidates(box, signal, layers)))
    return dict(version=VERSION, source_size=[width, height], mode=mode, threshold=threshold,
                layer_census=census, regions=regions)


def _write(path, text):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(text)
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _write_json(path, data):
    _write(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def save_peak_seed(source, peak, panel_regions, threshold, folder):
    """Capture full-resolution trace evidence before discarding the peak map."""
    data = _seed(source, _locations(peak, panel_regions), "full_resolution", threshold, peak)
    _write_json(folder / SEED, data)


def _legacy_seed(psd, preview):
    from psd_tools import PSDImage

    from .. import descriptor

    source = PSDImage.open(psd, parse_limits=descriptor.LIMITS)
    regions = preview["regions"][:5]
    return _seed(source, [("legacy", _preview_box(r)) for r in regions], "cached_regions",
                 preview["threshold"], legacy_changed=[r.get("changed") for r in regions])


def _fact_rows(report):
    evidence = dict(actions=defaultdict(list), retained=defaultdict(list), mask_audit=defaultdict(list))
    unmatched = []
    for action in _items(report, "actions"):
        if not isinstance(action, str):
            continue
        found = ACTION_ID.match(action)
        if found and found[1] in PSD_ID_ACTIONS:
            evidence["actions"][int(found[2])].append(action)
        else:
            unmatched.append(action)
    audit_rows = [item for item in _items(report, "mask_audit") if isinstance(item, dict)]
    for key, rows in (("retained", _items(report, "retained")), ("mask_audit", audit_rows)):
        for row in rows:
            if not isinstance(row, dict):
                continue
            psd_id = next((_id(row.get(k)) for k in ("psd_id", "id", "layer_id", "source_psd_id")
                           if _id(row.get(k))), None)
            if psd_id:
                evidence[key][psd_id].append(row)
    return evidence, unmatched, audit_rows


def _attach(seed, report, evidence_key, psd):
    evidence, unlinked, audits = _fact_rows(report)
    for region in seed["regions"]:
        for layer in region["candidates"]:
            psd_id = layer["psd_id"] if layer["unique_psd_id"] else None
            layer["conversion_facts"] = {key: rows.get(psd_id, []) for key, rows in evidence.items()}
    seed["evidence_key"] = evidence_key
    seed["psd"] = psd.name
    seed["unlinked_actions"] = unlinked
    seed["mask_audit"] = audits
    seed["limitations"] = ["空间候选来自差异像素与 PSD 记录的边界，不能确认某一图层造成差异。",
                           "图层和蒙版边界为矩形元数据。透明内容、遮挡、剪贴和样式覆盖需另行核对。",
                           "转换记录只说明已记录的转换动作或核对结果，无法据此确定像素差异根因。"]
    if seed["mode"] == "cached_regions":
        seed["limitations"].append("旧缓存仅保留面板区域与差异像素数，无法恢复全图峰值、连通区或像素级重合。")
    return seed


def _text(data):
    width, height = data["source_size"]
    lines = ["PSD 与 AE 差异候选图层", f"{data['psd']}，画面 {width} × {height} px，面板差异阈值 > {data['threshold']}。",
             *data["limitations"], ""]
    census = data["layer_census"]
    lines.extend([f"共读取 {census['total']} 个 PSD 图层及组，纳入空间比较 {census['visible_candidates']} 个，"
                  f"排除隐藏或不透明度为零的 {census['hidden_or_zero_opacity']} 个。", ""])
    if not data["regions"]:
        lines.append("没有可定位的差异区域。")
    for index, region in enumerate(data["regions"], 1):
        x, y, r, b = region["box"]
        stats = region["statistics"]
        lines.append(f"{index}. {KINDS[region['kind']]}   x={x}, y={y}, 宽={r-x}, 高={b-y}")
        if stats["peak"] is not None:
            px, py = stats["peak_xy"]
            lines.append(f"   峰值 {stats['peak']} @ ({px}, {py})，超过面板阈值 {stats['changed_gt_threshold']} 像素，"
                         f"超过 64 有 {stats['changed_gt64']} 像素。空间重合口径 > {region['signal_threshold']}。")
        else:
            lines.append(f"   缓存记录差异像素 {stats['changed_gt_threshold']}。空间排序使用区域矩形面积。")
        for layer in region["candidates"]:
            path = " / ".join(layer["path"])
            psd_id = layer["psd_id"] or "无"
            overlap = layer["overlap"]
            basis = {"possible_adjustment_scope": "可能的调整范围", "possible_fill_scope": "可能的填充范围"}
            boundary = basis.get(layer["basis"], "图层边界")
            rect = layer["extent"] if layer["basis"] in basis else layer["bbox"]
            lines.append(f"   · {path}  [PSD ID {psd_id}，{layer['kind']}，可见]")
            lines.append(f"     {boundary} {rect}。图层框重合 {overlap['in_layer_bbox']}，"
                         f"估计影响边界重合 {overlap['in_candidate_extent']} / {overlap['region_total']}。")
            if layer["clipping"]:
                lines.append("     PSD 剪贴图层，实际范围取决于剪贴底层。")
            for key, mask in layer["masks"].items():
                if mask:
                    label = "像素蒙版" if key == "pixel" else "矢量蒙版"
                    state = "已停用" if mask["disabled"] else "已启用"
                    detail = "，反相" if mask["inverted"] else ""
                    if "feather" in mask:
                        detail += f"，羽化 {mask['feather']:g} px"
                    lines.append(f"     {label} {state}{detail}，边界 {mask['bbox']}，"
                                 f"框内重合 {overlap['in_mask_bounds'].get(key, '未计')}。")
            if layer["effects"]:
                effects = [e["kind"] + ("（停用）" if not e["enabled"] else "") for e in layer["effects"]]
                lines.append("     PSD 样式 " + "、".join(effects))
            if layer.get("metadata_unavailable"):
                lines.append("     部分蒙版或样式字段无法读取。")
            facts = layer["conversion_facts"]
            for action in facts["actions"]:
                lines.append("     转换日志 " + action)
            for retained in facts["retained"]:
                lines.append("     转换准备阶段保留 " + str(retained.get("reason", "未记原因")))
            for audit in facts["mask_audit"]:
                lines.append("     蒙版核对 " + _audit_line(audit))
            if not any(facts.values()):
                lines.append("     转换日志没有可按唯一 PSD ID 关联到此层的记录。")
        if not region["candidates"]:
            lines.append("   当前区域没有符合重合阈值的可见 PSD 图层。")
        lines.append("")
    audits = data["mask_audit"]
    issues = [row for row in audits if str(row.get("status", "")).lower() not in PASSING_AUDIT]
    lines.append("蒙版核对汇总（包含未进入空间候选的图层）")
    if not audits:
        lines.append("   本次转换结果中没有独立蒙版核对记录。")
    else:
        lines.append(f"   共 {len(audits)} 条，异常或状态未知 {len(issues)} 条。")
        lines.extend("   · " + _audit_line(row) for row in issues)
        checked = [row for row in audits if str(row.get("status", "")).lower() in PASSING_AUDIT]
        if checked:
            lines.extend(["", "已找到的蒙版与无需另加的记录"])
            lines.extend("   · " + _audit_line(row) for row in checked)
    return "\n".join(lines) + "\n"


def _audit_line(row):
    labels = {"matched": "已核对", "expected": "无需另加", "mismatch": "疑似缺失", "unknown": "待核对"}
    ident = next((row[k] for k in ("psd_id", "id", "layer_id", "source_psd_id") if row.get(k)), None)
    parts = [labels.get(row.get("status"), "待核对")]
    if ident:
        parts.append(f"PSD #{ident}")
    if row.get("path"):
        parts.append(str(row["path"]))
    if row.get("ae_id"):
        parts.append(f"AE #{row['ae_id']}")
    if row.get("track_id"):
        parts.append(f"蒙版层 #{row['track_id']}")
    if row.get("message"):
        parts.append(str(row["message"]))
    return " · ".join(parts)


def _load(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("version") == VERSION else None
    except (OSError, ValueError):
        return None


def ensure_trace(folder, psd, preview, report):
    """Publish trace text/JSON or reuse the verified preview without starting AE."""
    txt = folder / "trace.txt"
    raw = folder / "trace.json"
    facts = {key: _items(report, key) for key in ("actions", "retained", "mask_audit")}
    evidence_key = hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()
    old = _load(raw)
    if old and old.get("evidence_key") == evidence_key and txt.is_file() and txt.stat().st_size:
        return txt
    seed = _load(folder / SEED)
    if seed is None:
        seed = _legacy_seed(psd, preview)
        _write_json(folder / SEED, seed)
    data = _attach(seed, report, evidence_key, psd)
    _write(txt, _text(data))
    _write_json(raw, data)
    return txt
