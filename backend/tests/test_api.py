"""账号、主机、采集、历史曲线、降采样的冒烟测试。"""

from __future__ import annotations

import time

from app.db import db, get_conn
from app.rollup import run_rollup


def test_health(client):
    assert client.get("/api/health").json()["ok"] is True


def test_login_and_me(client, admin_token):
    me = client.get("/api/auth/me", headers={"Authorization": "Bearer %s" % admin_token})
    assert me.status_code == 200
    assert me.json()["username"] == "admin"
    assert me.json()["is_admin"] is True

    bad = client.post("/api/auth/login", json={"username": "admin", "password": "nope"})
    assert bad.status_code == 401


def test_unauthenticated_is_rejected(client):
    assert client.get("/api/hosts").status_code == 401
    assert client.get("/api/admin/users").status_code == 401


def test_login_throttle(client):
    for _ in range(5):
        client.post("/api/auth/login", json={"username": "ghost", "password": "x"})
    resp = client.post("/api/auth/login", json={"username": "ghost", "password": "x"})
    assert resp.status_code == 429


def test_user_crud_and_guards(client, auth):
    created = client.post(
        "/api/admin/users",
        json={"username": "student1", "password": "student-password-1", "is_admin": False},
        headers=auth,
    )
    assert created.status_code == 200, created.text
    uid = created.json()["id"]

    dup = client.post(
        "/api/admin/users",
        json={"username": "student1", "password": "student-password-1"},
        headers=auth,
    )
    assert dup.status_code == 409

    # 普通用户不能进管理接口
    student = client.post(
        "/api/auth/login", json={"username": "student1", "password": "student-password-1"}
    ).json()["token"]
    assert client.get(
        "/api/admin/users", headers={"Authorization": "Bearer %s" % student}
    ).status_code == 403

    # 管理员不能把自己降权/停用/删除
    admin_id = client.get("/api/auth/me", headers=auth).json()["id"]
    assert client.patch(
        "/api/admin/users/%d" % admin_id, json={"is_admin": False}, headers=auth
    ).status_code == 400
    assert client.delete("/api/admin/users/%d" % admin_id, headers=auth).status_code == 400

    # 改密码后旧密码失效
    assert client.patch(
        "/api/admin/users/%d" % uid, json={"password": "new-password-123"}, headers=auth
    ).status_code == 200
    assert client.post(
        "/api/auth/login", json={"username": "student1", "password": "student-password-1"}
    ).status_code == 401
    assert client.post(
        "/api/auth/login", json={"username": "student1", "password": "new-password-123"}
    ).status_code == 200

    assert client.delete("/api/admin/users/%d" % uid, headers=auth).status_code == 200


def test_audit_records_login(client, auth):
    rows = client.get("/api/admin/audit?limit=50", headers=auth).json()
    actions = {r["action"] for r in rows}
    assert "login" in actions
    assert "login_failed" in actions


def test_collect_over_real_ssh(client, auth, host_id):
    resp = client.post("/api/admin/hosts/%d/collect?mode=fast" % host_id, headers=auth)
    assert resp.status_code == 200, resp.text

    hosts = client.get("/api/hosts", headers=auth).json()
    host = next(h for h in hosts if h["id"] == host_id)
    assert host["status"] == "online"
    assert host["gpu_count"] == 2
    snap = host["snapshot"]
    assert snap["cpu"]["pct"] == 23.4
    assert snap["gpus"][0]["util"] == 87.0
    assert len(snap["disks"]) == 2

    # 进程视图：能标出“自己的进程”
    procs = client.get("/api/hosts/%d/processes" % host_id, headers=auth).json()["processes"]
    assert procs[0]["pid"] == 4242
    assert procs[0]["is_mine"] is False          # 还没配凭据

    # 存储扫描
    resp = client.post("/api/admin/hosts/%d/collect?mode=storage" % host_id, headers=auth)
    assert resp.status_code == 200, resp.text
    storage = client.get("/api/hosts/%d/storage" % host_id, headers=auth).json()
    assert storage["storage"]["dirs"][0]["user"] == "alice"


