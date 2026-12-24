"""Compare editable point type with the PSD's saved alpha. Never export glyphs.

The alpha is a registration target only. The output is an AE font and native
character tracking, position and scale. All measurements are in document pixels
except the glyph metrics (em) and tracking (1/1000 em).
"""
from __future__ import annotations

from functools import lru_cache
import json
import os
from pathlib import Path
from urllib.parse import quote, unquote

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from psd_tools.constants import Tag


def _installed_files():
    if os.name != "nt":
        return
    import winreg

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                for index in range(winreg.QueryInfoKey(key)[1]):
                    _, name, kind = winreg.EnumValue(key, index)
                    if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                        continue
                    path = Path(os.path.expandvars(name))
                    if not path.is_absolute():
                        path = Path(os.environ["WINDIR"]) / "Fonts" / path
                    if path.suffix.lower() in (".ttf", ".otf") and not path.drive.startswith("\\"):
                        yield path
        except OSError:
            continue


@lru_cache(maxsize=1)
def _font_index():
    from fontTools.ttLib import TTFont
    index = {}
    for path in set(_installed_files()):
        try:
            with TTFont(path, lazy=True) as font:
                name = font["name"].getDebugName(6)
                if name:
                    index[name] = None if name in index else path
        except Exception:
            continue  # An unrelated corrupt or inaccessible system font.
    return index


@lru_cache(maxsize=12)
def _face(name):
    from fontTools.ttLib import TTFont
    path = _font_index().get(name)
    if not path:
        return None
    with TTFont(path, lazy=True) as font:
        if "fvar" in font:
            return None
        chars = frozenset(font.getBestCmap())
    return ImageFont.truetype(str(path), 240), chars


