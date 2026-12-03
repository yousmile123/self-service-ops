"""备份中心 API（P1）：快照列表、变更集、合规比对。"""
from __future__ import annotations

import difflib

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.errors import ok, page as page_resp
from app.common.auth import require_role
from app.models import Snapshot, ChangeSet, Device, Job, JobItem

router = APIRouter(prefix="/api/backup", tags=["备份中心"])


@router.get("/snapshots")
def list_snapshots(device_id: int | None = None, page: int = Query(1, ge=1),
                   size: int = Query(20, ge=1, le=200), db: Session = Depends(get_db),
                   _=Depends(require_role("observer"))):
    q = db.query(Snapshot)
    if device_id:
        q = q.filter(Snapshot.device_id == device_id)
    total = q.count()
    rows = q.order_by(Snapshot.id.desc()).offset((page - 1) * size).limit(size).all()
    return page_resp([{
        "id": s.id, "device_id": s.device_id, "reason": s.reason,
        "job_id": s.job_id, "checksum": s.checksum,
        "created_at": s.created_at.isoformat() if s.created_at else "",
    } for s in rows], total, page, size)


@router.get("/snapshots/{sid}")
def get_snapshot(sid: int, db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    s = db.query(Snapshot).filter(Snapshot.id == sid).first()
    if not s:
        from app.common.errors import NOT_FOUND, BizError
        raise BizError(NOT_FOUND, "快照不存在")
    return ok({"id": s.id, "device_id": s.device_id, "content": s.content})


@router.get("/snapshots/{sid}/compare")
def compare(sid: int, with_id: int, db: Session = Depends(get_db),
            _=Depends(require_role("observer"))):
    a = db.query(Snapshot).filter(Snapshot.id == sid).first()
    b = db.query(Snapshot).filter(Snapshot.id == with_id).first()
    if not a or not b:
        from app.common.errors import NOT_FOUND, BizError
        raise BizError(NOT_FOUND, "快照不存在")
    diff = "".join(difflib.unified_diff(
        a.content.splitlines(keepends=True), b.content.splitlines(keepends=True),
        fromfile=f"snapshot#{sid}", tofile=f"snapshot#{with_id}",
    ))
    return ok({"diff": diff})


@router.get("/changesets")
def list_changesets(device_id: int | None = None, db: Session = Depends(get_db),
                    _=Depends(require_role("observer"))):
    q = db.query(ChangeSet)
    if device_id:
        q = q.filter(ChangeSet.device_id == device_id)
    rows = q.order_by(ChangeSet.id.desc()).limit(100).all()
    return ok([{
        "id": c.id, "device_id": c.device_id, "job_id": c.job_id,
        "added": c.added, "removed": c.removed, "modified": c.modified,
    } for c in rows])


@router.post("/backup")
async def run_backup(payload: dict, db: Session = Depends(get_db), user=Depends(require_role("operator"))):
    """手工即时备份：创建 backup 作业。"""
    device_ids = payload.get("device_ids", [])
    if not device_ids and payload.get("group_ids"):
        for d in db.query(Device).filter(Device.deleted == False).all():
            if set(d.group_ids or []) & set(payload["group_ids"]):
                device_ids.append(d.id)
    devices = db.query(Device).filter(Device.id.in_(device_ids), Device.deleted == False).all()
    if not devices:
        from app.common.errors import BizError
        raise BizError(1001, "未选择设备")
    job = Job(type="backup", status="pending", operator=user.username,
              device_count=len(devices), concurrency=payload.get("concurrency", 10))
    db.add(job)
    db.flush()
    for d in devices:
        db.add(JobItem(job_id=job.id, device_id=d.id, device_name=d.name, mgmt_ip=d.mgmt_ip))
    db.commit()
    from app.engine.queue import queue
    import asyncio
    asyncio.create_task(queue.submit(job.id, "backup", priority=8))
    from app.modules.audit.core import write_audit
    write_audit(db, user.username, "backup.run", f"job#{job.id}")
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=202, content=ok({"job_id": job.id}, "备份作业已提交"))
