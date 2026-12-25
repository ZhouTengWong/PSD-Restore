# PSD 还原

把分层 PSD 转成可编辑的 After Effects 工程。支持原生文字与形状、独立蒙版、A/B 首帧对照、自适应尺寸和关联图层同色。

Windows 版本已在 After Effects 2027 验证。使用 GitHub Releases 中的 Windows 压缩包，解压后按使用说明安装。

- [安装与使用](先看我-安装与使用.md)
- [更新日志](CHANGELOG.md)
- [转换规则](psd_ae_parity/rebuild/NATIVE_ENHANCE.md)

运行离线回归的命令为 `python -m unittest discover -s psd_ae_parity/tests`。部分本地样稿和 AE 验证需要独立环境。

## 3.0.3 · 2026-12-25 兼容性小更新

在 `v3.0.2` 基础上做的兼容性小更新，现作为 `3.0.3` 发布：支持 After Effects 2024 / 2025 / 2026、后台宿主版本自动对齐、16 位 PSD 生成 16 bpc 工程与导入位深策略，并修复剪贴可见性、蒙版坐标和色阶智能滤镜还原。

- [更新报告](UPDATE_REPORT.md)（面向使用者）
- [适配报告](ADAPTATION_REPORT.md)（面向技术审阅）
- [五轮历史报告与验收证据](reports/)
