"""权限与审计：用户、角色、权限点、审计流水。角色三层 observer/operator/admin。"""
from __future__ import annotations

from sqlalchemy import JSON, String, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.db import Base
from app.common.mixins import IDMixin, TimeMixin


class SysUser(Base, IDMixin, TimeMixin):
    __tablename__ = "sys_user"
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), default="")
    display_name: Mapped[str] = mapped_column(String(64), default="")
    role: Mapped[str] = mapped_column(String(16), default="operator")  # observer/operator/admin
    groups: Mapped[list] = mapped_column(JSON, default=list)  # 授权分组 ID
    active: Mapped[bool] = mapped_column(default=True)
    last_login: Mapped[str] = mapped_column(String(32), default="")


class Role(Base, IDMixin, TimeMixin):
    __tablename__ = "role"
    name: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    perms: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str] = mapped_column(String(255), default="")


class AuditLog(Base, IDMixin, TimeMixin):
    __tablename__ = "audit_log"
    user: Mapped[str] = mapped_column(String(64), default="", index=True)
    action: Mapped[str] = mapped_column(String(64), default="", index=True)
    target: Mapped[str] = mapped_column(String(128), default="")
    detail: Mapped[Text] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    created: Mapped[str] = mapped_column(String(32), default="", index=True)
