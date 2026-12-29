#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GPU Deck 零依赖标准 MCP Server（JSON-RPC 2.0 over stdio）。

无需 pip install 任何第三方包！直接配进 Claude Code / Codex / Antigravity：
{
  "mcpServers": {
    "gpudeck": {
      "command": "python3",
      "args": ["/path/to/gpudeck_mcp.py"],
      "env": {
        "GPUDECK_URL": "{{GPUDECK_URL}}",
        "GPUDECK_TOKEN": "gp_pat_xxx"
      }
    }
  }
}
（也支持不填 GPUDECK_TOKEN，直接填 GPUDECK_USER + GPUDECK_PASSWORD 或在对话里调用 gpudeck_login 工具。）
"""

from __future__ import annotations

import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

_RAW_DEFAULT_URL = "{{GPUDECK_URL}}"
DEFAULT_URL = "https://localhost:8443" if "{{" in _RAW_DEFAULT_URL else _RAW_DEFAULT_URL
BASE_URL = os.environ.get("GPUDECK_URL", DEFAULT_URL).rstrip("/")
TOKEN = os.environ.get("GPUDECK_TOKEN", "")
VERIFY_SSL = os.environ.get("GPUDECK_VERIFY_SSL", "0") in {"1", "true", "yes"}

SERVER_INSTRUCTIONS = (
    "【实验室 GPU Deck 强制协议 - 严禁跳过】\n"
    "1. 任何查卡或跑实验前，必须先调用 gpudeck_brief 读取课题组公告与维护窗口，并清晰转述给用户；严禁向维护中的节点提交任务。\n"
    "2. 必须调用 gpudeck_recommend 或 gpudeck_calendar 避开已被他人预约的 GPU，严禁盲目抢卡。\n"
    "3. 在服务器上启动任何 GPU 任务前，必须先调用 gpudeck_reserve 在日历贴上用途与预计时长标签，获取 reservation_id。\n"
    "4. 使用 gpudeck_launch_tmux 携带 reservation_id 启动任务（后端强校验），并用 gpudeck_tmux_status / gpudeck_tail_log 排查报错；超预期时调用 gpudeck_heartbeat 续期。\n"
    "5. 任务正常结束、中途取消或报错退出后，必须立即调用 gpudeck_release 释放预约标签！"
)


def _ssl_ctx():
    if VERIFY_SSL:
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _api(path: str, method: str = "GET", body=None, params=None):
    global TOKEN
    if not TOKEN and os.environ.get("GPUDECK_USER") and os.environ.get("GPUDECK_PASSWORD"):
        res = _raw_req("/api/agent/login", "POST", {
            "username": os.environ["GPUDECK_USER"],
            "password": os.environ["GPUDECK_PASSWORD"],
        })
        TOKEN = res["token"]
    return _raw_req(path, method, body, params, TOKEN)


def _raw_req(path: str, method: str = "GET", body=None, params=None, token: str = ""):
    url = BASE_URL + path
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
        with urllib.request.urlopen(req, context=_ssl_ctx(), timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(raw).get("detail", raw)
        except Exception:
            detail = raw
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc


TOOLS = [
    {
        "name": "gpudeck_login",
        "description": "[第0步·认证] 使用用户提供的 GPU Deck 平台账号和密码登录（若已配置 GPUDECK_TOKEN 无需调用）。返回令牌与课题组最新公告，收到公告后必须转述给用户。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "username": {"type": "string"},
                "password": {"type": "string"},
            },
            "required": ["username", "password"],
        },
    },
    {
        "name": "gpudeck_brief",
        "description": "[必做第1步] 获取实验室 GPU 集群全景简报：课题组公告、维护窗口、全部空闲显卡推荐、未来预约日历与我的任务。每次查卡或跑实验前必须先调用并向用户转述公告。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "gpudeck_calendar",
        "description": "[必做第2步·可选] 查看未来 N 天的显卡预约日历与维护窗口，避免与他人预约撞车。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host_name": {"type": "string", "description": "可选限定节点名如 gpu-01"},
                "days_ahead": {"type": "integer", "default": 7},
            },
        },
    },
    {
        "name": "gpudeck_recommend",
        "description": "[必做第2步] 按卡数、最小显存、型号和预计时长智能推荐当前空闲、无日历冲突且非维护中的 GPU。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "count": {"type": "integer", "default": 1},
                "min_vram_gb": {"type": "number", "default": 0},
                "model": {"type": "string", "description": "型号关键词如 4090 / A100 / A6000"},
                "duration_hours": {"type": "number", "default": 4},
                "host_name": {"type": "string", "description": "可选限定节点名如 gpu-01"},
            },
        },
    },
    {
        "name": "gpudeck_reserve",
        "description": "[必做第3步·不可跳过] 在显卡日历上预约并贴上用途与预计时长标签。在集群上运行任何 GPU 任务前必须先调用此工具获取 reservation_id，严禁未预约直接跑卡。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host_name": {"type": "string", "description": "节点名称，如 gpu-01 / gpu-02"},
                "gpu_indices": {"type": "array", "items": {"type": "integer"}, "description": "卡号列表，如 [4, 5]"},
                "title": {"type": "string", "description": "实验/任务用途说明"},
                "duration_hours": {"type": "number", "default": 4, "description": "预计使用小时数"},
                "agent_name": {"type": "string", "default": "mcp-agent"},
                "tmux_session": {"type": "string"},
                "note": {"type": "string"},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["host_name", "gpu_indices", "title"],
        },
    },
    {
        "name": "gpudeck_launch_tmux",
        "description": "[必做第4步] 携带有效 reservation_id，在指定节点的 tmux 后台会话中自动注入 CUDA_VISIBLE_DEVICES 并启动训练命令（后端强校验预约与维护窗口）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host_name": {"type": "string"},
                "reservation_id": {"type": "integer"},
                "session_name": {"type": "string"},
                "command": {"type": "string"},
                "cwd": {"type": "string"},
            },
            "required": ["host_name", "reservation_id", "session_name", "command"],
        },
    },
    {
        "name": "gpudeck_tmux_status",
        "description": "检查指定节点的 tmux 会话存活列表并可选截取最近屏幕输出；若发现实验会话已退出，必须立刻调用 gpudeck_release 释放预约。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host_name": {"type": "string"},
                "session_name": {"type": "string", "description": "可选：查看指定会话是否存活并抓取输出"},
                "lines": {"type": "integer", "default": 40},
            },
            "required": ["host_name"],
        },
    },
    {
        "name": "gpudeck_tail_log",
        "description": "读取指定节点上自己家目录内训练日志文件的最后 N 行，便于诊断 OOM/报错/loss 进度。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host_name": {"type": "string"},
                "path": {"type": "string", "description": "相对家目录的路径"},
                "lines": {"type": "integer", "default": 100},
            },
            "required": ["host_name", "path"],
        },
    },
    {
        "name": "gpudeck_heartbeat",
        "description": "延长进行中的预约截止时间（实验耗时超预期时提前调用）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reservation_id": {"type": "integer"},
                "extend_hours": {"type": "number", "default": 2},
            },
            "required": ["reservation_id"],
        },
    },
    {
        "name": "gpudeck_release",
        "description": "[必做第5步·不可跳过] 实验正常结束、中止或报错退出后必须立刻调用此工具释放日历预约标签，让其他同学和 Agent 知道显卡已空闲。",
        "inputSchema": {
            "type": "object",
            "properties": {"reservation_id": {"type": "integer"}},
            "required": ["reservation_id"],
        },
    },
]


def _call_tool(name: str, args: dict):
    global TOKEN
    if name == "gpudeck_login":
        res = _raw_req("/api/agent/login", "POST", {
            "username": args["username"],
            "password": args["password"],
        })
        TOKEN = res["token"]
        return res
    if name == "gpudeck_brief":
        return _api("/api/agent/brief")
    if name == "gpudeck_calendar":
        return _api("/api/agent/calendar", params={
            "host_name": args.get("host_name", ""),
            "days_ahead": args.get("days_ahead", 7),
        })
    if name == "gpudeck_recommend":
        return _api("/api/agent/recommend", params={
            "count": args.get("count", 1),
            "min_vram_gb": args.get("min_vram_gb", 0),
            "model": args.get("model", ""),
            "duration_hours": args.get("duration_hours", 4),
            "host_name": args.get("host_name", ""),
        })
    if name == "gpudeck_reserve":
        return _api("/api/agent/reservations", "POST", {
            "host_name": args["host_name"],
            "gpu_indices": args["gpu_indices"],
            "title": args["title"],
            "duration_hours": args.get("duration_hours", 4),
            "agent_name": args.get("agent_name", "mcp-agent"),
            "tmux_session": args.get("tmux_session"),
            "note": args.get("note"),
            "force": bool(args.get("force", False)),
        })
    if name == "gpudeck_release":
        return _api(f"/api/agent/reservations/{int(args['reservation_id'])}/release", "POST")
    if name == "gpudeck_heartbeat":
        return _api(f"/api/agent/reservations/{int(args['reservation_id'])}/heartbeat", "POST", {
            "extend_hours": args.get("extend_hours", 2),
        })
    if name == "gpudeck_launch_tmux":
        return _api("/api/agent/tmux/launch", "POST", {
            "host_name": args["host_name"],
            "reservation_id": int(args["reservation_id"]),
            "session_name": args["session_name"],
            "command": args["command"],
            "cwd": args.get("cwd"),
        })
    if name == "gpudeck_tmux_status":
        return _api("/api/agent/tmux/status", params={
            "host_name": args["host_name"],
            "session_name": args.get("session_name", ""),
            "lines": args.get("lines", 40),
        })
    if name == "gpudeck_tail_log":
        return _api("/api/agent/logs/tail", params={
            "host_name": args["host_name"],
            "path": args["path"],
            "lines": args.get("lines", 100),
        })
    raise RuntimeError(f"Unknown tool: {name}")


def _send(obj: dict):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        mid = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {}

        if method == "initialize":
            _send({
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "gpudeck-mcp", "version": "3.1.0"},
                    "instructions": SERVER_INSTRUCTIONS,
                },
            })
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            tname = params.get("name", "")
            targs = params.get("arguments") or {}
            try:
                res = _call_tool(tname, targs)
                _send({
                    "jsonrpc": "2.0",
                    "id": mid,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                        "isError": False,
                    },
                })
            except Exception as exc:
                _send({
                    "jsonrpc": "2.0",
                    "id": mid,
                    "result": {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                })
        elif mid is not None:
            _send({
                "jsonrpc": "2.0",
                "id": mid,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            })


if __name__ == "__main__":
    main()
