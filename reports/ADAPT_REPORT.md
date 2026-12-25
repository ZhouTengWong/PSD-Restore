# PSD-Restore v3.0.2 · AE 2024–2026 适配

## 改动

- [psd2ae_build.jsx](psd_ae_parity/jsx/psd2ae_build.jsx) 将菜单预热 `2080`、文字转换 `3799` 和样式菜单及其 ID 回退限定在原有的 AE 27 路径。AE 2024–2026 直接运行后台原生导入和 V3 增强。日志记录原生导入返回的项目规模，以及 AEP 保存完成的 `SAVED`。
- AE 2024–2026 保留 Adobe 导入的 PSD 文字层和已有图层样式。遇到需要新增样式、样式副本或自动转文字的图层时，V3 保留源图层并记录原因。已转成原生形状的内容如果需要在外层保留样式，可以继续放在内容预合成里。适用的形状、蒙版、素材拆分和子合成尺寸处理继续执行。
- 原脚本备份为 [psd2ae_build.jsx.bak](psd_ae_parity/jsx/psd2ae_build.jsx.bak)。保留原有独立宿主、启动参数、ASCII JSX、路径编码与 PID 护栏。面板文件和配置文件均未修改，无需刷新 CEP。安装多个 AE 时，`env.afterfx_path` 应指向要生成工程的版本。

## 诊断与覆盖范围

既有三个版本的 `steps_v*.log` 都显示原生导入成功，最后停在 `E before_executeCommand`。另在 AE 2026 单独运行 `9000`，命令返回后投影仍为 `false`。单独对导入素材运行 `3799` 时，日志停在 `BEFORE 3799`，进程返回 1。证据见 [9000 探针](output/adapt-probes/2026-9000.log) 和 [3799 探针](output/adapt-probes/2026-3799.log)。

真实测试源是 `F:\UI\38PVE玩法背景视频\素材\双生共斗背景.psd`，大小为 946,290,883 字节。其 V3 计划有 91 行，包含 31 项素材蒙版分离和 2 项组蒙版处理，没有文字转换或新增图层样式计划。另用独立后台合成探针验证相关回退。

## 实测结果

三个版本都用对应的 `AfterFX.exe -m -noui -r` 完成真实 PSD 的 V3 构建。每份 `result.json` 都有 `status="saved"`、`host.returncode=0`、`host.done=true`、`host.isolation_abort=false`、`host.gui_unchanged=true` 和指向实际 AEP 的 `project`。三份 `build.log` 均含 `SAVED` 和 `DONE`，均未出现 `ERROR @line`。测试时没有预先运行的 AE GUI。

| AE 实测版本 | 保存与完成日志 | `01_Project` 下的 AEP | 证据 |
| --- | --- | --- | --- |
| 2024 · 24.4.1x2 | `4.4s \| SAVED …`，`6.6s \| DONE` | 4,402,466 字节 | [result.json](output/adapt-final/2024/04_Reports/result.json) · [build.log](output/adapt-final/2024/04_Reports/build.log) · [AEP](output/adapt-final/2024/01_Project/双生共斗背景_V3.aep) |
| 2025 · 25.0x53 | `4.8s \| SAVED …`，`10.1s \| DONE` | 4,979,272 字节 | [result.json](output/adapt-final/2025/04_Reports/result.json) · [build.log](output/adapt-final/2025/04_Reports/build.log) · [AEP](output/adapt-final/2025/01_Project/双生共斗背景_V3.aep) |
| 2026 · 26.5.3x9 | `4.3s \| SAVED …`，`8.1s \| DONE` | 5,166,577 字节 | [result.json](output/adapt-final/2026/04_Reports/result.json) · [build.log](output/adapt-final/2026/04_Reports/build.log) · [AEP](output/adapt-final/2026/01_Project/双生共斗背景_V3.aep) |

三份日志均有 `PLAN rows=91` 和 `V3 IMPORTED items=139 root=3312x1440 layers=11`。各版本完成 31 项素材蒙版分离、19 个子合成的 50 px 自适应，以及 A/B 首帧缓存生成。两个组蒙版仍按 V3 原有逻辑沿用 Adobe 导入结果，对应日志 `V3 KEEP 17186 group mask` 和 `V3 KEEP 17227 group mask`。

三个版本的独立探针均返回 0，并各通过六项检查。预热调用安全跳过，自动转文字和缺失样式场景保留源层，缺失样式的副本无残留，新增失败可由 JSX 捕获，无样式的形状可转成原生形状层。[2024 探针](output/adapt-probes/2024-fallback.log) · [2025 探针](output/adapt-probes/2025-fallback.log) · [2026 探针](output/adapt-probes/2026-fallback.log)

单元测试共 361 项，18 项跳过，其余通过，退出码为 0。另有测试运行器发出的 `ResourceWarning`，见 [单元测试日志](output/adapt-unittest.log)。

## 复跑

```powershell
$env:PYTHONPATH = (Get-Location).Path
.venv\Scripts\python.exe -X utf8 output\run_adapt.py 'F:\UI\38PVE玩法背景视频\素材\双生共斗背景.psd' output\adapt-recheck 2024 2025 2026 --prepare-ab --fit-padding 50
.venv\Scripts\python.exe -X utf8 -m unittest discover -s psd_ae_parity/tests
```
