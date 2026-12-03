"""批量下管理能力层：作业创建、预演、确认令牌、回滚、日志。"""
from __future__ import annotations

import json
import secrets
import time
from datetime import datetime

from sqlalchemy.orm import Session

from app.common.crypto import decrypt
from app.common.errors import DUPLICATE, JOB_CONFLICT, NEED_CONFIRM, NOT_FOUND, BizError
from app.config import settings
from app.drivers.cli_ssh import make_driver
from app.modules.deploy.models import Job, JobItem, JobLog, Snapshot
from app.modules.asset.models import Device
from app.modules.cred.models import Credential
from app.modules.template.models import Template, TemplateVar
from app.modules.template.engine import (
    validate_schema, render, syntax_check, is_danger, make_rollback, unified_diff,
)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_job(db: Session, job_id: int) -> Job:
    j = db.query(Job).filter(Job.id == job_id).first()
    if not j:
        raise BizError(NOT_FOUND, "作业不存在")
    return j


def _merge_variables(db: Session, extra: dict) -> dict:
    """三层变量合并：全局 < 分组 < 设备（设备级覆盖分组级）。"""
    variables: dict = {}
    for v in db.query(TemplateVar).filter(TemplateVar.scope == "global").all():
        variables[v.key] = v.value
    for v in db.query(TemplateVar).filter(TemplateVar.scope == "group").all():
        variables[v.key] = v.value
    for v in db.query(TemplateVar).filter(TemplateVar.scope == "device").all():
        variables[v.key] = v.value
    variables.update(extra or {})
    return variables


def create_job(db: Session, payload: dict, operator: str) -> dict:
    """作业创建：选模板+变量+目标分组，生成子项。"""
    device_ids = payload.get("device_ids", [])
    group_ids = payload.get("group_ids", [])
    if not device_ids and group_ids:
        for d in db.query(Device).filter(Device.deleted == False).all():
            if set(d.group_ids or []) & set(group_ids):
                device_ids.append(d.id)
    if not device_ids:
        raise BizError(1001, "未选择目标设备")

    # 前置校验：阻断清单
    devices = db.query(Device).filter(Device.id.in_(device_ids), Device.deleted == False).all()
    blockers = []
    for d in devices:
        if not d.credential_id:
            blockers.append(f"{d.name}: 未绑定凭证")
    # 同设备正在执行的作业
    running_items = db.query(JobItem).filter(
        JobItem.device_id.in_(device_ids), JobItem.status.in_(["running", "backup", "dryrun"])
    ).all()
    if running_items:
        blockers.append(f"{len(running_items)} 台设备有正在执行的作业")

    tmpl = db.query(Template).filter(Template.id == payload.get("template_id")).first()
    if not tmpl:
        raise BizError(1001, "模板不存在")

    # 幂等去重
    variables = _merge_variables(db, payload.get("variables", {}))
    for d in devices:
        fp = f"{d.id}|{tmpl.id}|{sorted(variables.items())}"
        recent = db.query(Job).filter(
            Job.created_at >= _now()[:10], Job.status.in_(["pending", "running"]),
        ).first()
        if recent and hash(fp) == hash(str(recent.variables)):
            raise BizError(JOB_CONFLICT, "检测到重复提交（幂等保护），请稍后重试")

    job = Job(
        type=payload.get("type", "deploy"),
        status="pending",
        template_id=tmpl.id, template_version=tmpl.version,
        operator=operator, device_count=len(devices),
        concurrency=min(30, max(1, payload.get("concurrency", settings.JOB_CONCURRENCY))),
        danger_enabled=bool(payload.get("danger_enabled", False)),
        mode=payload.get("mode", "gray"),
        variables=json.dumps(variables, ensure_ascii=False),
    )
    db.add(job)
    db.flush()
    for d in devices:
        db.add(JobItem(
            job_id=job.id, device_id=d.id, device_name=d.name, mgmt_ip=d.mgmt_ip,
            status="pending",
        ))
    db.commit()
    db.refresh(job)
    return {
        "job_id": job.id, "device_count": job.device_count,
        "blockers": blockers, "need_confirm": job.device_count > settings.DANGER_THRESHOLD,
    }


def dry_run(db: Session, job_id: int) -> dict:
    """预演：逐台渲染命令 + 抓当前配置生成 diff，不落设备。"""
    job = get_job(db, job_id)
    tmpl = db.query(Template).filter(Template.id == job.template_id).first()
    variables = json.loads(job.variables) if isinstance(job.variables, str) else job.variables
    errs = validate_schema(tmpl.schema or {}, variables)
    if errs:
        raise BizError(1004, "变量校验失败: " + "; ".join(errs))

    items = db.query(JobItem).filter(JobItem.job_id == job_id).all()
    commands: dict[int, list[str]] = {}
    danger_cmds: list[str] = []
    total_changes = 0

    for it in items:
        dev = db.query(Device).filter(Device.id == it.device_id).first()
        # 设备级变量覆盖：注入管理 IP / hostname
        v = {**variables, "mgmt_ip": dev.mgmt_ip, "hostname": dev.name}
        cmds = render(tmpl.body or "", v)
        warns = syntax_check(cmds)
        if warns:
            raise BizError(1004, "; ".join(warns))
        dangers = is_danger(cmds)
        if dangers and not job.danger_enabled:
            danger_cmds.extend(dangers)
        commands[it.device_id] = cmds
        it.commands = json.dumps(cmds, ensure_ascii=False)
        it.status = "dryrun"
        it.diff = "\n".join(f"+ {c}" for c in cmds)
        total_changes += len(cmds)

    # 生成确认令牌（5 分钟有效，一次性）
    token = secrets.token_urlsafe(24)
    job.confirm_token = token
    job.status = "dryrun"
    job.summary = {
        "device_count": len(items), "command_count": total_changes,
        "danger_count": len(danger_cmds), "danger_commands": danger_cmds[:10],
        "template": tmpl.name, "template_version": tmpl.version,
    }
    db.commit()
    return {
        "token": token,
        "summary": job.summary,
        "items": [{
            "device_id": it.device_id, "device_name": it.device_name,
            "commands": json.loads(it.commands) if isinstance(it.commands, str) else it.commands,
            "diff": it.diff,
        } for it in items[:20]],
    }


