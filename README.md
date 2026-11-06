# 脊柱侧弯测量工具（jizhucewan）

用于离线辅助测量脊柱影像角度的原型工具，包含 Windows 与 Apple 芯片 Mac 版。自动识别、选椎和测量线均需使用者人工复核；本工具尚未完成临床准确性验证，不能用于独立诊断。

## 下载使用

前往本仓库的 Releases 下载相应版本：

- Windows：下载 `jizhucewan-windows-x64.zip`，解压后打开 `脊柱角度测量` 文件夹中的 EXE。请保留 `_internal` 文件夹。
- Apple 芯片 Mac：下载 `jizhucewan-macos-arm64.dmg`，打开后将应用拖入“应用程序”。该测试版未经过 Apple 开发者签名或公证，系统可能阻止首次打开；尚未在 Intel Mac 或其他 Mac 上测试。

Mac 版在图片上使用鼠标滚轮或触控板双指上下滑动缩放，也可使用“＋”“－”按钮。模拟滚动事件已测试，实体设备手势尚待验证。

## 源码与模型

源码、构建脚本和上游授权文件保留在仓库。模型 `routernet_cpu.pt` 单独放在 Releases，源码及构建时将同一个模型文件分别放入 `models/routernet_cpu.pt` 和 `Mac版_构建准备/models/routernet_cpu.pt`。构建依赖下载需要联网，运行时模型和影像在本地处理。原始上游权重 `best_corner.bin` 未放入本仓库，模型转换脚本需要它才能重新转换。

用户提供的样例影像、标注结果及本地测试文件未上传。更多说明见《技术说明.md》与《使用说明.md》；其中提及的本地样例影像和测试记录不包含在此仓库。
