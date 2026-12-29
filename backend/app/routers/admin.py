"""管理员：主机、用户、审计、采集触发。"""

from __future__ import annotations

import asyncio
import shlex
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import security
from ..collector import CollectError, collect, collect_all, get_host
from ..config import settings
from ..db import db, get_conn
from ..deps import client_ip, log_audit, require_admin
from ..probe import effective_status
from ..rollup import run_rollup
from ..session import load_credential, open_user_session
from ..models import (
    AuditOut, HostAdminOut, HostCreate, HostUpdate, UserCreate, UserOut, UserUpdate,
)

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])

FORBIDDEN_OS_USERS = {
    "root", "observer", "gpupanel", "ubuntu", "admin", "nobody", "daemon",
    "bin", "sys", "www-data", "sshd", "systemd-network",
}


class OsUserProvisionBody(BaseModel):
    host_ids: list[int] = Field(min_length=1)
    username: str = Field(min_length=2, max_length=32, pattern=r"^[a-z_][a-z0-9_-]{1,31}$")
    password: str = Field(min_length=8, max_length=128)
    ssh_pubkey: Optional[str] = Field(default=None, max_length=4096)
    home_base: Optional[str] = Field(default=None, max_length=128, pattern=r"^/[A-Za-z0-9_./-]+$")
    sudo_password_override: Optional[str] = Field(default=None, max_length=256)
    create_panel_user: bool = True
    panel_must_change_password: bool = True
    auto_save_credentials: bool = True
    note: Optional[str] = Field(default=None, max_length=256)


def _host_out(row) -> HostAdminOut:
    data = dict(row)
    data["enabled"] = bool(data["enabled"])
    data["status"] = effective_status(data)
    if data.get("probe_ok") is not None:
        data["probe_ok"] = bool(data["probe_ok"])
    return HostAdminOut(**data)


def _user_out(row) -> UserOut:
    return UserOut(
        id=row["id"],
        username=row["username"],
        is_admin=bool(row["is_admin"]),
        is_active=bool(row["is_active"]),
        must_change_password=bool(row["must_change_password"]) if "must_change_password" in row.keys() else False,
        note=row["note"],
        created_at=row["created_at"],
        last_login_at=row["last_login_at"],
    )


# --------------------------------------------------------------------------- #
# 主机
# --------------------------------------------------------------------------- #
@router.get("/hosts", response_model=list[HostAdminOut])
def list_hosts():
    rows = get_conn().execute("SELECT * FROM hosts ORDER BY name").fetchall()
    return [_host_out(r) for r in rows]


@router.post("/hosts", response_model=HostAdminOut)
def create_host(body: HostCreate, request: Request, admin: dict = Depends(require_admin)):
    now = time.time()
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO hosts(name, ip, ssh_port, collector_user, collect_mode, enabled, "
            "                  status, gpu_count, expected_gpu_count, note, created_at) "
            "VALUES(?,?,?,?,?,1,'unknown',0,?,?,?)",
            (body.name, body.ip, body.ssh_port, body.collector_user, body.collect_mode,
             body.expected_gpu_count, body.note, now),
        )
        host_id = cur.lastrowid
    log_audit("host_created", admin, host_id, body.model_dump(), client_ip(request))
    row = get_conn().execute("SELECT * FROM hosts WHERE id = ?", (host_id,)).fetchone()
    return _host_out(row)


@router.patch("/hosts/{host_id}", response_model=HostAdminOut)
def update_host(
    host_id: int, body: HostUpdate, request: Request, admin: dict = Depends(require_admin)
):
    host = get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="主机不存在")

    fields = body.model_dump(exclude_unset=True)
    if not fields:
        return _host_out(host)
    # 改了地址/端口/账号，旧指纹就不可信了，必须重新 TOFU
    if any(k in fields for k in ("ip", "ssh_port")):
        fields["host_key_fp"] = None
    sets = ", ".join("%s = ?" % k for k in fields)
    with db() as conn:
        conn.execute(
            "UPDATE hosts SET %s WHERE id = ?" % sets,
            (*fields.values(), host_id),
        )
    log_audit("host_updated", admin, host_id, fields, client_ip(request))
    return _host_out(get_host(host_id))


