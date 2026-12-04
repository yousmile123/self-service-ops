"""备份中心 API：内容项、快照、变更集、备份作业与导出。"""
from __future__ import annotations

import difflib

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.download import TEXT_MEDIA, XLSX_MEDIA, ZIP_MEDIA, attachment
from app.common.errors import ok, page as page_resp, BizError, NOT_FOUND
from app.common.auth import require_role
from app.models import Snapshot, ChangeSet, Device, Job, JobItem
from app.modules.backup import core
from app.modules.backup.builtins import list_backup_items

router = APIRouter(prefix="/api/backup", tags=["备份中心"])


@router.get("/items")
def backup_items(_=Depends(require_role("observer"))):
    """内置备份内容项清单：一次备份可选采集哪些内容。"""
    return ok(list_backup_items())


@router.get("/snapshots")
def list_snapshots(device_id: int | None = None, job_id: int | None = None,
                   page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
                   db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    q = db.query(Snapshot)
    if device_id:
        q = q.filter(Snapshot.device_id == device_id)
    if job_id:
        q = q.filter(Snapshot.job_id == job_id)
    total = q.count()
    rows = q.order_by(Snapshot.id.desc()).offset((page - 1) * size).limit(size).all()
    devices = {d.id: d for d in db.query(Device).all()}
    return page_resp([{
        "id": s.id, "device_id": s.device_id,
        "device_name": devices[s.device_id].name if s.device_id in devices else f"#{s.device_id}",
        "mgmt_ip": devices[s.device_id].mgmt_ip if s.device_id in devices else "",
        "reason": s.reason, "reason_label": core.REASON_CN.get(s.reason, s.reason),
        "job_id": s.job_id, "checksum": s.checksum,
        "size": len(s.content or ""), "content_items": core.snapshot_items(s.content),
        "created_at": s.created_at.isoformat() if s.created_at else "",
    } for s in rows], total, page, size)


@router.get("/snapshots/{sid}")
def get_snapshot(sid: int, db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    s = db.query(Snapshot).filter(Snapshot.id == sid).first()
    if not s:
        raise BizError(NOT_FOUND, "快照不存在")
    dev = db.query(Device).filter(Device.id == s.device_id).first()
    return ok({
        "id": s.id, "device_id": s.device_id,
        "device_name": dev.name if dev else f"#{s.device_id}",
        "mgmt_ip": dev.mgmt_ip if dev else "",
        "reason": s.reason, "reason_label": core.REASON_CN.get(s.reason, s.reason),
        "job_id": s.job_id, "checksum": s.checksum,
        "content": core.clean_snapshot(s.content), "items": core.snapshot_items(s.content),
        "created_at": s.created_at.isoformat() if s.created_at else "",
    })


@router.get("/snapshots/{sid}/export")
def export_snapshot(sid: int, db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    """单个快照下载为配置文件（.txt），文件名带采集时间。"""
    s = db.query(Snapshot).filter(Snapshot.id == sid).first()
    if not s:
        raise BizError(NOT_FOUND, "快照不存在")
    dev = db.query(Device).filter(Device.id == s.device_id).first()
    name = dev.name if dev else f"device-{s.device_id}"
    filename = core.snapshot_filename(name, s.device_id, s.id, s.created_at)
    return attachment(
        core.clean_snapshot(s.content).encode("utf-8"), filename, TEXT_MEDIA,
        f"snapshot-{sid}.txt",
    )


@router.get("/jobs/{job_id}/export-zip")
def export_job_zip(job_id: int, db: Session = Depends(get_db),
                   _=Depends(require_role("observer"))):
    """把整批备份的快照打包成 ZIP：每台设备每份配置一个 .txt。"""
    content, zh_name, ascii_name = core.build_job_zip(db, job_id)
    return attachment(content, zh_name, ZIP_MEDIA, ascii_name)


@router.get("/export")
def export_backup(job_id: int | None = None, device_id: int | None = None,
                  db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    """导出备份数据为 Excel（汇总 + 快照明细 + 失败清单）。文件名带时间。"""
    content = core.build_export(db, job_id=job_id, device_id=device_id)
    stamp = ""
    if job_id:
        job = db.query(Job).filter(Job.id == job_id).first()
        if job and job.created_at:
            stamp = job.created_at.strftime("%Y%m%d-%H%M%S")
    if not stamp:
        from datetime import datetime
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    tag = f"批次{job_id}_" if job_id else ""
    return attachment(
        content, f"备份数据_{tag}{stamp}.xlsx", XLSX_MEDIA,
        f"backup-{job_id or 'export'}-{stamp}.xlsx",
    )


@router.get("/jobs")
def list_backup_jobs(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
                     db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    """备份作业批次清单。"""
    q = db.query(Job).filter(Job.type == "backup")
    total = q.count()
    rows = q.order_by(Job.id.desc()).offset((page - 1) * size).limit(size).all()
    return page_resp([{
        "id": j.id, "status": j.status, "operator": j.operator,
        "device_count": j.device_count, "success_count": j.success_count,
        "fail_count": j.fail_count, "items": (j.variables or {}).get("backup_item_names", []),
        "created_at": j.created_at.isoformat() if j.created_at else "",
        "finished_at": j.finished_at or "",
    } for j in rows], total, page, size)


@router.get("/jobs/{job_id}")
def backup_job_detail(job_id: int, db: Session = Depends(get_db),
                      _=Depends(require_role("observer"))):
    """备份作业进度 + 逐台结果 + 快照，供向导轮询。"""
    return ok(core.job_detail(db, job_id))


@router.delete("/jobs/{job_id}")
def delete_backup_job(job_id: int, db: Session = Depends(get_db),
                      user=Depends(require_role("operator"))):
    """删除一批备份记录及该批快照、变更集，带审计。"""
    counts = core.delete_job(db, job_id)
    from app.modules.audit.core import write_audit
    write_audit(db, user.username, "backup.delete", f"job#{job_id}",
                f"清理 {counts['items']} 子项 / {counts['logs']} 日志 / "
                f"{counts['snapshots']} 快照 / {counts['changesets']} 变更集")
    return ok(counts, "备份记录已删除")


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
    """手工即时备份：按所选设备 + 内容项创建 backup 作业。"""
    result = core.create_backup(db, payload, user.username)
    from app.engine.queue import queue
    import asyncio
    asyncio.create_task(queue.submit(result["job_id"], "backup", priority=8))
    from app.modules.audit.core import write_audit
    write_audit(db, user.username, "backup.run", f"job#{result['job_id']}",
                f"设备 {result['device_count']} 台，内容项 {','.join(result['items'])}")
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=202, content=ok(result, "备份作业已提交"))
