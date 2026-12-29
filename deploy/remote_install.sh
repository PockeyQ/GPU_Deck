#!/usr/bin/env bash
# 在目标管理服务器上以 root 执行（由 deploy.py 通过 sudo -S 调用）。
# 幂等：重复执行只更新代码/配置并重启服务，已存在的 gpupanel.env 不会被覆盖。
set -euo pipefail

APP_DIR=/opt/gpu-panel
SRC=/tmp/gpu-panel-src
PIP_INDEX=${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}
HTTPS_PORT=${GPUPANEL_HTTPS_PORT:-8443}
SERVER_HOST=${GPUPANEL_SERVER_HOST:-127.0.0.1}
ADMIN_USER=${GPUPANEL_ADMIN_USER:-admin}

echo "==> 1/8 服务账号"
id -u gpupanel >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin gpupanel

echo "==> 2/8 代码与前端"
mkdir -p "$APP_DIR/backend" "$APP_DIR/frontend" "$APP_DIR/data"
rm -rf "$APP_DIR/backend/app" "$APP_DIR/frontend/dist" "$APP_DIR/agent-tools"
cp -r "$SRC/backend/app" "$APP_DIR/backend/"
cp "$SRC/backend/requirements.txt" "$APP_DIR/backend/"
cp -r "$SRC/frontend/dist" "$APP_DIR/frontend/"
if [ -d "$SRC/agent-tools" ]; then
  cp -r "$SRC/agent-tools" "$APP_DIR/"
fi

echo "==> 3/8 采集私钥"
install -o gpupanel -g gpupanel -m 600 "$SRC/collector_ed25519" "$APP_DIR/data/collector_ed25519"

echo "==> 4/8 Python 虚拟环境与依赖"
if [ ! -x "$APP_DIR/venv/bin/python" ]; then
  python3 -m venv "$APP_DIR/venv"
fi
"$APP_DIR/venv/bin/pip" install -q --upgrade pip -i "$PIP_INDEX"
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/backend/requirements.txt" -i "$PIP_INDEX"
chown -R gpupanel:gpupanel "$APP_DIR"

echo "==> 5/8 环境变量文件"
if [ ! -f "$APP_DIR/gpupanel.env" ]; then
  cat > "$APP_DIR/gpupanel.env" <<EOF
GPUPANEL_DATA_DIR=/opt/gpu-panel/data
GPUPANEL_STATIC_DIR=/opt/gpu-panel/frontend/dist
GPUPANEL_COLLECTOR_KEY=/opt/gpu-panel/data/collector_ed25519
GPUPANEL_COLLECTOR_USER=observer
GPUPANEL_COLLECT_CMD=sudo -n /usr/local/bin/observer-collect
GPUPANEL_ADMIN_USER=${ADMIN_USER}
GPUPANEL_ADMIN_NOTE=初始系统管理员（部署时自动创建，请尽快修改密码）
GPUPANEL_PROBE_INTERVAL=60
GPUPANEL_PROBE_TIMEOUT=3
GPUPANEL_COLLECT_INTERVAL=60
GPUPANEL_STORAGE_INTERVAL=21600
GPUPANEL_TRUST_PROXY=1
GPUPANEL_ENABLE_DOCS=0
EOF
else
  grep -q '^GPUPANEL_ENABLE_DOCS=' "$APP_DIR/gpupanel.env" || echo 'GPUPANEL_ENABLE_DOCS=0' >> "$APP_DIR/gpupanel.env"
fi
chown gpupanel:gpupanel "$APP_DIR/gpupanel.env"
chmod 600 "$APP_DIR/gpupanel.env"

echo "==> 6/8 采集脚本 + systemd"
install -o root -g root -m 0755 "$SRC/observer-collect" /usr/local/bin/observer-collect
mkdir -p "$APP_DIR/agent"
install -m 0755 "$SRC/observer-collect" "$APP_DIR/agent/observer-collect"

cat > /etc/systemd/system/gpupanel.service <<'EOF'
[Unit]
Description=GPU Deck (GPU 集群管理平台)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=gpupanel
Group=gpupanel
WorkingDirectory=/opt/gpu-panel/backend
EnvironmentFile=/opt/gpu-panel/gpupanel.env
ExecStart=/opt/gpu-panel/venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8080
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable gpupanel.service >/dev/null 2>&1 || true
systemctl restart gpupanel.service

echo "==> 7/8 nginx (HTTPS :${HTTPS_PORT}，不占用 80/443)"
mkdir -p /etc/nginx/ssl
if [ ! -f /etc/nginx/ssl/gpu-panel.crt ]; then
  # 自签证书（10 年），首次生成后复用
  if echo "$SERVER_HOST" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$'; then
    SAN="IP:${SERVER_HOST},DNS:gpu-panel.local"
  else
    SAN="DNS:${SERVER_HOST},DNS:gpu-panel.local"
  fi
  openssl req -x509 -newkey rsa:2048 -nodes \
    -keyout /etc/nginx/ssl/gpu-panel.key -out /etc/nginx/ssl/gpu-panel.crt \
    -days 3650 -subj "/CN=${SERVER_HOST}" \
    -addext "subjectAltName=${SAN}" 2>/dev/null
  chmod 600 /etc/nginx/ssl/gpu-panel.key /etc/nginx/ssl/gpu-panel.crt
fi
sed "s/listen 8443 ssl;/listen ${HTTPS_PORT} ssl;/" "$SRC/gpu-panel.nginx.conf" > /etc/nginx/conf.d/gpu-panel.conf
chmod 644 /etc/nginx/conf.d/gpu-panel.conf
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow "${HTTPS_PORT}/tcp" comment "gpu-panel" >/dev/null || true
fi
nginx -t
systemctl reload nginx

echo "==> 8/8 自检"
sleep 2
echo -n "backend /api/health : "; curl -s -m 5 http://127.0.0.1:8080/api/health || true; echo
echo -n "nginx   :${HTTPS_PORT}  : "; curl -sk -m 5 "https://127.0.0.1:${HTTPS_PORT}/api/health" || true; echo
systemctl --no-pager --lines=5 status gpupanel.service | head -12 || true
rm -rf "$SRC" /tmp/gpu-panel-src.tar.gz
echo "==> 完成！访问地址：https://${SERVER_HOST}:${HTTPS_PORT}"
