"""显卡使用日历：
1. 未来/当前软预约日历（全员与 Agent 可读写，防撞卡）
2. 过去历史使用日历 & 周/月算力统计大屏（仅管理员可见）
"""

from __future__ import annotations

import datetime
import json
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..collector import get_host
from ..config import settings
from ..db import db, get_conn
from ..deps import client_ip, get_current_user, log_audit, require_admin
from .announcements import get_active_announcements

router = APIRouter(prefix="/api/calendar", tags=["calendar"])


class ReservationCreate(BaseModel):
    host_id: int
    gpu_indices: list[int] = Field(min_length=1)
    title: str = Field(min_length=1, max_length=160)
    start_ts: Optional[float] = None
    end_ts: Optional[float] = None
    duration_hours: Optional[float] = Field(default=None, gt=0.1, le=336)
    tmux_session: Optional[str] = Field(default=None, max_length=80)
    note: Optional[str] = Field(default=None, max_length=500)
    source: str = Field(default="web", pattern="^(web|agent)$")
    agent_name: Optional[str] = Field(default=None, max_length=64)
    force: bool = False


class ReservationUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=160)
    start_ts: Optional[float] = None
    end_ts: Optional[float] = None
    extend_hours: Optional[float] = Field(default=None, gt=0.1, le=168)
    tmux_session: Optional[str] = Field(default=None, max_length=80)
    note: Optional[str] = Field(default=None, max_length=500)


def _parse_indices(raw: str) -> list[int]:
    try:
        arr = json.loads(raw)
        return sorted({int(x) for x in arr if int(x) >= 0})
    except (ValueError, TypeError):
        return []


def _format_reservation(row, host_map: dict[int, str], now: float, current_uid: Optional[int] = None) -> dict[str, Any]:
    status = row["status"]
    effective = status
    if status == "active":
        if now < row["start_ts"]:
            effective = "upcoming"
        elif now > row["end_ts"]:
            effective = "expired"
    return {
        "id": row["id"],
        "host_id": row["host_id"],
        "host_name": host_map.get(row["host_id"], f"#{row['host_id']}"),
        "gpu_indices": _parse_indices(row["gpu_indices"]),
        "user_id": row["user_id"],
        "username": row["username"],
        "is_mine": current_uid is not None and row["user_id"] == current_uid,
        "title": row["title"],
        "start_ts": row["start_ts"],
        "end_ts": row["end_ts"],
        "status": effective,
        "raw_status": status,
        "source": row["source"],
        "agent_name": row["agent_name"],
        "tmux_session": row["tmux_session"],
        "note": row["note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_active_reservations(
    host_id: Optional[int] = None,
    since_ts: Optional[float] = None,
    until_ts: Optional[float] = None,
    include_finished: bool = False,
    current_uid: Optional[int] = None,
) -> list[dict[str, Any]]:
    now = time.time()
    conn = get_conn()
    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}
    sql = "SELECT * FROM gpu_reservations WHERE 1=1"
    params: list[Any] = []
    if host_id is not None:
        sql += " AND host_id = ?"
        params.append(host_id)
    if not include_finished:
        sql += " AND status = 'active' AND end_ts >= ?"
        params.append(since_ts if since_ts is not None else now - 300)
    elif since_ts is not None:
        sql += " AND end_ts >= ?"
        params.append(since_ts)
    if until_ts is not None:
        sql += " AND start_ts <= ?"
        params.append(until_ts)
    sql += " ORDER BY start_ts ASC"
    rows = conn.execute(sql, params).fetchall()
    return [_format_reservation(r, host_map, now, current_uid) for r in rows]


def find_conflicts(
    host_id: int,
    gpu_indices: list[int],
    start_ts: float,
    end_ts: float,
    exclude_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    want = set(gpu_indices)
    conn = get_conn()
    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}
    rows = conn.execute(
        "SELECT * FROM gpu_reservations "
        "WHERE host_id = ? AND status = 'active' AND start_ts < ? AND end_ts > ?",
        (host_id, end_ts, start_ts),
    ).fetchall()
    now = time.time()
    conflicts = []
    for r in rows:
        if exclude_id is not None and r["id"] == exclude_id:
            continue
        overlap = sorted(want & set(_parse_indices(r["gpu_indices"])))
        if overlap:
            item = _format_reservation(r, host_map, now)
            item["overlap_gpus"] = overlap
            conflicts.append(item)
    return conflicts


