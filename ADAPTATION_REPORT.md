# 适配报告 · PSD-Restore v3.0.3 在 After Effects 2024–2026 与 16 位工程上的适配

日期：2026-12-24 · 平台：Windows · 审阅对象：源码维护者 / PR reviewer

> 面向使用者的变更说明见 [更新报告](UPDATE_REPORT.md)。本文记录设计决策、改动位置、验证方法与证据边界。
>
> **核心事实：只有一套工具。** 版本标记已由上游 `3.0.2` 更新为 `3.0.3`，一个 `psd_ae_parity` 源码树、一个 CEP 扩展 ID `com.psdparity.panel`、一个 `.venv`。「V1–V5」是五轮修复报告编号，不是五个发行版；2024/2025/2026 的兼容通过运行时检测实现，没有三份代码。

## 一、目标与范围

| 编号 | 目标 | 状态 |
|---|---|---|
| V1 | AE 2024/2025/2026 三版本 V3 还原可保存、可导入 | 完成 |
| V2 | 所有产出 AEP 的模式自动对齐当前面板宿主 AE 版本 | 完成 |
| V3 | PNG 分层导入的剪贴组、有效可见性、蒙版坐标保真 | 完成 |
| V4 | Photoshop 色阶智能滤镜 `Lvls` 还原 | 完成 |
| V5 | 16 位 PSD → 16 bpc 工程、位深提醒、GUI 导入策略、A/B 兼容 | 完成 |

## 二、兼容性矩阵

| 能力 | AE 2024 `24.4.1x2` | AE 2025 `25.0x53` | AE 2026 `26.5.3x9` |
|---|---|---|---|
| V3 还原（`MODE=NATIVE_ENHANCE`） | ✅ | ✅ | ✅ |
| PNG 分层导入（rebuild） | ✅ | ✅ | ✅ |
| 后台宿主版本自动对齐 | ✅ | ✅ | ✅ |
| 16 位 PSD 增强还原 | ✅ | ✅ | ✅ |
| 16 位 PSD 分层重建 | ✅ | ✅ | ✅ |
| 生成 AEP 独立重开位深 | 16 bpc | 16 bpc | 16 bpc |
| A/B 首帧对照（16 位源） | ✅ | ✅ | ✅ |
| 8 位主样本首帧评分 | 99 | 99 | 99 |
| 空工程初始位深实测 | 16 | 16 | 16 |

评分明细：双生共斗背景 99 / 99 / 99（`full_gt16_pct` ≈ 0.594%）；UC app icon原始 75 / 75 / 75；冯宝宝-icon 57 / 56 / 56（16 位新增基线）。`full_gt16_pct` 中的 16 是 0–255 差值阈值，与工程 bpc 无关，保持历史可比。

## 三、版本检测机制（不是多份代码）

1. **JSX 运行时分支**：`jsx/psd2ae_build.jsx:191` 定义 `var MENU_COMMANDS = parseInt(app.version, 10) === 27;`。仅 AE 2027 走 `app.executeCommand(2080)` 菜单预热、文字转换、样式新增等路径；24–26 跳过这些在 headless 下会让进程退出的命令，保留 Adobe 原生导入结果并写 `V3 KEEP ... headless ... unavailable` 日志。
2. **宿主进程祖先链**：`panel_windows.py::ae_pid()` / `ae_exe_path()` 通过 `QueryFullProcessImageNameW` 找到「AfterFX.exe(GUI) → CEPHtmlEngine → panel_session.py → gui_worker.py」这条链上的 GUI AE 可执行文件。
3. **分流前对齐**：`gui_worker.py:339` 在模式分流前调用 `align_headless_to_gui()`，写入 `PSP_ENV_AFTERFX_PATH` / `PSP_ENV_AERENDER_PATH`。`gui_adapter.py::_ensure_config()` 与 `rebuild/compare.py::_render()` 的独立子进程也各自对齐。
4. **配置优先级**：`config.py::load_config()` 为 `DEFAULTS → local_config_path() → DEFAULT_CONFIG_PATH → PSP_* 环境变量 → overrides`；`ae_headless.py::write_config()` 把字典写成 `KEY|VALUE` 行供 JSX 的 `cfg(k)` 读取，新增键无需改底层。
5. **护栏单测**：`test_panel.py` 禁止 `gui_worker.py` 出现 `AfterFX.exe` / `aerender.exe` 字面量，进程路径逻辑集中在 `panel_windows.py`。

## 四、改动清单（按轮次）

### V1 — 三版本基础适配
`jsx/psd2ae_build.jsx` 增加 `MENU_COMMANDS` 分支与 `V3 IMPORT COMP_CROPPED_LAYERS` 日志；`v3Import()` 保留 `ImportAsType.COMP_CROPPED_LAYERS` 的原生导入结果。三版本 `status=saved` / `returncode=0` / `SAVED` + `DONE` / 无 `ERROR @line`；单测 361 → 365。

