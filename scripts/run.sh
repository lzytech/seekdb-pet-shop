#!/usr/bin/env bash
# 通用运行入口：确保 SeekDB 就绪后执行 Python 脚本
#   bash scripts/run.sh scripts/embed_sync.py
#   bash scripts/run.sh -m app.webapp
set -e
PROJ=/mnt/c/Users/DSFRE/Doubao/chats/2026-12-18/new-chat/seekdb-pet-shop
bash "$PROJ/scripts/start_seekdb.sh" >/dev/null
cd "$PROJ"
. ~/seekdb-labs/pet-shop/.venv/bin/activate
exec python "$@"
