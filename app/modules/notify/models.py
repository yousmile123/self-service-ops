"""通知与报表：通知渠道配置。"""
from __future__ import annotations

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.common.db import Base
from app.common.mixins import IDMixin, TimeMixin


class NotifyChannel(Base, IDMixin, TimeMixin):
    __tablename__ = "notify_channel"
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    type: Mapped[str] = mapped_column(String(24), default="wecom")  # wecom/dingtalk/email/webhook
    target: Mapped[str] = mapped_column(String(255), default="")  # webhook 地址或邮箱
    events: Mapped[list] = mapped_column(JSON, default=list)  # 订阅事件
    enabled: Mapped[bool] = mapped_column(default=True)
