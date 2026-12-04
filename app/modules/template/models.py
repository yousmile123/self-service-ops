"""模板与配置生成：模板=头部+变量定义(JSON Schema)+正文(Jinja2)，带版本号。"""
from __future__ import annotations

from sqlalchemy import JSON, String, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.db import Base
from app.common.mixins import IDMixin, TimeMixin


class Template(Base, IDMixin, TimeMixin):
    __tablename__ = "template"
    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # 模板分类：config=配置下发 / snmp=SNMP / ssh=远程登录 / import=导入模板 / export=导出模板
    category: Mapped[str] = mapped_column(String(16), default="config", index=True)
    builtin: Mapped[bool] = mapped_column(default=False)  # 内置模板（可删除，删除后不自动恢复）
    protected: Mapped[bool] = mapped_column(default=False)  # 演示模板：用于展示变量/模板写法，不可删除
    vendor: Mapped[str] = mapped_column(String(32), default="huawei")
    role: Mapped[str] = mapped_column(String(32), default="access")
    version: Mapped[int] = mapped_column(Integer, default=1)
    schema: Mapped[dict] = mapped_column(JSON, default=dict)  # JSON Schema 变量定义
    body: Mapped[str] = mapped_column(Text, default="")  # Jinja2 命令正文
    rollback_body: Mapped[str] = mapped_column(Text, default="")  # 结构化回滚命令
    description: Mapped[str] = mapped_column(String(255), default="")
    active: Mapped[bool] = mapped_column(default=True)


class TemplateCategory(Base, IDMixin, TimeMixin):
    """模板分组：key 为模板 category 字段的实际值，重命名只改 name，不影响归属。"""
    __tablename__ = "template_category"
    key: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(255), default="")
    builtin: Mapped[bool] = mapped_column(default=False)  # 内置分组可重命名，不可删除
    sort_order: Mapped[int] = mapped_column(Integer, default=100)


class TemplateVar(Base, IDMixin, TimeMixin):
    __tablename__ = "template_var"
    scope: Mapped[str] = mapped_column(String(16), default="global")  # global/group/device
    scope_id: Mapped[str] = mapped_column(String(64), default="")  # 分组ID或设备ID，""/0=全局
    key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    value: Mapped[str] = mapped_column(Text, default="")
