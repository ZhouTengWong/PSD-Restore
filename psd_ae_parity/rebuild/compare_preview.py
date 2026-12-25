"""Generate a compact visual comparison from the saved PSD and one AE frame."""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance
from psd_tools import PSDImage
from psd_tools.constants import Resource

from .. import descriptor


THRESHOLD = 24
MAX_PREVIEW_SIDE = 960
_LOSSLESS_TIFF = {1, 5, 8, 32773, 32946}


def _rgba_strips(path, tags, size):
    """Read the fourth sample without letting Pillow discard or unpremultiply it."""
    width, height = size
    offsets, sizes = tags.get(273, ()), tags.get(279, ())
    row_bytes = width * 4
    strip_bytes = row_bytes * tags.get(278, height)
    if (tags.get(259, 1) != 1 or tags.get(284, 1) != 1 or not offsets or
            len(offsets) != len(sizes) or sum(sizes) != height * row_bytes or
            any(size != strip_bytes for size in sizes[:-1]) or
            not 0 < sizes[-1] <= strip_bytes or sizes[-1] % row_bytes):
        raise ValueError("无法读取 TIFF 的原始 Alpha 通道。请导出无压缩 TIFF。")
    raw = bytearray(height * row_bytes)
    view = memoryview(raw)
    with path.open("rb") as handle:
        start = 0
        for offset, size in zip(offsets, sizes):
            handle.seek(offset)
            if handle.readinto(view[start:start + size]) != size:
                raise ValueError("AE TIFF 不完整，请重新渲染。")
            start += size
    return np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 4)


def _frame(path, alpha_mode=None):
    with Image.open(path) as image:
        if image.format != "TIFF" or image.n_frames != 1:
            raise ValueError("请使用 AE 的无损单帧 TIFF。")
        tags = image.tag_v2
        samples = tags.get(277, 3)
        if (samples not in (3, 4) or tags.get(258) != (8,) * samples or
                tags.get(262) != 2 or tags.get(274, 1) != 1 or
                tags.get(259, 1) not in _LOSSLESS_TIFF or
                set(tags.get(339, (1,))) != {1}):
            raise ValueError("请使用方向正常、无损的 8 位 RGB 或 RGBA TIFF。")
        profile = image.info.get("icc_profile")
        if samples == 3 and image.mode == "RGB":
            return np.asarray(image), profile, False
        extra = tags.get(338, ())
        if samples == 4 and extra == (2,) and image.mode == "RGBA":
            return np.asarray(image), profile, False
        if samples == 4 and extra in ((), (0,), (1,)):
            pixels = _rgba_strips(path, tags, image.size)
            alpha = pixels[..., 3:4]
            if int(alpha.min()) == 255:
                return pixels[..., :3], profile, False
            # AE may write ExtraSamples=0 even though the output module
            # specifies the exact alpha convention. Only trust this run's
            # module readback supplied by our isolated renderer.
            if extra != (1,) and alpha_mode == "Straight (Unmatted)":
                return pixels, profile, False
            associated = extra == (1,) or alpha_mode == "Premultiplied (Matted)"
            if not associated or np.any(pixels[..., :3] > alpha):
                raise ValueError("无法确认 AE TIFF 的透明像素采用何种 Alpha。请导出带明确 Alpha 标记的 TIFF。")
            return pixels, profile, True
        raise ValueError("无法识别 AE TIFF 的色彩或 Alpha 通道。")


def _difference(psd, ae, ae_associated):
    """Use the largest visible difference over black and white backgrounds."""
    height, width = psd.shape[:2]
    if ae.shape[:2] != (height, width):
        raise ValueError("PSD 与 AE 画面尺寸必须一致。")
    psd_has_alpha = psd.shape[2] == 4
    ae_has_alpha = ae.shape[2] == 4
    peak = np.empty((height, width), dtype=np.uint8)
    # Accumulate one channel at a time to avoid reducing a full RGB array.
    # Row bands bound the scratch space for exact alpha arithmetic.
    for row in range(0, height, 128):
        a, b = psd[row:row + 128], ae[row:row + 128]
        if not psd_has_alpha and not ae_has_alpha:
            result = np.zeros(a.shape[:2], dtype=np.int16)
            for channel in range(3):
                delta = np.subtract(a[..., channel], b[..., channel], dtype=np.int16)
                np.abs(delta, out=delta)
                np.maximum(result, delta, out=result)
        else:
            a_alpha = a[..., 3].astype(np.int32) if psd_has_alpha else 255
            b_alpha = b[..., 3].astype(np.int32) if ae_has_alpha else 255
            b_scale = 255 if ae_associated else b_alpha
            white_bias = 255 * (b_alpha - a_alpha)
            visible = np.zeros(a.shape[:2], dtype=np.int32)
            for channel in range(3):
                black = np.multiply(a[..., channel], a_alpha, dtype=np.int32)
                black -= np.multiply(b[..., channel], b_scale, dtype=np.int32)
                white = black + white_bias
                np.abs(black, out=black)
                np.abs(white, out=white)
                np.maximum(visible, black, out=visible)
                np.maximum(visible, white, out=visible)
            result = (visible + 254) // 255
        peak[row:row + 128] = result
    return peak


