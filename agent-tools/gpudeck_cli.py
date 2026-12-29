#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GPU Deck Agent CLI —— 零第三方依赖单文件客户端（支持账密登录与个人 PAT）。

快速用法：
    # 1) 使用账号密码登录（令牌自动缓存到 ~/.gpudeck_session.json）
    python3 gpudeck_cli.py --url {{GPUDECK_URL}} login --user alice --password '...'

    # 2) 或直接通过环境变量传入个人 Agent Token（在网页「Agent 接入」页面生成）
    export GPUDECK_URL={{GPUDECK_URL}}
    export GPUDECK_TOKEN=gp_pat_xxx

    # 3) 跑任务强制标准协议：先看公告与空闲卡 -> 预约贴标签 -> tmux 启动 -> 巡检 -> 跑完释放
    python3 gpudeck_cli.py brief
    python3 gpudeck_cli.py calendar --days 7
    python3 gpudeck_cli.py recommend --count 2 --min-vram 20 --hours 8
    python3 gpudeck_cli.py reserve --host gpu-01 --gpus 0,1 --hours 8 --title "GRPO训练" --agent codex
    python3 gpudeck_cli.py tmux-launch --host gpu-01 --reservation 12 --session grpo --cwd ~/exp --cmd "python train.py"
    python3 gpudeck_cli.py tmux-status --host gpu-01 --session grpo
    python3 gpudeck_cli.py log-tail --host gpu-01 --path exp/train.log --lines 80
    python3 gpudeck_cli.py release --id 12
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

_RAW_DEFAULT_URL = "{{GPUDECK_URL}}"
DEFAULT_URL = "https://localhost:8443" if "{{" in _RAW_DEFAULT_URL else _RAW_DEFAULT_URL
SESSION_FILE = Path.home() / ".gpudeck_session.json"


def _load_session() -> dict:
    if SESSION_FILE.exists():
        try:
            return json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_session(url: str, token: str, username: str) -> None:
    SESSION_FILE.write_text(
        json.dumps({"url": url.rstrip("/"), "token": token, "username": username}, indent=2),
        encoding="utf-8",
    )
    try:
        os.chmod(SESSION_FILE, 0o600)
    except OSError:
        pass


def _ctx(insecure: bool):
    if insecure:
        c = ssl.create_default_context()
        c.check_hostname = False
        c.verify_mode = ssl.CERT_NONE
        return c
    return None


def _warn_announcements(payload: dict) -> None:
    anns = payload.get("active_announcements") or []
    if anns:
        sys.stderr.write(f"[GPU Deck 课题组公告 ({len(anns)} 条) — 请务必向用户转述]\n")
        for a in anns:
            lvl = a.get("level", "info").upper()
            targets = ",".join(a.get("target_host_names") or []) or "全集群"
            sys.stderr.write(f"  - [{lvl}][{targets}] {a.get('title','')}: {a.get('content','')}\n")


def request(base_url: str, path: str, method: str = "GET", token: str = "", body=None, params=None, insecure: bool = True):
    url = base_url.rstrip("/") + path
    if params:
        qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None and v != ""})
        if qs:
            url += "?" + qs
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, context=_ctx(insecure), timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(raw).get("detail", raw)
        except Exception:
            detail = raw
        sys.stderr.write(f"[HTTP {exc.code}] {detail}\n")
        sys.exit(2)
    except Exception as exc:
        sys.stderr.write(f"[ERROR] {exc}\n")
        sys.exit(1)


