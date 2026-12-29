"""tmux 深度工作台：会话列表、一键新建训练会话（可选绑定预约）、屏幕快照预览、发快捷指令、关闭会话。

所有命令均通过用户自己的 SSH 凭据执行，平台不持有 root 权限。
"""

from __future__ import annotations

import asyncio
import json
import shlex
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..deps import client_ip, get_current_user, log_audit
from ..session import open_user_session
from .calendar import ReservationCreate, create_reservation_core

router = APIRouter(prefix="/api/tmux", tags=["tmux"])


class TmuxNewBody(BaseModel):
    session_name: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    cwd: Optional[str] = Field(default=None, max_length=512)
    gpu_indices: list[int] = Field(default_factory=list)
    command: Optional[str] = Field(default=None, max_length=4000)
    # 可选顺手在日历贴上预约标签
    reserve: bool = False
    reserve_title: Optional[str] = Field(default=None, max_length=160)
    reserve_hours: float = Field(default=4.0, gt=0.1, le=336)


class TmuxKillBody(BaseModel):
    session_name: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")


class TmuxSendBody(BaseModel):
    session_name: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    command: str = Field(min_length=1, max_length=2000)
    enter: bool = True


@router.get("/{host_id}/sessions")
async def list_sessions(host_id: int, user: dict = Depends(get_current_user)):
    conn, host, cred = await open_user_session(host_id, user)
    try:
        fmt = "#{session_name}\t#{session_windows}\t#{session_created}\t#{session_attached}\t#{session_activity}"
        cmd = f"command -v tmux >/dev/null 2>&1 || {{ echo '__NO_TMUX__'; exit 0; }}; tmux list-sessions -F {shlex.quote(fmt)} 2>/dev/null || true"
        res = await asyncio.wait_for(conn.run(cmd, check=False), timeout=12)
        out = (res.stdout or "").strip()
        if "__NO_TMUX__" in out:
            return {"host_id": host_id, "tmux_available": False, "sessions": []}
        sessions = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            try:
                sessions.append({
                    "name": parts[0],
                    "windows": int(parts[1]),
                    "created_at": int(parts[2]),
                    "attached": int(parts[3]) > 0,
                    "activity_at": int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else None,
                })
            except ValueError:
                continue
        return {"host_id": host_id, "tmux_available": True, "sessions": sessions}
    finally:
        conn.close()


@router.post("/{host_id}/new")
async def new_session(
    host_id: int,
    body: TmuxNewBody,
    request: Request,
    user: dict = Depends(get_current_user),
):
    reservation = None
    if body.reserve and body.gpu_indices:
        reservation = create_reservation_core(
            ReservationCreate(
                host_id=host_id,
                gpu_indices=body.gpu_indices,
                title=(body.reserve_title or f"tmux:{body.session_name}").strip(),
                duration_hours=body.reserve_hours,
                tmux_session=body.session_name,
                source="web",
            ),
            user,
            client_ip(request),
        )

    conn, host, cred = await open_user_session(host_id, user)
    try:
        setup_parts = []
        if body.cwd:
            setup_parts.append(f"cd {shlex.quote(body.cwd)}")
        if body.gpu_indices:
            cuda = ",".join(str(int(i)) for i in sorted(set(body.gpu_indices)))
            setup_parts.append(f"export CUDA_VISIBLE_DEVICES={shlex.quote(cuda)}")
        if body.command and body.command.strip():
            setup_parts.append(body.command.strip())

        if setup_parts:
            inner = " && ".join(setup_parts) + "; exec bash"
            create_cmd = f"tmux new-session -d -s {shlex.quote(body.session_name)} bash -lc {shlex.quote(inner)}"
        else:
            create_cmd = f"tmux new-session -d -s {shlex.quote(body.session_name)}"

        full_cmd = (
            f"tmux has-session -t {shlex.quote(body.session_name)} 2>/dev/null "
            f"&& echo '__EXISTS__' || {create_cmd}"
        )
        res = await asyncio.wait_for(conn.run(full_cmd, check=False), timeout=15)
        if "__EXISTS__" in (res.stdout or ""):
            raise HTTPException(status_code=409, detail=f"tmux 会话 {body.session_name} 已存在")
        if res.exit_status != 0:
            raise HTTPException(status_code=400, detail=f"创建失败：{(res.stderr or res.stdout or '').strip()}")
    finally:
        conn.close()

    log_audit("tmux_created", user, host_id, {"session": body.session_name, "gpus": body.gpu_indices}, client_ip(request))
    return {"ok": True, "session_name": body.session_name, "reservation": reservation}


@router.get("/{host_id}/capture")
async def capture_pane(
    host_id: int,
    session: str = Query(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$"),
    lines: int = Query(120, ge=20, le=500),
    user: dict = Depends(get_current_user),
):
    conn, host, cred = await open_user_session(host_id, user)
    try:
        cmd = f"tmux capture-pane -p -t {shlex.quote(session)} -S -{int(lines)}"
        res = await asyncio.wait_for(conn.run(cmd, check=False), timeout=12)
        if res.exit_status != 0:
            raise HTTPException(status_code=400, detail=f"读取失败：{(res.stderr or '').strip()}")
        return {"host_id": host_id, "session": session, "content": res.stdout or "", "ts": time.time()}
    finally:
        conn.close()


@router.post("/{host_id}/send")
async def send_keys(
    host_id: int,
    body: TmuxSendBody,
    request: Request,
    user: dict = Depends(get_current_user),
):
    conn, host, cred = await open_user_session(host_id, user)
    try:
        tail = " C-m" if body.enter else ""
        cmd = f"tmux send-keys -t {shlex.quote(body.session_name)} {shlex.quote(body.command)}{tail}"
        res = await asyncio.wait_for(conn.run(cmd, check=False), timeout=12)
        if res.exit_status != 0:
            raise HTTPException(status_code=400, detail=f"发送失败：{(res.stderr or '').strip()}")
    finally:
        conn.close()
    log_audit("tmux_send", user, host_id, {"session": body.session_name}, client_ip(request))
    return {"ok": True}


@router.post("/{host_id}/kill")
async def kill_session(
    host_id: int,
    body: TmuxKillBody,
    request: Request,
    user: dict = Depends(get_current_user),
):
    conn, host, cred = await open_user_session(host_id, user)
    try:
        cmd = f"tmux kill-session -t {shlex.quote(body.session_name)}"
        res = await asyncio.wait_for(conn.run(cmd, check=False), timeout=12)
        if res.exit_status != 0:
            raise HTTPException(status_code=400, detail=f"关闭失败：{(res.stderr or '').strip()}")
    finally:
        conn.close()
    log_audit("tmux_killed", user, host_id, {"session": body.session_name}, client_ip(request))
    return {"ok": True}
