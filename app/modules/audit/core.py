"""审计能力层：所有敏感动作落审计表，保留不少于 6 个月。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog


def write_audit(db: Session, user: str, action: str, target: str = "",
                detail: str = "", ip: str = "") -> AuditLog:
    row = AuditLog(
        user=user, action=action, target=target, detail=detail, ip=ip,
        created=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    db.add(row)
    db.commit()
    return row


def list_audit(db: Session, action: str = "", user: str = "", keyword: str = "",
               page: int = 1, size: int = 20) -> tuple[list[AuditLog], int]:
    q = db.query(AuditLog)
    if action:
        q = q.filter(AuditLog.action.contains(action))
    if user:
        q = q.filter(AuditLog.user.contains(user))
    if keyword:
        q = q.filter(AuditLog.target.contains(keyword) | AuditLog.detail.contains(keyword))
    total = q.count()
    items = q.order_by(AuditLog.id.desc()).offset((page - 1) * size).limit(size).all()
    return items, total
