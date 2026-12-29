"""所有登录用户都能看的只读视图：主机总览、最新快照、历史曲线、进程、存储。"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from .. import metrics
from ..collector import get_host
from ..db import get_conn
from ..deps import client_ip, get_current_user, log_audit
from ..probe import effective_status
from ..session import open_user_session
from .announcements import get_active_announcements
from .calendar import list_active_reservations

router = APIRouter(prefix="/api/hosts", tags=["hosts"])


class KillProcessBody(BaseModel):
    signal: Literal["TERM", "KILL"] = "TERM"


def _loads(raw: Optional[str]) -> Optional[dict[str, Any]]:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _annotate_procs(snapshot: Optional[dict], ssh_user: Optional[str]) -> None:
    """给每个 GPU 进程打上 is_mine，方便前端筛“占我卡的进程”。"""
    if not snapshot:
        return
    for proc in snapshot.get("gpu_procs") or []:
        proc["is_mine"] = bool(ssh_user and proc.get("user") == ssh_user)


def _compute_host_health(host: dict[str, Any], snap: Optional[dict], storage: Optional[dict]) -> dict[str, Any]:
    """综合 GPU/内存/CPU/硬盘 生成 0-100 健康评分与逐项诊断。"""
    score = 100
    issues: list[dict[str, str]] = []
    status = effective_status(host)

    gpu_pillar = {"status": "ok", "summary": "正常", "details": []}
    mem_pillar = {"status": "ok", "summary": "正常", "details": []}
    cpu_pillar = {"status": "ok", "summary": "正常", "details": []}
    disk_pillar = {"status": "ok", "summary": "正常", "details": []}

    if status == "offline":
        score -= 50
        issues.append({"level": "danger", "part": "host", "msg": f"节点离线：{host.get('probe_error') or '探活不可达'}"})
    elif status == "error":
        score -= 30
        issues.append({"level": "danger", "part": "host", "msg": f"采集异常：{host.get('last_error') or '采集失败'}"})

    if not snap:
        return {
            "score": max(0, score),
            "issues": issues,
            "pillars": {"gpu": gpu_pillar, "mem": mem_pillar, "cpu": cpu_pillar, "disk": disk_pillar},
        }

    health = snap.get("health") or {}
    gpus = snap.get("gpus") or []
    expected = host.get("expected_gpu_count")

    # 1) GPU 体检：掉卡、高温、ECC、PCIe 降速、限频、Xid
    if expected is not None and len(gpus) < expected:
        score -= 30
        msg = f"疑似掉卡：预期 {expected} 张，当前仅检测到 {len(gpus)} 张"
        gpu_pillar["status"] = "danger"
        gpu_pillar["details"].append(msg)
        issues.append({"level": "danger", "part": "gpu", "msg": msg})

    for g in gpus:
        idx = g.get("index")
        if g.get("temp") is not None and g["temp"] >= 85:
            score -= 10
            msg = f"GPU {idx} 过热 {round(g['temp'])}°C"
            gpu_pillar["status"] = "danger" if g["temp"] >= 90 else ("warning" if gpu_pillar["status"] == "ok" else gpu_pillar["status"])
            gpu_pillar["details"].append(msg)
            issues.append({"level": "danger" if g["temp"] >= 90 else "warning", "part": "gpu", "msg": msg})
        if (g.get("ecc_uncorrected") or 0) > 0:
            score -= 20
            msg = f"GPU {idx} 检测到 {g['ecc_uncorrected']} 次 ECC 不可纠正显存错误"
            gpu_pillar["status"] = "danger"
            gpu_pillar["details"].append(msg)
            issues.append({"level": "danger", "part": "gpu", "msg": msg})
        if g.get("pcie_width") and g.get("pcie_width_max") and g["pcie_width"] < g["pcie_width_max"]:
            score -= 5
            msg = f"GPU {idx} PCIe 降宽：x{g['pcie_width']}（标称 x{g['pcie_width_max']}）"
            if gpu_pillar["status"] == "ok":
                gpu_pillar["status"] = "warning"
            gpu_pillar["details"].append(msg)
            issues.append({"level": "warning", "part": "gpu", "msg": msg})
        if g.get("throttle"):
            msg = f"GPU {idx} 存在限频标记 ({g['throttle']})"
            gpu_pillar["details"].append(msg)

    xids = health.get("xid_errors") or []
    if xids:
        score -= 20
        msg = f"内核日志发现 {len(xids)} 条 NVIDIA Xid 报错"
        gpu_pillar["status"] = "danger"
        gpu_pillar["details"].append(msg)
        issues.append({"level": "danger", "part": "gpu", "msg": msg})
    gpu_pillar["summary"] = f"{len(gpus)} 卡" + (f"/{expected}" if expected else "") + (" · 有异常" if gpu_pillar["status"] != "ok" else " · 健康")

    # 2) 内存体检：使用率、ECC、OOM
    mem = snap.get("mem") or {}
    if mem.get("total"):
        mp = 100.0 * (mem.get("used") or 0) / mem["total"]
        mem_pillar["summary"] = f"已用 {mp:.0f}%"
        if mp >= 92:
            score -= 10
            mem_pillar["status"] = "warning"
            msg = f"系统内存占用偏高 ({mp:.1f}%)"
            mem_pillar["details"].append(msg)
            issues.append({"level": "warning", "part": "mem", "msg": msg})
    if (health.get("edac_ue") or 0) > 0:
        score -= 25
        msg = f"ECC 内存不可纠正错误 {health['edac_ue']} 次"
        mem_pillar["status"] = "danger"
        mem_pillar["details"].append(msg)
        issues.append({"level": "danger", "part": "mem", "msg": msg})
    elif (health.get("edac_ce") or 0) > 50:
        score -= 8
        msg = f"ECC 内存纠错计数偏高 ({health['edac_ce']} 次)"
        if mem_pillar["status"] == "ok":
            mem_pillar["status"] = "warning"
        mem_pillar["details"].append(msg)
        issues.append({"level": "warning", "part": "mem", "msg": msg})
    if (health.get("oom_events") or 0) > 0:
        score -= 8
        msg = f"内核日志记录 {health['oom_events']} 次 OOM Killer 事件"
        if mem_pillar["status"] == "ok":
            mem_pillar["status"] = "warning"
        mem_pillar["details"].append(msg)
        issues.append({"level": "warning", "part": "mem", "msg": msg})

    # 3) CPU 体检：温度、负载、MCE
    cpu = snap.get("cpu") or {}
    cores = cpu.get("cores") or 1
    load1 = (snap.get("load") or [0])[0] or 0
    cpu_temp = health.get("cpu_temp_max")
    cpu_pillar["summary"] = (f"{round(cpu_temp)}°C · " if cpu_temp is not None else "") + f"负载 {load1:.1f}/{cores}核"
    if cpu_temp is not None and cpu_temp >= 88:
        score -= 12
        cpu_pillar["status"] = "danger" if cpu_temp >= 95 else "warning"
        msg = f"CPU 封装温度偏高 ({cpu_temp}°C)"
        cpu_pillar["details"].append(msg)
        issues.append({"level": cpu_pillar["status"], "part": "cpu", "msg": msg})
    if load1 > cores * 1.5:
        score -= 8
        if cpu_pillar["status"] == "ok":
            cpu_pillar["status"] = "warning"
        msg = f"CPU 1 分钟负载过载 ({load1:.1f} > {cores} 核)"
        cpu_pillar["details"].append(msg)
        issues.append({"level": "warning", "part": "cpu", "msg": msg})
    if health.get("mce_errors"):
        score -= 20
        cpu_pillar["status"] = "danger"
        msg = f"内核发现 {len(health['mce_errors'])} 条硬件 MCE 报错"
        cpu_pillar["details"].append(msg)
        issues.append({"level": "danger", "part": "cpu", "msg": msg})

    # 4) 硬盘体检：满盘、只读退化、I/O 报错、SMART
    disks = [d for d in (snap.get("disks") or []) if not d.get("remote")]
    max_dp = max((d.get("pct") or 0 for d in disks), default=0)
    disk_pillar["summary"] = f"最高占用 {max_dp:.0f}%"
    for d in disks:
        if (d.get("pct") or 0) >= 90:
            lvl = "danger" if d["pct"] >= 95 else "warning"
            score -= 15 if lvl == "danger" else 8
            if disk_pillar["status"] != "danger":
                disk_pillar["status"] = lvl
            msg = f"磁盘 {d['mount']} 占用 {d['pct']:.1f}%"
            disk_pillar["details"].append(msg)
            issues.append({"level": lvl, "part": "disk", "msg": msg})
    for ro in health.get("ro_mounts") or []:
        score -= 30
        disk_pillar["status"] = "danger"
        msg = f"本地挂载点 {ro['mount']} 退化为只读 (ro)"
        disk_pillar["details"].append(msg)
        issues.append({"level": "danger", "part": "disk", "msg": msg})
    if health.get("disk_io_errors"):
        score -= 25
        disk_pillar["status"] = "danger"
        msg = f"内核记录 {len(health['disk_io_errors'])} 条磁盘 I/O 报错"
        disk_pillar["details"].append(msg)
        issues.append({"level": "danger", "part": "disk", "msg": msg})
    for sm in (storage or {}).get("smart") or []:
        if sm.get("passed") is False or (sm.get("critical_warning") or 0) > 0:
            score -= 30
            disk_pillar["status"] = "danger"
            msg = f"硬盘 {sm['dev']} ({sm.get('model','')}) SMART 自检失败"
            disk_pillar["details"].append(msg)
            issues.append({"level": "danger", "part": "disk", "msg": msg})
        elif (sm.get("wear_pct") or 0) >= 85:
            score -= 10
            if disk_pillar["status"] == "ok":
                disk_pillar["status"] = "warning"
            msg = f"NVMe {sm['dev']} 磨损度达 {sm['wear_pct']}%"
            disk_pillar["details"].append(msg)
            issues.append({"level": "warning", "part": "disk", "msg": msg})
        elif (sm.get("reallocated_sectors") or 0) > 0 or (sm.get("media_errors") or 0) > 0:
            score -= 15
            disk_pillar["status"] = "danger"
            msg = f"硬盘 {sm['dev']} 存在坏道/介质错误"
            disk_pillar["details"].append(msg)
            issues.append({"level": "danger", "part": "disk", "msg": msg})

    return {
        "score": max(0, min(100, score)),
        "issues": issues,
        "pillars": {"gpu": gpu_pillar, "mem": mem_pillar, "cpu": cpu_pillar, "disk": disk_pillar},
        "raw_health": health,
        "smart": (storage or {}).get("smart") or [],
    }


@router.get("")
def list_hosts(user: dict = Depends(get_current_user)):
    conn = get_conn()
    hosts = conn.execute(
        "SELECT id, name, ip, ssh_port, enabled, status, last_seen_at, last_error, "
        "       probe_ok, last_probe_at, probe_error, gpu_count, expected_gpu_count, note "
        "FROM hosts WHERE enabled = 1 ORDER BY name"
    ).fetchall()
    creds = {
        row["host_id"]: row
        for row in conn.execute(
            "SELECT host_id, ssh_user, auth_type, updated_at FROM credentials WHERE user_id = ?",
            (user["id"],),
        ).fetchall()
    }
    snaps = {
        row["host_id"]: _loads(row["data"])
        for row in conn.execute("SELECT host_id, data FROM snapshots").fetchall()
    }
    storages = {
        row["host_id"]: {"ts": row["ts"], **_loads(row["data"])}
        for row in conn.execute("SELECT host_id, ts, data FROM storage_snapshots").fetchall()
    }
    _, maint_hosts = get_active_announcements()
    active_res = list_active_reservations(current_uid=user["id"])
    res_by_host: dict[int, list[dict[str, Any]]] = {}
    for r in active_res:
        if r["status"] in ("active", "upcoming"):
            res_by_host.setdefault(r["host_id"], []).append(r)

    out = []
    for host in hosts:
        cred = creds.get(host["id"])
        snapshot = snaps.get(host["id"])
        storage = storages.get(host["id"])
        _annotate_procs(snapshot, cred["ssh_user"] if cred else None)
        h = dict(host)
        h["status"] = effective_status(h)
        h["probe_ok"] = None if h["probe_ok"] is None else bool(h["probe_ok"])
        health_info = _compute_host_health(h, snapshot, storage)
        out.append({
            **h,
            "has_credential": cred is not None,
            "ssh_user": cred["ssh_user"] if cred else None,
            "auth_type": cred["auth_type"] if cred else None,
            "in_maintenance": host["id"] in maint_hosts,
            "active_reservations": res_by_host.get(host["id"], []),
            "health_score": health_info["score"],
            "health_issues": health_info["issues"],
            "snapshot": snapshot,
            "storage": storage,
        })
    return out


@router.get("/health-report")
def cluster_health_report(user: dict = Depends(get_current_user)):
    """全集群 GPU / 内存 / CPU / 硬盘硬件体检报告。"""
    conn = get_conn()
    hosts = conn.execute("SELECT * FROM hosts WHERE enabled = 1 ORDER BY name").fetchall()
    snaps = {r["host_id"]: _loads(r["data"]) for r in conn.execute("SELECT host_id, data FROM snapshots").fetchall()}
    storages = {
        r["host_id"]: {"ts": r["ts"], **_loads(r["data"])}
        for r in conn.execute("SELECT host_id, ts, data FROM storage_snapshots").fetchall()
    }
    report = []
    for row in hosts:
        h = dict(row)
        snap = snaps.get(h["id"])
        st = storages.get(h["id"])
        info = _compute_host_health(h, snap, st)
        gpus = (snap or {}).get("gpus") or []
        report.append({
            "host_id": h["id"],
            "name": h["name"],
            "ip": h["ip"],
            "status": effective_status(h),
            "gpu_count": len(gpus),
            "expected_gpu_count": h.get("expected_gpu_count"),
            "driver": next((g.get("driver") for g in gpus if g.get("driver")), None),
            "last_seen_at": h["last_seen_at"],
            "storage_ts": st["ts"] if st else None,
            "gpus_diag": [
                {
                    "index": g.get("index"),
                    "name": g.get("name"),
                    "temp": g.get("temp"),
                    "pcie_gen": g.get("pcie_gen"),
                    "pcie_gen_max": g.get("pcie_gen_max"),
                    "pcie_width": g.get("pcie_width"),
                    "pcie_width_max": g.get("pcie_width_max"),
                    "throttle": g.get("throttle"),
                    "ecc_uncorrected": g.get("ecc_uncorrected"),
                    "pstate": g.get("pstate"),
                }
                for g in gpus
            ],
            **info,
        })
    avg_score = round(sum(r["score"] for r in report) / len(report), 1) if report else 100.0
    return {"avg_score": avg_score, "hosts": report}


@router.get("/storage-overview")
def cluster_storage_overview(user: dict = Depends(get_current_user)):
    """全集群磁盘空间治理视图：各机磁盘水位、成员跨机总存储、我的大目录与缓存建议。"""
    conn = get_conn()
    hosts = conn.execute("SELECT id, name, ip, status, probe_ok, last_probe_at, last_seen_at, last_error, enabled FROM hosts WHERE enabled = 1 ORDER BY name").fetchall()
    creds = {
        r["host_id"]: r["ssh_user"]
        for r in conn.execute("SELECT host_id, ssh_user FROM credentials WHERE user_id = ?", (user["id"],)).fetchall()
    }
    snaps = {r["host_id"]: _loads(r["data"]) for r in conn.execute("SELECT host_id, data FROM snapshots").fetchall()}
    storages = {
        r["host_id"]: {"ts": r["ts"], **_loads(r["data"])}
        for r in conn.execute("SELECT host_id, ts, data FROM storage_snapshots").fetchall()
    }

    host_disks = []
    by_user: dict[str, dict[str, Any]] = {}
    my_large_dirs: list[dict[str, Any]] = []
    all_large_dirs: list[dict[str, Any]] = []

    for h in hosts:
        hid = h["id"]
        hname = h["name"]
        ssh_user = creds.get(hid)
        snap = snaps.get(hid) or {}
        st = storages.get(hid) or {}
        local_disks = [d for d in (snap.get("disks") or []) if not d.get("remote")]
        host_disks.append({
            "host_id": hid,
            "host_name": hname,
            "status": effective_status(dict(h)),
            "storage_ts": st.get("ts"),
            "disks": local_disks,
            "smart_count": len(st.get("smart") or []),
        })
        for d in st.get("dirs") or []:
            if not d.get("ok") or not d.get("bytes"):
                continue
            uname = d.get("user") or "unknown"
            is_mine = bool(ssh_user and uname == ssh_user)
            u = by_user.setdefault(uname, {
                "user": uname,
                "total_bytes": 0,
                "by_host": {},
                "is_mine": False,
            })
            u["total_bytes"] += int(d["bytes"])
            u["by_host"][hname] = u["by_host"].get(hname, 0) + int(d["bytes"])
            if is_mine:
                u["is_mine"] = True

            for sd in d.get("top_subdirs") or []:
                entry = {
                    "host_id": hid,
                    "host_name": hname,
                    "user": uname,
                    "is_mine": is_mine,
                    "rel": sd.get("rel"),
                    "full_path": f"{d.get('path', '').rstrip('/')}/{sd.get('rel', '')}",
                    "bytes": sd.get("bytes") or 0,
                    "category": sd.get("category") or "other",
                }
                all_large_dirs.append(entry)
                if is_mine:
                    my_large_dirs.append(entry)

    users_rank = sorted(by_user.values(), key=lambda x: -x["total_bytes"])
    my_large_dirs.sort(key=lambda x: -x["bytes"])
    all_large_dirs.sort(key=lambda x: -x["bytes"])

    return {
        "host_disks": host_disks,
        "users_rank": users_rank,
        "my_large_dirs": my_large_dirs[:40],
        "top_dirs": all_large_dirs[:60] if user.get("is_admin") else my_large_dirs[:40],
    }


@router.get("/metrics")
def list_metrics(user: dict = Depends(get_current_user)):
    return {"metrics": metrics.available_metrics(), "ranges": list(metrics.RANGES)}


@router.get("/cluster/trend")
def cluster_trend(
    metric: str = Query("gpu_util"),
    range: str = Query("6h"),
    user: dict = Depends(get_current_user),
):
    """全集群各节点聚合历史曲线（用于总览可视化面板）。"""
    try:
        return metrics.cluster_trend(metric, range)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/processes")
def cluster_processes(
    mine: bool = Query(False, description="只看自己的进程"),
    user: dict = Depends(get_current_user),
):
    """全集群 GPU 进程汇总 + 按用户算力/存储占用排行。"""
    conn = get_conn()
    hosts = conn.execute(
        "SELECT id, name, ip, ssh_port, enabled, status, last_seen_at, last_error, "
        "       probe_ok, last_probe_at "
        "FROM hosts WHERE enabled = 1 ORDER BY name"
    ).fetchall()
    creds = {
        row["host_id"]: row["ssh_user"]
        for row in conn.execute(
            "SELECT host_id, ssh_user FROM credentials WHERE user_id = ?",
            (user["id"],),
        ).fetchall()
    }
    snaps = {
        row["host_id"]: _loads(row["data"])
        for row in conn.execute("SELECT host_id, data FROM snapshots").fetchall()
    }
    storages = {
        row["host_id"]: _loads(row["data"])
        for row in conn.execute("SELECT host_id, data FROM storage_snapshots").fetchall()
    }

    all_procs: list[dict[str, Any]] = []
    user_stats: dict[str, dict[str, Any]] = {}

    for host in hosts:
        hid = host["id"]
        hdict = dict(host)
        hstatus = effective_status(hdict)
        ssh_user = creds.get(hid)
        snap = snaps.get(hid) or {}
        gpu_by_idx = {g.get("index"): g for g in (snap.get("gpus") or [])}

        for proc in snap.get("gpu_procs") or []:
            is_mine = bool(ssh_user and proc.get("user") == ssh_user)
            gpu = gpu_by_idx.get(proc.get("gpu_index")) or {}
            item = {
                **proc,
                "is_mine": is_mine,
                "host_id": hid,
                "host_name": host["name"],
                "host_ip": host["ip"],
                "host_status": hstatus,
                "has_credential": hid in creds,
                "gpu_name": gpu.get("name"),
                "gpu_mem_total": gpu.get("mem_total"),
            }
            if not mine or is_mine:
                all_procs.append(item)

            uname = proc.get("user") or "unknown"
            st = user_stats.setdefault(uname, {
                "user": uname,
                "proc_count": 0,
                "vram_bytes": 0,
                "storage_bytes": 0,
                "gpus": set(),
                "hosts": set(),
                "is_mine": False,
            })
            st["proc_count"] += 1
            st["vram_bytes"] += int(proc.get("mem") or 0)
            if proc.get("gpu_index") is not None:
                st["gpus"].add((hid, proc["gpu_index"]))
            st["hosts"].add(host["name"])
            if is_mine:
                st["is_mine"] = True

        storage = storages.get(hid) or {}
        for d in storage.get("dirs") or []:
            if not d.get("ok") or not d.get("bytes"):
                continue
            uname = d.get("user") or "unknown"
            st = user_stats.setdefault(uname, {
                "user": uname,
                "proc_count": 0,
                "vram_bytes": 0,
                "storage_bytes": 0,
                "gpus": set(),
                "hosts": set(),
                "is_mine": bool(ssh_user and uname == ssh_user),
            })
            st["storage_bytes"] += int(d["bytes"])
            if ssh_user and uname == ssh_user:
                st["is_mine"] = True

    all_procs.sort(key=lambda p: (-(p.get("mem") or 0), p["host_name"], p.get("gpu_index") or 0))
    leaderboard = sorted(
        [
            {
                "user": st["user"],
                "proc_count": st["proc_count"],
                "gpu_count": len(st["gpus"]),
                "vram_bytes": st["vram_bytes"],
                "storage_bytes": st["storage_bytes"],
                "hosts": sorted(st["hosts"]),
                "is_mine": st["is_mine"],
            }
            for st in user_stats.values()
        ],
        key=lambda x: (-x["vram_bytes"], -x["proc_count"], -x["storage_bytes"], x["user"]),
    )
    return {"processes": all_procs, "leaderboard": leaderboard}


@router.post("/{host_id}/processes/{pid}/kill")
async def kill_process(
    host_id: int,
    pid: int,
    body: KillProcessBody,
    request: Request,
    user: dict = Depends(get_current_user),
):
    """用用户自己的 SSH 凭据发送 SIGTERM/SIGKILL；Linux 内核保证只能杀自己的进程。"""
    if pid <= 1:
        raise HTTPException(status_code=400, detail="无效的 PID")
    conn, host, cred = await open_user_session(host_id, user)
    try:
        cmd = "kill -%s %d" % (body.signal, int(pid))
        result = await asyncio.wait_for(conn.run(cmd, check=False), timeout=10)
        if result.exit_status != 0:
            err = (result.stderr or result.stdout or "").strip()
            raise HTTPException(
                status_code=400,
                detail="终止进程失败（请确认该进程属于你的账号 %s）：%s"
                % (cred["ssh_user"], err or "exit=%s" % result.exit_status),
            )
    except asyncio.TimeoutError as exc:
        raise HTTPException(status_code=504, detail="终止命令超时") from exc
    finally:
        conn.close()

    log_audit(
        "process_kill", user, host_id,
        {"pid": pid, "signal": body.signal, "ssh_user": cred["ssh_user"]},
        client_ip(request),
    )
    return {"ok": True, "host_id": host_id, "pid": pid, "signal": body.signal}


def _require_host(host_id: int) -> dict[str, Any]:
    host = get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="主机不存在")
    return host


@router.get("/{host_id}/snapshot")
def host_snapshot(host_id: int, user: dict = Depends(get_current_user)):
    _require_host(host_id)
    conn = get_conn()
    snap_row = conn.execute(
        "SELECT ts, data FROM snapshots WHERE host_id = ?", (host_id,)
    ).fetchone()
    storage_row = conn.execute(
        "SELECT ts, data FROM storage_snapshots WHERE host_id = ?", (host_id,)
    ).fetchone()
    cred = conn.execute(
        "SELECT ssh_user FROM credentials WHERE user_id = ? AND host_id = ?",
        (user["id"], host_id),
    ).fetchone()

    snapshot = _loads(snap_row["data"]) if snap_row else None
    _annotate_procs(snapshot, cred["ssh_user"] if cred else None)
    return {
        "host_id": host_id,
        "ts": snap_row["ts"] if snap_row else None,
        "snapshot": snapshot,
        "storage": ({"ts": storage_row["ts"], **_loads(storage_row["data"])}
                    if storage_row else None),
    }


@router.get("/{host_id}/history")
def host_history(
    host_id: int,
    metric: str = Query(..., description="指标名，见 /api/hosts/metrics"),
    range: str = Query("1h"),
    user: dict = Depends(get_current_user),
):
    _require_host(host_id)
    try:
        return metrics.history(host_id, metric, range)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{host_id}/processes")
def host_processes(
    host_id: int,
    mine: bool = Query(False, description="只看自己的进程"),
    user: dict = Depends(get_current_user),
):
    _require_host(host_id)
    conn = get_conn()
    row = conn.execute(
        "SELECT data FROM snapshots WHERE host_id = ?", (host_id,)
    ).fetchone()
    cred = conn.execute(
        "SELECT ssh_user FROM credentials WHERE user_id = ? AND host_id = ?",
        (user["id"], host_id),
    ).fetchone()
    snapshot = _loads(row["data"]) if row else None
    _annotate_procs(snapshot, cred["ssh_user"] if cred else None)
    procs = (snapshot or {}).get("gpu_procs") or []
    if mine:
        procs = [p for p in procs if p.get("is_mine")]
    return {"host_id": host_id, "processes": procs}


@router.get("/{host_id}/storage")
def host_storage(host_id: int, user: dict = Depends(get_current_user)):
    _require_host(host_id)
    row = get_conn().execute(
        "SELECT ts, data FROM storage_snapshots WHERE host_id = ?", (host_id,)
    ).fetchone()
    if row is None:
        return {"host_id": host_id, "ts": None, "storage": None}
    return {"host_id": host_id, "ts": row["ts"], "storage": _loads(row["data"])}