def create_reservation_core(
    body: ReservationCreate,
    user: dict[str, Any],
    ip: Optional[str],
) -> dict[str, Any]:
    host = get_host(body.host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="主机不存在")
    gpus = sorted({int(x) for x in body.gpu_indices if int(x) >= 0})
    if not gpus:
        raise HTTPException(status_code=400, detail="请至少选择一张 GPU")

    now = time.time()
    start_ts = float(body.start_ts) if body.start_ts is not None else now
    if body.end_ts is not None:
        end_ts = float(body.end_ts)
    elif body.duration_hours is not None:
        end_ts = start_ts + float(body.duration_hours) * 3600.0
    else:
        end_ts = start_ts + 4 * 3600.0

    if end_ts <= start_ts:
        raise HTTPException(status_code=400, detail="结束时间必须晚于开始时间")
    if (end_ts - start_ts) > 14 * 86400:
        raise HTTPException(status_code=400, detail="单次预约时长不能超过 14 天")

    conflicts = find_conflicts(body.host_id, gpus, start_ts, end_ts)
    if conflicts and not body.force:
        who = ", ".join(f"{c['username']}({c['title']}, GPU {c['overlap_gpus']})" for c in conflicts[:3])
        raise HTTPException(
            status_code=409,
            detail=f"所选时段与已有预约冲突：{who}；如需合用/拼卡请勾选强制标记（force=true）",
        )

    active_anns, maint_hosts = get_active_announcements(now)
    warnings: list[str] = []
    if body.host_id in maint_hosts:
        warnings.append(f"节点 {host['name']} 当前处于维护窗口，请注意公告说明")
    for ann in active_anns:
        if ann["level"] == "maintenance" and (
            not ann["target_host_ids"] or body.host_id in ann["target_host_ids"]
        ):
            if ann["start_ts"] and ann["end_ts"] and ann["start_ts"] < end_ts and ann["end_ts"] > start_ts:
                warnings.append(f"预约时段与维护窗口「{ann['title']}」重叠")

    with db() as conn:
        cur = conn.execute(
            "INSERT INTO gpu_reservations"
            "(host_id, gpu_indices, user_id, username, title, start_ts, end_ts, status, "
            " source, agent_name, tmux_session, note, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,'active',?,?,?,?,?,?)",
            (
                body.host_id,
                json.dumps(gpus),
                user["id"],
                user["username"],
                body.title.strip(),
                start_ts,
                end_ts,
                body.source,
                body.agent_name,
                body.tmux_session,
                body.note,
                now,
                now,
            ),
        )
        rid = cur.lastrowid

    log_audit(
        "reservation_created",
        user,
        body.host_id,
        {"id": rid, "gpus": gpus, "title": body.title, "source": body.source, "agent": body.agent_name},
        ip,
    )
    conn = get_conn()
    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}
    row = conn.execute("SELECT * FROM gpu_reservations WHERE id = ?", (rid,)).fetchone()
    res = _format_reservation(row, host_map, now, user["id"])
    res["warnings"] = warnings
    res["conflicts"] = conflicts
    return res


@router.get("/reservations")
def get_reservations(
    host_id: Optional[int] = Query(None),
    days_ahead: int = Query(14, ge=1, le=90),
    since_ts: Optional[float] = Query(None),
    until_ts: Optional[float] = Query(None),
    include_finished: bool = Query(False),
    user: dict = Depends(get_current_user),
):
    now = time.time()
    since = since_ts if since_ts is not None else (now - (3 * 86400 if include_finished else 3600))
    until = until_ts if until_ts is not None else (now + days_ahead * 86400)
    items = list_active_reservations(
        host_id=host_id,
        since_ts=since,
        until_ts=until,
        include_finished=include_finished,
        current_uid=user["id"],
    )
    anns, maint_hosts = get_active_announcements(now)
    return {
        "reservations": items,
        "maintenance_host_ids": sorted(maint_hosts),
        "announcements": anns,
    }


@router.post("/reservations")
def create_reservation(
    body: ReservationCreate,
    request: Request,
    user: dict = Depends(get_current_user),
):
    return create_reservation_core(body, user, client_ip(request))


