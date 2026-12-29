"""Native-first PSD import for the AE panel and command line.

python -m psd_ae_parity.rebuild.enhance input.psd NEW_DIRECTORY [--allow-ae]
The output project links to the original PSD and the adjacent matte assets.
Only mask pixels and separate, unchanged PSD source channels are exported. A fresh folder is required on every invocation.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import re
from pathlib import Path
import uuid
from urllib.parse import quote

from PIL import Image
from psd_tools import PSDImage

from .. import descriptor
from ..ae_headless import AEHeadless
from ..ae_serial import SerialHeadless
from ..config import load_config
from . import extract, plan, mask_audit, text_layout
from .native_shapes import describe_shape
from .native_patterns import describe_patterns


class _TrialHost(AEHeadless):
    """The JSX exits its own host. Never enumerate other processes for cleanup."""

    def cleanup(self, phase="run"):
        return "no external process cleanup"


def _field(value):
    return quote(str(value), safe="")


def _numbers(values):
    return ",".join(format(v, ".10g") for v in values)


def _shape_fields(shape):
    def path(item):
        return [_numbers(v for point in item[key] for v in point)
                for key in ("vertices", "inTangents", "outTangents")] + [str(int(item["closed"]))]

    fill, stroke = shape["fill"], shape["stroke"]
    if shape.get("components"):
        paths = ["~".join([str(c["operation"] if i == 0 else -1), *path(p)])
                 for c in shape["components"] for i, p in enumerate(c["paths"])]
        geometry = ["^".join(paths), "", "", "M"]
    else:
        geometry = path(shape)
    return geometry + [
        _numbers(fill["color"] + [fill["opacity"]] + ([fill["feather"]] if fill.get("feather") else [])) if fill else "",
        _numbers(stroke["color"] + [stroke[k] for k in
                 ("opacity", "width", "join", "cap", "miter")] +
                 ([stroke.get("feather", 0), *stroke["dashes"]] if stroke.get("dashes") else []))
        if stroke else ""]


def _styles(layer, doc):
    data = extract.extract_effects(layer, doc["global_light_angle"], doc["global_light_altitude"])
    effects = data["instances"]
    if data["unknown_keys"] or any(not plan.style_kind(e) for e in effects):
        raise ValueError("unrecognized layer style")
    # Some files store 100.0125% for the nominal 100% UI setting.
    scale = data["scale_pct"]
    if data["master_switch"] is False:
        return []
    if effects and scale is not None and abs(float(scale) - 100) > .05:
        raise ValueError("scaled style group")
    active = Counter(plan.style_kind(e) for e in effects if e.get("enabled"))
    effects = [e for e in effects if e.get("enabled") or plan.style_kind(e) == "dropShadow"
               or not active[plan.style_kind(e)]]
    rows = []
    for rec in plan.plan_style_instances(effects):
        kind = rec["kind"]
        if rec["total"] > 1 and kind != "dropShadow":
            raise ValueError("unsupported multi-instance style " + kind)
        params, notes = plan.style_params(rec["effect"])
        # Never substitute a default gradient, texture, etc. for native content.
        # A native style can be retained unchanged if it is already present.
        rows.append(["S", layer.layer_id, kind, rec["inst"], int(rec["enabled"]),
                     rec["host"], int(bool(notes)),
                     ";".join(k + "=" + v for k, v in params.items())])
    return rows


def _group_adjustment(group, layer):
    """A single clipped, full-strength correction can live on the group itself."""
    if (group.clipping or group.opacity != 255 or group.has_effects() or
            group.mask is not None or group.has_vector_mask() or
            group.blend_mode.name not in ("NORMAL", "PASS_THROUGH")):
        raise ValueError("complex group blending or mask")
    if (len(group.clip_layers) != 1 or not layer.clipping or not layer.visible or
            layer.blend_mode.name != "NORMAL" or layer.opacity != 255 or
            layer.fill_opacity not in (None, 255) or layer.has_effects() or layer.has_vector_mask()):
        raise ValueError("complex adjustment stack")
    mask = layer.mask
    if mask is not None and not (mask.width == mask.height == 0 and
                                 mask.background_color == 255 and not mask.has_real() and
                                 mask.parameters is None and not mask.disabled and
                                 not mask.flags.invert_mask):
        raise ValueError("masked adjustment")
    data = extract.extract_adjustment(layer)
    if not data.get("parsed"):
        raise ValueError("unreadable adjustment")
    if layer.kind == "huesaturation":
        if data.get("colorize") or any(any(r["hsl"]) for r in data["ranges"]):
            raise ValueError("selective or colorized hue adjustment")
        m = data["master"]
        match = "ADBE HUE SATURATION"
        values = {3: m["hue"], 4: m["saturation"], 5: m["lightness"]}
    elif layer.kind == "brightnesscontrast" and not data.get("lab") and not data.get("auto"):
        match = "ADBE Brightness & Contrast 2"
        values = {1: data["brightness"], 2: data["contrast"], 3: int(data["use_legacy"])}
    else:
        raise ValueError("unsupported group adjustment")
    return ["G", layer.layer_id, _field(layer.name), _field(group.name), match,
            ";".join(f"{k}={v}" for k, v in values.items())]


def _pixel_matte(mask, canvas, out, layer_id, *, allow_partial=True, origin=(0, 0)):
    """Keep only the pixel mask, with every gray level stored as PNG alpha."""
    params = mask.parameters
    density = getattr(params, "user_mask_density", None)
    if (mask.disabled or mask.has_real() or mask.flags.invert_mask or
            mask.background_color not in (0, 255) or
            (density is not None and not 0 <= density <= 255) or
            getattr(params, "user_mask_feather", None)):
        raise ValueError("unsupported mask settings")
    left, top, right, bottom = mask.bbox
    alpha = Image.new("L", tuple(canvas), mask.background_color)
    if right > left and bottom > top:
        pixels = mask.topil(real=False)
        if pixels is None or pixels.size != (right - left, bottom - top):
            raise ValueError("unavailable pixel mask data")
        alpha.paste(pixels.convert("L"), (left - origin[0], top - origin[1]))
    if density not in (None, 255):
        # Density controls how much the mask can hide, including outside its bbox.
        alpha = alpha.point([255 - round((255 - v) * density / 255) for v in range(256)])
    if not allow_partial and any(alpha.histogram()[1:255]):
        raise ValueError("group mask cannot be applied separately to each layer")
    matte = Image.new("RGBA", alpha.size, (255, 255, 255, 255))
    matte.putalpha(alpha)
    path = out / ("matte_%d.png" % layer_id)
    matte.save(path)
    return _field(path.as_posix())


def _candidate(layer, doc, out):
    if layer.clipping:
        raise ValueError("clipped layer")
    styles = _styles(layer, doc)
    partial = layer.fill_opacity not in (None, 255)
    if partial and layer.clip_layers and (styles or layer.kind != "shape"):
        raise ValueError("non-default fill on a clipping base")
    row = ["N", layer.layer_id, _field(layer.name), layer.kind,
           int(bool(layer.clip_layers)), ""]
    if layer.kind == "type":
        text = extract.extract_text(layer)
        runs = text.get("runs", [])
        if layer.has_vector_mask():
            raise ValueError("vector-masked text")
        # PSD may split identically formatted text into separate ranges.
        # AE converts the original text, preserving the actual ranges.
        if (not runs or any(r.get("font") != runs[0].get("font") for r in runs) or
                not runs[0].get("font") or not text.get("text")):
            raise ValueError("unverified text runs")
        if layer.mask is not None:
            row[5] = _pixel_matte(layer.mask, doc["canvas"], out, layer.layer_id)
        row.extend([_field(text["text"]), _field(runs[0]["font"])])
        if partial:
            row.extend(["", "", "", "", layer.fill_opacity, layer.opacity])
    else:
        shape = describe_shape(layer, *doc["canvas"])
        if not shape["supported"]:
            raise ValueError(shape["reason"])
        row.extend(_shape_fields(shape))
        dashed = (shape["stroke"] or {}).get("dashes")
        if dashed and partial and not styles:
            # Zero Fill suppresses the face but not the vector stroke.
            if layer.fill_opacity != 0:
                raise ValueError("unverified partial fill with dashed stroke")
        elif partial:
            row.extend([layer.fill_opacity, layer.opacity])
        # A rendered vector cache (-2) is not a second, independent mask.
        cached = (layer.mask is not None and layer.has_vector_mask() and
                  getattr(layer.mask.flags, "user_mask_from_render", False) and
                  not layer.mask.has_real() and not layer.mask.disabled)
        if layer.mask is not None and not cached:
            mask = layer.mask
            if mask.has_real() or mask.disabled:
                raise ValueError("combined or disabled mask")
            if len(styles) == 1 and styles[0][2] == "patternFill":
                # Replacing this PSD source can discard AE's opaque pattern tile.
                # Plan a source-sized Set Matte instead, only for a pure solid.
                row[5] = "native"
                fill = shape.get("fill")
                if (fill and not shape.get("stroke") and fill.get("opacity") == 100
                        and not fill.get("feather") and not mask.flags.user_mask_from_render
                        and not layer.clip_layers and styles[0][4]):
                    w, h = doc["canvas"]
                    left, top, right, bottom = mask.bbox
                    width, height = max(w, right), max(h, bottom)
                    if min(left, top) >= 0 and width * height <= 64_000_000 and max(width, height) <= 30000:
                        try:
                            path = _pixel_matte(mask, (width, height), out, layer.layer_id)
                        except (ValueError, OSError, TypeError, AttributeError):
                            pass  # Preserve Adobe's original masked pattern.
                        else:
                            return [row, *styles, ["J", layer.layer_id, path, width, height]]
            else:
                row[5] = _pixel_matte(mask, doc["canvas"], out, layer.layer_id)
    return [row, *styles]


def _address(layer):
    """Walk the same-named siblings top to bottom, including repeated groups."""
    parts = []
    while getattr(layer, "parent", None) is not None:
        siblings = [n for n in reversed(list(layer.parent)) if n.name == layer.name]
        index = next((i for i, n in enumerate(siblings) if n is layer), None)
        if index is None:
            raise ValueError("unresolved sibling")
        parts.append(f"{index},{len(siblings)},{_field(layer.name)}")
        layer = layer.parent
    if not parts:
        raise ValueError("no layer address")
    return list(reversed(parts))


def _tile(layer):
    paints = [p for p in describe_patterns(layer) if p["enabled"]]
    if len(paints) != 1:
        return None
    p = paints[0]
    if (p["angle"] or p["kind"] != "pattern_overlay" or p["blend_mode"] != "colorDodge" or
            len(p["rectangles"]) != 1 or p["rectangles"][0][4:] != [255]*4 or
            p["repeat"][0] != p["repeat"][1] or not p["align"]):
        return None
    scale = p["scale_pct"] / 100
    pitch = p["repeat"][0] * scale
    if not 2 <= pitch <= 48:
        return None
    # Choose a whole-pixel repeat unit so tile seams cannot drift.
    copies = next((n for n in range(4, 101) if pitch*n >= 96 and
                   abs(pitch*n-round(pitch*n)) < 1e-5), None)
    if copies is None:
        return None
    return _numbers([pitch, copies, *p["anchor"], p["opacity_pct"],
                     *(v * scale for v in p["rectangles"][0][:4])])


def _clipped_patterns(nodes, doc, ids):
    # Names are only labels: several PSD layers may share one (copies outside
    # the clipping group). The layer id is the identity, and the trailing
    # address lets the builder find the host group without searching by name.
    for base in nodes:
        if base.kind != "group" or len(base.clip_layers) != 1 or ids[base.layer_id] != 1:
            continue
        top = base.clip_layers[0]
        if (top.kind != "shape" or not top.visible or top.mask or top.opacity != 255 or
                top.fill_opacity != 255 or top.blend_mode.name != "NORMAL" or ids[top.layer_id] != 1):
            continue
        tile = _tile(top)
        shape = describe_shape(top, *doc["canvas"])
        if tile and shape["supported"] and shape["fill"]:
            try:
                address = _address(base)
            except (ValueError, AttributeError):
                continue
            yield ["T", top.layer_id, _field(top.name), "shape", _field(base.name), "",
                   *_shape_fields(shape), tile, *address]


def _pass_through_mask(group, canvas, out):
    """Recover a lost user mask without rasterizing any group content."""
    if (group.blend_mode.name not in ("NORMAL", "PASS_THROUGH") or group.mask is None or
            group.fill_opacity not in (None, 255) or
            group.has_vector_mask() or group.clipping or group.clip_layers or
            group.has_effects() or not group.layer_id or group.layer_id < 0):
        return None
    try:
        address = _address(group)
        matte = _pixel_matte(group.mask, canvas, out, group.layer_id)
    except (ValueError, TypeError, AttributeError, OSError):
        return None
    return ["M", group.layer_id, _field(group.name), matte, group.opacity, *address]


def _group_fill(group, canvas, out):
    """Fill modulates the source RGB before Color Dodge, not its final alpha."""
    if (group.kind != "group" or group.fill_opacity in (None, 255) or
            group.opacity != 255 or group.has_effects() or group.has_vector_mask() or
            group.clipping or group.clip_layers):
        return None
    mode = group.blend_mode.name
    if mode == "COLOR_DODGE" and group.mask is None:
        return ["U", group.layer_id, group.fill_opacity, "", *_address(group)]
    if (mode == "PASS_THROUGH" and group.mask is not None and
            all(l.kind in ("type", "shape") and not l.clipping and
                l.blend_mode.name in ("NORMAL", "COLOR_DODGE") for l in group)):
        try:
            matte = _pixel_matte(group.mask, canvas, out, group.layer_id, allow_partial=False)
        except (ValueError, TypeError, AttributeError, OSError):
            return None
        return ["U", group.layer_id, group.fill_opacity, matte, *_address(group)]
    return None


def _host_styles(layer, doc):
    """Restore styles even when the source is kept as a group or footage."""
    if (layer.layer_id <= 0 or layer.clipping or layer.clip_layers or
            layer.mask is not None or not layer.has_effects()):
        return []
    styles = _styles(layer, doc)
    if not styles or any(r[6] for r in styles):
        return []
    if any(r[5] == "copy" for r in styles) and layer.has_vector_mask():
        return []
    fill = layer.fill_opacity if layer.fill_opacity is not None else 255
    return [["H", layer.layer_id, layer.kind, fill, layer.opacity, *_address(layer)], *styles]


def _subpixel_overlay(layer):
    """Average a single-color tile only when both repeat periods are subpixel."""
    paints = [p for p in describe_patterns(layer) if p["enabled"]]
    if len(paints) != 1:
        return None
    p = paints[0]
    width, height = p["repeat"]
    if (p["kind"] != "pattern_overlay" or p["blend_mode"] != "overlay" or
            not p["rectangles"] or p["style_scale_pct"] != 100 or
            max(width, height) * p["scale_pct"] >= 100):
        return None
    # _rectangles returns disjoint runs of one RGB ink with binary coverage.
    area = sum(r[2] * r[3] for r in p["rectangles"])
    rgb = [value / 255 for value in p["rectangles"][0][4:7]]
    return _numbers([*rgb, p["opacity_pct"] * area / (width * height)])


def _stripe_pattern(layer):
    """A strip spanning the tile width is invariant along its local X axis."""
    paints = [p for p in describe_patterns(layer) if p["enabled"]]
    if len(paints) != 1:
        return None
    p = paints[0]
    if (p["kind"] != "pattern_overlay" or p["blend_mode"] != "colorDodge" or
            not p["align"] or not p["rectangles"] or p["style_scale_pct"] != 100):
        return None
    scale = p["scale_pct"] / 100
    pitch = p["repeat"][1] * scale
    if not 2 <= pitch <= 256 or len(p["rectangles"]) > 16:
        return None
    bands = []
    for x, y, width, height, *color in p["rectangles"]:
        if x or width != p["repeat"][0] or color != [255]*4:
            return None
        bands.extend([y*scale, height*scale])
    return ["R", layer.layer_id, _numbers([pitch, -p["angle"], *p["anchor"], p["opacity_pct"], *bands])]


def _separate_masks(source, nodes, ids, rows, out, report):
    # AE embeds user coverage in imported footage. Feeding that footage into
    # another matte would square the opacity of translucent edges.
    from .mask_sources import write_sources

    selected, pending = [], []
    dest = out / "mask_sources.psd"
    for node in nodes:
        if (node.kind not in ("pixel", "smartobject") or node.mask is None
                or not node.layer_id or node.layer_id < 0 or ids[node.layer_id] != 1):
            continue
        try:
            if (node.clipping or node.clip_layers or node.has_effects() or node.has_vector_mask()
                    or not node.has_pixels()
                    or node.width <= 0 or node.height <= 0 or max(node.width, node.height) > 30000
                    or node.width * node.height > 64_000_000 or node.mask.disabled
                    or node.mask.flags.user_mask_from_render or node.mask.has_real()
                    or node.mask.bbox == (0, 0, 0, 0)):
                continue
            address = _address(node)
            matte = _pixel_matte(node.mask, (node.width, node.height), out, node.layer_id,
                                  origin=(node.left, node.top))
            pending.append(["L", node.layer_id, node.kind, matte, _field(dest.as_posix()),
                            node.left, node.top, node.width, node.height, *address])
            selected.append(node)
        except (AttributeError, ValueError, TypeError, OSError):
            continue
    if not selected:
        return
    try:
        write_sources(source, selected, dest)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, OverflowError) as exc:
        report["mask_source_warning"] = str(exc)
        return
    report["mask_sources"] = [node.layer_id for node in selected]
    rows.extend(pending)


def prepare(psd, out):
    """Read source geometry/metadata only. AE keeps all unmatched objects intact."""
    source = PSDImage.open(psd, parse_limits=descriptor.LIMITS)
    if source.depth not in (8, 16) or source.color_mode.name != "RGB":
        raise ValueError("V3 支持 RGB 颜色、8 位或 16 位通道的分层 PSD。")
    doc = extract.extract_document(source, str(out))
    nodes = list(source.descendants())
    names = Counter(node.name for node in nodes)
    ids = Counter(node.layer_id for node in nodes)
    rows = [["V3", *doc["canvas"]]]
    report = {"source": str(psd), "candidates": [], "retained": []}
    if source.depth == 16:
        report.update(source_depth=16, requested_bpc=16, precision_mode="native_with_8bit_mattes")
    tiles = {r[1]: r for r in _clipped_patterns(nodes, doc, ids)}
    groups = {id(clip): group for group in nodes if group.kind == "group"
              for clip in group.clip_layers if clip.kind in ("huesaturation", "brightnesscontrast")}
    for node in nodes:
        if node.kind == "group" and ids[node.layer_id] == 1:
            correction = (_pass_through_mask(node, doc["canvas"], out)
                          or _group_fill(node, doc["canvas"], out))
            if correction:
                rows.append(correction)
        group = groups.get(id(node))
        if node.kind not in ("shape", "type") and group is None:
            if node.kind in ("group", "pixel", "smartobject") and ids[node.layer_id] == 1:
                try:
                    rows.extend(_host_styles(node, doc))
                except (ValueError, TypeError, AttributeError, KeyError, OSError) as exc:
                    report["retained"].append({"id": node.layer_id, "kind": node.kind,
                                               "name": node.name, "reason": str(exc)})
            continue
        info = {"id": node.layer_id, "kind": node.kind, "name": node.name}
        try:
            if node.layer_id <= 0 or ids[node.layer_id] != 1:
                raise ValueError("ambiguous layer identity")
            if names[node.name] != 1:
                rows.append(["D", node.layer_id, *_address(node)])
            # The native importer can keep the vector mask but lose Fill.
            # This correction also applies to otherwise unsupported geometry.
            if (node.kind in ("shape", "type") and node.fill_opacity not in (None, 255)
                    and not node.clipping and not node.clip_layers and node.has_effects()):
                rows.append(["B", node.layer_id, _field(node.name), node.fill_opacity,
                             node.opacity, int(node.has_effects())])
            if node.layer_id in tiles:
                part = [tiles[node.layer_id]]
            elif group is not None:
                if names[group.name] != 1:
                    raise ValueError("ambiguous group name")
                part = [_group_adjustment(group, node)]
            else:
                part = _candidate(node, doc, out)
                if (node.kind == "shape" and not part[0][5] and not node.clip_layers and
                        any(r[2] == "patternFill" and r[4] for r in part[1:])):
                    stripe = _stripe_pattern(node)
                    if stripe:
                        part.append(stripe)
                    elif len(part) > 2 and not any(r[2] == "solidFill" for r in part[1:]):
                        overlay = _subpixel_overlay(node)
                        if overlay:
                            next(r for r in part[1:] if r[2] == "patternFill" and r[4]).append(overlay)
                parent = getattr(node, "parent", None)
                if node.kind == "type" and not part[0][5] and getattr(node, "bbox", None):
                    # Use the saved text ink rectangle, not the bounds of its
                    # parent or a rectangle enlarged by AE layer styles.
                    dodge = (len(part) == 1 and getattr(parent, "kind", None) == "group"
                             and parent.blend_mode.name == "COLOR_DODGE"
                             and parent.fill_opacity not in (None, 255))
                    # A group matte can reveal only fragments of mirrored
                    # text. Re-fitting its ink box would move the glyphs
                    # independently of the distributed matte.
                    if dodge or (node.width >= 40 and node.height >= 8
                                 and getattr(parent, "mask", None) is None
                                 and not node.clip_layers and not node.has_vector_mask()):
                        part.append(["Q", node.layer_id, *node.bbox, "dodge" if dodge else "point"])
        except (ValueError, TypeError, AttributeError, KeyError, OSError) as exc:
            report["retained"].append(dict(info, reason=str(exc)))
            if node.kind in ("shape", "type") and ids[node.layer_id] == 1:
                try:
                    rows.extend(_host_styles(node, doc))
                except (ValueError, TypeError, AttributeError, KeyError, OSError):
                    pass  # The unmodified Adobe layer remains in place.
            continue
        rows.extend(part)
        report["candidates"].append(info)
    _separate_masks(source, nodes, ids, rows, out, report)
    text_layout.plan_layouts(nodes, rows, report)
    report["mask_audit"] = mask_audit.plan_masks(nodes, ids, rows, _address)
    path = out / "native_plan.txt"
    path.write_text("".join("|".join(map(str, row)) + "\n" for row in rows), encoding="ascii")
    return report


def _source_version(path):
    """Planning and AE import open the PSD separately. Reject mixed revisions."""
    st = path.stat()
    return st.st_ino, st.st_size, st.st_mtime_ns


def _check_source(path, version):
    try:
        if _source_version(path) == version:
            return
    except OSError:
        pass
    raise RuntimeError("转换期间源 PSD 已更改或无法读取。请等保存完成，再点「开始转换」。")


def _label_counts(lines):
    for line in reversed(lines):
        match = re.fullmatch(r"LABELS comps=(\d+) groups=(\d+) layers=(\d+) skipped=(\d+) reused=(\d+)",
                             line.partition(" | ")[2])
        if match:
            return dict(zip(("comps", "groups", "layers", "skipped", "reused"), map(int, match.groups())))
    return None


def _placement_counts(actions):
    # EDIT marks a successful conversion in the staging comp. Only DIRECT
    # confirms the final placement. Clipped patterns have their own body.
    counts = Counter()
    for action in actions:
        parts = action.split(" ", 4)
        if len(parts) >= 4 and parts[:2] == ["V3", "DIRECT"]:
            counts[parts[3]] += 1
        elif action.startswith(("V3 WRAP ", "V3 CLIP ")):
            counts["wrapped"] += 1
        elif action.startswith("V3 PAIR "):
            counts["paired"] += 1
    return {key: counts[key] for key in ("type", "shape", "wrapped", "paired")}


def enhance(psd, out, allow_ae=False, fit_padding=None, *, prepare_ab=False, workspace=None):
    if fit_padding is not None and (type(fit_padding) is not int or not 0 <= fit_padding <= 10000):
        raise ValueError("fit_padding must be an integer in 0..10000")
    psd = Path(psd).resolve(strict=True)
    if psd.suffix.lower() != ".psd":
        raise ValueError("expected a PSD file")
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    version = _source_version(psd)
    assets = workspace / "02_Footage" if workspace else out
    project_dir = workspace / "01_Project" if workspace else out
    reports = workspace / "04_Reports" if workspace else out
    report = prepare(psd, assets)
    _check_source(psd, version)
    report["fit_padding"] = fit_padding
    report["status"] = "plan_only"
    if allow_ae:
        aep, log = project_dir / (psd.stem + "_V3.aep"), reports / "build.log"
        head = SerialHeadless(_TrialHost(load_config(), uuid.uuid4().hex[:12]))
        def build(extra):
            return head.run("psd2ae_build.jsx", {
                **extra,
                **({"BPC": 16} if report.get("source_depth") == 16 else {}),
                "MODE": "NATIVE_ENHANCE", "PSD": psd.as_posix(), "AEP_OUT": aep.as_posix(),
                "PLAN_PATH": (assets / "native_plan.txt").as_posix(), "LOG": log.as_posix(),
                "FIT_PADDING": fit_padding,
                "FIT_SCRIPT": _field((Path(__file__).resolve().parents[1] /
                                      "ae_panel/jsx/sync_subcomps.jsx").as_posix()) if fit_padding is not None else None,
            }, "native", str(log))

        try:
            if prepare_ab:
                from .compare import prepare_during_build
                res, report["ab_prepared"] = prepare_during_build(psd, aep, build)
            else:
                res = build({})
        finally:
            head.purge_temp()
        try:
            _check_source(psd, version)
        except RuntimeError as exc:
            # Never expose an AEP with stale layer matches to the import button.
            res = dict(res, done=False, error=str(exc))
            if aep.is_file():
                aep.rename(aep.with_suffix(".aep.invalid"))
        report["host"] = {k: res.get(k) for k in ("done", "returncode", "elapsed_s", "error",
                          "isolation_abort", "gui_unchanged", "missing_pids", "protected_pids")}
        lines = res.get("log_text", "").splitlines()
        report["actions"] = [s.partition(" | ")[2] for s in lines if " | V3 " in s]
        mask_audit.apply_audit(report.get("mask_audit", []), report["actions"])
        text_layout.read_layouts(report, report["actions"])
        report["placement"] = _placement_counts(report["actions"])
        labels = _label_counts(lines)
        if labels:
            report["labels"] = labels
        if fit_padding is not None:
            for action in report["actions"]:
                if action.startswith("V3 SIZE OK|"):
                    counts = dict(v.split("=", 1) for v in action.split("|")[1:])
                    report["fit"] = {k: int(counts[v]) for k, v in
                                     (("changed", "crop"), ("unchanged", "same"), ("skipped", "skipped"))}
                    report["fit"]["tiles"] = int(counts.get("tiles", 0))
        ok = (res.get("done") and not res.get("isolation_abort") and res.get("gui_unchanged") and
              res.get("returncode") == 0 and aep.exists() and not res.get("missing_pids"))
        ok = ok and (fit_padding is None or "fit" in report)
        if report.get("requested_bpc") == 16:
            from .bpc import verify_depth
            ok = verify_depth(report, lines) and ok
            if "project_bpc" not in report and not report["host"].get("error"):
                report["host"]["error"] = "未确认 AE 工程位深为 16 位"
        report["status"] = "saved" if ok else "failed"
        if ok:
            report["project"] = str(aep)
            report["source_stamp"] = list(version[1:])
    (reports / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("psd", type=Path)
    parser.add_argument("new_directory", type=Path)
    parser.add_argument("--allow-ae", action="store_true")
    parser.add_argument("--fit-padding", type=int, help="Fit subcomps with 0..10000 px on each side")
    parser.add_argument("--prepare-ab", action="store_true")
    args = parser.parse_args()
    result = enhance(args.psd, args.new_directory, args.allow_ae, args.fit_padding, prepare_ab=args.prepare_ab)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result["status"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
