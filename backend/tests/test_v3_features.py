"""v3.0 全套新功能测试：双层日历、公告维护、Agent/PAT、硬件体检、磁盘治理、对比视图、首次改密、tmux、日志追踪、跨机开号校验。"""

from __future__ import annotations

import time


def test_announcements_and_maintenance(client, auth, host_id):
    now = time.time()
    created = client.post(
        "/api/admin/announcements",
        json={
            "title": "周末维护测试主机",
            "content": "升级驱动并清灰",
            "level": "maintenance",
            "target_host_ids": [host_id],
            "start_ts": now - 60,
            "end_ts": now + 7200,
        },
        headers=auth,
    )
    assert created.status_code == 200, created.text
    aid = created.json()["id"]
    assert created.json()["in_window"] is True

    active = client.get("/api/announcements", headers=auth).json()
    assert any(a["id"] == aid for a in active["items"])
    assert host_id in active["maintenance_host_ids"]

    # Agent 接口自动携带公告
    brief = client.get("/api/agent/brief", headers=auth).json()
    assert any(a["id"] == aid for a in brief["active_announcements"])
    assert host_id in brief["maintenance_host_ids"]

    # 删除维护公告恢复正常
    assert client.delete(f"/api/admin/announcements/{aid}", headers=auth).status_code == 200


def test_calendar_reservations_conflicts_and_admin_history(client, auth, host_id):
    # 确保至少有一次 fast 采集，写入 gpu_usage_hourly
    assert client.post(f"/api/admin/hosts/{host_id}/collect?mode=fast", headers=auth).status_code == 200

    # 创建预约
    r1 = client.post(
        "/api/calendar/reservations",
        json={"host_id": host_id, "gpu_indices": [1], "title": "测试训练", "duration_hours": 3},
        headers=auth,
    )
    assert r1.status_code == 200, r1.text
    rid = r1.json()["id"]

    # 同一时间同一卡未传 force -> 409 冲突
    dup = client.post(
        "/api/calendar/reservations",
        json={"host_id": host_id, "gpu_indices": [1], "title": "冲突任务", "duration_hours": 2},
        headers=auth,
    )
    assert dup.status_code == 409

    # 延期 & 释放
    upd = client.patch(f"/api/calendar/reservations/{rid}", json={"extend_hours": 1.5}, headers=auth)
    assert upd.status_code == 200
    assert client.post(f"/api/calendar/reservations/{rid}/release", headers=auth).status_code == 200

    # 管理员历史日历统计（验证自然日补齐与明细字段）
    hist = client.get("/api/calendar/history?days=7", headers=auth)
    assert hist.status_code == 200, hist.text
    body = hist.json()
    assert body["total_gpu_hours"] > 0
    assert len(body["daily"]) == 7
    assert body["first_record_date"] is not None
    assert len(body["hourly_detail"]) >= 1
    assert any(u["username"] == "alice" for u in body["users_rank"])

    hist14 = client.get("/api/calendar/history?days=14", headers=auth).json()
    assert len(hist14["daily"]) == 14

    today_str = body["range_end"]
    det = client.get(f"/api/calendar/history/detail?date={today_str}&username=alice", headers=auth)
    assert det.status_code == 200 and len(det.json()["items"]) >= 1


def test_agent_login_pat_recommend_and_reserve(client, auth, host_id):
    # Agent 账密登录
    lg = client.post("/api/agent/login", json={"username": "admin", "password": "admin-password-123"})
    assert lg.status_code == 200, lg.text
    assert lg.json()["token"]

    # 创建 PAT 并用 PAT 鉴权调用 brief / recommend / reserve / release
    tok_resp = client.post("/api/agent/tokens", json={"name": "codex-test", "expires_days": 30}, headers=auth)
    assert tok_resp.status_code == 200, tok_resp.text
    pat = tok_resp.json()["token"]
    tid = tok_resp.json()["id"]
    assert pat.startswith("gp_pat_")

    pat_hdr = {"Authorization": f"Bearer {pat}"}
    rec = client.get("/api/agent/recommend?count=1&duration_hours=2", headers=pat_hdr)
    assert rec.status_code == 200, rec.text
    assert len(rec.json()["recommendations"]) >= 1

    # 用 Agent 接口预约
    res = client.post(
        "/api/agent/reservations",
        json={"host_id": host_id, "gpu_indices": [1], "title": "Agent试验", "duration_hours": 2, "agent_name": "codex"},
        headers=pat_hdr,
    )
    assert res.status_code == 200, res.text
    rid = res.json()["id"]
    assert res.json()["source"] == "agent"

    # 心跳续期 + 释放
    assert client.post(f"/api/agent/reservations/{rid}/heartbeat", json={"extend_hours": 1}, headers=pat_hdr).status_code == 200
    assert client.post(f"/api/agent/reservations/{rid}/release", headers=pat_hdr).status_code == 200

    # 吊销 PAT 后失效
    assert client.delete(f"/api/agent/tokens/{tid}", headers=auth).status_code == 200
    assert client.get("/api/agent/brief", headers=pat_hdr).status_code == 401

    # 下载 Agent 工具脚本（含动态 URL 注入）
    dl = client.get("/api/agent/download/gpudeck_mcp.py", headers={"X-Forwarded-Proto": "https", "Host": "192.0.2.10:8443"})
    assert dl.status_code == 200 and b"gpudeck_brief" in dl.content and b"https://192.0.2.10:8443" in dl.content

    dl_skill = client.get("/api/agent/download/SKILL.md", headers={"X-Forwarded-Proto": "https", "Host": "192.0.2.10:8443"})
    assert dl_skill.status_code == 200 and b"https://192.0.2.10:8443" in dl_skill.content and b"{{GPUDECK_URL}}" not in dl_skill.content

    # 日历范围查询 + Agent 日历查询
    now = time.time()
    cal_q = client.get(f"/api/calendar/reservations?since_ts={int(now-3600)}&until_ts={int(now+86400*30)}&include_finished=true", headers=auth)
    assert cal_q.status_code == 200 and len(cal_q.json()["reservations"]) >= 1
    acal = client.get("/api/agent/calendar?days_ahead=7", headers=auth)
    assert acal.status_code == 200 and "reservations" in acal.json()

    # 维护窗口期间禁止 Agent 自动启动 tmux（409 强拦截）
    maint = client.post(
        "/api/admin/announcements",
        json={
            "title": "紧急维护测试",
            "content": "禁止自动启动",
            "level": "maintenance",
            "target_host_ids": [host_id],
            "start_ts": now - 60,
            "end_ts": now + 3600,
        },
        headers=auth,
    ).json()
    res2 = client.post(
        "/api/agent/reservations",
        json={"host_id": host_id, "gpu_indices": [1], "title": "维护期测试", "duration_hours": 1, "agent_name": "codex"},
        headers=auth,
    ).json()
    blocked = client.post(
        "/api/agent/tmux/launch",
        json={"host_id": host_id, "reservation_id": res2["id"], "session_name": "maint_test", "command": "echo hi"},
        headers=auth,
    )
    assert blocked.status_code == 409, blocked.text
    client.post(f"/api/agent/reservations/{res2['id']}/release", headers=auth)
    client.delete(f"/api/admin/announcements/{maint['id']}", headers=auth)


