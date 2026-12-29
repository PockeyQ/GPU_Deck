"""历史曲线查询。

<=24h 直接读原始采样（60s 粒度），7d/30d 读 5 分钟降采样表。
"""

from __future__ import annotations

import time
from typing import Any, Optional

from .db import get_conn

RANGES = {"1h": 3600, "6h": 21600, "24h": 86400, "7d": 604800, "30d": 2592000}
ROLLUP_RANGES = {"7d", "30d"}

GPU_METRICS = {
    "gpu_util": ("util", "util_avg", "%"),
    "gpu_mem": ("mem_used", "mem_used_avg", "bytes"),
    "gpu_temp": ("temp", "temp_avg", "°C"),
    "gpu_power": ("power", "power_avg", "W"),
}
HOST_METRICS = {
    "cpu": ("cpu", "cpu_avg", "%"),
    "mem": ("mem_used", "mem_used_avg", "bytes"),
    "load1": ("load1", "load1_avg", ""),
    "disk_pct_max": ("disk_pct_max", "disk_pct_max", "%"),
}
DISK_METRICS = {
    "disk_used": ("used", "used_avg", "bytes"),
    "disk_pct": ("pct", "pct_avg", "%"),
}


def _round(v: Optional[float]) -> Optional[float]:
    if v is None:
        return None
    return round(float(v), 2)


def gpu_series(host_id: int, metric: str, rng: str) -> list[dict[str, Any]]:
    raw_col, roll_col, _ = GPU_METRICS[metric]
    since = time.time() - RANGES[rng]
    conn = get_conn()
    if rng in ROLLUP_RANGES:
        rows = conn.execute(
            f"SELECT bucket_ts AS ts, gpu_index, {roll_col} AS v FROM gpu_rollup "
            "WHERE host_id = ? AND bucket_ts >= ? ORDER BY bucket_ts",
            (host_id, since),
        ).fetchall()
    else:
        rows = conn.execute(
            f"SELECT ts, gpu_index, {raw_col} AS v FROM gpu_samples "
            "WHERE host_id = ? AND ts >= ? ORDER BY ts",
            (host_id, since),
        ).fetchall()

    series: dict[int, list[list[Any]]] = {}
    for row in rows:
        series.setdefault(row["gpu_index"], []).append([row["ts"], _round(row["v"])])
    return [
        {"name": "GPU %d" % idx, "key": idx, "points": pts}
        for idx, pts in sorted(series.items())
    ]


def host_series(host_id: int, metric: str, rng: str) -> list[dict[str, Any]]:
    raw_col, roll_col, _ = HOST_METRICS[metric]
    since = time.time() - RANGES[rng]
    conn = get_conn()
    if rng in ROLLUP_RANGES:
        rows = conn.execute(
            f"SELECT bucket_ts AS ts, {roll_col} AS v FROM host_rollup "
            "WHERE host_id = ? AND bucket_ts >= ? ORDER BY bucket_ts",
            (host_id, since),
        ).fetchall()
    else:
        rows = conn.execute(
            f"SELECT ts, {raw_col} AS v FROM host_samples "
            "WHERE host_id = ? AND ts >= ? ORDER BY ts",
            (host_id, since),
        ).fetchall()
    return [{"name": metric, "key": metric,
             "points": [[r["ts"], _round(r["v"])] for r in rows]}]


def disk_series(host_id: int, metric: str, rng: str) -> list[dict[str, Any]]:
    raw_col, roll_col, _ = DISK_METRICS[metric]
    since = time.time() - RANGES[rng]
    conn = get_conn()
    if rng in ROLLUP_RANGES:
        rows = conn.execute(
            f"SELECT bucket_ts AS ts, mount, {roll_col} AS v FROM disk_rollup "
            "WHERE host_id = ? AND bucket_ts >= ? ORDER BY bucket_ts",
            (host_id, since),
        ).fetchall()
    else:
        rows = conn.execute(
            f"SELECT ts, mount, {raw_col} AS v FROM disk_samples "
            "WHERE host_id = ? AND ts >= ? ORDER BY ts",
            (host_id, since),
        ).fetchall()
    series: dict[str, list[list[Any]]] = {}
    for row in rows:
        series.setdefault(row["mount"], []).append([row["ts"], _round(row["v"])])
    return [
        {"name": mount, "key": mount, "points": pts}
        for mount, pts in sorted(series.items())
    ]


