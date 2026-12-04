"""批量巡检 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.download import XLSX_MEDIA, ZIP_MEDIA, attachment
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
    device_ids: list[int] = []
    item_ids: list[int] = []      # 直接选择的巡检脚本；为空时从 tpl_id 模板带入
    tpl_id: int | None = None     # 可选：模板快捷载入脚本
    group_ids: list[int] = []
    concurrency: int = 10


@router.get("/items")
def list_items(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    return ok(core.list_items(db))


@router.post("/items")
def create_item(data: ItemIn, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    i = core.create_item(db, data.model_dump())
    return ok({"id": i.id}, "巡检项已创建")


@router.put("/items/{item_id}")
def update_item(item_id: int, data: ItemIn, db: Session = Depends(get_db),
                _=Depends(require_role("admin"))):
    i = core.update_item(db, item_id, data.model_dump())
    return ok({"id": i.id}, "巡检脚本已保存")


@router.delete("/items/{item_id}")
def delete_item(item_id: int, db: Session = Depends(get_db),
                _=Depends(require_role("admin"))):
    core.delete_item(db, item_id)
    return ok(None, "巡检脚本已删除")


@router.get("/templates")
def list_tpls(db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    return ok(core.list_tpls(db))


@router.post("/templates")
def create_tpl(data: TplIn, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    t = core.create_tpl(db, data.model_dump())
    return ok({"id": t.id}, "巡检模板已创建")


@router.put("/templates/{tpl_id}")
def update_tpl(tpl_id: int, data: TplIn, db: Session = Depends(get_db),
               _=Depends(require_role("admin"))):
    t = core.update_tpl(db, tpl_id, data.model_dump())
    return ok({"id": t.id}, "巡检模板已保存")


@router.delete("/templates/{tpl_id}")
def delete_tpl(tpl_id: int, db: Session = Depends(get_db),
               _=Depends(require_role("admin"))):
    core.delete_tpl(db, tpl_id)
    return ok(None, "巡检模板已删除")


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


@router.delete("/runs/{run_id}")
def delete_run(run_id: int, db: Session = Depends(get_db),
               user=Depends(require_role("operator"))):
    """删除一批巡检记录及逐项结果、报告文件，带审计。"""
    counts = core.delete_run(db, run_id)
    write_audit(db, user.username, "inspect.delete", f"run#{run_id}",
                f"清理 {counts['results']} 条结果 / {counts['items']} 子项 / {counts['logs']} 日志")
    return ok(counts, "巡检记录已删除")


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


@router.get("/runs/{run_id}/export")
def export_run(run_id: int, db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    """导出巡检数据 Excel：汇总 + 明细 + 异常清单。文件名带批次时间。"""
    content = core.build_export(db, run_id)
    detail = core.run_detail(db, run_id)
    stamp = core.stamp_of(detail["created_at"])
    return attachment(
        content, f"巡检数据_批次{run_id}_{stamp}.xlsx",
        XLSX_MEDIA, f"inspect-run{run_id}-{stamp}.xlsx",
    )


@router.get("/runs/{run_id}/export-zip")
def export_run_zip(run_id: int, db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    """打包巡检结果为 ZIP：每台设备一个纯文本（含元信息、实测值、判定、原始回显）。"""
    content, zh_name, ascii_name = core.build_result_zip(db, run_id)
    return attachment(content, zh_name, ZIP_MEDIA, ascii_name)

