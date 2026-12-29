"""命令行工具：python -m app.cli <command>

    create-admin --username admin --password '...'
    add-host --name gpu-01 --ip 192.0.2.10 --port 22
    list-hosts
    collect --host 1 [--mode fast|storage]
    collect --all
    rollup
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

from . import security
from .collector import collect, collect_all
from .db import db, get_conn, init_db
from .rollup import run_rollup


def cmd_create_admin(args) -> int:
    init_db()
    with db() as conn:
        exists = conn.execute(
            "SELECT 1 FROM users WHERE username = ?", (args.username,)
        ).fetchone()
        if exists:
            print("用户已存在：%s" % args.username)
            return 1
        conn.execute(
            "INSERT INTO users(username, password_hash, is_admin, is_active, created_at) "
            "VALUES(?,?,?,1,?)",
            (args.username, security.hash_password(args.password),
             int(args.admin), time.time()),
        )
    print("已创建用户 %s（管理员=%s）" % (args.username, bool(args.admin)))
    return 0


def cmd_add_host(args) -> int:
    init_db()
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO hosts(name, ip, ssh_port, collector_user, collect_mode, enabled, "
            "                  status, gpu_count, note, created_at) "
            "VALUES(?,?,?,?,?,1,'unknown',0,?,?)",
            (args.name, args.ip, args.port, args.collector_user, args.mode, args.note,
             time.time()),
        )
    print("已添加主机 #%s %s (%s:%s, mode=%s)"
          % (cur.lastrowid, args.name, args.ip, args.port, args.mode))
    return 0


def cmd_list_hosts(args) -> int:
    init_db()
    rows = get_conn().execute(
        "SELECT id, name, ip, ssh_port, collector_user, collect_mode, status, gpu_count, "
        "       last_error FROM hosts ORDER BY id"
    ).fetchall()
    for r in rows:
        print("#%-3s %-10s %-15s:%-5s user=%-8s mode=%-5s status=%-8s gpus=%s%s"
              % (r["id"], r["name"], r["ip"], r["ssh_port"], r["collector_user"],
                 r["collect_mode"], r["status"], r["gpu_count"],
                 (" err=%s" % r["last_error"][:60]) if r["last_error"] else ""))
    return 0


def cmd_collect(args) -> int:
    init_db()
    if args.all:
        results = asyncio.run(collect_all(args.mode))
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0 if all(r["ok"] for r in results) else 1
    if args.host is None:
        print("需要 --host 或 --all")
        return 2
    try:
        payload = asyncio.run(collect(args.host, args.mode))
    except Exception as exc:                                   # noqa: BLE001
        print("采集失败：%s" % exc)
        return 1
    part = payload.get(args.mode) or {}
    print(json.dumps(part, ensure_ascii=False, indent=2)[:4000])
    return 0


def cmd_rollup(args) -> int:
    init_db()
    print(json.dumps(run_rollup(), ensure_ascii=False, indent=2))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("create-admin", help="创建用户/管理员")
    p.add_argument("--username", required=True)
    p.add_argument("--password", required=True)
    p.add_argument("--admin", action="store_true", default=False)
    p.set_defaults(func=cmd_create_admin)

    p = sub.add_parser("add-host", help="添加被管理的主机")
    p.add_argument("--name", required=True)
    p.add_argument("--ip", required=True)
    p.add_argument("--port", type=int, default=22)
    p.add_argument("--collector-user", default="observer")
    p.add_argument("--mode", choices=["ssh", "local"], default="ssh")
    p.add_argument("--note", default=None)
    p.set_defaults(func=cmd_add_host)

    p = sub.add_parser("list-hosts", help="列出主机")
    p.set_defaults(func=cmd_list_hosts)

    p = sub.add_parser("collect", help="立即采集一次")
    p.add_argument("--host", type=int, default=None)
    p.add_argument("--all", action="store_true")
    p.add_argument("--mode", choices=["fast", "storage"], default="fast")
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("rollup", help="手动跑一次降采样与清理")
    p.set_defaults(func=cmd_rollup)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
