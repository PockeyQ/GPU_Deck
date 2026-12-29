"""公共依赖：当前登录用户、管理员校验、审计。"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import security
from .config import settings
from .db import db, get_conn

_bearer = HTTPBearer(auto_error=False)


def hash_api_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def client_ip(request: Request) -> str:
    if settings.trust_proxy:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
        real = request.headers.get("x-real-ip")
        if real:
            return real.strip()
    return request.client.host if request.client else "unknown"


def user_from_token(token: str | None) -> Optional[dict[str, Any]]:
    """校验 JWT 或个人 Agent PAT (gp_pat_...) 并返回用户行；无效或停用返回 None。"""
    if not token:
        return None
    user_id: Optional[int] = None
    token_scopes: Optional[set[str]] = None

    if token.startswith("gp_pat_"):
        h = hash_api_token(token)
        trow = get_conn().execute(
            "SELECT id, user_id, scopes, expires_at, revoked FROM api_tokens WHERE token_hash = ?",
            (h,),
        ).fetchone()
        if trow is None or trow["revoked"]:
            return None
        if trow["expires_at"] and trow["expires_at"] < time.time():
            return None
        user_id = int(trow["user_id"])
        token_scopes = {s.strip() for s in (trow["scopes"] or "").split(",") if s.strip()}
        try:
            with db() as conn:
                conn.execute("UPDATE api_tokens SET last_used_at = ? WHERE id = ?", (time.time(), trow["id"]))
        except Exception:                                     # noqa: BLE001
            pass
    else:
        payload = security.decode_token(token)
        if not payload:
            return None
        try:
            user_id = int(payload.get("sub", "0"))
        except (TypeError, ValueError):
            return None

    row = get_conn().execute(
        "SELECT id, username, is_admin, is_active, must_change_password, note, created_at, last_login_at "
        "FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if row is None or not row["is_active"]:
        return None
    user = dict(row)
    user["is_admin"] = bool(user["is_admin"])
    user["is_active"] = bool(user["is_active"])
    user["must_change_password"] = bool(user["must_change_password"])
    if token_scopes is not None:
        user["token_scopes"] = token_scopes
    return user


def get_current_user_allow_pw_reset(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict[str, Any]:
    token = creds.credentials if creds else None
    user = user_from_token(token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已过期或账号不可用",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_current_user(
    user: dict[str, Any] = Depends(get_current_user_allow_pw_reset),
) -> dict[str, Any]:
    if user.get("must_change_password"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="首次登录请先修改初始密码",
        )
    return user


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not user["is_admin"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要管理员权限")
    return user


def log_audit(
    action: str,
    user: Optional[dict[str, Any]] = None,
    host_id: Optional[int] = None,
    detail: Any = None,
    ip: Optional[str] = None,
) -> None:
    if detail is not None and not isinstance(detail, str):
        detail = json.dumps(detail, ensure_ascii=False)
    with db() as conn:
        conn.execute(
            "INSERT INTO audit(ts, user_id, username, action, host_id, detail, ip) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                time.time(),
                user["id"] if user else None,
                user["username"] if user else None,
                action,
                host_id,
                detail,
                ip,
            ),
        )
