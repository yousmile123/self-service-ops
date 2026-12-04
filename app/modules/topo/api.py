"""拓扑 API：图谱汇总、LLDP 采集、节点坐标、链路编辑。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.auth import current_user, require_role, SysUser
from app.common.db import get_db
from app.common.errors import ok
from app.modules.asset.models import Device
from app.modules.topo import core

router = APIRouter(prefix="/api/topo", tags=["拓扑"])


@router.get("/graph")
def get_graph(db: Session = Depends(get_db), _: SysUser = Depends(current_user)):
    return ok(core.graph(db))


class CollectIn(BaseModel):
    device_ids: list[int] = []


@router.post("/collect")
def collect(payload: CollectIn, db: Session = Depends(get_db),
            _: SysUser = Depends(require_role("operator"))):
    """LLDP 采集（后台执行）：未指定设备时采集全部已纳管（绑定凭证）设备。

    采集要逐台 SSH 登录，几十台设备会跑几分钟。以前这里是同步等待，
    浏览器请求会一直挂着、还可能被网关 504；现在改为提交后台任务立即返回，
    前端轮询 /graph 观察链路数量变化。
    """
    ids = [int(x) for x in (payload.device_ids or [])]
    if not ids:
        ids = [d.id for d in db.query(Device).filter(
            Device.deleted == False, Device.credential_id.isnot(None)  # noqa: E712
        ).all()]
    if not ids:
        return JSONResponse(status_code=200, content=ok(
            {"submitted": 0, "running": False},
            "没有可采集的设备：请先在资源管理绑定 SSH 凭证",
        ))
    core.schedule_collect(ids)
    return JSONResponse(status_code=202, content=ok(
        {"submitted": len(ids), "running": True},
        f"已提交 {len(ids)} 台设备的 LLDP 采集，完成后自动刷新图谱",
    ))


class PositionsIn(BaseModel):
    items: list[dict[str, Any]] = []


@router.put("/positions")
def save_positions(payload: PositionsIn, db: Session = Depends(get_db),
                   _: SysUser = Depends(require_role("operator"))):
    n = core.save_positions(db, payload.items)
    return ok({"saved": n}, "布局已保存")


@router.post("/positions/reset")
def reset_positions(db: Session = Depends(get_db),
                    _: SysUser = Depends(require_role("operator"))):
    n = core.reset_positions(db)
    return ok({"reset": n}, "已恢复自动布局")


class LinkIn(BaseModel):
    local_device_id: int
    local_port: str = ""
    peer_device_id: int | None = None
    peer_port: str = ""
    peer_name: str = ""
    peer_ip: str = ""
    status: str = "up"
    note: str = ""


@router.post("/links")
def add_link(payload: LinkIn, db: Session = Depends(get_db),
             _: SysUser = Depends(require_role("operator"))):
    link = core.add_link(db, payload.model_dump())
    return ok({"id": link.id}, "链路已添加")


@router.delete("/links/{link_id}")
def delete_link(link_id: int, db: Session = Depends(get_db),
                _: SysUser = Depends(require_role("operator"))):
    core.delete_link(db, link_id)
    return ok(None, "链路已删除")


@router.delete("/links")
def clear_links(source: str = "", db: Session = Depends(get_db),
                _: SysUser = Depends(require_role("operator"))):
    n = core.clear_links(db, source)
    return ok({"cleared": n}, f"已清除 {n} 条链路")
