#!/bin/bash
# M_Bot web 启动包装：uvicorn worker 数固定 1。
# M_Bot web start wrapper: uvicorn worker count is fixed at 1.
#
# 背景：面板有大量进程内状态（SSH/SFTP 会话、救砖轮次、TFTP 节点
# 服务、任务表），多 worker 时每个 worker 各一份、请求落到哪个
# worker 全看运气，会出现会话找不到、TFTP 假关闭之类跨进程不一致；
# 且每个 worker 约吃 190MB，1 核 1GB（E2.1.Micro）上多开还会把
# 内存吃光。单用户管理面板 1 个 worker 就够用，固定 1，不按内存
# 自适应放大（P1 审计项）。
# 用法：mbot-web-start.sh [端口，默认 9527]
set -e
INSTALL_DIR=$(dirname "$(dirname "$(readlink -f "$0")")")
PORT="${1:-9527}"
WORKERS=1
echo "M_Bot web: uvicorn workers=$WORKERS（固定单 worker）, 端口 $PORT"
cd "$INSTALL_DIR"
exec "$INSTALL_DIR/venv/bin/uvicorn" web.app:app --host 127.0.0.1 --port "$PORT" --workers "$WORKERS"
