"""登录、当前用户、改密码。"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, status

from .. import security
from ..db import db, get_conn
from ..deps import client_ip, get_current_user_allow_pw_reset, log_audit
from ..models import LoginRequest, LoginResponse, PasswordChange, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _user_out(row) -> UserOut:
    return UserOut(
        id=row["id"],
        username=row["username"],
        is_admin=bool(row["is_admin"]),
        is_active=bool(row["is_active"]),
        must_change_password=bool(row["must_change_password"]) if "must_change_password" in row.keys() else False,
        note=row["note"],
        created_at=row["created_at"],
        last_login_at=row["last_login_at"],
    )


@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, request: Request):
    ip = client_ip(request)
    throttle_key = "%s|%s" % (req.username, ip)
    if security.login_throttled(throttle_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="失败次数过多，请几分钟后再试",
        )

    row = get_conn().execute(
        "SELECT * FROM users WHERE username = ?", (req.username,)
    ).fetchone()
    if row is None or not row["is_active"] or not security.verify_password(
        req.password, row["password_hash"]
    ):
        security.record_login_failure(throttle_key)
        log_audit("login_failed", None, None, {"username": req.username}, ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误"
        )

    security.clear_login_failures(throttle_key)
    now = time.time()
    with db() as conn:
        conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now, row["id"]))
    user = dict(row)
    user["is_admin"] = bool(user["is_admin"])
    log_audit("login", user, None, None, ip)

    token = security.create_token(row["id"], row["username"], bool(row["is_admin"]))
    return LoginResponse(
        token=token,
        expires_in=security.settings.jwt_ttl_hours * 3600,
        user=_user_out(row),
    )


@router.get("/me", response_model=UserOut)
def me(user: dict = Depends(get_current_user_allow_pw_reset)):
    return _user_out(user)


@router.post("/password")
def change_password(
    req: PasswordChange, request: Request, user: dict = Depends(get_current_user_allow_pw_reset)
):
    row = get_conn().execute(
        "SELECT password_hash FROM users WHERE id = ?", (user["id"],)
    ).fetchone()
    if row is None or not security.verify_password(req.old_password, row["password_hash"]):
        raise HTTPException(status_code=400, detail="原密码不正确")
    with db() as conn:
        conn.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
            (security.hash_password(req.new_password), user["id"]),
        )
    log_audit("password_changed", user, None, None, client_ip(request))
    return {"ok": True}
