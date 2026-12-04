"""批量下管理能力层：作业创建、预演、确认令牌、回滚、日志。"""
from __future__ import annotations

import asyncio
import json
import hashlib
import secrets
import time
from datetime import datetime, timedelta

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


def delete_job(db: Session, job_id: int) -> dict:
    """删除作业记录及其执行轨迹（子项、行级日志、变更前快照）。

    运行中的作业不允许删除，避免后台任务写回已删记录。
    """
    job = get_job(db, job_id)
    # 巡检/备份有自己的记录表，从作业入口删只会留下没有批次的孤儿记录
    if job.type in ("inspect", "backup"):
        raise BizError(JOB_CONFLICT, "巡检记录请在巡检中心删除，备份记录请在备份中心删除")
    # 预演（dryrun）没有碰过设备，也没有后台任务在写它，允许删除；
    # 之前把它和 running 一起锁死，导致"预演完不想执行了，既删不掉，
    # 设备又被判定为忙，后面所有作业都提交不上去"的死锁。
    if job.status in ("pending", "running", "confirmed"):
        raise BizError(JOB_CONFLICT, "运行中或待执行的作业不能删除，请先等待完成或中止")
    items = db.query(JobItem).filter(JobItem.job_id == job_id).all()
    item_ids = [i.id for i in items]
    counts = {"items": len(item_ids), "logs": 0, "snapshots": 0}
    if item_ids:
        counts["logs"] = db.query(JobLog).filter(JobLog.job_item_id.in_(item_ids)).delete(
            synchronize_session=False)
    snap_ids = [i.snapshot_id for i in items if i.snapshot_id]
    if snap_ids:
        counts["snapshots"] = db.query(Snapshot).filter(Snapshot.id.in_(snap_ids)).delete(
            synchronize_session=False)
    db.query(JobItem).filter(JobItem.job_id == job_id).delete(synchronize_session=False)
    db.delete(job)
    db.commit()
    # 清理内存中的 SSE 流，避免续推已删作业
    try:
        from app.common.sse import bus
        bus._streams.pop(job_id, None)
    except Exception:
        pass
    return counts


def _merge_variables(db: Session, extra: dict) -> dict:
    """全局变量 + 本次作业显式变量（用于校验与指纹，不落库）。"""
    variables: dict = {}
    for v in db.query(TemplateVar).filter(TemplateVar.scope == "global").all():
        variables[v.key] = v.value
    variables.update(extra or {})
    return variables


