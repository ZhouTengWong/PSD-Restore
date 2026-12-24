# psd-ae-parity

当前面板以[安装与使用](../先看我-安装与使用.md)为准。入口为 `ae_panel/js/main.js` → `panel_session.py` → `gui_worker.py`。三种模式共用独立工程目录与自动对照。Windows 退出检测和回收站接口见 `panel_windows.py`。下文旧版 CLI 和 W5 面板记录保留供维护参考。

**PSD → After Effects 还原度校验与修复工具**：一个装在本机的命令行程序，把 PSD 导入本机 After Effects、渲染单帧、与 PSD 自带合成图做像素级比对，只在不让任何像素变差的前提下应用少数几条修复规则，最后产出 JSON 报告。

> 可直接转述的一句话：「它是跑在你自己 Windows 电脑上的本地命令行工具，用本机 After Effects 校验 PSD 导入后的还原度，并按零回归门控做有限修复；不联网、不用 AI 模型、不装 Adobe 插件、没有图形界面。」

## 1. 它是什么形式

| 维度 | 说明 |
| --- | --- |
| 形态 | 本地 CLI 程序 / Python 包 `psd_ae_parity`，命令行调用，产出 JSON、TIF、PNG、AEP 与日志 |
| Adobe 插件 | **不是 AE 插件，也不是 Photoshop 插件**；不往 Adobe 安装目录写任何东西 |
| 网页 / 在线服务 | **不是网页服务**，没有服务端、不联网、不上传任何文件 |
| 图形界面 | **无 GUI**；Windows 下可用两个 `.bat` 拖拽脚本代替手打命令 |
| AI 模型 | **不需要**任何 AI 模型或 API Key；判定全部来自 descriptor 规则与像素比对 |
| MCP | **可选的** stdio JSON-RPC 外壳，只给 AI 客户端用；不安装不影响任何 CLI 功能 |
| 运行位置 | 全部在本机：PSD 只读，AE 以 `-m -noui -r` 无界面独立实例启动 |

## 2. 它能做什么 / 不能做什么

能做：
- **descriptor 探测**：`psd-tools` 只读解析 PSD 图层 / 效果类 / 蒙版 / 混合模式，输出 `descriptor_full.json`。
- **AEP 生成 + 单帧渲染**：AE 内置 ExtendScript 导入 PSD 为 AEP 并 dump 结构 TSV，渲染基线帧 / 修复帧（1 帧，非整条时间轴）。
- **像素级 parity 报告 + 零回归门控**：MAE、SSIM(lum)、误差直方图、容差分布、alpha 统计；A/B 双口径，只有 `degraded_px == 0` 才接受动作。
- **产物清单**：扫描所有 AEP，按 summary JSON 证据标记 recommended / rejected 等状态。

不能做：
- 完整复刻 Photoshop 的所有图层效果 / 滤镜 / 智能对象行为；时间轴动画、关键帧、多帧序列或音视频输出。
- 任意颜色模式 / 位深（仅 RGB / GRAYSCALE、8-bit + embedded composite，其余 fail-closed 直接拒绝）；脱离本机 AE 运行 repair（`inspect` 可纯离线只读，修复链路必须有 AE 2027）。
- 修复 Photoshop rasterizer 与 AE rasterizer 的固有残差：那是两个渲染器的差异，也不会用补偿层去抹平。

## 3. 安装

前置条件：Windows（ExtendScript ES3 与 `AfterFX.exe -m -noui -r`）、Adobe After Effects **2027**（本机安装，不需要常驻打开）、Python **3.10+**（开发机 3.14.3）；普通用户环境还需要 PowerShell 5.1。

**分发单元就是 `psd_ae_parity/` 这一个目录**：包源码、5 个 JSX 模板、`config.json`、`mcp.example.json`、`pyproject.toml`、`README.md`、两个 `.bat` 全在里面。把整个目录拷给别人即可，**不需要** `output/` 里的实验产物。`pyproject.toml` 用 `package-dir = {"psd_ae_parity" = "."}` 把该目录本身映射成包，因此从**该目录内**执行安装：

