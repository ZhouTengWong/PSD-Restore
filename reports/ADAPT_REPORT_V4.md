# V4 · Photoshop 色阶智能滤镜还原

**三版通过。** 原 PSD 的两个 Lvls 均恢复为可编辑的 ADBE Easy Levels2。三版首帧均由 95 升至 99，超阈值占比低于统一上限 4.8419%。工程和复核文件见下方链接。

## 验收

|检查项|目标|24.4.1x2|25.0x53|26.5.3x9|
|---|---:|---:|---:|---:|
|Lvls 识别为 unknown|0|0|0|0|
|Lvls 未映射 notes|0|0|0|0|
|counts.smart_filters|6|6|6|6|
|全工程 A 行|12|12|12|12|
|PLAN rows|306|306|306|306|
|ADJUST_FX 成功 / 失败|12 / 0|12 / 0|12 / 0|12 / 0|
|计划 comps / layers|62 / 229|62 / 229|62 / 229|62 / 229|
|smart_comps / smart_instances|27 / 39|27 / 39|27 / 39|27 / 39|
|WARN effect / WARN A row without layer / ERROR|0 / 0 / 0|0 / 0 / 0|0 / 0 / 0|0 / 0 / 0|
|构建、渲染、重开 gui_unchanged|true|true|true|true|

## 工程与首帧证据


- **24.4.1x2** [AEP](output/levels-v4/easy24/01_Project/20261224_200733_e409a3d8_rebuild.aep) · [提取](output/levels-v4/easy24/02_Footage/13_toolchain_runs/20261224_200733_e409a3d8/probe/extract/scene.json) · [统计](output/levels-v4/easy24/02_Footage/13_toolchain_runs/20261224_200733_e409a3d8/probe/plan/plan_stats.json) · [计划](output/levels-v4/easy24/02_Footage/13_toolchain_runs/20261224_200733_e409a3d8/probe/plan/build_plan.txt) · [构建](output/levels-v4/easy24/02_Footage/13_toolchain_runs/20261224_200733_e409a3d8/log/20261224_200733_e409a3d8_build.log) · [评分](output/levels-v4/easy24/04_Reports/run_result.json) · [回读](output/levels-v4/easy24/refresh/state.log) · [隔离](output/levels-v4/easy24/refresh/check.json) · [核验](output/levels-v4/easy24/audit.json) · [变化](output/levels-v4/easy24/change.png) · [残差](output/levels-v4/easy24/diff3.png)
- **25.0x53** [AEP](output/levels-v4/easy25/01_Project/20261224_201432_a3590d66_rebuild.aep) · [提取](output/levels-v4/easy25/02_Footage/13_toolchain_runs/20261224_201432_a3590d66/probe/extract/scene.json) · [统计](output/levels-v4/easy25/02_Footage/13_toolchain_runs/20261224_201432_a3590d66/probe/plan/plan_stats.json) · [计划](output/levels-v4/easy25/02_Footage/13_toolchain_runs/20261224_201432_a3590d66/probe/plan/build_plan.txt) · [构建](output/levels-v4/easy25/02_Footage/13_toolchain_runs/20261224_201432_a3590d66/log/20261224_201432_a3590d66_build.log) · [评分](output/levels-v4/easy25/04_Reports/run_result.json) · [回读](output/levels-v4/easy25/state.log) · [隔离](output/levels-v4/easy25/check.json) · [核验](output/levels-v4/easy25/audit.json) · [变化](output/levels-v4/easy25/change.png) · [残差](output/levels-v4/easy25/diff3.png)
- **26.5.3x9** [AEP](output/levels-v4/easy26/01_Project/20261224_201631_1696f1a5_rebuild.aep) · [提取](output/levels-v4/easy26/02_Footage/13_toolchain_runs/20261224_201631_1696f1a5/probe/extract/scene.json) · [统计](output/levels-v4/easy26/02_Footage/13_toolchain_runs/20261224_201631_1696f1a5/probe/plan/plan_stats.json) · [计划](output/levels-v4/easy26/02_Footage/13_toolchain_runs/20261224_201631_1696f1a5/probe/plan/build_plan.txt) · [构建](output/levels-v4/easy26/02_Footage/13_toolchain_runs/20261224_201631_1696f1a5/log/20261224_201631_1696f1a5_build.log) · [评分](output/levels-v4/easy26/04_Reports/run_result.json) · [回读](output/levels-v4/easy26/state.log) · [隔离](output/levels-v4/easy26/check.json) · [核验](output/levels-v4/easy26/audit.json) · [变化](output/levels-v4/easy26/change.png) · [残差](output/levels-v4/easy26/diff3.png)

|AE|首帧评分|full_gt16_pct|RGB MAE|剩余超阈值像素|恢复 / 新增|
|---|---:|---:|---:|---:|---:|
|24.4.1x2|95 → 99|4.8419% → 0.5941%|3.3411 → 2.1491|28335|202622 / 33|
|25.0x53|95 → 99|4.8422% → 0.5943%|3.3413 → 2.149|28343|202629 / 33|
|26.5.3x9|95 → 99|4.8422% → 0.5943%|3.3413 → 2.149|28343|202629 / 33|


