# V3 · PNG 分层导入的剪贴与可见性

2026-12-24，测试文档为 `F:\UI\38PVE玩法背景视频\素材\双生共斗背景.psd`，3312 × 1440。证据均相对 [output/visibility-v3](output/visibility-v3/)，保留各工程的相邻素材目录。旧工程为素材目录下 `双生共斗背景_AE (5)/01_Project/20261224_184909_c08954dc_rebuild.aep`，以 2024 独立进程打开，未保存改动。

## 结论和证据边界

主 PSD 两个 1015 的有效显示状态正确。原工程确实有剪贴失效，最严重的情况发生在嵌入的 PSB 中。旧实现把隐藏的基底组丢掉了，它上方的剪贴层却进入了可见的合成。还有一处独立错误，智能对象自带的像素蒙版会跟随内容中心发生平移。两处均已修复。保留可编辑图层和调整层，未用整图真值覆盖输出。

### 旧首帧的空间分布

用 `psd.py` 从 PSD 重读图层和对应 PSB。用 `check.py old24` 通过 app.open 打开用户指定 AEP，导出全部图层和引用 ID 到 [state.log](output/visibility-v3/old24/state.log)。`analyze.py` 采用 pipeline.load_rgba 读取 AE 原始预乘 TIFF，参考图 alpha 全为 255。RGB 三通道绝对差最大值严格大于 16 才计入。4,769,280 像素中 605,746 超阈值，12.7010%，RGB MAE 9.1029，最大值 172。下表按左上为原点，每格 552 × 360，区间右、下端点不含。

|y ＼ x 起点|0|552|1104|1656|2208|2760|
|---|---:|---:|---:|---:|---:|---:|
|0–360|2300|8832|1901|43346|0|0|
|360–720|0|1605|73769|150449|28051|0|
|720–1080|0|19833|115842|111498|33450|72|
|1080–1440|0|0|6718|8080|0|0|

[绝对差放大三倍](output/visibility-v3/old24/diff3.png) · [阈值图](output/visibility-v3/old24/gt16.png) · [叠加图](output/visibility-v3/old24/map.png)。叠加图红通道表示超阈值，青色表示可见剪贴组 alpha 非零。11 个外层剪贴组有 5 个关闭。其余 6 个在主画布上均为原位、无缩放，以隔离渲染的 alpha 并集估计可能影响范围，未扣除父级蒙版或上层遮挡。并集 1,169,748 像素，覆盖 505,277 个差异像素（83.41%），外部 100,469。各组交叠，不能直接相加，也不能把交集当成因果贡献。

|旧 AE 合成 ID / 基底|边界 [左,上,右,下)|alpha > 0|与差异交集|
|---|---|---:|---:|
|301 / 1034|675,860,2690,1416|518630|42762|
|289 / 1024|1308,904,2278,1223|29124|14400|
|325 / 17292|1221,640,2618,1270|564476|243181|
|373 / 1017|2186,667,2505,923|30016|4194|
|433 / 组 1|1173,562,1676,1027|232907|195768|
|409 / 1000|1654,255,2201,630|183342|147191|

### 逐变量实验

各次实验仅在独立进程内改变开关或坐标。对照帧由同一旧 AEP 重渲，和原首帧有少量阈值波动。明细在 [metrics.txt](output/visibility-v3/old24/metrics.txt)，每个实验保留源 JSX、日志及 TIFF。下列实验之间存在交互，不叠加计算贡献。

|实验与文件前缀|超阈值像素|RGB MAE|
|---|---:|---:|
|old24/control 重渲|605757|9.1028|
|old24/noclip 关闭所有可见剪贴组，含基底|414055|6.6332|
|old24/noadjust 关闭启用的调整层|606795|9.2822|
|old24/nododge 关闭颜色减淡层|605613|10.4076|
|oldtestB24/center 只纠正 11 张蒙版位置|556089|8.8885|
|oldtestB24/centerNoAdj 再关调整层|569976|9.1084|
|oldnest24/hiddenbase 只关闭失去隐藏基底的 5 层|301877|3.7699|
|oldnest24/nested 再对 17239.psb 的 4 个剪贴层开启保留透明度|284047|3.5863|

