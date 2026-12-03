"""资源管理 API 路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.errors import ok, page as page_resp
from app.common.auth import current_user, require_role, SysUser
from app.modules.asset import core
from app.modules.asset.models import Device
from app.modules.cred.models import Credential

router = APIRouter(prefix="/api/assets", tags=["资源管理"])


class DeviceIn(BaseModel):
    name: str
    mgmt_ip: str
    oob_ip: str = ""
    vendor: str = "huawei"
    model: str = ""
    version: str = ""
    serial: str = ""
    room: str = ""
    rack: str = ""
    u_position: str = ""
    role: str = "access"
    biz_system: str = ""
    tags: list[str] = []
    group_ids: list[int] = []
    owner: str = ""
    credential_id: int | None = None
    # 直接登记 SSH 登录信息：创建/导入时自动生成凭证并加密入库
    credential_name: str = ""
    ssh_username: str = ""
    ssh_password: str = ""
    ssh_port: int = 22
    enable_password: str = ""
    ssh_timeout: int = 30
    ssh_retries: int = 2
    note: str = ""


@router.get("")
def list_devices(
    keyword: str = "", group_id: str | None = None,
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db), _: SysUser = Depends(current_user),
):
    # 前端筛选项未选时会传空串 group_id=，此处兼容空串/非数字，避免 422
    gid: int | None = None
    if group_id not in (None, "", "0"):
        try:
            gid = int(group_id)
        except (TypeError, ValueError):
            gid = None
    items, total = core.list_devices(db, keyword, gid, page, size)
    cred_ids = [d.credential_id for d in items if d.credential_id]
    cred_users = {c.id: c.username for c in db.query(Credential).filter(Credential.id.in_(cred_ids)).all()} if cred_ids else {}
    return page_resp([{
        "id": d.id, "name": d.name, "mgmt_ip": d.mgmt_ip, "vendor": d.vendor,
        "model": d.model, "version": d.version, "role": d.role, "room": d.room,
        "rack": d.rack, "tags": d.tags, "group_ids": d.group_ids, "owner": d.owner,
        "credential_id": d.credential_id, "credential_username": cred_users.get(d.credential_id, ""),
        "managed": d.managed, "online": d.online,
        "serial": d.serial, "biz_system": d.biz_system,
    } for d in items], total, page, size)


@router.get("/stats")
def device_stats(db: Session = Depends(get_db), _: SysUser = Depends(current_user)):
    return ok(core.stats(db))


@router.get("/groups")
def list_groups(db: Session = Depends(get_db), _: SysUser = Depends(current_user)):
    from app.modules.asset.models import DeviceGroup
    groups = db.query(DeviceGroup).order_by(DeviceGroup.id).all()
    return ok([{"id": g.id, "name": g.name, "dimension": g.dimension,
                "description": g.description} for g in groups])


@router.post("/groups")
def create_group(payload: dict, db: Session = Depends(get_db),
                 _: SysUser = Depends(require_role("operator"))):
    from app.modules.asset.models import DeviceGroup
    g = DeviceGroup(name=payload.get("name", ""), dimension=payload.get("dimension", "custom"),
                    description=payload.get("description", ""))
    db.add(g)
    db.commit()
    db.refresh(g)
    return ok({"id": g.id}, "分组已创建")


@router.get("/{device_id}")
def get_device(device_id: int, db: Session = Depends(get_db), _: SysUser = Depends(current_user)):
    d = core.get_device(db, device_id)
    return ok({
        "id": d.id, "name": d.name, "mgmt_ip": d.mgmt_ip, "oob_ip": d.oob_ip,
        "vendor": d.vendor, "model": d.model, "version": d.version, "serial": d.serial,
        "room": d.room, "rack": d.rack, "u_position": d.u_position, "role": d.role,
        "biz_system": d.biz_system, "tags": d.tags, "group_ids": d.group_ids,
        "owner": d.owner, "credential_id": d.credential_id, "managed": d.managed,
        "credential_username": (db.query(Credential.username).filter(Credential.id == d.credential_id).scalar() if d.credential_id else ""),
        "online": d.online, "note": d.note,
    })


@router.post("")
def create_device(data: DeviceIn, db: Session = Depends(get_db),
                  _: SysUser = Depends(require_role("operator"))):
    d = core.create_device(db, data.model_dump())
    return ok({"id": d.id}, "设备已创建")


@router.put("/{device_id}")
def update_device(device_id: int, data: DeviceIn, db: Session = Depends(get_db),
                  _: SysUser = Depends(require_role("operator"))):
    d = core.update_device(db, device_id, data.model_dump(exclude_unset=True))
    return ok({"id": d.id}, "设备已更新")


@router.delete("/{device_id}")
def delete_device(device_id: int, db: Session = Depends(get_db),
                  _: SysUser = Depends(require_role("operator"))):
    core.delete_device(db, device_id)
    return ok(message="设备已软删除")


@router.post("/import")
def import_devices(payload: dict, db: Session = Depends(get_db),
                   _: SysUser = Depends(require_role("operator"))):
    rows = payload.get("rows", [])
    return ok(core.bulk_import(db, rows))
