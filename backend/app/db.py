"""SQLite 访问层。

所有指标、快照、用户、凭据、审计都放在一个库里：4~5 台机器 + 十几个人，
SQLite 完全够用，而且少一个要运维的组件。
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator

from .config import settings

_local = threading.local()

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    username             TEXT UNIQUE NOT NULL,
    password_hash        TEXT NOT NULL,
    is_admin             INTEGER NOT NULL DEFAULT 0,
    is_active            INTEGER NOT NULL DEFAULT 1,
    must_change_password INTEGER NOT NULL DEFAULT 0,
    note                 TEXT,
    created_at           REAL NOT NULL,
    last_login_at        REAL
);

CREATE TABLE IF NOT EXISTS hosts (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    name               TEXT NOT NULL,
    ip                 TEXT NOT NULL,
    ssh_port           INTEGER NOT NULL DEFAULT 22,
    collector_user     TEXT NOT NULL DEFAULT 'observer',
    collect_mode       TEXT NOT NULL DEFAULT 'ssh',   -- ssh | local
    host_key_fp        TEXT,                          -- 首次连接后固定的指纹
    enabled            INTEGER NOT NULL DEFAULT 1,
    status             TEXT NOT NULL DEFAULT 'unknown', -- online | offline | error | unknown
    last_seen_at       REAL,
    last_error         TEXT,
    probe_ok           INTEGER,                        -- 最近一次探活结果（NULL=还没探过）
    last_probe_at      REAL,
    probe_error        TEXT,
    gpu_count          INTEGER NOT NULL DEFAULT 0,
    expected_gpu_count INTEGER,
    note               TEXT,
    created_at         REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS credentials (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    host_id    INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    ssh_user   TEXT NOT NULL,
    auth_type  TEXT NOT NULL DEFAULT 'password',   -- password | key
    secret_enc BLOB NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(user_id, host_id)
);

-- 每台机器最新的一份完整快照（前端总览直接读它）
CREATE TABLE IF NOT EXISTS snapshots (
    host_id INTEGER PRIMARY KEY REFERENCES hosts(id) ON DELETE CASCADE,
    ts      REAL NOT NULL,
    data    TEXT NOT NULL
);

-- 每台机器最近一次的存储扫描结果（du 很贵，不进时序表）
CREATE TABLE IF NOT EXISTS storage_snapshots (
    host_id INTEGER PRIMARY KEY REFERENCES hosts(id) ON DELETE CASCADE,
    ts      REAL NOT NULL,
    data    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gpu_samples (
    host_id   INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    ts        REAL NOT NULL,
    gpu_index INTEGER NOT NULL,
    util      REAL,
    mem_used  REAL,
    mem_total REAL,
    temp      REAL,
    power     REAL,
    PRIMARY KEY (host_id, ts, gpu_index)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS host_samples (
    host_id      INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    ts           REAL NOT NULL,
    cpu          REAL,
    mem_used     REAL,
    mem_total    REAL,
    load1        REAL,
    load5        REAL,
    load15       REAL,
    disk_pct_max REAL,
    PRIMARY KEY (host_id, ts)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS disk_samples (
    host_id INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    ts      REAL NOT NULL,
    mount   TEXT NOT NULL,
    used    REAL,
    total   REAL,
    pct     REAL,
    PRIMARY KEY (host_id, ts, mount)
) WITHOUT ROWID;

-- 5 分钟粒度的降采样，用于 7d / 30d 曲线
CREATE TABLE IF NOT EXISTS gpu_rollup (
    host_id      INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    bucket_ts    REAL NOT NULL,
    gpu_index    INTEGER NOT NULL,
    util_avg     REAL,
    util_max     REAL,
    mem_used_avg REAL,
    temp_avg     REAL,
    temp_max     REAL,
    power_avg    REAL,
    PRIMARY KEY (host_id, bucket_ts, gpu_index)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS host_rollup (
    host_id       INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    bucket_ts     REAL NOT NULL,
    cpu_avg       REAL,
    mem_used_avg  REAL,
    load1_avg     REAL,
    disk_pct_max  REAL,
    PRIMARY KEY (host_id, bucket_ts)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS disk_rollup (
    host_id   INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    bucket_ts REAL NOT NULL,
    mount     TEXT NOT NULL,
    used_avg  REAL,
    total     REAL,
    pct_avg   REAL,
    PRIMARY KEY (host_id, bucket_ts, mount)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS audit (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       REAL NOT NULL,
    user_id  INTEGER,
    username TEXT,
    action   TEXT NOT NULL,
    host_id  INTEGER,
    detail   TEXT,
    ip       TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts DESC);

CREATE TABLE IF NOT EXISTS host_key_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    host_id     INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    ts          REAL NOT NULL,
    fingerprint TEXT NOT NULL,
    changed_by  TEXT
);

-- 未来/当前软预约日历（全员与 Agent 可读写）
CREATE TABLE IF NOT EXISTS gpu_reservations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    host_id      INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    gpu_indices  TEXT NOT NULL,                   -- JSON int array e.g. "[0,1]"
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    username     TEXT NOT NULL,
    title        TEXT NOT NULL,
    start_ts     REAL NOT NULL,
    end_ts       REAL NOT NULL,
    status       TEXT NOT NULL DEFAULT 'active',  -- active | completed | cancelled
    source       TEXT NOT NULL DEFAULT 'web',     -- web | agent
    agent_name   TEXT,
    tmux_session TEXT,
    note         TEXT,
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_res_window ON gpu_reservations(host_id, status, end_ts);

-- 按小时聚合的历史用卡记录（管理员算力周/月报与历史日历）
CREATE TABLE IF NOT EXISTS gpu_usage_hourly (
    bucket_hour  INTEGER NOT NULL,
    host_id      INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    gpu_index    INTEGER NOT NULL,
    gpu_model    TEXT NOT NULL DEFAULT '',
    username     TEXT NOT NULL,
    sample_count INTEGER NOT NULL DEFAULT 0,
    util_sum     REAL NOT NULL DEFAULT 0,
    vram_sum     REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (bucket_hour, host_id, gpu_index, username)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_usage_hour ON gpu_usage_hourly(bucket_hour);

-- 课题组公告与维护窗口（管理员发布，全员与 Agent 必达）
CREATE TABLE IF NOT EXISTS announcements (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT NOT NULL,
    content         TEXT NOT NULL DEFAULT '',
    level           TEXT NOT NULL DEFAULT 'info',  -- info | warning | maintenance
    target_host_ids TEXT NOT NULL DEFAULT '[]',    -- JSON host_id list; [] = 全集群
    start_ts        REAL,
    end_ts          REAL,
    pinned          INTEGER NOT NULL DEFAULT 1,
    is_active       INTEGER NOT NULL DEFAULT 1,
    created_by      TEXT NOT NULL,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL
);

-- 个人 Agent API Token (PAT)
CREATE TABLE IF NOT EXISTS api_tokens (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    token_prefix TEXT NOT NULL,
    token_hash   TEXT UNIQUE NOT NULL,
    scopes       TEXT NOT NULL DEFAULT 'read,reserve,exec',
    expires_at   REAL,
    last_used_at REAL,
    revoked      INTEGER NOT NULL DEFAULT 0,
    created_at   REAL NOT NULL
);

-- 个人自定义跨机 GPU 监控对比方案
CREATE TABLE IF NOT EXISTS compare_views (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    items      TEXT NOT NULL,                     -- JSON [{"host_id":2,"gpu_index":0}]
    metric     TEXT NOT NULL DEFAULT 'gpu_util',
    range      TEXT NOT NULL DEFAULT '6h',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""


def _new_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(settings.db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def get_conn() -> sqlite3.Connection:
    """每个线程一条连接（WAL 下读写可并发）。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _new_connection()
        _local.conn = conn
    return conn


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _migrate(conn: sqlite3.Connection) -> None:
    """给旧库补上后来加的列（SQLite 没有 ADD COLUMN IF NOT EXISTS）。"""
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "note" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN note TEXT")
    if "must_change_password" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0")

    host_cols = {row["name"] for row in conn.execute("PRAGMA table_info(hosts)").fetchall()}
    for name, decl in (
        ("probe_ok", "INTEGER"),
        ("last_probe_at", "REAL"),
        ("probe_error", "TEXT"),
        ("expected_gpu_count", "INTEGER"),
    ):
        if name not in host_cols:
            conn.execute("ALTER TABLE hosts ADD COLUMN %s %s" % (name, decl))


def init_db() -> None:
    conn = get_conn()
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()


def get_meta(key: str, default: str | None = None) -> str | None:
    row = get_conn().execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(key: str, value: str) -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
