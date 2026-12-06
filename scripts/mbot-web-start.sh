#!/bin/bash
# M_Bot web 启动包装：按本机内存自适应 uvicorn worker 数。
# M_Bot web start wrapper: adapt uvicorn worker count to this machine's RAM.
#
# 背景：uvicorn --workers 4 时 4 个 worker 各吃 ~190MB，合计 ~800MB；
# 在 1 核 1GB（E2.1.Micro）的机器上会把内存吃光、系统卡死。R-Bot 新版
# 用 Rust 重构核心才轻量；M_Bot 是 Python，省内存最直接的办法就是
# worker 数跟内存走。单用户管理面板 1 个 worker 就够用。
# 用法：mbot-web-start.sh [端口，默认 9527]
# 规则：内存 <= 1.5GB → 1 worker；<= 3GB → 2 workers；> 3GB → min(4, CPU 数)。
set -e
INSTALL_DIR=$(dirname "$(dirname "$(readlink -f "$0")")")
PORT="${1:-9527}"
MEM_KB=$(grep MemTotal /proc/meminfo | awk '{print $2}')
MEM_MB=$((MEM_KB / 1024))
CPUS=$(nproc 2>/dev/null || echo 1)
if [ "$MEM_MB" -le 1536 ]; then
    WORKERS=1
elif [ "$MEM_MB" -le 3072 ]; then
    WORKERS=2
else
    WORKERS=4
    [ "$CPUS" -lt 4 ] && WORKERS=$CPUS
fi
echo "M_Bot web: 内存 ${MEM_MB}MB, CPU ${CPUS} 核, uvicorn workers=$WORKERS, 端口 $PORT"
cd "$INSTALL_DIR"
exec "$INSTALL_DIR/venv/bin/uvicorn" web.app:app --host 127.0.0.1 --port "$PORT" --workers "$WORKERS"
