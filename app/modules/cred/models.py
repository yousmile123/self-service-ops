"""凭证管理：口令密文入库，明文永不落库。"""
from __future__ import annotations

from sqlalchemy import String, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.common.db import Base
from app.common.mixins import IDMixin, TimeMixin


class Credential(Base, IDMixin, TimeMixin):
    __tablename__ = "credential"
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    password_enc: Mapped[str] = mapped_column(String(512), default="")  # AES-GCM 密文
    enable_enc: Mapped[str] = mapped_column(String(512), default="")  # 特权密码密文
    ssh_port: Mapped[int] = mapped_column(Integer, default=22)
    protocol_priority: Mapped[str] = mapped_column(String(32), default="cli")  # cli/netconf
    timeout: Mapped[int] = mapped_column(Integer, default=30)
    retries: Mapped[int] = mapped_column(Integer, default=2)
    note: Mapped[str] = mapped_column(String(255), default="")
