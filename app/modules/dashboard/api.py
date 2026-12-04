"""首页总览聚合接口。"""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.common.auth import current_user, SysUser
from app.common.db import get_db
from app.common.errors import ok
from app.modules.asset import core as asset_core
from app.modules.asset.models import Device
from app.modules.deploy.models import Job, Snapshot
from app.modules.inspect.models import InspectRun

router = APIRouter(prefix="/api/dashboard", tags=["总览"])

VENDOR_CN = {"huawei": "华为", "h3c": "H3C"}
ROLE_CN = {"core": "核心层", "agg": "汇聚层", "access": "接入层", "security": "安全设备"}
JOB_CN = {"deploy": "配置下发", "inspect": "批量巡检", "backup": "配置备份", "rollback": "回滚"}


def _dev_brief(d: Device) -> dict:
    return {
        "id": d.id, "name": d.name, "mgmt_ip": d.mgmt_ip,
        "vendor": d.vendor, "role": d.role,
    }


@router.get("/summary")
def summary(db: Session = Depends(get_db), _: SysUser = Depends(current_user)):
    stats = asset_core.stats(db)
    base = db.query(Device).filter(Device.deleted == False)
    now = datetime.now()
    today_start = datetime(now.year, now.month, now.day)

    # ---- 设备分布：厂商 / 角色 ----
    vendor_dist = [
        {"key": k, "name": VENDOR_CN.get(k, k), "value": v}
        for k, v in (db.query(Device.vendor, func.count(Device.id))
                     .filter(Device.deleted == False).group_by(Device.vendor).all())
    ]
    vendor_dist.sort(key=lambda x: -x["value"])
    role_dist = [
        {"key": k or "unknown", "name": ROLE_CN.get(k or "", k or "未分类"), "value": v}
        for k, v in (db.query(Device.role, func.count(Device.id))
                     .filter(Device.deleted == False).group_by(Device.role).all())
    ]
    role_dist.sort(key=lambda x: -x["value"])

    # ---- 待处理风险：连接失败设备 / 从未备份设备 ----
    unreachable = (base.filter(Device.online.in_(["offline", "error"]))
                   .order_by(Device.last_check_at.desc(), Device.id.desc())
                   .limit(6).all())
    backed_ids = {r[0] for r in db.query(Snapshot.device_id).distinct().all()}
    unbacked_q = base.filter(Device.deleted == False)
    if backed_ids:
        unbacked_q = unbacked_q.filter(Device.id.notin_(list(backed_ids)))
    unbacked = unbacked_q.order_by(Device.id.desc()).limit(6).all()
    unbacked_total = unbacked_q.count()
    unmanaged_total = base.filter(Device.managed == False).count()

    # 维保到期：90 天内到期的设备（含已过期），按到期日升序
    soon = (now + timedelta(days=90)).strftime("%Y-%m-%d")
    warranty_q = base.filter(Device.warranty_until != "", Device.warranty_until <= soon)
    warranty_soon = warranty_q.order_by(Device.warranty_until).limit(6).all()
    warranty_total = warranty_q.count()

    # ---- 下发作业（只统计配置下发/回滚；巡检、备份的进度在各自中心看）----
    deploy_types = ["deploy", "rollback"]
    running = db.query(Job).filter(
        Job.type.in_(deploy_types),
        Job.status.in_(["running", "pending", "confirmed", "dryrun"])).count()
    today_jobs = db.query(Job).filter(
        Job.type.in_(deploy_types), Job.created_at >= today_start).count()
    failed_today = db.query(Job).filter(
        Job.type.in_(deploy_types), Job.created_at >= today_start,
        Job.status.in_(["failed", "partial", "aborted"])).count()
    recent_jobs = [
        {
            "id": j.id, "type": j.type, "type_label": JOB_CN.get(j.type, j.type),
            "status": j.status, "operator": j.operator,
            "device_count": j.device_count, "success_count": j.success_count,
            "fail_count": j.fail_count,
            "created_at": j.created_at.strftime("%Y-%m-%d %H:%M") if j.created_at else "",
        }
        for j in db.query(Job).filter(Job.type.in_(deploy_types))
        .order_by(Job.id.desc()).limit(6).all()
    ]

    # ---- 巡检：最近一次批次 ----
    run = db.query(InspectRun).order_by(InspectRun.id.desc()).first()
    last_inspect = None
    if run:
        last_inspect = {
            "run_id": run.id,
            "at": run.created_at.strftime("%Y-%m-%d %H:%M") if run.created_at else "",
            "status": run.status, "total": run.total, "normal": run.normal,
            "attention": run.attention, "abnormal": run.abnormal,
            "unreachable": run.unreachable,
        }

    # ---- 备份：最近一次快照 ----
    last_snap = db.query(Snapshot).order_by(Snapshot.id.desc()).first()
    snap_dev = db.query(Device).filter(Device.id == last_snap.device_id).first() if last_snap else None
    last_backup = None
    if last_snap:
        last_backup = {
            "at": last_snap.created_at.strftime("%Y-%m-%d %H:%M") if last_snap.created_at else "",
            "device_name": snap_dev.name if snap_dev else f"#{last_snap.device_id}",
            "size": len(last_snap.content or ""),
            "snapshot_id": last_snap.id,
        }
    week_ago = now - timedelta(days=7)
    snaps_week = db.query(Snapshot).filter(Snapshot.created_at >= week_ago).count()

    return ok({
        "devices": stats,
        "health": {
            "online": stats["online"], "error": stats["error"],
            "offline": stats["offline"], "unknown": stats["unknown"],
        },
        "vendor_dist": vendor_dist,
        "role_dist": role_dist,
        "risks": {
            "unreachable": [{**_dev_brief(d), "last_check_at": d.last_check_at.strftime("%Y-%m-%d %H:%M") if d.last_check_at else "",
                             "last_error": d.last_error or ""} for d in unreachable],
            "unbacked": [_dev_brief(d) for d in unbacked],
            "unbacked_total": unbacked_total,
            "unmanaged_total": unmanaged_total,
            "warranty": [{"id": d.id, "name": d.name, "mgmt_ip": d.mgmt_ip,
                          "warranty_until": d.warranty_until} for d in warranty_soon],
            "warranty_total": warranty_total,
        },
        "jobs": {
            "running": running, "today": today_jobs, "failed_today": failed_today,
            "recent": recent_jobs,
        },
        "inspect": last_inspect,
        "backup": {"last": last_backup, "snaps_week": snaps_week},
    })
