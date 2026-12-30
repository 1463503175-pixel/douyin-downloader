# 安卓手机端配置指南（纯本地 · 零 API · 可联动 1DM）

手机端与 Windows 桌面端**共用同一个底层开源引擎 `Johnserf-Seed/f2`**，直接运行在安卓本地 **Termux** 中：
- 无需自建服务器、无需 Docker、无需任何第三方解析 API。
- 支持两种模式：
  1. **直下模式（默认）**：`f2` 直接把无水印视频/图集保存到手机 `Download/Douyin/`（相册立即可见）。
  2. **1DM 联动模式**：仅用 `f2` 本地解析出无水印直链，自动拉起 **1DM / 1DM+** 接管多线程下载，跳过内置浏览器手动嗅探。

## 一次配置（约 3 分钟）

1. 从 [F-Droid](https://f-droid.org/) 安装 **Termux**（不要用早已停更的 Google Play 旧版）。
2. 把本目录 `android/` 下的 3 个文件复制到手机 `Download/douyin_android/`。
3. 打开 Termux 执行：
   ```bash
   termux-setup-storage
   cd ~/storage/downloads/douyin_android
   bash install_termux.sh
   ```

## 日常使用（全程 2 秒）

1. 在抖音 App 点击 **分享 → 更多 → Termux**。
2. 自动弹出 Termux 后台完成「提取短链 → 解析无水印地址 → 下载（或唤起 1DM）」，全程零浏览器嗅探。

## 切换到 1DM 联动模式

编辑 `~/.douyin_dl.conf`：
```bash
MODE="1dm"
IDM_PKG="idm.internet.download.manager"   # 付费版填 idm.internet.download.manager.plus
```

## 抖音接口变动时如何恢复

在 Termux 运行一句即可一键升级：
```bash
bash ~/upgrade_f2.sh
```
