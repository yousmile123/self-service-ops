"""模板管理能力层：模板分组、模板版本、变量分层、渲染预览。"""
from __future__ import annotations

import re

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.common.errors import NOT_FOUND, DUPLICATE, BizError
from app.modules.template.models import Template, TemplateVar, TemplateCategory
from app.modules.template.engine import validate_schema, render


# ---------------- 模板分组 ----------------
def list_categories(db: Session) -> list[dict]:
    """分组清单（含各分组真实模板数），按排序值展示。"""
    cats = db.query(TemplateCategory).order_by(
        TemplateCategory.sort_order, TemplateCategory.id,
    ).all()
    counts = dict(db.query(Template.category, func.count(Template.id)).filter(
        Template.active.is_(True)
    ).group_by(Template.category).all())
    return [{
        "id": c.id, "key": c.key, "name": c.name, "desc": c.description,
        "description": c.description, "builtin": c.builtin,
        "sort_order": c.sort_order, "count": counts.get(c.key, 0),
    } for c in cats]


def _next_key(db: Session) -> str:
    n = db.query(TemplateCategory).count() + 1
    while db.query(TemplateCategory).filter(TemplateCategory.key == f"cat_{n}").first():
        n += 1
    return f"cat_{n}"


def create_category(db: Session, data: dict) -> TemplateCategory:
    name = (data.get("name") or "").strip()
    if not name:
        raise BizError(1001, "分组名称不能为空")
    key = (data.get("key") or "").strip().lower()
    if not key:
        key = _next_key(db)
    if not re.fullmatch(r"[a-z0-9_]{2,32}", key):
        raise BizError(1001, "分组标识只能包含小写字母、数字、下划线，长度 2-32 位")
    if db.query(TemplateCategory).filter(TemplateCategory.key == key).first():
        raise BizError(DUPLICATE, "分组标识已存在")
    if db.query(TemplateCategory).filter(TemplateCategory.name == name).first():
        raise BizError(DUPLICATE, "分组名称已存在")
    try:
        order = int(data.get("sort_order", 100))
    except (TypeError, ValueError):
        order = 100
    c = TemplateCategory(
        key=key, name=name, description=(data.get("description") or "").strip(),
        builtin=False, sort_order=order,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def update_category(db: Session, cid: int, data: dict) -> TemplateCategory:
    """重命名分组：只改显示名，不改 key，模板归属不受影响。"""
    c = db.query(TemplateCategory).filter(TemplateCategory.id == cid).first()
    if not c:
        raise BizError(NOT_FOUND, "模板分组不存在")
    if "name" in data:
        name = str(data["name"]).strip()
        if not name:
            raise BizError(1001, "分组名称不能为空")
        dup = db.query(TemplateCategory).filter(
            TemplateCategory.name == name, TemplateCategory.id != cid,
        ).first()
        if dup:
            raise BizError(DUPLICATE, "分组名称已存在")
        c.name = name
    if "description" in data:
        c.description = str(data["description"] or "").strip()
    if "sort_order" in data:
        try:
            c.sort_order = int(data["sort_order"])
        except (TypeError, ValueError):
            pass
    db.commit()
    db.refresh(c)
    return c


def delete_category(db: Session, cid: int, move_to: str = "") -> dict:
    """删除自定义分组，组内模板转移到指定分组（默认 config）。"""
    c = db.query(TemplateCategory).filter(TemplateCategory.id == cid).first()
    if not c:
        raise BizError(NOT_FOUND, "模板分组不存在")
    if c.builtin:
        raise BizError(1001, "内置分组不可删除，可重命名")
    target = (move_to or "config").strip()
    if target == c.key:
        raise BizError(1001, "目标分组不能是被删除的分组")
    if not db.query(TemplateCategory).filter(TemplateCategory.key == target).first():
        raise BizError(NOT_FOUND, "目标分组不存在")
    moved = db.query(Template).filter(Template.category == c.key).update({"category": target})
    db.delete(c)
    db.commit()
    return {"moved": moved, "target": target}


def list_templates(db: Session, category: str | None = None) -> list[dict]:
    """可见模板清单。删除采用软删除（active=False），对模板中心与下发向导隐藏。"""
    q = db.query(Template).filter(Template.active.is_(True))
    if category and category != "all":
        q = q.filter(Template.category == category)
    rows = q.order_by(Template.protected.desc(), Template.builtin.desc(), Template.id.desc()).all()
    return [{
        "id": t.id, "name": t.name, "category": t.category, "builtin": t.builtin,
        "protected": t.protected,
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


def delete_template(db: Session, tid: int) -> Template:
    """软删除模板：界面隐藏但保留数据行，历史作业/ZTP 仍能读取当时引用的模板。

    演示模板（protected）不可删除——它们用于展示变量、回滚和 Schema 的写法。
    """
    t = get_template(db, tid)
    if t.protected:
        raise BizError(1001, "演示模板不可删除（用于展示变量与模板写法），其余模板均可删除")
    if not t.active:
        return t
    t.active = False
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
