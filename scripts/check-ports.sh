#!/usr/bin/env bash
set -u
PORT_TCP="${1:-52200}"
PORT_UDP="${2:-52201}"

echo "[TriSync] 本机监听端口："
ss -tulpn 2>/dev/null | grep -E "${PORT_TCP}|${PORT_UDP}" || echo "未发现 TriSync 监听端口"

if command -v nc >/dev/null 2>&1; then
  echo "[TriSync] TCP 自检 127.0.0.1:${PORT_TCP}"
  nc -vz 127.0.0.1 "${PORT_TCP}"
fi
