# V5 · 16 位 PSD 与 AE 工程位深

2026-12-24，范围 P0、P1、P2。两份 16 位 RGB PSD 在 AE 2024、2025、2026 上各跑 enhance 和 rebuild，共 12 份最终 AEP，独立重开均为 16 bpc。6 份增强工程的 A/B 均已准备成功。三个版本的 UC 图标重建保持 75 分，双生共斗背景保持 99 分。

**8 位源的处理按硬约束保持原样。本机三版空工程实际默认 16 bpc。** 8 位源不传 BPC，不执行位深赋值，不输出位深日志，不在面板提示或查询 GUI 位深。三版 V4 历史工程与本次双生共斗背景工程重开都为 16 bpc。要保证 8 位源生成 8 bpc AEP，需另行允许对后台工程显式设 8，届时应重测评分。本轮未做。

[汇总 JSON](output/bpc-v5/verified.json) · [逐项检查](output/bpc-v5/check.py) · [改动差异](output/bpc-v5/changes.diff) · [单测输出](output/bpc-v5/tests.txt)。下文证据均相对 `output/bpc-v5/`，源码均相对 `psd_ae_parity/`。

## 工程位深怎么验证

| AE | 空工程初值 | 赋值后 | 独立进程重开探针 | 本轮 5 份工程重开 | V4 历史工程重开 |
|---|---:|---:|---:|---:|---:|
| 24.4.1x2 | 16 | 16 | 16 | 全部 16 | 16 |
| 25.0x53 | 16 | 16 | 16 | 全部 16 | 16 |
| 26.5.3x9 | 16 | 16 | 16 | 全部 16 | 16 |

- `probe24/25/26` 各目录的 write.log、read.log 和对应 JSON 记录两次独立进程。这里的赋值是 16→16，8→16 变化另见 GUI 测试。
- `reopen24/reopen.log`、`reopen25/reopen.log`、`reopen26/reopen.log` 包含实际打开的文件路径、位深与 DONE。easy 行指向 V4 的原始 AEP。每版由与构建分离的进程逐个打开、核对路径、读值、关闭，不保存。
- 测试驱动 build.py 通过模拟面板宿主可执行文件路径选择三个版本，实际调用 gui_worker、真实 PSD 和真实 AE。构建日志 START 核对版本。未在三版 GUI 中分别点击面板。

## 首帧与状态证据

| 案例 | AE | score_0_100 | full_gt16_pct | full_rgb_mae |
|---|---|---:|---:|---:|
| dr24 双生共斗背景 | 2024 | 99 | 0.5941% | 2.1491 |
| dr25 | 2025 | 99 | 0.5943% | 2.1490 |
| dr26 | 2026 | 99 | 0.5943% | 2.1490 |
| ur24 UC app icon原始 | 2024 | 75 | 28.5357% | 16.5790 |
| ur25 | 2025 | 75 | 28.5337% | 16.5789 |
| ur26 | 2026 | 75 | 28.5337% | 16.5789 |
| fr24 冯宝宝-icon | 2024 | 57 | 43.4947% | 20.7667 |
| fr25 | 2025 | 56 | 43.5383% | 20.7763 |
| fr26 | 2026 | 56 | 43.5184% | 20.7734 |

冯宝宝首次重建的差异较大，以上是新增基线。本轮未调整效果映射、图层算法、评分或阈值。各案例下 `05_Work/panel_state.txt` 记录结果和提示，`04_Reports/` 包含构建日志、result.json、rebuild 的 run_result.json 或 enhance 的 report.txt。8 位主样本的 SOURCE_DEPTH、PROJECT_BPC 均为空，未新增位深提示。

增强最终案例为 fe24、fefix25、fe26（冯宝宝）及 ue24、uefix25、ue26（UC）。这 6 份 result.json 均有 ab_prepared=true。最初 fe25、ue25 仅用于保留 ICC 问题现场，不计入最终结果。

## A/B 为什么需要额外适配

`rebuild/compare_preview.py:163–185` 接受含兼容预览的 8/16 位 RGB PSD。两份 16 位源都有 3144 字节 sRGB ICC，AE 2025 导出的 TIFF 为每通道 8 位、无 ICC。捕获帧在 ab-check/。原有严格比较导致首次 A/B 失败。仅在 16 位源的 ICC 名称明确包含 sRGB 且 AE 没有标签时按 sRGB 比较数值，`ae_panel/js/compare.js:69` 明示假设。已标记但不相同的配置仍报错，8 位校验不变。此预览不验证 16 位低位细节。

