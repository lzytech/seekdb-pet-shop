#!/usr/bin/env bash
set -e
mkdir -p ~/seekdb-labs/pet-shop
cd ~/seekdb-labs/pet-shop
if [ ! -f .venv/bin/activate ]; then rm -rf .venv; python3 -m venv .venv; fi
. .venv/bin/activate
python -m pip install -q --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
echo ">>> installing torch cpu ..."
python -m pip install -q torch --index-url https://download.pytorch.org/whl/cpu 2>&1 | tail -3 || python -m pip install -q torch -i https://pypi.tuna.tsinghua.edu.cn/simple
echo ">>> installing others ..."
python -m pip install -q "sentence-transformers" flask pymysql cryptography pillow -i https://pypi.tuna.tsinghua.edu.cn/simple
echo ">>> prefetch model BAAI/bge-small-zh-v1.5 via hf-mirror ..."
HF_ENDPOINT=https://hf-mirror.com python - <<'EOF'
from sentence_transformers import SentenceTransformer
m = SentenceTransformer("BAAI/bge-small-zh-v1.5", device="cpu")
v = m.encode(["金毛幼犬，性格温顺"])
print("DIM =", len(v[0]))
EOF
echo "=== APP ENV READY ==="
