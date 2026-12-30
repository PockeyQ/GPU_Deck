"""文件管理：复用用户自己的 SSH 凭据走 SFTP。

权限策略：
  * 普通用户：自动识别其本人家目录（~）以及各挂载盘上的本人目录（如 /mnt/disk1/<user>、
    /mnt/disk2/<user>），严格限制只能访问自己的目录，越界返回 403。
  * 具有 root / sudo 权限的用户（自动通过目标主机 `id -u` / `id -Gn` / `sudo -n true` 检测）：
    解锁全盘目录浏览与切换（如从 /mnt/disk1 自由切到 /mnt/disk2、/home、/ 等），
    同时禁止删除系统关键根目录，并将所有 SFTP 异常规范映射为 404/403/400（避免 500）。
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
from ..db import get_conn
from ..deps import client_ip, get_current_user, log_audit, user_from_token
from ..session import open_user_session

router = APIRouter(prefix="/api/files", tags=["files"])

CHUNK = 1024 * 1024
PRIV_CACHE_TTL = 120.0
_PRIV_CACHE: dict[tuple[int, str], tuple[float, dict[str, Any]]] = {}

PROTECTED_DELETE_PATHS = frozenset({
    "/", "/home", "/mnt", "/data", "/etc", "/usr", "/var",
    "/bin", "/sbin", "/lib", "/lib64", "/boot", "/root",
    "/opt", "/proc", "/sys", "/dev", "/run", "/srv", "/tmp",
})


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
# SFTP 异常统一转换（杜绝未捕获 SFTP 异常变成 500 Internal Server Error）
# --------------------------------------------------------------------------- #
def _raise_sftp_http(exc: Exception, action: str = "操作", target: str = "") -> None:
    suffix = f"：{target}" if target else ""
    if isinstance(exc, (asyncssh.SFTPNoSuchFile, FileNotFoundError)):
        raise HTTPException(status_code=404, detail=f"路径或文件不存在{suffix}") from exc
    if isinstance(exc, (asyncssh.SFTPPermissionDenied, PermissionError)):
        raise HTTPException(
            status_code=403,
            detail=f"权限不足，无法{action}{suffix}（若该目录属于其他用户或 root，可在终端使用 sudo 操作）",
        ) from exc
    raise HTTPException(status_code=400, detail=f"{action}失败：{exc}") from exc


# --------------------------------------------------------------------------- #
# 会话、自动 root/sudo 检测与多盘目录上下文
# --------------------------------------------------------------------------- #
async def _open(host_id: int, user: dict[str, Any]):
    conn, host, cred = await open_user_session(host_id, user)
    try:
        sftp = await conn.start_sftp_client()
    except (OSError, asyncssh.Error) as exc:
        conn.close()
        raise HTTPException(status_code=502, detail="SFTP 启动失败：%s" % exc) from exc
    return conn, sftp, host, cred


def _inside(real: str, root: str) -> bool:
    root = root.rstrip("/") or "/"
    if root == "/":
        return real.startswith("/")
    return real == root or real.startswith(root + "/")


def _inside_any(real: str, roots: list[str]) -> bool:
    return any(_inside(real, r) for r in roots)


def _host_mount_hints(host_id: int, ssh_user: str) -> tuple[list[str], list[str]]:
    """从快照与存储扫描中读取该主机已知的挂载点与该用户的多盘目录提示。"""
    conn = get_conn()
    mount_bases: list[str] = []
    personal_hints: list[str] = []

    st_row = conn.execute(
        "SELECT data FROM storage_snapshots WHERE host_id = ?", (host_id,)
    ).fetchone()
    if st_row and st_row["data"]:
        try:
            st = json.loads(st_row["data"])
            for r in st.get("roots") or []:
                if isinstance(r, str) and r.startswith("/"):
                    mount_bases.append(r.rstrip("/") or "/")
            for d in st.get("dirs") or []:
                if d.get("user") == ssh_user and isinstance(d.get("path"), str):
                    personal_hints.append(d["path"].rstrip("/") or "/")
        except json.JSONDecodeError:
            pass

    sn_row = conn.execute(
        "SELECT data FROM snapshots WHERE host_id = ?", (host_id,)
    ).fetchone()
    if sn_row and sn_row["data"]:
        try:
            sn = json.loads(sn_row["data"])
            for dk in sn.get("disks") or []:
                m = dk.get("mount")
                if not isinstance(m, str) or not m.startswith("/"):
                    continue
                if m in ("/", "/boot", "/boot/efi") or m.startswith(("/snap", "/run", "/sys", "/proc")):
                    continue
                mount_bases.append(m.rstrip("/") or "/")
        except json.JSONDecodeError:
            pass

    return list(dict.fromkeys(mount_bases)), list(dict.fromkeys(personal_hints))


async def _probe_privilege(conn, host_id: int, ssh_user: str) -> dict[str, Any]:
    """自动检测目标主机上当前 SSH 账号是否具有 root 或 sudo 权限（带短时缓存）。"""
    key = (host_id, ssh_user)
    now = time.time()
    cached = _PRIV_CACHE.get(key)
    if cached and (now - cached[0]) < PRIV_CACHE_TTL:
        return cached[1]

    uid_val: Optional[int] = None
    groups: set[str] = set()
    nopass = False
    probe_cmd = (
        "printf 'UID=%s\\nGROUPS=%s\\nNOPASS=%s\\n' "
        "\"$(id -u 2>/dev/null)\" \"$(id -Gn 2>/dev/null)\" "
        "\"$(sudo -n true 2>/dev/null && echo 1 || echo 0)\""
    )
    try:
        res = await asyncio.wait_for(conn.run(probe_cmd, check=False), timeout=5)
        for ln in (res.stdout or "").splitlines():
            if ln.startswith("UID="):
                raw_u = ln[4:].strip()
                if raw_u.isdigit():
                    uid_val = int(raw_u)
            elif ln.startswith("GROUPS="):
                groups = {g.strip() for g in ln[7:].split() if g.strip()}
            elif ln.startswith("NOPASS="):
                nopass = ln[7:].strip() == "1"
    except Exception:                                         # noqa: BLE001
        pass

    is_uid_zero = (uid_val == 0)
    has_sudo = bool(groups & {"root", "sudo", "wheel", "admin"}) or nopass
    can_browse_root = is_uid_zero or has_sudo
    priv_mode = "root" if is_uid_zero else ("sudo" if has_sudo else "user")
    info = {
        "uid": uid_val,
        "can_browse_root": can_browse_root,
        "priv_mode": priv_mode,
    }
    _PRIV_CACHE[key] = (now, info)
    return info


async def _build_file_ctx(conn, sftp, host_id: int, cred: dict[str, Any]) -> dict[str, Any]:
    try:
        home = (await sftp.realpath(".")).rstrip("/") or "/"
    except (OSError, asyncssh.Error) as exc:
        _raise_sftp_http(exc, "定位家目录")

    ssh_user = cred["ssh_user"]
    priv = await _probe_privilege(conn, host_id, ssh_user)
    uid_val = priv["uid"]
    can_browse_root = priv["can_browse_root"]

    mount_bases, personal_hints = _host_mount_hints(host_id, ssh_user)

    # 发现用户本人在各挂载盘上的专属目录（如 /mnt/disk1/<user>、/mnt/disk2/<user>）
    personal_candidates: list[str] = []
    for p in personal_hints:
        personal_candidates.append(p)
    for base in mount_bases:
        if base != "/" and posixpath.basename(base) != ssh_user:
            personal_candidates.append(posixpath.join(base, ssh_user))

    personal_roots: list[str] = [home]
    seen_roots = {home}
    for cand in dict.fromkeys(personal_candidates):
        if cand in seen_roots:
            continue
        try:
            attrs = await sftp.stat(cand)
            if not stat.S_ISDIR(attrs.permissions or 0):
                continue
            # 普通用户仅放行真正属于自己的目录（uid 一致或由存储快照确认为本人目录且目录名匹配）
            if uid_val is not None and attrs.uid is not None and attrs.uid != uid_val:
                if cand not in personal_hints:
                    continue
            real_c = (await sftp.realpath(cand)).rstrip("/") or "/"
            if real_c not in seen_roots:
                seen_roots.add(real_c)
                personal_roots.append(real_c)
        except (OSError, asyncssh.Error):
            continue

    # 生成前端快捷切换目录列表
    quick_roots: list[dict[str, str]] = [{"label": "家目录 (~)", "path": "", "abs_path": home, "kind": "home"}]
    added_quick = {home}
    for pr in personal_roots:
        if pr in added_quick:
            continue
        added_quick.add(pr)
        quick_roots.append({"label": pr, "path": pr, "abs_path": pr, "kind": "personal"})

    if can_browse_root:
        root_mounts = ["/", "/home", "/mnt", *mount_bases]
        for m in dict.fromkeys(root_mounts):
            m_norm = m.rstrip("/") or "/"
            if m_norm in added_quick:
                continue
            try:
                attrs = await sftp.stat(m_norm)
                if not stat.S_ISDIR(attrs.permissions or 0):
                    continue
                added_quick.add(m_norm)
                label = "根目录 /" if m_norm == "/" else m_norm
                quick_roots.append({"label": label, "path": m_norm, "abs_path": m_norm, "kind": "mount"})
            except (OSError, asyncssh.Error):
                continue

    return {
        "home": home,
        "uid": uid_val,
        "can_browse_root": can_browse_root,
        "priv_mode": priv["priv_mode"],
        "personal_roots": personal_roots,
        "quick_roots": quick_roots,
    }


async def _resolve(
    sftp,
    path: str,
    ctx: dict[str, Any],
    must_exist: bool = True,
) -> tuple[str, str, Optional[Any]]:
    """解析路径（兼容家目录相对路径与绝对路径），按权限执行沙箱检查并验证存在性。

    返回 (home, real_path, stat_attrs_or_None)。
    """
    home = ctx["home"]
    can_root = ctx["can_browse_root"]
    personal_roots = ctx["personal_roots"]

    raw = (path or "").strip()
    if raw in ("", ".", "~", "~/"):
        candidate = home
    elif raw == "/":
        candidate = "/" if can_root else home
    elif raw.startswith("~/"):
        candidate = posixpath.normpath(posixpath.join(home, raw[2:]))
    elif raw.startswith("/"):
        candidate = posixpath.normpath(raw)
        if not can_root and not _inside_any(candidate, personal_roots):
            raise HTTPException(status_code=403, detail="只能访问自己的目录（无 root/sudo 权限）")
    else:
        candidate = posixpath.normpath(posixpath.join(home, raw))
        if not can_root and not _inside_any(candidate, personal_roots):
            raise HTTPException(status_code=403, detail="只能访问自己的家目录")

    if must_exist:
        try:
            real = (await sftp.realpath(candidate)).rstrip("/") or "/"
            attrs = await sftp.stat(real)
        except (OSError, asyncssh.Error) as exc:
            _raise_sftp_http(exc, "访问", raw or candidate)
        if not can_root and not _inside_any(real, personal_roots):
            raise HTTPException(status_code=403, detail="符号链接指向了允许目录之外")
        return home, real, attrs

    parent = posixpath.dirname(candidate) or ("/" if can_root else home)
    base = posixpath.basename(candidate)
    if not base or base in (".", ".."):
        raise HTTPException(status_code=400, detail="路径名不合法")
    try:
        real_parent = (await sftp.realpath(parent)).rstrip("/") or "/"
        p_attrs = await sftp.stat(real_parent)
    except (OSError, asyncssh.Error) as exc:
        _raise_sftp_http(exc, "访问父目录", parent)
    if not stat.S_ISDIR(p_attrs.permissions or 0):
        raise HTTPException(status_code=400, detail="父路径不是目录")
    if not can_root and not _inside_any(real_parent, personal_roots):
        raise HTTPException(status_code=403, detail="只能访问自己的目录")
    return home, posixpath.join(real_parent, base), None


def _rel(home: str, real: str) -> str:
    """在家目录内返回相对路径（兼容旧接口）；在家目录外返回绝对路径。"""
    home = home.rstrip("/") or "/"
    real = real.rstrip("/") or "/"
    if real == home:
        return ""
    if home != "/" and real.startswith(home + "/"):
        return real[len(home) + 1:]
    return real


def _entry(home: str, real_dir: str, name_obj) -> dict[str, Any]:
    attrs = name_obj.attrs
    mode = attrs.permissions or 0
    kind = "dir" if stat.S_ISDIR(mode) else ("link" if stat.S_ISLNK(mode) else "file")
    full = posixpath.join(real_dir, name_obj.filename)
    return {
        "name": name_obj.filename,
        "path": _rel(home, full),
        "abs_path": full,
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
    conn, sftp, host, cred = await _open(host_id, user)
    try:
        ctx = await _build_file_ctx(conn, sftp, host_id, cred)
        home, real, attrs = await _resolve(sftp, path, ctx, must_exist=True)
        if not stat.S_ISDIR(attrs.permissions or 0):
            raise HTTPException(status_code=400, detail="目标路径是一个文件，不是目录")
        try:
            raw_items = await sftp.readdir(real)
        except (OSError, asyncssh.Error) as exc:
            _raise_sftp_http(exc, "读取目录", real)

        entries = []
        for item in raw_items:
            if item.filename in (".", ".."):
                continue
            entries.append(_entry(home, real, item))
        entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
        return {
            "host_id": host_id,
            "path": _rel(home, real),
            "abs_path": real,
            "home": home,
            "can_browse_root": ctx["can_browse_root"],
            "priv_mode": ctx["priv_mode"],
            "personal_roots": ctx["personal_roots"],
            "quick_roots": ctx["quick_roots"],
            "entries": entries,
        }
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


async def _stream_dir_zip(sftp, base_dir: str, real: str) -> AsyncIterator[bytes]:
    writer = _BufferWriter()
    zf = zipfile.ZipFile(writer, "w", zipfile.ZIP_STORED, allowZip64=True)
    parent = posixpath.dirname(real.rstrip("/")) or "/"

    def arc(full: str) -> str:
        if parent == "/":
            return full.lstrip("/")
        return full[len(parent) + 1:] if full.startswith(parent + "/") else posixpath.basename(full)

    async def walk(remote_dir: str) -> AsyncIterator[tuple[str, str, Any]]:
        try:
            items = await sftp.readdir(remote_dir)
        except (OSError, asyncssh.Error):
            return
        for entry in items:
            if entry.filename in (".", ".."):
                continue
            full = posixpath.join(remote_dir, entry.filename)
            mode = entry.attrs.permissions or 0
            if stat.S_ISLNK(mode):
                continue                       # 不打包符号链接，避免循环或越界
            if stat.S_ISDIR(mode):
                async for item in walk(full):
                    yield item
            else:
                yield full, arc(full), entry.attrs

    try:
        async for full, arcname, _attrs in walk(real):
            try:
                async with sftp.open(full, "rb") as remote:
                    with zf.open(arcname, "w", force_zip64=True) as dest:
                        while True:
                            chunk = await remote.read(CHUNK)
                            if not chunk:
                                break
                            dest.write(chunk)
                            if writer.buf:
                                yield bytes(writer.buf)
                                writer.buf.clear()
            except (OSError, asyncssh.Error):
                continue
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
    conn, sftp, host, cred = await _open(host_id, user)
    try:
        ctx = await _build_file_ctx(conn, sftp, host_id, cred)
        home, real, attrs = await _resolve(sftp, path, ctx, must_exist=True)
    except Exception:
        conn.close()
        raise

    name = posixpath.basename(real.rstrip("/")) or "download"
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

    conn, sftp, host, cred = await _open(host_id, user)
    try:
        ctx = await _build_file_ctx(conn, sftp, host_id, cred)
        home, dest_dir, attrs = await _resolve(sftp, path, ctx, must_exist=True)
        if not stat.S_ISDIR(attrs.permissions or 0):
            raise HTTPException(status_code=400, detail="上传目标不是目录")
        target = posixpath.join(dest_dir, filename)
        if not ctx["can_browse_root"] and not _inside_any(target, ctx["personal_roots"]):
            raise HTTPException(status_code=403, detail="只能上传到自己的目录")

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
        except (OSError, asyncssh.Error) as exc:
            _raise_sftp_http(exc, "上传", target)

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
    conn, sftp, host, cred = await _open(host_id, user)
    try:
        ctx = await _build_file_ctx(conn, sftp, host_id, cred)
        home, real, attrs = await _resolve(sftp, path, ctx, must_exist=True)
        if stat.S_ISDIR(attrs.permissions or 0):
            raise HTTPException(status_code=400, detail="这是目录")
        if (attrs.size or 0) > settings.text_edit_max_bytes:
            raise HTTPException(
                status_code=413,
                detail="文件超过 %d 字节，请下载后编辑" % settings.text_edit_max_bytes,
            )
        try:
            async with sftp.open(real, "rb") as remote:
                raw = await remote.read(settings.text_edit_max_bytes + 1)
        except (OSError, asyncssh.Error) as exc:
            _raise_sftp_http(exc, "读取文件", real)
        if b"\x00" in raw:
            raise HTTPException(status_code=400, detail="看起来是二进制文件，不能在线编辑")
        return {
            "path": _rel(home, real),
            "abs_path": real,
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
    conn, sftp, host, cred = await _open(host_id, user)
    try:
        ctx = await _build_file_ctx(conn, sftp, host_id, cred)
        home, real, _ = await _resolve(sftp, body.path, ctx, must_exist=False)
        if not ctx["can_browse_root"] and not _inside_any(real, ctx["personal_roots"]):
            raise HTTPException(status_code=403, detail="只能写自己的目录")
        try:
            async with sftp.open(real, "wb") as remote:
                await remote.write(data)
        except (OSError, asyncssh.Error) as exc:
            _raise_sftp_http(exc, "写入文件", real)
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
    conn, sftp, host, cred = await _open(host_id, user)
    try:
        ctx = await _build_file_ctx(conn, sftp, host_id, cred)
        home, real, _ = await _resolve(sftp, body.path, ctx, must_exist=False)
        await sftp.mkdir(real)
        log_audit("file_mkdir", user, host_id, {"path": _rel(home, real)}, client_ip(request))
        return {"ok": True, "path": _rel(home, real)}
    except HTTPException:
        raise
    except (OSError, asyncssh.Error) as exc:
        _raise_sftp_http(exc, "创建目录", body.path)
    finally:
        conn.close()


@router.post("/{host_id}/rename")
async def rename(
    host_id: int, body: RenameBody, request: Request, user: dict = Depends(get_current_user)
):
    if "/" in body.new_name or body.new_name in (".", ".."):
        raise HTTPException(status_code=400, detail="新名称不能包含 /")
    conn, sftp, host, cred = await _open(host_id, user)
    try:
        ctx = await _build_file_ctx(conn, sftp, host_id, cred)
        home, real, _ = await _resolve(sftp, body.path, ctx, must_exist=True)
        target = posixpath.join(posixpath.dirname(real), body.new_name)
        if not ctx["can_browse_root"] and not _inside_any(target, ctx["personal_roots"]):
            raise HTTPException(status_code=403, detail="只能在自己的目录内操作")
        await sftp.rename(real, target)
        log_audit(
            "file_rename", user, host_id,
            {"from": _rel(home, real), "to": _rel(home, target)}, client_ip(request),
        )
        return {"ok": True, "path": _rel(home, target)}
    except HTTPException:
        raise
    except (OSError, asyncssh.Error) as exc:
        _raise_sftp_http(exc, "重命名", body.path)
    finally:
        conn.close()


@router.post("/{host_id}/delete")
async def delete(
    host_id: int, body: DeleteBody, request: Request, user: dict = Depends(get_current_user)
):
    raw_norm = posixpath.normpath(body.path.strip()) if body.path.strip().startswith("/") else ""
    if raw_norm in PROTECTED_DELETE_PATHS:
        raise HTTPException(status_code=400, detail="不能删除系统关键目录或个人根目录")
    conn, sftp, host, cred = await _open(host_id, user)
    try:
        ctx = await _build_file_ctx(conn, sftp, host_id, cred)
        home, real, _ = await _resolve(sftp, body.path, ctx, must_exist=True)
        norm_real = real.rstrip("/") or "/"
        if norm_real in PROTECTED_DELETE_PATHS or norm_real in ctx["personal_roots"]:
            raise HTTPException(status_code=400, detail="不能删除系统关键目录或个人根目录")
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
        _raise_sftp_http(exc, "删除", body.path)
    finally:
        conn.close()


@router.post("/{host_id}/chmod")
async def chmod(
    host_id: int, body: ChmodBody, request: Request, user: dict = Depends(get_current_user)
):
    conn, sftp, host, cred = await _open(host_id, user)
    try:
        ctx = await _build_file_ctx(conn, sftp, host_id, cred)
        home, real, _ = await _resolve(sftp, body.path, ctx, must_exist=True)
        mode = int(body.mode, 8)
        await sftp.chmod(real, mode)
        log_audit(
            "file_chmod", user, host_id,
            {"path": _rel(home, real), "mode": body.mode}, client_ip(request),
        )
        return {"ok": True}
    except HTTPException:
        raise
    except (OSError, asyncssh.Error) as exc:
        _raise_sftp_http(exc, "修改权限", body.path)
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 训练日志实时追踪（WebSocket tail -F）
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
        ctx = await _build_file_ctx(conn, sftp, host_id, cred)
        home, real, attrs = await _resolve(sftp, path, ctx, must_exist=True)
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
