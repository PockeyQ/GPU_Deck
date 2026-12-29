#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把平台部署到目标管理服务器（从开发机执行，通过 SSH + sudo）。

用法（在仓库根目录）:
    backend/.venv/Scripts/python.exe deploy/deploy.py \
        --host <SERVER_IP> --port 22 --user <SSH_USER> --https-port 8443 --password <SSH_PASS>

也支持通过环境变量或本地（已 gitignore）`.secrets/deploy.env` 提供默认参数：
    GPUDECK_DEPLOY_HOST / GPUDECK_DEPLOY_PORT / GPUDECK_DEPLOY_USER / GPUDECK_HTTPS_PORT

做的事:
  1. 打包 backend/、frontend/dist、agent-tools/、采集脚本、采集私钥、nginx 配置与安装脚本
  2. 上传到目标主机 /tmp/gpu-panel-src.tar.gz 并解包
  3. 通过 sudo 运行 remote_install.sh（建账号、装 venv 依赖、systemd、nginx，并在结束后清理 /tmp）
"""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import shlex
import sys
import tarfile
from pathlib import Path

import asyncssh

ROOT = Path(__file__).resolve().parent.parent


def _load_local_deploy_env() -> dict[str, str]:
    env_file = ROOT / ".secrets" / "deploy.env"
    vals: dict[str, str] = {}
    if env_file.is_file():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def build_tarball() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        def add(src: Path, arcname: str):
            tar.add(str(src), arcname=arcname, filter=lambda ti: (
                None if "__pycache__" in ti.name or ti.name.endswith(".pyc") else ti
            ))

        add(ROOT / "backend" / "app", "backend/app")
        add(ROOT / "backend" / "requirements.txt", "backend/requirements.txt")
        add(ROOT / "frontend" / "dist", "frontend/dist")
        add(ROOT / "agent" / "observer-collect", "observer-collect")
        if (ROOT / "agent-tools").is_dir():
            add(ROOT / "agent-tools", "agent-tools")
        add(ROOT / ".secrets" / "collector_ed25519", "collector_ed25519")
        add(ROOT / "deploy" / "gpu-panel.nginx.conf", "gpu-panel.nginx.conf")
        add(ROOT / "deploy" / "remote_install.sh", "remote_install.sh")
    return buf.getvalue()


async def main(host: str, port: int, user: str, password: str, https_port: int = 8443) -> int:
    if not (ROOT / "frontend" / "dist" / "index.html").exists():
        print("frontend/dist 不存在，请先在 frontend/ 执行 npm install && npm run build")
        return 1
    if not (ROOT / ".secrets" / "collector_ed25519").exists():
        print(".secrets/collector_ed25519 不存在，请先生成只读采集私钥：ssh-keygen -t ed25519 -N '' -f .secrets/collector_ed25519")
        return 1

    print("打包中…")
    blob = build_tarball()
    print("  包大小 %.1f KB" % (len(blob) / 1024))

    async with asyncssh.connect(
        host, port=port, username=user, password=password, known_hosts=None,
        connect_timeout=15,
    ) as conn:
        print("上传到 %s:/tmp/gpu-panel-src.tar.gz …" % host)
        async with conn.start_sftp_client() as sftp:
            async with sftp.open("/tmp/gpu-panel-src.tar.gz", "wb") as fh:
                await fh.write(blob)

        await conn.run(
            "rm -rf /tmp/gpu-panel-src && mkdir -p /tmp/gpu-panel-src && "
            "tar xzf /tmp/gpu-panel-src.tar.gz -C /tmp/gpu-panel-src",
            check=True,
        )
        print("执行远程安装（sudo，HTTPS 端口 %d）…" % https_port)
        res = await conn.run(
            "sudo -S -p '' GPUPANEL_HTTPS_PORT=%d GPUPANEL_SERVER_HOST=%s bash /tmp/gpu-panel-src/remote_install.sh"
            % (https_port, shlex.quote(host)),
            input=password + "\n",
            check=False,
        )
        print(res.stdout or "")
        if (res.stderr or "").strip():
            print("[stderr]", res.stderr.strip()[:2000])
        return res.exit_status or 0


if __name__ == "__main__":
    local_env = _load_local_deploy_env()
    def _default(key: str, fallback: str = "") -> str:
        return os.environ.get(key) or local_env.get(key) or fallback

    ap = argparse.ArgumentParser(description="将 GPU Deck 一键部署到目标 Linux 管理服务器")
    ap.add_argument("--host", default=_default("GPUDECK_DEPLOY_HOST"), help="目标服务器 IP 或域名")
    ap.add_argument("--port", type=int, default=int(_default("GPUDECK_DEPLOY_PORT", "22")), help="SSH 端口（默认 22）")
    ap.add_argument("--user", default=_default("GPUDECK_DEPLOY_USER"), help="具备 sudo 权限的 SSH 用户名")
    ap.add_argument("--password", default=_default("GPUDECK_DEPLOY_PASSWORD"), help="SSH / sudo 密码")
    ap.add_argument(
        "--https-port",
        type=int,
        default=int(_default("GPUDECK_HTTPS_PORT", "8443")),
        help="对外 HTTPS 端口（默认 8443，建议使用非标准端口避开 80/443 扫描）",
    )
    args = ap.parse_args()
    if not args.host or not args.user or not args.password:
        ap.error("请通过参数或环境变量/.secrets/deploy.env 提供 --host、--user 和 --password")
    if not (1024 <= args.https_port <= 65535):
        ap.error("--https-port 必须在 1024~65535 之间")
    sys.exit(asyncio.run(main(args.host, args.port, args.user, args.password, args.https_port)))