def test_history_and_rollup(client, auth, host_id):
    now = time.time()
    with db() as conn:
        for i in range(120):
            ts = now - (120 - i) * 60
            conn.execute(
                "INSERT OR REPLACE INTO gpu_samples"
                "(host_id, ts, gpu_index, util, mem_used, mem_total, temp, power) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (host_id, ts, 0, 50.0 + (i % 10), 20e9, 42e9, 60.0, 250.0),
            )
            conn.execute(
                "INSERT OR REPLACE INTO host_samples"
                "(host_id, ts, cpu, mem_used, mem_total, load1, load5, load15, disk_pct_max) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (host_id, ts, 30.0, 90e9, 270e9, 1.0, 0.9, 0.8, 90.0),
            )
            conn.execute(
                "INSERT OR REPLACE INTO disk_samples(host_id, ts, mount, used, total, pct) "
                "VALUES(?,?,?,?,?,?)",
                (host_id, ts, "/data", 7.2e12, 8e12, 90.0),
            )

    raw = client.get(
        "/api/hosts/%d/history?metric=gpu_util&range=1h" % host_id, headers=auth
    ).json()
    assert raw["resolution"] == "raw"
    assert raw["series"][0]["points"]

    run_rollup()

    week = client.get(
        "/api/hosts/%d/history?metric=gpu_util&range=7d" % host_id, headers=auth
    ).json()
    assert week["resolution"] == "5m"
    assert week["series"][0]["points"]

    disk = client.get(
        "/api/hosts/%d/history?metric=disk_pct&range=1h" % host_id, headers=auth
    ).json()
    assert "/data" in [s["name"] for s in disk["series"]]

    bad = client.get("/api/hosts/%d/history?metric=nope&range=1h" % host_id, headers=auth)
    assert bad.status_code == 400

    trend = client.get("/api/hosts/cluster/trend?metric=gpu_util&range=6h", headers=auth)
    assert trend.status_code == 200
    assert trend.json()["series"]
    assert client.get("/api/hosts/cluster/trend?metric=gpu_mem_pct&range=6h", headers=auth).status_code == 200
    assert client.get("/api/hosts/cluster/trend?metric=bad&range=6h", headers=auth).status_code == 400


def test_host_key_pinning_and_mismatch(client, auth, host_id, ssh_server):
    row = get_conn().execute(
        "SELECT host_key_fp FROM hosts WHERE id = ?", (host_id,)
    ).fetchone()
    assert row["host_key_fp"] == ssh_server["fingerprint"]

    # 伪造一个指纹 → 采集必须被拒绝
    with db() as conn:
        conn.execute(
            "UPDATE hosts SET host_key_fp = 'SHA256:deadbeef' WHERE id = ?", (host_id,)
        )
    resp = client.post("/api/admin/hosts/%d/collect?mode=fast" % host_id, headers=auth)
    assert resp.status_code == 502
    assert "指纹" in resp.json()["detail"]

    # 管理员显式重置后恢复
    assert client.post(
        "/api/admin/hosts/%d/reset-hostkey" % host_id, headers=auth
    ).status_code == 200
    assert client.post(
        "/api/admin/hosts/%d/collect?mode=fast" % host_id, headers=auth
    ).status_code == 200

    history = client.get("/api/admin/hosts/%d/key-history" % host_id, headers=auth).json()
    assert any(h["fingerprint"] == "RESET" for h in history)


def test_host_update_resets_fingerprint(client, auth, host_id):
    client.patch("/api/admin/hosts/%d" % host_id, json={"ssh_port": 22831}, headers=auth)
    row = get_conn().execute(
        "SELECT host_key_fp FROM hosts WHERE id = ?", (host_id,)
    ).fetchone()
    assert row["host_key_fp"] is None
    assert client.post(
        "/api/admin/hosts/%d/collect?mode=fast" % host_id, headers=auth
    ).status_code == 200


