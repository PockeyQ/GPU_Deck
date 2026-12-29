"""采集：平台通过 observer 只读账号在每台机器上执行一次采集脚本，解析 JSON 入库。

* ssh 模式：通过 SSH + 平台只读私钥执行固定命令 `sudo -n /usr/local/bin/observer-collect`
* local 模式：平台与被采集节点同机部署时，直接本地执行
"""

from __future__ import annotations

import asyncio
import json
import shlex
import time
from typing import Any, Optional

from .config import settings
from .db import db, get_conn
from .ssh import HostKeyMismatch, SSHError, open_connection


class CollectError(Exception):
    """采集失败（连接、命令、解析）。"""


# 锁按 (host_id, mode) 分：storage 扫描是 du，慢几分钟，绝不能挡住 60s 一次的 fast 采集
_host_locks: dict[tuple[int, str], asyncio.Lock] = {}


def _host_lock(host_id: int, mode: str) -> asyncio.Lock:
    key = (host_id, mode)
    lock = _host_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _host_locks[key] = lock
    return lock


def _collector_key_text() -> str:
    path = settings.collector_key_path
    if not path.exists():
        raise CollectError(
            "采集私钥不存在：%s（把 collector_ed25519 放到该路径，或设置 GPUPANEL_COLLECTOR_KEY）"
            % path
        )
    return path.read_text(encoding="utf-8")


def _mark_failed(host_id: int, error: str, status: str = "offline") -> None:
    with db() as conn:
        conn.execute(
            "UPDATE hosts SET status = ?, last_error = ? WHERE id = ?",
            (status, error[:1000], host_id),
        )


def _record_fingerprint(conn, host_id: int, fp: Optional[str]) -> None:
    if not fp or fp == "unknown":
        return
    row = conn.execute("SELECT host_key_fp FROM hosts WHERE id = ?", (host_id,)).fetchone()
    if row and not row["host_key_fp"]:
        conn.execute("UPDATE hosts SET host_key_fp = ? WHERE id = ?", (fp, host_id))
        conn.execute(
            "INSERT INTO host_key_history(host_id, ts, fingerprint, changed_by) VALUES(?,?,?,?)",
            (host_id, time.time(), fp, "tofu"),
        )


# --------------------------------------------------------------------------- #
# 执行采集命令
# --------------------------------------------------------------------------- #
async def _run_over_ssh(
    host: dict[str, Any], cmd: str, timeout: int, conn_box: dict[str, Any]
) -> tuple[str, Optional[str]]:
    secret = _collector_key_text()
    try:
        conn, fp = await open_connection(
            host["ip"],
            host["ssh_port"],
            host["collector_user"],
            "key",
            secret,
            known_fp=host["host_key_fp"],
        )
    except HostKeyMismatch as exc:
        raise CollectError(str(exc)) from exc
    except SSHError as exc:
        raise CollectError("SSH 连接失败：%s" % exc) from exc

    conn_box["conn"] = conn
    run_task = asyncio.ensure_future(conn.run(cmd, check=False))
    try:
        result = await asyncio.wait_for(run_task, timeout=timeout)
    except asyncio.TimeoutError as exc:
        # 关键：asyncssh 的 run() 有时不响应取消，必须 abort 强制断开，
        # 否则这个协程会一直挂着、把该主机的锁永久占住。
        conn.abort()
        try:
            await asyncio.wait_for(asyncio.shield(run_task), timeout=2)
        except Exception:                                     # noqa: BLE001
            pass
        raise CollectError("采集命令超时（%ss）" % timeout) from exc
    except Exception as exc:                                  # noqa: BLE001
        raise CollectError("采集命令执行失败：%r" % exc) from exc

    if result.exit_status != 0:
        stderr = (result.stderr or "").strip()
        raise CollectError(
            "采集命令退出码 %s：%s" % (result.exit_status, stderr[:500] or "无 stderr")
        )
    return result.stdout, fp


async def _run_locally(cmd: str, timeout: int) -> tuple[str, None]:
    argv = shlex.split(cmd)
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise CollectError("本地采集超时（%ss）" % timeout) from None
    if proc.returncode != 0:
        raise CollectError(
            "本地采集退出码 %s：%s" % (proc.returncode, err.decode("utf-8", "replace")[:500])
        )
    return out.decode("utf-8", "replace"), None


