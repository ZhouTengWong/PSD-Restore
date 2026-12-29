# -*- coding: utf-8 -*-
"""Rebuild plan generator (W3): scene.json (rebuild/extract.py) -> ASCII build_plan.txt.

Reads ONLY the offline exporter's scene.json + its assets (canvas-aligned, colour-bled
layer PNGs, canvas-aligned mask PNGs, smart-object sources). It never re-parses layer
effects: style rows are derived from scene.json layers[*].effects produced by
rebuild.extract.parse_effect.

Row grammar (pure ASCII, '|' separated, every free-text field percent-encoded with
quote(s, safe="/:") = JSX decodeURI)::

  C|<comp_id>|<name>|<w>|<h>|<parent_comp_id>|<depth>
  L|<comp_id>|<idx>|<name>|<png>|<x>|<y>|<opacity0-255>|<BlendMode.X>|<enabled>|<src_comp>|<matte_png>
   |<kind>|<preserve_transparency>|<sx,sy,rot>|<collapse>
        kind = footage | precomp | adjustment ; fields 13..16 are optional for old JSX.
        Rows are emitted TOP-TO-BOTTOM inside every comp (the JSX adds them in reverse
        order, each new layer landing at index 1).
  S|<comp_id>|<idx>|<style>|<inst>|<enabled>|<host>|<copy_name>|<k=v;k=v>
        AE Layer Style instance. style = AE matchName prefix (dropShadow, innerShadow,
        outerGlow, innerGlow, bevelEmboss, chromeFX, solidFill, frameFX). host=main puts
        it on the layer itself; host=copy builds a copy layer (same source, parented to the
        main layer, Fill Opacity 0, opacity linked by expression) carrying ONLY that style.
        Keys are the AE property suffix ('dropShadow/<key>').
  F|<comp_id>|<idx>|<k=v;...>   blend options of the main layer (fill opacity)
  X|<comp_id>|<idx>|<style>|<inst>|<enabled>|<copy_name>|<copy_blend>|<opacity_factor>|<fx>
        Effect-based alternative (style_impl="effects"): a copy layer below the main
        layer carrying a stack of AE effects; fx = "Match~1=v~2=v^Match~..." (encoded).
  A|<comp_id>|<idx>|<effect matchName>|<1=v;2=v>[|<enabled 0/1>|<effect name>]
                                                   effect on an adjustment layer, or a
                                                   smart filter on a nested-comp layer
  G|<comp_id>|<order>|<name>|<matte_png>
        Group-mask layer of a pass-through group that is built "distributed" (W4): the
        group precomp is collapsed (so its children keep blending with the layers below
        it, like PS pass-through) and the PS group mask is NOT put on the collapsed layer
        (AE would then render the precomp as an isolated unit). Instead the same mask
        bitmap is added once per affected comp as a hidden layer, and every layer of that
        comp is masked by it: layers without an own mask use it as their (shared) ALPHA
        track matte; layers with an own mask keep their own matte, which gets a Set Matte
        effect referencing the group-mask layer. Rows of one comp are applied in order;
        order 0 is the primary layer and carries Set Matte effects for the others
        (nested masked pass-through groups). Collapsed child rows (field 16 = 1) are
        skipped; their own comp inherits the masks. All G rows of one png reuse ONE
        footage item inside ONE mask comp (the single place to edit / move the mask:
        Set Matte ignores the referenced layer's transform, the mask comp does not).
  Z|<comp_id>|<consumer_idx>|<source_idx>|<source_kind>[|<outline_png>]
        PS clipping stack -> AE 23.0+ shared ALPHA track matte. Every clipped layer
        (consumer) is bound to ONE base layer (source) with setTrackMatte(source,
        TrackMatteType.ALPHA); source_kind = L (base layer), M (legacy mask-only
        footage, only when the effective outline cannot be built) or E (a separate
        outline footage whose alpha = base layer alpha x pixel mask, carried in the
        optional sixth field). E is the correct clipping outline: AE ignores a
        matte source's own track matte, and the mask alone is wider than the base.
        Indices refer to the L rows of the same comp. No precomp, no copied layer and
        no parent is created; the source keeps its original visibility. The JSX
        restores the source eye if AE switched it off when making it a matte.
  R|<reference_png>
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

import numpy as np
from PIL import Image

__all__ = ["AE_STYLE_BLEND", "ae_style_blend", "ae_drop_shadow_direction",
           "style_kind", "style_params", "plan_style_instances", "effect_stack",
           "smart_transform", "make_plan", "STYLE_KINDS", "count_instances",
           "layer_blend_token", "adjustment_is_identity", "PASSTHROUGH_MODES"]

# Pass-through group strategies (W4). "auto" chooses per group, see _Planner.pt_mode.
PASSTHROUGH_MODES = ("auto", "isolate", "collapse", "distribute")

# PS blend mode name (scene.json effect vocabulary) -> AE Layer Style "mode2" enum.
# AE numbers the PS blend popup INCLUDING its separators. Verified on AE 27.0 by reading
# a natively imported PSD: normal=1, multiply=5, screen=11 (outerGlow default),
# overlay=16, softLight=17 (output/rebuild/build/S2/log/s2_probe6.log).
AE_STYLE_BLEND = {
    "normal": 1, "dissolve": 2, "darken": 4, "multiply": 5, "colorBurn": 6,
    "linearBurn": 7, "darkerColor": 8, "lighten": 10, "screen": 11,
    "colorDodge": 12, "linearDodge": 13, "lighterColor": 14, "overlay": 16,
    "softLight": 17, "hardLight": 18, "vividLight": 19, "linearLight": 20,
    "pinLight": 21, "hardMix": 22, "difference": 24, "exclusion": 25,
    "subtract": 26, "divide": 27, "hue": 29, "saturation": 30, "color": 31,
    "luminosity": 32,
}
# scene effect type -> AE layer style matchName prefix
STYLE_KINDS = {
    "drop_shadow": "dropShadow", "inner_shadow": "innerShadow",
    "outer_glow": "outerGlow", "inner_glow": "innerGlow",
    "bevel_emboss": "bevelEmboss", "satin": "chromeFX",
    "color_overlay": "solidFill", "gradient_overlay": "gradientFill",
    "pattern_overlay": "patternFill", "stroke": "frameFX",
}
STYLE_LABEL = {  # Chinese AE UI label, used in copy-layer names
    "dropShadow": "\u6295\u5f71", "innerShadow": "\u5185\u9634\u5f71",
    "outerGlow": "\u5916\u53d1\u5149", "innerGlow": "\u5185\u53d1\u5149",
    "bevelEmboss": "\u659c\u9762\u548c\u6d6e\u96d5", "chromeFX": "\u5149\u6cfd",
    "solidFill": "\u989c\u8272\u53e0\u52a0", "gradientFill": "\u6e10\u53d8\u53e0\u52a0",
    "patternFill": "\u56fe\u6848\u53e0\u52a0", "frameFX": "\u63cf\u8fb9",
}
BEVEL_STYLE = {"outer_bevel": 1, "inner_bevel": 2, "emboss": 3,
               "pillow_emboss": 4, "stroke_emboss": 5}
BEVEL_TECH = {"smooth": 1, "chisel_hard": 2, "chisel_soft": 3}
BEVEL_DIR = {"up": 1, "down": 2}
GLOW_TECH = {"softer": 1, "precise": 2}
GLOW_SRC = {"edge": 1, "center": 2}      # NOT verified on AE (sample has no inner glow)
STROKE_POS = {"outside": 1, "inside": 2, "center": 3}  # outside=1 verified

LAYER_BLEND = {  # scene layer blend name -> psd-tools style token read by the JSX
    "normal": "NORMAL", "pass_through": "PASS_THROUGH", "dissolve": "DISSOLVE",
    "darken": "DARKEN", "multiply": "MULTIPLY", "color_burn": "COLOR_BURN",
    "linear_burn": "LINEAR_BURN", "darker_color": "DARKER_COLOR",
    "lighten": "LIGHTEN", "screen": "SCREEN", "color_dodge": "COLOR_DODGE",
    "linear_dodge": "LINEAR_DODGE", "lighter_color": "LIGHTER_COLOR",
    "overlay": "OVERLAY", "soft_light": "SOFT_LIGHT", "hard_light": "HARD_LIGHT",
    "vivid_light": "VIVID_LIGHT", "linear_light": "LINEAR_LIGHT",
    "pin_light": "PIN_LIGHT", "hard_mix": "HARD_MIX", "difference": "DIFFERENCE",
    "exclusion": "EXCLUSION", "subtract": "SUBTRACT", "divide": "DIVIDE",
    "hue": "HUE", "saturation": "SATURATION", "color": "COLOR",
    "luminosity": "LUMINOSITY",
}
_CAMEL = {"colorBurn": "color_burn", "linearBurn": "linear_burn",
          "darkerColor": "darker_color", "colorDodge": "color_dodge",
          "linearDodge": "linear_dodge", "lighterColor": "lighter_color",
          "softLight": "soft_light", "hardLight": "hard_light",
          "vividLight": "vivid_light", "linearLight": "linear_light",
          "pinLight": "pin_light", "hardMix": "hard_mix", "passThrough": "pass_through"}


def adjustment_is_identity(adj: Optional[Dict[str, Any]]) -> bool:
    """True only for a parsed adjustment that provably leaves pixels unchanged
    (brightness/contrast 0/0; hue/saturation with zero master + ranges, no colorize)."""
    if not adj or not adj.get("parsed"):
        return False
    t = adj.get("type")
    if t == "brightnesscontrast":
        return not adj.get("use_legacy") and float(adj.get("brightness") or 0) == 0 \
            and float(adj.get("contrast") or 0) == 0
    if t == "huesaturation":
        m = adj.get("master") or {}
        if adj.get("colorize") or any(float(m.get(k) or 0) for k in ("hue", "saturation",
                                                                     "lightness")):
            return False
        return not any(any(r.get("hsl") or []) for r in adj.get("ranges") or [])
    return False


def _q(v: Any) -> str:
    return quote(str(v), safe="/:")


def _f(v: Any, nd: int = 4) -> str:
    x = round(float(v), nd)
    if x == int(x):
        return str(int(x))
    return (("%." + str(nd) + "f") % x).rstrip("0").rstrip(".")


def layer_blend_token(name: Optional[str]) -> str:
    n = str(name or "normal")
    n = _CAMEL.get(n, n)
    return "BlendMode." + LAYER_BLEND.get(n, n.upper())


def ae_style_blend(name: Optional[str]) -> int:
    """PS blend name (camelCase or snake_case) -> AE layer style mode2 enum (default 1)."""
    n = str(name or "normal")
    if n in AE_STYLE_BLEND:
        return AE_STYLE_BLEND[n]
    inv = {v: k for k, v in _CAMEL.items()}
    return AE_STYLE_BLEND.get(inv.get(n, n), 1)


def ae_drop_shadow_direction(ps_angle: float) -> float:
    """PS light angle (0=light from the right, 90=from the top, counter-clockwise) -> AE
    'Drop Shadow' effect Direction (0=shadow goes up, 90=right, 180=down, clockwise):
    (-90 - a) mod 360."""
    return float((-90.0 - float(ps_angle)) % 360.0)


def _rgb01(color: Optional[Dict[str, Any]]) -> str:
    rgb = (color or {}).get("rgb_float") or (color or {}).get("rgb") or [0, 0, 0]
    return ",".join(_f(max(0.0, min(255.0, float(c))) / 255.0, 6) for c in rgb[:3])


def style_kind(effect: Dict[str, Any]) -> Optional[str]:
    return STYLE_KINDS.get(str(effect.get("type")))


def style_params(effect: Dict[str, Any]) -> Tuple[Dict[str, str], List[str]]:
    """AE layer-style property values (key = AE property suffix) for one scene effect,
    plus human-readable notes for PS parameters that AE cannot represent."""
    t = effect.get("type")
    p: Dict[str, str] = {}
    notes: List[str] = []
    op = effect.get("opacity_pct")
    if "blend_mode" in effect:
        p["mode2"] = str(ae_style_blend(effect.get("blend_mode")))
    if effect.get("color") is not None:
        p["color"] = _rgb01(effect["color"])
    if op is not None:
        p["opacity"] = _f(op)
    if t in ("drop_shadow", "inner_shadow", "satin", "bevel_emboss") and "angle" in effect:
        if t != "satin":
            p["useGlobalAngle"] = "0"
        p["localLightingAngle"] = _f(effect["angle"])
    if t in ("drop_shadow", "inner_shadow", "satin") and "distance" in effect:
        p["distance"] = _f(effect["distance"])
    if t in ("drop_shadow", "inner_shadow", "outer_glow", "inner_glow") and "spread_choke" in effect:
        p["chokeMatte"] = _f(effect["spread_choke"])
    if t != "stroke" and "size" in effect:
        p["blur"] = _f(effect["size"])
    if "noise_pct" in effect and t in ("drop_shadow", "inner_shadow", "outer_glow", "inner_glow"):
        p["noise"] = _f(effect["noise_pct"])
    if t == "drop_shadow":
        p["layerConceals"] = "1" if effect.get("layer_conceals", True) else "0"
    if t in ("outer_glow", "inner_glow"):
        p["AEColorChoice"] = "1"
        p["glowTechnique"] = str(GLOW_TECH.get(effect.get("technique"), 1))
        if "range_pct" in effect:
            p["inputRange"] = _f(effect["range_pct"])
        if "jitter_pct" in effect:
            p["shadingNoise"] = _f(effect["jitter_pct"])
        if t == "inner_glow":
            p["innerGlowSource"] = str(GLOW_SRC.get(effect.get("glow_source"), 1))
    if t == "satin" and "invert" in effect:
        p["invert"] = "1" if effect["invert"] else "0"
    if t == "stroke":
        p["size"] = _f(effect.get("stroke_size", 1))
        p["style"] = str(STROKE_POS.get(effect.get("position"), 1))
        if effect.get("fill_type") not in (None, "color"):
            notes.append("stroke fill_type=%s not mapped (solid colour used)" % effect.get("fill_type"))
    if t == "bevel_emboss":
        p.pop("mode2", None)
        p["bevelStyle"] = str(BEVEL_STYLE.get(effect.get("style"), 2))
        p["bevelTechnique"] = str(BEVEL_TECH.get(effect.get("technique"), 1))
        p["strengthRatio"] = _f(effect.get("depth_pct", 100))
        p["bevelDirection"] = str(BEVEL_DIR.get(effect.get("direction"), 1))
        p["softness"] = _f(effect.get("soften", 0))
        p["localLightingAltitude"] = _f(effect.get("altitude", 30))
        for side in ("highlight", "shadow"):
            s = effect.get(side) or {}
            p[side + "Mode"] = str(ae_style_blend(s.get("blend_mode")))
            p[side + "Color"] = _rgb01(s.get("color"))
            p[side + "Opacity"] = _f(s.get("opacity_pct", 75))
        if effect.get("use_texture"):
            notes.append("bevel texture '%s' NOT available in AE layer styles" %
                         ((effect.get("texture") or {}).get("name")))
        if effect.get("use_contour"):
            notes.append("bevel contour NOT mapped")
    if t in ("gradient_overlay", "pattern_overlay"):
        notes.append("%s content (gradient/pattern) NOT mapped; style added with AE defaults" % t)
    if effect.get("contour") not in (None, "\u7ebf\u6027", "Linear"):
        notes.append("contour '%s' NOT mapped (AE styles have no contour)" % effect.get("contour"))
    return p, notes


def plan_style_instances(effects: Iterable[Dict[str, Any]],
                         order: str = "first_on_top") -> List[Dict[str, Any]]:
    """One record per PS effect instance (enabled AND disabled; disabled ones are built
    with their style switch off), grouped by AE style kind.

    The first instance of each kind (by order) goes on the main layer (host=main); every
    further instance of the same kind gets its own copy layer (host=copy). order
    'first_on_top' = PS list index 0 is the top-most instance; 'last_on_top' reverses it.
    rank = 0 for the main layer, 1.. for copies stacked downwards under the main layer.
    inst = PS index_in_type + 1 (stable numbering for names "<layer> . <style><inst>").
    """
    by_kind: Dict[str, List[Dict[str, Any]]] = {}
    for e in effects:
        k = style_kind(e)
        if k is None:
            continue
        by_kind.setdefault(k, []).append(e)
    out: List[Dict[str, Any]] = []
    for kind, items in by_kind.items():
        items = sorted(items, key=lambda e: int(e.get("index_in_type", 0)))
        if order == "last_on_top":
            items = list(reversed(items))
        for pos, e in enumerate(items):
            out.append({"kind": kind, "inst": int(e.get("index_in_type", 0)) + 1,
                        "total": len(items), "enabled": bool(e.get("enabled")),
                        "host": "main" if pos == 0 else "copy", "rank": pos,
                        "effect": e})
    return out


def count_instances(effects: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    """{ae_style_kind: {"enabled": n, "disabled": m}} for a scene effects list."""
    out: Dict[str, Dict[str, int]] = {}
    for e in effects:
        k = style_kind(e) or str(e.get("type"))
        slot = out.setdefault(k, {"enabled": 0, "disabled": 0})
        slot["enabled" if e.get("enabled") else "disabled"] += 1
    return out


def _fx(match: str, props: Dict[int, str]) -> str:
    return "~".join([match] + ["%d=%s" % (k, v) for k, v in sorted(props.items())])


def effect_stack(effect: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Effect-based (plan B) equivalent for one style instance, or None if unsupported.

    drop_shadow: [Simple Choker(-size*spread)] + Drop Shadow(shadow only) on a copy layer
    outer_glow : Simple Choker(-size*spread) + Fill + Gaussian Blur on a copy layer
    stroke     : Simple Choker(-size) + Fill on a copy layer (outside position only)
    """
    t = effect.get("type")
    size = float(effect.get("size") or 0.0)
    spread = float(effect.get("spread_choke") or 0.0) / 100.0
    rgb = _rgb01(effect.get("color")) + ",1"
    blend = layer_blend_token(effect.get("blend_mode"))
    if t == "drop_shadow":
        fx = []
        if size * spread > 0:
            fx.append(_fx("ADBE Simple Choker", {2: _f(-size * spread)}))
        fx.append(_fx("ADBE Drop Shadow", {
            1: rgb, 2: _f(float(effect.get("opacity_pct", 75)) * 2.55),
            3: _f(ae_drop_shadow_direction(effect.get("angle", 90))),
            4: _f(effect.get("distance", 0)), 5: _f(size * (1 - spread)), 6: "1"}))
        return {"fx": "^".join(fx), "blend": blend, "opacity_factor": 1.0}
    if t == "outer_glow":
        fx = [_fx("ADBE Simple Choker", {2: _f(-size * spread)}),
              _fx("ADBE Fill", {3: rgb}),
              _fx("ADBE Gaussian Blur 2", {1: _f(size * (1 - spread)), 3: "0"})]
        return {"fx": "^".join(fx), "blend": blend,
                "opacity_factor": float(effect.get("opacity_pct", 75)) / 100.0}
    if t == "stroke" and effect.get("position", "outside") == "outside":
        fx = [_fx("ADBE Simple Choker", {2: _f(-float(effect.get("stroke_size", 1)))}),
              _fx("ADBE Fill", {3: rgb})]
        return {"fx": "^".join(fx), "blend": blend,
                "opacity_factor": float(effect.get("opacity_pct", 100)) / 100.0}
    return None


