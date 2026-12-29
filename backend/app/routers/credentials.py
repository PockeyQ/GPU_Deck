"""每个用户自己在各台机器上的 SSH 凭据（加密存储）。

用户名在各台机器上不统一，所以凭据是 (用户, 主机) 一条。
"""

from __future__ import annotations

import asyncio
import time

import asyncssh
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import security
from ..collector import get_host
from ..db import db, get_conn
from ..deps import client_ip, get_current_user, log_audit
from ..models import AuthType, CredentialIn, CredentialOut
from ..session import open_user_session

router = APIRouter(prefix="/api/credentials", tags=["credentials"])


class BatchCredentialIn(BaseModel):
    host_ids: list[int] = Field(min_length=1)
    ssh_user: str = Field(min_length=1, max_length=64)
    auth_type: AuthType = "password"
    secret: str = Field(min_length=1, max_length=16384)


@router.get("", response_model=list[CredentialOut])
def list_credentials(user: dict = Depends(get_current_user)):
    rows = get_conn().execute(
        "SELECT c.host_id, h.name AS host_name, c.ssh_user, c.auth_type, c.updated_at "
        "FROM credentials c JOIN hosts h ON h.id = c.host_id WHERE c.user_id = ? "
        "ORDER BY h.name",
        (user["id"],),
    ).fetchall()
    return [CredentialOut(**dict(r)) for r in rows]


@router.put("/{host_id}")
async def set_credential(
    host_id: int,
    req: CredentialIn,
    request: Request,
    user: dict = Depends(get_current_user),
):
    host = get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="主机不存在")

    secret = req.secret
    if req.auth_type == "key":
        # 提前校验私钥能否解析，别等用户点终端时才报错
        try:
            await asyncio.to_thread(asyncssh.import_private_key, secret)
        except Exception as exc:                              # noqa: BLE001
            raise HTTPException(
                status_code=400, detail="私钥无法解析（暂不支持带口令的私钥）：%s" % exc
            ) from exc

    now = time.time()
    enc = security.encrypt_secret(secret)
    with db() as conn:
        conn.execute(
            "INSERT INTO credentials(user_id, host_id, ssh_user, auth_type, secret_enc, "
            "                       created_at, updated_at) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(user_id, host_id) DO UPDATE SET "
            "  ssh_user = excluded.ssh_user, auth_type = excluded.auth_type, "
            "  secret_enc = excluded.secret_enc, updated_at = excluded.updated_at",
            (user["id"], host_id, req.ssh_user, req.auth_type, enc, now, now),
        )
    log_audit(
        "credential_saved", user, host_id,
        {"ssh_user": req.ssh_user, "auth_type": req.auth_type}, client_ip(request),
    )
    return {"ok": True}


@router.post("/batch")
async def batch_set_credentials(
    req: BatchCredentialIn,
    request: Request,
    user: dict = Depends(get_current_user),
):
    """一次把相同的 SSH 凭据应用到多台主机，减少重复输入。"""
    if req.auth_type == "key":
        try:
            await asyncio.to_thread(asyncssh.import_private_key, req.secret)
        except Exception as exc:                              # noqa: BLE001
            raise HTTPException(
                status_code=400, detail="私钥无法解析（暂不支持带口令的私钥）：%s" % exc
            ) from exc

    now = time.time()
    enc = security.encrypt_secret(req.secret)
    saved: list[int] = []
    ip = client_ip(request)
    with db() as conn:
        for hid in dict.fromkeys(req.host_ids):
            if get_host(hid) is None:
                continue
            conn.execute(
                "INSERT INTO credentials(user_id, host_id, ssh_user, auth_type, secret_enc, "
                "                       created_at, updated_at) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(user_id, host_id) DO UPDATE SET "
                "  ssh_user = excluded.ssh_user, auth_type = excluded.auth_type, "
                "  secret_enc = excluded.secret_enc, updated_at = excluded.updated_at",
                (user["id"], hid, req.ssh_user, req.auth_type, enc, now, now),
            )
            saved.append(hid)
    for hid in saved:
        log_audit(
            "credential_saved", user, hid,
            {"ssh_user": req.ssh_user, "auth_type": req.auth_type, "batch": True}, ip,
        )
    if not saved:
        raise HTTPException(status_code=404, detail="没有找到有效主机")
    return {"ok": True, "saved_host_ids": saved}


@router.delete("/{host_id}")
def delete_credential(host_id: int, request: Request, user: dict = Depends(get_current_user)):
    with db() as conn:
        cur = conn.execute(
            "DELETE FROM credentials WHERE user_id = ? AND host_id = ?",
            (user["id"], host_id),
        )
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="没有这条凭据")
    log_audit("credential_deleted", user, host_id, None, client_ip(request))
    return {"ok": True}


@router.post("/{host_id}/test")
async def test_credential(host_id: int, user: dict = Depends(get_current_user)):
    """用已保存的凭据真连一次，成功即返回主机指纹。"""
    conn, host, cred = await open_user_session(host_id, user)
    try:
        result = await asyncio.wait_for(conn.run("id -un", check=False), timeout=10)
        who = (result.stdout or "").strip()
        ok = result.exit_status == 0 and who == cred["ssh_user"]
        return {
            "ok": ok,
            "remote_user": who,
            "expected_user": cred["ssh_user"],
            "message": "" if ok else "连上了，但远端身份是 %r，与配置的 %r 不一致" % (who, cred["ssh_user"]),
        }
    finally:
        conn.close()
