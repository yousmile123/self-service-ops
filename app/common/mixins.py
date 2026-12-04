"""模型公共字段：主键、创建/更新时间、软删除。

时间统一用 Python 侧本地时间写入（default=datetime.now）。
早期版本用 server_default=func.now()，SQLite 的 CURRENT_TIMESTAMP 是 UTC，
会让页面上的时间比本地早 8 小时；init_db 里有一次性的存量修正迁移。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, Boolean
from sqlalchemy.orm import Mapped, mapped_column


class IDMixin:
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)


class TimeMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now, nullable=False
    )


class SoftDeleteMixin:
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
