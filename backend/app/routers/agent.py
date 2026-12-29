"""面向 Coding Agent（Codex / Claude Code / Antigravity / MCP）的专属接口。

特性：
  * 支持账号密码登录换 JWT（POST /api/agent/login），也支持个人 PAT（gp_pat_...）
  * 每次关键接口均自动附带有效课题组公告与维护窗口，防止 Agent 漏看维护通知
  * 选卡自动规避维护节点、他人已预约卡、高显存占用卡
  * Agent 通过 tmux 启动训练任务时，强制校验必须已填写有效预约 ID
"""

from __future__ import annotations

import asyncio
import json
import posixpath
import secrets
import shlex
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from .. import security
from ..collector import get_host
from ..db import db, get_conn
from ..deps import (
    client_ip,
    get_current_user,
    hash_api_token,
    log_audit,
)
from ..models import LoginRequest
from ..probe import effective_status
from ..session import open_user_session
from .announcements import get_active_announcements
from .calendar import (
    ReservationCreate,
    create_reservation_core,
    list_active_reservations,
)

router = APIRouter(prefix="/api/agent", tags=["agent"])


class TokenCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    expires_days: Optional[int] = Field(default=90, ge=1, le=365)
    scopes: str = Field(default="read,reserve,exec", max_length=120)


class AgentReserveBody(BaseModel):
    host_id: Optional[int] = None
    host_name: Optional[str] = None
    gpu_indices: list[int] = Field(min_length=1)
    title: str = Field(min_length=1, max_length=160)
    duration_hours: float = Field(default=4.0, gt=0.1, le=336)
    start_ts: Optional[float] = None
    agent_name: str = Field(default="coding-agent", max_length=64)
    tmux_session: Optional[str] = Field(default=None, max_length=80)
    note: Optional[str] = Field(default=None, max_length=500)
    force: bool = False


class HeartbeatBody(BaseModel):
    extend_hours: float = Field(default=2.0, gt=0.1, le=168)


class AgentTmuxLaunchBody(BaseModel):
    host_id: Optional[int] = None
    host_name: Optional[str] = None
    reservation_id: int = Field(..., description="启动训练前必须先在日历预约并传入预约 ID")
    session_name: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    command: str = Field(min_length=1, max_length=4000)
    cwd: Optional[str] = Field(default=None, max_length=512)
    auto_release_hint: bool = True


def _loads(raw: Optional[str]) -> Optional[dict[str, Any]]:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _resolve_host_id(host_id: Optional[int], host_name: Optional[str]) -> int:
    if host_id is not None:
        return host_id
    if host_name:
        row = get_conn().execute(
            "SELECT id FROM hosts WHERE name = ? OR ip = ?", (host_name.strip(), host_name.strip())
        ).fetchone()
        if row:
            return int(row["id"])
        raise HTTPException(status_code=404, detail=f"未找到节点：{host_name}")
    raise HTTPException(status_code=400, detail="请提供 host_id 或 host_name")


def _gpu_is_idle(g: dict[str, Any]) -> bool:
    util = float(g.get("util") or 0.0)
    total = float(g.get("mem_total") or 0.0)
    used = float(g.get("mem_used") or 0.0)
    mp = (100.0 * used / total) if total > 0 else 100.0
    return util < 10.0 and mp < 12.0