@router.patch("/reservations/{rid}")
def update_reservation(
    rid: int,
    body: ReservationUpdate,
    request: Request,
    user: dict = Depends(get_current_user),
):
    conn = get_conn()
    row = conn.execute("SELECT * FROM gpu_reservations WHERE id = ?", (rid,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="预约不存在")
    if row["user_id"] != user["id"] and not user["is_admin"]:
        raise HTTPException(status_code=403, detail="只能修改自己的预约")

    fields: dict[str, Any] = {}
    if body.title is not None:
        fields["title"] = body.title.strip()
    if body.start_ts is not None:
        fields["start_ts"] = float(body.start_ts)
    if body.end_ts is not None:
        fields["end_ts"] = float(body.end_ts)
    if body.extend_hours is not None:
        base_end = max(row["end_ts"], time.time())
        fields["end_ts"] = base_end + float(body.extend_hours) * 3600.0
    if body.tmux_session is not None:
        fields["tmux_session"] = body.tmux_session
    if body.note is not None:
        fields["note"] = body.note

    new_start = fields.get("start_ts", row["start_ts"])
    new_end = fields.get("end_ts", row["end_ts"])
    if new_end <= new_start:
        raise HTTPException(status_code=400, detail="结束时间必须晚于开始时间")

    if fields:
        fields["updated_at"] = time.time()
        sets = ", ".join(f"{k} = ?" for k in fields)
        with db() as wconn:
            wconn.execute(f"UPDATE gpu_reservations SET {sets} WHERE id = ?", (*fields.values(), rid))
        log_audit("reservation_updated", user, row["host_id"], {"id": rid}, client_ip(request))

    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}
    updated = conn.execute("SELECT * FROM gpu_reservations WHERE id = ?", (rid,)).fetchone()
    return _format_reservation(updated, host_map, time.time(), user["id"])


