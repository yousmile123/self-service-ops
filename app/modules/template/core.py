"""模板管理能力层：模板版本、变量分层、渲染预览。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.common.errors import NOT_FOUND, BizError
from app.modules.template.models import Template, TemplateVar
from app.modules.template.engine import validate_schema, render


def list_templates(db: Session, category: str | None = None) -> list[dict]:
    q = db.query(Template)
    if category and category != "all":
        q = q.filter(Template.category == category)
    rows = q.order_by(Template.builtin.desc(), Template.id.desc()).all()
    return [{
        "id": t.id, "name": t.name, "category": t.category, "builtin": t.builtin,
        "vendor": t.vendor, "role": t.role,
        "version": t.version, "active": t.active, "description": t.description,
        "schema": t.schema, "body": t.body, "rollback_body": t.rollback_body,
    } for t in rows]


def get_template(db: Session, tid: int) -> Template:
    t = db.query(Template).filter(Template.id == tid).first()
    if not t:
        raise BizError(NOT_FOUND, "模板不存在")
    return t


def create_template(db: Session, data: dict) -> Template:
    t = Template(
        name=data.get("name", ""), category=data.get("category", "config"),
        builtin=False, vendor=data.get("vendor", "huawei"),
        role=data.get("role", "access"), version=1,
        schema=data.get("schema", {}), body=data.get("body", ""),
        rollback_body=data.get("rollback_body", ""),
        description=data.get("description", ""), active=True,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def update_template(db: Session, tid: int, data: dict) -> Template:
    """模板改动生成新版本，历史作业记录版本号保证可追溯。"""
    t = get_template(db, tid)
    content_changed = any(
        k in data and data[k] != getattr(t, k, None)
        for k in ("body", "schema", "rollback_body")
    )
    for k in ("name", "category", "vendor", "role", "schema", "body", "rollback_body", "description", "active"):
        if k in data and hasattr(t, k):
            setattr(t, k, data[k])
    if content_changed:
        t.version += 1
    db.commit()
    db.refresh(t)
    return t


def list_vars(db: Session) -> list[dict]:
    rows = db.query(TemplateVar).order_by(TemplateVar.id).all()
    return [{
        "id": v.id, "scope": v.scope, "scope_id": v.scope_id,
        "key": v.key, "value": v.value,
    } for v in rows]


def set_var(db: Session, data: dict) -> TemplateVar:
    scope = data.get("scope", "global")
    key = data.get("key", "")
    v = db.query(TemplateVar).filter(
        TemplateVar.scope == scope, TemplateVar.scope_id == str(data.get("scope_id", "")),
        TemplateVar.key == key,
    ).first()
    if v:
        v.value = data.get("value", "")
    else:
        v = TemplateVar(scope=scope, scope_id=str(data.get("scope_id", "")),
                        key=key, value=data.get("value", ""))
        db.add(v)
    db.commit()
    db.refresh(v)
    return v


def preview(db: Session, tid: int, variables: dict) -> dict:
    t = get_template(db, tid)
    errs = validate_schema(t.schema or {}, variables)
    if errs:
        return {"ok": False, "errors": errs, "commands": []}
    cmds = render(t.body or "", variables)
    return {"ok": True, "errors": [], "commands": cmds}
