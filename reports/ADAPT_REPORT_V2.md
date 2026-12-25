# PSD-Restore v3.0.2 面板宿主版本适配复核

2026-12-24，Windows。以下相对路径从工具根目录计算。测试源为 `F:\UI\38PVE玩法背景视频\素材\双生共斗背景.psd`，946,290,883 字节。

## 原因与改动

复查源文件旁的 `双生共斗背景_AE (4)\05_Work\panel_state.txt` 可见 `MODE=rebuild`、52 个合成、219 层。对应 `04_Reports\20261224_183128_d21d2204_build.log` 首行是 `0.0s | START ae=26.5.3x9 tag=build`。旧版仅在 enhance 分支设置覆盖变量。rebuild 和 native 在另一个分支启动 CLI，继承不到覆盖值，实际使用了配置中的 2026。旧 AEP 仍由 2026 保存，需重新转换。

- `psd_ae_parity/gui_worker.py` 在模式归一化后、分流前对齐一次。enhance 继续把说明写入 report.txt。rebuild 和 native（含旧参数 --repair 1）分别通过 GuiAdapter 启动 rebuild 和 --profile safe run，沿用子进程继承环境的机制。inspect 不调用版本探测。
- `psd_ae_parity/panel_windows.py` 保留原有祖先链和 QueryFullProcessImageNameW 校验。找到宿主后按实际安装路径设置 PSP_ENV_AFTERFX_PATH，同目录有渲染器时设置 PSP_ENV_AERENDER_PATH。即使主程序已匹配也校准渲染器，并清除本进程相应短别名，避免配置解析受环境变量顺序影响。未找到宿主时不改环境。每次转换都是独立进程。
- `psd_ae_parity/gui_adapter.py` 预检优先检查覆盖路径，避免配置中旧路径失效时拦截可用的面板宿主。
- `psd_ae_parity/rebuild/compare.py` 独立对照由 compare.js 另起进程，缓存未命中才在渲染前对齐，读取已有 AEP 并导出首帧。enhance 的 --prepare-ab 复用构建实例。
- `psd_ae_parity/tests/test_panel_host.py` 新增 4 项测试，覆盖适配器和旧别名、enhance 预生成对照、独立对照、无宿主回退。

安装目录的配置指向本工具根，下一次新建转换任务即可使用。本次没有更改 CEP 脚本、导入错误文案、配置文件、构建 JSX、隔离与串行控制代码。未新增导入前的版本拦截。

## 验证方法

证据根目录为 `output/align-v2/`。已安装面板的 import_aep.jsx 与源码 SHA-256 相同。ancestor.json 记录了将查询起点设为实际面板 CEP 进程 113392 后，沿真实系统快照找到 GUI 104464 及两个 2024 可执行路径的结果。命令行自身无 AE 祖先，读到 2026。

实测从命令行进入 gui_worker.main。r24 仅替代 ae_pid 返回值，使用 PID 104464 实查路径。其余 2024 用例把测试进程的父节点接到系统快照中实际的面板 CEP 节点，执行原有祖先遍历。2025 仅替代宿主路径查询结果，2026 使用无宿主回退。所有构建、保存和导入均调用本机真实 AE。protected_pids 表示启动前要保护的 GUI，与选版逻辑独立。2025 和 2026 测试期间保留的也是 2024 GUI，未打开这两版 GUI。

导入在另一个同版本空白 headless 实例运行原版 psdImportAep，实际执行 proj.importFile(io)，记录返回值、项目项数、合成、图层和缺失素材。探针使用 AEHeadless 和 SerialHeadless，命令为 `AfterFX.exe -m -noui -r <ASCII JSX>`，路径经百分号编码。探针额外核验本次启动的环境令牌和空工程。没有在用户未保存的 GUI 工程中点击导入，未验证 CEP 按钮交互或现有项目重名时的布局。

## 实测结果

下表路径相对证据根目录。每个用例的 import.json 记录实际启动命令、导入输出及前后 GUI 快照。evidence.json 汇总了工程、日志相对路径和检查值。