1. 对照 [psd.json](output/visibility-v3/psd.json) 和 oldnest24/state.log 的 BASEOFF 行。17240.psb 的根级 1015、1016 以及 17244.psb 的 12、13、15 均剪贴到各自下方隐藏的「组 1」。这些层自身可见，祖先也可见，但剪贴基底不可见。旧版把它们当普通图层。两个对象单独渲染基底时，在 PSD 对象缓存 alpha 为零而 AE alpha > 16 的像素分别有 141,522 和 207,599。关闭 5 层令原首帧 306,821 个坏点恢复、2,952 个新点越阈。另一个对象 17239.psb 的 4 层应剪贴到可见的「图层 993 拷贝」。这些不是主 PSD 的 39 个剪贴层。
2. 旧版 17292 的蒙版坐标应为 [1137,694,2534,1324)，实际偏移 (+84,−54)。全画布素材中心应为 (1656,720)，旧版用了 (1740,666)。旧基底与 matte_17292.png 的 alpha 差 >16 有 324,333 像素，校正后的组输出为 0。完整 11 项见 oldtestB24/state.log 的 SHIFT。首轮 oldtest24 未写 DONE，已弃用，改为按 MATTE 图层直接操作后重测成功。
3. 比较每个可见剪贴组合成的完整输出和只开最底基底的输出（保留其 track matte 绑定），全部最大 alpha 差仅 1，基底透明区没有 RGB >16 的输出。图层 1011 在同一层同时有 Alpha Matte 和 preserveTransparency，调整层有各自的蒙版、不开保留透明度，MATTE 源关闭。混排没有产生显著越界。关闭已实现的调整层也没有消除主差异。未实现的调整不可能用开关实验排除。

### 两个主文档 1015

两者自身 visible=true，均在组 425，剪贴到下方智能对象 1017。旧 AEP 和 PSD 的对应见 [visibility.tsv](output/visibility-v3/old24/visibility.tsv)。两者本身都没有独立 track matte，均开启 preserveTransparency。测试把完整组和仅切换 1015 的组逐像素相减。隐藏版只在隔离合成中临时开启，不打开它的外层。详情见 [boundary.txt](output/visibility-v3/old24/boundary.txt)。

|PSD ID / 基底|PSD 有效 / AE enabled / wrapper|旧 AE 合成|切换 RGB 差 >16|超出 AE 基底|超出 PSD 缓存基底|
|---|---|---|---:|---:|---:|
|17237 / 17230|开 / 开 / 开|373|3259|0|3|
|17195 / 17188|关 / 关 / 关|589|2661|0|14|

两个 1015 的源图在 PSD 基底透明区均有 4,481 个 alpha >16 的像素，实测切换后在 AE 基底透明区最大 RGB 差为 1。说明实际发生了剪贴。与 PSD 边缘仍有微差，仅渲基底时 alpha 差 >16 分别为 1,077 和 1,082 点，已在剪贴前出现。AE 从 2324 × 1765 的 PSB 重新缩放到约 17.6%，与 PSD 已栅格化缓存并非逐像素一致。不能把这些点归给混排顺序。局部图范围 [2140,630,2540,950)，红为 PSD 基底 alpha，绿为 AE 基底 alpha，蓝为切换差。[17237](output/visibility-v3/old24/alpha_17237.png) · [17195](output/visibility-v3/old24/alpha_17195.png)。

## 修改范围

- `psd_ae_parity/rebuild/plan.py` 原 371–401、753–756 附近，_smart_assets 跳过所有组，仅输出叶层，smart_comp 逐个 add_row，丢失 clipping 和蒙版。新 365–417、501、743–777 保留父子树、剪贴标志、有效可见性、独立蒙版及调整类型，按嵌入画布尺寸复用 walk/emit。嵌入节点用负 ID 隔离命名，恢复外层画布和筛选条件。原始源文件备份见 plan.before。
- `psd_ae_parity/jsx/psd2ae_build.jsx` 原 1503–1505 把内容坐标传给全画布蒙版。现 1503–1507 仅对带变换的 rebuild precomp 采用合成中心，其他行保留原行为。.jsx.bak 同步 1470–1474。菜单和宿主选择未变。
- 保留 plan.py 573–592、635 的分工。内层基底常开，外层承担基底可见性、混合和不透明度。17178、17180 各自内层开、外层关。JSX 1471 设置内容层保留透明度，1513 绑定独立 Alpha Matte。实测无需颠倒顺序。
- `psd_ae_parity/tests/test_rebuild_clipping.py` 新增真实小 PSD 隐藏组与局部蒙版、混排与开关、主脚本及备份坐标分支三项。未改隔离、配置、面板或错误文案。

## 三版验收方法

