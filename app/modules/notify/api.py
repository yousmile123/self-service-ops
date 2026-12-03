"""通知与报表 API（P1）：渠道配置、通知测试。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.errors import ok
from app.common.auth import require_role
from app.models import NotifyChannel

router = APIRouter(prefix="/api/notify", tags=["通知与报表"])


class ChannelIn(BaseModel):
    name: str
    type: str = "wecom"
    target: str = ""
    events: list[str] = []
    enabled: bool = True


@router.get("/channels")
def list_channels(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    rows = db.query(NotifyChannel).order_by(NotifyChannel.id).all()
    return ok([{
        "id": c.id, "name": c.name, "type": c.type, "target": c.target,
        "events": c.events, "enabled": c.enabled,
    } for c in rows])


@router.post("/channels")
def create_channel(data: ChannelIn, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    c = NotifyChannel(**data.model_dump())
    db.add(c)
    db.commit()
    db.refresh(c)
    return ok({"id": c.id}, "通知渠道已创建")


@router.post("/test")
def test_notify(payload: dict, _=Depends(require_role("operator"))):
    """演示模式：仅返回将要推送的内容，不实际外发（避免群里刷屏）。"""
    from app.config import settings
    return ok({
        "sent": False,
        "mode": "demo" if settings.DRIVER_MODE == "mock" else "real",
        "preview": f"【{payload.get('title', '通知')}】{payload.get('content', '')}\n详情: http://localhost:8000",
        "message": "演示模式仅预览，配置真实 webhook 后启用外发",
    })