def test_health_report_storage_overview_and_compare(client, auth, host_id):
    # 设置 expected_gpu_count = 4（模拟只有 2 张卡的掉卡场景）
    assert client.patch(f"/api/admin/hosts/{host_id}", json={"expected_gpu_count": 4}, headers=auth).status_code == 200
    hr = client.get("/api/hosts/health-report", headers=auth)
    assert hr.status_code == 200
    hitem = next(h for h in hr.json()["hosts"] if h["host_id"] == host_id)
    assert any("掉卡" in i["msg"] for i in hitem["issues"])
    assert hitem["score"] < 100
    # 恢复 expected_gpu_count = 2
    assert client.patch(f"/api/admin/hosts/{host_id}", json={"expected_gpu_count": 2}, headers=auth).status_code == 200

    # 磁盘治理视图
    so = client.get("/api/hosts/storage-overview", headers=auth)
    assert so.status_code == 200
    assert len(so.json()["host_disks"]) >= 1

    # 自定义跨机监控对比视图
    cv = client.post(
        "/api/compare/views",
        json={"name": "对比实验A", "items": [{"host_id": host_id, "gpu_index": 0}], "metric": "gpu_util", "range": "6h"},
        headers=auth,
    )
    assert cv.status_code == 200, cv.text
    vid = cv.json()["id"]
    cs = client.post(
        "/api/compare/series",
        json={"items": [{"host_id": host_id, "gpu_index": 0}], "metric": "gpu_util", "range": "6h"},
        headers=auth,
    )
    assert cs.status_code == 200 and len(cs.json()["series"]) == 1
    assert client.delete(f"/api/compare/views/{vid}", headers=auth).status_code == 200


def test_force_password_change_and_os_user_validation(client, auth, host_id):
    # 创建一个首次登录必须改密的新用户
    u = client.post(
        "/api/admin/users",
        json={
            "username": "freshman1",
            "password": "init-password-1",
            "is_admin": False,
            "must_change_password": True,
        },
        headers=auth,
    )
    assert u.status_code == 200, u.text
    uid = u.json()["id"]
    assert u.json()["must_change_password"] is True

    # 登录后 /api/auth/me 允许读到 must_change_password=True，但业务接口被 403 拦截
    tok = client.post("/api/auth/login", json={"username": "freshman1", "password": "init-password-1"}).json()["token"]
    fhdr = {"Authorization": f"Bearer {tok}"}
    assert client.get("/api/auth/me", headers=fhdr).json()["must_change_password"] is True
    assert client.get("/api/hosts", headers=fhdr).status_code == 403

    # 改密码后立即放行
    assert client.post(
        "/api/auth/password",
        json={"old_password": "init-password-1", "new_password": "new-strong-password"},
        headers=fhdr,
    ).status_code == 200
    assert client.get("/api/hosts", headers=fhdr).status_code == 200

    # 普通用户无法访问管理员历史算力日历
    assert client.get("/api/calendar/history", headers=fhdr).status_code == 403
    assert client.delete(f"/api/admin/users/{uid}", headers=auth).status_code == 200

    # 跨机开号禁止创建保留用户名 root / observer
    bad_os = client.post(
        "/api/admin/os-users/provision",
        json={"host_ids": [host_id], "username": "root", "password": "password123"},
        headers=auth,
    )
    assert bad_os.status_code == 400
