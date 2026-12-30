#!/data/data/com.termux/files/usr/bin/bash
# 安卓 Termux 一键安装脚本（纯本地运行，零自建 API / 零服务器）
set -euo pipefail

echo "========================================="
echo "  抖音一键下载器 - Termux 环境一键配置"
echo "========================================="

echo "[1/5] 更新 Termux 包并安装 Python / Git / termux-api..."
pkg update -y && pkg upgrade -y
pkg install -y python git termux-api

echo "[2/5] 申请手机存储权限（弹窗请点允许）..."
termux-setup-storage || true

echo "[3/5] 安装/升级 f2 底层引擎..."
pip install -U pip
pip install -U f2

echo "[4/5] 写入默认配置文件 ~/.douyin_dl.conf ..."
CONF="$HOME/.douyin_dl.conf"
if [ ! -f "$CONF" ]; then
cat > "$CONF" <<'EOF'
# 下载模式:
#   direct = 本地直接用 f2 下载到手机 Download/Douyin/
#   1dm    = 仅用 f2 本地解析无水印直链，自动唤起 1DM 接管多线程下载
MODE="direct"

# 保存目录（direct 模式生效）
SAVE_DIR="$HOME/storage/downloads/Douyin"

# 1DM 包名：免费版 idm.internet.download.manager / 付费版 idm.internet.download.manager.plus
IDM_PKG="idm.internet.download.manager"

# 抖音网页端 Cookie（可选；若遇 403 再填入）
COOKIE=""
EOF
fi

mkdir -p "$HOME/storage/downloads/Douyin"
mkdir -p "$HOME/bin"
mkdir -p "$HOME/.f2_dl"

echo "[5/5] 安装系统分享入口 ~/bin/termux-url-opener ..."
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cp "$SCRIPT_DIR/termux-url-opener" "$HOME/bin/termux-url-opener"
chmod +x "$HOME/bin/termux-url-opener"
cp "$SCRIPT_DIR/upgrade_f2.sh" "$HOME/upgrade_f2.sh"
chmod +x "$HOME/upgrade_f2.sh"

echo ""
echo "✅ 安装完成！"
echo "用法：在抖音点击「分享 → 更多 → Termux」即可全自动解析并下载。"
echo "切换 1DM 模式：编辑 ~/.douyin_dl.conf 将 MODE=\"direct\" 改为 MODE=\"1dm\""
echo "以后升级引擎：运行 bash ~/upgrade_f2.sh"