|模式|构建日志首行|AEP|字节|同版本导入结果|
|---|---|---|---:|---|
|rebuild 2024|`0.0s \| START ae=24.4.1x2 tag=build`|`r24/01_Project/20261224_183923_9b971eac_rebuild.aep`|5,815,018|OK，271 项|
|enhance 2024|`0.0s \| START ae=24.4.1x2 tag=`|`e2024/01_Project/双生共斗背景_V3.aep`|4,261,888|OK，204 项|
|native 2024|`0.0s \| START ae=24.4.1x2 tag=20261224_184433_aca8bc54 run=20261224_184433_aca8bc54`|`n24/01_Project/20261224_184433_aca8bc54_import.aep`|3,492,912|OK，140 项|
|enhance 2025|`0.0s \| START ae=25.0x53 tag=`|`e2025/01_Project/双生共斗背景_V3.aep`|4,838,694|OK，204 项|
|enhance 2026|`0.0s \| START ae=26.5.3x9 tag=`|`e2026/01_Project/双生共斗背景_V3.aep`|5,025,999|OK，204 项|

五组保存和导入的 protected_pids 均为 [104464]，gui_unchanged=true，isolation_abort=false。每个构建日志都有 SAVED、DONE 和 QUIT。每次导入均记录 missing=0、DONE，返回码 0。最后仅剩原 GUI 进程。请保留工程旁的素材目录和原 PSD。

- rebuild 的 `r24/04_Reports/20261224_183923_9b971eac_build.log` 显示 COMPS created=52、LAYERS total=219、placeholder=0。首帧评分 87。导入探针遍历整个项目计得 53 个合成、279 层，与构建过程中的计数口径不同。此验证针对版本兼容和可导入性，不保证像素完全一致。
- native 的原始日志为 `n24/02_Footage/13_toolchain_runs/20261224_184433_aca8bc54/log/20261224_184433_aca8bc54_import.log`。NO_ACTION_ACCEPTED 表示没有采用后续修复，面板交付原生导入工程。native 和 rebuild 从原始日志旁的 .headless.json 读取 gui_before 的 PID，从 04_Reports/run_result.json 读取 gui_unchanged。
- enhance 的日志和保护记录分别在各用例的 04_Reports/build.log 与 result.json。2024 同步对照 ab_prepared=true。另用 ab.py 调用独立对照的 _render，ab.txt 记录解析到的 2024 路径，e2024/ab-check/compare_render.log 以 DONE 结束，输出 3312×1440 的 RGB + Alpha TIFF，19,097,492 字节。
- 全量单测运行 365 项，OK (skipped=18)，退出码 0，见 tests.txt。输出中有文件未关闭的 ResourceWarning。

## 命令与复跑

在工具根 PowerShell 顺序执行。以下为本次参数。复跑时保留原证据，把五个用例名换成新名称并保持末尾两位为对应版本号，所有命令同步替换。build.py 对名称 r24 使用直接 PID 探针，其他 2024 名称自动从该 GUI 查找已打开的 PSD 面板 CEP。重启后按实际进程更新两个 PID。2025 和 2026 不依赖 PID。已有证据可只执行 evidence.py 复查。

```powershell
$env:PYTHONPATH = $PWD.Path
$py = '.venv\Scripts\python.exe'
$d = 'output/align-v2'
& $py -m unittest discover -s psd_ae_parity/tests
& $py -X utf8 "$d/ancestor.py" 113392
& $py -X utf8 "$d/build.py" 2024 rebuild r24 104464
& $py -X utf8 "$d/build.py" 2024 enhance e2024 104464
& $py -X utf8 "$d/build.py" 2025 enhance e2025 104464
& $py -X utf8 "$d/build.py" 2026 enhance e2026 104464
& $py -X utf8 "$d/build.py" 2024 native n24 104464
& $py -X utf8 "$d/check.py" r24 e2024 n24 e2025 e2026
& $py -X utf8 "$d/ab.py" e2024 104464
& $py -X utf8 "$d/evidence.py" r24 e2024 n24 e2025 e2026
```

若实际面板的进程祖先链中断或 Windows 拒绝读取路径，按要求静默回退，此时本机默认仍是 2026。可从本次转换日志的 START ae= 直接核对实际保存版本。旧任务的导入按钮仍指向旧工程。