def _variables_for_device(db: Session, device: Device, explicit: dict) -> dict:
    """三层变量合并：全局 < 分组 < 设备级 < 本次作业显式变量。

    之前的实现把所有分组/设备级变量一次性合并成一份，结果 A 设备的
    设备级变量会覆盖到 B 设备上（谁最后查出来谁生效），分层等于没做。
    这里按目标设备逐个叠加：只取该设备所属分组、以及该设备自己的变量。
    """
    variables: dict = {}
    for v in db.query(TemplateVar).filter(TemplateVar.scope == "global").all():
        variables[v.key] = v.value
    group_ids = {str(g) for g in (device.group_ids or [])}
    for v in db.query(TemplateVar).filter(TemplateVar.scope == "group").all():
        if v.scope_id in group_ids:
            variables[v.key] = v.value
    for v in db.query(TemplateVar).filter(
        TemplateVar.scope == "device", TemplateVar.scope_id == str(device.id)
    ).all():
        variables[v.key] = v.value
    variables.update(explicit or {})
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
    runnable = []
    for d in devices:
        if not d.credential_id:
            blockers.append(f"{d.name}: 未绑定凭证")
        else:
            runnable.append(d)
    # 无凭证的设备一定失败，直接排除在作业外；全都没有凭证时直接拒绝，
    # 避免"创建成功、执行全红"这种让人以为平台坏了的假失败。
    if not runnable:
        raise BizError(1001, "所选设备均未配置 SSH 凭证，无法下发：" + "；".join(blockers[:5]))
    # 同设备正在执行的作业：只算真的在跑（已经连上设备、正在灌配置/备份）。
    # dryrun 只是本地的命令渲染，不会碰设备，不能算占用——否则预演一次就
    # 把设备锁死，用户必须等预演作业过期才能再发新作业。
    # join Job 是为了排除已被删除作业残留的孤儿子项。
    running_items = (db.query(JobItem)
                     .join(Job, Job.id == JobItem.job_id)
                     .filter(JobItem.device_id.in_([d.id for d in runnable]),
                             JobItem.status.in_(["running", "backup"]),
                             Job.status.in_(["confirmed", "running"]))
                     .all())
    if running_items:
        busy = {i.device_id for i in running_items}
        blockers.append(f"{len(busy)} 台设备有正在执行的作业，已跳过")
        runnable = [d for d in runnable if d.id not in busy]
        if not runnable:
            raise BizError(JOB_CONFLICT, "目标设备都在执行其它作业，请稍后再试")

    tmpl = db.query(Template).filter(Template.id == payload.get("template_id")).first()
    if not tmpl:
        raise BizError(1001, "模板不存在")

    # 幂等保护：同一模板 + 同一批设备 + 同一组（全局+显式）变量，60 秒内重复提交
    # 直接复用上一次的作业，而不是新建一条（双击提交、返回上一步重进都属于这种情况）。
    # 旧实现用 hash(str(recent.variables)) 比较，两边串格式永远不同，而且 hash() 每个进程都变，
    # 这道保护从来没生效过，用户会看到两个一模一样的作业同时跑。
    explicit_vars = payload.get("variables", {}) or {}
    fp = _fingerprint(tmpl.id, [d.id for d in runnable], _merge_variables(db, explicit_vars),
                      bool(payload.get("danger_enabled", False)))
    since = datetime.now() - timedelta(seconds=60)
    recent = (db.query(Job)
              .filter(Job.template_id == tmpl.id, Job.created_at >= since,
                      Job.status.in_(["pending", "dryrun", "confirmed", "running"]))
              .order_by(Job.id.desc()).limit(10).all())
    for r in recent:
        rv = r.variables
        if isinstance(rv, str):
            try:
                rv = json.loads(rv)
            except Exception:
                rv = {}
        if (rv or {}).get("_fingerprint") == fp:
            return {
                "job_id": r.id, "device_count": r.device_count, "blockers": blockers,
                "skipped": len(devices) - len(runnable), "reused": True,
                "need_confirm": r.device_count > settings.DANGER_THRESHOLD,
            }

    job = Job(
        type=payload.get("type", "deploy"),
        status="pending",
        template_id=tmpl.id, template_version=tmpl.version,
        operator=operator, device_count=len(runnable),
        concurrency=min(30, max(1, payload.get("concurrency", settings.JOB_CONCURRENCY))),
        danger_enabled=bool(payload.get("danger_enabled", False)),
        mode=payload.get("mode", "gray"),
        variables={**explicit_vars, "_fingerprint": fp},
    )
    db.add(job)
    db.flush()
    for d in runnable:
        db.add(JobItem(
            job_id=job.id, device_id=d.id, device_name=d.name, mgmt_ip=d.mgmt_ip,
            status="pending",
        ))
    db.commit()
    db.refresh(job)
    return {
        "job_id": job.id, "device_count": job.device_count,
        "blockers": blockers, "skipped": len(devices) - len(runnable),
        "need_confirm": job.device_count > settings.DANGER_THRESHOLD,
    }