在工具根 PowerShell 使用如下命令。输出目录须为新目录，重跑时替换用例名并保留版本号末两位，更新 2024 GUI 的真实 PID。build.py 沿用 V2 测试入口，2024 只给出当前 PID 并实查路径，2025 指定宿主路径查询返回值，2026 无宿主走默认配置。2025 本次入口为 stage.py，调用同一个 build.py。它的等待钩子只在父进程，实际 CLI 在子进程独立运行，复跑建议按下列顺序逐个完成。三个版本均从原 PSD 完成独立提取，2026 重试复用该版的提取文件，重新生成计划。AE 由原有 AEHeadless 与 SerialHeadless 启动，使用对应版本的 `AfterFX.exe -m -noui -r <ASCII JSX>`。check.py 用独立令牌、空项目检查和 app.open，验证的是已保存工程。未在 GUI 上执行导入或保存。

```powershell
$env:PYTHONPATH=$PWD.Path
$env:PYTHONUTF8=1
$p='.venv\Scripts\python.exe'
$d='output/visibility-v3'
& $p "$d/psd.py"
& $p "$d/check.py" old24
& $p "$d/check.py" oldtestB24
& $p "$d/check.py" oldnest24
& $p "$d/analyze.py" old24
& $p "$d/boundary.py" old24
& $p "$d/verify.py" old24
& $p "$d/build.py" 2024 rebuild r24 104464
& $p "$d/check.py" r24
& $p "$d/summary.py" r24
& $p "$d/stage.py" 2025 rebuild r25
& $p "$d/check.py" r25
& $p "$d/summary.py" r25
& $p "$d/build.py" 2026 rebuild r26
# 上行是首次尝试。复现本次重试使用下列命令。
& $p "$d/retry.py"
& $p "$d/check.py" retry26
& $p "$d/summary.py" retry26
& $p "$d/clips.py" old24 r24 r25 retry26
& $p -m unittest discover -s psd_ae_parity/tests
```

每版目录的 `04_Reports/*_build.log` 和 `04_Reports/run_result.json` 记录构建与评分。state.log 每行依次记录 L、合成 ID、合成名、AE 索引、层名、enabled、hasTrackMatte、trackMatteType、preserveTransparency、opacity、源名、源 ID、蒙版索引、adjustmentLayer、位置。verify.py 从主合成沿源 ID 遍历，剔除辅助层后按实际上下顺序关联 plan_stats.layer_map，逐行检查开关、PT、调整属性和蒙版源位置、类型及开关。对主 PSD 用祖先开关合取结果对照 psd.json，重复的基底行和 wrapper 分别留在 visibility.tsv。clips.py 进一步用 scene.json 的 clip_base_id 和 mask 检查实际同组合成及顺序。summary.py 核对真值文件哈希、GUI 前后快照、9 个受影响的 PSB 剪贴层及其 wrapper，生成 result.json 和 change.png。boundary.txt 的 >16 指标区分边界差异与单级量化波动，metrics.txt 的 outside 统计则包含 1 级差异。

[全量单测日志](output/visibility-v3/tests.txt) 记录 368 项，OK，跳过 18 项，退出码 0。仍有文件未关闭的 ResourceWarning。


### 2026 首轮中断及恢复

