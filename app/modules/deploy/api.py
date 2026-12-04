"""批量下发 API：三段式变更（预演—确认—执行）+ 作业查询 + SSE + 回滚。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.errors import ok, page as page_resp
from app.common.auth import require_role
from app.common.sse import bus
from app.modules.deploy import core
from app.modules.audit.core import write_audit

router = APIRouter(prefix="/api/jobs", tags=["批量下发"])


class JobIn(BaseModel):
    type: str = "deploy"
    template_id: int
    device_ids: list[int] = []
    group_ids: list[int] = []
    variables: dict = {}
    concurrency: int = 5
    danger_enabled: bool = False
    mode: str = "gray"


@router.post("")
async def create_job(data: JobIn, db: Session = Depends(get_db), user=Depends(require_role("operator"))):
    result = core.create_job(db, data.model_dump(), user.username)
    write_audit(db, user.username, "job.create", f"job#{result['job_id']}",
                f"影响 {result['device_count']} 台设备")
    return JSONResponse(status_code=202, content=ok(result, "作业已创建"))


@router.get("")
def list_jobs(type: str = "", job_type: str = "", status: str = "",
              page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
              db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    # 前端用 ?type=，历史调用用 ?job_type=，两者都收；支持逗号分隔多类型
    items, total = core.list_jobs(db, job_type or type, status, page, size)
    return page_resp([{
        "id": j.id, "type": j.type, "status": j.status, "operator": j.operator,
        "device_count": j.device_count, "success_count": j.success_count,
        "fail_count": j.fail_count, "mode": j.mode,
        "created_at": j.created_at.isoformat() if j.created_at else "",
        "finished_at": j.finished_at,
    } for j in items], total, page, size)


@router.get("/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    return ok(core.get_job_detail(db, job_id))


@router.delete("/{job_id}")
def delete_job(job_id: int, db: Session = Depends(get_db),
               user=Depends(require_role("operator"))):
    """删除作业记录及执行轨迹（子项/日志/快照），带审计。"""
    counts = core.delete_job(db, job_id)
    write_audit(db, user.username, "job.delete", f"job#{job_id}",
                f"清理 {counts['items']} 子项 / {counts['logs']} 日志 / {counts['snapshots']} 快照")
    return ok(counts, "作业记录已删除")


@router.post("/{job_id}/dryrun")
def dry_run(job_id: int, db: Session = Depends(get_db), user=Depends(require_role("operator"))):
    result = core.dry_run(db, job_id)
    write_audit(db, user.username, "job.dryrun", f"job#{job_id}")
    return ok(result, "预演完成（未落设备）")


class ConfirmIn(BaseModel):
    token: str


@router.post("/{job_id}/confirm")
def confirm_job(job_id: int, data: ConfirmIn, db: Session = Depends(get_db),
                user=Depends(require_role("admin"))):
    core.confirm_job(db, job_id, data.token, user.username)
    write_audit(db, user.username, "job.confirm", f"job#{job_id}")
    return ok(message="已确认，可执行")


@router.post("/{job_id}/execute")
async def execute_job(job_id: int, db: Session = Depends(get_db),
                      user=Depends(require_role("admin"))):
    core.execute_job(db, job_id)
    write_audit(db, user.username, "job.execute", f"job#{job_id}")
    return JSONResponse(status_code=202, content=ok({"job_id": job_id}, "作业已提交执行"))


@router.post("/{job_id}/run")
async def run_job(job_id: int, db: Session = Depends(get_db),
                  user=Depends(require_role("admin"))):
    """一步执行：预演 -> 确认 -> 执行（管理员走快捷通道，仍保留危险命令拦截）。

    旧实现是先 confirm 失败再强行置 confirmed，结果跳过了预演，
    子项 commands 为空，作业"成功"但设备上什么都没下发。
    """
    job = core.get_job(db, job_id)
    if job.status == "pending":
        core.dry_run(db, job_id)  # 渲染命令；危险命令未授权会在这里抛 428
        job = core.get_job(db, job_id)
    if job.status in ("pending", "dryrun"):
        job.status = "confirmed"
        job.confirm_token = ""
        job.confirm_expire_at = ""
        db.commit()
    core.execute_job(db, job_id)
    write_audit(db, user.username, "job.run", f"job#{job_id}")
    return JSONResponse(status_code=202, content=ok({"job_id": job_id}, "作业已提交"))


@router.post("/{job_id}/abort")
async def abort_job(job_id: int, db: Session = Depends(get_db),
                    user=Depends(require_role("operator"))):
    """主动中止：排队中/预演后待执行/执行中的作业都可以停掉。"""
    result = core.abort_job(db, job_id)
    write_audit(db, user.username, "job.abort", f"job#{job_id}", result.get("status", ""))
    await bus.publish(job_id, "aborted", {
        "reason": result.get("message") or "用户手动中止",
        "status": result.get("status"),
    })
    return ok(result, result.get("message") or "作业已中止")


@router.post("/{job_id}/resume")
async def resume_job(job_id: int, db: Session = Depends(get_db),
                     user=Depends(require_role("operator"))):
    """断点续跑：只补跑失败/中断的设备，已成功的不重做。"""
    result = core.resume_job(db, job_id)
    write_audit(db, user.username, "job.resume", f"job#{job_id}",
                f"续跑 {result['resume_devices']} 台设备")
    return JSONResponse(status_code=202, content=ok(result, "续跑作业已提交"))


@router.post("/{job_id}/rollback")
async def rollback_job(job_id: int, db: Session = Depends(get_db),
                       user=Depends(require_role("admin"))):
    result = await core.rollback(db, job_id, user.username)
    write_audit(db, user.username, "job.rollback", f"job#{job_id}", f"回滚作业 #{result['rollback_job_id']}")
    return JSONResponse(status_code=202, content=ok(result, "回滚作业已创建"))


@router.get("/{job_id}/stream")
async def stream(job_id: int, last_event_id: int = Query(0, ge=0),
                 _=Depends(require_role("observer"))):
    return await bus.stream_response(job_id, last_event_id)


@router.get("/items/{item_id}/logs")
def logs(item_id: int, since_seq: int = 0, db: Session = Depends(get_db),
         _=Depends(require_role("observer"))):
    return ok(core.job_logs(db, item_id, since_seq))


@router.get("/{job_id}/timeline")
def job_timeline(job_id: int, db: Session = Depends(get_db),
                 _=Depends(require_role("observer"))):
    """命令下发回放时间轴：按作业聚合所有子项的交互日志。

    返回 [{device_id, device_name, logs:[{seq,direction,content,created}]}]，
    供前端逐条播放命令下发进度。
    """
    return ok(core.job_timeline(db, job_id))
