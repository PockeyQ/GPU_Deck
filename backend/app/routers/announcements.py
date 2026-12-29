"""课题组公告板与维护窗口管理（管理员维护；全员只读，并同步通知接入的 Agent）。"""

from __future__ import annotations

import json
import time
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..db import db, get_conn
from ..deps import client_ip, get_current_user, log_audit, require_admin

router = APIRouter(tags=["announcements"])

LevelType = Literal["info", "warning", "maintenance"]


class AnnouncementCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=4000)
    level: LevelType = "info"
    target_host_ids: list[int] = Field(default_factory=list)
    start_ts: Optional[float] = None
    end_ts: Optional[float] = None
    pinned: bool = True
    is_active: bool = True


class AnnouncementUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=160)
    content: Optional[str] = Field(default=None, max_length=4000)
    level: Optional[LevelType] = None
    target_host_ids: Optional[list[int]] = None
    start_ts: Optional[float] = None
    end_ts: Optional[float] = None
    pinned: Optional[bool] = None
    is_active: Optional[bool] = None


def _parse_host_ids(raw: str | None) -> list[int]:
    if not raw:
        return []
    try:
        arr = json.loads(raw)
        return [int(x) for x in arr] if isinstance(arr, list) else []
    except (ValueError, TypeError):
        return []


def _format_row(row, host_map: dict[int, str], now: float) -> dict[str, Any]:
    hids = _parse_host_ids(row["target_host_ids"])
    start_ts = row["start_ts"]
    end_ts = row["end_ts"]
    in_window = bool(row["is_active"])
    if in_window and start_ts and now < start_ts:
        in_window = False
    if in_window and end_ts and now > end_ts:
        in_window = False
    return {
        "id": row["id"],
        "title": row["title"],
        "content": row["content"],
        "level": row["level"],
        "target_host_ids": hids,
        "target_host_names": [host_map.get(i, f"#{i}") for i in hids],
        "start_ts": start_ts,
        "end_ts": end_ts,
        "pinned": bool(row["pinned"]),
        "is_active": bool(row["is_active"]),
        "in_window": in_window,
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def get_active_announcements(now: Optional[float] = None) -> tuple[list[dict[str, Any]], set[int]]:
    """返回 (当前生效公告/即将到来的维护公告, 当前处于维护窗口的主机 ID 集合)。"""
    now = now if now is not None else time.time()
    conn = get_conn()
    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}
    rows = conn.execute(
        "SELECT * FROM announcements WHERE is_active = 1 ORDER BY pinned DESC, created_at DESC"
    ).fetchall()

    active: list[dict[str, Any]] = []
    maint_hosts: set[int] = set()
    all_host_ids = set(host_map.keys())

    for r in rows:
        item = _format_row(r, host_map, now)
        # 已结束的自动隐藏
        if item["end_ts"] and now > item["end_ts"]:
            continue
        # 未来 48 小时内的维护预告也提前展示给用户和 Agent
        if item["start_ts"] and now < item["start_ts"]:
            if item["level"] != "maintenance" or (item["start_ts"] - now) > 48 * 3600:
                continue
        active.append(item)
        if item["level"] == "maintenance" and item["in_window"]:
            targets = set(item["target_host_ids"]) if item["target_host_ids"] else all_host_ids
            maint_hosts.update(targets)

    return active, maint_hosts


@router.get("/api/announcements")
def list_active(user: dict = Depends(get_current_user)):
    items, maint_hosts = get_active_announcements()
    return {"items": items, "maintenance_host_ids": sorted(maint_hosts)}


@router.get("/api/admin/announcements")
def admin_list_all(admin: dict = Depends(require_admin)):
    conn = get_conn()
    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}
    rows = conn.execute(
        "SELECT * FROM announcements ORDER BY is_active DESC, pinned DESC, created_at DESC"
    ).fetchall()
    now = time.time()
    return [_format_row(r, host_map, now) for r in rows]


@router.post("/api/admin/announcements")
def admin_create(body: AnnouncementCreate, request: Request, admin: dict = Depends(require_admin)):
    if body.start_ts and body.end_ts and body.end_ts <= body.start_ts:
        raise HTTPException(status_code=400, detail="结束时间必须晚于开始时间")
    now = time.time()
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO announcements"
            "(title, content, level, target_host_ids, start_ts, end_ts, pinned, is_active, "
            " created_by, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                body.title.strip(),
                body.content.strip(),
                body.level,
                json.dumps(sorted(set(body.target_host_ids))),
                body.start_ts,
                body.end_ts,
                int(body.pinned),
                int(body.is_active),
                admin["username"],
                now,
                now,
            ),
        )
        aid = cur.lastrowid
    log_audit("announcement_created", admin, None, {"id": aid, "title": body.title, "level": body.level}, client_ip(request))
    conn = get_conn()
    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}
    row = conn.execute("SELECT * FROM announcements WHERE id = ?", (aid,)).fetchone()
    return _format_row(row, host_map, now)


@router.patch("/api/admin/announcements/{aid}")
def admin_update(aid: int, body: AnnouncementUpdate, request: Request, admin: dict = Depends(require_admin)):
    conn = get_conn()
    row = conn.execute("SELECT * FROM announcements WHERE id = ?", (aid,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="公告不存在")

    fields = body.model_dump(exclude_unset=True)
    if "target_host_ids" in fields and fields["target_host_ids"] is not None:
        fields["target_host_ids"] = json.dumps(sorted(set(fields["target_host_ids"])))
    if "pinned" in fields and fields["pinned"] is not None:
        fields["pinned"] = int(fields["pinned"])
    if "is_active" in fields and fields["is_active"] is not None:
        fields["is_active"] = int(fields["is_active"])
    if fields:
        fields["updated_at"] = time.time()
        sets = ", ".join(f"{k} = ?" for k in fields)
        with db() as wconn:
            wconn.execute(f"UPDATE announcements SET {sets} WHERE id = ?", (*fields.values(), aid))
        log_audit("announcement_updated", admin, None, {"id": aid}, client_ip(request))

    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}
    updated = conn.execute("SELECT * FROM announcements WHERE id = ?", (aid,)).fetchone()
    return _format_row(updated, host_map, time.time())


@router.delete("/api/admin/announcements/{aid}")
def admin_delete(aid: int, request: Request, admin: dict = Depends(require_admin)):
    with db() as conn:
        cur = conn.execute("DELETE FROM announcements WHERE id = ?", (aid,))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="公告不存在")
    log_audit("announcement_deleted", admin, None, {"id": aid}, client_ip(request))
    return {"ok": True}
