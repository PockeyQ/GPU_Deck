"""全局配置。全部来自环境变量，敏感项首次运行时生成并持久化到 data_dir。"""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet

BASE_DIR = Path(__file__).resolve().parent.parent          # backend/
PROJECT_DIR = BASE_DIR.parent                               # 仓库根目录


def _env_str(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def _env_int(key: str, default: int) -> int:
    raw = os.environ.get(key)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_path(key: str, default: Path) -> Path:
    raw = os.environ.get(key)
    return Path(raw).expanduser() if raw and raw.strip() else default


def _load_or_create(path: Path, generator) -> str:
    """读文件里的密钥；没有就生成一个并以 0600 写回。"""
    if path.exists():
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value
    value = generator()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return value


class Settings:
    def __init__(self) -> None:
        self.data_dir: Path = _env_path("GPUPANEL_DATA_DIR", PROJECT_DIR / "data")
        self.data_dir.mkdir(parents=True, exist_ok=True)

        self.db_path: Path = self.data_dir / "gpupanel.db"

        # ---- 敏感项：master key 用于加密用户 SSH 凭据，jwt secret 用于签发登录令牌 ----
        self.master_key: str = _env_str("GPUPANEL_MASTER_KEY") or _load_or_create(
            self.data_dir / "master.key",
            lambda: Fernet.generate_key().decode("ascii"),
        )
        self.jwt_secret: str = _env_str("GPUPANEL_JWT_SECRET") or _load_or_create(
            self.data_dir / "jwt.secret",
            lambda: secrets.token_urlsafe(48),
        )
        self.jwt_ttl_hours: int = _env_int("GPUPANEL_JWT_TTL_HOURS", 12)

        # ---- 采集（observer 只读账号 + 平台私钥）----
        self.collector_user: str = _env_str("GPUPANEL_COLLECTOR_USER", "observer")
        self.collector_key_path: Path = _env_path(
            "GPUPANEL_COLLECTOR_KEY", self.data_dir / "collector_ed25519"
        )
        self.collect_cmd: str = _env_str(
            "GPUPANEL_COLLECT_CMD", "sudo -n /usr/local/bin/observer-collect"
        )
        # 快指标默认 60s 一次，存储扫描默认 6h 一次 —— 尽量不抢服务器资源
        self.collect_interval: int = max(15, _env_int("GPUPANEL_COLLECT_INTERVAL", 60))
        self.storage_interval: int = max(600, _env_int("GPUPANEL_STORAGE_INTERVAL", 21600))
        self.collect_timeout: int = _env_int("GPUPANEL_COLLECT_TIMEOUT", 45)
        self.storage_timeout: int = _env_int("GPUPANEL_STORAGE_TIMEOUT", 3900)
        self.ssh_timeout: int = _env_int("GPUPANEL_SSH_TIMEOUT", 10)

        # ---- 探活（纯 TCP 连 SSH 端口，比采集轻得多）----
        # 默认 60s 一次；想要 1 小时一次就设 GPUPANEL_PROBE_INTERVAL=3600
        self.probe_interval: int = max(10, _env_int("GPUPANEL_PROBE_INTERVAL", 60))
        self.probe_timeout: float = float(_env_int("GPUPANEL_PROBE_TIMEOUT", 3))

        # ---- 数据保留 ----
        self.raw_retention_days: int = _env_int("GPUPANEL_RAW_RETENTION_DAYS", 7)
        self.rollup_retention_days: int = _env_int("GPUPANEL_ROLLUP_RETENTION_DAYS", 180)
        self.rollup_bucket: int = _env_int("GPUPANEL_ROLLUP_BUCKET", 300)

        # ---- 首个管理员（仅在库中没有任何用户时生效；未设密码时启动自动生成随机密码）----
        self.admin_username: str = _env_str("GPUPANEL_ADMIN_USER", "admin")
        self.admin_password: str = _env_str("GPUPANEL_ADMIN_PASSWORD", "")
        self.admin_note: str = _env_str("GPUPANEL_ADMIN_NOTE", "初始系统管理员（自动创建）")

        # ---- 其它 ----
        self.static_dir: Path = _env_path("GPUPANEL_STATIC_DIR", PROJECT_DIR / "frontend" / "dist")
        self.upload_max_bytes: int = _env_int("GPUPANEL_UPLOAD_MAX_BYTES", 20 * 1024 * 1024 * 1024)
        self.text_edit_max_bytes: int = _env_int("GPUPANEL_TEXT_EDIT_MAX_BYTES", 2 * 1024 * 1024)
        self.login_max_failures: int = _env_int("GPUPANEL_LOGIN_MAX_FAILURES", 5)
        self.login_window_seconds: int = _env_int("GPUPANEL_LOGIN_WINDOW_SECONDS", 300)
        self.trust_proxy: bool = _env_str("GPUPANEL_TRUST_PROXY", "1") in {"1", "true", "yes"}
        self.enable_docs: bool = _env_str("GPUPANEL_ENABLE_DOCS", "0") in {"1", "true", "yes"}


settings = Settings()
