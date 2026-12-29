"""密码哈希、JWT、凭据加解密。"""

from __future__ import annotations

import hashlib
import time
from typing import Any

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from .config import settings

_fernet = Fernet(settings.master_key.encode("ascii") if isinstance(settings.master_key, str)
                 else settings.master_key)


def master_key_fingerprint() -> str:
    """用来发现“master key 换了导致旧凭据解不开”的情况。"""
    return hashlib.sha256(settings.master_key.encode("utf-8")).hexdigest()[:16]


# --------------------------------------------------------------------------- #
# 登录密码
# --------------------------------------------------------------------------- #
def hash_password(password: str) -> str:
    # bcrypt 只用前 72 字节，超长密码截断而不是报错
    raw = password.encode("utf-8")[:72]
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], password_hash.encode("ascii"))
    except (ValueError, TypeError):
        return False


# --------------------------------------------------------------------------- #
# JWT
# --------------------------------------------------------------------------- #
def create_token(user_id: int, username: str, is_admin: bool) -> str:
    now = int(time.time())
    payload = {
        "sub": str(user_id),
        "username": username,
        "admin": bool(is_admin),
        "iat": now,
        "exp": now + settings.jwt_ttl_hours * 3600,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


# --------------------------------------------------------------------------- #
# 用户 SSH 凭据加密
# --------------------------------------------------------------------------- #
def encrypt_secret(plain: str) -> bytes:
    return _fernet.encrypt(plain.encode("utf-8"))


def decrypt_secret(blob: bytes) -> str:
    try:
        return _fernet.decrypt(blob).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("凭据解密失败：master key 与入库时不一致") from exc


# --------------------------------------------------------------------------- #
# 登录限速（内存里，够用；重启清零）
# --------------------------------------------------------------------------- #
_failures: dict[str, list[float]] = {}


def login_throttled(key: str) -> bool:
    now = time.time()
    window = settings.login_window_seconds
    hits = [t for t in _failures.get(key, []) if now - t < window]
    _failures[key] = hits
    return len(hits) >= settings.login_max_failures


def record_login_failure(key: str) -> None:
    _failures.setdefault(key, []).append(time.time())


def clear_login_failures(key: str) -> None:
    _failures.pop(key, None)
