# 抖音链接一键自动下载工具（Windows 单文件 EXE + 安卓 Termux / 1DM）

纯本地运行，**无需自建 API、无需 Docker、无需登录、无需手动复制 Cookie**。

## 核心特性

- **Windows 单文件便携版（`抖音下载器.exe`）**
  - 复制一个 `exe` 到任意连网的 Windows 电脑即可双击运行，无需预装 Python 或任何运行库。
  - 默认走 **免 Cookie 移动端分享页直链通道**（自动优先 1080p，回退默认清晰度，支持无水印视频与图集）。
  - 内置 **8 线程 HTTP `Range` 并发分片下载**（模仿 1DM 加速机制，绕过 CDN 单线程限速）。
  - 支持 **剪贴板自动监听**、粘贴即自动提取短链下载、极简 Apple HIG 浅色界面。
  - 可选本地兜底引擎 `Johnserf-Seed/f2`（仅在处理私密/需登录作品时才用到）。
- **安卓手机端（Termux + 可选 1DM 联动）**
  - 与桌面端同原理，纯本地免 Cookie 解析 1080p 无水印直链。
  - 在抖音点 **分享 → 更多 → Termux**，可选择 **直下到相册** 或 **自动唤起 1DM 接管多线程下载**。
  - 详见 [android/README_ANDROID.md](android/README_ANDROID.md)。

## 使用方法

### Windows
1. 前往本仓库 **Releases** 下载 `抖音下载器.exe`（或自行用 PyInstaller 打包）。
2. 双击运行，复制任意抖音分享口令（例如 `7.17 ... https://v.douyin.com/xxxxx/`），程序会自动提取短链并无水印下载到 `Downloads\Douyin`。

### 安卓（Termux）
参考 [android/README_ANDROID.md](android/README_ANDROID.md)，三步完成配置。

## 从源码运行 / 打包

```bash
pip install pillow pyinstaller
python app.py

# 打包为单文件 exe
pyinstaller --noconfirm --clean --onefile --windowed --name "抖音下载器" --icon "assets/app.ico" app.py
```

## 免责声明

本工具仅限个人学习、研究与合法备份使用，请尊重创作者版权并遵守相关平台服务条款。