@router.delete("/hosts/{host_id}")
def delete_host(host_id: int, request: Request, admin: dict = Depends(require_admin)):
    if get_host(host_id) is None:
        raise HTTPException(status_code=404, detail="主机不存在")
    with db() as conn:
        conn.execute("DELETE FROM hosts WHERE id = ?", (host_id,))
    log_audit("host_deleted", admin, host_id, None, client_ip(request))
    return {"ok": True}


@router.post("/hosts/{host_id}/collect")
async def trigger_collect(
    host_id: int,
    request: Request,
    mode: str = Query("fast", pattern="^(fast|storage)$"),
    admin: dict = Depends(require_admin),
):
    """手动触发一次采集。storage 会跑 du，比较慢。"""
    if get_host(host_id) is None:
        raise HTTPException(status_code=404, detail="主机不存在")
    log_audit("collect_triggered", admin, host_id, {"mode": mode}, client_ip(request))
    try:
        payload = await collect(host_id, mode)
    except CollectError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    part = payload.get(mode) or {}
    return {"ok": True, "mode": mode, "ts": part.get("ts"), "errors": part.get("errors") or []}


@router.post("/hosts/{host_id}/reset-hostkey")
def reset_host_key(host_id: int, request: Request, admin: dict = Depends(require_admin)):
    """重装系统后指纹变了，用这个显式放行并留痕。"""
    host = get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="主机不存在")
    with db() as conn:
        conn.execute("UPDATE hosts SET host_key_fp = NULL WHERE id = ?", (host_id,))
        conn.execute(
            "INSERT INTO host_key_history(host_id, ts, fingerprint, changed_by) "
            "VALUES(?,?,?,?)",
            (host_id, time.time(), "RESET", admin["username"]),
        )
    log_audit("host_key_reset", admin, host_id, None, client_ip(request))
    return {"ok": True}


@router.get("/hosts/{host_id}/key-history")
def host_key_history(host_id: int):
    rows = get_conn().execute(
        "SELECT id, ts, fingerprint, changed_by FROM host_key_history "
        "WHERE host_id = ? ORDER BY ts DESC LIMIT 50",
        (host_id,),
    ).fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------------------- #
# 用户
# --------------------------------------------------------------------------- #
@router.get("/users", response_model=list[UserOut])
def list_users():
    rows = get_conn().execute("SELECT * FROM users ORDER BY username").fetchall()
    return [_user_out(r) for r in rows]


@router.post("/users", response_model=UserOut)
def create_user(body: UserCreate, request: Request, admin: dict = Depends(require_admin)):
    exists = get_conn().execute(
        "SELECT 1 FROM users WHERE username = ?", (body.username,)
    ).fetchone()
    if exists:
        raise HTTPException(status_code=409, detail="用户名已存在")
    now = time.time()
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO users(username, password_hash, is_admin, is_active, must_change_password, note, created_at) "
            "VALUES(?,?,?,1,?,?,?)",
            (body.username, security.hash_password(body.password), int(body.is_admin),
             int(body.must_change_password), body.note, now),
        )
        user_id = cur.lastrowid
    log_audit("user_created", admin, None, {"username": body.username, "is_admin": body.is_admin},
              client_ip(request))
    row = get_conn().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _user_out(row)


