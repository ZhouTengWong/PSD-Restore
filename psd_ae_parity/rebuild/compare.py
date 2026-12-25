"""Single-frame check of a saved conversion for the CEP panel.

The panel launches this in a separate Python process. A complete cache hit
imports neither the Adobe runner nor the PSD/image processing stack.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory


def _stamp(path):
    st = path.stat()
    return [st.st_size, st.st_mtime_ns]


def _folder(aep, name, fallback=""):
    root = aep.parent.parent
    if aep.parent.name == "01_Project" and (root / "05_Work" / "session.id").is_file():
        return root / name
    return aep.parent / fallback


def _key(psd, aep):
    assets = _folder(aep, "02_Footage")
    files = [psd, aep, *sorted(assets.glob("matte_*.png"))]
    sidecar = assets / "mask_sources.psd"
    if sidecar.is_file():
        files.append(sidecar)
    versions = [(str(f), *_stamp(f)) for f in files]
    return hashlib.sha256(json.dumps(versions).encode()).hexdigest()[:24]


def _cached(folder):
    try:
        data = json.loads((folder / "preview.json").read_text("utf8"))
        names = ["overview", "psd", "ae"]
        for i in range(len(data["regions"])):
            names.extend(f"{i}-{kind}" for kind in ("psd", "ae", "diff"))
        if all((folder / (name + ".png")).stat().st_size for name in names):
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _render(aep, stem, folder):
    # Cache misses run in a separate CEP child, outside gui_worker.
    from ..panel_windows import align_headless_to_gui
    align_headless_to_gui()
    from .compare_frame import render_frame
    try:
        return render_frame(aep, stem, folder)
    except RuntimeError as exc:
        reason = str(exc)
        if "template missing" in reason:
            raise RuntimeError("后台 AE 缺少带 Alpha 的 TIFF 输出模板。") from exc
        if "composition" in reason:
            raise RuntimeError("无法唯一确定主合成，请检查转换工程。") from exc
        raise RuntimeError("后台 AE 未能导出完整首帧，请检查工程素材或稍后重试。") from exc


def _preview(psd, frame, folder):
    from .compare_preview import make_preview
    log = frame.parent / "compare_render.log"
    lines = log.read_text("utf-8-sig").splitlines() if log.is_file() else []
    alpha_mode = next((line.rsplit(" / ", 1)[-1] for line in lines
                       if line.startswith("OUTPUT ") and " / RGB + Alpha / " in line), None)
    return make_preview(psd, frame, folder, alpha_mode=alpha_mode)


def _with_trace(data, cache, psd, report, *, cached):
    result = dict(data, url=cache.as_uri(), cached=cached)
    try:
        from .compare_trace import ensure_trace
        result["traceUrl"] = ensure_trace(cache, psd, data, report).as_uri()
    except Exception:
        logging.getLogger(__name__).debug("Could not publish comparison trace", exc_info=True)
    return result


def compare(psd, aep, progress=lambda stage: None):
    psd, aep = Path(psd).resolve(), Path(aep).resolve()
    if not psd.is_file() or not aep.is_file():
        raise ValueError("找不到原 PSD 或转换工程，请检查文件位置。")
    report = json.loads((_folder(aep, "04_Reports") / "result.json").read_text("utf8"))
    if (report.get("status") != "saved" or Path(report["source"]).resolve() != psd or
            Path(report["project"]).resolve() != aep):
        raise ValueError("这份工程和所选 PSD 不匹配，请重新转换。")
    if report.get("source_stamp") and report["source_stamp"] != _stamp(psd):
        raise ValueError("原 PSD 在转换后有改动，请重新转换再对照。")
    key = _key(psd, aep)
    cache = _folder(aep, "03_Comparison", "comparison") / ("v1-" + key)
    data = _cached(cache)
    if data is not None:
        return _with_trace(data, cache, psd, report, cached=True)
    cache.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="frame-", dir=cache.parent) as tmp:
        work = Path(tmp)
        progress("render")
        frame = _render(aep, psd.stem, work)
        progress("compare")
        data = _publish_frame(psd, aep, key, frame, work)
    return _with_trace(data, cache, psd, report, cached=False)


def _publish_frame(psd, aep, key, frame, work):
    cache = _folder(aep, "03_Comparison", "comparison") / ("v1-" + key)
    output = work / "images"
    output.mkdir()
    data = _preview(psd, frame, output)
    if _key(psd, aep) != key:
        raise ValueError("对照期间文件有改动，请重新检查。")
    (output / "preview.json").write_text(json.dumps(data), encoding="utf8")
    if not _cached(output):
        raise ValueError("对照图未生成完整，请重试。")
    # Publish complete files only. Replace missing or incomplete cache
    # entries without removing any user files in the output directory.
    cache.mkdir(parents=True, exist_ok=True)
    for f in output.glob("*.png"):
        f.replace(cache / f.name)
    seed = output / "trace_seed.json"
    if seed.is_file():
        try:
            seed.replace(cache / seed.name)
        except OSError:
            logging.getLogger(__name__).debug("Could not publish comparison trace evidence", exc_info=True)
    (output / "preview.json").replace(cache / "preview.json")
    return data


def prepare_during_build(psd, aep, invoke):
    """Overlap comparison work with the dedicated build host's shutdown.

    The frame and partial images live only for the duration of this call.
    A comparison error must not invalidate an otherwise usable conversion.
    """
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from urllib.parse import quote
    from .compare_frame import RENDER_SCRIPT, validate_frame

    finished = Event()

    def prepare(work):
        log = work / "compare_render.log"
        key = None
        while True:
            ended = finished.is_set()
            if log.is_file():
                try:
                    lines = log.read_text("utf-8-sig").splitlines()
                except (OSError, UnicodeError):
                    lines = []
                if lines and lines[0].startswith("COMP "):
                    if key is None:
                        key = _key(psd, aep)
                    if lines[-1] == "DONE":
                        frame = validate_frame(work, lines)
                        return _publish_frame(psd, aep, key, frame, work)
            if ended:
                raise RuntimeError("no complete frame from build host")
            finished.wait(.15)

    try:
        tmp = TemporaryDirectory(prefix="ab-", dir=_folder(aep, "05_Work"), ignore_cleanup_errors=True)
    except OSError:
        return invoke({}), False
    with tmp, ThreadPoolExecutor(max_workers=1) as executor:
        work = Path(tmp.name)
        pending = executor.submit(prepare, work)
        try:
            result = invoke({"AB_DIR": quote(work.as_posix(), safe=""),
                             "AB_SCRIPT": quote(RENDER_SCRIPT.as_posix(), safe="")})
        finally:
            finished.set()
        try:
            pending.result()
        except Exception:
            logging.getLogger(__name__).debug("Comparison deferred until requested", exc_info=True)
            return result, False
        return result, True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("psd")
    parser.add_argument("aep")
    args = parser.parse_args()

    def send(**values):
        print(json.dumps(values, ensure_ascii=True), flush=True)

    try:
        result = compare(args.psd, args.aep, lambda stage: send(stage=stage))
        send(result=result)
        return 0
    except (ValueError, RuntimeError) as exc:
        send(error=str(exc)[:230] or "无法对照，请检查转换结果。")
    except Exception:
        send(error="对照未完成，请检查原 PSD、工程和素材是否仍在原位置。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
