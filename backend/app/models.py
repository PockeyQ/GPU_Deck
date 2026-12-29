"""请求/响应模型。"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

AuthType = Literal["password", "key"]
CollectMode = Literal["ssh", "local"]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: int
    username: str
    is_admin: bool
    is_active: bool
    must_change_password: bool = False
    note: Optional[str] = None
    created_at: float
    last_login_at: Optional[float] = None


class LoginResponse(BaseModel):
    token: str
    expires_in: int
    user: UserOut


class PasswordChange(BaseModel):
    old_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class HostCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    ip: str = Field(min_length=1, max_length=128)
    ssh_port: int = Field(default=22, ge=1, le=65535)
    collector_user: str = Field(default="observer", min_length=1, max_length=64)
    collect_mode: CollectMode = "ssh"
    expected_gpu_count: Optional[int] = Field(default=None, ge=0, le=64)
    note: Optional[str] = Field(default=None, max_length=256)


class HostUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=64)
    ip: Optional[str] = Field(default=None, min_length=1, max_length=128)
    ssh_port: Optional[int] = Field(default=None, ge=1, le=65535)
    collector_user: Optional[str] = Field(default=None, min_length=1, max_length=64)
    collect_mode: Optional[CollectMode] = None
    enabled: Optional[bool] = None
    expected_gpu_count: Optional[int] = Field(default=None, ge=0, le=64)
    note: Optional[str] = Field(default=None, max_length=256)


class HostAdminOut(BaseModel):
    id: int
    name: str
    ip: str
    ssh_port: int
    collector_user: str
    collect_mode: str
    host_key_fp: Optional[str] = None
    enabled: bool
    status: str
    last_seen_at: Optional[float] = None
    last_error: Optional[str] = None
    probe_ok: Optional[bool] = None
    last_probe_at: Optional[float] = None
    probe_error: Optional[str] = None
    gpu_count: int
    expected_gpu_count: Optional[int] = None
    note: Optional[str] = None
    created_at: float


class CredentialIn(BaseModel):
    ssh_user: str = Field(min_length=1, max_length=64)
    auth_type: AuthType = "password"
    secret: str = Field(min_length=1, max_length=16384)


class CredentialOut(BaseModel):
    host_id: int
    host_name: str
    ssh_user: str
    auth_type: str
    updated_at: float


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    password: str = Field(min_length=8, max_length=256)
    is_admin: bool = False
    must_change_password: bool = False
    note: Optional[str] = Field(default=None, max_length=256)


class UserUpdate(BaseModel):
    password: Optional[str] = Field(default=None, min_length=8, max_length=256)
    is_admin: Optional[bool] = None
    is_active: Optional[bool] = None
    must_change_password: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=256)


class AuditOut(BaseModel):
    id: int
    ts: float
    user_id: Optional[int] = None
    username: Optional[str] = None
    action: str
    host_id: Optional[int] = None
    detail: Optional[str] = None
    ip: Optional[str] = None
