"""模板中心 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, UploadFile, File
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.errors import ok
from app.common.auth import require_role
from app.modules.template import core, excel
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


class CategoryIn(BaseModel):
    name: str
    key: str = ""          # 留空自动生成
    description: str = ""
    sort_order: int = 100


class CategoryUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    sort_order: int | None = None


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
    """模板分组清单（内置 + 自定义，含各分组真实数量）。"""
    return ok(core.list_categories(db))


@router.post("/categories")
def create_category(data: CategoryIn, db: Session = Depends(get_db),
                    user=Depends(require_role("admin"))):
    c = core.create_category(db, data.model_dump())
    write_audit(db, user.username, "template.category.create", c.name, f"key={c.key}")
    return ok({"id": c.id, "key": c.key, "name": c.name}, "分组已创建")


@router.put("/categories/{cid}")
def update_category(cid: int, data: CategoryUpdate, db: Session = Depends(get_db),
                    user=Depends(require_role("admin"))):
    c = core.update_category(db, cid, data.model_dump(exclude_unset=True))
    write_audit(db, user.username, "template.category.rename", c.name, f"id={cid}")
    return ok({"id": c.id, "key": c.key, "name": c.name}, "分组已更新")


@router.delete("/categories/{cid}")
def delete_category(cid: int, move_to: str = "", db: Session = Depends(get_db),
                    user=Depends(require_role("admin"))):
    result = core.delete_category(db, cid, move_to)
    write_audit(db, user.username, "template.category.delete", f"id={cid}",
                f"模板转移 {result['moved']} 个至 {result['target']}")
    return ok(result, "分组已删除")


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


@router.delete("/{tid}")
def delete_template(tid: int, db: Session = Depends(get_db),
                    user=Depends(require_role("admin"))):
    t = core.delete_template(db, tid)
    write_audit(db, user.username, "template.delete", t.name, f"id={tid}, builtin={t.builtin}")
    return ok({"id": tid, "name": t.name}, "模板已删除")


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