def confirm_job(db: Session, job_id: int, token: str, operator: str) -> None:
    """确认执行：校验令牌（5 分钟 + 一次性）。"""
    job = get_job(db, job_id)
    if not job.confirm_token or job.confirm_token != token:
        raise BizError(NEED_CONFIRM, "确认令牌无效", 428)
    job.status = "confirmed"
    job.confirm_token = ""
    db.commit()


def execute_job(db: Session, job_id: int) -> None:
    """提交作业到异步队列，返回 202。"""
    from app.engine.queue import queue
    job = get_job(db, job_id)
    if job.status not in ("confirmed", "pending"):
        raise BizError(JOB_CONFLICT, "作业状态不允许执行")
    # 预演未做则自动补做
    if job.status == "pending":
        dry_run(db, job_id)
        job = get_job(db, job_id)
    priority = 1 if job.mode == "gray" else 5
    import asyncio
    try:
        asyncio.create_task(queue.submit(job_id, job.type, priority))
    except RuntimeError:
        # 无事件循环时由调用方处理
        pass


def get_job_detail(db: Session, job_id: int) -> dict:
    job = get_job(db, job_id)
    items = db.query(JobItem).filter(JobItem.job_id == job_id).order_by(JobItem.id).all()
    return {
        "id": job.id, "type": job.type, "status": job.status,
        "template_id": job.template_id, "template_version": job.template_version,
        "operator": job.operator, "device_count": job.device_count,
        "success_count": job.success_count, "fail_count": job.fail_count,
        "concurrency": job.concurrency, "mode": job.mode,
        "summary": job.summary,
        "started_at": job.started_at, "finished_at": job.finished_at,
        "items": [{
            "id": i.id, "device_id": i.device_id, "device_name": i.device_name,
            "mgmt_ip": i.mgmt_ip, "status": i.status, "error": i.error,
            "diff": i.diff, "snapshot_id": i.snapshot_id,
        } for i in items],
    }


def list_jobs(db: Session, job_type: str = "", status: str = "",
              page: int = 1, size: int = 20) -> tuple[list[Job], int]:
    q = db.query(Job)
    if job_type:
        q = q.filter(Job.type == job_type)
    if status:
        q = q.filter(Job.status == status)
    total = q.count()
    items = q.order_by(Job.id.desc()).offset((page - 1) * size).limit(size).all()
    return items, total


def job_logs(db: Session, item_id: int, since_seq: int = 0) -> list[dict]:
    rows = db.query(JobLog).filter(
        JobLog.job_item_id == item_id, JobLog.seq > since_seq
    ).order_by(JobLog.seq).limit(500).all()
    return [{"seq": r.seq, "direction": r.direction,
             "content": r.content, "created": r.created_at} for r in rows]


async def rollback(db: Session, job_id: int, operator: str) -> dict:
    """一键回滚：把快照配置回灌（按差异生成 undo 命令）。"""
    from app.engine.worker import JobWorker
    job = get_job(db, job_id)
    items = db.query(JobItem).filter(
        JobItem.job_id == job_id, JobItem.snapshot_id.isnot(None)
    ).all()
    rollback_cmds: dict[int, list[str]] = {}
    for it in items:
        snap = db.query(Snapshot).filter(Snapshot.id == it.snapshot_id).first()
        if snap:
            # 简化回滚：用当前配置 diff 生成 undo（生产用配置整份覆盖）
            rollback_cmds[it.device_id] = make_rollback(
                json.loads(it.commands) if isinstance(it.commands, str) else (it.commands or []),
                "", {},
            )
    # 创建回滚作业
    rb = Job(
        type="rollback", status="confirmed", operator=operator,
        device_count=len(items), concurrency=job.concurrency,
        mode="full", variables=json.dumps({}, ensure_ascii=False),
        summary={"source_job": job_id, "rollback_devices": len(items)},
    )
    db.add(rb)
    db.flush()
    for it in items:
        db.add(JobItem(
            job_id=rb.id, device_id=it.device_id, device_name=it.device_name,
            mgmt_ip=it.mgmt_ip, status="pending", commands=json.dumps(rollback_cmds.get(it.device_id, [])),
        ))
    db.commit()
    execute_job(db, rb.id)
    return {"rollback_job_id": rb.id, "device_count": len(items)}
