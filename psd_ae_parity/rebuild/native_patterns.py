"""Decode PSD pattern paint as repeatable, editable vector rectangles.

This path handles compact, single-color RGB tiles with binary transparency.
Coordinates in a tile are in unscaled PSD pixels. The caller applies the
pattern transform, the paint blend and opacity, and the layer's coverage.
"""
from __future__ import annotations

from math import isfinite

import numpy as np
from psd_tools.api.numpy_io import get_pattern
from psd_tools.constants import ColorMode, Tag

from .extract import _blend, _effects_block, _get, _scalar


def _rectangles(tile):
    if tile.ndim != 3 or tile.shape[2] not in (3, 4):
        return None
    rgb = tile[:, :, :3]
    alpha = tile[:, :, 3] if tile.shape[2] == 4 else np.ones(tile.shape[:2])
    if not np.isin(alpha, (0, 1)).all():
        return None
    opaque = alpha == 1
    colors = rgb[opaque]
    if not len(colors) or not np.all(colors == colors[0]):
        return None
    color = np.rint(colors[0] * 255).astype(int).tolist()
    rectangles = []
    previous = {}
    for y, row in enumerate(opaque):
        edges = np.flatnonzero(np.diff(np.pad(row, (1, 1))))
        current = {}
        for start, stop in edges.reshape(-1, 2):
            x, width = int(start), int(stop - start)
            run = (x, width)
            rectangle = previous.get(run)
            if rectangle is None:
                rectangle = [x, y, width, 0, *color, 255]
                rectangles.append(rectangle)
            rectangle[3] += 1
            current[run] = rectangle
        previous = current
    return rectangles


def _paint(layer, desc, kind, index, style_scale):
    reference = _get(desc, "Ptrn")
    pattern_id = _scalar(_get(reference, "Idnt"))
    if not pattern_id:
        return None
    pattern = layer._psd._get_pattern(pattern_id)
    if pattern is None or pattern.image_mode != ColorMode.RGB:
        return None
    top, left, bottom, right = pattern.data.rectangle
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0 or width * height > 16384:
        return None
    tile = get_pattern(pattern)
    rectangles = _rectangles(tile)
    if rectangles is None or len(rectangles) > 128:
        return None

    scale = float(_scalar(_get(desc, "Scl", 100)))
    angle = float(_scalar(_get(desc, "Angl", 0)))
    opacity = float(_scalar(_get(desc, "Opct", 100)))
    phase_desc = _get(desc, "phase")
    phase = [float(_scalar(_get(phase_desc, key, 0))) for key in ("Hrzn", "Vrtc")]
    align = bool(_scalar(_get(desc, "Algn", True)))
    point = layer.tagged_blocks.get_data(Tag.REFERENCE_POINT)
    reference_point = None if point is None else [float(point[0]), float(point[1])]
    origin = (reference_point or list(layer.bbox[:2])) if align else [0, 0]
    anchor = [coordinate + shift for coordinate, shift in zip(origin, phase)]
    if (not all(isfinite(value) for value in [scale, angle, opacity, *anchor])
            or scale <= 0 or not 0 <= opacity <= 100):
        return None
    return {
        "kind": kind, "index": index, "enabled": bool(_scalar(_get(desc, "enab", True))),
        "id": pattern_id, "name": _scalar(_get(reference, "Nm")),
        "repeat": [tile.shape[1], tile.shape[0]], "rectangles": rectangles,
        "scale_pct": scale, "angle": angle, "opacity_pct": opacity,
        "blend_mode": _blend(_get(desc, "Md")) or "normal",
        "phase": phase, "align": align, "reference_point": reference_point,
        "anchor": anchor, "style_scale_pct": style_scale,
    }


def describe_patterns(layer):
    """Return supported pattern fills and overlays; unsupported paints are omitted.

    Index is zero-based among present style instances, matching extract_effects.
    Rectangles are [left, top, width, height, red, green, blue, alpha].
    The reference point and phase are kept separately from the proposed anchor
    so the caller can choose the coordinate rules of its compositor.
    """
    paints = []
    blocks = layer.tagged_blocks
    fill = blocks.get_data(Tag.PATTERN_FILL_SETTING)
    if fill is None:
        vector = blocks.get_data(Tag.VECTOR_STROKE_CONTENT_DATA)
        if getattr(vector, "key", None) == b"PtFl":
            fill = vector
    if fill is not None:
        paint = _paint(layer, fill, "pattern_fill", 0, 100.0)
        if paint is not None:
            paints.append(paint)

    _, styles = _effects_block(layer)
    if styles is None or not bool(_scalar(_get(styles, "masterFXSwitch", True))):
        return paints
    scale = float(_scalar(_get(styles, "Scl", 100)))
    index = 0
    for key, value in styles.items():
        if key not in (b"patternFill", b"patternFillMulti"):
            continue
        descriptors = value if key == b"patternFillMulti" else (value,)
        for desc in descriptors:
            if bool(_scalar(_get(desc, "present", False))):
                paint = _paint(layer, desc, "pattern_overlay", index, scale)
                if paint is not None:
                    paints.append(paint)
                index += 1
    return paints
