"""FastAPI 入口。

uvicorn app.main:app --host 127.0.0.1 --port 8080
（生产环境由 nginx 反代 443 → 8080）
"""

from __future__ import annotations

import asyncio
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from . import security
from .collector import collect_loop
from .config import settings
from .db import db, get_conn, get_meta, init_db, set_meta
from .probe import probe_loop
from .rollup import rollup_loop
from .routers import (
    admin, agent, announcements, auth, calendar, compare, credentials, files, hosts, terminal, tmux,
)
from .seed import seed_hosts


def ensure_admin() -> None:
    """库里一个用户都没有时建一个管理员。密码来自环境变量或随机生成并打印。"""
    count = get_conn().execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
    if count > 0:
        return
    password = settings.admin_password or secrets.token_urlsafe(12)
    with db() as conn:
        conn.execute(
            "INSERT INTO users(username, password_hash, is_admin, is_active, note, created_at) "
            "VALUES(?,?,1,1,?,?)",
            (settings.admin_username, security.hash_password(password),
             settings.admin_note, time.time()),
        )
    print(
        "\n[初始化] 已创建首个管理员：%s / %s（备注：%s）\n"
        "        请登录后立刻修改密码（环境变量 GPUPANEL_ADMIN_PASSWORD 可指定初始密码）\n"
        % (settings.admin_username, password, settings.admin_note),
        flush=True,
    )


def check_master_key() -> None:
    fp = security.master_key_fingerprint()
    old = get_meta("master_key_fp")
    if old and old != fp:
        print(
            "[警告] master key 与建库时不一致：已保存的用户 SSH 凭据将无法解密。\n"
            "        如果换了 key，需要让用户重新填写凭据。",
            flush=True,
        )
    set_meta("master_key_fp", fp)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    check_master_key()
    ensure_admin()
    seeded = seed_hosts()
    if seeded:
        print("[初始化] 已写入 %d 台初始 GPU 服务器" % seeded, flush=True)

    stop = asyncio.Event()
    tasks = [
        asyncio.create_task(probe_loop(stop)),
        asyncio.create_task(collect_loop("fast", settings.collect_interval, stop)),
        asyncio.create_task(collect_loop("storage", settings.storage_interval, stop)),
        asyncio.create_task(rollup_loop(stop)),
    ]
    print(
        "[启动] 探活间隔 %ss，采集间隔 %ss，存储扫描间隔 %ss，采集私钥 %s"
        % (settings.probe_interval, settings.collect_interval, settings.storage_interval,
           "已就绪" if settings.collector_key_path.exists() else "缺失（采集会失败）"),
        flush=True,
    )
    try:
        yield
    finally:
        stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


STARTED_AT = time.time()

app = FastAPI(
    title="GPU 集群管理平台",
    version="3.0.0",
    lifespan=lifespan,
    docs_url="/api/docs" if settings.enable_docs else None,
    openapi_url="/api/openapi.json" if settings.enable_docs else None,
    redoc_url=None,
)

app.include_router(auth.router)
app.include_router(hosts.router)
app.include_router(credentials.router)
app.include_router(files.router)
app.include_router(terminal.router)
app.include_router(tmux.router)
app.include_router(calendar.router)
app.include_router(announcements.router)
app.include_router(agent.router)
app.include_router(compare.router)
app.include_router(admin.router)

AGENT_TOOLS_DIR = Path(__file__).resolve().parent.parent.parent / "agent-tools"
ALLOWED_AGENT_FILES = {"gpudeck_cli.py", "gpudeck_mcp.py", "SKILL.md"}


@app.get("/api/agent/download/{filename}")
def download_agent_tool(filename: str, request: Request):
    if filename not in ALLOWED_AGENT_FILES:
        raise HTTPException(status_code=404, detail="文件不存在")
    target = AGENT_TOOLS_DIR / filename
    if not target.is_file():
        raise HTTPException(status_code=404, detail="工具文件未部署")
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc or "localhost:8443").split(",")[0].strip()
    origin = f"{proto}://{host}".rstrip("/")
    text = target.read_text(encoding="utf-8").replace("{{GPUDECK_URL}}", origin)
    media = "text/markdown; charset=utf-8" if filename.endswith(".md") else "text/x-python; charset=utf-8"
    return Response(
        content=text.encode("utf-8"),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/health")
def health():
    return {"ok": True, "ts": time.time()}


@app.get("/robots.txt", include_in_schema=False)
def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /\n")


# --------------------------------------------------------------------------- #
# 前端静态资源（Vue 构建产物）+ SPA 回退
# --------------------------------------------------------------------------- #
DIST = settings.static_dir
if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(DIST / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def spa(full_path: str):
    if full_path.startswith("api/") or full_path == "api":
        raise HTTPException(status_code=404, detail="Not Found")
    if not (DIST / "index.html").is_file():
        return JSONResponse(
            {"message": "前端尚未构建：在 frontend/ 下执行 npm install && npm run build"},
            status_code=503,
        )
    if full_path:
        target = (DIST / full_path).resolve()
        root = DIST.resolve()
        if (root == target or root in target.parents) and target.is_file():
            return FileResponse(str(target))
    return FileResponse(str(DIST / "index.html"))
