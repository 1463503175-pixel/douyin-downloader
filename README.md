# ddown

轻量、纯本地的跨平台短视频/图集保存工具（**Windows 单文件 EXE + 安卓 APK**）。

- **无需自建 API、无需 Docker、无需登录、无需手动复制 Cookie**。
- **双端确认后再下载**：自动检测剪贴板链接并填入输入框，点击 **下载** 后才开始。

## 核心特性

- **Windows 单文件便携版（`ddown.exe`）**
  - 复制一个 `exe` 到任意连网 Windows 电脑即可双击运行，无需预装 Python。
  - 默认走 **免 Cookie 直连通道**（自动优先 1080p，支持无水印视频与图集）。
  - 内置 **8 线程 HTTP `Range` 并发分片下载**、实时百分比进度条与「位置 / 打开」操作。
  - 可选本地兜底引擎 `Johnserf-Seed/f2`（仅在处理私密/需登录作品时才用到）。
- **安卓原生版（`ddown.apk`）**
  - 安装即用，体积仅 ~3.6 MB，无需 Termux。
  - 与桌面端一致的极简 UI、8 线程并发下载、实时百分比与 4dp 进度条。
  - 支持系统分享菜单（`分享 → 更多 → ddown`）一键填入待确认。
- **安卓 Termux 脚本（可选）**
  - 仓库内 `android/` 亦保留 Termux + 1DM 联动脚本，详见 [android/README_ANDROID.md](android/README_ANDROID.md)。

## 使用方法

前往本仓库 **Releases** 下载最新版 **`ddown.exe`**（Windows）或 **`ddown.apk`**（安卓）。

## 从源码打包 Windows

```bash
pip install pillow pyinstaller
python app.py

pyinstaller --noconfirm --clean --onefile --windowed --name "ddown" --icon "assets/app.ico" --add-data "assets/app_icon.png;assets" app.py
```

## 免责声明

本工具仅限个人学习、研究与合法备份使用，请尊重创作者版权并遵守相关平台服务条款。