[同版本 V3 基准](ADAPT_REPORT_V3.md) 的 2025、2026 原始占比为 4.8422%，验收统一使用更严格的 4.8419%。三版与各自 V3 真值 PNG 的 SHA-256 完全相同。全幅 3312 × 1440，以最大 RGB 通道绝对误差 >16 为超阈值。变化图绿为恢复，红为新增，蓝为仍超阈值。残差图为绝对差放大 3 倍。每版新增 33 点，净减少 202589 / 202596 / 202596 点。

## 重开后的实例隔离

三版均从实际工程枚举出 63 个合成、296 层，包含辅助合成和辅助层。20 个启用效果中，12 个对应 A 行，另 8 个为 ADBE Set Matte3。与 V3 对比，除新增两行外，原 10 个 A 行逐行一致。计划合成 13 对应工程合成 ID 145，辅助层使计划索引 8 对应 AE 索引 11。

|PSD ID|计划位置|AE 层索引|计划源 / AE 源 ID|三版实际效果，自上而下，均启用|
|---|---|---:|---|---|
|17113|13:8|11|20 / 229|HUE SATURATION 饱和度 -100|
|17298|13:2|2|20 / 229|HUE SATURATION 饱和度 -100 → Easy Levels2 黑场 0.24705882370472|
|17299|13:1|1|50 / 589|Easy Levels2 黑场 0.34901961684227|

两处色阶计划参数分别为 3=0.247058824;4=1 和 3=0.349019608;4=1。重开核对通道 1、输入白 1、Gamma 1、输出 0/1，黑场与 63/255 和 89/255 的误差均小于 1e-6。两个源预合成内部效果数为 0。三个实例层及其效果总开关都开启。

[回读脚本](output/levels-v4/inspect.jsx) 的 L 行记录合成 ID、名称、实际索引、层名、开关、源 ID、效果数量和效果总开关。F 行记录合成 ID、层索引、效果序号、matchName、开关、饱和度。色阶看 OPEN 和 REFRESH，饱和度看 HUE_BEFORE 和 F。色相效果也需要切换范围后再读。2024 [首次回读](output/levels-v4/easy24/state.log) 未刷新色相范围，饱和度显示 0，故另开进程重读同一工程，以上采用 refresh 目录证据。所有回读均未保存。GUI PID 104464 始终受保护。

## 遗留限制

普通色阶调整层仍有 4 条 adjustment … (levels) not mapped 提示，仍为空调整层。曲线、色彩平衡等既有缺口也未改。本次只验证复合 RGB 色阶，单独或混合通道暂跳过。非 Normal 或非 100% 的滤镜混合仍依赖原有降级提示。首帧仍存在残差，未验证任意 PSD、后续动画或所有 Photoshop 混合模式。

## ????# V4 · Photoshop 色阶智能滤镜还原

## 实现范围

