"""资源管理：设备台账、分组与采集记录。

采集记录留存每次 SSH 采集的原始回显与解析结果，供平台内查看和下载到本地
（设备台账只保留最新一次的汇总字段，历史过程数据在这里）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, String, Integer, Text, DateTime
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
    vendor: Mapped[str] = mapped_column(String(32), default="huawei")  # huawei/h3c/自定义
    model: Mapped[str] = mapped_column(String(64), default="")
    version: Mapped[str] = mapped_column(String(64), default="")
    serial: Mapped[str] = mapped_column(String(64), default="", index=True)
    # 设备名来源：manual=人工填写（导入/新增占位） / collected=从设备采集到的真实 sysname
    # / mock=模拟驱动生成（演示用，不可信）。前端据此打角标，避免把模拟名当成真名。
    name_source: Mapped[str] = mapped_column(String(16), default="manual")
    # 资产属性：面向远程运维（不到现场），用资产编号 / 维保到期替代机房-机柜-U位
    asset_no: Mapped[str] = mapped_column(String(64), default="", index=True)  # 资产编号
    warranty_until: Mapped[str] = mapped_column(String(16), default="")  # 维保到期日 YYYY-MM-DD
    # 以下三个是历史现场字段：库中保留以兼容老数据，新界面不再展示与录入
    room: Mapped[str] = mapped_column(String(64), default="")
    rack: Mapped[str] = mapped_column(String(32), default="")
    u_position: Mapped[str] = mapped_column(String(16), default="")
    role: Mapped[str] = mapped_column(String(32), default="access")  # core/agg/access/security/自定义
    biz_system: Mapped[str] = mapped_column(String(64), default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)  # 标签数组，多维度
    group_ids: Mapped[list] = mapped_column(JSON, default=list)  # 分组 ID 数组
    owner: Mapped[str] = mapped_column(String(32), default="")
    credential_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    managed: Mapped[bool] = mapped_column(default=False)  # 是否已纳管
    online: Mapped[str] = mapped_column(String(16), default="unknown")  # online/offline/error/unknown
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 最近一次连接检测时间
    last_error: Mapped[str] = mapped_column(Text, default="")  # 最近一次连接失败原因（成功时清空）
    note: Mapped[str] = mapped_column(Text, default="")


class DiscoveryRecord(Base, IDMixin, TimeMixin):
    """一次采集的完整留痕：命中的命令、原始回显、解析结果、耗时与错误。

    台账 device 只保存最新汇总值；本表保留每次采集的过程数据，支持在线查看与下载。
    """
    __tablename__ = "discovery_record"
    device_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    device_name: Mapped[str] = mapped_column(String(64), default="")
    mgmt_ip: Mapped[str] = mapped_column(String(64), default="", index=True)
    vendor: Mapped[str] = mapped_column(String(32), default="")
    # online=采集成功 / error=连通但解析失败 / offline=连不上
    status: Mapped[str] = mapped_column(String(16), default="unknown", index=True)
    elapsed: Mapped[float] = mapped_column(default=0.0)  # 耗时（秒）
    trigger: Mapped[str] = mapped_column(String(16), default="manual")  # manual/batch/test
    operator: Mapped[str] = mapped_column(String(32), default="")
    parsed: Mapped[dict] = mapped_column(JSON, default=dict)  # {hostname,model,version,serial}
    raw_output: Mapped[str] = mapped_column(Text, default="")  # 原始回显（含命令分段）
    error: Mapped[str] = mapped_column(Text, default="")