第一次 2026 离线计划完成后与 2025 渲染发生重叠。2026 的 r26/02_Footage/13_toolchain_runs/20261224_192101_b4c83cae/log/*build.log.headless.json 显示启动前已有 104464 和 119496，2025 的 r25/02_Footage/13_toolchain_runs/20261224_192013_892afcaa/log/*render.log.headless.json 记录了 `cleanup[render]: KILLED_OWN_HEADLESS 113828`。113828 是本次启动的无窗口 AE 2026，故 r26 没有 AEP。原保护逻辑未改。所有参与测试的无窗口进程都由本次验证启动，用户 GUI PID 104464 始终受保护。复跑请串行执行。

2025 回读退出后，retry.py 将 r26 的同一次 PSD 提取目录硬链接到 retry26，调用原版 pipeline.run_rebuild，重新读取 PSD 真值、生成计划、在 2026 构建并渲染。验收使用 retry26 中的保存工程和独立 2026 回读。此路径直接进入 rebuild 流程，未复测面板按钮。retry26 的原始运行目录因传入 out_root 已含 13_toolchain_runs 而多一层同名目录，工程和材料保持原位即可。

## 实测结果

|AE 与证据目录|构建日志首行|评分|超阈值像素|占比|RGB MAE|回读|
|---|---|---:|---:|---:|---:|---|
|2024 / r24|0.0s &#124; START ae=24.4.1x2 tag=build|95|230924|4.8419%|3.3411|[通过](output/visibility-v3/r24/state.log)|
|2025 / r25|0.0s &#124; START ae=25.0x53 tag=build|95|230939|4.8422%|3.3413|[通过](output/visibility-v3/r25/state.log)|
|2026 / retry26|0.0s &#124; START ae=26.5.3x9 tag=build|95|230939|4.8422%|3.3413|[通过](output/visibility-v3/retry26/state.log)|

- 2024 [20261224_191845_cb1a4c6d_rebuild.aep](output/visibility-v3/r24/01_Project/20261224_191845_cb1a4c6d_rebuild.aep) · [逐层比对](output/visibility-v3/r24/visibility.tsv) · [隔离与指标](output/visibility-v3/r24/result.json) · [边界](output/visibility-v3/r24/boundary.txt) · [差异图](output/visibility-v3/r24/diff3.png)
- 2025 [20261224_192013_892afcaa_rebuild.aep](output/visibility-v3/r25/01_Project/20261224_192013_892afcaa_rebuild.aep) · [逐层比对](output/visibility-v3/r25/visibility.tsv) · [隔离与指标](output/visibility-v3/r25/result.json) · [边界](output/visibility-v3/r25/boundary.txt) · [差异图](output/visibility-v3/r25/diff3.png)
- 2026 [20261224_192745_571ce685_rebuild.aep](output/visibility-v3/retry26/01_Project/20261224_192745_571ce685_rebuild.aep) · [逐层比对](output/visibility-v3/retry26/visibility.tsv) · [隔离与指标](output/visibility-v3/retry26/result.json) · [边界](output/visibility-v3/retry26/boundary.txt) · [差异图](output/visibility-v3/retry26/diff3.png)

三个工程各有 63 个合成、296 层。主计划 62 个合成、229 行，另有辅助合成和辅助层。各版 229 行均与回读一致，126 个主文档 ID 有效可见性零差异。39 个剪贴层全部找到正确基底，其中 16 个有效不可见，16 个带自身蒙版。实测 66 个 hasTrackMatte、41 个 preserveTransparency、15 个调整层。图层 1011 同时拥有两种属性，曲线和色相调整层只挂自己的蒙版。原先失去基底的 5 层在内部保持 enabled=1 和 PT=1，分别由关闭的组控制。另一组 4 层由打开的基底约束。嵌入文件恢复了 5 个剪贴组，故总数从 11 到 16。所有成功构建、评分和独立回读均为 gui_unchanged=true，未触发隔离中止，回读缺失素材为 0。

下表每格按 17237 / 17195 排列，统计切换后 RGB 最大通道差 >16 的像素。第二项为隔离测试时临时打开隐藏版的结果。工程内两层 enabled 仍为 1 / 0，hasTrackMatte 为 0 / 0，preserveTransparency 为 1 / 1。全部可见主剪贴组相对各自基底的 alpha 差最大为 1。

|AE|切换改变|在 AE 基底外|在 PSD 基底外|
|---|---:|---:|---:|
|2024|3259 / 2661|0 / 0|3 / 14|
|2025|3254 / 2667|0 / 0|3 / 14|
|2026|3254 / 2667|0 / 0|3 / 14|

以 2024 为例，原超阈值点 379,409 个恢复，新增 4,587 个，净减少 374,822 个。恢复点中 362,744 个落在旧剪贴组并集。[变化图](output/visibility-v3/r24/change.png) 中绿为恢复，红为新增，蓝为两次均超阈。17240、17244 的 AE 基底在 PSD 透明区仍有 alpha >16 的点从 141,522、207,599 降至 161、124。

### 仍有限制

2024 剩余 230,924 个超阈值像素，其中 103,793 落在修复后的剪贴组并集，127,131 在外。最大残差格是 [1656,720,2208,1080)，80,181 点。不能将剩余像素全部归于某一机制。计划的 notes 明确列出未映射的色阶、色彩平衡、曲线调整和 Lvls 智能滤镜，部分调整层为空。嵌入 PSB 仍有个别无原始栅格层使用 composite 回退，深层智能对象未继续递归拆解。重采样、颜色混合和组蒙版分发也未证明像素等价。验收针对该 PSD 首帧及保存时开关，未验证后续用户编辑、动画或任意 PSD 的全部 Photoshop 效果。