### V2 — 宿主版本对齐
`gui_worker.py` 把对齐提前到 `main()` 模式分流前；`panel_windows.py` 新增 `align_headless_to_gui()`；`gui_adapter.py::_ensure_config()` 优先读 `PSP_ENV_AFTERFX_PATH`；`rebuild/compare.py` 缓存未命中前对齐。修复 AE 2026 保存的 AEP 无法在 AE 2024 GUI 导入的问题。单测 368。

### V3 — 剪贴与可见性
`rebuild/plan.py::_smart_assets()` 保留嵌入 PSB 的父子树、剪贴标志、有效可见性与独立蒙版，嵌入节点用负 ID 隔离；`jsx/psd2ae_build.jsx` 修 `kind === "precomp"` 智能对象全画布蒙版坐标偏移（+84, −54），改用合成中心。三版本 87 → 95，`full_gt16_pct` 12.701% → 4.84%。

排查中证伪了「主文档可见性被系统性改变」：两个同名「图层 1015」（17237 可见 / 17195 隐藏）在 AE 中分别对应 `enabled=true/false`，两处表面差异来自 `· 剪贴组` 内层 base 的口径差异。

### V4 — 色阶智能滤镜
`rebuild/extract.py` 的 `FILTER_TYPES` 注册 `"Lvls": "levels"`，新增 `_levels_params()` 遍历 `Adjs` / `Chnl` / `Inpt` / `Gmm` / `Otpt`；`rebuild/plan.py::smart_filter_rows()` 的 levels 分支按既有 A 行协议生成 `ADBE Easy Levels2`（参数 3/4/5/6/7 为输入黑、输入白、灰度系数、输出黑、输出白），保持 `stored_first` 顺序与实例层隔离。未改 JSX。三版本 95 → 99，`smart_filters=6`、A 行 12、`ADJUST_FX ok=12 fail=0`；单测 374。

探针 `ADBE Easy Levels2` 有 10 个参数，保存重开后需刷新通道（属性 1 在 1→2→1 切换）才能正确回读。

### V5 — 位深跟随与 GUI 导入策略
本轮差异见 [changes.diff](reports/evidence/changes.diff)（13 个文件，含 2 个新增），为**本轮**改动，不是五轮累计差异：

| 文件 | 作用 |
|---|---|
| `jsx/psd2ae_build.jsx` | `MAIN()` 分流前按 `cfg("BPC") === "16"` 设 `app.project.bitsPerChannel = 16` 并读回；1375 / 1743 两个保存点前再校验；写 `BPC actual=16` / `BPC before_save=16` 日志 |
| `rebuild/bpc.py`（新） | `verify_depth()` 要求两次读回完整且为 16，否则不发布成功 |
| `rebuild/enhance.py` | `prepare()` 接受 RGB 8/16；16 位报告 `source_depth` / `requested_bpc`；`build()` 条件注入 `BPC=16` |
| `rebuild/pipeline.py` | rebuild 从 `scene["document"]["depth"]` 取位深，注入 `BPC`，记录 `project_bpc` / `raster_asset_bpc=8` |
| `rebuild/compare_preview.py` | 16 位 RGB 且兼容预览可用时接受；仅在源 ICC 明确 sRGB、AE 帧无 ICC 标签时按 sRGB 比较数值 |
| `gui_worker.py` / `gui_adapter.py` | `KEYS` 增 `SOURCE_DEPTH` / `PROJECT_BPC`；成功态 `STRUCTURE` 加「工程 16 位（16 bpc）」；传递 `depth_info` |
| `ae_panel/jsx/import_aep.jsx` | 新增 `psdDepthSnapshot()`（`DEPTH|bpc|empty/busy|token`）与 `psdDepthImport()`；执行时复核快照，仅 `change && original === 8` 切 16，失败回滚；旧 `psdImportTracked()` 协议保留 |
| `ae_panel/js/main.js` / `index.html` / `js/compare.js` | `depth16` 判定、三选一确认、提示文案、A/B 假设说明 |
| `tests/test_project_bpc.py` / `tests/depth_panel.js`（新） | 位深分支、JSX 读回失败、8 位无额外日志、面板确认契约 |

状态文件 `panel_state.txt` 新增 `SOURCE_DEPTH` / `PROJECT_BPC`；`StateMirror.__init__` 每次运行清空全部 KEYS，不会残留上一次转换的位深状态。

## 五、隔离护栏与不变量