- [extract.py](psd_ae_parity/rebuild/extract.py#L497) 第 34、497–517、531、570–571 行注册 Lvls。直接遍历 psd-tools 的 Adjs、Chnl 引用和数值列表，读 enum 并去掉四字符码的空格。Inpt 必须可用，Gmm 和 Otpt 仅在字段缺失时取 1 和 [0,255]。raw 只留作诊断。
- [plan.py](psd_ae_parity/rebuild/plan.py#L422) 第 422–436、475–489 行接受单个 Cmps 调整。按 255 归一化输入和输出，用 9 位小数精度，Gamma 保持原量纲。默认 Gamma 和输出省略，沿用 AE 的通道 1。单独通道、未知或多个通道、缺失引用、无效范围及非法数值跳过该滤镜并写 notes。继续处理同层其余滤镜。
- [提取测试](psd_ae_parity/tests/test_rebuild_extract.py#L25) 第 12–15、25–49 行用实际 psd-tools 类型构造 descriptor，覆盖两个黑场、缺省值、显式参数及坏数据与正常项共存。[计划测试](psd_ae_parity/tests/test_rebuild_plan.py#L71) 第 71–106、175–191 行覆盖参数、开关、两种顺序、异常降级及共享实例。
- [完整差异](output/levels-v4/changes.diff) 仅涉及上述四个文件。原构建 JSX、启动与隔离、面板、配置、共享机制、图层和蒙版逻辑均未改。未烘焙滤镜或按图层名称、ID 分支。验收脚本用已知样本标识核对结果。
- [全量单测](output/levels-v4/tests.txt) 退出码 0，374 项中 356 通过、18 跳过，较基线增加 6 项。日志仍有既有的未关闭文件 ResourceWarning。

## 属性探针与回读方法

三个版本的 ADBE Easy Levels2 均有 10 项。1 为通道，默认 1，逐项写入 1 至 4 后均原值回读。2 是无法读取数值的直方图。3–7 为输入黑、输入白、灰度系数、输出黑、输出白，默认 0、1、1、0、1。8 和 9 为剪切，默认 3、3。10 是合成选项组。

|AE|初探|保存重开与渲染|通道刷新后 3–7|灰片 RGB 各分量，保存前 / 重开 / 刷新后|
|---|---|---|---|---|
|24.4.1x2|[日志](output/levels-v4/probe24/state.log)|[日志](output/levels-v4/probeRender24/state.log)|0.247058824 / 0.917647064 / 1.25 / 0.047058824 / 0.941176474|116 / 116 / 116|
|25.0x53|[日志](output/levels-v4/probe25/state.log)|[日志](output/levels-v4/probeRender25/state.log)|0.247058824 / 0.917647064 / 1.25 / 0.047058824 / 0.941176474|116 / 116 / 116|
|26.5.3x9|[日志](output/levels-v4/probe26/state.log)|[日志](output/levels-v4/probeRender26/state.log)|0.247058824 / 0.917647064 / 1.25 / 0.047058824 / 0.941176474|116 / 116 / 116|

[灰片探针](output/levels-v4/render.jsx) 写入 63/255、234/255、1.25、12/255、240/255。关闭再打开后，直接读和渲染后读均显示默认值。仅将属性 1 从 1 切到 2 再切回 1，即可读回保存前的全部数值。三张 PNG 全像素一致。刷新没有重写任何目标数值，回读结束不保存。初期 2024 关键帧探索在 method0 后中断，未用于验收。[后续探针](output/levels-v4/probeTry24/state.log) 显示属性 3 不支持关键帧或表达式。最终保留普通静态属性写入。

## 运行条件

输入为 F:\UI\38PVE玩法背景视频\素材\双生共斗背景.psd。三次分别从原 PSD 提取，passthrough=auto，滤镜顺序 stored_first。2024 经 [build.py](output/levels-v4/build.py) 走 GUI worker 测试入口，以受保护 GUI PID 104464 确认版本。2025、2026 经 [run.py](output/levels-v4/run.py) 在各自目录提前独立提取，再把本版文件硬链接到本版运行目录，调用原 pipeline.run_rebuild，仅覆盖进程内 AE 路径。未复测面板按钮。AE 通过既有 AEHeadless 和 SerialHeadless 串行启动，使用 -m -noui -r。构建、评分和工程检查分进程进行。回读先校验令牌和空项目，再用 app.open 打开 01_Project 中的 AEP。

## 复核与复跑

工具根目录下在 PowerShell 运行。第一段只复核既有数据及单测。第二段从原 PSD 重新生成，需保留 output/visibility-v3 的三个基准目录，另选尚不存在的同级输出目录。保持各 AE 进程串行退出，2024 使用本机已打开的唯一 GUI 的 PID 做路径检查和保护。

~~~powershell
$env:PYTHONPATH=$PWD.Path
$env:PYTHONUTF8=1
$p='.venv/Scripts/python.exe'
$d='output/levels-v4'
foreach($n in 24,25,26){ & $p "$d/audit.py" easy$n }
& $p -m unittest discover -s psd_ae_parity/tests
~~~

~~~powershell
$r='output/levels-v4-repeat'
if(Test-Path $r){throw 'Choose a fresh directory'}
New-Item -ItemType Directory $r
foreach($file in 'build.py','check.py','inspect.jsx','run.py','render.py','render.jsx','audit.py'){
    Copy-Item "$d/$file" $r
}
$gui=@(Get-Process AfterFX | Where-Object { $_.MainWindowHandle -and $_.Path -like '*After Effects 2024*' })
if($gui.Count -ne 1){throw 'Check AE 2024 GUI PID'}
function Invoke-LevelsVerification {
    & $p @args
    if($LASTEXITCODE){throw 'Verification stopped'}
}
foreach($n in 24,25,26){
    Invoke-LevelsVerification "$r/check.py" probe$n
    Invoke-LevelsVerification "$r/render.py" probeRender$n
    if($n -eq 24){
        Invoke-LevelsVerification "$r/build.py" 2024 rebuild easy24 $gui[0].Id
    }else{
        Invoke-LevelsVerification "$r/run.py" extract$n
        Invoke-LevelsVerification "$r/run.py" easy$n
    }
    Invoke-LevelsVerification "$r/check.py" easy$n
    Invoke-LevelsVerification "$r/audit.py" easy$n
}
~~~

脚本已整理为相对于自身目录运行，复跑时直接刷新两种效果。原始每次执行的 JSX 留在相应目录的 check.jsx 中。验收脚本 [audit.py](output/levels-v4/audit.py) 核对探针、原始提取、计划、日志、GUI 快照、效果栈和参考文件哈希，并从渲染 TIFF 重新计算超阈值占比。不要以 Python -O 运行，因为核验使用 assert。