`ab.txt` 和四个案例的 ab-result.json 记录 AE 2025 手动对照接口实测。增强两份均命中缓存，重建两份均从无缓存完成渲染及对照。True/False 表示是否命中缓存。A/B 的差异像素数不等于 rebuild 评分。

## GUI 导入实测与边界

独立 AE 2025 GUI 测试 PID 33352 以 -m -r 启动，无 -noui。启动时 AE 显示“崩溃修复选项”，监控脚本先超时（gui.txt）。选择“继续”后原测试脚本完成，未改首选项。最终证据见 [GUI 日志](output/bpc-v5/gui1/gui.log)、gui1/running.txt 和 gui1/gui.jsx。测试仅在持有专用环境令牌且无文件、无内容的独立实例运行。初值 16，测试中先设 8。各分支均返回 OK。

| 分支 | 实际操作 | 导入后 bpc | 项目项数 |
|---|---|---:|---:|
| auto | 未命名空工程 8→16 | 16 | 46 |
| same | 当前 16，正常导入 | 16 | 92 |
| source8 | 8 位源走旧入口，保持当前 16 | 16 | 380 |
| higher | 当前 32，保持 | 32 | 426 |
| keep | 已有内容 8，保留 | 8 | 472 |
| switch | 已有内容 8，切换 | 16 | 518 |

实际 GUI 中使用脚本调用相同的 JSX 导入函数，未在可见 CEP 界面手点确认按钮。用 replay.js 把真实 GUI 返回值输入面板控制器，replay.txt 验证自动切换显示“当前工程已切换到 16 位深度（16 bpc）”、32 位提示、8 位源无查询和文件前缀。tests/depth_panel.js 另覆盖取消、工程变化、已有文件、回滚及状态复位。importcheck/ 是额外的无界面验证。用户现场 live-imports.txt 也有 3 次成功记录，不能据此推断各次切换前的位深。

## 代码位置与限制

- `rebuild/enhance.py:401–410,551,594–599`、`rebuild/pipeline.py:173–177,227,246–250,290` 读取主文档，16 位 RGB 才传 BPC。记录 source_depth、requested_bpc、project_bpc、precision_mode。重建另记 raster_asset_bpc=8。
- `jsx/psd2ae_build.jsx:1385–1406` 在隔离检查通过后、首次导入前设值并回读。1375 和 1743 行保存前再验。`rebuild/bpc.py:2–7` 要求两次实际读回完整且为 16，缺失或不符不发布成功。
- `gui_worker.py:36,89–92,107–114,159–166,306–309` 与 `gui_adapter.py:426–433` 传递状态与素材精度。增强仍用 8 位补偿蒙版，rebuild 仍用 8 位 PNG。未做高精度 sidecar、蒙版、RGBA 导出或旧 native 支持。
- `ae_panel/js/main.js:149–228,590` 与 `ae_panel/index.html:48–53` 提供三选一。取消不创建 pending 标记，不发导入指令。`ae_panel/jsx/import_aep.jsx:120–153` 仅未命名且两个项目计数均为零才判空，执行时复核快照，切换后失败尝试恢复原位深。回滚失败明确提示。旧 psdImportTracked 协议保留。
- `jsx/psd2ae_build.jsx:191`、`gui_worker.py:339`（原 330）、`gui_adapter.py:294` 原逻辑保留。启动器、隔离、清理、版本对齐、.venv、CEP config.js 未改。gui-before.txt、gui-after.txt 记录原用户 GUI PID 105844 和启动时间 21:05:11 一致。未保存或关闭用户工程，未调用 newProject，独立 GUI 脚本只正常退出自己的测试实例。
- CEP 同步前核对与源码原件一致，已同步 4 个面板文件并复核哈希（cep-sync.txt）。已打开的旧面板需关闭重开才会载入更新。
- `python -m unittest discover -s psd_ae_parity/tests` 共 381 项，OK，跳过 18 项。tests.txt 保留 ResourceWarning。目录没有 Git 元数据，changes.diff 由修改前的 before/ 快照及新增文件生成。

