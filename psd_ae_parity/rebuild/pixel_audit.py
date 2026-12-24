"""Compare a saved PSD composite with an opaque, full-resolution AE frame.

python -m psd_ae_parity.rebuild.pixel_audit source.psd frame.tif NEW_DIR
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import zlib

import numpy as np
from PIL import Image
from psd_tools import PSDImage
from psd_tools.constants import Resource

from .. import descriptor


def _opaque(image):
    if image.mode not in ("RGB", "RGBA") or (
            image.mode == "RGBA" and image.getchannel("A").getextrema() != (255, 255)):
        raise ValueError("请使用不透明的 RGB 画面。透明画面需先统一背景和预乘方式。")
    return np.asarray(image, dtype=np.uint8)[:, :, :3]


def _frame(path):
    with Image.open(path) as image:
        if image.format not in ("TIFF", "PNG") or getattr(image, "n_frames", 1) != 1:
            raise ValueError("请使用 AE 无损单帧 TIFF 或 PNG。")
        if image.format == "PNG":
            with path.open("rb") as f:
                if f.read(25)[24] != 8 or "transparency" in image.info:
                    raise ValueError("需要 8 位不透明 RGB PNG。")
        else:
            tags = image.tag_v2
            if set(tags[258]) != {8} or tags.get(274, 1) != 1:
                raise ValueError("需要方向正常的 8 位 TIFF。")
            # AE writes untagged RGBX. Pillow exposes RGB and silently drops
            # the fourth sample, even for non-opaque premultiplied renders.
            if tags[277] == 4 and image.mode == "RGB":
                if (tags[259] != 1 or tags.get(284, 1) != 1 or 273 not in tags
                        or sum(tags[279]) != image.width * image.height * 4):
                    raise ValueError("无法校验此 TIFF 的第四通道。请输出 RGB 或无压缩 TIFF。")
                with path.open("rb") as f:
                    for offset, count in zip(tags[273], tags[279]):
                        f.seek(offset)
                        buf = f.read(count)
                        if len(buf) != count or count % 4 or not np.all(np.frombuffer(buf, 'u1')[3::4] == 255):
                            raise ValueError("AE 输出包含透明像素，不能直接忽略预乘的 Alpha。")
        return _opaque(image), image.info.get("icc_profile")


def difference(a, b):
    if a.shape != b.shape or a.ndim != 3 or a.shape[2] != 3:
        raise ValueError("PSD 与 AE 必须为同尺寸 RGB 画面，不能缩放后比较。")
    delta = np.abs(a.astype(np.int16) - b)
    peak = delta.max(axis=2).astype(np.uint8)
    hist = np.bincount(peak.ravel(), minlength=256)
    return peak, dict(mae=float(delta.mean()), peak=int(peak.max()),
                      exact=int(hist[0]), pixels=int(peak.size), histogram=hist.tolist())


def _regions(d):
    """Find clusters of strong errors and independently rank broad weak ones."""
    h, w = d.shape
    block = 12
    def blocks(values):
        return np.add.reduceat(np.add.reduceat(values, np.arange(0, h, block), 0),
                               np.arange(0, w, block), 1)
    hot = blocks(d > 64) > 0
    rects = []
    for y, x in zip(*np.nonzero(hot)):
        if not hot[y, x]:
            continue
        todo = [(int(y), int(x))]
        hot[y, x] = False
        cells = []
        while todo:
            j, i = todo.pop()
            cells.append((j, i))
            for r in range(max(j-1, 0), min(j+2, hot.shape[0])):
                for c in range(max(i-1, 0), min(i+2, hot.shape[1])):
                    if hot[r, c]:
                        hot[r, c] = False
                        todo.append((r, c))
        rows, cols = zip(*cells)
        box = (min(cols)*block, min(rows)*block,
               min(w, (max(cols)+1)*block), min(h, (max(rows)+1)*block))
        if len(cells) > 1:
            rects.append((sum(int((d[j*block:(j+1)*block, i*block:(i+1)*block] > 64).sum())
                              for j, i in cells), box))
    out = [("strong", box) for _, box in sorted(rects, reverse=True)[:12]]
    # Moving 288 x 168 window, with the strongest spikes capped so that
    # widespread, low-contrast pattern/brightness errors are not overlooked.
    sums = np.pad(blocks(np.minimum(d, 32)).astype(np.int64), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    dy, dx = min(hot.shape[0], 14), min(hot.shape[1], 24)
    scores = sums[dy:, dx:] - sums[:-dy, dx:] - sums[dy:, :-dx] + sums[:-dy, :-dx]
    for _ in range(6):
        j, i = map(int, np.unravel_index(scores.argmax(), scores.shape))
        if scores[j, i] == 0:
            break
        out.append(("broad", (i*block, j*block, min(w, (i+dx)*block), min(h, (j+dy)*block))))
        scores[max(0, j-dy+1):j+dy, max(0, i-dx+1):i+dx] = 0
    return out


def _describe(d, box, kind, layers, title=None):
    x, y, r, b = map(int, box)
    if not (0 <= x < r <= d.shape[1] and 0 <= y < b <= d.shape[0]):
        raise ValueError("选区超出画面。")
    patch = d[y:b, x:r]
    weights = (patch > 64) if kind == "strong" else np.minimum(patch, 32)
    total = max(1, int(weights.sum()))
    candidates = []
    for layer in layers:
        left, top, right, bottom = layer.bbox
        x0, y0, x1, y1 = max(left, x), max(top, y), min(right, r), min(bottom, b)
        if x0 >= x1 or y0 >= y1:
            continue
        overlap = int(weights[y0-y:y1-y, x0-x:x1-x].sum()) / total
        if overlap < .05:
            continue
        score = overlap / (1 + layer.width*layer.height/patch.size)**.65
        path, node = [], layer
        while getattr(node, "parent", None) is not None:
            path.append(node.name)
            node = node.parent
        candidates.append((score, dict(name=layer.name, path=" / ".join(reversed(path)),
                                       id=layer.layer_id, kind=layer.kind)))
    hints = [v for _, v in sorted(candidates, key=lambda pair: -pair[0])[:3]]
    return dict(box=[x, y, r, b], kind=kind, title=title or (hints[0]["name"] if hints else f"{x}, {y}"),
                peak=int(patch.max()), gt10=int((patch > 10).sum()),
                gt64=int((patch > 64).sum()), candidates=hints)


def audit(psd, frame, out, focus=()):
    psd, frame, out = map(Path, (psd, frame, out))
    source = PSDImage.open(psd, parse_limits=descriptor.LIMITS)
    if not source.has_preview() or source.depth != 8 or source.color_mode.name != "RGB":
        raise ValueError("需要含 Photoshop 合成预览的 8 位 RGB PSD。请保存兼容性预览。")
    a = _opaque(source.topil(apply_icc=False))
    b, profile = _frame(frame)
    src_profile = source.image_resources.get_data(Resource.ICC_PROFILE)
    if (src_profile or b"") != (profile or b""):
        raise ValueError("嵌入的 ICC 配置不一致。请先用同一色彩配置导出。")
    d, summary = difference(a, b)
    layers = [l for l in source.descendants() if l.kind != "group" and l.is_visible()]
    regions = [_describe(d, box, "focus", layers, name) for name, box in focus]
    regions += [_describe(d, box, kind, layers) for kind, box in _regions(d)]
    def digest(path):
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    data = dict(psd=psd.name, frame=frame.name, width=d.shape[1], height=d.shape[0],
                psd_sha256=digest(psd), frame_sha256=digest(frame), embedded_icc=bool(profile),
                summary=summary, regions=regions)
    # Lossless source samples only. The browser computes the overlay, cursor
    # reading and comparisons locally. No analysis assets enter the AEP.
    html = Path(__file__).with_name("pixel_audit.html").read_text(encoding="utf8")
    for key, pixels in (("PSD", a), ("AE", b)):
        html = html.replace("@@" + key + "@@", base64.b64encode(zlib.compress(pixels.tobytes(), 5)).decode())
    html = html.replace("@@DATA@@", json.dumps(data).replace("<", r"\u003c"))
    out.mkdir(parents=True, exist_ok=False)
    (out / "audit.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    (out / "compare.html").write_text(html, encoding="utf8")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("psd", "frame", "out"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    audit(args.psd, args.frame, args.out)
    print(args.out / "compare.html")
