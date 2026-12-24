# PSD 还原

把分层 PSD 转成可编辑的 After Effects 工程。支持原生文字与形状、独立蒙版、A/B 首帧对照、自适应尺寸和关联图层同色。

Windows 版本已在 After Effects 2027 验证。使用 GitHub Releases 中的 Windows 压缩包，解压后按使用说明安装。

- [安装与使用](先看我-安装与使用.md)
- [更新日志](CHANGELOG.md)
- [转换规则](psd_ae_parity/rebuild/NATIVE_ENHANCE.md)

运行离线回归的命令为 `python -m unittest discover -s psd_ae_parity/tests`。部分本地样稿和 AE 验证需要独立环境。
