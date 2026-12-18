#!/bin/bash
# 一键重置演示数据：重建表 → 灌种子数据 → 重建权限 → 重算文本向量与图片向量
# 用法： bash scripts/reset_db.sh
set -e
cd "$(dirname "$0")/.."

bash scripts/start_seekdb.sh

echo "== 1/3 重建表结构与种子数据 =="
docker exec -i seekdb mysql -h127.0.0.1 -P2881 -uroot < sql/01_schema.sql
docker exec -i seekdb mysql -h127.0.0.1 -P2881 -uroot pet_shop < sql/02_init_data.sql
docker exec -i seekdb mysql -h127.0.0.1 -P2881 -uroot pet_shop < sql/05_pet_image.sql
docker exec -i seekdb mysql -h127.0.0.1 -P2881 -uroot < sql/03_permissions.sql > /dev/null

echo "== 2/3 重算文本向量（BGE） =="
bash scripts/run.sh scripts/embed_sync.py --rebuild

echo "== 3/3 重算图像向量（CLIP） =="
bash scripts/run.sh scripts/embed_images.py --rebuild

echo "重置完成：账号 admin/admin123、staff01/staff123；可执行 bash scripts/run.sh -m app.webapp 启动界面"