```bat
cd <拷过来的 psd_ae_parity 目录>
python -m pip install .
```

**未发布到 PyPI**，只能本地安装。安装后得到 `psd-ae-parity` 命令。已实测构建出 `psd_ae_parity-0.1.0-py3-none-any.whl`（78,804 B / 25 个条目，含 12 个 `.py`、`config.json`、5 个 `.jsx`、`config_schema.json` 与 console script）。

免安装方式（推荐给只想先试一下的人；从该目录的**上一级**执行，或把该目录加入 `PYTHONPATH`）：

```bat
python -m psd_ae_parity.psd_ae_parity --help
```

### 给别人装的最短路径

1. 把 `psd_ae_parity/` 整个目录拷给对方（或直接把构建好的 `.whl` 给他）。
2. 对方装好 Windows + Python 3.10+ + Adobe After Effects 2027，再装 3 个依赖：`python -m pip install -r requirements.txt`（离线环境用预置 wheel）。
3. `cd <该目录> && python -m pip install .`，或使用上面的免安装方式。
4. 在他的工作目录跑一次 `psd-ae-parity init`。
5. 之后把 PSD 拖到 `inspect.bat` / `repair.bat`，或直接敲命令行 —— **全程不接 AI、不装 MCP、不联网**。

依赖只有 3 个：`psd-tools>=1.27,<2`、`Pillow>=10`、`numpy>=1.24`（见 `requirements.txt`）。**运行时**不联网、不下载、不执行任何第三方代码；仅在执行 `pip install .` 时，pip 按 PEP 517 在临时构建隔离环境里使用 setuptools/wheel，不会改动你已安装的 Python 环境。

首次配置：`config.json` 的 `env` 段写有本机绝对路径（AfterFX.exe、aerender.exe、PowerShell、Temp 根目录、headless 启动参数等）。可用环境变量 `PSP_AFTERFX_PATH` / `PSP_ENV_AFTERFX_PATH` 覆盖 AE 路径，也可用 CLI `--afterfx` / `--temp-root` 覆盖；`--config` 可指定另一份配置文件。优先级为：

```text
CLI 参数  >  PSP_* 环境变量  >  ./psd-ae-parity.config.json（init 生成的本机配置）
          >  config.json（随包附带的开发机默认值）  >  config.py 内置 DEFAULTS
```

**首次配置**：在你要长期运行命令的工作目录执行 `psd-ae-parity init`。它自动探测本机 `AfterFX.exe` / `aerender.exe` / PowerShell / Temp 路径并写出 `./psd-ae-parity.config.json`；此后所有命令自动优先读它，不必再带 `--config`。

```bat
psd-ae-parity init
psd-ae-parity init --dry-run
psd-ae-parity init --out "D:\my\config.json"
```

`--dry-run` 只看探测结果不写文件；`--out` 写到别处时需用 `--config` 引用。若本机没探测到 AE，配置仍会写出但命令返回退出码 3，需手动补 `--afterfx` 或 `PSP_AFTERFX_PATH`。

测试与 MCP 不引入额外依赖：测试用标准库 `unittest`，**不需要 pytest**；`mcp_server.py` 是纯 stdlib，零第三方依赖。

## 4. 日常使用（完全脱离 AI）

> **坑：全局参数必须放在子命令之前。** `--config` / `--afterfx` / `--temp-root` / `--profile` 是顶层参数，写在 `inspect`、`run`、`verify`、`manifest` 之后会报「无法识别的参数」。核心子命令 5 个：`inspect` / `run` / `verify` / `manifest` / `init`。

4 段可直接复制、各自独立运行的命令：

