# 更新报告 · PSD-Restore v3.0.3

日期：2026-12-24（适配）· 发布：2026-12-25 · 适用平台：Windows · 基础版本：上游 `v3.0.2`

> 五轮适配修复已作为**小更新 3.0.3** 发布：`psd_ae_parity/release_version.txt` 与面板 `js/config.js` 的填充值现为 `3.0.3`，`CHANGELOG.md` 新增 3.0.3 条目。修复在同一套源码上完成，没有为不同 AE 版本准备不同的工具包。
>
> 面向使用者的变更说明见本文；技术实现、兼容性矩阵与验收方法见 [适配报告](ADAPTATION_REPORT.md)。

## 一、这次更新解决了什么

| # | 之前的表现 | 现在 |
|---|---|---|
| 1 | 面板显示「V3 工程未能保存」，AE 2024/2025/2026 上后台进程在原生导入后退出 | 三版本 V3 还原均可保存并导入 |
| 2 | 后台固定用 AE 2026 保存 AEP，在 AE 2024 里点「导入工程」报「版本 26.5.3 创建，无法使用此版本打开」 | 后台 AE 自动对齐当前面板宿主版本，所有产出 AEP 的模式都跟随 |
| 3 | PNG 分层导入后剪贴组结构、有效可见性、智能对象全画布蒙版坐标有偏差，首帧评分 87 | 评分 95（三版本一致） |
| 4 | `Picture background` 等图层的 Photoshop 色阶智能滤镜未还原 | `Lvls` → `ADBE Easy Levels2`，评分 99 |
| 5 | 16 位 RGB PSD 直接被前置格式校验拒绝（「V3 支持 RGB 颜色、8 位通道的分层 PSD」），后台 AE 根本没启动 | 16 位 PSD 可走 V3 还原与 PNG 分层导入，产出 16 bpc 工程 |
| 6 | 无位深概念，导入后精度取决于当前工程/后台首选项，且没有任何提示 | 面板提示「工程 16 位（16 bpc）· 补偿蒙版 8 位 / PNG 素材 8 位」；导入时按工程状态给出切换、保持或取消 |
| 7 | A/B 首帧对照对 16 位 PSD 因 ICC 标签差异失败 | 仅在 16 位源 ICC 明确为 sRGB 且 AE 帧无标签时按 sRGB 比较数值，8 位校验不变 |

### 位深策略（按需求实现）

- **16 位 PSD**：后台 AEP 设 16 bpc，保存前后两次读回校验；面板提示当前工程为 16 位深度。
- **8 位 PSD**：默认路径完全不变，不传 `BPC`、不做位深赋值、不查询 GUI 位深、不加提示。
- **导入到当前 GUI 工程**：
  - 空白 8 bpc 工程 → 自动切到 16，并提示「当前工程已切换到 16 位深度（16 bpc）」。
  - 已有内容的 8 bpc 工程 → 弹「切换到 16 位 / 保持 8 位 / 取消」三选一，说明切换会影响整个工程。
  - 16 bpc 工程 → 正常导入，不改动；32 bpc 工程 → 保留更高精度并提醒。
  - 导入失败时尝试回滚位深，回滚失败给出明确提示。

> 注意：这里的「V3 还原」是面板里的**模式名**（`modeEnhance`），与工具版本无关；另外两个模式是「PNG 分层导入」和「AE 原生导入并修边」。

## 二、安装与升级

1. 解压本压缩包，保持目录结构完整。
2. 双击 `psd_ae_parity/装在AE面板.bat`，它会探测 Python、写 `runtime_python.txt`、把面板复制到 `%APPDATA%\Adobe\CEP\extensions\com.psdparity.panel` 并填充 `js/config.js`。
3. 依赖见 `psd_ae_parity/requirements.txt`：`psd-tools>=1.27,<2`、`Pillow>=10`、`numpy>=1.24`、`fonttools>=4`。建议在独立 venv 中安装，不要污染共享 Python。
4. 需要开启 CEP 的 `PlayerDebugMode`，并在 AE 的「窗口 > 扩展」中打开「PSD 还原」。
5. **从旧面板升级：必须关闭并重新打开面板**，否则 CEP 仍加载旧版 JS/JSX。已同步的四个面板文件是 `js/main.js`、`js/compare.js`、`index.html`、`jsx/import_aep.jsx`。

