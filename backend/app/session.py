"""用“用户自己的凭据”建立到某台机器的 SSH 会话（Web 终端与 SFTP 共用）。"""

from __future__ import annotations

import time
from typing import Any

from fastapi import HTTPException, status

from . import security
from .collector import get_host
from .db import db, get_conn
from .deps import log_audit
from .ssh import SSHError, open_connection


def load_credential(user_id: int, host_id: int) -> dict[str, Any] | None:
    row = get_conn().execute(
        "SELECT * FROM credentials WHERE user_id = ? AND host_id = ?",
        (user_id, host_id),
    ).fetchone()
    if row is None:
        return None
    cred = dict(row)
    cred["secret"] = security.decrypt_secret(cred["secret_enc"])
    return cred


def pin_host_key(host: dict[str, Any], fp: str | None, user: dict[str, Any]) -> None:
    """首次连接时固定主机指纹，并留下审计记录。"""
    if not fp or fp == "unknown" or host.get("host_key_fp"):
        return
    with db() as conn:
        conn.execute("UPDATE hosts SET host_key_fp = ? WHERE id = ?", (fp, host["id"]))
        conn.execute(
            "INSERT INTO host_key_history(host_id, ts, fingerprint, changed_by) "
            "VALUES(?,?,?,?)",
            (host["id"], time.time(), fp, user["username"]),
        )
    log_audit("host_key_pinned", user, host["id"], {"fingerprint": fp})


async def open_user_session(host_id: int, user: dict[str, Any]):
    """返回 (conn, host, cred)。调用方负责 conn.close()。"""
    host = get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="主机不存在")
    if not host["enabled"]:
        raise HTTPException(status_code=400, detail="该主机已被停用")

    cred = load_credential(user["id"], host_id)
    if cred is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="还没有配置这台机器的账号，请先在“我的凭据”里填写",
        )

    try:
        conn, fp = await open_connection(
            host["ip"], host["ssh_port"], cred["ssh_user"], cred["auth_type"],
            cred["secret"], known_fp=host["host_key_fp"],
        )
    except SSHError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="连接 %s 失败：%s" % (host["name"], exc),
        ) from exc

    pin_host_key(host, fp, user)
    return conn, host, cred