def _count_admins() -> int:
    return get_conn().execute(
        "SELECT COUNT(*) AS c FROM users WHERE is_admin = 1 AND is_active = 1"
    ).fetchone()["c"]


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, body: UserUpdate, request: Request, admin: dict = Depends(require_admin)
):
    row = get_conn().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="用户不存在")

    fields: dict = {}
    if body.password:
        fields["password_hash"] = security.hash_password(body.password)
    if body.is_admin is not None:
        fields["is_admin"] = int(body.is_admin)
    if body.is_active is not None:
        fields["is_active"] = int(body.is_active)
    if body.must_change_password is not None:
        fields["must_change_password"] = int(body.must_change_password)
    if body.note is not None:
        fields["note"] = body.note

    if user_id == admin["id"] and (
        fields.get("is_admin") == 0 or fields.get("is_active") == 0
    ):
        raise HTTPException(status_code=400, detail="不能把自己降权或停用")
    if row["is_admin"] and row["is_active"] and (
        fields.get("is_admin") == 0 or fields.get("is_active") == 0
    ) and _count_admins() <= 1:
        raise HTTPException(status_code=400, detail="至少要保留一个可用的管理员")

    if fields:
        sets = ", ".join("%s = ?" % k for k in fields)
        with db() as conn:
            conn.execute("UPDATE users SET %s WHERE id = ?" % sets, (*fields.values(), user_id))
        audit_fields = {k: v for k, v in fields.items() if k != "password_hash"}
        log_audit("user_updated", admin, None, {"user_id": user_id, **audit_fields},
                  client_ip(request))

    row = get_conn().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _user_out(row)


@router.delete("/users/{user_id}")
def delete_user(user_id: int, request: Request, admin: dict = Depends(require_admin)):
    row = get_conn().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user_id == admin["id"]:
        raise HTTPException(status_code=400, detail="不能删除自己")
    if row["is_admin"] and row["is_active"] and _count_admins() <= 1:
        raise HTTPException(status_code=400, detail="至少要保留一个可用的管理员")
    with db() as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    log_audit("user_deleted", admin, None, {"username": row["username"]}, client_ip(request))
    return {"ok": True}


# --------------------------------------------------------------------------- #
# 跨服务器安全新增 Linux 用户（使用管理员本人 SSH 凭据 + 运行时内存 sudo -S）
# --------------------------------------------------------------------------- #
async def _provision_single_host(
    hid: int,
    body: OsUserProvisionBody,
    admin: dict,
) -> dict:
    host = get_host(hid)
    if host is None:
        return {"host_id": hid, "host_name": f"#{hid}", "ok": False, "error": "主机不存在"}
    cred = load_credential(admin["id"], hid)
    if cred is None:
        return {
            "host_id": hid,
            "host_name": host["name"],
            "ok": False,
            "error": "管理员尚未在「我的凭据」配置该主机的 SSH 账号",
        }
    sudo_pwd = body.sudo_password_override or (cred["secret"] if cred["auth_type"] == "password" else "")
    if not sudo_pwd:
        return {
            "host_id": hid,
            "host_name": host["name"],
            "ok": False,
            "error": "该主机使用密钥认证，请填写临时 sudo 密码",
        }

    uname = body.username
    home_arg = f"-d {shlex.quote(body.home_base.rstrip('/') + '/' + uname)}" if body.home_base else ""
    pubkey = (body.ssh_pubkey or "").strip()

    script_lines = [
        "set -euo pipefail",
        f"U={shlex.quote(uname)}",
        "CREATED=0",
        "if id -u \"$U\" >/dev/null 2>&1; then",
        "  echo '__ALREADY_EXISTS__'",
        "else",
        f"  useradd -m -s /bin/bash {home_arg} \"$U\"",
        "  CREATED=1",
        "fi",
        f"printf '%s:%s\\n' \"$U\" {shlex.quote(body.password)} | chpasswd",
        "HOME_DIR=$(getent passwd \"$U\" | cut -d: -f6)",
    ]
    if pubkey:
        script_lines.extend([
            "mkdir -p \"$HOME_DIR/.ssh\"",
            f"grep -qxF {shlex.quote(pubkey)} \"$HOME_DIR/.ssh/authorized_keys\" 2>/dev/null || printf '%s\\n' {shlex.quote(pubkey)} >> \"$HOME_DIR/.ssh/authorized_keys\"",
            "chown -R \"$U:$U\" \"$HOME_DIR/.ssh\"",
            "chmod 700 \"$HOME_DIR/.ssh\" && chmod 600 \"$HOME_DIR/.ssh/authorized_keys\"",
        ])
    script_lines.append("echo \"__HOME__=$HOME_DIR\"")
    script_lines.append("echo \"__CREATED__=$CREATED\"")
    script = "\n".join(script_lines) + "\n"

    try:
        ssh_conn, _, _ = await open_user_session(hid, admin)
    except HTTPException as exc:
        return {"host_id": hid, "host_name": host["name"], "ok": False, "error": str(exc.detail)}
    except Exception as exc:                                  # noqa: BLE001
        return {"host_id": hid, "host_name": host["name"], "ok": False, "error": str(exc)}

    try:
        res = await asyncio.wait_for(
            ssh_conn.run("sudo -S -p '' bash -s", input=sudo_pwd + "\n" + script, check=False),
            timeout=30,
        )
        stdout = res.stdout or ""
        stderr = (res.stderr or "").strip()
        if res.exit_status != 0:
            return {
                "host_id": hid,
                "host_name": host["name"],
                "ok": False,
                "error": (stderr or stdout or f"退出码 {res.exit_status}")[:300],
            }
        home_dir = ""
        for ln in stdout.splitlines():
            if ln.startswith("__HOME__="):
                home_dir = ln.split("=", 1)[1].strip()
        return {
            "host_id": hid,
            "host_name": host["name"],
            "ok": True,
            "created": "__CREATED__=1" in stdout,
            "already_existed": "__ALREADY_EXISTS__" in stdout,
            "home": home_dir,
        }
    except asyncio.TimeoutError:
        return {"host_id": hid, "host_name": host["name"], "ok": False, "error": "SSH 建号超时"}
    finally:
        ssh_conn.close()