def smart_transform(box: Optional[List[float]], w: int, h: int
                    ) -> Optional[Dict[str, float]]:
    """8-point transform box (TL,TR,BR,BL) of a placed doc of size w x h -> affine
    (centre, scale %, rotation deg). None for skew / perspective / warp."""
    if not box or len(box) != 8 or w <= 0 or h <= 0:
        return None
    p = np.asarray(box, dtype=float).reshape(4, 2)
    if np.abs((p[1] - p[0]) - (p[2] - p[3])).max() > 0.5:
        return None
    ux, uy = p[1] - p[0]
    vx, vy = p[3] - p[0]
    lu, lv = math.hypot(ux, uy), math.hypot(vx, vy)
    if lu == 0 or lv == 0 or abs(ux * vx + uy * vy) > 1e-3 * lu * lv:
        return None
    c = p.mean(axis=0)
    return {"cx": float(c[0]), "cy": float(c[1]), "sx": lu / w * 100.0,
            "sy": lv / h * 100.0, "rot": math.degrees(math.atan2(uy, ux))}


# --------------------------------------------------------------------------- assets
def _matte_png(mask_png: str, out_png: str) -> str:
    g = np.asarray(Image.open(mask_png).convert("L"), dtype=np.uint8)
    rgba = np.dstack([g, g, g, g])  # black/white bitmap, alpha = mask value
    Image.fromarray(rgba, "RGBA").save(out_png)
    return out_png


