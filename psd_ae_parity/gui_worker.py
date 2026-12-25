# -*- coding: utf-8 -*-
"""Headless worker for the IN-AE panel (never launched by a human directly).

    pythonw -m psd_ae_parity.gui_worker --psd <path> --mode rebuild|native|inspect|enhance --state <txt>

--mode defaults to "rebuild" (W5: structure rebuild into a new .aep). Legacy values
from an older installed panel are mapped by normalize_mode(): "1" -> native (AE's own
import + safe repair), "0"/"" -> rebuild. --repair 0|1 is still accepted.

The panel lives inside After Effects. The external worker runs V3 enhancement
or delegates a legacy mode to GuiAdapter. The AE build happens through the
isolated headless host. Nothing here touches app.project or the user's GUI AE.

Every adapter event is mirrored into a flat KEY=VALUE text file. ExtendScript
ES3 has NO JSON.parse, so a line-based format avoids shipping a JSON polyfill
into the panel. The panel only READS that file; it never needs write access.

Safety: GuiAdapter cancels only its legacy CLI subprocess. Host process
isolation and cleanup belong to the headless host implementation.
"""
from __future__ import annotations

import argparse
import shutil
import json
import os
from pathlib import Path
import tempfile
import time
from typing import Any, Dict

from psd_ae_parity import gui_adapter as ga

KEYS = ("PHASE", "SAY", "NEXT", "STAGE", "TOTAL", "SCORE", "LABEL",
        "LAMP", "AEP", "REPORT", "LOG", "STRUCTURE",
        "MODE", "FINISHED", "ERROR", "SOURCE_DEPTH", "PROJECT_BPC")


def normalize_mode(value: Any) -> str:
    """Normalize panel arguments, including the legacy repair flag aliases."""
    text = str(value if value is not None else "").strip().lower()
    if text in ("1", "true", "yes", "on", "native", "repair", "run"):
        return "native"
    if text in ("inspect", "look", "peek"):
        return "inspect"
    if text == "enhance":
        return "enhance"
    return ga.DEFAULT_MODE


def _norm(path: str) -> str:
    return os.path.abspath(path).replace("\\", "/")


def _flat(value: Any, *, path: bool = False) -> str:
    """Keep values on one line and preserve '=' in paths for the panel parser."""
    line = str(value if value is not None else "").replace("\r", " ").replace("\n", " ")
    return line if path else line.replace("=", "\uff1d")


