"""首次启动时的可选默认主机初始化。

默认为空列表（开源版本不包含任何私有机房拓扑）。
可在启动前通过环境变量 `GPUPANEL_SEED_HOSTS` 传入 JSON 数组自动建库，例如：
    GPUPANEL_SEED_HOSTS='[{"name":"gpu-01","ip":"192.0.2.10","ssh_port":22,"note":"4x RTX 4090"}]'
或启动后直接在 Web 界面「系统管理 → 主机节点」/ `python -m app.cli add-host` 中添加主机。
"""

from __future__ import annotations

import json
import os
import time

from .config import settings
from .db import db, get_conn

DEFAULT_HOSTS: list[dict] = []


def _load_seed_hosts() -> list[dict]:
    raw = os.environ.get("GPUPANEL_SEED_HOSTS", "").strip()
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                return [h for h in data if isinstance(h, dict) and h.get("name") and h.get("ip")]
        except ValueError:
            pass
    return list(DEFAULT_HOSTS)


def seed_hosts() -> int:
    """hosts 表为空时写入初始主机列表，返回写入条数。"""
    hosts = _load_seed_hosts()
    if not hosts:
        return 0
    conn = get_conn()
    if conn.execute("SELECT COUNT(*) AS c FROM hosts").fetchone()["c"] > 0:
        return 0
    now = time.time()
    with db() as c:
        for h in hosts:
            c.execute(
                "INSERT INTO hosts(name, ip, ssh_port, collector_user, collect_mode, enabled, "
                "                  status, gpu_count, note, created_at) "
                "VALUES(?,?,?,?,?,1,'unknown',0,?,?)",
                (
                    h["name"],
                    h["ip"],
                    int(h.get("ssh_port", 22)),
                    h.get("collector_user") or settings.collector_user,
                    h.get("collect_mode") or "ssh",
                    h.get("note"),
                    now,
                ),
            )
    return len(hosts)