def history(host_id: int, metric: str, rng: str) -> dict[str, Any]:
    if rng not in RANGES:
        raise ValueError("不支持的时间范围：%s" % rng)
    if metric in GPU_METRICS:
        unit = GPU_METRICS[metric][2]
        series = gpu_series(host_id, metric, rng)
    elif metric in HOST_METRICS:
        unit = HOST_METRICS[metric][2]
        series = host_series(host_id, metric, rng)
    elif metric in DISK_METRICS:
        unit = DISK_METRICS[metric][2]
        series = disk_series(host_id, metric, rng)
    else:
        raise ValueError("不支持的指标：%s" % metric)
    return {
        "metric": metric,
        "unit": unit,
        "range": rng,
        "resolution": "5m" if rng in ROLLUP_RANGES else "raw",
        "series": series,
    }


def available_metrics() -> dict[str, str]:
    out = {k: v[2] for k, v in GPU_METRICS.items()}
    out.update({k: v[2] for k, v in HOST_METRICS.items()})
    out.update({k: v[2] for k, v in DISK_METRICS.items()})
    return out


def cluster_trend(metric: str = "gpu_util", rng: str = "6h") -> dict[str, Any]:
    """按节点聚合全集群历史趋势，供总览页直接画多节点对比曲线。"""
    if rng not in RANGES:
        raise ValueError("不支持的时间范围：%s" % rng)
    if metric not in {"gpu_util", "gpu_mem_pct", "gpu_temp", "gpu_power", "cpu"}:
        raise ValueError("不支持的集群趋势指标：%s" % metric)

    since = time.time() - RANGES[rng]
    conn = get_conn()
    hosts = {
        r["id"]: r["name"]
        for r in conn.execute("SELECT id, name FROM hosts WHERE enabled = 1 ORDER BY name").fetchall()
    }
    use_rollup = rng in ROLLUP_RANGES

    if metric == "cpu":
        unit = "%"
        if use_rollup:
            rows = conn.execute(
                "SELECT host_id, bucket_ts AS ts, cpu_avg AS v FROM host_rollup "
                "WHERE bucket_ts >= ? ORDER BY bucket_ts",
                (since,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT host_id, ts, cpu AS v FROM host_samples "
                "WHERE ts >= ? ORDER BY ts",
                (since,),
            ).fetchall()
    else:
        if metric == "gpu_util":
            unit = "%"
            agg_raw = "AVG(util)"
            agg_roll = "AVG(util_avg)"
        elif metric == "gpu_mem_pct":
            unit = "%"
            agg_raw = "CASE WHEN SUM(mem_total) > 0 THEN 100.0 * SUM(mem_used) / SUM(mem_total) ELSE NULL END"
            agg_roll = "NULL"
        elif metric == "gpu_temp":
            unit = "°C"
            agg_raw = "MAX(temp)"
            agg_roll = "MAX(temp_max)"
        else:
            unit = "W"
            agg_raw = "SUM(power)"
            agg_roll = "SUM(power_avg)"

        if use_rollup and metric != "gpu_mem_pct":
            rows = conn.execute(
                f"SELECT host_id, bucket_ts AS ts, {agg_roll} AS v FROM gpu_rollup "
                "WHERE bucket_ts >= ? GROUP BY host_id, bucket_ts ORDER BY bucket_ts",
                (since,),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT host_id, ts, {agg_raw} AS v FROM gpu_samples "
                "WHERE ts >= ? GROUP BY host_id, ts ORDER BY ts",
                (since,),
            ).fetchall()

    by_host: dict[int, list[list[Any]]] = {}
    for r in rows:
        hid = r["host_id"]
        if hid not in hosts:
            continue
        by_host.setdefault(hid, []).append([r["ts"], _round(r["v"])])

    series = [
        {"name": hosts[hid], "key": hid, "points": by_host.get(hid, [])}
        for hid in sorted(hosts, key=lambda i: hosts[i])
        if by_host.get(hid)
    ]
    return {
        "metric": metric,
        "unit": unit,
        "range": rng,
        "resolution": "5m" if (use_rollup and metric != "gpu_mem_pct") else "raw",
        "series": series,
    }