@router.post("/os-users/provision")
async def provision_os_user(
    body: OsUserProvisionBody,
    request: Request,
    admin: dict = Depends(require_admin),
):
    """在选中的多台服务器上批量创建 Linux 账号，并可选一步创建平台账号与自动绑定凭据。"""
    if body.username in FORBIDDEN_OS_USERS:
        raise HTTPException(status_code=400, detail=f"禁止操作系统保留用户名：{body.username}")
    if body.ssh_pubkey and ("\n" in body.ssh_pubkey.strip() or "\r" in body.ssh_pubkey.strip()):
        raise HTTPException(status_code=400, detail="SSH 公钥请只填单行")

    hids = list(dict.fromkeys(body.host_ids))
    results = await asyncio.gather(*[_provision_single_host(hid, body, admin) for hid in hids])

    panel_user_created = False
    panel_user_id = None
    creds_saved = 0
    now = time.time()

    if body.create_panel_user:
        conn = get_conn()
        existing = conn.execute("SELECT id FROM users WHERE username = ?", (body.username,)).fetchone()
        if existing:
            panel_user_id = existing["id"]
        else:
            with db() as wconn:
                cur = wconn.execute(
                    "INSERT INTO users(username, password_hash, is_admin, is_active, must_change_password, note, created_at) "
                    "VALUES(?,?,0,1,?,?,?)",
                    (
                        body.username,
                        security.hash_password(body.password),
                        int(body.panel_must_change_password),
                        body.note or "跨机一键开号创建",
                        now,
                    ),
                )
                panel_user_id = cur.lastrowid
                panel_user_created = True

        if body.auto_save_credentials and panel_user_id:
            enc = security.encrypt_secret(body.password)
            with db() as wconn:
                for r in results:
                    if not r["ok"]:
                        continue
                    wconn.execute(
                        "INSERT INTO credentials(user_id, host_id, ssh_user, auth_type, secret_enc, created_at, updated_at) "
                        "VALUES(?,?,?,'password',?,?,?) "
                        "ON CONFLICT(user_id, host_id) DO UPDATE SET "
                        "  ssh_user = excluded.ssh_user, auth_type = 'password', "
                        "  secret_enc = excluded.secret_enc, updated_at = excluded.updated_at",
                        (panel_user_id, r["host_id"], body.username, enc, now, now),
                    )
                    creds_saved += 1

    log_audit(
        "os_user_provisioned",
        admin,
        None,
        {
            "username": body.username,
            "ok_hosts": [r["host_name"] for r in results if r["ok"]],
            "failed_hosts": [r["host_name"] for r in results if not r["ok"]],
            "panel_user_created": panel_user_created,
            "creds_saved": creds_saved,
        },
        client_ip(request),
    )
    return {
        "ok": any(r["ok"] for r in results),
        "username": body.username,
        "results": results,
        "panel_user_created": panel_user_created,
        "creds_saved": creds_saved,
    }


