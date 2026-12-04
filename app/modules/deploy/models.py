"""批量下发（配置下发）：作业主表、子项、行级日志、配置快照、变更集。"""
from __future__ import annotations

from sqlalchemy import JSON, String, Integer, Text, BigInteger
from sqlalchemy.orm import Mapped, mapped_column

from app.common.db import Base
from app.common.mixins import IDMixin, TimeMixin


class Job(Base, IDMixin, TimeMixin):
    __tablename__ = "job"
    type: Mapped[str] = mapped_column(String(16), default="deploy")  # deploy/inspect/backup/ztp
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # pending/dryrun/confirmed/running/success/partial/failed/aborted
    template_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    template_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    operator: Mapped[str] = mapped_column(String(32), default="")
    device_count: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    concurrency: Mapped[int] = mapped_column(Integer, default=5)
    danger_enabled: Mapped[bool] = mapped_column(default=False)
    confirm_token: Mapped[str] = mapped_column(String(64), default="")
    confirm_expire_at: Mapped[str] = mapped_column(String(32), default="")  # 确认令牌过期时间
    mode: Mapped[str] = mapped_column(String(16), default="gray")  # gray/full
    variables: Mapped[dict] = mapped_column(JSON, default=dict)  # 本次变量快照
    summary: Mapped[dict] = mapped_column(JSON, default=dict)  # 变更摘要统计
    started_at: Mapped[str] = mapped_column(String(32), default="")
    finished_at: Mapped[str] = mapped_column(String(32), default="")


class JobItem(Base, IDMixin, TimeMixin):
    __tablename__ = "job_item"
    job_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    device_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    device_name: Mapped[str] = mapped_column(String(64), default="")
    mgmt_ip: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # pending/backup/dryrun/running/success/failed/rolling
    error: Mapped[str] = mapped_column(Text, default="")
    diff: Mapped[str] = mapped_column(Text, default="")  # 该设备的配置 diff
    commands: Mapped[list] = mapped_column(JSON, default=list)
    snapshot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class JobLog(Base, IDMixin):
    __tablename__ = "job_log"
    job_item_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    seq: Mapped[int] = mapped_column(BigInteger, default=0)  # 行序号，SSE 续推用
    direction: Mapped[str] = mapped_column(String(8), default="send")  # send/recv/info
    content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(32), default="")


class Snapshot(Base, IDMixin, TimeMixin):
    __tablename__ = "snapshot"
    device_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content: Mapped[str] = mapped_column(Text, default="")  # 全量配置文本
    file_path: Mapped[str] = mapped_column(String(255), default="")
    reason: Mapped[str] = mapped_column(String(32), default="manual")  # prechange/manual/daily
    checksum: Mapped[str] = mapped_column(String(64), default="")


class ChangeSet(Base, IDMixin, TimeMixin):
    __tablename__ = "change_set"
    device_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    from_snapshot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_snapshot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    added: Mapped[list] = mapped_column(JSON, default=list)
    removed: Mapped[list] = mapped_column(JSON, default=list)
    modified: Mapped[list] = mapped_column(JSON, default=list)
