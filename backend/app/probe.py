"""探活：独立于采集的轻量 TCP 检查（连 SSH 端口）。

采集（60s 一次）失败会把主机标成离线，但采集要登录 + 跑脚本，偏重；
这里再做一个纯 TCP 连接探测，默认 60s 一次（GPUPANEL_PROBE_INTERVAL 可调），
状态变化（up/down）写审计，方便回溯“服务器什么时候崩的”。
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from .config import settings
from .db import db, get_conn


async def tcp_probe(ip: str, port: int, timeout: float) -> tuple[bool, str | None]:
    writer = None
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout=timeout)
        return True, None
    except asyncio.TimeoutError:
        return False, "TCP 连接超时（%ss）" % timeout
    except OSError as exc:
        return False, str(exc) or exc.__class__.__name__
    finally:
        if writer is not None:
            try:
                writer.close()
            except Exception:                             # noqa: BLE001
                pass


def effective_status(host: dict[str, Any]) -> str:
    """综合探活与采集结果得出展示状态。

    * 探活不通            → offline
    * 探活通、采集报错     → error（机器活着但采集脚本/权限有问题）
    * 探活通、采集正常     → online
    * 还没探活过           → 用采集写入的 status
    """
    if not host.get("enabled", 1):
        return host.get("status") or "unknown"
    if host.get("last_probe_at"):
        if not host.get("probe_ok"):
            return "offline"
        if host.get("last_error"):
            return "error"
        return "online" if host.get("last_seen_at") else "unknown"
    return host.get("status") or "unknown"


async def probe_all() -> list[dict[str, Any]]:
    rows = [
        dict(r) for r in get_conn()
        .execute("SELECT id, name, ip, ssh_port, probe_ok FROM hosts WHERE enabled = 1")
        .fetchall()
    ]
    results = await asyncio.gather(
        *[tcp_probe(r["ip"], r["ssh_port"], settings.probe_timeout) for r in rows]
    )
    now = time.time()
    summary = []
    with db() as conn:
        for host, (ok, err) in zip(rows, results):
            conn.execute(
                "UPDATE hosts SET probe_ok = ?, last_probe_at = ?, probe_error = ? WHERE id = ?",
                (1 if ok else 0, now, err, host["id"]),
            )
            prev = host["probe_ok"]
            # 首次探活就不通也记一条 host_down；从未通到通记 host_up
            if (prev is None and not ok) or (prev is not None and bool(prev) != ok):
                conn.execute(
                    "INSERT INTO audit(ts, user_id, username, action, host_id, detail, ip) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (now, None, "system", "host_up" if ok else "host_down", host["id"],
                     json.dumps({"error": err}, ensure_ascii=False), None),
                )
            summary.append({"id": host["id"], "name": host["name"], "ok": ok, "error": err})
    return summary


async def probe_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await probe_all()
        except Exception as exc:                          # noqa: BLE001
            print("[probe] 异常：%r" % exc, flush=True)
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.probe_interval)
        except asyncio.TimeoutError:
            pass
