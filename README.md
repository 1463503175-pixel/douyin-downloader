# DDOWN

**好内容，一键保存。** 一个面向 Windows 与 Android 的短视频与图集保存工具。

<p align="center">
  <img src="https://raw.githubusercontent.com/1463503175-pixel/douyin-downloader/main/assets/promo-hero.svg" alt="DDOWN 产品宣传图" width="100%">
</p>

<p align="center">
  <a href="https://github.com/1463503175-pixel/douyin-downloader/releases"><strong>下载 Windows 版</strong></a> ·
  <a href="https://github.com/1463503175-pixel/douyin-downloader/blob/main/android/README_ANDROID.md">Android 配置指南</a> ·
  <a href="https://github.com/1463503175-pixel/douyin-downloader/blob/main/index.html">产品宣传页</a>
</p>

## 核心能力

| 功能 | 说明 |
|---|---|
| 高清保存 | 默认优先获取 1080P，无水印视频与图集；不可用时回退默认清晰度 |
| 多线程下载 | Windows 端内置最高 8 线程 HTTP Range 分片下载（取决于资源服务器支持） |
| 自动识别 | 桌面端监听剪贴板，自动提取分享口令中的分享短链 |
| 多内容类型 | 支持视频与图集等常见分享内容 |
| 双端使用 | Windows 单文件 EXE；Android 通过 Termux 本地运行，可选联动 1DM |

## Windows

1. 前往 [Releases](https://github.com/1463503175-pixel/douyin-downloader/releases) 下载 `DDOWN.exe`。
2. 双击运行，无需预装 Python。
3. 复制作品分享口令或短链接，程序会自动识别并开始下载。
4. 默认保存到 `Downloads\\Douyin`。

## Android

Android 端通过 Termux 在手机本地运行，无需自建服务器或第三方解析 API。支持直接保存到手机下载目录，也可将解析出的直链交给 1DM / 1DM+ 接管下载。

完整步骤见 [Android 手机端配置指南](android/README_ANDROID.md)。

## 从源码运行 / 打包

```bash
pip install pillow pyinstaller
python app.py

pyinstaller --noconfirm --clean --onefile --windowed --name "DDOWN" --icon "assets/app.ico" app.py
```

## 项目宣传页

仓库根目录的 `index.html` 是独立静态宣传页，可直接通过 GitHub Pages 发布，无需安装前端依赖。

## 免责声明

本工具仅限个人学习、研究与合法备份使用。请尊重创作者版权，并遵守相关平台服务条款及适用法律法规。解析和画质结果受作品权限、平台接口及网络环境影响，不保证所有作品均可下载或始终提供 1080P。
