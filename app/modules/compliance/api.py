"""合规基线 API：基线/规则管理、比对作业、结果与 HTML 报告。"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.auth import require_role
from app.common.db import get_db
from app.common.errors import page as page_resp, ok
from app.modules.audit.core import write_audit
from app.modules.compliance import core

router = APIRouter(prefix="/api/compliance", tags=["合规基线"])


class BaselineIn(BaseModel):
    name: str
    category: str = "custom"
    vendor: str = "all"
    version: str = "1.0"
    description: str = ""


class RuleIn(BaseModel):
    baseline_id: int
    name: str
    check_type: str = "presence"
    expect: str = ""
    severity: str = "medium"
    fix_command: str = ""
    description: str = ""
    enabled: bool = True


class RunIn(BaseModel):
    baseline_id: int
    device_ids: list[int] = []
    group_ids: list[int] = []
    concurrency: int = 10


# ---------------- 基线 ----------------
@router.get("/baselines")
def list_baselines(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    return ok(core.list_baselines(db))


@router.post("/baselines")
def create_baseline(data: BaselineIn, db: Session = Depends(get_db),
                    _=Depends(require_role("admin"))):
    b = core.create_baseline(db, data.model_dump())
    return ok({"id": b.id}, "基线已创建")


@router.delete("/baselines/{baseline_id}")
def delete_baseline(baseline_id: int, db: Session = Depends(get_db),
                    _=Depends(require_role("admin"))):
    core.delete_baseline(db, baseline_id)
    return ok(None, "基线已删除")


@router.post("/baselines/{baseline_id}/toggle")
def toggle_baseline(baseline_id: int, enabled: bool = True, db: Session = Depends(get_db),
                    _=Depends(require_role("admin"))):
    core.toggle_baseline(db, baseline_id, enabled)
    return ok(None, "基线状态已更新")


# ---------------- 规则 ----------------
@router.get("/rules")
def list_rules(baseline_id: int | None = None, db: Session = Depends(get_db),
               _=Depends(require_role("observer"))):
    return ok(core.list_rules(db, baseline_id))


@router.post("/rules")
def create_rule(data: RuleIn, db: Session = Depends(get_db),
                _=Depends(require_role("admin"))):
    r = core.create_rule(db, data.model_dump())
    return ok({"id": r.id}, "规则已创建")


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(get_db),
                _=Depends(require_role("admin"))):
    core.delete_rule(db, rule_id)
    return ok(None, "规则已删除")


# ---------------- 比对作业 ----------------
@router.post("/runs")
async def create_run(data: RunIn, db: Session = Depends(get_db),
                     user=Depends(require_role("operator"))):
    result = core.create_run(db, data.model_dump(), user.username)
    from app.engine.queue import queue
    asyncio.create_task(queue.submit(result["job_id"], "compliance", priority=5))
    write_audit(db, user.username, "compliance.run", f"job#{result['job_id']}",
                f"基线#{data.baseline_id} 比对 {result['device_count']} 台设备")
    return JSONResponse(status_code=202, content=ok(result, "基线比对作业已提交"))


@router.get("/runs")
def list_runs(page: int = 1, size: int = 20, db: Session = Depends(get_db),
              _=Depends(require_role("observer"))):
    items, total = core.list_runs(db, page, size)
    return page_resp([{
        "id": r.id, "job_id": r.job_id, "baseline_id": r.baseline_id,
        "baseline_name": r.baseline_name, "status": r.status, "total": r.total,
        "passed": r.passed, "failed": r.failed, "unreachable": r.unreachable,
        "score": r.score,
        "created_at": r.created_at.isoformat() if r.created_at else "",
    } for r in items], total, page, size)


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    return ok(core.run_detail(db, run_id))


@router.post("/runs/{run_id}/report")
def make_report(run_id: int, db: Session = Depends(get_db),
                _=Depends(require_role("operator"))):
    return ok({"path": core.generate_report(db, run_id)}, "报告已生成")


@router.get("/runs/{run_id}/report")
def view_report(run_id: int, db: Session = Depends(get_db),
                _=Depends(require_role("observer"))):
    from app.modules.compliance.models import ComplianceRun
    run = db.query(ComplianceRun).filter(ComplianceRun.id == run_id).first()
    if not run or not run.report_path:
        path = core.generate_report(db, run_id)
    else:
        path = run.report_path
    return FileResponse(path, media_type="text/html")