def main() -> int:
    sess = _load_session()
    ap = argparse.ArgumentParser(description="GPU Deck Coding Agent CLI")
    ap.add_argument("--url", default=os.environ.get("GPUDECK_URL") or sess.get("url") or DEFAULT_URL)
    ap.add_argument("--token", default=os.environ.get("GPUDECK_TOKEN") or sess.get("token") or "")
    ap.add_argument("--verify-ssl", action="store_true", help="校验证书（默认允许自签证书）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("login", help="使用平台账号密码登录并缓存令牌")
    p.add_argument("--user", required=True)
    p.add_argument("--password", required=True)

    sub.add_parser("brief", help="一跳获取公告、维护窗口、空闲卡、我的预约与在跑任务")
    sub.add_parser("announcements", help="查看课题组公告与维护窗口")
    sub.add_parser("jobs", help="查看我当前在跑的 GPU 任务与预约")

    p = sub.add_parser("calendar", help="查看未来预约日历与维护窗口")
    p.add_argument("--host", default="")
    p.add_argument("--days", type=int, default=7)

    p = sub.add_parser("recommend", help="智能推荐空闲且无预约冲突的 GPU")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--min-vram", type=float, default=0.0)
    p.add_argument("--model", default="")
    p.add_argument("--hours", type=float, default=4.0)
    p.add_argument("--host", default="")

    p = sub.add_parser("reserve", help="跑任务前在日历上预约贴标签（必做）")
    p.add_argument("--host", required=True, help="主机名，如 gpu-01")
    p.add_argument("--gpus", required=True, help="逗号分隔卡号，如 0,1")
    p.add_argument("--hours", type=float, default=4.0, help="预计使用小时数")
    p.add_argument("--title", required=True, help="实验/任务说明")
    p.add_argument("--agent", default="gpudeck-cli")
    p.add_argument("--tmux", default=None)
    p.add_argument("--note", default=None)
    p.add_argument("--force", action="store_true")

    p = sub.add_parser("heartbeat", help="延长预约时间")
    p.add_argument("--id", type=int, required=True)
    p.add_argument("--hours", type=float, default=2.0)

    p = sub.add_parser("release", help="任务结束后提前释放预约标签（必做）")
    p.add_argument("--id", type=int, required=True)

    p = sub.add_parser("tmux-launch", help="携带预约 ID 在指定主机 tmux 启动训练")
    p.add_argument("--host", required=True)
    p.add_argument("--reservation", type=int, required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--cmd", required=True)
    p.add_argument("--cwd", default=None)

    p = sub.add_parser("tmux-status", help="查看主机 tmux 会话列表并可选截屏")
    p.add_argument("--host", required=True)
    p.add_argument("--session", default="")
    p.add_argument("--lines", type=int, default=40)

    p = sub.add_parser("log-tail", help="拉取训练日志最后 N 行")
    p.add_argument("--host", required=True)
    p.add_argument("--path", required=True)
    p.add_argument("--lines", type=int, default=100)

    args = ap.parse_args()
    insecure = not args.verify_ssl

    if args.cmd == "login":
        res = request(
            args.url, "/api/agent/login", method="POST",
            body={"username": args.user, "password": args.password}, insecure=insecure,
        )
        _save_session(args.url, res["token"], res["username"])
        _warn_announcements(res)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    tok = args.token
    if not tok:
        sys.stderr.write("未登录：请先执行 login 或设置 GPUDECK_TOKEN 环境变量\n")
        return 1

    if args.cmd == "brief":
        out = request(args.url, "/api/agent/brief", token=tok, insecure=insecure)
        _warn_announcements(out)
    elif args.cmd == "announcements":
        out = request(args.url, "/api/agent/announcements", token=tok, insecure=insecure)
    elif args.cmd == "calendar":
        out = request(
            args.url, "/api/agent/calendar", token=tok, insecure=insecure,
            params={"host_name": args.host, "days_ahead": args.days},
        )
        _warn_announcements(out)
    elif args.cmd == "jobs":
        out = request(args.url, "/api/agent/my-jobs", token=tok, insecure=insecure)
        _warn_announcements(out)
    elif args.cmd == "recommend":
        out = request(
            args.url, "/api/agent/recommend", token=tok, insecure=insecure,
            params={
                "count": args.count, "min_vram_gb": args.min_vram,
                "model": args.model, "duration_hours": args.hours, "host_name": args.host,
            },
        )
        _warn_announcements(out)
    elif args.cmd == "reserve":
        gpus = [int(x.strip()) for x in args.gpus.split(",") if x.strip()]
        out = request(
            args.url, "/api/agent/reservations", method="POST", token=tok, insecure=insecure,
            body={
                "host_name": args.host, "gpu_indices": gpus, "duration_hours": args.hours,
                "title": args.title, "agent_name": args.agent, "tmux_session": args.tmux,
                "note": args.note, "force": args.force,
            },
        )
        _warn_announcements(out)
    elif args.cmd == "heartbeat":
        out = request(
            args.url, f"/api/agent/reservations/{args.id}/heartbeat", method="POST",
            token=tok, insecure=insecure, body={"extend_hours": args.hours},
        )
    elif args.cmd == "release":
        out = request(
            args.url, f"/api/agent/reservations/{args.id}/release", method="POST",
            token=tok, insecure=insecure,
        )
    elif args.cmd == "tmux-launch":
        out = request(
            args.url, "/api/agent/tmux/launch", method="POST", token=tok, insecure=insecure,
            body={
                "host_name": args.host, "reservation_id": args.reservation,
                "session_name": args.session, "command": args.cmd, "cwd": args.cwd,
            },
        )
    elif args.cmd == "tmux-status":
        out = request(
            args.url, "/api/agent/tmux/status", token=tok, insecure=insecure,
            params={"host_name": args.host, "session_name": args.session, "lines": args.lines},
        )
    elif args.cmd == "log-tail":
        out = request(
            args.url, "/api/agent/logs/tail", token=tok, insecure=insecure,
            params={"host_name": args.host, "path": args.path, "lines": args.lines},
        )
    else:
        return 1

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