def _fingerprint(template_id: int, device_ids: list[int], variables: dict,
                 danger_enabled: bool = False) -> str:
    """幂等指纹：模板 + 设备集合 + 变量 + 危险命令授权，稳定哈希（不随进程盐值变化）。"""
    raw = json.dumps({
        "t": template_id,
        "d": sorted(int(x) for x in device_ids),
        "v": {k: str(v) for k, v in sorted(variables.items()) if not str(k).startswith("_")},
        "danger": bool(danger_enabled),
    }, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def dry_run(db: Session, job_id: int) -> dict:
    """预演：逐台渲染命令 + 抓当前配置生成 diff，不落设备。"""
    job = get_job(db, job_id)
    tmpl = db.query(Template).filter(Template.id == job.template_id).first()
    variables = json.loads(job.variables) if isinstance(job.variables, str) else (job.variables or {})
    # 只把本次显式变量往下传；全局/分组/设备级变量在按设备渲染时再叠加，
    # 否则设备级变量会被全局值盖掉（也是之前"三层变量"失效的原因之一）。
    explicit = {k: v for k, v in variables.items() if not str(k).startswith("_")}
    errs = validate_schema(tmpl.schema or {}, _merge_variables(db, explicit))
    if errs:
        raise BizError(1004, "变量校验失败: " + "; ".join(errs))

    items = db.query(JobItem).filter(JobItem.job_id == job_id).all()
    commands: dict[int, list[str]] = {}
    danger_cmds: list[str] = []
    total_changes = 0

    for it in items:
        dev = db.query(Device).filter(Device.id == it.device_id).first()
        if not dev:
            it.status = "failed"
            it.error = "设备已删除"
            continue
        # 三层变量按设备叠加：分组变量只作用于该设备所属分组，设备级变量只作用于自己
        v = _variables_for_device(db, dev, explicit)
        v.update({"mgmt_ip": dev.mgmt_ip, "hostname": dev.name})
        cmds = render(tmpl.body or "", v)
        warns = syntax_check(cmds)
        if warns:
            raise BizError(1004, "; ".join(warns))
        dangers = is_danger(cmds)
        if dangers and not job.danger_enabled:
            danger_cmds.extend(dangers)
        commands[it.device_id] = cmds
        it.commands = cmds
        it.status = "dryrun"
        it.diff = "\n".join(f"+ {c}" for c in cmds)
        total_changes += len(cmds)

    # 危险命令（reboot/reset/delete…）未显式授权时不允许走到执行，
    # 之前只是把清单放进 summary，用户点执行照样放过。
    if danger_cmds and not job.danger_enabled:
        job.status = "dryrun"
        db.commit()
        raise BizError(
            NEED_CONFIRM,
            "检测到危险命令，需勾选「允许执行危险命令」后重新预演：" +
            "；".join(sorted(set(danger_cmds))[:5]),
            428,
        )

    # 生成确认令牌（10 分钟有效，一次性）
    token = secrets.token_urlsafe(24)
    job.confirm_token = token
    job.confirm_expire_at = (datetime.now() + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
    job.status = "dryrun"
    job.summary = {
        "device_count": len(items), "command_count": total_changes,
        "danger_count": len(danger_cmds), "danger_commands": danger_cmds[:10],
        "template": tmpl.name, "template_version": tmpl.version,
    }
    db.commit()
    return {
        "token": token,
        "expire_at": job.confirm_expire_at,
        "summary": job.summary,
        "items": [{
            "device_id": it.device_id, "device_name": it.device_name,
            "commands": json.loads(it.commands) if isinstance(it.commands, str) else it.commands,
            "diff": it.diff,
        } for it in items[:20]],
    }


def confirm_job(db: Session, job_id: int, token: str, operator: str) -> None:
    """确认执行：校验令牌（10 分钟 + 一次性）。"""
    job = get_job(db, job_id)
    if not job.confirm_token or job.confirm_token != token:
        raise BizError(NEED_CONFIRM, "确认令牌无效或已使用，请重新预演", 428)
    if job.confirm_expire_at:
        try:
            expire = datetime.strptime(job.confirm_expire_at, "%Y-%m-%d %H:%M:%S")
            if datetime.now() > expire:
                job.confirm_token = ""
                db.commit()
                raise BizError(NEED_CONFIRM, "确认已超过 10 分钟有效期，请重新预演", 428)
        except ValueError:
            pass
    job.status = "confirmed"
    job.confirm_token = ""
    job.confirm_expire_at = ""
    db.commit()


def execute_job(db: Session, job_id: int) -> None:
    """提交作业到异步队列，返回 202。"""
    from app.engine.queue import queue
    job = get_job(db, job_id)
    if job.status not in ("confirmed", "pending"):
        raise BizError(JOB_CONFLICT, f"作业当前状态为 {job.status}，不允许执行")
    # 预演未做则自动补做
    if job.status == "pending":
        dry_run(db, job_id)
        job = get_job(db, job_id)
    priority = 1 if job.mode == "gray" else 5
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # 没有事件循环时以前是静默 pass，接口返回"已提交"但作业永远不动。
        # 宁可明确报错，也不能假装成功。
        raise BizError(5000, "作业队列不可用（未运行在异步事件循环中）", 500)
    loop.create_task(queue.submit(job_id, job.type, priority))


def resume_job(db: Session, job_id: int) -> dict:
    """断点续跑：只把失败/中断的设备和脚本重新排队，已成功的保留。

    适用场景：服务重启中断、单台设备网络抖动、灰度中止后补跑。
    """
    job = get_job(db, job_id)
    if job.status in ("pending", "confirmed", "dryrun", "running"):
        raise BizError(JOB_CONFLICT, "作业还在排队或执行中，无需续跑")
    items = db.query(JobItem).filter(
        JobItem.job_id == job_id, JobItem.status.in_(["failed", "pending", "running", "skipped"])
    ).all()
    if not items:
        raise BizError(JOB_CONFLICT, "没有需要续跑的设备（全部已成功）")
    for it in items:
        it.status = "pending"
        it.error = ""
    job.status = "confirmed"
    job.finished_at = ""
    db.commit()
    from app.engine.queue import queue  # 局部导入，避免模块级循环依赖
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        raise BizError(5000, "作业队列不可用（未运行在异步事件循环中）", 500)
    loop.create_task(queue.submit(job_id, job.type, 3))
    return {"job_id": job_id, "resume_devices": len(items)}


def abort_job(db: Session, job_id: int) -> dict:
    """主动中止作业：给排队中/执行中/已确认待执行的作业一个出口。

    以前只有 worker 内部的灰度/熔断会中止，用户自己没有任何取消入口：
    确认之后不想执行了，作业既不能执行完也不能删（删除只允许终态），
    只能一直挂着。这里按状态分两种处理：
    - 还没真正连设备（pending/dryrun/confirmed）：直接落 aborted，子项标 skipped；
    - 正在执行（running）：只发中止信号，由 worker 在下一台设备前收敛，
      避免和后台任务同时改状态把结果写花。
    """
    job = get_job(db, job_id)
    if job.status in ("success", "partial", "failed", "aborted"):
        raise BizError(JOB_CONFLICT, f"作业已结束（{job.status}），无需中止")
    from app.engine.queue import queue
    queue.request_cancel(job_id)
    if job.status == "running":
        db.commit()
        return {"job_id": job_id, "status": "aborting",
                "message": "已发送中止指令，当前设备执行完即停止"}
    job.status = "aborted"
    job.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    summary = job.summary if isinstance(job.summary, dict) else {}
    job.summary = {**summary, "abort_reason": "用户手动中止"}
    skipped = db.query(JobItem).filter(
        JobItem.job_id == job_id, JobItem.status.in_(["pending", "dryrun"])
    ).update({"status": "skipped", "error": "用户手动中止"}, synchronize_session=False)
    queue.clear_cancel(job_id)
    db.commit()
    return {"job_id": job_id, "status": "aborted", "skipped": skipped}


def get_job_detail(db: Session, job_id: int) -> dict:
    job = get_job(db, job_id)
    items = db.query(JobItem).filter(JobItem.job_id == job_id).order_by(JobItem.id).all()
    summary = job.summary or {}
    retryable = [i for i in items if i.status in ("failed", "pending", "running", "skipped")]
    return {
        "id": job.id, "type": job.type, "status": job.status,
        "template_id": job.template_id, "template_version": job.template_version,
        "operator": job.operator, "device_count": job.device_count,
        "success_count": job.success_count, "fail_count": job.fail_count,
        "concurrency": job.concurrency, "mode": job.mode,
        "summary": summary,
        "abort_reason": summary.get("abort_reason", ""),
        "can_resume": job.status in ("failed", "partial", "aborted") and bool(retryable),
        "retryable_count": len(retryable),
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
        # 支持逗号分隔的多类型（如 "deploy,rollback"）：
        # 配置下发页面只看下发与回滚作业，巡检/备份进度留在各自中心。
        types = [t.strip() for t in job_type.split(",") if t.strip()]
        if len(types) == 1:
            q = q.filter(Job.type == types[0])
        elif types:
            q = q.filter(Job.type.in_(types))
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


def job_timeline(db: Session, job_id: int) -> list[dict]:
    """作业命令回放时间轴：按子项聚合交互日志。

    供前端播放命令下发进度（send/recv/info 逐条），不改动现有日志结构。
    """
    get_job(db, job_id)
    items = db.query(JobItem).filter(JobItem.job_id == job_id).order_by(JobItem.id).all()
    result = []
    for it in items:
        rows = db.query(JobLog).filter(JobLog.job_item_id == it.id).order_by(JobLog.seq).all()
        result.append({
            "item_id": it.id,
            "device_id": it.device_id,
            "device_name": it.device_name,
            "mgmt_ip": it.mgmt_ip,
            "status": it.status,
            "error": it.error or "",
            "commands": (json.loads(it.commands) if isinstance(it.commands, str)
                         else (it.commands or [])),
            "logs": [{
                "seq": r.seq, "direction": r.direction,
                "content": r.content, "created": r.created_at or "",
            } for r in rows],
        })
    return result


async def rollback(db: Session, job_id: int, operator: str) -> dict:
    """一键回滚：优先用模板的结构化回滚正文，否则按已下发命令生成 undo。

    注意这是"尽力回滚"：不改动设备上本次未涉及的配置，也不做快照整份覆盖
    （整份覆盖会把别人后来加的策略一起抹掉，风险更大）。
    """
    job = get_job(db, job_id)
    items = db.query(JobItem).filter(JobItem.job_id == job_id).all()
    tmpl = db.query(Template).filter(Template.id == job.template_id).first() if job.template_id else None
    base_vars = job.variables if isinstance(job.variables, dict) else {}
    base_vars = {k: v for k, v in (base_vars or {}).items() if not str(k).startswith("_")}

    rollback_cmds: dict[int, list[str]] = {}
    for it in items:
        if it.status not in ("success", "failed"):
            continue
        cmds = json.loads(it.commands) if isinstance(it.commands, str) else (it.commands or [])
        if not cmds:
            continue
        cmds_for_dev: list[str] = []
        # 1) 模板写了结构化回滚正文：按设备变量渲染（最准确）
        if tmpl and (tmpl.rollback_body or "").strip():
            dev = db.query(Device).filter(Device.id == it.device_id).first()
            v = _variables_for_device(db, dev, base_vars) if dev else dict(base_vars)
            if dev:
                v.update({"mgmt_ip": dev.mgmt_ip, "hostname": dev.name})
            try:
                cmds_for_dev = render(tmpl.rollback_body, v)
            except Exception:
                cmds_for_dev = []
        # 2) 否则按命令生成 undo
        if not cmds_for_dev:
            cmds_for_dev = make_rollback(cmds, "", {})
        if cmds_for_dev:
            rollback_cmds[it.device_id] = cmds_for_dev

    target_items = [it for it in items if rollback_cmds.get(it.device_id)]
    if not target_items:
        raise BizError(1001, "没有可回滚的设备：本作业没有成功下发的命令")

    rb = Job(
        type="rollback", status="confirmed", operator=operator,
        device_count=len(target_items), concurrency=job.concurrency,
        mode="full", variables={},
        summary={"source_job": job_id, "rollback_devices": len(target_items)},
    )
    db.add(rb)
    db.flush()
    for it in target_items:
        db.add(JobItem(
            job_id=rb.id, device_id=it.device_id, device_name=it.device_name,
            mgmt_ip=it.mgmt_ip, status="pending", commands=rollback_cmds[it.device_id],
        ))
    db.commit()
    execute_job(db, rb.id)
    return {"rollback_job_id": rb.id, "device_count": len(target_items)}