def _build_recommendations(
    user: dict[str, Any],
    count: int = 1,
    min_vram_gb: float = 0.0,
    model: Optional[str] = None,
    duration_hours: float = 4.0,
    host_name: Optional[str] = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], set[int]]:
    now = time.time()
    until = now + duration_hours * 3600.0
    anns, maint_hosts = get_active_announcements(now)
    reservations = list_active_reservations(since_ts=now, until_ts=until, current_uid=user["id"])

    # 已被他人预约的 (host_id, gpu_index)
    reserved_by_others: dict[tuple[int, int], list[str]] = {}
    for res in reservations:
        if res["user_id"] == user["id"]:
            continue
        for gi in res["gpu_indices"]:
            reserved_by_others.setdefault((res["host_id"], gi), []).append(
                f"{res['username']}({res['title']})"
            )

    conn = get_conn()
    hosts = conn.execute(
        "SELECT id, name, ip, ssh_port, enabled, status, last_seen_at, last_error, "
        "       probe_ok, last_probe_at, note, expected_gpu_count "
        "FROM hosts WHERE enabled = 1 ORDER BY name"
    ).fetchall()
    snaps = {
        r["host_id"]: _loads(r["data"])
        for r in conn.execute("SELECT host_id, data FROM snapshots").fetchall()
    }
    creds = {
        r["host_id"]: r["ssh_user"]
        for r in conn.execute(
            "SELECT host_id, ssh_user FROM credentials WHERE user_id = ?", (user["id"],)
        ).fetchall()
    }

    recs: list[dict[str, Any]] = []
    model_q = (model or "").strip().lower()

    for h in hosts:
        if host_name and h["name"] != host_name and h["ip"] != host_name:
            continue
        hdict = dict(h)
        st = effective_status(hdict)
        if st != "online" or h["id"] in maint_hosts:
            continue
        snap = snaps.get(h["id"]) or {}
        candidates = []
        for g in snap.get("gpus") or []:
            idx = int(g.get("index") or 0)
            gname = str(g.get("name") or "")
            if model_q and model_q not in gname.lower():
                continue
            free_gb = max(0.0, float((g.get("mem_total") or 0) - (g.get("mem_used") or 0)) / (1024 ** 3))
            if free_gb < min_vram_gb:
                continue
            if not _gpu_is_idle(g):
                continue
            if (h["id"], idx) in reserved_by_others:
                continue
            candidates.append({
                "index": idx,
                "name": gname,
                "free_gb": round(free_gb, 1),
                "total_gb": round(float(g.get("mem_total") or 0) / (1024 ** 3), 1),
                "temp": g.get("temp"),
                "util": g.get("util"),
            })
        if len(candidates) >= count:
            candidates.sort(key=lambda x: (-x["free_gb"], x["temp"] or 99, x["index"]))
            picked = candidates[:count]
            indices = sorted(x["index"] for x in picked)
            recs.append({
                "host_id": h["id"],
                "host_name": h["name"],
                "ip": h["ip"],
                "ssh_port": h["ssh_port"],
                "has_credential": h["id"] in creds,
                "ssh_user": creds.get(h["id"]),
                "gpu_indices": indices,
                "cuda_visible_devices": ",".join(str(i) for i in indices),
                "total_idle_on_host": len(candidates),
                "gpus": picked,
                "min_free_gb": min(x["free_gb"] for x in picked),
            })

    recs.sort(key=lambda x: (-int(x["has_credential"]), -x["min_free_gb"], -x["total_idle_on_host"], x["host_name"]))
    return recs, anns, maint_hosts


