"""文件管理：复用用户自己的 SSH 凭据走 SFTP，严格限制在用户家目录内。

所有路径都相对家目录；解析后（含符号链接）必须仍在家目录内，否则 403。
"""

from __future__ import annotations

import asyncio
import json
import posixpath
import shlex
import stat
import time
import zipfile
from typing import Any, AsyncIterator, Optional
from urllib.parse import quote

import asyncssh
from fastapi import (
    APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile,
    WebSocket, WebSocketDisconnect,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..config import settings
from ..deps import client_ip, get_current_user, log_audit, user_from_token
from ..session import open_user_session

router = APIRouter(prefix="/api/files", tags=["files"])

CHUNK = 1024 * 1024


class MkdirBody(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class RenameBody(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    new_name: str = Field(min_length=1, max_length=255)


class DeleteBody(BaseModel):
    path: str = Field(default="", max_length=4096)   # 空路径=家目录，会被下面的守卫拒绝
    recursive: bool = False


class ChmodBody(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    mode: str = Field(min_length=3, max_length=4, pattern=r"^[0-7]{3,4}$")


class WriteBody(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    content: str


# --------------------------------------------------------------------------- #
# 会话与路径沙箱
# --------------------------------------------------------------------------- #
async def _open(host_id: int, user: dict[str, Any]):
    conn, host, cred = await open_user_session(host_id, user)
    try:
        sftp = await conn.start_sftp_client()
    except (OSError, asyncssh.Error) as exc:
        conn.close()
        raise HTTPException(status_code=502, detail="SFTP 启动失败：%s" % exc) from exc
    return conn, sftp, host


def _inside(real: str, home: str) -> bool:
    home = home.rstrip("/") or "/"
    if home == "/":
        return real.startswith("/")
    return real == home or real.startswith(home + "/")


async def _resolve(sftp, path: str, must_exist: bool = True) -> tuple[str, str]:
    """把用户给的相对路径解析成服务器绝对路径，并校验没逃出 home。

    返回 (home, real_path)。
    """
    home = await sftp.realpath(".")
    path = (path or "").strip()
    if path in ("", ".", "/", "~", "~/"):
        return home, home
    rel = path[2:] if path.startswith("~/") else path.lstrip("/")
    candidate = posixpath.normpath(posixpath.join(home, rel))
    if not _inside(candidate, home):
        raise HTTPException(status_code=403, detail="只能访问自己的家目录")

    if must_exist:
        try:
            real = await sftp.realpath(candidate)
        except (OSError, asyncssh.Error) as exc:
            raise HTTPException(status_code=404, detail="路径不存在：%s" % path) from exc
        if not _inside(real, home):
            raise HTTPException(status_code=403, detail="符号链接指向了家目录之外")
        return home, real

    parent = posixpath.dirname(candidate) or home
    base = posixpath.basename(candidate)
    try:
        real_parent = await sftp.realpath(parent)
    except (OSError, asyncssh.Error) as exc:
        raise HTTPException(status_code=404, detail="父目录不存在：%s" % parent) from exc
    if not _inside(real_parent, home):
        raise HTTPException(status_code=403, detail="只能访问自己的家目录")
    return home, posixpath.join(real_parent, base)


def _rel(home: str, real: str) -> str:
    home = home.rstrip("/") or "/"
    if real == home:
        return ""
    if home == "/":
        return real.lstrip("/")
    return real[len(home) + 1:] if real.startswith(home + "/") else real


def _entry(home: str, real_dir: str, name_obj) -> dict[str, Any]:
    attrs = name_obj.attrs
    mode = attrs.permissions or 0
    kind = "dir" if stat.S_ISDIR(mode) else ("link" if stat.S_ISLNK(mode) else "file")
    full = posixpath.join(real_dir, name_obj.filename)
    return {
        "name": name_obj.filename,
        "path": _rel(home, full),
        "type": kind,
        "size": attrs.size,
        "mtime": attrs.mtime,
        "mode": oct(mode & 0o7777).replace("0o", ""),
        "uid": attrs.uid,
        "gid": attrs.gid,
    }


async def _rmtree(sftp, path: str) -> None:
    attrs = await sftp.lstat(path)
    mode = attrs.permissions or 0
    if stat.S_ISDIR(mode):
        for entry in await sftp.readdir(path):
            if entry.filename in (".", ".."):
                continue
            await _rmtree(sftp, posixpath.join(path, entry.filename))
        await sftp.rmdir(path)
    else:
        await sftp.remove(path)


# --------------------------------------------------------------------------- #
# 目录列表
# --------------------------------------------------------------------------- #
@router.get("/{host_id}/list")
async def list_dir(
    host_id: int,
    path: str = Query(""),
    user: dict = Depends(get_current_user),
):
    conn, sftp, host = await _open(host_id, user)
    try:
        home, real = await _resolve(sftp, path)
        entries = []
        for item in await sftp.readdir(real):
            if item.filename in (".", ".."):
                continue
            entries.append(_entry(home, real, item))
        entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
        return {"host_id": host_id, "path": _rel(home, real), "home": home, "entries": entries}
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 下载
# --------------------------------------------------------------------------- #
async def _stream_file(sftp, real: str, filename: str) -> AsyncIterator[bytes]:
    try:
        async with sftp.open(real, "rb") as remote:
            while True:
                chunk = await remote.read(CHUNK)
                if not chunk:
                    break
                yield chunk
    finally:
        pass


class _BufferWriter:
    """给 zipfile 用的内存写入器，配合流式输出。"""

    def __init__(self) -> None:
        self.buf = bytearray()

    def write(self, data) -> int:
        self.buf += data
        return len(data)

    def flush(self) -> None:                                  # noqa: D401
        pass


async def _stream_dir_zip(sftp, home: str, real: str) -> AsyncIterator[bytes]:
    writer = _BufferWriter()
    zf = zipfile.ZipFile(writer, "w", zipfile.ZIP_STORED, allowZip64=True)

    async def walk(remote_dir: str) -> AsyncIterator[tuple[str, str, Any]]:
        for entry in await sftp.readdir(remote_dir):
            if entry.filename in (".", ".."):
                continue
            full = posixpath.join(remote_dir, entry.filename)
            mode = entry.attrs.permissions or 0
            if stat.S_ISLNK(mode):
                continue                       # 不打包符号链接，避免逃出 home
            if stat.S_ISDIR(mode):
                async for item in walk(full):
                    yield item
            else:
                yield full, _rel(home, full), entry.attrs

    try:
        async for full, arcname, _attrs in walk(real):
            with zf.open(arcname, "w", force_zip64=True) as dest:
                async with sftp.open(full, "rb") as remote:
                    while True:
                        chunk = await remote.read(CHUNK)
                        if not chunk:
                            break
                        dest.write(chunk)
                        if writer.buf:
                            yield bytes(writer.buf)
                            writer.buf.clear()
    finally:
        zf.close()
        if writer.buf:
            yield bytes(writer.buf)
            writer.buf.clear()


@router.get("/{host_id}/download")
async def download(
    host_id: int,
    path: str = Query(..., min_length=1),
    request: Request = None,
    user: dict = Depends(get_current_user),
):
    conn, sftp, host = await _open(host_id, user)
    home, real = await _resolve(sftp, path)
    attrs = await sftp.stat(real)
    name = posixpath.basename(real) or "download"
    is_dir = stat.S_ISDIR(attrs.permissions or 0)

    log_audit(
        "file_download", user, host_id,
        {"path": _rel(home, real), "dir": is_dir, "size": attrs.size},
        client_ip(request) if request else None,
    )

    if is_dir:
        filename = name + ".zip"
        stream = _stream_dir_zip(sftp, home, real)
    else:
        filename = name
        stream = _stream_file(sftp, real, name)

    async def body() -> AsyncIterator[bytes]:
        try:
            async for chunk in stream:
                yield chunk
        finally:
            conn.close()

    disposition = "attachment; filename*=UTF-8''%s" % quote(filename)
    return StreamingResponse(
        body(),
        media_type="application/zip" if is_dir else "application/octet-stream",
        headers={"Content-Disposition": disposition},
    )


# --------------------------------------------------------------------------- #
# 上传
# --------------------------------------------------------------------------- #
@router.post("/{host_id}/upload")
async def upload(
    host_id: int,
    request: Request,
    path: str = Form(""),
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
):
    filename = posixpath.basename((file.filename or "").replace("\\", "/"))
    if not filename or filename in (".", ".."):
        raise HTTPException(status_code=400, detail="文件名不合法")

    conn, sftp, host = await _open(host_id, user)
    try:
        home, dest_dir = await _resolve(sftp, path)
        target = posixpath.join(dest_dir, filename)
        if not _inside(target, home):
            raise HTTPException(status_code=403, detail="只能上传到自己的家目录")

        total = 0
        try:
            async with sftp.open(target, "wb") as remote:
                while True:
                    chunk = await file.read(CHUNK)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > settings.upload_max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail="文件超过上限 %d 字节" % settings.upload_max_bytes,
                        )
                    await remote.write(chunk)
        except HTTPException:
            try:
                await sftp.remove(target)
            except (OSError, asyncssh.Error):
                pass
            raise

        log_audit(
            "file_upload", user, host_id,
            {"path": _rel(home, target), "size": total}, client_ip(request),
        )
        return {"ok": True, "path": _rel(home, target), "size": total}
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 文本读写（小文件在线编辑）
# --------------------------------------------------------------------------- #
@router.get("/{host_id}/read")
async def read_text(
    host_id: int, path: str = Query(..., min_length=1), user: dict = Depends(get_current_user)
):
    conn, sftp, host = await _open(host_id, user)
    try:
        home, real = await _resolve(sftp, path)
        attrs = await sftp.stat(real)
        if stat.S_ISDIR(attrs.permissions or 0):
            raise HTTPException(status_code=400, detail="这是目录")
        if (attrs.size or 0) > settings.text_edit_max_bytes:
            raise HTTPException(
                status_code=413,
                detail="文件超过 %d 字节，请下载后编辑" % settings.text_edit_max_bytes,
            )
        async with sftp.open(real, "rb") as remote:
            raw = await remote.read(settings.text_edit_max_bytes + 1)
        if b"\x00" in raw:
            raise HTTPException(status_code=400, detail="看起来是二进制文件，不能在线编辑")
        return {
            "path": _rel(home, real),
            "size": attrs.size,
            "mtime": attrs.mtime,
            "content": raw.decode("utf-8", "replace"),
        }
    finally:
        conn.close()


@router.put("/{host_id}/write")
async def write_text(
    host_id: int,
    body: WriteBody,
    request: Request,
    user: dict = Depends(get_current_user),
):
    data = body.content.encode("utf-8")
    if len(data) > settings.text_edit_max_bytes:
        raise HTTPException(status_code=413, detail="内容超过上限")
    conn, sftp, host = await _open(host_id, user)
    try:
        home, real = await _resolve(sftp, body.path, must_exist=False)
        if not _inside(real, home):
            raise HTTPException(status_code=403, detail="只能写自己的家目录")
        async with sftp.open(real, "wb") as remote:
            await remote.write(data)
        log_audit(
            "file_write", user, host_id, {"path": _rel(home, real), "size": len(data)},
            client_ip(request),
        )
        return {"ok": True, "path": _rel(home, real), "size": len(data), "ts": time.time()}
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 目录 / 重命名 / 删除 / 权限
# --------------------------------------------------------------------------- #
@router.post("/{host_id}/mkdir")
async def make_dir(
    host_id: int, body: MkdirBody, request: Request, user: dict = Depends(get_current_user)
):
    conn, sftp, host = await _open(host_id, user)
    try:
        home, real = await _resolve(sftp, body.path, must_exist=False)
        await sftp.mkdir(real)
        log_audit("file_mkdir", user, host_id, {"path": _rel(home, real)}, client_ip(request))
        return {"ok": True, "path": _rel(home, real)}
    except (OSError, asyncssh.Error) as exc:
        raise HTTPException(status_code=400, detail="创建失败：%s" % exc) from exc
    finally:
        conn.close()


@router.post("/{host_id}/rename")
async def rename(
    host_id: int, body: RenameBody, request: Request, user: dict = Depends(get_current_user)
):
    if "/" in body.new_name or body.new_name in (".", ".."):
        raise HTTPException(status_code=400, detail="新名称不能包含 /")
    conn, sftp, host = await _open(host_id, user)
    try:
        home, real = await _resolve(sftp, body.path)
        target = posixpath.join(posixpath.dirname(real), body.new_name)
        if not _inside(target, home):
            raise HTTPException(status_code=403, detail="只能在自己的家目录内操作")
        await sftp.rename(real, target)
        log_audit(
            "file_rename", user, host_id,
            {"from": _rel(home, real), "to": _rel(home, target)}, client_ip(request),
        )
        return {"ok": True, "path": _rel(home, target)}
    except (OSError, asyncssh.Error) as exc:
        raise HTTPException(status_code=400, detail="重命名失败：%s" % exc) from exc
    finally:
        conn.close()


@router.post("/{host_id}/delete")
async def delete(
    host_id: int, body: DeleteBody, request: Request, user: dict = Depends(get_current_user)
):
    conn, sftp, host = await _open(host_id, user)
    try:
        home, real = await _resolve(sftp, body.path)
        if real == home:
            raise HTTPException(status_code=400, detail="不能删除整个家目录")
        attrs = await sftp.lstat(real)
        is_dir = stat.S_ISDIR(attrs.permissions or 0)
        if is_dir and not body.recursive:
            raise HTTPException(status_code=400, detail="删除目录需要勾选“递归”")
        if is_dir:
            await _rmtree(sftp, real)
        else:
            await sftp.remove(real)
        log_audit(
            "file_delete", user, host_id,
            {"path": _rel(home, real), "recursive": body.recursive}, client_ip(request),
        )
        return {"ok": True}
    except HTTPException:
        raise
    except (OSError, asyncssh.Error) as exc:
        raise HTTPException(status_code=400, detail="删除失败：%s" % exc) from exc
    finally:
        conn.close()


@router.post("/{host_id}/chmod")
async def chmod(
    host_id: int, body: ChmodBody, request: Request, user: dict = Depends(get_current_user)
):
    conn, sftp, host = await _open(host_id, user)
    try:
        home, real = await _resolve(sftp, body.path)
        mode = int(body.mode, 8)
        await sftp.chmod(real, mode)
        log_audit(
            "file_chmod", user, host_id,
            {"path": _rel(home, real), "mode": body.mode}, client_ip(request),
        )
        return {"ok": True}
    except (OSError, asyncssh.Error) as exc:
        raise HTTPException(status_code=400, detail="修改权限失败：%s" % exc) from exc
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 训练日志实时追踪（WebSocket tail -F，严格限制在用户家目录内）
# --------------------------------------------------------------------------- #
@router.websocket("/{host_id}/tail")
async def tail_log_ws(
    websocket: WebSocket,
    host_id: int,
    path: str = "",
    lines: int = 200,
    token: str = "",
):
    user = user_from_token(token)
    if user is None or user.get("must_change_password"):
        await websocket.close(code=4401, reason="未登录")
        return
    if not path.strip():
        await websocket.close(code=4400, reason="缺少文件路径")
        return

    await websocket.accept()
    lines = max(10, min(int(lines or 200), 1000))

    try:
        conn, host, cred = await open_user_session(host_id, user)
    except Exception as exc:                                  # noqa: BLE001
        await websocket.send_text(json.dumps({"type": "error", "message": str(exc)}))
        await websocket.close(code=1011)
        return

    proc = None
    try:
        sftp = await conn.start_sftp_client()
        home, real = await _resolve(sftp, path, must_exist=True)
        attrs = await sftp.stat(real)
        if stat.S_ISDIR(attrs.permissions or 0):
            raise HTTPException(status_code=400, detail="这是目录，无法追踪日志")

        await websocket.send_text(json.dumps({
            "type": "ready",
            "path": _rel(home, real),
            "size": attrs.size,
        }))
        log_audit("file_tail_open", user, host_id, {"path": _rel(home, real)})

        cmd = f"tail -n {lines} -F -- {shlex.quote(real)}"
        proc = await conn.create_process(cmd, encoding=None, stderr=asyncssh.STDOUT)

        async def pump_out():
            while True:
                chunk = await proc.stdout.read(32768)
                if not chunk:
                    break
                await websocket.send_text(json.dumps({
                    "type": "data",
                    "text": chunk.decode("utf-8", "replace"),
                }))

        async def watch_in():
            while True:
                msg = await websocket.receive()
                if msg.get("type") == "websocket.disconnect":
                    break

        t_out = asyncio.create_task(pump_out())
        t_in = asyncio.create_task(watch_in())
        _, pending = await asyncio.wait({t_out, t_in}, return_when=asyncio.FIRST_COMPLETED)
        for p in pending:
            p.cancel()
    except HTTPException as exc:
        try:
            await websocket.send_text(json.dumps({"type": "error", "message": exc.detail}))
        except Exception:                                     # noqa: BLE001
            pass
    except WebSocketDisconnect:
        pass
    except Exception as exc:                                  # noqa: BLE001
        try:
            await websocket.send_text(json.dumps({"type": "error", "message": str(exc)}))
        except Exception:                                     # noqa: BLE001
            pass
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.close()
            except Exception:                                 # noqa: BLE001
                pass
        conn.close()
        try:
            await websocket.close()
        except Exception:                                     # noqa: BLE001
            pass