def test_admin_status(client, auth):
    status = client.get("/api/admin/status", headers=auth).json()
    assert status["collector_key_present"] is True
    assert status["collect_interval"] == 3600
    assert "db_size_bytes" in status
    assert "counts" in status and status["counts"]["users"] >= 1


def test_docs_disabled_and_robots(client):
    assert client.get("/api/docs").status_code == 404
    assert client.get("/api/openapi.json").status_code == 404
    rob = client.get("/robots.txt")
    assert rob.status_code == 200
    assert "Disallow: /" in rob.text


def test_cluster_processes_and_admin_ops(client, auth, host_id):
    res = client.get("/api/hosts/processes", headers=auth)
    assert res.status_code == 200
    body = res.json()
    assert len(body["processes"]) >= 1
    assert any(u["user"] == "alice" for u in body["leaderboard"])

    # 一键全量采集 & 降采样 & 审计搜索
    c_all = client.post("/api/admin/collect-all?mode=fast", headers=auth)
    assert c_all.status_code == 200
    assert any(r["host_id"] == host_id and r["ok"] for r in c_all.json()["results"])

    r_up = client.post("/api/admin/rollup", headers=auth)
    assert r_up.status_code == 200 and r_up.json()["ok"] is True

    aud = client.get("/api/admin/audit?q=rollup_triggered", headers=auth)
    assert aud.status_code == 200
    assert any(a["action"] == "rollup_triggered" for a in aud.json())


def test_clock_skew_is_normalized(client, auth):
    from app.collector import store_fast

    resp = client.post(
        "/api/admin/hosts",
        json={"name": "skewhost", "ip": "127.0.0.1", "ssh_port": 1},
        headers=auth,
    )
    hid = resp.json()["id"]
    try:
        fake = {
            "ts": time.time() - 600,               # 服务器时钟慢了 10 分钟
            "gpus": [], "gpu_procs": [], "disks": [], "sessions": [], "errors": [],
            "cpu": {"pct": 1.0}, "mem": {"used": 1, "total": 2}, "load": [0, 0, 0],
        }
        store_fast(hid, fake)
        row = get_conn().execute(
            "SELECT ts, data FROM snapshots WHERE host_id = ?", (hid,)
        ).fetchone()
        assert abs(row["ts"] - time.time()) < 5      # 入库时间用平台接收时间
        assert "clock_skew" in row["data"]
    finally:
        client.delete("/api/admin/hosts/%d" % hid, headers=auth)


def test_probe_up_down_and_audit(client, auth, host_id, ssh_server):
    import asyncio

    from app.probe import probe_all

    # 测试 SSH 服务监听在 ssh_server["port"]：探活应通
    asyncio.run(probe_all())
    row = get_conn().execute(
        "SELECT probe_ok, last_probe_at FROM hosts WHERE id = ?", (host_id,)
    ).fetchone()
    assert row["probe_ok"] == 1 and row["last_probe_at"]

    # 一台端口不通的主机：探活失败 → 状态 offline，并写 host_down 审计
    resp = client.post(
        "/api/admin/hosts",
        json={"name": "deadhost", "ip": "127.0.0.1", "ssh_port": 1},
        headers=auth,
    )
    dead_id = resp.json()["id"]
    asyncio.run(probe_all())

    hosts = client.get("/api/hosts", headers=auth).json()
    dead = next(h for h in hosts if h["id"] == dead_id)
    assert dead["status"] == "offline"
    assert dead["probe_ok"] is False
    assert dead["probe_error"]

    audit = client.get("/api/admin/audit?action=host_down&limit=50", headers=auth).json()
    assert any(a["host_id"] == dead_id for a in audit)

    client.delete("/api/admin/hosts/%d" % dead_id, headers=auth)
