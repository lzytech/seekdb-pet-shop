#!/usr/bin/env bash
# 启动（或确保）SeekDB 服务端可用。WSL 发行版休眠后容器会停止，运行本脚本即可恢复。
set -e
NAME=${SEEKDB_CONTAINER:-seekdb}
if [ -z "$(docker ps -q -f name=^/${NAME}$)" ]; then
  if [ -n "$(docker ps -aq -f name=^/${NAME}$)" ]; then
    docker start "$NAME" >/dev/null
  else
    docker run -d --name "$NAME" --restart unless-stopped -p 2881:2881 \
      docker.m.daocloud.io/oceanbase/seekdb:latest >/dev/null
  fi
fi
echo -n "等待 SeekDB SQL 就绪"
for i in $(seq 1 60); do
  if docker exec "$NAME" mysql -h127.0.0.1 -P2881 -uroot -e "select 1" >/dev/null 2>&1; then
    echo " -> 就绪（第 $i 次探测）"
    docker exec "$NAME" mysql -h127.0.0.1 -P2881 -uroot -e "select version() as version"
    exit 0
  fi
  echo -n "."
  sleep 2
done
echo " -> 启动失败，请查看 docker logs $NAME"
exit 1