```bat
rem 1) 只读体检：不启动 AE，纯只读，最安全
psd-ae-parity inspect --psd "D:\design\a.psd" --out "D:\out"
rem 2) 完整修复：--profile safe 在 run 之前；--allow-ae 才真正启动 AE
psd-ae-parity --profile safe run --psd "D:\design\a.psd" --out "D:\out" --allow-ae
rem 3) 只验一帧 A/B：对已有帧做零回归，不碰 PSD、不启动 AE
psd-ae-parity verify --truth "D:\out\truth.png" --ref-frame "D:\out\ref.tif" --new-frame "D:\out\new.tif" --out "D:\out\verify.json"
rem 4) 产物清单：扫描 AEP 输出 recommended / rejected 清单
psd-ae-parity manifest --ae-root "D:\out\ae_parity" --out "D:\out\artifacts.json"
```

补充行为：`inspect` 只做 descriptor 探测 + 规则评估，可用 `--ae-tsv <已有 AE 结构 dump>` 打开可选 geometry 门控，**全程不启动 AE**；`run` 不加 `--allow-ae` 时只出 inspect 报告（verdict 为 `INSPECT_ONLY__AE_NOT_ALLOWED`），另可用 `--comp <顶层comp名>` 指定顶层 comp、`--skip-render` 只导入不渲染；`verify` 三张图依次为 truth / 基线帧 / 新帧，退出码 0 表示零回归通过、1 表示未通过；`manifest` 只读扫描 AEP 与 summary JSON，不启动 AE。

不想打字：把 `.psd` 拖到 `inspect.bat`（只读体检）或 `repair.bat`（完整修复，先弹醒目警告）图标上即可运行；两者输出都写在 bat 同目录的 `out\` 下。

批量跑同样无需 AI：用 Windows 任务计划程序定时调用上述命令，或用 PowerShell 循环遍历目录：

```powershell
Get-ChildItem "D:\design\*.psd" | ForEach-Object { psd-ae-parity inspect --psd $_.FullName --out "D:\out" }
```

## 5. 输出长什么样

目录布局：`13_toolchain_runs/<run_id>/{probe,aep,renders,report,log}/`，每次运行在 `--out` 根目录下新建一个带时间戳的 run 目录：

```text
<out>\13_toolchain_runs\<run_id>\
    probe\    descriptor_full.json, rules.json, geometry.json, truth_composite.png, *_structure.tsv, *_actions.txt
    aep\      *_import.aep, *_r1.aep, *_r7.aep ...
    renders\  *_baseline_00000.tif, *_r1_00000.tif ...
    report\   inspect.json, run_result.json, parity_baseline.json, parity_*.json
    log\      *_import.log, *_dump.log, *_render_*.log ...