# --------------------------------------------------------------------------- #
# 审计 / 运行状态
# --------------------------------------------------------------------------- #
@router.post("/collect-all")
async def trigger_collect_all(
    request: Request,
    mode: str = Query("fast", pattern="^(fast|storage)$"),
    admin: dict = Depends(require_admin),
):
    """手动触发全部已启用主机的采集。"""
    log_audit("collect_all_triggered", admin, None, {"mode": mode}, client_ip(request))
    results = await collect_all(mode)
    return {"ok": True, "mode": mode, "results": results}


@router.post("/rollup")
def trigger_rollup(request: Request, admin: dict = Depends(require_admin)):
    """手动执行一次降采样与过期清理。"""
    log_audit("rollup_triggered", admin, None, None, client_ip(request))
    deleted = run_rollup()
    return {"ok": True, "deleted": deleted}


@router.get("/audit", response_model=list[AuditOut])
def list_audit(
    limit: int = Query(200, ge=1, le=1000),
    action: Optional[str] = Query(None),
    username: Optional[str] = Query(None),
    host_id: Optional[int] = Query(None),
    q: Optional[str] = Query(None),
):
    sql = "SELECT * FROM audit WHERE 1=1"
    params: list = []
    if action:
        sql += " AND action = ?"
        params.append(action)
    if username:
        sql += " AND username = ?"
        params.append(username)
    if host_id is not None:
        sql += " AND host_id = ?"
        params.append(host_id)
    if q:
        like = f"%{q}%"
        sql += " AND (username LIKE ? OR action LIKE ? OR detail LIKE ? OR ip LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY ts DESC LIMIT ?"
    params.append(limit)
    return [AuditOut(**dict(r)) for r in get_conn().execute(sql, params).fetchall()]


@router.get("/status")
def status():
    key_ok = settings.collector_key_path.exists()
    conn = get_conn()
    hosts_rows = conn.execute(
        "SELECT enabled, status, last_seen_at, last_error, probe_ok, last_probe_at FROM hosts"
    ).fetchall()
    hosts_online = sum(
        1 for r in hosts_rows if r["enabled"] and effective_status(dict(r)) == "online"
    )
    db_size = settings.db_path.stat().st_size if settings.db_path.exists() else 0
    counts = {
        "hosts": len(hosts_rows),
        "hosts_online": hosts_online,
        "users": conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"],
        "gpu_samples": conn.execute("SELECT COUNT(*) AS c FROM gpu_samples").fetchone()["c"],
        "gpu_rollup": conn.execute("SELECT COUNT(*) AS c FROM gpu_rollup").fetchone()["c"],
        "audit": conn.execute("SELECT COUNT(*) AS c FROM audit").fetchone()["c"],
    }
    return {
        "probe_interval": settings.probe_interval,
        "collect_interval": settings.collect_interval,
        "storage_interval": settings.storage_interval,
        "collector_user": settings.collector_user,
        "collector_key_path": str(settings.collector_key_path),
        "collector_key_present": key_ok,
        "collect_cmd": settings.collect_cmd,
        "raw_retention_days": settings.raw_retention_days,
        "rollup_retention_days": settings.rollup_retention_days,
        "enable_docs": settings.enable_docs,
        "db_size_bytes": db_size,
        "counts": counts,
    }
