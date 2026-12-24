"""Render the first frame of a V3 result for the PSD comparison."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from PIL import Image

from ..ae_headless import AEHeadless
from ..ae_serial import SerialHeadless
from ..config import load_config


RENDER_SCRIPT = Path(__file__).resolve().parents[1] / "jsx" / "compare_render.jsxinc"


class _CompareHost(AEHeadless):
    """Prove the script is in the launched process before it can touch AE."""

    def run(self, template_name, values, tag, log_path):
        paths = self.write_config(values, tag)
        jsx = self.stage_jsx(template_name, tag, paths["bootstrap"])
        env = dict(os.environ, PSP_COMPARE_HOST=self.run_id)
        # The script exits the instance bearing this token. A pre-existing
        # instance cannot receive the inherited environment of this process.
        proc = subprocess.run(
            [self.afterfx, *self.headless_args, jsx], env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=self.launch_timeout,
        )
        log = Path(log_path)
        return {"returncode": proc.returncode,
                "log_text": log.read_text(encoding="utf-8-sig") if log.is_file() else ""}


def render_frame(aep: Path, stem: str, folder: Path) -> Path:
    """Return the lossless four-channel TIFF for the V3 root's first frame."""
    aep = aep.resolve(strict=True)
    folder = folder.resolve(strict=True)
    if aep.suffix.lower() != ".aep" or not aep.is_file():
        raise ValueError("expected an After Effects project file")
    if not stem.strip() or not folder.is_dir():
        raise ValueError("expected a composition name and an existing output directory")

    log = folder / "compare_render.log"
    base = folder / "compare_frame"
    if log.exists() or any(folder.glob("compare_frame_*")):
        raise FileExistsError(f"comparison output already exists in {folder}")

    run_id = uuid4().hex
    host = SerialHeadless(_CompareHost(load_config(), run_id))
    try:
        result = host.run("compare_frame.jsx", {
            "AEP_IN": aep.as_posix(), "COMP": stem, "OUTBASE": base.as_posix(),
            "LOG": log.as_posix(), "RUN_ID": run_id,
            "RENDER_SCRIPT": quote(RENDER_SCRIPT.as_posix(), safe=""),
        }, "compare", str(log))
    finally:
        host.purge_temp()

    lines = result.get("log_text", "").splitlines()
    if result["returncode"] != 0 or not lines or lines[-1] != "DONE":
        detail = result.get("error") or (lines[-1] if lines else "no response from After Effects")
        raise RuntimeError(f"AE comparison render failed ({result['returncode']}): {detail}")

    return validate_frame(folder, lines)


def validate_frame(folder, lines):
    if not lines or lines[-1] != "DONE":
        raise RuntimeError("comparison frame not complete")
    frames = list(folder.glob("compare_frame_*"))
    if len(frames) != 1 or not frames[0].is_file() or frames[0].suffix.lower() not in (".tif", ".tiff"):
        raise RuntimeError("After Effects did not produce exactly one TIFF frame")
    frame = frames[0]
    size = next((tuple(map(int, m.groups())) for line in lines
                 if (m := re.fullmatch(r"COMP \d+ (\d+)x(\d+)", line))), None)
    with Image.open(frame) as image:
        # AE's stock premultiplied template may leave ExtraSamples unspecified.
        # Validate the actual sample count rather than Pillow's RGB/RGBA mode.
        if (image.format != "TIFF" or image.tag_v2.get(277) != 4 or image.n_frames != 1
                or image.size != size
                or image.tag_v2.get(259) not in (1, 5, 8, 32773, 32946)):
            raise RuntimeError("After Effects did not produce a full-resolution lossless TIFF with alpha")
        image.load()
    return frame
