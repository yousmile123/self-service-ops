"""模板中心 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, UploadFile, File
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.errors import ok
from app.common.auth import require_role
from app.modules.template import core, excel
from app.modules.template.models import Template
from app.modules.audit.core import write_audit

router = APIRouter(prefix="/api/templates", tags=["模板中心"])


class TplIn(BaseModel):
    name: str
    category: str = "config"
    vendor: str = "huawei"
    role: str = "access"
    schema: dict = {}
    body: str = ""
    rollback_body: str = ""
    description: str = ""
    active: bool = True


class VarIn(BaseModel):
    scope: str = "global"
    scope_id: str = ""
    key: str
    value: str = ""


class PreviewIn(BaseModel):
    variables: dict = {}


@router.get("")
def list_templates(category: str | None = None, db: Session = Depends(get_db),
                   _=Depends(require_role("observer"))):
    return ok(core.list_templates(db, category))


@router.get("/categories")
def list_categories(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    """模板分类清单（含各分类真实数量）。"""
    counts = dict(db.query(Template.category, func.count(Template.id)).group_by(Template.category).all())
    return ok([
        {"key": "config", "name": "配置下发", "desc": "带变量的结构化命令模板", "count": counts.get("config", 0)},
        {"key": "snmp", "name": "SNMP", "desc": "SNMP v2c/v3 采集与加固模板", "count": counts.get("snmp", 0)},
        {"key": "ssh", "name": "SSH 远程登录", "desc": "Stelnet/SSH 服务与用户配置", "count": counts.get("ssh", 0)},
        {"key": "import", "name": "导入模板", "desc": "Excel 导入格式说明与下载", "count": counts.get("import", 0)},
    ])


# ===== Excel 模板下载 / 上传解析 =====
@router.get("/download/device-import")
def download_device_import(with_example: bool = True, _=Depends(require_role("observer"))):
    """下载设备批量导入 Excel 模板（带表头、示例、数据字典）。"""
    content = excel.build_device_import_template(with_example=with_example)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="device-import-template.xlsx"'},
    )


@router.get("/download/config-checklist")
def download_config_checklist(category: str = "snmp", _=Depends(require_role("observer"))):
    """下载 SNMP/SSH 批量配置清单 Excel。"""
    content = excel.build_config_checklist_template(category)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{category}-checklist.xlsx"'},
    )


@router.get("/export")
def export_library(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    """导出整个模板库为 Excel。"""
    content = excel.build_template_library_export(core.list_templates(db))
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="template-library.xlsx"'},
    )


@router.post("/parse/device-import")
async def parse_device_import(file: UploadFile = File(...), _=Depends(require_role("operator"))):
    """解析设备导入 Excel，返回可导入数据与校验错误（不直接写库）。"""
    content = await file.read()
    rows, errors = excel.parse_device_excel(content)
    return ok({"rows": rows, "errors": errors, "valid": len(rows)})


@router.post("/parse/config-checklist")
async def parse_config_checklist(file: UploadFile = File(...), _=Depends(require_role("operator"))):
    """解析 SNMP/SSH 配置清单 Excel，返回逐行变量。"""
    content = await file.read()
    rows, errors = excel.parse_config_excel(content)
    return ok({"rows": rows, "errors": errors, "valid": len(rows)})


@router.post("")
def create_template(data: TplIn, db: Session = Depends(get_db), user=Depends(require_role("admin"))):
    t = core.create_template(db, data.model_dump())
    write_audit(db, user.username, "template.create", t.name)
    return ok({"id": t.id, "version": t.version}, "模板已创建")


@router.put("/{tid}")
def update_template(tid: int, data: TplIn, db: Session = Depends(get_db),
                    user=Depends(require_role("admin"))):
    t = core.update_template(db, tid, data.model_dump())
    write_audit(db, user.username, "template.update", t.name, f"版本 v{t.version}")
    return ok({"id": t.id, "version": t.version}, "模板已保存（版本递增）")


@router.post("/{tid}/preview")
def preview(tid: int, data: PreviewIn, db: Session = Depends(get_db),
            _=Depends(require_role("operator"))):
    return ok(core.preview(db, tid, data.variables))


@router.get("/vars")
def list_vars(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    return ok(core.list_vars(db))


@router.post("/vars")
def set_var(data: VarIn, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    v = core.set_var(db, data.model_dump())
    return ok({"id": v.id}, "变量已保存")