# --------------------------------------------------------------------------- #
# 认证与个人 Agent Token 管理
# --------------------------------------------------------------------------- #
@router.post("/login")
def agent_login(req: LoginRequest, request: Request):
    """供 Coding Agent 直接使用账号密码换取 JWT，同时返回最新公告。"""
    ip = client_ip(request)
    throttle_key = f"{req.username}|{ip}"
    if security.login_throttled(throttle_key):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="失败次数过多，请稍后再试")

    row = get_conn().execute("SELECT * FROM users WHERE username = ?", (req.username,)).fetchone()
    if row is None or not row["is_active"] or not security.verify_password(req.password, row["password_hash"]):
        security.record_login_failure(throttle_key)
        log_audit("agent_login_failed", None, None, {"username": req.username}, ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")

    if row["must_change_password"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该账号需先在网页端修改初始密码后才可接入 Agent")

    security.clear_login_failures(throttle_key)
    token = security.create_token(row["id"], row["username"], bool(row["is_admin"]))
    user = dict(row)
    log_audit("agent_login", user, None, None, ip)
    anns, maint_hosts = get_active_announcements()
    return {
        "token": token,
        "token_type": "Bearer",
        "expires_in": security.settings.jwt_ttl_hours * 3600,
        "username": row["username"],
        "active_announcements": anns,
        "maintenance_host_ids": sorted(maint_hosts),
        "protocol": "必须遵守：1) 立即向用户转述 active_announcements；2) 跑任何 GPU 任务前必须先调用 /api/agent/brief 或 /api/agent/recommend 并调用 POST /api/agent/reservations 在日历贴上用途与预计时长标签；3) 严禁在维护节点跑任务；4) 任务结束/中止后必须立即调用 release 释放预约。",
        "mandatory_next_steps": [
            "若 active_announcements 非空，立刻向用户转述课题组公告与维护窗口。",
            "准备跑实验前，必须先调用 brief / recommend 选空闲卡并调用 reserve 预约贴标签。",
        ],
    }


@router.get("/tokens")
def list_tokens(user: dict = Depends(get_current_user)):
    rows = get_conn().execute(
        "SELECT id, name, token_prefix, scopes, expires_at, last_used_at, revoked, created_at "
        "FROM api_tokens WHERE user_id = ? ORDER BY created_at DESC",
        (user["id"],),
    ).fetchall()
    return [dict(r) | {"revoked": bool(r["revoked"])} for r in rows]


@router.post("/tokens")
def create_token(body: TokenCreateBody, request: Request, user: dict = Depends(get_current_user)):
    raw = "gp_pat_" + secrets.token_urlsafe(30)
    prefix = raw[:14] + "…"
    now = time.time()
    expires_at = (now + body.expires_days * 86400) if body.expires_days else None
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO api_tokens(user_id, name, token_prefix, token_hash, scopes, expires_at, created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (user["id"], body.name.strip(), prefix, hash_api_token(raw), body.scopes, expires_at, now),
        )
        tid = cur.lastrowid
    log_audit("agent_token_created", user, None, {"id": tid, "name": body.name}, client_ip(request))
    return {
        "id": tid,
        "name": body.name.strip(),
        "token": raw,
        "token_prefix": prefix,
        "scopes": body.scopes,
        "expires_at": expires_at,
        "notice": "令牌仅展示一次，请立即复制到 Agent 配置中保存。",
    }


@router.delete("/tokens/{tid}")
def revoke_token(tid: int, request: Request, user: dict = Depends(get_current_user)):
    with db() as conn:
        cur = conn.execute(
            "UPDATE api_tokens SET revoked = 1 WHERE id = ? AND user_id = ?",
            (tid, user["id"]),
        )
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="令牌不存在")
    log_audit("agent_token_revoked", user, None, {"id": tid}, client_ip(request))
    return {"ok": True}


# --------------------------------------------------------------------------- #
# Agent 核心感知与调度协议
# --------------------------------------------------------------------------- #
@router.get("/announcements")
def agent_announcements(user: dict = Depends(get_current_user)):
    anns, maint_hosts = get_active_announcements()
    return {"active_announcements": anns, "maintenance_host_ids": sorted(maint_hosts)}


@router.get("/brief")
def agent_brief(user: dict = Depends(get_current_user)):
    """一跳全景简报：公告 + 维护窗口 + 空闲卡推荐 + 我的预约 + 我的在跑任务。"""
    now = time.time()
    recs, anns, maint_hosts = _build_recommendations(user, count=1, duration_hours=4.0)
    all_res = list_active_reservations(since_ts=now, until_ts=now + 48 * 3600, current_uid=user["id"])

    conn = get_conn()
    hosts = conn.execute(
        "SELECT id, name, ip, ssh_port, enabled, status, last_seen_at, last_error, "
        "       probe_ok, last_probe_at, gpu_count, expected_gpu_count, note "
        "FROM hosts WHERE enabled = 1 ORDER BY name"
    ).fetchall()
    snaps = {
        r["host_id"]: _loads(r["data"])
        for r in conn.execute("SELECT host_id, data FROM snapshots").fetchall()
    }
    creds = {
        r["host_id"]: r["ssh_user"]
        for r in conn.execute(
            "SELECT host_id, ssh_user FROM credentials WHERE user_id = ?", (user["id"],)
        ).fetchall()
    }

    host_summaries = []
    my_jobs = []
    for h in hosts:
        hid = h["id"]
        st = effective_status(dict(h))
        snap = snaps.get(hid) or {}
        gpus = snap.get("gpus") or []
        idle_indices = [int(g.get("index") or 0) for g in gpus if st == "online" and _gpu_is_idle(g)]
        ssh_user = creds.get(hid)
        for p in snap.get("gpu_procs") or []:
            if ssh_user and p.get("user") == ssh_user:
                gobj = next((g for g in gpus if g.get("index") == p.get("gpu_index")), {})
                my_jobs.append({
                    "host_id": hid,
                    "host_name": h["name"],
                    "gpu_index": p.get("gpu_index"),
                    "gpu_util": gobj.get("util"),
                    "pid": p.get("pid"),
                    "vram_gb": round(float(p.get("mem") or 0) / (1024 ** 3), 2),
                    "etime": p.get("etime"),
                    "cwd": p.get("cwd"),
                    "cmd": p.get("cmd"),
                    "suspect_stuck": (p.get("mem") or 0) > 2 * (1024 ** 3) and (gobj.get("util") or 0) < 2 and (p.get("etime") or 0) > 1800,
                })
        host_summaries.append({
            "host_id": hid,
            "name": h["name"],
            "ip": h["ip"],
            "ssh_port": h["ssh_port"],
            "status": st,
            "in_maintenance": hid in maint_hosts,
            "has_credential": hid in creds,
            "gpu_total": len(gpus),
            "expected_gpu_count": h["expected_gpu_count"],
            "idle_gpu_indices": idle_indices,
            "models": sorted({str(g.get("name") or "") for g in gpus if g.get("name")}),
            "note": h["note"],
        })

    return {
        "ts": now,
        "user": user["username"],
        "active_announcements": anns,
        "maintenance_host_ids": sorted(maint_hosts),
        "hosts": host_summaries,
        "recommended_idle": recs,
        "upcoming_reservations": all_res,
        "my_reservations": [r for r in all_res if r["is_mine"]],
        "my_jobs": my_jobs,
        "rules": [
            "【必做 1】立刻阅读并向用户转述 active_announcements，严禁在 maintenance 维护窗口节点启动任务。",
            "【必做 2】对照 upcoming_reservations 避开已被他人预约的 GPU。",
            "【必做 3】启动任何训练/评测任务前，必须先调用 POST /api/agent/reservations 贴上用途与预计时长标签（无预约 ID 禁止启动）。",
            "【必做 4】任务正常结束、中止或报错退出后，必须立刻调用 POST /api/agent/reservations/{id}/release 释放日历标签。",
        ],
        "mandatory_next_steps": [
            "向用户播报当前有效公告与维护节点（如有）。",
            "若要启动实验：先调用 recommend -> reserve -> tmux/launch，完成后立刻 release。",
        ],
    }


@router.get("/calendar")
def agent_calendar(
    host_name: Optional[str] = Query(None),
    days_ahead: int = Query(7, ge=1, le=30),
    user: dict = Depends(get_current_user),
):
    """查看未来 N 天的显卡预约日历与维护公告。"""
    hid = _resolve_host_id(None, host_name) if host_name else None
    now = time.time()
    items = list_active_reservations(
        host_id=hid,
        since_ts=now - 3600,
        until_ts=now + days_ahead * 86400,
        include_finished=False,
        current_uid=user["id"],
    )
    anns, maint_hosts = get_active_announcements(now)
    return {
        "reservations": items,
        "active_announcements": anns,
        "maintenance_host_ids": sorted(maint_hosts),
    }


@router.get("/recommend")
def agent_recommend(
    count: int = Query(1, ge=1, le=16),
    min_vram_gb: float = Query(0.0, ge=0.0, le=200.0),
    model: Optional[str] = Query(None),
    duration_hours: float = Query(4.0, gt=0.1, le=336.0),
    host_name: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    recs, anns, maint_hosts = _build_recommendations(
        user,
        count=count,
        min_vram_gb=min_vram_gb,
        model=model,
        duration_hours=duration_hours,
        host_name=host_name,
    )
    return {
        "query": {
            "count": count,
            "min_vram_gb": min_vram_gb,
            "model": model,
            "duration_hours": duration_hours,
            "host_name": host_name,
        },
        "recommendations": recs,
        "active_announcements": anns,
        "maintenance_host_ids": sorted(maint_hosts),
        "mandatory_next_steps": [
            "选定卡号后，运行任务前【必须】先调用 POST /api/agent/reservations 贴上任务用途与预计耗时标签，拿到 reservation_id 再启动。",
        ],
    }


@router.post("/reservations")
def agent_reserve(body: AgentReserveBody, request: Request, user: dict = Depends(get_current_user)):
    hid = _resolve_host_id(body.host_id, body.host_name)
    res = create_reservation_core(
        ReservationCreate(
            host_id=hid,
            gpu_indices=body.gpu_indices,
            title=body.title,
            start_ts=body.start_ts,
            duration_hours=body.duration_hours,
            tmux_session=body.tmux_session,
            note=body.note,
            source="agent",
            agent_name=body.agent_name,
            force=body.force,
        ),
        user,
        client_ip(request),
    )
    anns, maint_hosts = get_active_announcements()
    res["active_announcements"] = anns
    res["maintenance_host_ids"] = sorted(maint_hosts)
    res["mandatory_next_steps"] = [
        f"请携带 reservation_id={res['id']} 调用 tmux/launch 启动任务（或在 SSH 启动时严格使用 CUDA_VISIBLE_DEVICES={','.join(str(i) for i in res['gpu_indices'])}）。",
        f"任务结束、中止或报错退出后，【必须】立刻调用 POST /api/agent/reservations/{res['id']}/release 释放本条预约。",
    ]
    return res


@router.post("/reservations/{rid}/heartbeat")
def agent_heartbeat(rid: int, body: HeartbeatBody, request: Request, user: dict = Depends(get_current_user)):
    conn = get_conn()
    row = conn.execute("SELECT * FROM gpu_reservations WHERE id = ?", (rid,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="预约不存在")
    if row["user_id"] != user["id"] and not user["is_admin"]:
        raise HTTPException(status_code=403, detail="只能续期自己的预约")
    now = time.time()
    new_end = max(row["end_ts"], now) + body.extend_hours * 3600.0
    with db() as wconn:
        wconn.execute(
            "UPDATE gpu_reservations SET end_ts = ?, status = 'active', updated_at = ? WHERE id = ?",
            (new_end, now, rid),
        )
    log_audit("reservation_heartbeat", user, row["host_id"], {"id": rid, "extend_hours": body.extend_hours}, client_ip(request))
    anns, maint_hosts = get_active_announcements()
    return {
        "ok": True,
        "id": rid,
        "end_ts": new_end,
        "active_announcements": anns,
        "maintenance_host_ids": sorted(maint_hosts),
    }


@router.post("/reservations/{rid}/release")
def agent_release(rid: int, request: Request, user: dict = Depends(get_current_user)):
    conn = get_conn()
    row = conn.execute("SELECT * FROM gpu_reservations WHERE id = ?", (rid,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="预约不存在")
    if row["user_id"] != user["id"] and not user["is_admin"]:
        raise HTTPException(status_code=403, detail="只能释放自己的预约")
    now = time.time()
    with db() as wconn:
        wconn.execute(
            "UPDATE gpu_reservations SET status = 'completed', end_ts = MIN(end_ts, ?), updated_at = ? WHERE id = ?",
            (now, now, rid),
        )
    log_audit("reservation_released", user, row["host_id"], {"id": rid, "source": "agent"}, client_ip(request))
    anns, maint_hosts = get_active_announcements()
    return {
        "ok": True,
        "id": rid,
        "message": "已释放日历预约标签，感谢遵守实验室用卡规范！",
        "active_announcements": anns,
        "maintenance_host_ids": sorted(maint_hosts),
    }


@router.get("/my-jobs")
def agent_my_jobs(user: dict = Depends(get_current_user)):
    brief = agent_brief(user)
    return {
        "user": user["username"],
        "my_jobs": brief["my_jobs"],
        "my_reservations": brief["my_reservations"],
        "active_announcements": brief["active_announcements"],
    }


@router.get("/logs/tail")
async def agent_tail_log(
    path: str = Query(..., min_length=1),
    lines: int = Query(100, ge=1, le=500),
    host_id: Optional[int] = Query(None),
    host_name: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """供 Agent 只读拉取用户家目录内训练日志的最后 N 行。"""
    hid = _resolve_host_id(host_id, host_name)
    conn, host, cred = await open_user_session(hid, user)
    try:
        sftp = await conn.start_sftp_client()
        home = await sftp.realpath(".")
        rel = path.strip()
        rel = rel[2:] if rel.startswith("~/") else rel.lstrip("/")
        cand = posixpath.normpath(posixpath.join(home, rel))
        if not (cand == home or cand.startswith(home.rstrip("/") + "/")):
            raise HTTPException(status_code=403, detail="只能读取自己家目录内的日志")
        try:
            real = await sftp.realpath(cand)
        except Exception as exc:                              # noqa: BLE001
            raise HTTPException(status_code=404, detail=f"日志文件不存在：{path}") from exc
        if not (real == home or real.startswith(home.rstrip("/") + "/")):
            raise HTTPException(status_code=403, detail="符号链接越界")
        cmd = f"tail -n {int(lines)} -- {shlex.quote(real)}"
        res = await asyncio.wait_for(conn.run(cmd, check=False), timeout=15)
        return {
            "host_id": hid,
            "host_name": host["name"],
            "path": path,
            "lines": lines,
            "content": res.stdout or "",
            "stderr": (res.stderr or "").strip(),
        }
    finally:
        conn.close()


@router.post("/tmux/launch")
async def agent_tmux_launch(
    body: AgentTmuxLaunchBody,
    request: Request,
    user: dict = Depends(get_current_user),
):
    """Agent 标准化启动训练任务：强校验必须先持有该主机的有效日历预约 ID。"""
    hid = _resolve_host_id(body.host_id, body.host_name)
    conn_db = get_conn()
    rrow = conn_db.execute("SELECT * FROM gpu_reservations WHERE id = ?", (body.reservation_id,)).fetchone()
    if rrow is None:
        raise HTTPException(status_code=400, detail="预约 ID 不存在：请先调用 POST /api/agent/reservations 完成预约后再启动任务")
    if rrow["user_id"] != user["id"] and not user["is_admin"]:
        raise HTTPException(status_code=403, detail="不能使用他人的预约 ID 启动任务")
    if rrow["host_id"] != hid:
        raise HTTPException(status_code=400, detail="预约 ID 对应的主机与目标启动主机不一致")
    if rrow["status"] != "active" or rrow["end_ts"] < time.time():
        raise HTTPException(status_code=400, detail="该预约已结束或已取消，请重新预约后再启动")

    anns_now, maint_hosts_now = get_active_announcements()
    if hid in maint_hosts_now:
        raise HTTPException(
            status_code=409,
            detail="目标节点当前正处于课题组维护窗口，禁止自动启动任务！请先向用户转述公告并改选其他空闲节点。",
        )

    gpu_indices = json.loads(rrow["gpu_indices"])
    cuda_env = ",".join(str(i) for i in gpu_indices)

    ssh_conn, host, cred = await open_user_session(hid, user)
    try:
        parts = []
        if body.cwd:
            parts.append(f"cd {shlex.quote(body.cwd)}")
        parts.append(f"export CUDA_VISIBLE_DEVICES={shlex.quote(cuda_env)}")
        parts.append(f"export GPUDECK_RESERVATION_ID={int(body.reservation_id)}")
        if body.auto_release_hint:
            wrapped = (
                f"( {body.command} ); _ec=$?; "
                f"echo ''; echo '[GPU Deck] 任务已结束 (exit='$_ec')，请 Agent 或用户及时释放预约 #{int(body.reservation_id)}！'"
            )
            parts.append(wrapped)
        else:
            parts.append(body.command)
        inner = " && ".join(parts)
        tmux_cmd = (
            f"tmux has-session -t {shlex.quote(body.session_name)} 2>/dev/null "
            f"&& echo '__EXISTS__' || "
            f"tmux new-session -d -s {shlex.quote(body.session_name)} "
            f"bash -lc {shlex.quote(inner)}"
        )
        res = await asyncio.wait_for(ssh_conn.run(tmux_cmd, check=False), timeout=15)
        if "__EXISTS__" in (res.stdout or ""):
            raise HTTPException(status_code=409, detail=f"tmux 会话 {body.session_name} 已存在，请换个名称")
        if res.exit_status != 0:
            raise HTTPException(status_code=400, detail=f"启动 tmux 失败：{(res.stderr or res.stdout or '').strip()}")
    finally:
        ssh_conn.close()

    with db() as wconn:
        wconn.execute(
            "UPDATE gpu_reservations SET tmux_session = ?, updated_at = ? WHERE id = ?",
            (body.session_name, time.time(), body.reservation_id),
        )
    log_audit(
        "agent_tmux_launch",
        user,
        hid,
        {"reservation_id": body.reservation_id, "session": body.session_name, "gpus": gpu_indices},
        client_ip(request),
    )
    return {
        "ok": True,
        "host_id": hid,
        "host_name": host["name"],
        "session_name": body.session_name,
        "cuda_visible_devices": cuda_env,
        "reservation_id": body.reservation_id,
        "active_announcements": anns_now,
        "mandatory_next_steps": [
            f"任务运行期间可通过 tmux-status / log-tail 观察训练状态；如超预期请先 heartbeat 续期预约 #{body.reservation_id}。",
            f"任务一旦结束、中止或报错退出，【必须】立刻调用 release 释放预约 #{body.reservation_id}！",
        ],
    }


@router.get("/tmux/status")
async def agent_tmux_status(
    host_id: Optional[int] = Query(None),
    host_name: Optional[str] = Query(None),
    session_name: Optional[str] = Query(None),
    lines: int = Query(40, ge=5, le=200),
    user: dict = Depends(get_current_user),
):
    """查询指定节点的 tmux 会话列表，并可选截取某个会话最近输出，便于判断实验是否已结束并触发释放。"""
    hid = _resolve_host_id(host_id, host_name)
    ssh_conn, host, _ = await open_user_session(hid, user)
    try:
        ls_res = await asyncio.wait_for(
            ssh_conn.run("tmux list-sessions -F '#{session_name}\t#{session_windows}\t#{session_attached}' 2>/dev/null || true", check=False),
            timeout=10,
        )
        sessions = []
        for ln in (ls_res.stdout or "").splitlines():
            parts = ln.split("\t")
            if parts and parts[0]:
                sessions.append({
                    "name": parts[0],
                    "windows": int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1,
                    "attached": len(parts) > 2 and parts[2] != "0",
                })
        capture = None
        exists = None
        if session_name:
            exists = any(s["name"] == session_name for s in sessions)
            if exists:
                cap = await asyncio.wait_for(
                    ssh_conn.run(
                        f"tmux capture-pane -pt {shlex.quote(session_name)} -S -{int(lines)} 2>/dev/null || true",
                        check=False,
                    ),
                    timeout=10,
                )
                capture = cap.stdout or ""
        return {
            "host_id": hid,
            "host_name": host["name"],
            "sessions": sessions,
            "session_name": session_name,
            "session_exists": exists,
            "capture": capture,
            "hint": "若对应实验的 tmux 会话已退出（session_exists=false），请立即调用 release 释放日历预约！" if exists is False else None,
        }
    finally:
        ssh_conn.close()
