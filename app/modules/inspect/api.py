"""批量巡检 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.errors import ok, page as page_resp
from app.common.auth import require_role
from app.modules.inspect import core
from app.modules.audit.core import write_audit

router = APIRouter(prefix="/api/inspect", tags=["批量巡检"])


class ItemIn(BaseModel):
    name: str
    vendor: str = "huawei"
    category: str = "health"
    cmds: list[str] = []
    parse_rule: dict = {}
    judge_rule: dict = {}
    description: str = ""


class TplIn(BaseModel):
    name: str
    role: str = "access"
    item_ids: list[int] = []
    description: str = ""


class RunIn(BaseModel):
    tpl_id: int
    device_ids: list[int] = []
    group_ids: list[int] = []
    concurrency: int = 10


@router.get("/items")
def list_items(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    return ok(core.list_items(db))


@router.post("/items")
def create_item(data: ItemIn, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    i = core.create_item(db, data.model_dump())
    return ok({"id": i.id}, "巡检项已创建")


@router.get("/templates")
def list_tpls(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    return ok(core.list_tpls(db))


@router.post("/templates")
def create_tpl(data: TplIn, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    t = core.create_tpl(db, data.model_dump())
    return ok({"id": t.id}, "巡检模板已创建")


@router.post("/runs")
async def create_run(data: RunIn, db: Session = Depends(get_db), user=Depends(require_role("operator"))):
    result = core.create_run(db, data.model_dump(), user.username)
    from app.engine.queue import queue
    import asyncio
    asyncio.create_task(queue.submit(result["job_id"], "inspect", priority=5))
    write_audit(db, user.username, "inspect.run", f"job#{result['job_id']}",
                f"巡检 {result['device_count']} 台设备")
    return JSONResponse(status_code=202, content=ok(result, "巡检作业已提交"))


@router.get("/runs")
def list_runs(page: int = 1, size: int = 20, db: Session = Depends(get_db),
              _=Depends(require_role("observer"))):
    items, total = core.list_runs(db, page, size)
    return page_resp([{
        "id": r.id, "job_id": r.job_id, "tpl_id": r.tpl_id, "status": r.status,
        "total": r.total, "normal": r.normal, "attention": r.attention,
        "abnormal": r.abnormal, "unreachable": r.unreachable,
        "created_at": r.created_at.isoformat() if r.created_at else "",
    } for r in items], total, page, size)


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    return ok(core.run_detail(db, run_id))


@router.post("/runs/{run_id}/report")
def make_report(run_id: int, db: Session = Depends(get_db), _=Depends(require_role("operator"))):
    path = core.generate_report(db, run_id)
    return ok({"path": path}, "报告已生成")


@router.get("/runs/{run_id}/report")
def view_report(run_id: int, db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    from app.modules.inspect.models import InspectRun
    run = db.query(InspectRun).filter(InspectRun.id == run_id).first()
    if not run or not run.report_path:
        path = core.generate_report(db, run_id)
    else:
        path = run.report_path
    return FileResponse(path, media_type="text/html")
