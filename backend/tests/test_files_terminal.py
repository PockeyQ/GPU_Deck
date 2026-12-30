"""凭据、文件管理（SFTP）、Web 终端的端到端测试（连的是本地真 SSH 服务）。"""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from starlette.websockets import WebSocketDisconnect


@pytest.fixture(scope="session")
def cred(client, auth, ssh_server, host_id):
    resp = client.put(
        "/api/credentials/%d" % host_id,
        json={
            "ssh_user": ssh_server["user"],
            "auth_type": "password",
            "secret": ssh_server["password"],
        },
        headers=auth,
    )
    assert resp.status_code == 200, resp.text
    return True


def test_credential_crud_and_test(client, auth, host_id, cred, ssh_server):
    rows = client.get("/api/credentials", headers=auth).json()
    assert any(r["host_id"] == host_id and r["ssh_user"] == ssh_server["user"] for r in rows)

    ok = client.post("/api/credentials/%d/test" % host_id, headers=auth)
    assert ok.status_code == 200, ok.text
    assert ok.json()["ok"] is True
    assert ok.json()["remote_user"] == ssh_server["user"]

    # 进程视图现在能识别“我的进程”
    procs = client.get("/api/hosts/%d/processes?mine=true" % host_id, headers=auth).json()
    assert procs["processes"][0]["is_mine"] is True

    # 存一个坏密码 → 测试应报 502
    client.put(
        "/api/credentials/%d" % host_id,
        json={"ssh_user": ssh_server["user"], "auth_type": "password", "secret": "wrong"},
        headers=auth,
    )
    bad = client.post("/api/credentials/%d/test" % host_id, headers=auth)
    assert bad.status_code == 502

    # 换回正确密码
    client.put(
        "/api/credentials/%d" % host_id,
        json={"ssh_user": ssh_server["user"], "auth_type": "password",
              "secret": ssh_server["password"]},
        headers=auth,
    )


def test_files_list_read_write(client, auth, host_id, cred):
    listing = client.get("/api/files/%d/list" % host_id, headers=auth).json()
    names = [e["name"] for e in listing["entries"]]
    assert "hello.txt" in names
    assert "subdir" in names
    sub = next(e for e in listing["entries"] if e["name"] == "subdir")
    assert sub["type"] == "dir"

    read = client.get(
        "/api/files/%d/read" % host_id, params={"path": "hello.txt"}, headers=auth
    ).json()
    assert read["content"] == "hello world\n"

    w = client.put(
        "/api/files/%d/write" % host_id,
        json={"path": "notes.txt", "content": "你好\nline2\n"},
        headers=auth,
    )
    assert w.status_code == 200, w.text
    again = client.get(
        "/api/files/%d/read" % host_id, params={"path": "notes.txt"}, headers=auth
    ).json()
    assert again["content"] == "你好\nline2\n"


def test_files_mkdir_rename_chmod_delete(client, auth, host_id, cred):
    assert client.post(
        "/api/files/%d/mkdir" % host_id, json={"path": "newdir"}, headers=auth
    ).status_code == 200

    assert client.post(
        "/api/files/%d/rename" % host_id,
        json={"path": "notes.txt", "new_name": "renamed.txt"},
        headers=auth,
    ).status_code == 200

    assert client.post(
        "/api/files/%d/chmod" % host_id,
        json={"path": "renamed.txt", "mode": "600"},
        headers=auth,
    ).status_code == 200

    listing = client.get("/api/files/%d/list" % host_id, headers=auth).json()
    names = [e["name"] for e in listing["entries"]]
    assert "renamed.txt" in names and "notes.txt" not in names

    # 非递归删目录应被拒绝
    assert client.post(
        "/api/files/%d/delete" % host_id, json={"path": "newdir", "recursive": False},
        headers=auth,
    ).status_code == 400

    assert client.post(
        "/api/files/%d/delete" % host_id, json={"path": "renamed.txt"}, headers=auth
    ).status_code == 200
    assert client.post(
        "/api/files/%d/delete" % host_id, json={"path": "newdir", "recursive": True},
        headers=auth,
    ).status_code == 200
    # 不能删整个家目录
    assert client.post(
        "/api/files/%d/delete" % host_id, json={"path": "", "recursive": True}, headers=auth
    ).status_code == 400


