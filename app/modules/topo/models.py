"""拓扑模型：链路（LLDP 采集 + 手工）与节点坐标。

不改动现有设备表：坐标与链路独立成表，存量库可直接 create_all 建表。
"""
from __future__ import annotations

from sqlalchemy import String, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.db import Base
from app.common.mixins import IDMixin, TimeMixin, SoftDeleteMixin


class TopoLink(Base, IDMixin, TimeMixin, SoftDeleteMixin):
    __tablename__ = "topo_link"
    local_device_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    local_port: Mapped[str] = mapped_column(String(64), default="")
    peer_device_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    peer_port: Mapped[str] = mapped_column(String(64), default="")
    peer_name: Mapped[str] = mapped_column(String(64), default="")  # 未匹配到设备时保留原始邻居名
    peer_ip: Mapped[str] = mapped_column(String(64), default="")
    source: Mapped[str] = mapped_column(String(16), default="lldp")  # lldp / manual
    status: Mapped[str] = mapped_column(String(16), default="up")  # up / down / unknown
    note: Mapped[str] = mapped_column(Text, default="")


class TopoNodePos(Base, IDMixin, TimeMixin):
    __tablename__ = "topo_node_pos"
    device_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True, unique=True)
    x: Mapped[float] = mapped_column(default=0.0)
    y: Mapped[float] = mapped_column(default=0.0)
