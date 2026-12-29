"""Web 终端：浏览器 WebSocket ↔ 后端 ↔ SSH PTY（以用户自己的身份）。

协议：
  客户端 → 服务端：文本帧。普通文本即键盘输入；{"type":"resize","cols":N,"rows":M} 调整窗口。
  服务端 → 客户端：二进制帧（终端输出）；{"type":"error","message":...} 文本帧表示出错。
令牌走查询参数 ?token=（浏览器 WebSocket 无法带自定义头）。
"""

from __future__ import annotations

import asyncio
import json
import time

import asyncssh
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..collector import get_host
from ..deps import log_audit, user_from_token
from ..session import open_user_session

router = APIRouter(tags=["terminal"])

MAX_COLS = 500
MAX_ROWS = 200


@router.websocket("/api/terminal/{host_id}")
async def terminal(
    websocket: WebSocket,
    host_id: int,
    token: str = "",
    cols: int = 80,
    rows: int = 24,
):
    user = user_from_token(token)
    if user is None:
        await websocket.close(code=4401, reason="未登录")
        return

    host = get_host(host_id)
    if host is None:
        await websocket.close(code=4404, reason="主机不存在")
        return

    await websocket.accept()

    try:
        conn, host, cred = await open_user_session(host_id, user)
    except Exception as exc:                                  # noqa: BLE001
        await websocket.send_text(json.dumps({"type": "error", "message": str(exc)}))
        await websocket.close(code=1011)
        return

    cols = max(10, min(int(cols or 80), MAX_COLS))
    rows = max(5, min(int(rows or 24), MAX_ROWS))
    started = time.time()
    log_audit(
        "terminal_open", user, host_id,
        {"ssh_user": cred["ssh_user"], "ip": websocket.client.host if websocket.client else None},
    )

    try:
        process = await conn.create_process(
            term_type="xterm-256color",
            term_size=(cols, rows),
            encoding=None,                       # 二进制收发，避免编码问题
            stderr=asyncssh.STDOUT,
        )
    except Exception as exc:                                  # noqa: BLE001
        conn.close()
        await websocket.send_text(json.dumps({"type": "error", "message": "无法启动 shell：%s" % exc}))
        await websocket.close(code=1011)
        return

    async def pump_output() -> None:
        while True:
            data = await process.stdout.read(65536)
            if not data:
                break
            await websocket.send_bytes(data)

    async def pump_input() -> None:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            text = msg.get("text")
            if text is None:
                data = msg.get("bytes")
                if data:
                    process.stdin.write(data)
                continue
            if text.startswith("{"):
                try:
                    ctrl = json.loads(text)
                except json.JSONDecodeError:
                    process.stdin.write(text.encode("utf-8"))
                    continue
                if ctrl.get("type") == "resize":
                    c = max(10, min(int(ctrl.get("cols") or cols), MAX_COLS))
                    r = max(5, min(int(ctrl.get("rows") or rows), MAX_ROWS))
                    process.change_terminal_size(c, r)
                elif ctrl.get("type") == "input":
                    process.stdin.write((ctrl.get("data") or "").encode("utf-8"))
                continue
            process.stdin.write(text.encode("utf-8"))

    out_task = asyncio.create_task(pump_output())
    in_task = asyncio.create_task(pump_input())
    try:
        done, pending = await asyncio.wait(
            {out_task, in_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        for task in done:
            exc = task.exception()
            if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                try:
                    await websocket.send_text(
                        json.dumps({"type": "error", "message": str(exc)})
                    )
                except Exception:                             # noqa: BLE001
                    pass
    except WebSocketDisconnect:
        pass
    finally:
        for task in (out_task, in_task):
            if not task.done():
                task.cancel()
        try:
            process.close()
        except Exception:                                     # noqa: BLE001
            pass
        conn.close()
        log_audit(
            "terminal_close", user, host_id,
            {"seconds": round(time.time() - started, 1)},
        )
        try:
            await websocket.close()
        except Exception:                                     # noqa: BLE001
            pass
