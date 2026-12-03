"""合规基线模型：基线定义、检查规则、比对批次、逐规则结果。

设计要点：
- 基线(baseline)与规则(rule)一对多，规则可独立启停，便于灰度上线新检查项。
- 比对结果(result)按「设备 × 规则」落行，保留命中行与修复建议，可直接驱动整改作业。
- 比对批次(run)复用 job / job_item，进度与日志走统一 SSE 总线。
"""
from __future__ import annotations

from sqlalchemy import JSON, String, Integer, Text, Boolean
from sqlalchemy.orm import Mapped, mapped_column

from app.common.db import Base
from app.common.mixins import IDMixin, TimeMixin


class ComplianceBaseline(Base, IDMixin, TimeMixin):
    __tablename__ = "compliance_baseline"

    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), default="hardening")  # hardening/equal-protection/custom
    vendor: Mapped[str] = mapped_column(String(32), default="huawei")  # huawei/h3c/all
    version: Mapped[str] = mapped_column(String(24), default="1.0")
    description: Mapped[str] = mapped_column(String(255), default="")
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)  # 内置基线不允许误删
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class ComplianceRule(Base, IDMixin, TimeMixin):
    __tablename__ = "compliance_rule"

    baseline_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    check_type: Mapped[str] = mapped_column(String(24), default="presence")
    # presence / absence / regex / version_min
    expect: Mapped[str] = mapped_column(Text, default="")  # 期望文本或正则
    severity: Mapped[str] = mapped_column(String(16), default="medium")  # high/medium/low
    fix_command: Mapped[str] = mapped_column(Text, default="")  # 整改命令（可多行）
    description: Mapped[str] = mapped_column(String(255), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class ComplianceRun(Base, IDMixin, TimeMixin):
    __tablename__ = "compliance_run"

    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    baseline_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    baseline_name: Mapped[str] = mapped_column(String(64), default="")
    scope: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    total: Mapped[int] = mapped_column(Integer, default=0)  # 设备数
    passed: Mapped[int] = mapped_column(Integer, default=0)  # 通过规则数
    failed: Mapped[int] = mapped_column(Integer, default=0)  # 不合规规则数
    unreachable: Mapped[int] = mapped_column(Integer, default=0)  # 不可达设备数
    score: Mapped[int] = mapped_column(Integer, default=0)  # 合规得分 0-100
    report_path: Mapped[str] = mapped_column(String(255), default="")


class ComplianceResult(Base, IDMixin, TimeMixin):
    __tablename__ = "compliance_result"

    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    device_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    device_name: Mapped[str] = mapped_column(String(64), default="")
    rule_id: Mapped[int] = mapped_column(Integer, default=0)
    rule_name: Mapped[str] = mapped_column(String(64), default="")
    severity: Mapped[str] = mapped_column(String(16), default="medium")
    state: Mapped[str] = mapped_column(String(16), default="pass")  # pass/fail/unreachable
    actual: Mapped[str] = mapped_column(String(255), default="")  # 命中/实测摘要
    message: Mapped[str] = mapped_column(Text, default="")
    fix_command: Mapped[str] = mapped_column(Text, default="")
    raw: Mapped[str] = mapped_column(Text, default="")  # 相关配置片段
