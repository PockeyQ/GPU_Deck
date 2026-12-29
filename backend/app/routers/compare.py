"""自定义跨节点 GPU 监控对比视图（保存个人实验关注卡组，同屏拉取多机多卡曲线）。"""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import metrics
from ..db import db, get_conn
from ..deps import get_current_user

router = APIRouter(prefix="/api/compare", tags=["compare"])


class CompareItem(BaseModel):
    host_id: int
    gpu_index: int = Field(ge=0, le=64)


class CompareViewCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    items: list[CompareItem] = Field(min_length=1, max_length=16)
    metric: str = Field(default="gpu_util")
    range: str = Field(default="6h")


class CompareSeriesBody(BaseModel):
    items: list[CompareItem] = Field(min_length=1, max_length=16)
    metric: str = Field(default="gpu_util")
    range: str = Field(default="6h")


@router.get("/views")
def list_views(user: dict = Depends(get_current_user)):
    rows = get_conn().execute(
        "SELECT * FROM compare_views WHERE user_id = ? ORDER BY updated_at DESC",
        (user["id"],),
    ).fetchall()
    out = []
    for r in rows:
        try:
            items = json.loads(r["items"])
        except ValueError:
            items = []
        out.append({
            "id": r["id"],
            "name": r["name"],
            "items": items,
            "metric": r["metric"],
            "range": r["range"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        })
    return out


@router.post("/views")
def save_view(body: CompareViewCreate, user: dict = Depends(get_current_user)):
    if body.metric not in metrics.GPU_METRICS:
        raise HTTPException(status_code=400, detail="不支持的对比指标")
    if body.range not in metrics.RANGES:
        raise HTTPException(status_code=400, detail="不支持的时间范围")
    now = time.time()
    raw_items = json.dumps([i.model_dump() for i in body.items])
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO compare_views(user_id, name, items, metric, range, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (user["id"], body.name.strip(), raw_items, body.metric, body.range, now, now),
        )
        vid = cur.lastrowid
    return {"id": vid, "name": body.name.strip(), "items": [i.model_dump() for i in body.items], "metric": body.metric, "range": body.range}


@router.delete("/views/{vid}")
def delete_view(vid: int, user: dict = Depends(get_current_user)):
    with db() as conn:
        cur = conn.execute("DELETE FROM compare_views WHERE id = ? AND user_id = ?", (vid, user["id"]))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="对比方案不存在")
    return {"ok": True}


@router.post("/series")
def compare_series(body: CompareSeriesBody, user: dict = Depends(get_current_user)):
    if body.metric not in metrics.GPU_METRICS:
        raise HTTPException(status_code=400, detail="不支持的指标")
    if body.range not in metrics.RANGES:
        raise HTTPException(status_code=400, detail="不支持的时间范围")

    raw_col, roll_col, unit = metrics.GPU_METRICS[body.metric]
    since = time.time() - metrics.RANGES[body.range]
    use_rollup = body.range in metrics.ROLLUP_RANGES
    conn = get_conn()
    host_map = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM hosts").fetchall()}

    series: list[dict[str, Any]] = []
    seen = set()
    for it in body.items:
        key = (it.host_id, it.gpu_index)
        if key in seen:
            continue
        seen.add(key)
        if use_rollup:
            rows = conn.execute(
                f"SELECT bucket_ts AS ts, {roll_col} AS v FROM gpu_rollup "
                "WHERE host_id = ? AND gpu_index = ? AND bucket_ts >= ? ORDER BY bucket_ts",
                (it.host_id, it.gpu_index, since),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT ts, {raw_col} AS v FROM gpu_samples "
                "WHERE host_id = ? AND gpu_index = ? AND ts >= ? ORDER BY ts",
                (it.host_id, it.gpu_index, since),
            ).fetchall()
        hname = host_map.get(it.host_id, f"#{it.host_id}")
        series.append({
            "name": f"{hname} · GPU {it.gpu_index}",
            "key": f"{it.host_id}:{it.gpu_index}",
            "points": [[r["ts"], round(float(r["v"]), 2) if r["v"] is not None else None] for r in rows],
        })

    return {
        "metric": body.metric,
        "unit": unit,
        "range": body.range,
        "resolution": "5m" if use_rollup else "raw",
        "series": series,
    }