@router.post("/reservations/{rid}/release")
def release_reservation(
    rid: int,
    request: Request,
    user: dict = Depends(get_current_user),
):
    conn = get_conn()
    row = conn.execute("SELECT * FROM gpu_reservations WHERE id = ?", (rid,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="预约不存在")
    if row["user_id"] != user["id"] and not user["is_admin"]:
        raise HTTPException(status_code=403, detail="只能释放自己的预约")
    now = time.time()
    with db() as wconn:
        wconn.execute(
            "UPDATE gpu_reservations SET status = 'completed', end_ts = MIN(end_ts, ?), updated_at = ? "
            "WHERE id = ?",
            (now, now, rid),
        )
    log_audit("reservation_released", user, row["host_id"], {"id": rid}, client_ip(request))
    return {"ok": True, "id": rid}


@router.delete("/reservations/{rid}")
def cancel_reservation(
    rid: int,
    request: Request,
    user: dict = Depends(get_current_user),
):
    conn = get_conn()
    row = conn.execute("SELECT * FROM gpu_reservations WHERE id = ?", (rid,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="预约不存在")
    if row["user_id"] != user["id"] and not user["is_admin"]:
        raise HTTPException(status_code=403, detail="只能取消自己的预约")
    with db() as wconn:
        wconn.execute(
            "UPDATE gpu_reservations SET status = 'cancelled', updated_at = ? WHERE id = ?",
            (time.time(), rid),
        )
    log_audit("reservation_cancelled", user, row["host_id"], {"id": rid}, client_ip(request))
    return {"ok": True, "id": rid}


# --------------------------------------------------------------------------- #
# 管理员专属：历史用卡日历 + 周/月算力统计大屏
# --------------------------------------------------------------------------- #
def _local_day_bounds(days: int) -> tuple[datetime.date, datetime.date, int]:
    """返回 (start_date, end_date, since_bucket_hour)，按本地自然日 00:00 对齐。"""
    today = datetime.date.today()
    start_date = today - datetime.timedelta(days=max(0, days - 1))
    start_dt = datetime.datetime.combine(start_date, datetime.time.min)
    return start_date, today, int(start_dt.timestamp() // 3600) * 3600


def _row_to_hourly_entry(r, host_map: dict[int, str], sample_hours: float) -> Optional[dict[str, Any]]:
    cnt = int(r["sample_count"] or 0)
    if cnt <= 0:
        return None
    gpu_h = min(1.0, cnt * sample_hours)
    avg_util = round(float(r["util_sum"] or 0.0) / cnt, 1)
    avg_vram = float(r["vram_sum"] or 0.0) / cnt
    hid = r["host_id"]
    dt = datetime.datetime.fromtimestamp(r["bucket_hour"])
    return {
        "bucket_hour": r["bucket_hour"],
        "date": dt.strftime("%Y-%m-%d"),
        "hour": dt.hour,
        "weekday": dt.weekday(),
        "host_id": hid,
        "host_name": host_map.get(hid, f"#{hid}"),
        "gpu_index": r["gpu_index"],
        "gpu_model": r["gpu_model"] or "GPU",
        "username": r["username"],
        "gpu_hours": round(gpu_h, 2),
        "raw_gpu_hours": gpu_h,
        "avg_util": avg_util,
        "avg_vram": round(avg_vram),
    }


@router.get("/history")
def admin_usage_history(
    days: int = Query(14, ge=1, le=90),
    host_id: Optional[int] = Query(None),
    admin: dict = Depends(require_admin),
):
    """管理员历史使用日历：GPU·小时排行、每日热力日历、时段分布、逐日明细。"""
    start_date, end_date, since = _local_day_bounds(days)
    conn = get_conn()
    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}
    sample_hours = float(settings.collect_interval) / 3600.0

    first_row = conn.execute("SELECT MIN(bucket_hour) AS mn FROM gpu_usage_hourly").fetchone()
    first_record_date = (
        datetime.datetime.fromtimestamp(first_row["mn"]).strftime("%Y-%m-%d")
        if first_row and first_row["mn"] is not None
        else None
    )

    sql = "SELECT * FROM gpu_usage_hourly WHERE bucket_hour >= ?"
    params: list[Any] = [since]
    if host_id is not None:
        sql += " AND host_id = ?"
        params.append(host_id)
    sql += " ORDER BY bucket_hour DESC, host_id ASC, gpu_index ASC"
    rows = conn.execute(sql, params).fetchall()

    by_user: dict[str, dict[str, Any]] = {}
    by_day: dict[str, dict[str, Any]] = {}
    by_host: dict[int, dict[str, Any]] = {}
    weekday_hour = [[0.0 for _ in range(24)] for _ in range(7)]  # [0=Mon..6=Sun][hour]
    hourly_entries: list[dict[str, Any]] = []

    for r in rows:
        item = _row_to_hourly_entry(r, host_map, sample_hours)
        if item is None:
            continue
        gpu_h = item["raw_gpu_hours"]
        avg_util = item["avg_util"]
        uname = item["username"]
        hid = item["host_id"]
        hname = item["host_name"]
        model = item["gpu_model"]
        day_str = item["date"]

        weekday_hour[item["weekday"]][item["hour"]] += gpu_h

        u = by_user.setdefault(uname, {
            "username": uname,
            "gpu_hours": 0.0,
            "util_weighted": 0.0,
            "by_model": {},
            "hosts": set(),
            "active_days": set(),
        })
        u["gpu_hours"] += gpu_h
        u["util_weighted"] += avg_util * gpu_h
        u["by_model"][model] = round(u["by_model"].get(model, 0.0) + gpu_h, 2)
        u["hosts"].add(hname)
        u["active_days"].add(day_str)

        d = by_day.setdefault(day_str, {
            "date": day_str,
            "gpu_hours": 0.0,
            "users": {},
            "hosts": {},
        })
        d["gpu_hours"] += gpu_h
        d["users"][uname] = round(d["users"].get(uname, 0.0) + gpu_h, 2)
        d["hosts"][hname] = round(d["hosts"].get(hname, 0.0) + gpu_h, 2)

        hstat = by_host.setdefault(hid, {"host_id": hid, "host_name": hname, "gpu_hours": 0.0, "users": set()})
        hstat["gpu_hours"] += gpu_h
        hstat["users"].add(uname)

        hourly_entries.append({
            "bucket_hour": item["bucket_hour"],
            "date": day_str,
            "hour": item["hour"],
            "host_id": hid,
            "host_name": hname,
            "gpu_index": item["gpu_index"],
            "gpu_model": model,
            "username": uname,
            "gpu_hours": item["gpu_hours"],
            "avg_util": avg_util,
            "avg_vram": item["avg_vram"],
        })

    users_rank = sorted(
        [
            {
                "username": u["username"],
                "gpu_hours": round(u["gpu_hours"], 2),
                "avg_util": round(u["util_weighted"] / u["gpu_hours"], 1) if u["gpu_hours"] > 0 else 0.0,
                "by_model": u["by_model"],
                "hosts": sorted(u["hosts"]),
                "active_days": len(u["active_days"]),
            }
            for u in by_user.values()
        ],
        key=lambda x: -x["gpu_hours"],
    )

    # 按完整自然日序列补齐每日数组，切换 1/3/7/14/30/90 天时趋势柱图横轴直观反映所选时间跨度
    daily: list[dict[str, Any]] = []
    cur_d = start_date
    while cur_d <= end_date:
        ds = cur_d.strftime("%Y-%m-%d")
        d = by_day.get(ds)
        daily.append({
            "date": ds,
            "gpu_hours": round(d["gpu_hours"], 2) if d else 0.0,
            "user_count": len(d["users"]) if d else 0,
            "users": d["users"] if d else {},
            "hosts": d["hosts"] if d else {},
        })
        cur_d += datetime.timedelta(days=1)

    hosts_summary = sorted(
        [
            {
                "host_id": h["host_id"],
                "host_name": h["host_name"],
                "gpu_hours": round(h["gpu_hours"], 2),
                "user_count": len(h["users"]),
            }
            for h in by_host.values()
        ],
        key=lambda x: x["host_name"],
    )

    heatmap = [
        [hr, wd, round(weekday_hour[wd][hr], 2)]
        for wd in range(7)
        for hr in range(24)
    ]

    detail_slice = hourly_entries[:500]
    return {
        "days": days,
        "range_start": start_date.strftime("%Y-%m-%d"),
        "range_end": end_date.strftime("%Y-%m-%d"),
        "first_record_date": first_record_date,
        "recorded_days": len(by_day),
        "total_gpu_hours": round(sum(u["gpu_hours"] for u in users_rank), 2),
        "total_records": len(hourly_entries),
        "users_rank": users_rank,
        "daily": daily,
        "hosts_summary": hosts_summary,
        "heatmap": heatmap,
        "hourly_detail": detail_slice,
        "recent_hours": detail_slice,
    }


@router.get("/history/detail")
def admin_usage_history_detail(
    date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    days: int = Query(30, ge=1, le=90),
    host_id: Optional[int] = Query(None),
    username: Optional[str] = Query(None),
    limit: int = Query(500, ge=1, le=2000),
    admin: dict = Depends(require_admin),
):
    """按日期 / 节点 / 成员查询管理员历史逐小时用卡明细（支持任意历史日期完整查询）。"""
    conn = get_conn()
    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}
    sample_hours = float(settings.collect_interval) / 3600.0

    sql = "SELECT * FROM gpu_usage_hourly WHERE 1=1"
    params: list[Any] = []
    if date:
        try:
            d_obj = datetime.date.fromisoformat(date)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="日期格式错误") from exc
        start_ts = int(datetime.datetime.combine(d_obj, datetime.time.min).timestamp())
        end_ts = start_ts + 86400
        sql += " AND bucket_hour >= ? AND bucket_hour < ?"
        params.extend([start_ts, end_ts])
    else:
        _, _, since = _local_day_bounds(days)
        sql += " AND bucket_hour >= ?"
        params.append(since)

    if host_id is not None:
        sql += " AND host_id = ?"
        params.append(host_id)
    if username:
        sql += " AND username = ?"
        params.append(username.strip())

    sql += " ORDER BY bucket_hour DESC, host_id ASC, gpu_index ASC LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()

    items: list[dict[str, Any]] = []
    by_user: dict[str, float] = {}
    for r in rows:
        item = _row_to_hourly_entry(r, host_map, sample_hours)
        if item is None:
            continue
        by_user[item["username"]] = round(by_user.get(item["username"], 0.0) + item["raw_gpu_hours"], 2)
        items.append({
            "bucket_hour": item["bucket_hour"],
            "date": item["date"],
            "hour": item["hour"],
            "host_id": item["host_id"],
            "host_name": item["host_name"],
            "gpu_index": item["gpu_index"],
            "gpu_model": item["gpu_model"],
            "username": item["username"],
            "gpu_hours": item["gpu_hours"],
            "avg_util": item["avg_util"],
            "avg_vram": item["avg_vram"],
        })

    user_summary = [
        {"username": k, "gpu_hours": v}
        for k, v in sorted(by_user.items(), key=lambda kv: -kv[1])
    ]
    return {
        "date": date,
        "count": len(items),
        "total_gpu_hours": round(sum(by_user.values()), 2),
        "user_summary": user_summary,
        "items": items,
    }