包内**不含** `.venv`、`output/`、本机生成的 `psd-ae-parity.config.json` 和 `runtime_python.txt`，这些由安装器或首次运行在本机生成，不应提交到仓库。

## 三、验收摘要

| 项目 | 结果 |
|---|---|
| 单元测试 | 381 项 OK（skipped=18）：`python -m unittest discover -s psd_ae_parity/tests` |
| AE 版本 | 24.4.1x2（2024）· 25.0x53（2025）· 26.5.3x9（2026） |
| 16 位增强还原 / 分层重建 | 三版本各通过，12 份最终 AEP 独立重开均为 16 bpc |
| A/B 首帧对照 | 6 份增强工程全部准备成功 |
| 首帧评分（8 位主样本） | 双生共斗背景 99 / 99 / 99；UC app icon原始 75 / 75 / 75 |
| 16 位新增基线 | 冯宝宝-icon 57 / 56 / 56（差异较大，未调整算法与阈值） |
| GUI 导入分支 | 独立 AE 2025 GUI 六个分支全部 `OK`，提示文案由真实返回值回放验证 |
| 隔离护栏 | 原用户 GUI 进程 PID 105844 及其启动时间保持不变，未新建/保存/关闭用户工程 |

详细数据与证据索引见 [适配报告](ADAPTATION_REPORT.md) 和 [reports/ 目录](reports/)。

## 四、已知限制

- 补偿蒙版仍为 8 位灰度 PNG，rebuild 的像素素材仍为 8 位；16 bpc 工程提供的是更高精度合成运算，**不恢复已丢失的低位细节**。
- 本机三个 AE 版本的后台空工程实测初始位深均为 **16 bpc**，V4 历史工程与本次 8 位主样本重开也都是 16 bpc。本轮遵守「8 位路径不增加任何位深赋值」的约束，没有显式设 8。因此「8 位导入后还是 8 位」只在**导入到当前 GUI 工程、不动其位深**这一层成立；生成的 AEP 文件在这台机器上仍是 16 bpc。若要 8 位源必出 8 bpc AEP，需单独允许显式设 8 并重测评分。
- 旧版 `native`（AE 原生导入并修边）是独立链路，未纳入 16 位支持。
- 未做高精度 sidecar / `Tag.LAYER_16` 蒙版 / 16 位 RGBA 导出。
- 16 位源导入本来就是 16 bpc 的工程时，提醒只出现在 `STRUCTURE` 区域，`next` 无额外文案。
- 未在三版 GUI 中分别手点面板确认按钮；确认交互通过面板自动化测试与真实返回值回放验证。
- 上游 `README.md` 中「Windows 版本已在 After Effects 2027 验证」是原发行说明，本补丁的实测范围是 2024–2026。

## 五、文件清单

```
PSD-Restore-v3.0.3/
├── README.md                    使用说明（已加适配说明与报告链接）
├── CHANGELOG.md                 更新日志（含 3.0.3）
├── 先看我-安装与使用.md          安装与使用
├── UPDATE_REPORT.md             本文（面向使用者）
├── ADAPTATION_REPORT.md         适配报告（面向技术审阅）
├── reports/                     五轮历史报告 + 轻量文本验收证据
├── SHA256SUMS.txt               包内文件校验和
└── psd_ae_parity/               完整源码（含 ae_panel/、jsx/、rebuild/、tests/、bat 入口）
```

五轮修复报告依次为 [V1 版本适配](reports/ADAPT_REPORT.md)、[V2 宿主版本对齐](reports/ADAPT_REPORT_V2.md)、[V3 剪贴与可见性](reports/ADAPT_REPORT_V3.md)、[V4 色阶智能滤镜](reports/ADAPT_REPORT_V4.md)、[V5 位深跟随](reports/ADAPT_REPORT_V5.md)。