def _effective_outline_png(base_png: str, mask_png: str, out_png: str) -> str:
    """The REAL Photoshop clipping outline: base layer alpha x pixel mask.

    A PS base layer renders as ``own pixels (unmasked) x layer mask``; the old
    ``M`` kind pointed the clipped layers at the mask-only footage, which is
    wider than the effective outline whenever the base is not fully opaque.
    AE 27 renders (independent verification, 2026-12-28): mask-only outline
    32000 alpha>0 px vs effective outline 14047 px, 29341 px differed >8.
    Chained mattes do not fix it: AE ignores the matte source's own matte.
    """
    base = np.asarray(Image.open(base_png).convert("RGBA"))[..., 3].astype(np.uint16)
    mask = np.asarray(Image.open(mask_png).convert("L"), dtype=np.uint16)
    if base.shape != mask.shape:
        raise ValueError("base and mask canvas sizes differ")
    a = (base * mask // 255).astype(np.uint8)
    white = np.full_like(a, 255)
    Image.fromarray(np.dstack([white, white, white, a]), "RGBA").save(out_png)
    return out_png


def _sha(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _smart_assets(src: str, out_dir: str, key: str
                  ) -> Tuple[List[Dict[str, Any]], Tuple[int, int], List[str]]:
    """Embedded scene tree with document-sized assets (bottom -> top)."""
    notes: List[str] = []
    ext = os.path.splitext(src)[1].lower()
    layers: List[Dict[str, Any]] = []
    if ext in (".psd", ".psb"):
        from psd_tools import PSDImage
        doc = PSDImage.open(src)
        W, H = int(doc.width), int(doc.height)
        from .extract import ADJUSTMENT_KINDS, export_mask, extract_adjustment

        # A group can itself be the (hidden) clipping base. Never flatten
        # descendants into siblings before resolving their clipping stacks.
        by_layer = {id(doc): layers}
        for i, lyr in enumerate(doc.descendants()):
            stem = os.path.abspath(os.path.join(out_dir, "smart_%s_%02d" % (key[:10], i)))
            node = dict(name=lyr.name, kind=lyr.kind, opacity=int(lyr.opacity),
                        blend_mode=lyr.blend_mode.name.lower(), clipping=bool(lyr.clipping),
                        effective_visible=bool(lyr.is_visible()), is_group=lyr.is_group())
            by_layer[id(lyr.parent)].append(node)
            node["mask"] = export_mask(lyr, (W, H), stem + "_mask.png")
            if lyr.is_group():
                by_layer[id(lyr)] = node["children"] = []
                continue
            if lyr.kind in ADJUSTMENT_KINDS:
                node["adjustment"] = extract_adjustment(lyr)
                continue
            try:
                img = lyr.topil()
            except Exception:
                img = None
            if img is None:
                try:
                    img = lyr.composite()
                    notes.append("embedded layer %r: composite fallback" % lyr.name)
                    # composite already includes its mask.
                    node["mask"] = None
                except Exception as exc:
                    notes.append("embedded layer %r unreadable: %s" % (lyr.name, exc))
            canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            if img is not None:
                canvas.paste(img.convert("RGBA"), (int(lyr.bbox[0]), int(lyr.bbox[1])))
            canvas.save(stem + ".png")
            node["pixels"] = {"file": stem + ".png"}
        return layers, (W, H), notes
    im = Image.open(src)
    if getattr(im, "n_frames", 1) > 1:
        notes.append("animated source (%d frames): frame 0 used" % im.n_frames)
    im.seek(0)
    rgba = im.convert("RGBA")
    png = os.path.join(out_dir, "smart_%s_00.png" % key[:10])
    rgba.save(png)
    layers.append(dict(name=os.path.basename(src), pixels={"file": os.path.abspath(png)},
                       kind="pixel", opacity=255, blend_mode="normal", effective_visible=True))
    return layers, rgba.size, notes


# --------------------------------------------------------------------------- planner
def _levels_values(edit: Dict[str, Any]) -> Optional[str]:
    def pair(v):
        return (isinstance(v, list) and len(v) == 2
                and all(type(x) in (float, int) and 0 <= x <= 255 for x in v))

    inp, gamma, output = edit.get("input"), edit.get("gamma"), edit.get("output")
    if (not pair(inp) or inp[0] >= inp[1] or not pair(output)
            or type(gamma) not in (float, int) or not 0.1 <= gamma <= 10):
        return None
    values = ["3=" + _f(inp[0] / 255, 9), "4=" + _f(inp[1] / 255, 9)]
    if gamma != 1:
        values.append("5=" + _f(gamma, 9))
    if output != [0, 255]:
        values.extend(["6=" + _f(output[0] / 255, 9), "7=" + _f(output[1] / 255, 9)])
    return ";".join(values)


def smart_filter_rows(sf: Optional[Dict[str, Any]], order: str = "stored_first"
                      ) -> Dict[str, Any]:
    """Map scene smart_filters to AE effect rows (A rows on the nested-comp layer).

    Hue/Saturation (HStr) master edit -> ADBE HUE SATURATION 3/4/5 (+6 colorize);
    Gaussian Blur (GsnB) -> ADBE Gaussian Blur 2 (1 = PS radius, scale not verified,
    3 = repeat edge pixels). Disabled filters are created but switched off. AE applies
    effects top -> bottom; order "stored_first" applies filterFXList[0] first."""
    out: Dict[str, Any] = {"rows": [], "notes": []}
    if not sf or sf.get("error"):
        if sf and sf.get("error"):
            out["notes"].append("unreadable: %s" % sf["error"])
        return out
    flist = list(sf.get("filters") or [])
    if order == "stored_last":
        flist.reverse()
    master_on = bool(sf.get("enabled", True))
    for f in flist:
        on = bool(f.get("enabled")) and master_on
        name = str(f.get("name") or f.get("code") or "filter").replace("...", "").strip()
        p = f.get("params") or {}
        if f.get("type") == "huesaturation":
            adjs = p.get("adjs") or []
            master = next((a for a in adjs if not a.get("has_range")), None)
            if master is None:
                out["notes"].append("hue/sat without master edit not mapped")
                continue
            if any(a.get("has_range") for a in adjs):
                out["notes"].append("hue/sat per-range edits NOT mapped")
            out["rows"].append({"match": "ADBE HUE SATURATION", "enabled": on, "name": name,
                                "params": "3=%s;4=%s;5=%s;6=%s" % (
                                    _f(master.get("hue") or 0), _f(master.get("saturation") or 0),
                                    _f(master.get("lightness") or 0),
                                    "1" if p.get("colorize") else "0")})
            if p.get("colorize"):
                out["notes"].append("hue/sat colorize values NOT mapped")
        elif f.get("type") == "levels":
            edits = p.get("adjs") if isinstance(p, dict) else None
            if not isinstance(edits, list) or not edits or not all(isinstance(a, dict) for a in edits):
                out["notes"].append("Lvls malformed Adjs not mapped")
                continue
            channels = [a.get("channel") for a in edits]
            if channels != ["Cmps"]:
                out["notes"].append("Lvls unsupported channels %r not mapped" % channels)
                continue
            values = _levels_values(edits[0])
            if values is None:
                out["notes"].append("Lvls malformed Inpt/Gmm/Otpt not mapped")
                continue
            out["rows"].append({"match": "ADBE Easy Levels2", "enabled": on,
                                "name": name, "params": values})
        elif f.get("type") == "gaussian_blur":
            out["rows"].append({"match": "ADBE Gaussian Blur 2", "enabled": on, "name": name,
                                "params": "1=%s;3=1" % _f(p.get("radius") or 0)})
            out["notes"].append("gaussian blur radius copied 1:1 (PS radius vs AE blurriness"
                                " scale not verified; filter %s)" % ("on" if on else "off"))
        else:
            out["notes"].append("filter %s (%s) not mapped" % (name, f.get("code")))
            continue
        if (f.get("blend_mode") or "normal") != "normal" or float(f.get("opacity_pct") or 100) != 100:
            out["notes"].append("filter %s blend %s/%s%% NOT mapped" % (
                name, f.get("blend_mode"), f.get("opacity_pct")))
    return out


class _Planner:
    def __init__(self, scene: Dict[str, Any], scene_dir: str, out_dir: str,
                 style_impl: str, order: str, styles: bool,
                 include_ids: Optional[set]) -> None:
        self.scene = scene
        self.sd = scene_dir
        self.out = out_dir
        self.png = os.path.join(out_dir, "png")
        os.makedirs(self.png, exist_ok=True)
        self.W, self.H = scene["document"]["canvas"]
        self.style_impl = style_impl
        self.order = order
        self.styles = styles
        self.include = include_ids
        self.passthrough = "auto"
        self.pt_overrides: Dict[int, str] = {}
        self.pt_style_blends = False
        self.decisions: List[Dict[str, Any]] = []
        self.comp_masks: Dict[int, List[Tuple[str, str]]] = {}
        # comp id -> product of distributed pass-through group opacities (0..1) that is
        # multiplied into every L row of that comp (AE ignores a collapsed layer's opacity
        # for nested layers with layer styles and applies it twice to track-matted
        # layers - W4 probes p2 T1/T2 - so distributed groups keep opacity 100%).
        self.comp_opf: Dict[int, float] = {}
        self.filter_order = "stored_first"
        self.comps: List[List[str]] = []
        self.rows: Dict[int, List[List[str]]] = {}
        self.extra: List[Tuple[Any, ...]] = []
        self.notes: List[str] = []
        self.embedded_id = 0
        self.smart_cache: Dict[str, Tuple[int, Tuple[int, int]]] = {}
        self.counts = {"styles_main": 0, "styles_copy": 0, "fx_copies": 0,
                       "mattes": 0, "adjustments": 0, "clip_comps": 0,
                       "clip_matte_stacks": 0, "clip_matte_links": 0,
                       "clip_matte_fallbacks": 0,
                       "mask_wrappers": 0, "smart_comps": 0, "smart_instances": 0,
                       "smart_filters": 0, "pt_isolate": 0, "pt_collapse": 0,
                       "pt_distribute": 0, "group_mask_layers": 0}
        self.instances: List[Dict[str, Any]] = []
        self.layer_map: List[Dict[str, Any]] = []
        # Default strategy: PS clipping stacks become shared AE Alpha track mattes
        # (AE 23.0+ setTrackMatte), not extra clip-group precomps. Set False only
        # for A/B regression; no user-facing mode is exposed.
        self.clip_mattes = True
        # (comp, consumer provisional index, base provisional index, source kind)
        self.clip_bindings: List[Tuple[int, int, int, str, str]] = []
        self.clip_decisions: List[Dict[str, Any]] = []

    def new_comp(self, name: str, w: int, h: int, parent: int, depth: int) -> int:
        cid = len(self.comps) + 1
        self.comps.append(["C", str(cid), _q(name), str(int(w)), str(int(h)),
                           str(parent), str(depth)])
        self.rows[cid] = []
        return cid

    def add_row(self, comp: int, name: str, *, png: str = "", x: float, y: float,
                opacity: int = 255, blend: str = "BlendMode.NORMAL", enabled: bool = True,
                src: int = 0, matte: str = "", kind: str = "footage", pt: bool = False,
                xf: str = "", collapse: bool = False, psd_id: Optional[int] = None,
                own_opacity: bool = False) -> Tuple[int, int]:
        r = self.rows[comp]
        if not own_opacity and comp in self.comp_opf:
            opacity = opacity * self.comp_opf[comp]
        r.append(["L", str(comp), "?", _q(name), _q(png.replace("\\", "/")) if png else "",
                  _f(x, 3), _f(y, 3), _f(opacity, 3), _q(blend), "1" if enabled else "0",
                  str(src), _q(matte.replace("\\", "/")) if matte else "", kind,
                  "1" if pt else "0", xf, "1" if collapse else "0"])
        self.layer_map.append({"comp": comp, "prov": len(r), "name": name, "psd_id": psd_id,
                               "kind": kind, "matte": bool(matte), "src": src})
        return comp, len(r)

    def _asset(self, rel: Optional[str]) -> Optional[str]:
        if not rel:
            return None
        p = os.path.join(self.sd, rel)
        return os.path.abspath(p) if os.path.isfile(p) else None

    def keep(self, node: Dict[str, Any]) -> bool:
        if self.include is None or node["id"] in self.include:
            return True
        return any(self.keep(c) for c in node.get("children") or [])

    def walk(self, nodes: List[Dict[str, Any]], comp: int, depth: int) -> None:
        """nodes are bottom -> top; a base is followed by its clipped layers."""
        nodes = [n for n in nodes if self.keep(n)]
        i = 0
        while i < len(nodes):
            j = i + 1
            clipped: List[Dict[str, Any]] = []
            while j < len(nodes) and nodes[j].get("clipping"):
                clipped.append(nodes[j])
                j += 1
            self.emit(nodes[i], clipped, comp, depth)
            i = j

    # --------------------------------------------------------- clipping mattes
    def _clip_matte_reason(self, node: Dict[str, Any], clipped: List[Dict[str, Any]],
                           comp: int) -> Optional[str]:
        """Why a clipping stack must stay in the legacy isolated precomp, or None.

        AE 23.0+ lets any layer be a matte source for any number of layers, but a
        layer only takes ONE track matte, layer styles are calculated AFTER track
        mattes (Adobe official), and a matte source that is itself matted is a
        matte chain (ignored by AE). These are the strongest known counterexamples
        to flattening; each gets an explicit, recorded conversion exception.
        """
        if not node.get("effective_visible", True):
            return "base hidden"
        # Real-host A/B validation: a 60% PS base opacity made
        # the platform region's alpha go from 208 (PS / isolated precomp) to 227
        # (shared Alpha track matte), with 4065 new >24 pixels INSIDE the platform.
        # A matte source's own opacity does scale its alpha (P1/P2), but PS group
        # opacity multiplies the whole stack AFTER compositing; N clipped layers
        # re-accumulate alpha (0.6 -> 0.84 for two opaque layers). Without a
        # group container the flattened stack is measurably too opaque, so a
        # semi-transparent base stays in the legacy precomp.
        # A non-normal base blend is still safe: AE 27 SCREEN vs NORMAL on the
        # matte source produced a 0-pixel alpha diff.
        # plan.py stores opacity on a 0..255 scale (L row field 7).
        if node.get("opacity", 255) < 255 or node.get("fill_opacity", 255) < 255:
            return "base opacity < 100% (group opacity)"
        if node.get("clipping"):
            return "nested clipping stack (matte source is itself matted)"
        if node.get("is_group"):
            return "base is a group"
        if node.get("adjustment") is not None:
            return "base is an adjustment"
        if comp in self.comp_masks:
            return "comp has distributed group masks"
        effects = node.get("effects") or []
        if (self.styles and effects and (node.get("effects_meta") or {}).get(
                "master_switch") is not False):
            return "base layer styles (AE renders styles after mattes)"
        if not self._emit_ref_ok(node):
            return "base has no pixels"
        for c in clipped:
            m = c.get("mask") or {}
            if m.get("has_pixel_mask") and not m.get("disabled"):
                return "clipped %s already has a track matte" % c.get("id")
            if c.get("is_group"):
                return "clipped %s is a group" % c.get("id")
            if c.get("adjustment") is not None:
                return "clipped %s is an adjustment" % c.get("id")
            ce = c.get("effects") or []
            if (self.styles and ce and (c.get("effects_meta") or {}).get(
                    "master_switch") is not False):
                return "clipped %s layer styles" % c.get("id")
            if not self._emit_ref_ok(c):
                return "clipped %s has no pixels" % c.get("id")
        return None

    def _emit_ref_ok(self, node: Dict[str, Any]) -> bool:
        """True when emit_layer would actually produce a layer for this node."""
        if node.get("is_group") or node.get("adjustment") is not None:
            return True
        so = node.get("smartobject")
        if so and self._asset(so.get("file")):
            return True
        return bool(self._asset((node.get("pixels") or {}).get("file")))

    def _emit_clip_mattes(self, node: Dict[str, Any], clipped: List[Dict[str, Any]],
                          comp: int, depth: int) -> None:
        """Emit base + clipped layers next to each other and link every clipped
        layer to the SAME base layer with a Z row (shared ALPHA matte)."""
        base_ref = self.emit(node, [], comp, depth)
        if base_ref is None:
            self.notes.append("clipping %s: base emitted no layer; stack dropped"
                              % node["name"])
            self.counts["clip_matte_fallbacks"] += 1
            return
        base_row = self.rows[base_ref[0]][base_ref[1] - 1]
        # A masked base already owns a MATTE layer (mask-only footage). Binding
        # the clipped layers to the base would be a matte chain AE ignores, and
        # binding to that mask footage would clip by the mask alone (too wide).
        # E points at a separate outline footage = base alpha x mask.
        kind, outline = "L", ""
        if base_row[11]:
            m = node.get("mask") or {}
            mask_src = self._asset(m.get("file"))
            base_png = self._asset((node.get("pixels") or {}).get("file"))
            if mask_src and base_png:
                try:
                    outline = _effective_outline_png(
                        base_png, mask_src,
                        os.path.join(self.png, "outline_%d.png" % node["id"]))
                except (OSError, ValueError):
                    outline = ""
            kind = "E" if outline else "M"
            if not outline:
                self.notes.append("clipping %s: effective outline unavailable; "
                                  "mask-only outline kept" % node["name"])
        for c in clipped:
            ref = self.emit(c, [], comp, depth, force_no_pt=True)
            if ref is None:
                self.notes.append("clipping %s: layer %s emitted no layer; link skipped"
                                  % (node["name"], c.get("name")))
                continue
            self.clip_bindings.append((comp, ref[1], base_ref[1], kind, outline))
            self.counts["clip_matte_links"] += 1
        self.counts["clip_matte_stacks"] += 1
        self.clip_decisions.append({"id": node["id"], "name": node["name"],
                                   "mode": "matte", "links": len(clipped),
                                   "source": kind, "reason": "shared alpha track matte"})

    def emit(self, node: Dict[str, Any], clipped: List[Dict[str, Any]],
             comp: int, depth: int,
             force_no_pt: bool = False) -> Optional[Tuple[int, int]]:
        effects = node.get("effects") or []
        if (node.get("effects_meta") or {}).get("master_switch") is False or not self.styles:
            effects = []
        m = node.get("mask") or {}
        has_mask = bool(m.get("has_pixel_mask")) and not m.get("disabled")
        if clipped and self.clip_mattes:
            reason = self._clip_matte_reason(node, clipped, comp)
            if reason is None:
                self._emit_clip_mattes(node, clipped, comp, depth)
                return None
            self.counts["clip_matte_fallbacks"] += 1
            self.clip_decisions.append({"id": node["id"], "name": node["name"],
                                       "mode": "isolate", "links": len(clipped),
                                       "reason": reason})
            self.notes.append("clipping %s: isolated precomp kept (%s)"
                              % (node["name"], reason))
        if clipped or (has_mask and effects):
            # wrapper precomp: carries the base's opacity/blend/visibility + its styles,
            # so the styles see the clipping-group / masked result exactly like PS.
            suffix = " \u00b7 \u526a\u8d34\u7ec4" if clipped else " \u00b7 \u8499\u7248"
            wid = self.new_comp(node["name"] + suffix, self.W, self.H, comp, depth + 1)
            if clipped:
                self.comps[wid - 1].append("clip")
            self.counts["clip_comps" if clipped else "mask_wrappers"] += 1
            self.emit_layer(node, wid, depth + 1, inner=True)
            for c in clipped:
                self.emit(c, [], wid, depth + 1)
            ref = self.add_row(comp, node["name"] + suffix, x=self.W / 2.0, y=self.H / 2.0,
                               opacity=node["opacity"],
                               blend=layer_blend_token(node["blend_mode"]),
                               enabled=node["effective_visible"], src=wid, kind="precomp",
                               pt=bool(node.get("clipping")), psd_id=node["id"])
            self.emit_styles(ref, node, effects)
            return ref
        ref = self.emit_layer(node, comp, depth, force_no_pt=force_no_pt)
        if ref is not None:
            self.emit_styles(ref, node, effects)
        return ref

    def emit_layer(self, node: Dict[str, Any], comp: int, depth: int,
                   inner: bool = False,
                   force_no_pt: bool = False) -> Optional[Tuple[int, int]]:
        op = 255 if inner else node["opacity"]
        blend = "BlendMode.NORMAL" if inner else layer_blend_token(node["blend_mode"])
        enabled = True if inner else node["effective_visible"]
        pt = bool(node.get("clipping")) and not inner and not force_no_pt
        matte = ""
        m = node.get("mask") or {}
        if m.get("has_pixel_mask") and not m.get("disabled"):
            src = self._asset(m.get("file"))
            if src:
                matte = _matte_png(src, os.path.join(self.png, "matte_%d.png" % node["id"]))
                self.counts["mattes"] += 1
        fill = int(node.get("fill_opacity", 255))
        if fill < 255 and not node.get("effects"):
            op = int(round(op * fill / 255.0))
        pid = node["id"]
        if node.get("is_group"):
            mode = self.pt_mode(node, inner)
            gid = self.new_comp(node["name"], self.W, self.H, comp, depth + 1)
            if mode == "distribute":
                # the group mask moves INTO the collapsed comp (and into nested collapsed
                # comps); the collapsed layer itself must stay matte-free.
                inherited = list(self.comp_masks.get(comp, []))
                if matte:
                    inherited.append((node["name"] + " \u00b7 \u7ec4\u8499\u7248", matte))
                if inherited:
                    self.comp_masks[gid] = inherited
                    self.counts["group_mask_layers"] += len(inherited)
                matte = ""
                # group opacity goes into every child row; the collapsed layer stays 100%
                f = self.comp_opf.get(comp, 1.0) * float(op) / 255.0
                if f < 1.0:
                    self.comp_opf[gid] = f
                op = 255
            self.walk(node.get("children") or [], gid, depth + 1)
            return self.add_row(comp, node["name"], x=self.W / 2.0, y=self.H / 2.0, opacity=op,
                                blend=blend, enabled=enabled, src=gid, matte=matte,
                                kind="precomp", pt=pt, psd_id=pid,
                                collapse=mode in ("collapse", "distribute"),
                                own_opacity=(mode == "distribute"))
        if node.get("adjustment") is not None:
            # Never set Preserve Underlying Transparency on an AE adjustment layer: with the
            # T switch on, AE renders the adjustment as a no-op (verified: B&C/HS/Invert on
            # such a layer change 0 px). A clipped adjustment needs no T anyway: it lives in
            # the clip-group precomp above its base and these effects do not change alpha.
            ref = self.add_row(comp, node["name"], x=self.W / 2.0, y=self.H / 2.0, opacity=op,
                               blend=blend, enabled=enabled, matte=matte, kind="adjustment",
                               pt=False, psd_id=pid)
            self.emit_adjustment(ref, node)
            return ref
        so = node.get("smartobject")
        if so and self._asset(so.get("file")):
            self.counts["smart_instances"] += 1
            sid, size = self.smart_comp(so, comp, depth)
            tf = smart_transform(so.get("transform_box"), size[0], size[1]) if sid else None
            if sid and tf:
                ref = self.add_row(comp, node["name"], x=tf["cx"], y=tf["cy"], opacity=op,
                                   blend=blend, enabled=enabled, src=sid, matte=matte,
                                   kind="precomp", pt=pt, psd_id=pid,
                                   xf="%s,%s,%s" % (_f(tf["sx"]), _f(tf["sy"]), _f(tf["rot"])))
                self.emit_smart_filters(ref, node, so.get("smart_filters"))
                return ref
            self.notes.append("smart %s: transform not affine or source failed; footage used"
                              % node["name"])
        png = self._asset((node.get("pixels") or {}).get("file")) or ""
        if not png:
            self.notes.append("layer %s (%s) has no pixels; skipped" % (node["name"], node["kind"]))
            return None
        return self.add_row(comp, node["name"], png=png, x=self.W / 2.0, y=self.H / 2.0,
                            opacity=op, blend=blend, enabled=enabled, matte=matte,
                            kind="footage", pt=pt, psd_id=pid)

    # ------------------------------------------------------------ pass-through
    def _style_blend_nonnormal(self, node: Dict[str, Any]) -> bool:
        """Enabled layer-style instance whose blend mode can see the backdrop
        (multiply with black and normal are backdrop-independent)."""
        if (node.get("effects_meta") or {}).get("master_switch") is False:
            return False
        for e in node.get("effects") or []:
            if not e.get("enabled"):
                continue
            bm = str(e.get("blend_mode") or "normal")
            if bm == "normal":
                continue
            rgb = ((e.get("color") or {}).get("rgb") or [255, 255, 255])[:3]
            if bm == "multiply" and not any(float(c) for c in rgb):
                continue
            return True
        return False

    def needs_backdrop(self, group: Dict[str, Any]) -> Optional[str]:
        """Why a pass-through group's content must blend with the layers BELOW the group
        (reason string), or None when isolating it is exact. Only visible children
        count; clipped layers live in an isolated clip-group precomp and are skipped
        (their base's blend mode is checked)."""
        for c in group.get("children") or []:
            if not c.get("effective_visible", True) or c.get("clipping"):
                continue
            bm = str(c.get("blend_mode") or "normal")
            if c.get("is_group"):
                if bm == "pass_through":
                    if c.get("effects") and (c.get("effects_meta") or {}).get(
                            "master_switch") is not False:
                        continue
                    why = self.needs_backdrop(c)
                    if why:
                        return why
                elif bm != "normal":
                    return "group %s blend %s" % (c.get("id"), bm)
                continue
            if c.get("adjustment") is not None:
                if not adjustment_is_identity(c["adjustment"]):
                    return "adjustment %s (%s)" % (c.get("id"), c["adjustment"].get("type"))
                continue
            if bm != "normal":
                return "layer %s blend %s" % (c.get("id"), bm)
            if self.pt_style_blends and self._style_blend_nonnormal(c):
                return "layer %s style blend" % c.get("id")
        return None

    def pt_mode(self, node: Dict[str, Any], inner: bool = False) -> str:
        """isolate | collapse | distribute for a group node (non pass-through groups and
        every group in passthrough="isolate" mode -> isolate)."""
        if node.get("blend_mode") != "pass_through":
            return "isolate"
        mode, why = self.pt_overrides.get(node["id"]), "override"
        if mode is None and self.passthrough != "auto":
            mode, why = self.passthrough, "global"
        if mode is None:
            has_fx = bool(node.get("effects")) and (node.get("effects_meta") or {}).get(
                "master_switch") is not False
            if has_fx:
                mode, why = "isolate", "group has layer styles (AE would isolate it anyway)"
            elif node.get("clipping") or inner:
                mode, why = "isolate", "group is a clipping base/clipped"
            else:
                m0 = node.get("mask") or {}
                masked = bool(m0.get("has_pixel_mask")) and not m0.get("disabled")
                need = self.needs_backdrop(node)
                if need:
                    mode, why = "distribute", "needs backdrop: " + need
                elif int(node.get("opacity", 255)) >= 255 and not masked:
                    # isolate == collapse here; collapse keeps PS pass-through semantics
                    # for later edits and skips one 8-bit precomp pass (W4 A/B s1 #43)
                    mode, why = "distribute", "opacity 100%, no mask: collapse is exact"
                else:
                    mode, why = "isolate", ("only normal content: isolate is exact, "
                                            "distributing opacity/mask would not be")
        self.counts["pt_" + mode] += 1
        m = node.get("mask") or {}
        self.decisions.append({"id": node["id"], "name": node["name"], "mode": mode,
                               "reason": why, "opacity": node.get("opacity"),
                               "mask": bool(m.get("has_pixel_mask")) and not m.get("disabled")})
        return mode

    def smart_comp(self, so: Dict[str, Any], parent: int, depth: int
                   ) -> Tuple[int, Tuple[int, int]]:
        src = self._asset(so.get("file"))
        key = _sha(src)
        if key in self.smart_cache:
            return self.smart_cache[key]
        try:
            layers, size, notes = _smart_assets(src, self.png, key)
        except Exception as exc:  # reported, caller falls back to footage
            self.notes.append("smart source %s failed: %s: %s" % (so.get("filename"),
                                                                  type(exc).__name__, exc))
            self.smart_cache[key] = (0, (0, 0))
            return self.smart_cache[key]
        self.notes.extend("smart %s: %s" % (so.get("filename"), n) for n in notes)
        sid = self.new_comp(str(so.get("filename") or "smart"), size[0], size[1], parent,
                            depth + 1)
        self.counts["smart_comps"] += 1
        # Local PSD ids may repeat across documents. Reserve negative ids
        # for embedded rows and matte filenames. Filters apply to the host.
        def assign_ids(nodes):
            for node in nodes:
                self.embedded_id -= 1
                node["id"] = self.embedded_id
                assign_ids(node.get("children", []))

        assign_ids(layers)
        saved = self.W, self.H, self.include
        try:
            self.W, self.H = size
            self.include = None
            self.walk(layers, sid, depth + 1)
        finally:
            self.W, self.H, self.include = saved
        self.smart_cache[key] = (sid, (int(size[0]), int(size[1])))
        return self.smart_cache[key]

    def emit_smart_filters(self, ref: Tuple[int, int], node: Dict[str, Any],
                           sf: Optional[Dict[str, Any]]) -> None:
        """Smart filters -> AE effects on the nested-comp layer (editable, not baked)."""
        rows = smart_filter_rows(sf, self.filter_order)
        for r in rows["rows"]:
            self.extra.append(("A", ref, r["match"], r["params"], r["enabled"], r["name"]))
            self.counts["smart_filters"] += 1
        for n in rows["notes"]:
            self.notes.append("smart filter %s: %s" % (node["name"], n))

    def emit_adjustment(self, ref: Tuple[int, int], node: Dict[str, Any]) -> None:
        a = node["adjustment"]
        self.counts["adjustments"] += 1
        if a.get("type") == "brightnesscontrast" and a.get("parsed"):
            self.extra.append(("A", ref, "ADBE Brightness & Contrast 2",
                               "1=%s;2=%s;3=%s" % (_f(a["brightness"]), _f(a["contrast"]),
                                                   "1" if a.get("use_legacy") else "0")))
        elif a.get("type") == "huesaturation" and a.get("parsed"):
            mm = a["master"]
            c = a.get("colorization") or {}
            self.extra.append(("A", ref, "ADBE HUE SATURATION",
                               "3=%s;4=%s;5=%s;6=%s;7=%s;8=%s;9=%s" % (
                                   _f(mm["hue"]), _f(mm["saturation"]), _f(mm["lightness"]),
                                   "1" if a.get("colorize") else "0", _f(c.get("hue", 0)),
                                   _f(c.get("saturation", 25)), _f(c.get("lightness", 0)))))
            if any(any(r.get("hsl") or []) for r in a.get("ranges") or []):
                self.notes.append("hue/sat %s: per-range edits NOT mapped" % node["name"])
        else:
            self.notes.append("adjustment %s (%s) not mapped: empty adjustment layer" %
                              (node["name"], a.get("type")))

    def emit_styles(self, ref: Tuple[int, int], node: Dict[str, Any],
                    effects: List[Dict[str, Any]]) -> None:
        if not effects:
            return
        fill = int(node.get("fill_opacity", 255))
        if fill < 255:
            self.extra.append(("F", ref, "fillOpacity=%s" % _f(fill / 2.55)))
        for rec in plan_style_instances(effects, self.order):
            e = rec["effect"]
            label = STYLE_LABEL.get(rec["kind"], rec["kind"])
            copy_name = "%s \u00b7 %s%d" % (node["name"], label, rec["inst"])
            info = {"layer_id": node["id"], "layer": node["name"], "kind": rec["kind"],
                    "inst": rec["inst"], "enabled": rec["enabled"], "host": rec["host"],
                    "rank": rec["rank"], "impl": "layer_style"}
            stack = effect_stack(e) if self.style_impl == "effects" else None
            if stack is not None:
                self.extra.append(("X", ref, rec["kind"], rec["inst"], rec["enabled"],
                                   copy_name, stack["blend"], stack["opacity_factor"],
                                   stack["fx"]))
                info["impl"] = "effects_copy"
                info["host"] = "copy"
                self.counts["fx_copies"] += 1
            else:
                params, notes = style_params(e)
                self.notes.extend("%s/%s%d: %s" % (node["name"], rec["kind"], rec["inst"], n)
                                  for n in notes)
                self.extra.append(("S", ref, rec["kind"], rec["inst"], rec["enabled"],
                                   rec["host"], copy_name if rec["host"] == "copy" else "",
                                   ";".join("%s=%s" % kv for kv in params.items())))
                self.counts["styles_main" if rec["host"] == "main" else "styles_copy"] += 1
            self.instances.append(info)

    def finish(self, reference_png: Optional[str]) -> List[str]:
        index_map: Dict[Tuple[int, int], int] = {}
        lines = ["|".join(c) for c in self.comps]
        for cid in sorted(self.rows):
            r = self.rows[cid]
            n = len(r)
            for k, row in enumerate(reversed(r)):  # collected bottom->top, emit top->bottom
                index_map[(cid, n - k)] = k + 1
                row[2] = str(k + 1)
                lines.append("|".join(row))
        for lm in self.layer_map:
            lm["index"] = index_map[(lm["comp"], lm["prov"])]
        for cid in sorted(self.comp_masks):
            for k, (gname, gpng) in enumerate(self.comp_masks[cid]):
                lines.append("|".join(["G", str(cid), str(k), _q(gname),
                                       _q(gpng.replace("\\", "/"))]))
        for cid, consumer, source, kind, outline in self.clip_bindings:
            row = ["Z", str(cid), str(index_map[(cid, consumer)]),
                   str(index_map[(cid, source)]), kind]
            if kind == "E":
                row.append(_q(outline.replace("\\", "/")))
            lines.append("|".join(row))
        for item in self.extra:
            kind, (cid, prov) = item[0], item[1]
            idx = str(index_map[(cid, prov)])
            if kind == "A":
                parts = ["A", str(cid), idx, _q(item[2]), _q(item[3])]
                if len(item) > 4:
                    parts += ["1" if item[4] else "0", _q(item[5] or "")]
                lines.append("|".join(parts))
            elif kind == "F":
                lines.append("|".join(["F", str(cid), idx, _q(item[2])]))
            elif kind == "S":
                lines.append("|".join(["S", str(cid), idx, item[2], str(item[3]),
                                       "1" if item[4] else "0", item[5], _q(item[6]),
                                       _q(item[7])]))
            elif kind == "X":
                lines.append("|".join(["X", str(cid), idx, item[2], str(item[3]),
                                       "1" if item[4] else "0", _q(item[5]), _q(item[6]),
                                       _f(item[7]), _q(item[8])]))
        if reference_png:
            ref = np.asarray(Image.open(reference_png).convert("RGBA")).copy()
            ref[..., 3] = 255
            out = os.path.join(self.png, "reference.png")
            Image.fromarray(ref, "RGBA").save(out)
            lines.append("R|" + _q(os.path.abspath(out).replace("\\", "/")))
        return lines


def make_plan(scene_path: str, out_dir: str, *, style_impl: str = "layer_style",
              instance_order: str = "first_on_top", styles: bool = True,
              include_ids: Optional[Iterable[int]] = None,
              reference_png: Optional[str] = None,
              root_name: Optional[str] = None,
              passthrough: str = "auto",
              filter_order: str = "stored_first",
              passthrough_overrides: Optional[Dict[int, str]] = None,
              pt_style_blends: bool = False,
              clip_mattes: bool = True) -> Dict[str, Any]:
    """Write out_dir/build_plan.txt (+ png/ assets) from a scene.json; return stats.

    passthrough (PS pass-through groups):
      "auto" (default, W4) decides per group: "isolate" when the group has layer
             styles or is a clipping base/clipped, or when its visible content is only
             normal-blend layers / identity adjustments AND it has opacity < 100% or a
             mask (isolate is exact there, distributing is not); otherwise "distribute"
             (content that must reach the backdrop, or opacity 100% without mask where
             both are exact).
      "isolate"    plain precomp (W3 behaviour).
      "collapse"   Collapse Transformations with the group mask left on the collapsed
                   layer (legacy; AE then isolates masked groups - kept for A/B).
      "distribute" Collapse Transformations; the group mask is pushed down to every
                   layer of the group (G rows) and the group opacity is multiplied into
                   every child row (the collapsed layer stays at 100%: AE ignores a
                   collapsed layer's opacity on nested layers with layer styles and
                   applies it twice to track-matted ones, W4 probe p2).
    passthrough_overrides: {psd_layer_id: mode} for diagnostics (per-group A/B).
    pt_style_blends: also treat non-normal layer-style blend modes as needing the
    backdrop (off by default, see report_W4.md).
    filter_order: smart-filter stacking ("stored_first" = filterFXList[0] applied first).
    clip_mattes: default True. Ordinary PS clipping stacks stay in the original comp
        and become shared AE ALPHA track mattes (Z rows, AE 23.0+ setTrackMatte)
        instead of an extra " · clip group" precomp + Preserve Underlying Transparency.
        Stacks whose fidelity cannot be guaranteed keep the isolated precomp and are
        reported in notes / clip_decisions. False is an internal A/B switch only; no
        user-facing mode is exposed.
    """
    if style_impl not in ("layer_style", "effects"):
        raise ValueError("style_impl must be 'layer_style' or 'effects'")
    if instance_order not in ("first_on_top", "last_on_top"):
        raise ValueError("instance_order must be 'first_on_top' or 'last_on_top'")
    with open(scene_path, encoding="utf-8") as fh:
        scene = json.load(fh)
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    pl = _Planner(scene, os.path.dirname(os.path.abspath(scene_path)), out_dir, style_impl,
                  instance_order, styles,
                  set(include_ids) if include_ids is not None else None)
    if passthrough not in PASSTHROUGH_MODES:
        raise ValueError("passthrough must be one of %s" % (PASSTHROUGH_MODES,))
    pl.passthrough = passthrough
    for k, v in (passthrough_overrides or {}).items():
        if v not in PASSTHROUGH_MODES[1:]:
            raise ValueError("override %s: bad mode %r" % (k, v))
        pl.pt_overrides[int(k)] = v
    pl.pt_style_blends = bool(pt_style_blends)
    pl.clip_mattes = bool(clip_mattes)
    if filter_order not in ("stored_first", "stored_last"):
        raise ValueError("filter_order must be 'stored_first' or 'stored_last'")
    pl.filter_order = filter_order
    src = str(scene.get("source_psd") or "root").replace("\\", "/")
    name = root_name or os.path.splitext(src.split("/")[-1])[0]
    root = pl.new_comp(name, pl.W, pl.H, 0, 0)
    pl.walk(scene["layers"], root, 0)
    lines = pl.finish(reference_png)
    content = "\n".join(lines) + "\n"
    content.encode("ascii")  # fail loudly on non-ASCII
    plan_path = os.path.join(out_dir, "build_plan.txt")
    with open(plan_path, "w", encoding="ascii", newline="\n") as fh:
        fh.write(content)
    stats = {"plan_path": plan_path, "root_comp": name, "comps": len(pl.comps),
             "layers": sum(len(r) for r in pl.rows.values()), "counts": pl.counts,
             "style_impl": style_impl, "instance_order": instance_order,
             "instances": pl.instances, "layer_map": pl.layer_map, "notes": pl.notes,
             "passthrough": passthrough, "passthrough_decisions": pl.decisions,
             "clip_mattes": pl.clip_mattes, "clip_decisions": pl.clip_decisions}
    with open(os.path.join(out_dir, "plan_stats.json"), "w", encoding="utf-8") as fh:
        json.dump(stats, fh, ensure_ascii=False, indent=1)
    return stats