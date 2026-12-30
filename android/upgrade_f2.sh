#!/data/data/com.termux/files/usr/bin/bash
# 一键升级手机本地 f2 引擎（抖音接口变动时运行）
set -euo pipefail
echo "正在升级 f2 底层引擎..."
pip install -U f2
echo "✅ 升级完成，当前版本："
python3 -c "import importlib.metadata as m; print(m.version('f2'))"