- 不调用 `app.newProject()`（`ae_headless.py` 对模板做 `never_new_project` 源码扫描）；不打开、保存、关闭用户工程；不触碰渲染队列。
- 不杀 GUI AE；只清理自己启动的无窗口 PID；`SerialHeadless` 保证一次只有一个自启的 headless AE；`ISOLATION_ABORT` / `gui_unchanged` / `protected_pids` 作为发布条件。
- 启动器、隔离、清理、版本对齐、`.venv`、CEP `config.js` 模板未改；`jsx/psd2ae_build.jsx:191`、`gui_worker.py:339`、`gui_adapter.py:294` 的原有逻辑保留。
- 原用户 GUI PID 105844（AE 2025，21:05:11）在全部测试前后一致，独立 GUI 测试实例正常退出。见 [gui-before.txt / gui-after.txt](reports/evidence/gui-after.txt)。

## 六、验证方法与证据

完整 `output/` 约 19 GB，**未随包分发**；本包 `reports/evidence/` 只保留小型文本文件，供审阅核对。

| 证据 | 内容 |
|---|---|
| [verified.json](reports/evidence/verified.json) | 15 个最终案例的版本、AEP、STRUCTURE、评分、独立重开位深 |
| [reopen.txt](reports/evidence/reopen.txt) | 三版本各 6 份 AEP 独立进程重开，全部 `REOPEN_BPC=16` |
| [probes.txt](reports/evidence/probes.txt) | 三版本空工程 `INITIAL_BPC=16`、赋值与重开探针 |
| [importcheck.txt](reports/evidence/importcheck.txt) | 独立 AE 2025 GUI 六个导入分支（auto / same / source8 / higher / keep / switch）全部 `OK` |
| [replay.txt](reports/evidence/replay.txt) | 真实 GUI 返回值输入面板控制器后的提示文案 |
| [tests.txt](reports/evidence/tests.txt) | 381 项 OK（skipped=18） |
| [cep-sync.txt](reports/evidence/cep-sync.txt) | 四个面板文件同步到 CEP 安装目录后的哈希核对 |
| [ab.txt](reports/evidence/ab.txt) | 16 位源 A/B 对照与缓存命中情况 |
| [changes.diff](reports/evidence/changes.diff) | V5 本轮改动差异（由改前 `before/` 快照生成，目录无 Git 元数据） |

复跑命令：

```bash
python -m unittest discover -s psd_ae_parity/tests
```

GUI 导入策略的六个分支中，`source8` 用 8 位 AEP 走旧 `psdImportTracked` 导入到 16 bpc 工程，返回 `OK` 且工程仍为 16 —— 说明 **16 位工程可以导入 8 位 PSD 生成的 AEP，位深不构成限制**。AE 的 `bitsPerChannel` 是工程级属性，素材精度可以低于工程精度。

## 七、风险与未覆盖范围

1. **本机空工程默认 16 bpc**：三版后台空工程、V4 历史工程、本次 8 位主样本独立重开均为 16 bpc。8 位路径按硬约束未显式设 8，所以生成的 AEP 在本机是 16 bpc；要保证 8 位源必出 8 bpc AEP，需另行决定是否显式赋值并重测评分。
2. **像素精度上限**：补偿蒙版为 8 位灰度 PNG，rebuild 素材为 8 位（psd-tools 的 `pil_io.py` 对 16 位通道做 `I;16B → point(x*1/256).convert("L")`）。16 bpc 工程只提高合成运算精度，不恢复低位细节。A/B 预览按 8 位比较，已在 `js/compare.js` 明示假设。
3. **未覆盖**：高精度 sidecar / `Tag.LAYER_16` / `Tag.LAYER_32` 蒙版重组、16 位 RGBA 导出、旧版 `native` 链路（`descriptor.py` 的 `NON_8BIT_DEPTH` 硬拒仍存在）、`jsx/import_psd.jsx` 独立导入入口。
4. **交互验证边界**：未在三个版本的可见 CEP 面板里分别手点确认按钮；确认与提示由 `tests/depth_panel.js` 及真实返回值回放覆盖。已打开的旧面板需关闭重开才加载新版。
5. **文案边界**：`main.js` 的 `notes` 映射没有 `'16'` 键，16 位源导入已是 16 bpc 的工程时提醒只在 `STRUCTURE` 中。
6. **回退能力**：原地迭代，没有多版本可切换回退；只有 `jsx/psd2ae_build.jsx.bak` 与 `output/bpc-v5/before/` 快照可回看（均未随包分发）。

## 八、历史报告

- [V1 · AE 2024–2026 适配](reports/ADAPT_REPORT.md)
- [V2 · 宿主版本对齐](reports/ADAPT_REPORT_V2.md)
- [V3 · PNG 分层导入的剪贴与可见性](reports/ADAPT_REPORT_V3.md)
- [V4 · Photoshop 色阶智能滤镜还原](reports/ADAPT_REPORT_V4.md)
- [V5 · 16 位 PSD 与 AE 工程位深](reports/ADAPT_REPORT_V5.md)
