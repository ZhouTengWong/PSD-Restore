"""Link PSD masks to observed AE layers, independently of visual deltas."""
from urllib.parse import unquote


def plan_masks(nodes, ids, rows, address):
    records = []
    for node in nodes:
        mask = getattr(node, "mask", None)
        vector = node.has_vector_mask()
        if mask is None and (not vector or node.kind == "shape"):
            continue  # Ordinary shape paths are geometry, not extra user masks.
        layer_id = node.layer_id
        cached = (vector and getattr(getattr(mask, "flags", None), "user_mask_from_render", False)
                  and not mask.has_real())
        kind = ("vector_mask" if cached or mask is None else
                "group_mask" if node.kind == "group" else "layer_mask")
        record = dict(psd_id=layer_id, kind=kind, path=node.name, status="unknown",
                      message="未能唯一定位 AE 图层")
        records.append(record)
        if not layer_id or layer_id < 0 or ids[layer_id] != 1:
            continue
        try:
            parts = address(node)
        except (AttributeError, ValueError, TypeError):
            continue
        record["path"] = " / ".join(unquote(p.split(",", 2)[2]) for p in parts)
        record["disabled"] = bool(getattr(node.vector_mask if kind == "vector_mask" else mask,
                                          "disabled", False))
        if kind != "vector_mask":
            record["empty_white"] = (getattr(mask, "bbox", None) == (0, 0, 0, 0)
                                     and getattr(mask, "background_color", None) == 255)
            record["combined"] = bool(mask.has_real())
        rows.append(["K", layer_id, *parts])
    return records


def apply_audit(records, actions):
    observed = {}
    matte_fx = set()
    for line in actions:
        if line.startswith("V3 MATTEFX "):
            matte_fx.add(line[11:])
        if not line.startswith("V3 AUDIT "):
            continue
        try:
            key, ae_id, paths, shape, track, uses = map(int, line.split()[2:])
            observed[key] = (ae_id, paths, shape, track, uses)
        except ValueError:
            continue
    for row in records:
        if row.get("empty_white") and not row.get("combined"):
            row.update(status="expected", message="空白全白蒙版，无裁切区域")
        hit = observed.get(row["psd_id"])
        if not hit:
            continue
        ae_id, paths, shape, track, uses = hit
        row.update(ae_id=ae_id or None, ae_masks=paths, track_id=track or None, uses=uses)
        if not ae_id:
            continue
        status = "matched"
        if row.get("combined"):
            status, reason = "unknown", "同时含用户蒙版与矢量数据，需核对原生导入结果"
        elif row.get("disabled"):
            status, reason = "expected", "PSD 已停用，未额外施加"
        elif row.get("empty_white"):
            status, reason = "expected", "空白全白蒙版，无裁切区域"
        elif row["kind"] == "vector_mask":
            if shape:
                reason = "矢量轮廓已转为可编辑形状"
            elif paths:
                reason = f"AE 保留 {paths} 条蒙版路径"
            else:
                status, reason = "unknown", "未找到独立矢量路径，需核对源素材"
        elif track and uses:
            if f"{row['psd_id']} {track}" in matte_fx:
                row["method"] = "set_matte"
                reason = "通过设置遮罩替换原透明度，图案和形状轮廓单独保留"
            else:
                row["method"] = "track_matte"
                reason = f"已挂接独立灰度蒙版，引用 {uses} 处"
        elif row["kind"] == "group_mask" and not paths:
            status, reason = "mismatch", "未找到预期的独立组蒙版"
        else:
            status, reason = "unknown", "无独立灰度蒙版，覆盖可能已包含在 PSD 素材透明度内"
        row.update(status=status, message=reason)
