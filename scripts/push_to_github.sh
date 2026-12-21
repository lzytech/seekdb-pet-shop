#!/usr/bin/env bash
# 一次性把本地仓库推送到私有仓库 lzytech/seekdb-pet-shop
# 用法：在 Ubuntu 终端执行  bash scripts/push_to_github.sh
# 提示输入 PAT 时粘贴 ghp_ 开头的 token（输入不显示），回车即可
set -e
cd "$(dirname "$0")/.."

GH_USER="lzytech"
GH_REPO="seekdb-pet-shop"

printf "请输入 GitHub PAT（粘贴后回车，输入过程不显示）: "
read -rs TOK
echo

if [ -z "$TOK" ]; then
  echo "未输入 token，已退出。"
  exit 1
fi

echo "正在推送 $(git rev-parse --short HEAD) ..."
git -c http.version=HTTP/1.1 push --force \
  "https://${GH_USER}:${TOK}@github.com/${GH_USER}/${GH_REPO}.git" main:main

echo
echo "推送成功：https://github.com/${GH_USER}/${GH_REPO}"
echo "远端现在包含本地的全部提交（已覆盖仓库里原先那个占位 README）。"
