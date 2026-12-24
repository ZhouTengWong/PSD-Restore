"""Read a PSD shape layer's vector source for the AE rebuild experiment.

Coordinates are document pixels and each component uses the even-odd rule. Layer-level
opacity, pixel masks, clipping, blend modes, and layer styles are separate from
this source description.
"""
from __future__ import annotations

from math import isfinite

from psd_tools.constants import Tag
from psd_tools.terminology import Unit


_CAPS = {
    b"strokeStyleButtCap": 1,
    b"strokeStyleRoundCap": 2,
    b"strokeStyleSquareCap": 3,
}
_JOINS = {
    b"strokeStyleMiterJoin": 1,
    b"strokeStyleRoundJoin": 2,
    b"strokeStyleBevelJoin": 3,
}


def _number(value, name, minimum=None, maximum=None):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"missing or invalid {name}") from None
    if (not isfinite(number) or (minimum is not None and number < minimum)
            or (maximum is not None and number > maximum)):
        raise ValueError(f"out-of-range {name}")
    return number


def _enabled(style, key):
    field = style.get(key)
    value = getattr(field, "value", field)
    if not isinstance(value, bool):
        raise ValueError(f"missing or invalid {key.decode('ascii')}")
    return value


def _rgb(paint, kind):
    color = paint.get(b"Clr ") if paint is not None else None
    if getattr(color, "classID", None) != b"RGBC":
        raise ValueError(f"{kind} is not a solid RGB color")
    return [_number(color.get(channel), f"{kind} color channel", 0, 255) / 255.0
            for channel in (b"Rd  ", b"Grn ", b"Bl  ")]


def _fill(blocks):
    paint = blocks.get_data(Tag.VECTOR_STROKE_CONTENT_DATA)
    if paint is None:
        if (blocks.get_data(Tag.GRADIENT_FILL_SETTING) is not None
                or blocks.get_data(Tag.PATTERN_FILL_SETTING) is not None):
            raise ValueError("vector fill is not solid")
        paint = blocks.get_data(Tag.SOLID_COLOR_SHEET_SETTING)
        if getattr(paint, "classID", None) not in (b"null", b"SoCo", b"solidColorLayer"):
            raise ValueError("missing solid vector fill")
    elif paint.key != b"SoCo":
        raise ValueError("vector fill is not solid")
    return {"color": _rgb(paint, "fill"), "opacity": 100.0}


def _stroke(style):
    if getattr(style.get(b"strokeStyleLineAlignment"), "enum", None) != b"strokeStyleAlignCenter":
        raise ValueError("vector stroke is not center-aligned")
    if getattr(style.get(b"strokeStyleBlendMode"), "enum", None) not in (b"normal", b"Nrml"):
        raise ValueError("non-normal or missing vector stroke blend mode")
    dashes = style.get(b"strokeStyleLineDashSet")
    if dashes is None or len(dashes) not in (0, 2, 4, 6):
        raise ValueError("unsupported dashed or missing vector stroke data")
    if _enabled(style, b"strokeStyleStrokeAdjust"):
        raise ValueError("vector stroke uses pixel adjustment")

    paint = style.get(b"strokeStyleContent")
    if getattr(paint, "classID", None) != b"solidColorLayer":
        raise ValueError("vector stroke is not solid")
    width_field = style.get(b"strokeStyleLineWidth")
    width = _number(width_field, "stroke width", 0)
    unit = getattr(width_field, "unit", None)
    if unit == Unit.Points:
        resolution = _number(style.get(b"strokeStyleResolution"), "stroke resolution", 0)
        width *= resolution / 72.0
    elif unit != Unit.Pixels:
        raise ValueError("unsupported stroke width unit")
    if width <= 0 or not isfinite(width):
        raise ValueError("out-of-range stroke width")

    opacity_field = style.get(b"strokeStyleOpacity")
    if getattr(opacity_field, "unit", None) != Unit.Percent:
        raise ValueError("unsupported stroke opacity unit")
    cap = _CAPS.get(getattr(style.get(b"strokeStyleLineCapType"), "enum", None))
    join = _JOINS.get(getattr(style.get(b"strokeStyleLineJoinType"), "enum", None))
    if cap is None or join is None:
        raise ValueError("unsupported vector stroke cap or join")
    result = {"color": _rgb(paint, "stroke"), "width": width,
            "opacity": _number(opacity_field, "stroke opacity", 0, 100),
            "join": join, "cap": cap,
            "miter": _number(style.get(b"strokeStyleMiterLimit"), "stroke miter limit", 1)}
    if len(dashes):
        if _number(style.get(b"strokeStyleLineDashOffset", 0), "dash offset"):
            raise ValueError("unsupported dash offset")
        # Photoshop stores dash and gap lengths in multiples of the pen width.
        lengths = [_number(_number(d, "dash") * width, "dash length", 0, 10000)
                   for d in dashes]
        if not all(lengths):
            raise ValueError("zero-length dash")
        result["dashes"] = lengths
    return result