@lru_cache(maxsize=384)
def _glyph(font, ch):
    size = font.size
    advance = font.getlength(ch) / size
    if ch.isspace():
        return advance, None
    tile = Image.new("L", (size * 2, size * 2))
    ImageDraw.Draw(tile).text((size // 4, size), ch, font=font, fill=255, anchor="ls")
    l, t, r, b = tile.getbbox()
    if not l or not t or r == tile.width or b == tile.height:
        raise ValueError("unbounded glyph")
    return advance, ((l - size // 4) / size, (t - size) / size,
                     (r - size // 4) / size, (b - size) / size, tile.crop((l, t, r, b)))


def _metrics(font, text):
    pen, glyphs = 0, []
    for index, ch in enumerate(text):
        advance, glyph = _glyph(font, ch)
        if glyph:
            glyphs.append((index, pen, *glyph))
        pen += advance
    return glyphs


def _ink_error(glyphs, ref, em_x, em_y, x, y):
    """Compare at the original baseline, with no stretching to force a match."""
    height, width = ref.shape
    scale = 5
    canvas = Image.new("L", (width * scale, height * scale))
    outside = 0
    for _, pen, l, t, r, b, tile in glyphs:
        left, top = round((x + (pen + l) * em_x) * scale), round((y + t * em_y) * scale)
        w = max(1, round((r-l) * em_x * scale))
        h = max(1, round((b-t) * em_y * scale))
        if w * h > 1_000_000:
            return 10.0
        ink = tile.resize((w, h), Image.Resampling.LANCZOS)
        canvas.paste(ink, (left, top))
        if left < 0 or top < 0 or left + w > canvas.width or top + h > canvas.height:
            visible = ink.crop((max(0, min(w, -left)), max(0, min(h, -top)),
                                min(w, max(0, canvas.width-left)), min(h, max(0, canvas.height-top))))
            outside += (np.asarray(ink).sum(dtype=float) - np.asarray(visible).sum(dtype=float)) / (255 * scale**2)
    measured = np.asarray(canvas.resize((width, height), Image.Resampling.BOX), "f") / 255
    return float((np.abs(measured - ref).sum() + outside) / max(1, ref.sum()))


def _vertical(glyphs, ref):
    # Align the horizontal ink bands. A single underscore or descender should
    # not dictate the scale of the capital letters on the same line.
    top = min(g[3] for g in glyphs)
    bottom = max(g[5] for g in glyphs)
    field = np.zeros(240, dtype="f")
    for _, _, l, t, r, b, tile in glyphs:
        start = round((t-top) * 240 / (bottom-top))
        end = round((b-top) * 240 / (bottom-top))
        if end > start:
            field[start:end] += np.asarray(tile.resize((1, end-start)), dtype="f")[:, 0] * (r-l)
    height = ref.shape[0]
    center = ref.mean(1)
    size, offset = np.meshgrid(np.arange(.91, 1.175, .015), np.arange(-1.4, 1.31, .15))
    edges = (np.arange(height+1) - offset.reshape(-1, 1)) / (size.reshape(-1, 1) * height)
    estimate = np.diff(np.interp(edges, np.arange(241)/240, np.r_[0, field.cumsum()]), axis=1)
    norms = np.linalg.norm(estimate, axis=1)
    loss = 1 - (estimate @ center) / (norms * np.linalg.norm(center) + 1e-8)
    loss += .05 * (size.ravel()-1)**2 + .0005 * offset.ravel()**2
    best = loss.argmin()
    sy = height / (bottom-top) * size.ravel()[best]
    return float(sy), float(-top * sy + offset.ravel()[best])


def _cost(tile, ref, centers, width, y0, y1):
    """Sample three subpixel phases per glyph and compare local ink."""
    pad = int(width/2) + 3
    height = ref.shape[0]
    if pad > 100 or width <= 0 or y1 <= y0:
        raise ValueError("unsupported glyph size")
    templates = np.empty((centers.size, height, pad*2+1), dtype="f")
    for phase in range(3):
        sx, sy = tile.width / width, tile.height / (y1-y0)
        matrix = (sx, 0, tile.width/2 - (pad + .5 + phase/3)*sx, 0, sy, -y0*sy)
        sample = tile.transform((pad*2+1, height), Image.Transform.AFFINE, matrix, Image.Resampling.BILINEAR)
        templates[np.rint(centers*3).astype(int) % 3 == phase] = np.asarray(sample, "f") / 255
    columns = centers[:, None].astype(int) + np.arange(-pad, pad+1)
    pixels = np.pad(ref, ((0, 0), (pad, pad+1)))[:, columns+pad].transpose(1, 0, 2)
    weights = np.clip(width/2 + .7 - np.abs(columns+.5-centers[:, None]), 0, 1)[:, None, :]
    return (((templates-pixels)**2)*weights).sum((1, 2)) / (max(1, width)*height)


def _register(glyphs, ref, length):
    """Find monotone glyph positions, penalizing overlaps and uneven spacing."""
    left = min(g[1]+g[2] for g in glyphs)
    right = max(g[1]+g[4] for g in glyphs)
    sx = ref.shape[1] / (right-left)
    sy, baseline = _vertical(glyphs, ref)
    steps = np.arange(ref.shape[1]*3+1, dtype="f") / 3
    history = []
    for _, pen, l, t, r, b, tile in glyphs:
        predicted = (pen+(l+r)/2-left)*sx
        width = (r-l)*sx
        centers = steps[np.abs(steps-predicted) < min(24, 3+ref.shape[1]*.048)]
        costs = _cost(tile, ref, centers, width, baseline+t*sy, baseline+b*sy)
        costs += (centers-predicted)**2 * .0003
        back = None
        if not history:
            error = costs + ((centers-width/2)/sx)**2 * 4
        else:
            delta = centers[:, None] - history[-1][0][None, :]
            transition = ((delta-(predicted-previous))/sx)**2 * 1.1
            transition += np.maximum(0, (width+previous_width)*.45-delta)**2 * .6
            transition[delta <= 0] = np.inf
            total = transition + error[None, :]
            back = total.argmin(1)
            error = costs + total.min(1)
        history.append((centers, back))
        previous, previous_width = predicted, width
    index = (error + ((centers+width/2-ref.shape[1])/sx)**2 * 4).argmin()
    if not np.isfinite(error[index]):
        raise ValueError("no valid glyph sequence")
    shifts = []
    for (positions, back), (_, pen, l, _, r, _, _) in zip(reversed(history), reversed(glyphs)):
        shifts.append(float(positions[index]+.5-sx*(pen+(l+r)/2)))
        if back is not None:
            index = back[index]
    shifts.reverse()
    tracking = [0]*length
    for i in range(1, len(glyphs)):
        start = glyphs[i-1][0]
        gap = glyphs[i][0]-start
        amount = round((shifts[i]-shifts[i-1])*1000/sx)
        for k in range(gap):
            tracking[start+k] = round(amount*(k+1)/gap) - round(amount*k/gap)
    return sx, sy, shifts[0], baseline, tracking


def _aligned_error(glyphs, ref, layout):
    sx, sy, dx, dy, tracking = layout
    offsets = np.r_[0, np.cumsum(tracking)] / 1000
    adjusted = [(idx, pen + offsets[idx], *rest) for idx, pen, *rest in glyphs]
    return _ink_error(adjusted, ref, sx, sy, dx, dy)


def _close_match(ranked, original_error):
    return (bool(ranked) and ranked[0][0] < min(.27, .68*original_error)
            and (len(ranked) == 1 or ranked[1][0] - ranked[0][0] > .015))


def _layout(layer, original, candidates, record):
    text = layer.text
    if (not 4 <= len(text) <= 140 or not text.strip() or not 6 <= layer.height <= 2048
            or not 6 <= layer.width <= 2048 or layer.clipping or layer.clip_layers
            or any(not (" " <= ch <= "~" or "\u4e00" <= ch <= "\u9fff" or ch in "。：—")
                   for ch in text)):
        return
    a, b, c, d, tx, ty = layer.transform
    rotated = a == d == 0 and b != 0 and c != 0
    if not rotated and (b or c or not a or d <= 0):
        return
    width, height = (layer.height, layer.width) if rotated else (layer.width, layer.height)
    if not (32 <= width <= 2048 and 6 <= height <= 72):
        return
    styles = [r["StyleSheet"]["StyleSheetData"] for r in layer.engine_dict["StyleRun"]["RunArray"]]
    first = styles[0]
    size, caps = float(first["FontSize"]), int(first.get("FontCaps", 0))
    if caps not in (0, 2):
        return
    for style in styles:
        if (float(style["FontSize"]) != size or int(style.get("FontCaps", 0)) != caps or
                any(bool(style.get(k, False)) for k in ("FauxBold", "FauxItalic", "Tracking",
                                                       "Kerning", "BaselineShift", "StrokeFlag")) or
                any(float(style.get(k, 1)) != 1 for k in ("HorizontalScale", "VerticalScale"))):
            return
    if caps == 2:
        text = text.upper()
    box = layer.tagged_blocks.get_data(Tag.TYPE_TOOL_OBJECT_SETTING).text_data[b"boundingBox"]
    scale_x, scale_y = (abs(b), abs(c)) if rotated else (abs(a), d)
    declared_w = float(box[b"Rght"])-float(box[b"Left"])
    declared_h = float(box[b"Btom"])-float(box[b"Top "])
    w, h = declared_w * scale_x, declared_h * scale_y
    # Tiny anti-aliasing differences must not trigger new layout.
    if (not .6*width <= w <= 1.65*width or not .6*height <= h <= 1.65*height
            or (abs(w-width) < max(5, .1*width) and abs(h-height) < max(1.8, .18*height))):
        return
    record.update(psd_id=layer.layer_id, name=layer.name, declared=original,
                  editable_bounds=[round(w, 3), round(h, 3)], saved_bounds=[width, height],
                  status="retained")
    face = _face(original)
    if not face or not all(ord(ch) in face[1] for ch in text):
        return
    alpha = layer.topil(apply_icc=False).getchannel("A")
    if rotated:
        alpha = alpha.transpose(Image.Transpose.TRANSPOSE)
        if b < 0:
            alpha = alpha.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if c < 0:
            alpha = alpha.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        x = layer.bottom-ty if b < 0 else ty-layer.top
        y = layer.right-tx if c < 0 else tx-layer.left
    else:
        if a < 0:
            alpha = alpha.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        x, y = (layer.right-tx if a < 0 else tx-layer.left), ty-layer.top
    if alpha.getbbox() != (0, 0, width, height):
        return
    ref = np.asarray(alpha, dtype="f") / 255
    em_x, em_y = size*scale_x, size*scale_y
    glyphs = _metrics(face[0], text)
    if len(glyphs) < 4 or max(em_x, em_y) > 128:
        return
    original_error = _ink_error(glyphs, ref, em_x, em_y, x, y)
    record["declared_ink_error"] = round(original_error, 4)
    if original_error < .4:
        return
    # First test the unmodified point size, direction and baseline.
    ranked = []
    for name in candidates:
        alt = _face(name)
        if name == original or not alt or not all(ord(ch) in alt[1] for ch in text):
            continue
        alternative = _metrics(alt[0], text)
        score = _ink_error(alternative, ref, em_x, em_y, x, y)
        ranked.append((score, name))
    ranked.sort()
    if ranked:
        record.update(nearest=ranked[0][1], nearest_ink_error=round(ranked[0][0], 4))
    if (ranked and ranked[0][0] < min(.32, .42*original_error)
            and (len(ranked) == 1 or ranked[1][0] - ranked[0][0] > .06)):
        chosen, method = ranked[0][1], "natural"
        sx, sy, px, py, tracking = em_x, em_y, tx, ty, []
    elif not rotated:
        chosen, method = original, "spacing"
        layout = _register(glyphs, ref, len(text))
        error = _aligned_error(glyphs, ref, layout)
        record["aligned_declared_error"] = round(error, 4)
        # On long lines a fraction of a pixel per advance can swamp differences
        # in the actual outlines. Compare *both* faces after the same alignment.
        if .32 < error < .65 and len(glyphs) >= 10 and ranked and ranked[0][0] < .85:
            fitted = []
            for _, name in ranked:
                alt = _metrics(_face(name)[0], text)
                trial = _register(alt, ref, len(text))
                fitted.append((_aligned_error(alt, ref, trial), name, trial))
            fitted.sort(key=lambda item: item[0])
            score, name, trial = fitted[0]
            record.update(aligned_nearest=name, aligned_nearest_error=round(score, 4))
            if (_close_match(fitted, error) and max(map(abs, trial[4])) <= 100
                    and abs(trial[0]/em_x-1) < .1 and abs(trial[1]/em_y-1) < .1
                    and abs(trial[2]-x) < 1 and abs(trial[3]-y) < 1):
                chosen, method, layout = name, "aligned", trial
        sx, sy, dx, dy, tracking = layout
        if (not .6 <= sx/em_x <= 1.45 or not .6 <= sy/em_y <= 1.45
                or max(map(abs, tracking)) > 260):
            return
        px, py = (layer.right-dx if a < 0 else layer.left+dx), layer.top+dy
    else:
        return
    record.update(proposed=chosen, method=method, status="planned")
    return ["Y", layer.layer_id, quote(chosen, safe=""), method,
            *[round(v, 6) for v in (size, declared_w, sx, sy, px, py)],
            int(caps == 2), ",".join(map(str, tracking)) or "-",
            quote(str(_face(chosen)[0].path), safe="")]


def plan_layouts(nodes, rows, report):
    candidates = []
    try:
        values = json.loads(Path(__file__).with_name("font_candidates.json").read_text("utf8"))
        if isinstance(values, list):
            candidates = [v for v in values if isinstance(v, str) and v][:8]
    except (ValueError, OSError):
        pass
    audit = []
    plans = {r[1]: r for r in rows if r[0] == "N" and r[3] == "type"}
    for node in nodes:
        if node.kind != "type" or node.layer_id not in plans:
            continue
        record = {}
        try:
            row = _layout(node, unquote(plans[node.layer_id][7]), candidates, record)
            if row:
                rows.append(row)
        except Exception as exc:
            # Invalid font tables, unavailable optional dependency, old PSD.
            # A text measurement failure must not discard Adobe's native text.
            if record:
                record["reason"] = type(exc).__name__
        if record:
            audit.append(record)
    report["text_audit"] = audit


def read_layouts(report, actions):
    checks = {str(r["psd_id"]): r for r in report.get("text_audit", [])}
    for line in actions:
        parts = line.split(" ", 5)
        if len(parts) >= 5 and parts[:2] == ["V3", "TYPEFACE"] and parts[2] in checks:
            checks[parts[2]].update(status=parts[3], actual=parts[4])