```

关键文件：`descriptor_full.json`（完整 descriptor 探测结果）、`rules.json`（7 条规则命中与 `skip_reason`）、`geometry.json`（geometry 候选与 primary_plan）、`truth_composite.png`（PSD 自带合成图，作为 truth）、`*_import.aep`（导入生成的工程）、`*_baseline_00000.tif`（基线渲染帧；扩展名随 `config.json` 的 `render_template_preference` 为 tif 或 png）、`run_result.json`（总报告）、`parity_*.json`（各阶段 parity / 零回归）、`*.log`（AE 每次启动的日志）。

`run_result.json` 的 `verdict` 取值：`PASS`（至少一个动作过门控被接受）、`NO_ACTION_ACCEPTED`（跑完但无动作过门控，不是失败）、`INSPECT_ONLY__AE_NOT_ALLOWED`（未给 `--allow-ae`）、`IMPORT_ONLY__RENDER_SKIPPED`（`--skip-render`）、`FAIL_CLOSED`（descriptor 前置检查拒绝）、`TRUTH_EXPORT_FAILED` / `IMPORT_FAILED` / `BASELINE_RENDER_FAILED`（对应阶段失败，报告带 error / log_tail）、`NOT_RUN`（初始占位）。`verify` 输出的是 `pass: true/false` 而非 verdict；`geometry.json` 的候选另有 `APPLICABLE` / `NOT_APPLICABLE` 标记。

## 6. 规则与验收

注册表共 7 条规则，每条都走 `probe → applicability → action(plan) → gain(A/B gate)` 四段评估。

| ID | 判定（descriptor 条件） | action_status |
| --- | --- | --- |
| R1 | 可见层且 `fill_opacity == 0` | `IMPLEMENTED`（禁用该层，repair 可执行） |
| R2 | 图层含 `PatternOverlay` 效果 | `REQUIRES_STAGE_ADAPTER`（只探测 + 判定） |
| R3 | `GradientMap` 调整层 | `REQUIRES_STAGE_ADAPTER`（只探测 + 判定） |
| R4 | 含 `InnerShadow` / `Satin` 效果 | `REQUIRES_STAGE_ADAPTER`（只探测 + 判定） |
| R5 | 组级像素蒙版（`is_group` 且 `has_pixel_mask`） | `REQUIRES_STAGE_ADAPTER`（只探测 + 判定） |
| R6 | clipping 图层 | `PROBE_ONLY`（证据不足，永不自动修复） |
| R7 | geometry-only 组蒙版交集（组 + 像素蒙版 + 蒙版未禁用，再过 geometry 门控） | `IMPLEMENTED`（与已有 AE 矢量蒙版求交，repair 可执行） |

**诚实边界**：只有 **R1 与 R7** 的 repair action 真正可执行；R2 / R3 / R4 / R5 标 `REQUIRES_STAGE_ADAPTER`，R6 标 `PROBE_ONLY`。不动作的规则会写出机器可读的 `skip_reason`，不会假装动作跑过。

profiles：`detect`（只探测，`actions_enabled: false`）、`safe`（默认，启用可执行动作）、`r1_only`（仅 R1）、`strict`（额外要求基线帧 bit-exact）。用顶层 `--profile <name>` 切换。

零回归口径（不可调）：`E = |truth - render|.mean(2)`，`float64`；max 通道同理 `M = |truth - render|.max(2)`；`improved = E_new < E_ref - 1`、`degraded = E_new > E_ref + 1`（不是 `dE > 1`）；mean + max **双口径** `degraded_px == 0` 才算通过，再叠加 MAE 必须下降、SSIM(lum) 必须上升才接受动作，否则 `skip_and_record_reason`。禁止 oracle 补偿层、禁止把 truth 整图铺底、禁止 case 常数、禁止调阈值来「刷」指标。

## 7. 安全护栏与 P0

**用户正在打开的 GUI AE 工程不会被关闭、不会被保存、不会被覆盖。**

- 每次 AE 启动都是 `AfterFX.exe -m -noui -r` 的**独立无界面实例**，不复用、不附着到已有 AE 窗口；`suppress_dialogs` 保证无弹窗；已有输出目录禁止覆盖（`forbid_existing_output_overwrite`），PSD 全程只读。
- 启动前 preflight 会**冻结并无条件保护所有已存在 / 曾有窗口的 AE 进程**（按 PID 固定保护集），这些 PID 无论后来是否变成无窗口都不清理；清理阶段**只处理本次新启动、且始终无窗口的进程**（`kill_only_windowless` / `kill_only_new_windowless` / `protect_preexisting_pids` 均为强制项）。
- 一旦出现 `ISOLATION_ABORT`（隔离条件无法满足）立即退出本次运行，绝不关闭或保存任何用户 GUI 工程；同时 `never_new_project`，不会新建工程去顶替。

**P0 事故与修复**：旧清理逻辑仅凭 `MainWindowHandle == 0` 判断「无界面」，曾误杀一个带着未保存工作的 GUI AE 实例。现已改为上述 PID 固定保护集，并在 **5 次冷启动**中验证 GUI 进程被完整保留。这也是 `run` 默认不带 `--allow-ae`、必须显式授权才启动 AE 的原因。

## 8. MCP（可选，仅给 AI 用）

`mcp_server.py` 是零第三方依赖、纯 stdlib 的 **stdio JSON-RPC 2.0** server，暴露 5 个 tools：`psd_ae_status` / `psd_ae_inspect` / `psd_ae_run` / `psd_ae_verify` / `psd_ae_manifest`。`mcp.example.json` 是接入示例：把其中的 `psd-ae-parity` 条目**合并**（不要覆盖其它 server）到 `~/.workbuddy/mcp.json` 并信任该 server，AI 客户端即可调用。

**不装也能用**：MCP 是可选外壳，CLI 的 5 个子命令、bat 拖拽、任务计划程序全部不依赖它；不安装 MCP 不影响任何 CLI 功能。

server 默认**不启动 AE**；`psd_ae_run` 要真正跑完整链路，必须同时满足调用方传 `allow_ae=true` **且** server 启动环境里 `PSP_MCP_ALLOW_AE=1`。该变量默认 `0`，此时 `psd_ae_run` 退化为 inspect-only 并给出安全替代建议。`psd_ae_status` / `inspect` / `verify` / `manifest` 都不需要 After Effects。

## 9. 已知限制

- **单帧**：只渲染第 1 帧做 A/B，不处理时间轴 / 关键帧 / 动画。
- **输入受限**：仅 RGB / GRAYSCALE、8-bit，且必须有 embedded composite；不满足即 `fail-closed` 直接拒绝，不做猜测性兼容。
- **平台绑定**：Windows + Adobe After Effects 2027（ExtendScript ES3 + `AfterFX.exe -m -noui -r`），其它平台 / AE 版本未验证。
- **规则覆盖有限**：R2–R5 的 action 仍是 `REQUIRES_STAGE_ADAPTER`，R6 是 `PROBE_ONLY`，注册表命中不等于会修复；repair 链路必须有本机 AE 且显式 `--allow-ae`（`inspect` / `verify` / `manifest` 可纯本地只读）。
- **只有一个入口**：工具是 AE 的 CEP 面板（见第 11 节），没有独立窗口、没有单独运行模式。`启动工具.bat` / `gui_app.py` 已按用户 17:04 要求删除；CLI 仍是权威内核，但只被面板后台调用。结果仍以 JSON / TIF / PNG / AEP / LOG 文件形式落盘。
- **依赖本机 Python 运行环境**：需要 `psd-tools` / Pillow / numpy。Windows 可能把 `python` 解析到 Microsoft Store 的 0 字节别名快捷方式（报 "Python was not found"），因此所有 bat 都不直接信任 PATH 里的 `python`，而是由安装器探测一个真正带依赖的解释器并记到 `runtime_python.txt`（见第 11 节）。分发给别的机器时该文件不会随包携带，会在首次安装时重新生成。

## 10. 许可边界与开发 / 测试

许可边界：只使用 Python 标准库 + 本机安装的 `psd-tools`(MIT) / Pillow / numpy + After Effects 内置 ExtendScript；不安装、不复制、不执行第三方代码；外部文档只读；**PSD 全程只读**。没有联网、没有遥测、没有在线服务。

测试用标准库 `unittest`（**不需要 pytest**）：`python -m unittest discover -s psd_ae_parity/tests -v`。全量回归 `Ran 48 / OK (skipped=2)`（其中面板链路无头验收 32 项）；2 个 SKIP 是 L1 冷启动 AE 用例，需环境变量 `PSP_ALLOW_AE=1` 显式开启后才执行。

开发机实测（供对照，不是承诺）：主样本 `标点.psd` MAE `0.3513` / SSIM `0.99894`；out-of-sample `局内.psd` 冷启动 L1 MAE `0.3981 → 0.3106`、SSIM `0.99150`、`degraded 0`、`improved 2240`，且与历史 golden 逐像素一致。

## 11. AE 内嵌面板（唯一入口）

双击**一次** `装在AE面板.bat` → 重启 AE → 「窗口 > 扩展 > PSD 还原」→ 停靠好；之后每次开 AE 面板就在那儿，不用再打开任何别的窗口。

- **运行环境自动找（2026-12-02 修复）**：Windows 的 `python` 常指向 Microsoft Store 的 0 字节别名（双击会报 `Python was not found`），系统里另装的 Python 3.10 也可能没装读 PSD 的库。安装器会依次探测候选解释器、跳过 Store 别名、实际执行 `import psd_tools, PIL, numpy` 验证，把第一个可用的绝对路径写入 `runtime_python.txt`；`panel_worker.bat` 复用同一解释器并改用同目录的 `pythonw.exe`（无黑窗）。找不到时明确打印 `INSTALL FAILED / Nothing was installed`，不会再出现「失败后仍报装好了」。该文件是本机专用，`pyproject.toml` 已排除，不会随 wheel 分发。
- **本机实机验证**：在真实 `cmd.exe` 环境（不是开发用的 Bash 环境）跑过探测 → 命中 `Python 3.14.3`（`psd-tools 1.27.0`）；`--dry-run` 返回 `deps_missing=[]`、`PlayerDebugMode` 三版全 1；`panel_worker.bat` 用 `pythonw` 对 `标点.psd` 跑出 `660 层 / FINISHED=1`，全程 0 次启动 AE。

- 面板是真 **CEP 可停靠面板**（`ae_panel/CSXS/manifest.xml`：`Type=Panel`、`AutoVisible=true`、`Menu=PSD 还原`、`Host AEFT [17.0,99.9]`、`--enable-nodejs --mixed-context`），不是菜单里一个「去打开外部窗口」的按钮。界面有：拖 PSD 进来 / 选一张、看一眼、顺便修一下（附「修什么」）、进度、0–100 分、一句结论 + 下一步、导入工程 / 看报告 / 刷新 / 再来一张。
- 安装到用户级 `%APPDATA%/Adobe/CEP/extensions/com.psdparity.panel/`：本轮只读核实本机 `CSXS.10/.11/.12` 的 `PlayerDebugMode` 全为 `1`、`Pref_SCRIPTING_FILE_NETWORK_SECURITY=1`、两处 CEP extensions 目录存在、且已有可复用的现成扩展骨架 → **不需要管理员、不改注册表、不覆盖已有扩展**。安装器只读检查这些值，绝不写注册表。
- **分工（重要）**：面板只负责显示与触发，**不读取、不新建、不打开、不保存、不关闭当前工程**（W5 起唯一例外是用户点「导入工程」时，`ae_panel/jsx/import_aep.jsx` 只对已打开的工程调一次 `importFile`，做好的 .aep 会进到一个以 PSD 命名的文件夹，重名自动加 (2)）；它用 CEP 内置 Node 起一个无窗口的 `panel_worker.bat` → `gui_worker.py` → CLI → 独立的 `AfterFX -m -noui -r`。进度与结果走 `panel_state.txt`（扁平 `KEY=VALUE`，不需要任何 JSON 库）；面板不再显示预览图（W5 已删除）。P0 的 PID 保护架构完全不变。
- **为什么不用 ScriptUI 面板**：本机 `mcp-bridge-auto.jsx` 虽在 `ScriptUI Panels/` 里，却是 `new Window("palette")` 浮动窗口、`thisObj instanceof Panel` 0 命中，重启会另弹一个独立窗；`app.scheduleTask` 只在 AE 空闲时执行、停靠面板 `onClose` 不触发，`system.callSystem` 又是同步返回。都不满足「开 AE 就有面板」。
- **未实机验证**：本轮没有启动 AE，所以「AE 2027 是否仍加载 CEP」「重启后面板是否自动出现」「文件对话框能否拿到完整路径」三点待你装完重启确认。装不上或没出现时，重新运行 `装在AE面板.bat` 安装器再试，或查看 `output/ae_parity/13_toolchain_runs/panel_install.json`。
- 只读预检：`python -m psd_ae_parity.panel_installer --dry-run`（不写任何用户目录，打印目标路径、当前解释器 `python`、缺失依赖 `deps_missing`、调试模式状态、将写入的文件清单）。若 `deps_missing` 非空，先用该解释器运行 `python -m pip install -r requirements.txt`。
