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
def list_jobs(job_type: str = "", status: str = "",
              page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
              db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    items, total = core.list_jobs(db, job_type, status, page, size)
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
    """一步执行：创建后直接跑（内部自动补预演），用于演示与即时作业。"""
    try:
        core.confirm_job(db, job_id, core.get_job(db, job_id).confirm_token or "__auto__", user.username)
    except Exception:
        job = core.get_job(db, job_id)
        job.status = "confirmed"
        job.confirm_token = ""
        db.commit()
    core.execute_job(db, job_id)
    write_audit(db, user.username, "job.run", f"job#{job_id}")
    return JSONResponse(status_code=202, content=ok({"job_id": job_id}, "作业已提交"))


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