def _point(pair, width, height):
    # PSD stores absolute control points in normalized (y, x) order.
    y, x = pair
    return [_number(x * width, "path x"), _number(y * height, "path y")]


def _geometry(path, width, height, fill, stroke):
    if len(path) < 2:
        raise ValueError("vector path has fewer than two knots")
    closed = path.is_closed()
    # Both renderers close the fill implicitly. Keep the original path open.
    # A simultaneous stroke requires separate open/closed paint geometry.
    if fill is not None and stroke is not None and not closed:
        raise ValueError("open path with fill")

    vertices, in_tangents, out_tangents = [], [], []
    for knot in path:
        anchor = _point(knot.anchor, width, height)
        before = _point(knot.preceding, width, height)
        after = _point(knot.leaving, width, height)
        vertices.append(anchor)
        in_tangents.append([before[0] - anchor[0], before[1] - anchor[1]])
        out_tangents.append([after[0] - anchor[0], after[1] - anchor[1]])
    return {"vertices": vertices, "inTangents": in_tangents,
            "outTangents": out_tangents, "closed": closed}


def _components(paths, width, height, fill, stroke):
    components = []
    for path in paths:
        operation = path.operation
        if operation == -1:
            # Photoshop's merged contours follow their component's lead path.
            if not components:
                raise ValueError("compound path starts with a merged contour")
        elif operation == 1 or (operation == 2 and components and fill is not None):
            components.append({"operation": operation, "paths": []})
        else:
            raise ValueError("unsupported vector Boolean operation")
        components[-1]["paths"].append(_geometry(path, width, height, fill, stroke))
    return components


def describe_shape(layer, width, height) -> dict:
    """Describe editable paths and solid RGB paint, or return a fallback reason.

    A single additive path uses the top-level geometry fields. A compound path
    supplies ordered components with shared paint. Combine (1) adds a component
    to the current outline and Subtract (2) removes its area.
    """
    result = {"supported": False, "reason": "", "vertices": [], "inTangents": [],
              "outTangents": [], "closed": False, "fill": None, "stroke": None}
    try:
        if layer.kind != "shape":
            raise ValueError("layer is not a Photoshop shape")
        width = _number(width, "document width", 1)
        height = _number(height, "document height", 1)
        mask = layer.vector_mask
        if mask is None or mask.disabled or mask.inverted or mask.initial_fill_rule != 0:
            raise ValueError("missing, disabled or inverted vector geometry")
        parameters = getattr(getattr(layer, "mask", None), "parameters", None)
        feather = getattr(parameters, "vector_mask_feather", None) or 0
        if getattr(parameters, "vector_mask_density", None) not in (None, 255):
            raise ValueError("vector path uses density or feather")
        paths = mask.paths
        if not paths:
            raise ValueError("vector mask has no paths")

        blocks = layer.tagged_blocks
        style = blocks.get_data(Tag.VECTOR_STROKE_DATA)
        # Old solid-fill shapes have no vector stroke descriptor at all.
        fill = _fill(blocks) if style is None or _enabled(style, b"fillEnabled") else None
        stroke = _stroke(style) if style is not None and _enabled(style, b"strokeEnabled") else None
        if stroke and stroke.get("dashes") and fill and getattr(layer, "fill_opacity", None) == 0:
            fill["opacity"] = 0.0
        if feather:
            stroke_only = stroke and stroke.get("dashes") and (not fill or not fill["opacity"])
            if not ((stroke_only or (fill and not stroke))
                    and getattr(getattr(layer.mask, "flags", None), "user_mask_from_render", False)
                    and not layer.mask.has_real() and not layer.mask.disabled):
                raise ValueError("unsupported vector feather")
            (stroke if stroke_only else fill)["feather"] = _number(feather, "vector feather", 0, 100)
        if fill is None and stroke is None:
            raise ValueError("vector path has no enabled paint")
        components = _components(paths, width, height, fill, stroke)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        result["reason"] = str(exc)
        return result

    result.update(supported=True, fill=fill, stroke=stroke)
    if len(paths) == 1:
        result.update(components[0]["paths"][0])
    else:
        result["components"] = components
    return result
