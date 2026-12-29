#!/usr/bin/env bash
# 在各 GPU 计算节点上以 root 执行：安装只读采集脚本 observer-collect
#
# 方式 A（脚本已在本地）:
#     sudo bash install-observer-collect.sh [observer-collect 路径]
# 方式 B（直接从平台主控机通过 scp 拉取）:
#     sudo bash install-observer-collect.sh --from-server <user@panel-host> [--port <ssh_port>]
#
# 脚本装到 /usr/local/bin/observer-collect（root:root 0755），
# 与 /etc/sudoers.d/observer 里的路径一致：
#     observer ALL=(root) NOPASSWD: /usr/local/bin/observer-collect
set -euo pipefail

DEST=/usr/local/bin/observer-collect
SRCFILE=""
SSH_PORT=22

if [ "${1:-}" = "--from-server" ]; then
  REMOTE="${2:-}"
  [ -n "$REMOTE" ] || { echo "用法: $0 --from-server <user@host> [--port <ssh_port>]"; exit 1; }
  if [ "${3:-}" = "--port" ] && [ -n "${4:-}" ]; then
    SSH_PORT="$4"
  fi
  command -v scp >/dev/null || { echo "没有 scp"; exit 1; }
  TMP=$(mktemp)
  trap 'rm -f "$TMP"' EXIT
  scp -P "$SSH_PORT" "${REMOTE}:/opt/gpu-panel/agent/observer-collect" "$TMP"
  SRCFILE="$TMP"
else
  SRCFILE="${1:-$(dirname "$0")/observer-collect}"
fi

[ -f "$SRCFILE" ] || { echo "找不到采集脚本: $SRCFILE"; exit 1; }
install -o root -g root -m 0755 "$SRCFILE" "$DEST"
echo "已安装: $DEST"

# 可选：自定义存储扫描目录（默认自动探测 /home + /mnt 下的本地挂载点）
if [ -n "${STORAGE_ROOTS:-}" ] && [ ! -f /etc/observer-collect.json ]; then
  python3 - "$STORAGE_ROOTS" <<'PY'
import json, sys
roots = [p for p in sys.argv[1].split(":") if p]
json.dump({"storage_roots": roots}, open("/etc/observer-collect.json", "w"), indent=2)
print("已写入 /etc/observer-collect.json:", roots)
PY
fi

echo "--- 自检（以 observer 身份跑一次）---"
sudo -u observer sudo -n "$DEST" | head -c 300 || echo "(自检失败，检查 /etc/sudoers.d/observer 与 observer 账号)"
echo
