"""批量巡检能力层：巡检项、模板、批次创建、结果汇总、报告生成。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.common.errors import NOT_FOUND, BizError
from app.config import settings
from app.models import (
    InspectItem, InspectTpl, InspectRun, InspectResult, Device, Job, JobItem,
)


def list_items(db: Session) -> list[dict]:
    rows = db.query(InspectItem).order_by(InspectItem.id).all()
    return [{
        "id": i.id, "name": i.name, "vendor": i.vendor, "category": i.category,
        "cmds": i.cmds, "parse_rule": i.parse_rule, "judge_rule": i.judge_rule,
        "description": i.description,
    } for i in rows]


def create_item(db: Session, data: dict) -> InspectItem:
    i = InspectItem(
        name=data.get("name", ""), vendor=data.get("vendor", "huawei"),
        category=data.get("category", "health"), cmds=data.get("cmds", []),
        parse_rule=data.get("parse_rule", {}), judge_rule=data.get("judge_rule", {}),
        description=data.get("description", ""),
    )
    db.add(i)
    db.commit()
    db.refresh(i)
    return i


def list_tpls(db: Session) -> list[dict]:
    rows = db.query(InspectTpl).order_by(InspectTpl.id).all()
    return [{
        "id": t.id, "name": t.name, "role": t.role, "item_ids": t.item_ids,
        "description": t.description, "item_count": len(t.item_ids or []),
    } for t in rows]


def create_tpl(db: Session, data: dict) -> InspectTpl:
    t = InspectTpl(
        name=data.get("name", ""), role=data.get("role", "access"),
        item_ids=data.get("item_ids", []), description=data.get("description", ""),
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def create_run(db: Session, payload: dict, operator: str) -> dict:
    """创建巡检作业：选模板+范围，生成 job 与 job_item。"""
    tpl = db.query(InspectTpl).filter(InspectTpl.id == payload.get("tpl_id")).first()
    if not tpl:
        raise BizError(1001, "巡检模板不存在")
    device_ids = payload.get("device_ids", [])
    group_ids = payload.get("group_ids", [])
    if not device_ids and group_ids:
        for d in db.query(Device).filter(Device.deleted == False).all():
            if set(d.group_ids or []) & set(group_ids):
                device_ids.append(d.id)
    devices = db.query(Device).filter(Device.id.in_(device_ids), Device.deleted == False).all()
    if not devices:
        raise BizError(1001, "未选择巡检设备")

    job = Job(
        type="inspect", status="pending", operator=operator,
        device_count=len(devices), concurrency=min(30, max(1, payload.get("concurrency", 10))),
    )
    db.add(job)
    db.flush()
    run = InspectRun(
        job_id=job.id, tpl_id=tpl.id, scope=payload,
        status="pending", total=len(devices),
    )
    db.add(run)
    db.flush()
    for d in devices:
        db.add(JobItem(job_id=job.id, device_id=d.id, device_name=d.name, mgmt_ip=d.mgmt_ip))
    db.commit()
    return {"job_id": job.id, "run_id": run.id, "device_count": len(devices)}


def list_runs(db: Session, page: int = 1, size: int = 20) -> tuple[list[InspectRun], int]:
    q = db.query(InspectRun)
    total = q.count()
    items = q.order_by(InspectRun.id.desc()).offset((page - 1) * size).limit(size).all()
    return items, total


def run_detail(db: Session, run_id: int) -> dict:
    run = db.query(InspectRun).filter(InspectRun.id == run_id).first()
    if not run:
        raise BizError(NOT_FOUND, "巡检批次不存在")
    results = db.query(InspectResult).filter(InspectResult.run_id == run_id).all()
    return {
        "id": run.id, "job_id": run.job_id, "tpl_id": run.tpl_id,
        "status": run.status, "total": run.total, "normal": run.normal,
        "attention": run.attention, "abnormal": run.abnormal,
        "unreachable": run.unreachable, "report_path": run.report_path,
        "results": [{
            "id": r.id, "device_name": r.device_name, "item_name": r.item_name,
            "state": r.state, "value": r.value, "message": r.message,
            "degraded": r.degraded,
        } for r in results],
    }


def generate_report(db: Session, run_id: int) -> str:
    """生成 HTML 巡检报告，落文件，返回路径。"""
    from pathlib import Path
    detail = run_detail(db, run_id)
    rows = "".join(
        f"<tr class='{r['state']}'><td>{r['device_name']}</td><td>{r['item_name']}</td>"
        f"<td>{r['state']}</td><td>{r['value']}</td><td>{r['message']}</td></tr>"
        for r in detail["results"]
    )
    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>巡检报告 #{run_id}</title>
<style>
body{{font-family:-apple-system,"Segoe UI",sans-serif;margin:32px;color:#1f2733}}
h1{{font-size:22px}} .meta{{color:#6b7280;font-size:13px;margin-bottom:20px}}
.kpi{{display:flex;gap:12px;margin-bottom:24px}}
.kpi div{{border:1px solid #e5e8ef;border-radius:4px;padding:12px 20px;min-width:110px}}
.kpi b{{font-size:22px;display:block}} table{{border-collapse:collapse;width:100%;font-size:12px}}
th,td{{border:1px solid #e5e8ef;padding:6px 10px;text-align:left}}
th{{background:#f7f9fc}} tr.normal{{color:#2e9e5b}} tr.attention{{color:#c8860d}}
tr.abnormal{{color:#d64545;font-weight:600}} tr.unreachable{{color:#8b8b8b}}
</style></head><body>
<h1>批量巡检报告 #{run_id}</h1>
<div class="meta">生成时间：{datetime.now():%Y-%m-%d %H:%M:%S} · 共 {detail['total']} 台设备</div>
<div class="kpi">
<div><b>{detail['normal']}</b>正常</div><div><b>{detail['attention']}</b>关注</div>
<div><b>{detail['abnormal']}</b>异常</div><div><b>{detail['unreachable']}</b>不可达</div>
</div>
<table><thead><tr><th>设备</th><th>巡检项</th><th>状态</th><th>实测值</th><th>说明</th></tr></thead>
<tbody>{rows}</tbody></table></body></html>"""
    path = Path(settings.REPORT_DIR) / f"inspect_{run_id}.html"
    path.write_text(html, encoding="utf-8")
    run = db.query(InspectRun).filter(InspectRun.id == run_id).first()
    run.report_path = str(path)
    db.commit()
    return str(path)
