# -*- coding: utf-8 -*-
"""Install the in-AE CEP panel into the USER-LEVEL extensions folder.

This is the real "plugin" entry: after one install + one AE restart, the panel
is listed under Window > Extensions and can be docked; AE remembers the
workspace, so later launches show it without opening anything else.

No admin rights are needed on this machine: CEP PlayerDebugMode is already 1,
the scripting file/network preference is 1, and %APPDATA%/Adobe/CEP/extensions
is writable. This installer:
  * 只刷新自己这个扩展 ID 的目录（每次都用源码覆盖同名文件），
    绝不碰 base 下其它扩展，绝不写注册表（只 READ PlayerDebugMode 用来回报）
  * NEVER launches AE/PS, NEVER touches app.project
  * writes only into %APPDATA%/Adobe/CEP/extensions/com.psdparity.panel/
    and the project's own 13_toolchain_runs/ report folder

    python -m psd_ae_parity.panel_installer [--dry-run]
"""
from __future__ import annotations

import datetime
import json
import os
import shutil
import sys
from typing import Any, Dict, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(HERE)
SRC = os.path.join(HERE, "ae_panel")
EXT_ID = "com.psdparity.panel"
RESULT = os.path.join(PARENT, "output", "ae_parity",
                      "13_toolchain_runs", "panel_install.json")


def _norm(path: str) -> str:
    return os.path.abspath(path).replace("\\", "/")


def _debug_mode() -> list:
    """READ-ONLY registry probe; never creates or changes a key."""
    found = []
    try:
        import winreg
        for version in ("CSXS.10", "CSXS.11", "CSXS.12"):
            try:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                     "Software\\Adobe\\" + version)
                value, _ = winreg.QueryValueEx(key, "PlayerDebugMode")
                found.append((version, str(value)))
                winreg.CloseKey(key)
            except OSError:
                pass
    except Exception:
        pass
    return found


def _preflight() -> Tuple[Dict[str, Any], str]:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return {}, "没找到 APPDATA，没安装。"
    base = os.path.join(appdata, "Adobe", "CEP", "extensions")
    return {"base": base, "target": os.path.join(base, EXT_ID),
            "debug": _debug_mode()}, ""


def _copy_panel(target: str) -> None:
    """把 SRC 下所有文件覆盖进自己这个扩展 ID 的目录；不删 target 里其它文件。"""
    for root, _, files in os.walk(SRC):
        rel = os.path.relpath(root, SRC)
        dest_dir = target if rel == "." else os.path.join(target, rel)
        os.makedirs(dest_dir, exist_ok=True)
        for name in files:
            shutil.copy2(os.path.join(root, name),
                         os.path.join(dest_dir, name))


def open_version() -> str:
    """Capture the installed release even if the source is edited later."""
    from pathlib import Path
    return (Path(HERE) / "release_version.txt").read_text(encoding="ascii").strip()


def _fill_config(target: str, build: str) -> None:
    """Replace placeholders ONLY inside the clean template we just copied."""
    path = os.path.join(target, "js", "config.js")
    with open(path, "r", encoding="utf-8") as handle:
        template = handle.read()
    values = {
        "@@WORKER_BAT@@": _norm(os.path.join(HERE, "panel_worker.bat")),
        "@@STATE@@": _norm(os.path.join(PARENT, "output", "ae_parity",
                                        "13_toolchain_runs", "panel_state.txt")),
        "@@BUILD@@": build,
        "@@VERSION@@": open_version(),
        "@@PKGROOT@@": _norm(PARENT),
    }
    for key, value in values.items():
        template = template.replace(key, value.replace('"', '\\"'))
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(template)


def _missing_deps() -> list:
    """The .bat probes this too; re-check so the console-script path is safe."""
    missing = []
    for name in ("psd_tools", "PIL", "numpy"):
        try:
            __import__(name)
        except ImportError:
            missing.append(name)
    return missing


def _write_result(obj: Dict[str, Any]) -> None:
    obj["python"] = sys.executable          # which interpreter actually installed it
    os.makedirs(os.path.dirname(RESULT), exist_ok=True)
    with open(RESULT, "w", encoding="utf-8") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=1)


def main() -> int:
    dry_run = "--dry-run" in sys.argv[1:]
    info, error = _preflight()
    if error:
        print(error)
        return 1
    target = _norm(info["target"])
    debug = info["debug"]
    ready = any(value.strip() == "1" for _, value in debug)

    if not os.path.isdir(SRC):
        print("面板源文件不在，没安装：" + _norm(SRC))
        return 1

    if dry_run:
        print(json.dumps({
            "dry_run": True,
            "source": _norm(SRC),
            "target": target,
            "target_exists": os.path.exists(target),
            "python": sys.executable,
            "deps_missing": _missing_deps(),
            "player_debug_mode": debug,
            "player_debug_mode_ready": ready,
            "would_write_files": sorted(
                os.path.relpath(os.path.join(root, name), SRC).replace("\\", "/")
                for root, _, files in os.walk(SRC) for name in files),
        }, ensure_ascii=False, indent=1))
        return 0

    missing = _missing_deps()
    if missing:
        print("这个 Python 缺少读 PSD 需要的库：" + ", ".join(missing))
        print("请先运行一次：python -m pip install -r requirements.txt")
        print("然后重新双击安装器。什么都没安装。")
        return 1

    existed = os.path.exists(target)
    key_files = (
        os.path.join(SRC, "index.html"),
        os.path.join(SRC, "CSXS", "manifest.xml"),
        os.path.join(SRC, "js", "main.js"),
        os.path.join(HERE, "panel_session.py"),
        os.path.join(HERE, "panel_windows.py"),
        os.path.join(SRC, "js", "compare.js"),
        os.path.join(SRC, "panel.css"),
        os.path.join(SRC, "js", "config.js"),
    )
    build = datetime.datetime.fromtimestamp(
        max(os.path.getmtime(p) for p in key_files)
    ).strftime("%Y-%m-%d %H:%M:%S")
    installed_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    try:
        os.makedirs(info["base"], exist_ok=True)
        _copy_panel(target)
        _fill_config(target, build)
    except (OSError, shutil.Error) as exc:
        print("没装成功：" + str(exc))
        print("可能只刷新了一部分文件；重新运行这个安装器一次即可。")
        return 1

    status = "UPGRADED" if existed else "OK"
    if existed:
        print("已经装过，这次把面板刷新了一遍：" + target)
        print("改完请重启 AE。")
    else:
        print("装好啦：" + target)
    if debug:
        print("本机调试模式（只读检查）：" +
              ", ".join("%s=%s" % item for item in debug))
    if not ready:
        print("没读到 PlayerDebugMode=1，面板可能不加载；这一步我不会替你改注册表。")
    print("请重启 Adobe After Effects，在「窗口 > 扩展」里打开「PSD 还原」。")
    print("第一次停靠好，之后每次开 AE 它就在那儿。")
    print("装不上就重新运行一次这个安装器，或查看 panel_install.json。")
    _write_result({"status": status, "target": target,
                   "player_debug_mode": debug,
                   "player_debug_mode_ready": ready,
                   "source_root": _norm(PARENT),
                   "build": build,
                   "installed_at": installed_at,
                   "overwrote": existed})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
