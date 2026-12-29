"""测试夹具：临时数据目录 + 一个跑在本地线程里的真 SSH 服务。

真 SSH 服务（asyncssh）让采集、凭据校验、SFTP、Web 终端这几条链路都能真跑一遍，
而不是靠 mock。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

TMP = Path(tempfile.mkdtemp(prefix="gpupanel-test-"))
SSH_PORT = 22831
SSH_USER = "alice"
SSH_PASS = "s3cret"

# 必须在导入 app 之前把环境变量摆好
os.environ["GPUPANEL_DATA_DIR"] = str(TMP / "data")
os.environ["GPUPANEL_ADMIN_USER"] = "admin"
os.environ["GPUPANEL_ADMIN_PASSWORD"] = "admin-password-123"
os.environ["GPUPANEL_COLLECT_INTERVAL"] = "3600"      # 测试里不要后台轮询
os.environ["GPUPANEL_STORAGE_INTERVAL"] = "7200"
os.environ["GPUPANEL_COLLECTOR_KEY"] = str(TMP / "collector_key")
os.environ["GPUPANEL_TRUST_PROXY"] = "0"

import asyncssh  # noqa: E402

FAKE_FAST = {
    "ts": 1_700_000_000.0,
    "host": "fake-gpu",
    "schema": 1,
    "uptime": 123456.7,
    "load": [1.5, 1.2, 0.9],
    "cpu": {"pct": 23.4, "cores": 64, "model": "Fake CPU"},
    "mem": {"total": 270_000_000_000, "used": 90_000_000_000, "avail": 180_000_000_000,
            "swap_total": 0, "swap_used": 0},
    "disks": [
        {"dev": "/dev/sda1", "mount": "/", "fstype": "ext4", "remote": False,
         "total": 1_000_000_000_000, "used": 400_000_000_000, "avail": 600_000_000_000,
         "pct": 40.0},
        {"dev": "/dev/sdb1", "mount": "/data", "fstype": "xfs", "remote": False,
         "total": 8_000_000_000_000, "used": 7_200_000_000_000, "avail": 800_000_000_000,
         "pct": 90.0},
    ],
    "gpus": [
        {"index": 0, "uuid": "GPU-0", "name": "Fake A100", "util": 87.0,
         "mem_used": 30_000_000_000, "mem_total": 42_000_000_000, "temp": 71.0,
         "power": 320.5, "power_limit": 400.0, "fan": 55.0},
        {"index": 1, "uuid": "GPU-1", "name": "Fake A100", "util": 3.0,
         "mem_used": 500_000_000, "mem_total": 42_000_000_000, "temp": 35.0,
         "power": 60.0, "power_limit": 400.0, "fan": 30.0},
    ],
    "gpu_procs": [
        {"pid": 4242, "gpu_index": 0, "gpu_uuid": "GPU-0", "mem": 30_000_000_000,
         "user": SSH_USER, "cmd": "python train.py", "rss": 12_000_000_000,
         "cwd": "/home/alice", "start_ts": 1_699_900_000.0, "etime": 100_000, "hidden": False},
    ],
    "sessions": [{"user": SSH_USER, "tty": "pts/0", "since": "2026-12-23 10:00", "from": "10.0.0.5"}],
    "errors": [],
}

FAKE_STORAGE = {
    "ts": 1_700_000_000.0,
    "schema": 1,
    "roots": ["/home"],
    "dirs": [
        {"path": "/home/alice", "user": "alice", "bytes": 500_000_000_000, "seconds": 12.3, "ok": True},
        {"path": "/home/bob", "user": "bob", "bytes": 100_000_000_000, "seconds": 4.1, "ok": True},
    ],
    "quota": [],
    "elapsed": 20.0,
    "errors": [],
}


class _Server(asyncssh.SSHServer):
    def begin_auth(self, username: str) -> bool:
        return True

    def password_auth_supported(self) -> bool:
        return True

    def validate_password(self, username: str, password: str) -> bool:
        return username == SSH_USER and password == SSH_PASS

    def public_key_auth_supported(self) -> bool:
        return True

    def validate_public_key(self, username: str, key) -> bool:       # noqa: ANN001
        return True

    def validate_client_key(self, username: str, key) -> bool:       # noqa: ANN001
        return True


async def _handle_process(process) -> None:                        # noqa: ANN001
    command = getattr(process, "command", None) or ""
    if "observer-collect" in command:
        payload = {"storage": FAKE_STORAGE} if "--storage" in command else {"fast": FAKE_FAST}
        process.stdout.write(json.dumps(payload).encode("utf-8"))
        process.exit(0)
        return
    if command:
        # exec 命令：id -un 返回当前测试用户名，其它命令直接成功退出
        out = (SSH_USER + "\n").encode() if command.strip() == "id -un" else b"ok\n"
        process.stdout.write(out)
        process.exit(0)
        return
    process.stdout.write(b"welcome\r\n")
    while True:
        try:
            data = await process.stdin.read(4096)
        except asyncssh.TerminalSizeChanged:
            continue                      # 终端 resize 会以异常形式打断 read
        if not data:
            break
        process.stdout.write(data)
    process.exit(0)


@pytest.fixture(scope="session")
def ssh_server():
    """真 SSH 服务：密码/密钥都能登，支持 exec（采集脚本）与 SFTP。"""
    home = TMP / "home"
    outside = TMP / "outside"
    home.mkdir(parents=True, exist_ok=True)
    outside.mkdir(parents=True, exist_ok=True)
    (home / "hello.txt").write_bytes(b"hello world\n")
    (home / "subdir").mkdir(exist_ok=True)
    (home / "subdir" / "nested.txt").write_bytes(b"nested\n")
    (outside / "secret.txt").write_bytes(b"TOP SECRET\n")

    # SFTP 的 home 取的是服务进程 cwd，所以整个测试进程切过去
    old_cwd = os.getcwd()
    os.chdir(home)

    ready = threading.Event()
    box: dict = {}

    def run() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def start() -> None:
            host_key = asyncssh.generate_private_key("ssh-ed25519")
            box["host_key"] = host_key
            box["acceptor"] = await asyncssh.create_server(
                _Server,
                "127.0.0.1",
                SSH_PORT,
                server_host_keys=[host_key],
                process_factory=_handle_process,
                sftp_factory=lambda chan: asyncssh.SFTPServer(chan),
                encoding=None,
            )
            ready.set()
            await asyncio.Event().wait()

        try:
            loop.run_until_complete(start())
        except Exception as exc:                                  # noqa: BLE001
            box["error"] = exc
            ready.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    ready.wait(15)
    if "error" in box:
        raise RuntimeError("测试 SSH 服务启动失败：%r" % box["error"])

    yield {
        "port": SSH_PORT,
        "home": home,
        "outside": outside,
        "user": SSH_USER,
        "password": SSH_PASS,
        "fingerprint": box["host_key"].get_fingerprint("sha256"),
    }

    os.chdir(old_cwd)


@pytest.fixture(scope="session")
def app_ready():
    from app.db import init_db
    from app.main import check_master_key, ensure_admin

    init_db()
    check_master_key()
    ensure_admin()

    # 采集用的私钥
    key_path = Path(os.environ["GPUPANEL_COLLECTOR_KEY"])
    key = asyncssh.generate_private_key("ssh-ed25519")
    key.write_private_key(str(key_path))
    return True


@pytest.fixture(scope="session")
def client(app_ready):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture(scope="session")
def admin_token(client):
    resp = client.post(
        "/api/auth/login", json={"username": "admin", "password": "admin-password-123"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


@pytest.fixture(scope="session")
def auth(admin_token):
    return {"Authorization": "Bearer %s" % admin_token}


@pytest.fixture(scope="session")
def host_id(client, auth, ssh_server):
    resp = client.post(
        "/api/admin/hosts",
        json={
            "name": "testhost",
            "ip": "127.0.0.1",
            "ssh_port": ssh_server["port"],
            "collector_user": ssh_server["user"],
            "collect_mode": "ssh",
        },
        headers=auth,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]
