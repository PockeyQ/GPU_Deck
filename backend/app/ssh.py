"""SSH 连接封装（采集 / 终端 / SFTP 共用）。

主机指纹策略：首次连接记录指纹（TOFU），之后每次连接都校验；
指纹变化直接拒绝连接，需要管理员在后台显式重置。
"""

from __future__ import annotations

from typing import Optional

import asyncssh

from .config import settings


class SSHError(Exception):
    """连接或认证失败。"""


class HostKeyMismatch(SSHError):
    """服务器指纹与记录不符。"""


def key_fingerprint(key) -> str:
    try:
        return key.get_fingerprint("sha256")
    except Exception:                                   # noqa: BLE001
        return "unknown"


def _client_key(secret: str):
    try:
        return asyncssh.import_private_key(secret)
    except Exception as exc:                            # noqa: BLE001
        raise SSHError("私钥格式无法解析：%s" % exc) from exc


async def open_connection(
    ip: str,
    port: int,
    username: str,
    auth_type: str,
    secret: str,
    known_fp: Optional[str] = None,
    timeout: Optional[int] = None,
):
    """建立 SSH 连接，返回 (conn, fingerprint)。

    调用方负责 conn.close()。
    """
    kwargs: dict = {
        "host": ip,
        "port": port,
        "username": username,
        "known_hosts": None,          # 指纹校验在连接后自己做（TOFU）
        "connect_timeout": timeout or settings.ssh_timeout,
        "login_timeout": timeout or settings.ssh_timeout,
        "keepalive_interval": 30,
        "keepalive_count_max": 3,
    }
    if auth_type == "password":
        kwargs["password"] = secret
        kwargs["client_keys"] = []
    else:
        kwargs["client_keys"] = [_client_key(secret)]

    try:
        conn = await asyncssh.connect(**kwargs)
    except (OSError, asyncssh.Error) as exc:
        raise SSHError(str(exc) or exc.__class__.__name__) from exc

    try:
        server_key = conn.get_server_host_key()
    except Exception:                                     # noqa: BLE001
        server_key = None
    fp = key_fingerprint(server_key) if server_key is not None else "unknown"
    if known_fp and fp != "unknown" and fp != known_fp:
        conn.close()
        raise HostKeyMismatch(
            "主机指纹与记录不符：记录 %s，实际 %s（可能重装过系统，或存在中间人）"
            % (known_fp, fp)
        )
    return conn, fp
