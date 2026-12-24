# -*- coding: utf-8 -*-
"""W2-3 / W2-5: 描述子驱动的映射清单（纯标准库、只读、不启动任何外部程序）。

Three tables, keyed by the vocabulary that ``descriptor.py`` actually emits:

* ``EFFECT_MAP``  : psd-tools 图层效果类名 -> AE 原生填充/效果
* ``KIND_MAP``    : layer kind -> AE 原生对象种类
* ``BLEND_MAP``   : blend 字符串 -> AE 混合枚举

The tables are the *whole* contract: ``summarize()`` only counts what the
descriptor contains and looks every key up in these tables. There are no
case-specific constants (no layer names, no bbox/coordinate values, no file
names from a particular PSD), so the same module works on any descriptor.

``mapping_report()`` renders the same summary in plain Chinese: no English
technical vocabulary leaks into the human-facing text (W3-2 style rule).
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, Iterable, List

__all__ = ["EFFECT_MAP", "KIND_MAP", "BLEND_MAP",
           "summarize", "mapping_report"]

MAPPED = "MAPPED"
UNMAPPABLE = "UNMAPPABLE"
UNSUPPORTED = "UNSUPPORTED"
DEGRADED = "DEGRADED"

AE_OBJECTS = frozenset(("footage", "precomp", "solid", "adjustment",
                        "nested_precomp"))

_STAGE_ADAPTER = "REQUIRES_STAGE_ADAPTER"


def _effect(ae_effect, status, note):
    return {"ae_effect": ae_effect, "status": status, "note": note}


def _kind(ae_object, status, note):
    return {"ae_object": ae_object, "status": status, "note": note}


def _blend(ae_enum, status, note):
    return {"ae_enum": ae_enum, "status": status, "note": note}


# --------------------------------------------------------------------------
# W2-3 图层样式 -> 原生 effect
# --------------------------------------------------------------------------
EFFECT_MAP: Dict[str, Dict[str, Any]] = {
    "ColorOverlay": _effect(
        "ADBE Fill", MAPPED,
        "颜色叠加的颜色 / 不透明度 / 混合方式由填充效果承载，可逐层还原；"
        "matchName 是否为 ADBE Fill 待真机验证，取不到时按名称 Fill 回退。"),

    # R2 / R3 / R4 三条规则的探测目标：规则库里都是 REQUIRES_STAGE_ADAPTER，
    # 即探测已实现、重建动作还依赖分阶段执行器与 AE 版本相关参数。
    "PatternOverlay": _effect(
        None, UNMAPPABLE,
        _STAGE_ADAPTER + "（R2）：图案源、缩放与相位要由阶段执行器重建，"
        "没有可直接对应的原生效果，列入已知不可映射。"),
    "GradientMap": _effect(
        None, UNMAPPABLE,
        _STAGE_ADAPTER + "（R3）：渐变映射是调整层语义，渐变查找表与色彩空间"
        "需要阶段补偿，没有直接原生等价，列入已知不可映射。"),
    "InnerShadow": _effect(
        None, UNMAPPABLE,
        _STAGE_ADAPTER + "（R4）：内阴影依赖图层内缘 alpha 与混合语义，"
        "需阶段执行器，没有对应原生效果，列入已知不可映射。"),
    "Satin": _effect(
        None, UNMAPPABLE,
        _STAGE_ADAPTER + "（R4）：缎面的等高线与反相轮廓没有原生等价参数，"
        "需阶段执行器，列入已知不可映射。"),
    "DropShadow": _effect(
        None, UNMAPPABLE,
        _STAGE_ADAPTER + "（R2–R4 规则族）：投影的距离 / 扩展 / 等高线参数"
        "随 AE 版本变化，缺阶段适配，列入已知不可映射。"),
    "Stroke": _effect(
        None, UNMAPPABLE,
        _STAGE_ADAPTER + "（R2–R4 规则族）：描边位置与填充类型"
        "没有可直接对应的原生参数，缺阶段适配，列入已知不可映射。"),

    # 规则族外扩：同样只有探测、没有可复现的原生重建动作。
    "GradientOverlay": _effect(
        None, UNMAPPABLE,
        _STAGE_ADAPTER + "（规则族外扩）：渐变角度 / 色标需逐项重建，"
        "没有已验证的原生等价，列入已知不可映射。"),
    "OuterGlow": _effect(
        None, UNMAPPABLE,
        _STAGE_ADAPTER + "（规则族外扩）：外发光的扩散与等高线参数"
        "依赖 AE 版本，列入已知不可映射。"),
    "InnerGlow": _effect(
        None, UNMAPPABLE,
        _STAGE_ADAPTER + "（规则族外扩）：内发光的源与边缘语义"
        "没有原生等价，列入已知不可映射。"),
    "BevelEmboss": _effect(
        None, UNMAPPABLE,
        _STAGE_ADAPTER + "（规则族外扩）：斜面 / 浮雕的光照与纹理通道"
        "需要阶段执行器，列入已知不可映射。"),
}

# --------------------------------------------------------------------------
# W2-5 特殊图层类型 -> AE 原生对象
# --------------------------------------------------------------------------
KIND_MAP: Dict[str, Dict[str, Any]] = {
    "pixel": _kind(
        "footage", MAPPED,
        "普通像素层导出为逐层 RGBA 素材，作为素材层；"
        "蒙版、透明度与混合方式由外层属性承载。"),
    "group": _kind(
        "precomp", MAPPED,
        "组建成合成并保留嵌套层级；组的穿透语义见 BLEND_MAP 的"
        "PASS_THROUGH 条目（折叠变换近似）。"),
    "smartobject": _kind(
        "nested_precomp", MAPPED,
        "智能对象作为合成（嵌套 precomp）：不合并、不拆成独立素材；"
        "多个实例共享同一份内嵌源，内层只建一次，"
        "各自的八点 transform_box 变换保留在外层合成图层上，不写入内层。"),
    "solidcolorfill": _kind(
        "solid", MAPPED,
        "纯色填充层用单色固态层，颜色与不透明度取该层自身的填充描述。"),
    "huesaturation": _kind(
        "adjustment", MAPPED,
        "色相 / 饱和度调整层用调整图层加色彩校正；"
        "参数取值与作用域仍待真机验证。"),
    "type": _kind(
        "footage", UNSUPPORTED,
        "文字层当前清单不支持：本图 0 个；仅保留降级为烘焙素材的兜底，"
        "遇到会如实记为未支持，不假装已还原。"),
    "gradientmap": _kind(
        "adjustment", UNSUPPORTED,
        "渐变映射调整层对应 EFFECT_MAP 的 GradientMap 条目（R3 "
        + _STAGE_ADAPTER + "），无原生等价，列入已知不可映射。"),
}

# --------------------------------------------------------------------------
# W2-4 混合模式 -> AE 枚举（与 jsx/psd2ae_build.jsx::blendFrom 对齐）
# --------------------------------------------------------------------------
BLEND_MAP: Dict[str, Dict[str, Any]] = {
    "BlendMode.NORMAL": _blend(
        "BlendingMode.NORMAL", MAPPED,
        "普通模式与 AE 默认混合一一对应。"),
    "BlendMode.COLOR_DODGE": _blend(
        "BlendingMode.COLOR_DODGE", MAPPED,
        "颜色减淡有同名枚举；结果依赖与源图一致的色彩空间设置。"),
    "BlendMode.LINEAR_DODGE": _blend(
        "BlendingMode.ADD", DEGRADED,
        "线性减淡近似为相加，仅在线性化工作空间下语义一致；"
        "取不到枚举时降级为普通并如实记录，待真机验证。"),
    "BlendMode.LIGHTER_COLOR": _blend(
        "BlendingMode.LIGHTER_COLOR", DEGRADED,
        "浅色枚举随 AE 版本可用性不同，取不到时降级为普通并如实记录。"),
    "BlendMode.PASS_THROUGH": _blend(
        "BlendingMode.NORMAL", DEGRADED,
        "AE 无直接等价，用 collapseTransformation 近似组的穿透语义；"
        "组内混合不外溢需真机验证。"),
}

# --------------------------------------------------------------------------
# 人话名称：只用于 mapping_report，不参与任何判定
# --------------------------------------------------------------------------
_PLAIN_EFFECT = {
    "ColorOverlay": "颜色叠加", "PatternOverlay": "图案叠加",
    "GradientMap": "渐变映射", "InnerShadow": "内阴影",
    "Satin": "缎面", "DropShadow": "投影", "Stroke": "描边",
    "GradientOverlay": "渐变叠加", "OuterGlow": "外发光",
    "InnerGlow": "内发光", "BevelEmboss": "斜面与浮雕",
}
_PLAIN_KIND = {
    "pixel": "普通像素层", "group": "组", "smartobject": "智能对象",
    "solidcolorfill": "纯色填充层", "huesaturation": "色相饱和度调整层",
    "type": "文字层", "gradientmap": "渐变映射调整层",
}
_PLAIN_BLEND = {
    "BlendMode.NORMAL": "普通", "BlendMode.COLOR_DODGE": "颜色减淡",
    "BlendMode.LINEAR_DODGE": "线性减淡",
    "BlendMode.LIGHTER_COLOR": "浅色", "BlendMode.PASS_THROUGH": "穿透",
}
_PLAIN_OBJECT = {
    "footage": "素材层", "precomp": "合成", "solid": "纯色层",
    "adjustment": "调整层", "nested_precomp": "嵌套合成",
}
_PLAIN_STATUS = {
    MAPPED: "可以直接对应", UNMAPPABLE: "已知无法还原",
    UNSUPPORTED: "暂时不支持",
    DEGRADED: "近似对应，还要在本机软件里确认",
}


def _plain(table, key):
    return table.get(key, "未登记的这一类")


def _sorted_counts(counter: Counter) -> Dict[str, int]:
    return dict(sorted(counter.items()))


def _classify(counts: Dict[str, int], table: Dict[str, Dict[str, Any]],
              absent_status: str) -> Dict[str, Any]:
    """Look every observed key up in one table; absent keys get absent_status."""
    statuses = {}
    unknown = []
    for key in counts:
        entry = table.get(key)
        if entry is None:
            unknown.append(key)
            statuses[key] = absent_status
        else:
            statuses[key] = entry["status"]
    groups: Dict[str, List[str]] = {
        MAPPED: [], UNMAPPABLE: [], UNSUPPORTED: [], DEGRADED: [], "UNKNOWN": [],
    }
    for key, status in statuses.items():
        groups.setdefault(status, []).append(key)
    return {"statuses": dict(sorted(statuses.items())),
            "groups": {k: sorted(v) for k, v in groups.items()},
            "unknown": sorted(unknown)}


def summarize(descriptor: dict) -> dict:
    """Count effect classes / kinds / blends in a descriptor and classify them.

    Returns a JSON-safe dict: only str / int / dict / list / None values.
    Items absent from a table never silently count as mapped: effects and
    blends become UNMAPPABLE, kinds become UNSUPPORTED, and each also lands in
    the corresponding ``unknown_*`` list.
    """
    if not isinstance(descriptor, dict):
        raise TypeError("descriptor must be a dict")
    layers = [L for L in (descriptor.get("layers") or [])
              if isinstance(L, dict)]
    effect_counts: Counter = Counter()
    kind_counts: Counter = Counter()
    blend_counts: Counter = Counter()
    for layer in layers:
        classes = layer.get("effect_classes")
        if classes is None:
            classes = layer.get("effects") or []
        # descriptor.py emits a per-layer SET of class names; dict.fromkeys
        # keeps the same semantics if a raw list of effects is supplied.
        for name in dict.fromkeys(str(c) for c in (classes or [])):
            effect_counts[name] += 1
        kind_counts[str(layer.get("kind", "unknown"))] += 1
        blend_counts[str(layer.get("blend_mode", "unknown"))] += 1

    eff = _classify(_sorted_counts(effect_counts), EFFECT_MAP, UNMAPPABLE)
    kin = _classify(_sorted_counts(kind_counts), KIND_MAP, UNSUPPORTED)
    ble = _classify(_sorted_counts(blend_counts), BLEND_MAP, UNMAPPABLE)
    eg, kg, bg = eff["groups"], kin["groups"], ble["groups"]

    result = {
        "layer_count": len(layers),
        "effect_counts": _sorted_counts(effect_counts),
        "kind_counts": _sorted_counts(kind_counts),
        "blend_counts": _sorted_counts(blend_counts),
        "statuses": {"effects": eff["statuses"], "kinds": kin["statuses"],
                     "blends": ble["statuses"]},
        "mapped_effects": eg[MAPPED],
        "unmappable_effects": sorted(eg[UNMAPPABLE] + eg[UNSUPPORTED]),
        "unsupported_effects": eg[UNSUPPORTED],
        "unknown_effects": eff["unknown"],
        "mapped_kinds": kg[MAPPED],
        "unsupported_kinds": sorted(kg[UNSUPPORTED] + kg["UNKNOWN"]),
        "unknown_kinds": kin["unknown"],
        "degraded_kinds": kg[DEGRADED],
        "mapped_blends": bg[MAPPED],
        "degraded_blends": bg[DEGRADED],
        "unmappable_blends": sorted(bg[UNMAPPABLE] + bg[UNSUPPORTED]),
        "unknown_blends": ble["unknown"],
    }
    result["totals"] = {
        "layers": len(layers),
        "effect_occurrences": sum(effect_counts.values()),
        "kind_occurrences": sum(kind_counts.values()),
        "blend_occurrences": sum(blend_counts.values()),
        "mapped_effects": sum(effect_counts[k] for k in eg[MAPPED]),
        "unmappable_effects": sum(effect_counts[k]
                                  for k in result["unmappable_effects"]),
        "unsupported_kinds": sum(kind_counts[k]
                                 for k in result["unsupported_kinds"]),
        "degraded_blends": sum(blend_counts[k] for k in bg[DEGRADED]),
    }
    return result


def _join_plain(table: Dict[str, str], keys: Iterable[str]) -> str:
    return "、".join(_plain(table, k) for k in keys) or "无"


def mapping_report(descriptor: dict) -> str:
    """Plain-Chinese report built from ``summarize`` (no technical terms)."""
    s = summarize(descriptor)
    ec, kc, bc = s["effect_counts"], s["kind_counts"], s["blend_counts"]
    st = s["statuses"]
    lines: List[str] = ["图层样式与图层类型对照结论", ""]
    lines.append("这份图一共 %d 个图层。" % s["layer_count"])

    lines.append("")
    lines.append("一、颜色与样式")
    total_effects = sum(ec.values())
    if total_effects:
        parts = ["%s %d 处（%s）" % (
            _plain(_PLAIN_EFFECT, name), count,
            _plain(_PLAIN_STATUS, st["effects"][name]))
            for name, count in sorted(ec.items())]
        lines.append("发现 %d 种样式，共 %d 处：%s。" %
                     (len(ec), total_effects, "、".join(parts)))
        mapped = s["totals"]["mapped_effects"]
        lines.append("%d 处样式里，有 %d 处可以按原样还原，%d 处列为已知无法还原。" %
                     (total_effects, mapped, total_effects - mapped))
        if "ColorOverlay" in ec:
            lines.append("颜色叠加用填充颜色的方式实现，颜色、透明度和叠加方式"
                         "逐层照搬，具体取值还要在本机软件里确认。")
    else:
        lines.append("没有发现需要处理的图层样式。")
    known_bad = [name for name, entry in EFFECT_MAP.items()
                 if entry["status"] == UNMAPPABLE]
    lines.append("已知无法还原的样式清单：%s。" %
                 _join_plain(_PLAIN_EFFECT, sorted(known_bad)))
    lines.append("这些都需要专门的重建步骤，当前不会假装已经还原。")

    lines.append("")
    lines.append("二、图层类型")
    for kind, count in sorted(kc.items()):
        entry = KIND_MAP.get(kind, {})
        lines.append("%s：%d 个，按%s处理，%s。" % (
            _plain(_PLAIN_KIND, kind), count,
            _plain(_PLAIN_OBJECT, entry.get("ae_object")),
            _plain(_PLAIN_STATUS, st["kinds"][kind])))
    so = kc.get("smartobject", 0)
    if so:
        lines.append("其中 %d 个智能对象按合成处理：不合并，也不拆成独立素材；"
                     "它们共用同一份内嵌图，内层只建一次，各自的八点变形信息"
                     "留在自己外面的那一层。" % so)
    if s["unsupported_kinds"]:
        lines.append("暂时不支持的图层类型：%s，遇到会明确记下来。" %
                     _join_plain(_PLAIN_KIND, s["unsupported_kinds"]))

    lines.append("")
    lines.append("三、叠加方式")
    for blend, count in sorted(bc.items()):
        lines.append("%s：%d 层，%s。" % (
            _plain(_PLAIN_BLEND, blend), count,
            _plain(_PLAIN_STATUS, st["blends"][blend])))
    if "BlendMode.PASS_THROUGH" in bc:
        lines.append("穿透这种叠加方式在目标软件里没有一模一样的开关，"
                     "用折叠变换近似，组内叠加不外溢还要在本机软件里确认。")

    lines.append("")
    lines.append("结论：%d 个图层里，%d 处样式可原样还原，%d 种图层类型"
                 "暂时不支持，%d 层叠加方式属于近似对应。" % (
                     s["layer_count"], s["totals"]["mapped_effects"],
                     len(s["unsupported_kinds"]),
                     s["totals"]["degraded_blends"]))
    return "\n".join(lines)
