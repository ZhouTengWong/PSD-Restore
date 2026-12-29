# PSD 还原

把分层 PSD 转成可编辑的 After Effects 工程。支持原生文字与形状、独立蒙版、A/B 首帧对照、自适应尺寸和关联图层同色。

Windows 版本已在 After Effects 2027 验证。使用 GitHub Releases 中的 Windows 压缩包，解压后按使用说明安装。

- [安装与使用](先看我-安装与使用.md)
- [更新日志](CHANGELOG.md)
- [转换规则](psd_ae_parity/rebuild/NATIVE_ENHANCE.md)

运行离线回归的命令为 `python -m unittest discover -s psd_ae_parity/tests`。部分本地样稿和 AE 验证需要独立环境。

## 3.0.4 · 剪贴蒙版与剪贴图案改进（源码预览）

`v3.0.4-rc.1` 是待验收的源码快照（工具内版本字段为 `3.0.4`），不是稳定安装包或自动更新发行版。普通剪贴栈在可保证原有语义时改用 AE 23+ 原生共享 Alpha 轨道遮罩；复杂情况保守保留原结构并记录。修复同名图层导致剪贴图案丢失的问题，增加预合成实例上的非正常混合模式回退。图像完整还原尚未通过最终验收，尤其静态有效轮廓的后续编辑联动仍有限制。

- [剪贴蒙版转换规则与已知限制](psd_ae_parity/rebuild/CLIP_MATTES.md)

## 3.0.3 · 2026-12-25 兼容性小更新

在 `v3.0.2` 基础上做的兼容性小更新，现作为 `3.0.3` 发布：支持 After Effects 2024 / 2025 / 2026、后台宿主版本自动对齐、16 位 PSD 生成 16 bpc 工程与导入位深策略，并修复剪贴可见性、蒙版坐标和色阶智能滤镜还原。

- [更新报告](UPDATE_REPORT.md)（面向使用者）
- [适配报告](ADAPTATION_REPORT.md)（面向技术审阅）
- [五轮历史报告与验收证据](reports/)
