"""批量巡检：巡检项原子化、巡检模板、巡检批次、结果四态。"""
from __future__ import annotations

from sqlalchemy import JSON, String, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.db import Base
from app.common.mixins import IDMixin, TimeMixin


class InspectItem(Base, IDMixin, TimeMixin):
    __tablename__ = "inspect_item"
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    vendor: Mapped[str] = mapped_column(String(32), default="huawei")
    category: Mapped[str] = mapped_column(String(32), default="health")  # health/compliance/interface
    cmds: Mapped[list] = mapped_column(JSON, default=list)  # 采集命令列表
    parse_rule: Mapped[dict] = mapped_column(JSON, default=dict)  # 解析规则
    judge_rule: Mapped[dict] = mapped_column(JSON, default=dict)  # 判定规则
    description: Mapped[str] = mapped_column(String(255), default="")


class InspectTpl(Base, IDMixin, TimeMixin):
    __tablename__ = "inspect_tpl"
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="access")
    item_ids: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str] = mapped_column(String(255), default="")


class InspectRun(Base, IDMixin, TimeMixin):
    __tablename__ = "inspect_run"
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tpl_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    scope: Mapped[dict] = mapped_column(JSON, default=dict)  # 巡检范围
    status: Mapped[str] = mapped_column(String(16), default="pending")
    total: Mapped[int] = mapped_column(Integer, default=0)
    normal: Mapped[int] = mapped_column(Integer, default=0)
    attention: Mapped[int] = mapped_column(Integer, default=0)
    abnormal: Mapped[int] = mapped_column(Integer, default=0)
    unreachable: Mapped[int] = mapped_column(Integer, default=0)
    report_path: Mapped[str] = mapped_column(String(255), default="")


class InspectResult(Base, IDMixin, TimeMixin):
    __tablename__ = "inspect_result"
    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    device_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    device_name: Mapped[str] = mapped_column(String(64), default="")
    item_id: Mapped[int] = mapped_column(Integer, default=0)
    item_name: Mapped[str] = mapped_column(String(64), default="")
    state: Mapped[str] = mapped_column(String(16), default="normal")  # normal/attention/abnormal/unreachable
    value: Mapped[str] = mapped_column(String(128), default="")
    raw: Mapped[str] = mapped_column(Text, default="")  # 原始回显摘要
    message: Mapped[str] = mapped_column(Text, default="")
    degraded: Mapped[bool] = mapped_column(default=False)  # 本次比上次劣化
