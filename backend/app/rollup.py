"""降采样 + 过期清理。

原始采样保留 7 天；5 分钟粒度的 rollup 保留 180 天（可配）。
每次只重算最近 26 小时，幂等（INSERT OR REPLACE），挂掉重跑不会出错。
"""

from __future__ import annotations

import time

from .config import settings
from .db import db


def run_rollup(now: float | None = None) -> dict[str, int]:
    now = now if now is not None else time.time()
    bucket = settings.rollup_bucket
    end = int(now // bucket) * bucket
    start = end - 26 * 3600
    raw_cutoff = now - settings.raw_retention_days * 86400
    rollup_cutoff = now - settings.rollup_retention_days * 86400

    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO gpu_rollup"
            "(host_id, bucket_ts, gpu_index, util_avg, util_max, mem_used_avg, "
            " temp_avg, temp_max, power_avg) "
            "SELECT host_id, CAST(ts / ? AS INTEGER) * ? AS b, gpu_index, "
            "       AVG(util), MAX(util), AVG(mem_used), AVG(temp), MAX(temp), AVG(power) "
            "FROM gpu_samples WHERE ts >= ? AND ts < ? "
            "GROUP BY host_id, b, gpu_index",
            (bucket, bucket, start, end),
        )
        conn.execute(
            "INSERT OR REPLACE INTO host_rollup"
            "(host_id, bucket_ts, cpu_avg, mem_used_avg, load1_avg, disk_pct_max) "
            "SELECT host_id, CAST(ts / ? AS INTEGER) * ? AS b, "
            "       AVG(cpu), AVG(mem_used), AVG(load1), AVG(disk_pct_max) "
            "FROM host_samples WHERE ts >= ? AND ts < ? "
            "GROUP BY host_id, b",
            (bucket, bucket, start, end),
        )
        conn.execute(
            "INSERT OR REPLACE INTO disk_rollup"
            "(host_id, bucket_ts, mount, used_avg, total, pct_avg) "
            "SELECT host_id, CAST(ts / ? AS INTEGER) * ? AS b, mount, "
            "       AVG(used), MAX(total), AVG(pct) "
            "FROM disk_samples WHERE ts >= ? AND ts < ? "
            "GROUP BY host_id, b, mount",
            (bucket, bucket, start, end),
        )

        deleted = {}
        for table in ("gpu_samples", "host_samples", "disk_samples"):
            cur = conn.execute(f"DELETE FROM {table} WHERE ts < ?", (raw_cutoff,))
            deleted[table] = cur.rowcount
        for table in ("gpu_rollup", "host_rollup", "disk_rollup"):
            cur = conn.execute(f"DELETE FROM {table} WHERE bucket_ts < ?", (rollup_cutoff,))
            deleted[table] = cur.rowcount
        conn.execute("DELETE FROM audit WHERE ts < ?", (rollup_cutoff,))

    return deleted


async def rollup_loop(stop) -> None:
    import asyncio

    while not stop.is_set():
        try:
            run_rollup()
        except Exception as exc:                              # noqa: BLE001
            print("[rollup] 异常：%r" % exc, flush=True)
        try:
            await asyncio.wait_for(stop.wait(), timeout=3600)
        except asyncio.TimeoutError:
            pass