# --------------------------------------------------------------------------- #
# 入库
# --------------------------------------------------------------------------- #
def store_fast(host_id: int, fast: dict[str, Any], fp: Optional[str] = None) -> None:
    received = time.time()
    ts = float(fast.get("ts") or received)
    skew = ts - received
    if abs(skew) > 120:
        # 服务器时钟和平台差太多（NTP 没同步）：用平台接收时间入库，
        # 把偏差留在快照里给页面提示，避免曲线/最后采集时间错位。
        fast["clock_skew"] = round(skew, 1)
        ts = received
    gpus = fast.get("gpus") or []
    mem = fast.get("mem") or {}
    load = fast.get("load") or [None, None, None]
    while len(load) < 3:
        load.append(None)
    disks = fast.get("disks") or []
    errors = fast.get("errors") or []
    pct_values = [d["pct"] for d in disks if d.get("pct") is not None]

    with db() as conn:
        _record_fingerprint(conn, host_id, fp)
        conn.execute(
            "INSERT INTO snapshots(host_id, ts, data) VALUES(?,?,?) "
            "ON CONFLICT(host_id) DO UPDATE SET ts = excluded.ts, data = excluded.data",
            (host_id, ts, json.dumps(fast, ensure_ascii=False)),
        )
        conn.executemany(
            "INSERT OR REPLACE INTO gpu_samples"
            "(host_id, ts, gpu_index, util, mem_used, mem_total, temp, power) "
            "VALUES(?,?,?,?,?,?,?,?)",
            [
                (
                    host_id, ts, int(g.get("index") or 0),
                    g.get("util"), g.get("mem_used"), g.get("mem_total"),
                    g.get("temp"), g.get("power"),
                )
                for g in gpus
            ],
        )
        conn.execute(
            "INSERT OR REPLACE INTO host_samples"
            "(host_id, ts, cpu, mem_used, mem_total, load1, load5, load15, disk_pct_max) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (
                host_id, ts,
                (fast.get("cpu") or {}).get("pct"),
                mem.get("used"), mem.get("total"),
                load[0], load[1], load[2],
                max(pct_values) if pct_values else None,
            ),
        )
        conn.executemany(
            "INSERT OR REPLACE INTO disk_samples(host_id, ts, mount, used, total, pct) "
            "VALUES(?,?,?,?,?,?)",
            [
                (host_id, ts, d.get("mount"), d.get("used"), d.get("total"), d.get("pct"))
                for d in disks if d.get("mount")
            ],
        )
        conn.execute(
            "UPDATE hosts SET status = 'online', last_seen_at = ?, gpu_count = ?, "
            "last_error = ? WHERE id = ?",
            (
                ts,
                len(gpus),
                ("; ".join(errors)[:1000] if errors else None),
                host_id,
            ),
        )
        # 顺手按小时累加“谁在用哪张卡”的历史账单（管理员历史日历与算力周/月报数据源）
        bucket_hour = int(ts // 3600) * 3600
        gpu_by_idx = {int(g.get("index") or 0): g for g in gpus}
        per_gpu_user: dict[tuple[int, str], float] = {}
        for proc in fast.get("gpu_procs") or []:
            gidx = proc.get("gpu_index")
            uname = proc.get("user")
            if gidx is None or not uname:
                continue
            key = (int(gidx), str(uname))
            per_gpu_user[key] = per_gpu_user.get(key, 0.0) + float(proc.get("mem") or 0.0)
        for (gidx, uname), vram_b in per_gpu_user.items():
            gobj = gpu_by_idx.get(gidx) or {}
            util_v = float(gobj.get("util") or 0.0)
            model_v = str(gobj.get("name") or "")
            conn.execute(
                "INSERT INTO gpu_usage_hourly"
                "(bucket_hour, host_id, gpu_index, gpu_model, username, sample_count, util_sum, vram_sum) "
                "VALUES(?,?,?,?,?,1,?,?) "
                "ON CONFLICT(bucket_hour, host_id, gpu_index, username) DO UPDATE SET "
                "  gpu_model = CASE WHEN excluded.gpu_model != '' THEN excluded.gpu_model ELSE gpu_model END, "
                "  sample_count = sample_count + 1, "
                "  util_sum = util_sum + excluded.util_sum, "
                "  vram_sum = vram_sum + excluded.vram_sum",
                (bucket_hour, host_id, gidx, model_v, uname, util_v, vram_b),
            )


def store_storage(host_id: int, storage: dict[str, Any]) -> None:
    ts = float(storage.get("ts") or time.time())
    with db() as conn:
        conn.execute(
            "INSERT INTO storage_snapshots(host_id, ts, data) VALUES(?,?,?) "
            "ON CONFLICT(host_id) DO UPDATE SET ts = excluded.ts, data = excluded.data",
            (host_id, ts, json.dumps(storage, ensure_ascii=False)),
        )


# --------------------------------------------------------------------------- #
# 对外入口
# --------------------------------------------------------------------------- #
def get_host(host_id: int) -> Optional[dict[str, Any]]:
    row = get_conn().execute("SELECT * FROM hosts WHERE id = ?", (host_id,)).fetchone()
    return dict(row) if row else None


async def collect(host_id: int, mode: str = "fast") -> dict[str, Any]:
    """采集一台机器。mode: fast | storage。返回脚本原始输出。"""
    if mode not in {"fast", "storage"}:
        raise CollectError("未知采集模式：%s" % mode)

    host = get_host(host_id)
    if host is None:
        raise CollectError("主机不存在：%s" % host_id)

    cmd = settings.collect_cmd
    if mode == "storage":
        cmd += " --storage"
    timeout = settings.storage_timeout if mode == "storage" else settings.collect_timeout

    lock = _host_lock(host_id, mode)
    try:
        await asyncio.wait_for(lock.acquire(), timeout=15)
    except asyncio.TimeoutError as exc:
        print("[collect] %s %s busy（上一次还没结束，跳过）" % (host["name"], mode),
              flush=True)
        raise CollectError("上一次采集还没结束，跳过本次") from exc

    started = time.time()
    conn_box: dict[str, Any] = {}
    try:
        if host["collect_mode"] == "local":
            stdout, fp = await _run_locally(cmd, timeout)
        else:
            stdout, fp = await _run_over_ssh(host, cmd, timeout, conn_box)

        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError as exc:
            _mark_failed(host_id, "采集输出不是合法 JSON：%s" % stdout[:300])
            raise CollectError("采集输出不是合法 JSON：%s" % exc) from exc

        if payload.get("fatal"):
            _mark_failed(host_id, "采集脚本异常：%s" % payload["fatal"])
            raise CollectError("采集脚本异常：%s" % payload["fatal"])

        if mode == "fast" and payload.get("fast"):
            store_fast(host_id, payload["fast"], fp)
        if mode == "storage" and payload.get("storage"):
            store_storage(host_id, payload["storage"])
        print("[collect] %s %s ok %.1fs" % (host["name"], mode, time.time() - started),
              flush=True)
        return payload
    except CollectError as exc:
        _mark_failed(host_id, str(exc))
        print("[collect] %s %s FAIL %.1fs: %s"
              % (host["name"], mode, time.time() - started, str(exc)[:200]), flush=True)
        raise
    except Exception as exc:                                  # noqa: BLE001
        _mark_failed(host_id, repr(exc))
        print("[collect] %s %s ERROR %.1fs: %r"
              % (host["name"], mode, time.time() - started, exc), flush=True)
        raise CollectError(repr(exc)) from exc
    finally:
        conn = conn_box.get("conn")
        if conn is not None:
            try:
                conn.close()
            except Exception:                                 # noqa: BLE001
                pass
        lock.release()


async def collect_all(mode: str = "fast") -> list[dict[str, Any]]:
    rows = get_conn().execute(
        "SELECT id, name FROM hosts WHERE enabled = 1 ORDER BY id"
    ).fetchall()
    tasks = [collect(row["id"], mode) for row in rows]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    summary = []
    for row, res in zip(rows, results):
        if isinstance(res, Exception):
            summary.append({"host_id": row["id"], "name": row["name"], "ok": False,
                            "error": str(res)})
        else:
            summary.append({"host_id": row["id"], "name": row["name"], "ok": True})
    return summary


async def collect_loop(mode: str, interval: int, stop: asyncio.Event) -> None:
    """后台循环：先立刻跑一轮，再按间隔跑。"""
    while not stop.is_set():
        try:
            await collect_all(mode)
        except Exception as exc:                              # noqa: BLE001
            print("[collector:%s] 轮询异常：%r" % (mode, exc), flush=True)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