class StateMirror:
    """Drop-in replacement for queue.Queue, consumed by GuiAdapter._emit()."""

    def __init__(self, path: str) -> None:
        self.path = _norm(path)
        self.state: Dict[str, str] = {k: "" for k in KEYS}
        self.state.update({"PHASE": "working", "FINISHED": "0",
                           "STAGE": "0", "TOTAL": "4"})
        self.write()

    def put_nowait(self, event: Dict[str, Any]) -> None:
        try:
            self.apply(event)
        except Exception as exc:                       # pragma: no cover
            self.state["ERROR"] = _flat(repr(exc))
        self.write()

    def apply(self, event: Dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "note":
            self.state["SAY"] = _flat(event.get("say"))
        elif kind == "stage":
            self.state["SAY"] = _flat(event.get("say"))
            self.state["STAGE"] = _flat(event.get("index"))
            self.state["TOTAL"] = _flat(event.get("total") or 4)
        elif kind in ("done", "error", "cancelled"):
            view = event.get("view") if kind == "done" else event
            view = view if isinstance(view, dict) else {}
            depth = view.get("depth_info") or {}
            if depth.get("project_bpc") == 16:
                self.state["SOURCE_DEPTH"] = str(depth["source_depth"])
                self.state["PROJECT_BPC"] = str(depth["project_bpc"])
            root = getattr(self, "workspace", None)
            if root and self.state.get("MODE") in ("native", "rebuild"):
                view = dict(view)
                for key, folder in (("final_aep_path", "01_Project"), ("report_path", "04_Reports"),
                                    ("log_path", "04_Reports")):
                    if view.get(key) and Path(view[key]).is_file():
                        src = Path(view[key])
                        dest = root / folder / src.name
                        try:
                            with src.open("rb") as old, dest.open("xb") as new:
                                shutil.copyfileobj(old, new)
                            view[key] = _norm(dest)
                        except OSError:
                            pass  # the original remains usable inside 02_Footage
                if view.get("final_aep_path") and getattr(self, "source", None):
                    # Publish the comparison contract before the panel sees FINISHED.
                    data = {"source": str(self.source), "source_stamp": self.source_stamp,
                            "project": view["final_aep_path"], "status": "saved",
                            "mode": self.state["MODE"], **depth}
                    try:
                        (root / "04_Reports/result.json").write_text(json.dumps(data), encoding="utf8")
                    except OSError:
                        pass  # importing a valid AEP remains possible
            self.state["PHASE"] = "result" if kind == "done" else "error"
            self.state["SAY"] = _flat(view.get("say"))
            self.state["NEXT"] = _flat(view.get("next"))
            self.state["LAMP"] = _flat(view.get("lamp"))
            score = view.get("score_0_100")
            self.state["SCORE"] = "" if score is None else _flat(score)
            self.state["LABEL"] = _flat(view.get("score_label"))
            self.state["AEP"] = _flat(view.get("final_aep_path"), path=True)
            self.state["REPORT"] = _flat(view.get("report_path"), path=True)
            self.state["LOG"] = _flat(view.get("log_path"), path=True)
            self.state["STRUCTURE"] = _flat(view.get("structure"))
            if kind != "done" and view.get("detail"):
                self.state["ERROR"] = _flat(view.get("detail"))[:400]
            self.state["FINISHED"] = "1"

    def write(self) -> None:
        """Atomic replace so the panel never reads a half-written line."""
        tmp = self.path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as handle:
                for key in KEYS:
                    handle.write("%s=%s\n" % (key, self.state.get(key, "")))
            os.replace(tmp, self.path)
        except OSError:
            pass


def _fit_padding(value: str) -> int:
    try:
        padding = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("留白必须是 0 到 10000 的整数") from None
    if not 0 <= padding <= 10000:
        raise argparse.ArgumentTypeError("留白必须是 0 到 10000 的整数")
    return padding


def _enhance_report(path: Path, psd: str, padding: int | None,
                    result: Dict[str, Any], project: Path | None, error: str) -> None:
    size = "原尺寸" if padding is None else f"适应内容，每边留白 {padding} 像素"
    lines = ["V3 原生导入报告", "", f"源文件：{psd}", f"子合成尺寸：{size}",
             f"结果：{'已保存工程' if project else '未保存可导入的工程'}"]
    if project:
        if result.get("project_bpc") == 16:
            lines.append("源 PSD 和工程为 16 位（16 bpc），补偿蒙版为 8 位，A/B 预览按 8 位比较。")
        lines.extend([f"工程：{project}", "请保留原 PSD 和输出目录中的素材。"])
    if error:
        lines.append(f"原因：{error}")
    if result:
        lines.extend([f"计划处理的图层：{len(result.get('candidates', []))}",
                      f"准备阶段保留的图层：{len(result.get('retained', []))}"])
        if project and result.get("text_audit"):
            checks = result["text_audit"]
            fonts = [r for r in checks if r["status"] in ("natural", "aligned")]
            spacing = sum(r["status"] == "spacing" for r in checks)
            lines.extend(["", "文字核对", f"按保存字形匹配字体 {len(fonts)} 层，保留原字体并校准排版 {spacing} 层。"])
            for row in fonts:
                lines.append(f"#{row['psd_id']}　{row['name']}　{row['declared']} → {row['actual']}")
        if project and result.get("mask_audit"):
            if result.get("mask_sources"):
                lines.append("请一并保留 mask_sources.psd，其中逐层存放未施加蒙版的原始像素通道。智能对象仍在原 PSD 中编辑。")
            lines.extend(["", "蒙版核对（按实际图层挂接情况）"])
            for row in result["mask_audit"]:
                label = {"matched": "已核对", "expected": "无需另加", "mismatch": "疑似缺失"}.get(row["status"], "待核对")
                lines.append(f"{label}　#{row['psd_id']}　{row['path']}　{row['message']}")
            lines.append("")
        labels = result.get("labels")
        if project and labels:
            lines.append(f"关联图层同色　{labels['comps']} 个合成，{labels['groups']} 组，{labels['layers']} 层。")
            if labels["skipped"] or labels["reused"]:
                lines.append(f"跳过 {labels['skipped']} 组，复用标签颜色 {labels['reused']} 组。")
        placed = result.get("placement")
        if project and placed:
            lines.append(f"直接放在原组的图层有 {placed['type']} 个文字层、{placed['shape']} 个形状层。")
            if placed["paired"]:
                lines.append(f"另有 {placed['paired']} 个缺字体的文字层，备用文字层默认关闭。")
            if placed["wrapped"]:
                lines.append(f"保留了 {placed['wrapped']} 个内容预合成。可在日志中搜索 V3 WRAP 和 V3 CLIP 查看原因。")
        if project and result.get("actions"):
            names = {str(item["id"]): item["name"] for item in result.get("candidates", [])}
            fixes, kept = [], []
            for action in result["actions"]:
                fields = action.split(" ", 4)
                if len(fields) < 4:
                    continue
                kind, layer_id = fields[1:3]
                label = names.get(layer_id, f"图层 ID {layer_id}")
                if kind == "GROUPFILL":
                    fixes.append(f"组填充　{action.split(' ', 3)[3]}")
                elif kind == "MASK":
                    fixes.append(f"位图蒙版　{action.split(' ', 5)[-1]}（ID {layer_id}）")
                elif kind == "SUBPIXEL":
                    fixes.append(f"亚像素图案换算为颜色叠加　{label}")
                elif kind == "HOSTSTYLE" and len(fields) == 5:
                    fixes.append(f"补回样式　{fields[4]}（ID {layer_id}，含开关状态，共 {fields[3]} 项）")
                elif kind == "BANDS":
                    fixes.append(f"可编辑条纹　{label}")
                elif kind == "KEEP":
                    kept.append(f"{label}（ID {layer_id}）")
            if fixes:
                lines.extend(["", "已处理的组填充和样式", *fixes])
            if kept:
                lines.extend(["", "以下项目沿用 AE 导入结果，建议核对原稿效果", *kept])
        fit = result.get("fit")
        if fit:
            lines.append(f"子合成尺寸：已调整 {fit['changed']} 个，未变化 {fit['unchanged']} 个，跳过 {fit['skipped']} 个")
            if fit.get("tiles"):
                lines.append(f"另有 {fit['tiles']} 个网点单元按图案周期调整。留白加在外层，保持网点间距。")
        lines.append("逐层处理记录见工程同目录的 result.json 和 build.log。")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _align_headless_to_gui() -> str:
    """Build the .aep with the same AE build as the GUI hosting the panel.

    A project saved by a newer headless AE cannot be imported into an older
    GUI AE. panel_windows resolves the real host and overrides the config's
    pinned build; if detection fails, the configured build is left alone.
    """
    try:
        from psd_ae_parity import panel_windows as windows
        return windows.align_headless_to_gui()
    except Exception:
        return ""


def _run_enhance(psd: str, padding: int | None, mirror: StateMirror, prepare_ab=False,
                 *, align_note: str = "") -> None:
    started = time.monotonic()
    mirror.put_nowait({"type": "stage", "index": 1, "total": 2,
                       "say": "正在读取 PSD 并在后台搭建 AE 工程"})
    workspace = getattr(mirror, "workspace", None)
    run_dir = out = None
    project = None
    result: Dict[str, Any] = {}
    error = ""
    try:
        if workspace:
            run_dir = workspace / "04_Reports"
            out = workspace / "05_Work" / "build"
        else:
            runs_root = Path(ga.default_out_root()) / ga.RUNS_DIRNAME
            runs_root.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            run_dir = Path(tempfile.mkdtemp(prefix=f"{stamp}_", dir=runs_root))
            out = run_dir / "aep"

        from psd_ae_parity.config import local_config_path, write_config_file
        from psd_ae_parity.rebuild.enhance import enhance

        config_path = local_config_path()
        if not os.path.isfile(config_path):
            write_config_file(config_path)
        result = enhance(psd, out, allow_ae=True, fit_padding=padding,
                         **({"prepare_ab": True} if prepare_ab else {}),
                         **({"workspace": workspace} if workspace else {}))
        saved = result.get("project")
        if result.get("status") == "saved" and saved and Path(saved).is_file():
            project = Path(saved)
        else:
            error = (result.get("host") or {}).get("error") or "后台没有返回已保存的工程"
    except Exception as exc:
        error = str(exc) or type(exc).__name__

    mirror.put_nowait({"type": "stage", "index": 2, "total": 2, "say": "正在整理转换报告"})
    report = None
    if run_dir:
        try:
            report = run_dir / "report.txt"
            _enhance_report(report, psd, padding, result, project, error)
            if align_note and report.is_file():
                with report.open("a", encoding="utf-8") as fh:
                    fh.write(align_note + "\n")
        except OSError:
            report = (run_dir if workspace else out) / "result.json"
    log = (run_dir if workspace else out) / "build.log" if out else None
    view = {"report_path": _norm(report) if report and report.is_file() else None,
            "log_path": _norm(log) if log and log.is_file() else None}
    # Older panels must see a working state before accepting a final state.
    time.sleep(max(0, started + 0.6 - time.monotonic()))
    if project:
        fit = result.get("fit")
        summary = "保留原尺寸"
        if fit:
            summary = f"每边留白 {padding} px · 已调整 {fit['changed']} 个子合成"
            if fit.get("tiles"):
                summary += f"和 {fit['tiles']} 个网点单元"
            if fit["skipped"]:
                summary += f"，跳过 {fit['skipped']} 个"
        if result.get("project_bpc") == 16:
            summary = "工程 16 位（16 bpc）· 补偿蒙版 8 位 · " + summary
            view["depth_info"] = result
        view.update(lamp="green", say="转换完成", next="点「导入工程」看看结果", structure=summary,
                    final_aep_path=_norm(project))
        mirror.put_nowait({"type": "done", "view": view})
    else:
        view.update(type="error", lamp="red", say="V3 工程未能保存",
                    next="点「看报告」查看原因" if view["report_path"] else error, detail=error)
        mirror.put_nowait(view)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Headless worker driving the in-AE panel state file")
    parser.add_argument("--psd", required=True)
    parser.add_argument("--mode", default=None,
                        help="rebuild (default) | native | inspect | enhance")
    parser.add_argument("--repair", default=None, help="legacy: 1 = native")
    parser.add_argument("--fit-padding", type=_fit_padding, metavar="PX",
                        help="V3 子合成适应内容时的留白像素，省略则保留原尺寸")
    parser.add_argument("--prepare-ab", action="store_true")
    parser.add_argument("--state", required=True)
    parser.add_argument("--workspace", type=Path)
    args = parser.parse_args(argv)

    mode = normalize_mode(args.mode if args.mode is not None else args.repair)
    mirror = StateMirror(args.state)
    mirror.workspace = args.workspace
    mirror.state["MODE"] = mode
    mirror.write()
    # Each panel task has its own worker. Align before the adapter snapshots
    # the environment for its CLI child, or enhance loads config in-process.
    align_note = _align_headless_to_gui() if mode != "inspect" else ""
    if mode == "enhance":
        _run_enhance(args.psd, args.fit_padding, mirror, args.prepare_ab, align_note=align_note)
        return 0
    if args.workspace and Path(args.psd).is_file():
        mirror.source = Path(args.psd).resolve()
        st = mirror.source.stat()
        mirror.source_stamp = [st.st_size, st.st_mtime_ns]
    adapter = ga.GuiAdapter(ga.default_pkg_parent(),
                            str(args.workspace / "02_Footage") if args.workspace else ga.default_out_root(), mirror)
    adapter.start(args.psd, mode=mode)
    while adapter.is_running():
        time.sleep(0.3)
    time.sleep(0.3)                                  # let the final event land
    if mirror.state.get("FINISHED") != "1":
        mirror.state["PHASE"] = "error"
        mirror.state["SAY"] = "这次没跑完，我停下来了"
        mirror.state["NEXT"] = "再点一次「开始」"
        mirror.state["FINISHED"] = "1"
        mirror.write()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