def test_files_upload_and_download(client, auth, host_id, cred):
    payload = b"\x00\x01\x02binary-data" * 1000
    up = client.post(
        "/api/files/%d/upload" % host_id,
        data={"path": "subdir"},
        files={"file": ("upload.bin", io.BytesIO(payload), "application/octet-stream")},
        headers=auth,
    )
    assert up.status_code == 200, up.text
    assert up.json()["path"].endswith("subdir/upload.bin")

    dl = client.get(
        "/api/files/%d/download" % host_id,
        params={"path": "subdir/upload.bin"},
        headers=auth,
    )
    assert dl.status_code == 200
    assert dl.content == payload

    z = client.get(
        "/api/files/%d/download" % host_id, params={"path": "subdir"}, headers=auth
    )
    assert z.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(z.content))
    names = zf.namelist()
    assert any(n.endswith("nested.txt") for n in names)
    assert any(n.endswith("upload.bin") for n in names)
    assert zf.read([n for n in names if n.endswith("nested.txt")][0]) == b"nested\n"


def test_files_jail_blocks_escape(client, auth, host_id, cred):
    bad = client.get(
        "/api/files/%d/list" % host_id, params={"path": "../outside"}, headers=auth
    )
    assert bad.status_code == 403

    bad2 = client.get(
        "/api/files/%d/read" % host_id, params={"path": "../outside/secret.txt"}, headers=auth
    )
    assert bad2.status_code == 403

    bad3 = client.get(
        "/api/files/%d/download" % host_id,
        params={"path": "subdir/../../outside/secret.txt"},
        headers=auth,
    )
    assert bad3.status_code == 403

    bad4 = client.put(
        "/api/files/%d/write" % host_id,
        json={"path": "../outside/pwn.txt", "content": "x"},
        headers=auth,
    )
    assert bad4.status_code == 403

    # 不存在的路径必须返回 404 而非 500；传入文件路径必须返回 400 而非 500
    missing = client.get(
        "/api/files/%d/list" % host_id, params={"path": "nonexistent_dir_xyz"}, headers=auth
    )
    assert missing.status_code == 404
    not_dir = client.get(
        "/api/files/%d/list" % host_id, params={"path": "hello.txt"}, headers=auth
    )
    assert not_dir.status_code == 400


def test_files_root_privilege_can_switch_dirs(client, auth, host_id, cred, ssh_server):
    import time
    from app.routers import files as files_router

    key = (host_id, ssh_server["user"])
    old = files_router._PRIV_CACHE.get(key)
    try:
        # 模拟自动检测到该用户具备 sudo/root 权限
        files_router._PRIV_CACHE[key] = (
            time.time(),
            {"uid": 1000, "can_browse_root": True, "priv_mode": "sudo"},
        )
        outside_posix = "/" + ssh_server["outside"].as_posix().lstrip("/")
        res = client.get(
            "/api/files/%d/list" % host_id,
            params={"path": outside_posix},
            headers=auth,
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["can_browse_root"] is True
        assert body["priv_mode"] == "sudo"
        assert any(e["name"] == "secret.txt" for e in body["entries"])

        # 不能删除系统根目录
        del_root = client.post(
            "/api/files/%d/delete" % host_id,
            json={"path": "/", "recursive": True},
            headers=auth,
        )
        assert del_root.status_code == 400
    finally:
        if old is not None:
            files_router._PRIV_CACHE[key] = old
        else:
            files_router._PRIV_CACHE.pop(key, None)


def test_terminal_requires_token(client, host_id):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/terminal/%d?token=bad" % host_id) as ws:
            ws.receive_bytes()


def test_terminal_echo_and_resize(client, host_id, cred, admin_token):
    with client.websocket_connect(
        "/api/terminal/%d?token=%s&cols=80&rows=24" % (host_id, admin_token)
    ) as ws:
        welcome = ws.receive_bytes()
        assert b"welcome" in welcome

        ws.send_text("echo-test\n")
        assert b"echo-test" in ws.receive_bytes()

        ws.send_text(json.dumps({"type": "resize", "cols": 120, "rows": 40}))
        ws.send_text("after-resize")
        assert b"after-resize" in ws.receive_bytes()


def test_kill_own_process_and_batch_credentials(client, auth, host_id, cred, ssh_server):
    # 无效 PID 被拒绝
    assert client.post(
        "/api/hosts/%d/processes/1/kill" % host_id, json={"signal": "TERM"}, headers=auth
    ).status_code == 400

    # 正常发送 SIGTERM（经用户自己的 SSH 会话执行）
    resp = client.post(
        "/api/hosts/%d/processes/4242/kill" % host_id, json={"signal": "TERM"}, headers=auth
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True

    # 批量设置凭据
    batch = client.post(
        "/api/credentials/batch",
        json={
            "host_ids": [host_id],
            "ssh_user": ssh_server["user"],
            "auth_type": "password",
            "secret": ssh_server["password"],
        },
        headers=auth,
    )
    assert batch.status_code == 200, batch.text
    assert host_id in batch.json()["saved_host_ids"]
