#!/usr/bin/env bash
set -e
mkdir -p ~/seekdb-labs/lab0
cp /mnt/c/Users/DSFRE/Doubao/chats/2026-12-18/new-chat/seekdb-pet-shop/lab0/*.py ~/seekdb-labs/lab0/
cd ~/seekdb-labs/lab0
if [ ! -f .venv/bin/activate ]; then rm -rf .venv; python3 -m venv .venv; fi
. .venv/bin/activate
python -m pip install -q --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip install -q "pyseekdb==1.4.0.post1" -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip show pyseekdb | head -2
python -c "import pyseekdb; print('pyseekdb import OK')"
python -c "import pylibseekdb; print('pylibseekdb import OK')"
echo "=== ENV READY ==="
