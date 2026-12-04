"""模型聚合：init_db 通过本模块导入全部表定义。"""
from app.modules.asset.models import Device, DeviceGroup, DiscoveryRecord  # noqa: F401
from app.modules.cred.models import Credential  # noqa: F401
from app.modules.template.models import Template, TemplateVar, TemplateCategory  # noqa: F401
from app.modules.deploy.models import Job, JobItem, JobLog, Snapshot, ChangeSet  # noqa: F401
from app.modules.inspect.models import InspectItem, InspectTpl, InspectRun, InspectResult  # noqa: F401
from app.modules.audit.models import SysUser, Role, AuditLog  # noqa: F401
from app.modules.ztp.models import ZtpRule, ZtpBootstrap  # noqa: F401
from app.modules.notify.models import NotifyChannel  # noqa: F401
from app.modules.compliance.models import (  # noqa: F401
    ComplianceBaseline, ComplianceRule, ComplianceRun, ComplianceResult,
)
from app.modules.topo.models import TopoLink, TopoNodePos  # noqa: F401

__all__ = [
    "Device", "DeviceGroup", "DiscoveryRecord", "Credential", "Template", "TemplateVar", "TemplateCategory",
    "Job", "JobItem", "JobLog", "Snapshot", "ChangeSet",
    "InspectItem", "InspectTpl", "InspectRun", "InspectResult",
    "SysUser", "Role", "AuditLog", "ZtpRule", "ZtpBootstrap", "NotifyChannel",
    "ComplianceBaseline", "ComplianceRule", "ComplianceRun", "ComplianceResult",
    "TopoLink", "TopoNodePos",
]
