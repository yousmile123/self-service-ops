"""快速开局（P1）：开局规则。"""
from __future__ import annotations

from sqlalchemy import String, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.db import Base
from app.common.mixins import IDMixin, TimeMixin


class ZtpRule(Base, IDMixin, TimeMixin):
    __tablename__ = "ztp_rule"
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    match_type: Mapped[str] = mapped_column(String(24), default="serial_prefix")  # serial/mac/port/rack
    match_value: Mapped[str] = mapped_column(String(128), default="")
    template_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    var_group: Mapped[str] = mapped_column(String(64), default="")
    priority: Mapped[int] = mapped_column(Integer, default=100)
    enabled: Mapped[bool] = mapped_column(default=True)


class ZtpBootstrap(Base, IDMixin, TimeMixin):
    """设备上电回连记录：一次引导一个令牌，凭令牌拉取渲染后的启动配置。"""

    __tablename__ = "ztp_bootstrap"
    token: Mapped[str] = mapped_column(String(64), nullable=False, index=True, unique=True)
    serial: Mapped[str] = mapped_column(String(64), default="")
    mac: Mapped[str] = mapped_column(String(64), default="")
    model: Mapped[str] = mapped_column(String(64), default="")
    rule_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rule_name: Mapped[str] = mapped_column(String(64), default="")
    template_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    var_group: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="matched")  # matched/pulled/unmatched
    client_ip: Mapped[str] = mapped_column(String(64), default="")
    pulled_at: Mapped[str] = mapped_column(String(32), default="")
    message: Mapped[str] = mapped_column(Text, default="")