def _regions(peak):
    """Rank distinct windows by the amount and intensity of obvious difference."""
    height, width = peak.shape
    step = 12
    weights = np.where(peak > THRESHOLD, peak, 0)
    blocks = np.add.reduceat(np.add.reduceat(weights, np.arange(0, height, step), axis=0),
                             np.arange(0, width, step), axis=1)
    sums = np.pad(blocks.astype(np.int64), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    ny, nx = min(20, blocks.shape[0]), min(30, blocks.shape[1])
    scores = sums[ny:, nx:] - sums[:-ny, nx:] - sums[ny:, :-nx] + sums[:-ny, :-nx]
    regions = []
    for _ in range(5):
        j, i = map(int, np.unravel_index(scores.argmax(), scores.shape))
        if scores[j, i] == 0:
            break
        x, y = i * step, j * step
        w, h = min(nx * step, width - x), min(ny * step, height - y)
        regions.append(dict(x=x, y=y, w=w, h=h,
                            changed=int(np.count_nonzero(peak[y:y + h, x:x + w] > THRESHOLD))))
        scores[max(0, j - ny + 1):j + ny, max(0, i - nx + 1):i + nx] = 0
    return regions


def _display(pixels, associated=False):
    if pixels.shape[2] == 3:
        return Image.fromarray(pixels)
    if associated:
        # Show the same neutral background without quantizing an unpremultiply.
        tint = ((255 - pixels[..., 3:4].astype(np.uint16)) * 64 + 127) // 255
        return Image.fromarray((pixels[..., :3] + tint).astype(np.uint8))
    image = Image.fromarray(pixels)
    background = Image.new("RGB", image.size, (64, 64, 64))
    background.paste(image, mask=image.getchannel("A"))
    return background


def _overview(ae, peak):
    width, height = ae.size
    if peak.shape != (height, width):
        # Keep strokes visible even when only a single source pixel in a cell differs.
        y = np.arange(height) * peak.shape[0] // height
        x = np.arange(width) * peak.shape[1] // width
        peak = np.maximum.reduceat(np.maximum.reduceat(peak, y, axis=0), x, axis=1)
    opacity = np.where(peak > THRESHOLD, np.minimum(230, 85 + peak.astype(np.int16)), 0)
    dimmed = ImageEnhance.Brightness(ae).enhance(0.76)
    dimmed.paste((255, 100, 49), mask=Image.fromarray(opacity.astype(np.uint8)))
    return dimmed


def make_preview(psd: Path, frame: Path, out: Path, *, alpha_mode=None) -> dict:
    source = PSDImage.open(psd, parse_limits=descriptor.LIMITS)
    if not source.has_preview() or source.depth not in (8, 16) or source.color_mode.name != "RGB":
        raise ValueError("需要含 Photoshop 合成预览的 8 位或 16 位 RGB PSD。请保存兼容性预览。")
    profile = source.image_resources.get_data(Resource.ICC_PROFILE)
    psd_image = source.topil(apply_icc=False)
    if psd_image.mode not in ("RGB", "RGBA"):
        raise ValueError("无法识别 PSD 合成预览的 RGB 或 Alpha 通道。")
    a = np.asarray(psd_image)
    del psd_image
    b, ae_profile, associated = _frame(frame, alpha_mode)
    # Only the 16-bit preview path allows untagged AE output with an
    # embedded sRGB reference. Compare code values, never convert the PSD.
    notes = {}
    if source.depth == 16 and profile and not ae_profile:
        import io
        from PIL import ImageCms
        name = ImageCms.getProfileName(ImageCms.ImageCmsProfile(io.BytesIO(profile)))
        if "srgb" in name.lower().split():
            notes["profile_note"] = "AE 首帧无 ICC 标签，按 sRGB 对照（8 位预览）"
    if not notes and (profile or b"") != (ae_profile or b""):
        raise ValueError("PSD 和 AE 的 ICC 色彩配置不一致。请使用相同的色彩配置。")
    peak = _difference(a, b, associated)
    height, width = peak.shape
    regions = _regions(peak)
    try:
        from .compare_trace import save_peak_seed
        save_peak_seed(source, peak, regions, THRESHOLD, out)
    except Exception:
        logging.getLogger(__name__).debug("Could not build full-resolution comparison trace", exc_info=True)
    del source
    options = {"compress_level": 1, "icc_profile": profile}
    preview = _display(a)
    preview.thumbnail((MAX_PREVIEW_SIDE, MAX_PREVIEW_SIDE), Image.Resampling.LANCZOS)
    preview.save(out / "psd.png", **options)
    preview = _display(b, associated).resize(preview.size, Image.Resampling.LANCZOS)
    preview.save(out / "ae.png", **options)
    _overview(preview, peak).save(out / "overview.png", **options)
    for index, region in enumerate(regions):
        x, y, w, h = (region[k] for k in ("x", "y", "w", "h"))
        crop = np.s_[y:y + h, x:x + w]
        _display(a[crop]).save(out / f"{index}-psd.png", **options)
        ae_crop = _display(b[crop], associated)
        ae_crop.save(out / f"{index}-ae.png", **options)
        _overview(ae_crop, peak[crop]).save(out / f"{index}-diff.png", **options)
    return dict(width=width, height=height, changed=int(np.count_nonzero(peak > THRESHOLD)),
                total=peak.size, threshold=THRESHOLD, regions=regions, **notes)
