"""资源管理：设备台账与分组。设备以管理 IP 为唯一键，标签用 JSON 数组存。"""
from __future__ import annotations

from sqlalchemy import JSON, String, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.db import Base
from app.common.mixins import IDMixin, TimeMixin, SoftDeleteMixin


class DeviceGroup(Base, IDMixin, TimeMixin):
    __tablename__ = "device_group"
    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    dimension: Mapped[str] = mapped_column(String(32), default="custom")  # room/biz/role/custom
    description: Mapped[str] = mapped_column(String(255), default="")


class Device(Base, IDMixin, TimeMixin, SoftDeleteMixin):
    __tablename__ = "device"
    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    mgmt_ip: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    oob_ip: Mapped[str] = mapped_column(String(64), default="")  # 带外地址
    vendor: Mapped[str] = mapped_column(String(32), default="huawei")  # huawei/h3c
    model: Mapped[str] = mapped_column(String(64), default="")
    version: Mapped[str] = mapped_column(String(64), default="")
    serial: Mapped[str] = mapped_column(String(64), default="", index=True)
    room: Mapped[str] = mapped_column(String(64), default="")
    rack: Mapped[str] = mapped_column(String(32), default="")
    u_position: Mapped[str] = mapped_column(String(16), default="")
    role: Mapped[str] = mapped_column(String(32), default="access")  # core/agg/access
    biz_system: Mapped[str] = mapped_column(String(64), default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)  # 标签数组，多维度
    group_ids: Mapped[list] = mapped_column(JSON, default=list)  # 分组 ID 数组
    owner: Mapped[str] = mapped_column(String(32), default="")
    credential_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    managed: Mapped[bool] = mapped_column(default=False)  # 是否已纳管
    online: Mapped[str] = mapped_column(String(16), default="unknown")  # online/offline/unknown
    note: Mapped[str] = mapped_column(Text, default="")
