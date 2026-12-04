"""批量巡检能力层：巡检脚本、模板、批次创建、结果汇总、报告与数据导出。"""
from __future__ import annotations

import io
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy.orm import Session

from app.common.errors import NOT_FOUND, JOB_CONFLICT, BizError
from app.config import settings
from app.models import (
    InspectItem, InspectTpl, InspectRun, InspectResult, Device, Job, JobItem, JobLog,
)

STATE_CN = {"normal": "正常", "attention": "关注", "abnormal": "异常", "unreachable": "不可达"}


def list_items(db: Session) -> list[dict]:
    """巡检脚本清单（每个脚本 = 一组采集命令 + 判定规则）。"""
    rows = db.query(InspectItem).order_by(InspectItem.id).all()
    builtin = _builtin_item_names()
    return [{
        "id": i.id, "name": i.name, "vendor": i.vendor, "category": i.category,
        "cmds": i.cmds, "cmd_count": len(i.cmds or []),
        "parse_rule": i.parse_rule, "judge_rule": i.judge_rule,
        "judge_desc": _judge_desc(i.judge_rule or {}),
        "description": i.description,
        "builtin": i.name in builtin,   # 内置脚本：可改规则、不可改名/删除（重启会补回）
    } for i in rows]


def _judge_desc(rule: dict) -> str:
    t = rule.get("type", "")
    if t == "threshold":
        return f"阈值判定：warn≥{rule.get('warn', 70)} / critical≥{rule.get('critical', 85)}"
    if t == "presence":
        return f"存在性判定：期望包含 “{rule.get('expect', '')}”"
    if t == "absence":
        return f"存在性判定：期望不包含 “{rule.get('expect', '')}”"
    if t == "status":
        return "状态判定：检查 down 端口"
    if t == "regex":
        return f"正则判定：命中 “{rule.get('expect') or rule.get('pattern', '')}” 为正常"
    if t == "number":
        return f"数值判定：warn≥{rule.get('warn', 0)} / critical≥{rule.get('critical', 0)}"
    if not t:
        return "仅采集（不判定）"
    return f"自定义判定（{t}）"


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


def _builtin_item_names() -> set[str]:
    from app.modules.inspect.builtins import BUILTIN_SCRIPTS
    return {x["name"] for x in BUILTIN_SCRIPTS}


def update_item(db: Session, item_id: int, data: dict) -> InspectItem:
    i = db.query(InspectItem).filter(InspectItem.id == item_id).first()
    if not i:
        raise BizError(NOT_FOUND, "巡检脚本不存在")
    new_name = data.get("name")
    # 内置脚本按名称幂等写入：一旦改名，重启会补回一条同名旧脚本造成重复。
    if new_name and new_name != i.name and i.name in _builtin_item_names():
        raise BizError(1001, "内置巡检脚本不支持改名（可修改命令与判定规则，或新建一个自定义脚本）")
    for key in ("name", "vendor", "category", "cmds", "parse_rule", "judge_rule", "description"):
        if key in data and data[key] is not None:
            setattr(i, key, data[key])
    db.commit()
    db.refresh(i)
    return i


def delete_item(db: Session, item_id: int) -> InspectItem:
    i = db.query(InspectItem).filter(InspectItem.id == item_id).first()
    if not i:
        raise BizError(NOT_FOUND, "巡检脚本不存在")
    if i.name in _builtin_item_names():
        # 内置脚本每次启动都会按名称补写，删了重启又回来，只能改不能删
        raise BizError(1001, "内置巡检脚本不可删除（重启会自动恢复），可修改其命令与判定规则")
    for t in db.query(InspectTpl).all():
        ids = [x for x in (t.item_ids or []) if int(x) != item_id]
        if len(ids) != len(t.item_ids or []):
            t.item_ids = ids
    db.delete(i)
    db.commit()
    return i


def update_tpl(db: Session, tpl_id: int, data: dict) -> InspectTpl:
    t = db.query(InspectTpl).filter(InspectTpl.id == tpl_id).first()
    if not t:
        raise BizError(NOT_FOUND, "巡检模板不存在")
    for key in ("name", "role", "item_ids", "description"):
        if key in data and data[key] is not None:
            setattr(t, key, data[key])
    db.commit()
    db.refresh(t)
    return t


def delete_tpl(db: Session, tpl_id: int) -> InspectTpl:
    t = db.query(InspectTpl).filter(InspectTpl.id == tpl_id).first()
    if not t:
        raise BizError(NOT_FOUND, "巡检模板不存在")
    db.delete(t)
    db.commit()
    return t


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
    """创建巡检作业：先选设备、再选脚本（可直接选脚本或由模板带入）。"""
    item_ids = [int(x) for x in (payload.get("item_ids") or [])]
    tpl_id = payload.get("tpl_id")
    tpl = db.query(InspectTpl).filter(InspectTpl.id == tpl_id).first() if tpl_id else None
    tpl_name = tpl.name if tpl else ""
    if not item_ids and tpl:
        item_ids = [int(x) for x in (tpl.item_ids or [])]
    if not item_ids:
        raise BizError(1001, "请选择巡检脚本")

    items = db.query(InspectItem).filter(InspectItem.id.in_(item_ids)).all()
    if not items:
        raise BizError(1001, "巡检脚本不存在或已被删除")
    item_ids = [i.id for i in items]

    device_ids = [int(x) for x in (payload.get("device_ids") or [])]
    group_ids = payload.get("group_ids") or []
    if not device_ids and group_ids:
        for d in db.query(Device).filter(Device.deleted == False).all():  # noqa: E712
            if set(d.group_ids or []) & set(group_ids):
                device_ids.append(d.id)
    if not device_ids:
        raise BizError(1001, "请选择巡检设备")
    devices = db.query(Device).filter(
        Device.id.in_(device_ids), Device.deleted == False,  # noqa: E712
    ).all()
    if not devices:
        raise BizError(1001, "所选设备不存在或已删除")

    # 范围快照写入 scope，作业执行器据此取脚本；不新增表字段，兼容存量库。
    scope = {
        "device_ids": [d.id for d in devices],
        "item_ids": item_ids,
        "tpl_id": tpl.id if tpl else 0,
        "tpl_name": tpl_name,
        "concurrency": min(30, max(1, int(payload.get("concurrency", 10)))),
        "operator": operator,
    }
    job = Job(
        type="inspect", status="pending", operator=operator,
        device_count=len(devices), concurrency=scope["concurrency"],
    )
    db.add(job)
    db.flush()
    run = InspectRun(
        job_id=job.id, tpl_id=tpl.id if tpl else 0, scope=scope,
        status="pending", total=len(devices),
    )
    db.add(run)
    db.flush()
    for d in devices:
        db.add(JobItem(job_id=job.id, device_id=d.id, device_name=d.name, mgmt_ip=d.mgmt_ip))
    db.commit()
    return {
        "job_id": job.id, "run_id": run.id,
        "device_count": len(devices), "item_count": len(items),
    }


def delete_run(db: Session, run_id: int) -> dict:
    """删除一批巡检记录：批次、逐项结果、报告文件，以及它的底层作业轨迹。

    运行中的批次不允许删除——后台任务还在往结果表写，删了会写回孤儿记录。
    """
    run = db.query(InspectRun).filter(InspectRun.id == run_id).first()
    if not run:
        raise BizError(NOT_FOUND, "巡检批次不存在")
    if run.status in ("pending", "running"):
        raise BizError(JOB_CONFLICT, "巡检正在执行，不能删除；请等它跑完再删")

    counts = {"results": 0, "items": 0, "logs": 0}
    counts["results"] = db.query(InspectResult).filter(
        InspectResult.run_id == run_id).delete(synchronize_session=False)

    # 底层作业一并清掉，否则作业表会留下一条没有批次的孤儿记录
    if run.job_id:
        item_ids = [i.id for i in db.query(JobItem).filter(JobItem.job_id == run.job_id).all()]
        if item_ids:
            counts["logs"] = db.query(JobLog).filter(
                JobLog.job_item_id.in_(item_ids)).delete(synchronize_session=False)
        counts["items"] = db.query(JobItem).filter(
            JobItem.job_id == run.job_id).delete(synchronize_session=False)
        db.query(Job).filter(Job.id == run.job_id).delete(synchronize_session=False)

    # HTML 报告是生成物，跟着批次一起删
    if run.report_path:
        try:
            from pathlib import Path
            p = Path(run.report_path)
            if p.is_file():
                p.unlink()
        except OSError:
            pass

    db.delete(run)
    db.commit()
    return counts


def list_runs(db: Session, page: int = 1, size: int = 20) -> tuple[list[InspectRun], int]:
    q = db.query(InspectRun)
    total = q.count()
    items = q.order_by(InspectRun.id.desc()).offset((page - 1) * size).limit(size).all()
    return items, total


def run_detail(db: Session, run_id: int) -> dict:
    run = db.query(InspectRun).filter(InspectRun.id == run_id).first()
    if not run:
        raise BizError(NOT_FOUND, "巡检批次不存在")
    scope = run.scope or {}
    job = db.query(Job).filter(Job.id == run.job_id).first() if run.job_id else None
    device_ids = scope.get("device_ids") or []
    item_ids = scope.get("item_ids") or []
    devices = db.query(Device).filter(Device.id.in_(device_ids)).all() if device_ids else []
    device_map = {d.id: d for d in devices}
    items = db.query(InspectItem).filter(InspectItem.id.in_(item_ids)).all() if item_ids else []

    results = db.query(InspectResult).filter(InspectResult.run_id == run_id).order_by(InspectResult.id).all()
    return {
        "id": run.id, "job_id": run.job_id, "tpl_id": run.tpl_id,
        "status": run.status, "total": run.total, "normal": run.normal,
        "attention": run.attention, "abnormal": run.abnormal,
        "unreachable": run.unreachable, "report_path": run.report_path,
        "operator": scope.get("operator") or (job.operator if job else ""),
        "tpl_name": scope.get("tpl_name", ""),
        "created_at": run.created_at.isoformat() if run.created_at else "",
        "finished_at": job.finished_at if job and job.finished_at else "",
        "devices": [{"id": d.id, "name": d.name, "mgmt_ip": d.mgmt_ip,
                     "vendor": d.vendor, "role": d.role} for d in devices],
        "items": [{"id": i.id, "name": i.name, "category": i.category,
                   "cmds": i.cmds, "description": i.description} for i in items],
        "results": [{
            "id": r.id, "device_id": r.device_id, "device_name": r.device_name,
            "device_ip": device_map.get(r.device_id).mgmt_ip if device_map.get(r.device_id) else "",
            "item_id": r.item_id, "item_name": r.item_name,
            "state": r.state, "value": r.value, "message": r.message,
            "raw": r.raw, "degraded": r.degraded,
            "created_at": r.created_at.isoformat() if r.created_at else "",
        } for r in results],
    }


def generate_report(db: Session, run_id: int) -> str:
    """生成 HTML 巡检报告，落文件，返回路径。"""
    from html import escape
    from pathlib import Path
    detail = run_detail(db, run_id)
    rows = "".join(
        f"<tr class='{escape(r['state'])}'><td>{escape(r['device_name'])}</td>"
        f"<td>{escape(r['item_name'])}</td><td>{escape(STATE_CN.get(r['state'], r['state']))}</td>"
        f"<td>{escape(str(r['value']))}</td><td>{escape(str(r['message']))}</td></tr>"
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
th,td{{border:1px solid #e5e8ef;padding:6px 10px;text-align:left;vertical-align:top}}
th{{background:#f7f9fc}} tr.normal{{color:#2e9e5b}} tr.attention{{color:#c8860d}}
tr.abnormal{{color:#d64545;font-weight:600}} tr.unreachable{{color:#8b8b8b}}
.raw{{max-width:520px;white-space:pre-wrap;word-break:break-all;color:#6b7280;font-size:11px}}
</style></head><body>
<h1>批量巡检报告 #{run_id}</h1>
<div class="meta">生成时间：{datetime.now():%Y-%m-%d %H:%M:%S} · 共 {detail['total']} 台设备 ·
脚本 {len(detail['items'])} 项 · 操作人 {escape(str(detail['operator']))}</div>
<div class="kpi">
<div><b>{detail['normal']}</b>正常</div><div><b>{detail['attention']}</b>关注</div>
<div><b>{detail['abnormal']}</b>异常</div><div><b>{detail['unreachable']}</b>不可达</div>
</div>
<table><thead><tr><th>设备</th><th>巡检脚本</th><th>状态</th><th>实测值</th><th>判定说明</th></tr></thead>
<tbody>{rows}</tbody></table></body></html>"""
    path = Path(settings.REPORT_DIR) / f"inspect_{run_id}.html"
    path.write_text(html, encoding="utf-8")
    run = db.query(InspectRun).filter(InspectRun.id == run_id).first()
    run.report_path = str(path)
    db.commit()
    return str(path)


def build_export(db: Session, run_id: int) -> bytes:
    """导出巡检数据为 Excel：汇总、明细、异常清单三个 Sheet。"""
    detail = run_detail(db, run_id)
    wb = Workbook()
    head_fill = PatternFill("solid", fgColor="1F4E79")
    head_font = Font(color="FFFFFF", bold=True)

    def style_header(ws, ncols: int) -> None:
        for c in range(1, ncols + 1):
            cell = ws.cell(row=1, column=c)
            cell.fill = head_fill
            cell.font = head_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.freeze_panes = "A2"

    # Sheet 1：批次汇总
    ws = wb.active
    ws.title = "巡检汇总"
    ws.append(["项目", "内容"])
    meta = [
        ("巡检批次", f"#{run_id}"),
        ("作业状态", detail["status"]),
        ("操作人", detail["operator"]),
        ("开始时间", detail["created_at"].replace("T", " ")[:19]),
        ("完成时间", detail["finished_at"].replace("T", " ")[:19]),
        ("巡检脚本来源", detail["tpl_name"] or "自定义选择脚本"),
        ("设备数量", detail["total"]),
        ("脚本数量", len(detail["items"])),
        ("正常", detail["normal"]),
        ("关注", detail["attention"]),
        ("异常", detail["abnormal"]),
        ("不可达", detail["unreachable"]),
    ]
    for k, v in meta:
        ws.append([k, v])
    style_header(ws, 2)
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 40

    # Sheet 2：巡检明细（完整数据，便于二次分析）
    ws2 = wb.create_sheet("巡检明细")
    headers = ["序号", "设备名称", "管理IP", "巡检脚本", "状态", "实测值", "判定说明",
               "是否劣化", "采集时间", "原始回显"]
    ws2.append(headers)
    for n, r in enumerate(detail["results"], 1):
        ws2.append([
            n, r["device_name"], r["device_ip"], r["item_name"],
            STATE_CN.get(r["state"], r["state"]), r["value"], r["message"],
            "是" if r["degraded"] else "否",
            r["created_at"].replace("T", " ")[:19], r["raw"],
        ])
    style_header(ws2, len(headers))
    for col, w in zip("ABCDEFGHIJ", (6, 18, 16, 22, 8, 18, 36, 10, 20, 80)):
        ws2.column_dimensions[col].width = w
    for row in ws2.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    # Sheet 3：异常清单（关注/异常/不可达，便于直接派单）
    ws3 = wb.create_sheet("异常清单")
    ws3.append(headers[:8])
    for n, r in enumerate([x for x in detail["results"] if x["state"] != "normal"], 1):
        ws3.append([
            n, r["device_name"], r["device_ip"], r["item_name"],
            STATE_CN.get(r["state"], r["state"]), r["value"], r["message"],
            "是" if r["degraded"] else "否",
        ])
    style_header(ws3, 8)
    for col, w in zip("ABCDEFGH", (6, 18, 16, 22, 8, 18, 36, 10)):
        ws3.column_dimensions[col].width = w
    for row in ws3.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def stamp_of(iso: str, fmt: str = "%Y%m%d-%H%M%S") -> str:
    """ISO 时间串转文件名用时间戳；缺失或格式异常时退化为当前时间。"""
    if iso:
        try:
            return datetime.fromisoformat(iso).strftime(fmt)
        except ValueError:
            pass
    return datetime.now().strftime(fmt)


def _device_raw(rows: list[dict]) -> str:
    """单台设备的纯回显：各脚本采集到的原始输出原样拼接。

    这些文件要直接交给厂商的报告生成系统，任何标题、序号、判定说明、
    时间戳都会污染解析，所以这里**不掺一个字的平台文案**，只按采集顺序
    拼接、段与段之间留一个空行。
    """
    blocks = []
    for r in rows:
        raw = (r.get("raw") or "").replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
        if raw.strip():
            blocks.append(raw)
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def build_result_zip(db: Session, run_id: int) -> tuple[bytes, str, str]:
    """打包巡检回显：每台设备一个纯文本，内容就是设备当时的原始输出。

    返回 (zip 字节, 中文文件名, ASCII 兜底文件名)。
    文件名带批次时间戳，避免多次下载互相覆盖、也便于按时间归档。
    包里只有设备回显文件，不放汇总索引等平台自造内容，方便整包交给厂商系统。
    """
    import zipfile

    from app.common.download import safe_name

    detail = run_detail(db, run_id)
    stamp = stamp_of(detail["created_at"])
    # 设备文本只用日期（stamp 形如 20261204-161532，前 8 位即日期）
    day = stamp[:8]

    by_device: dict[str, list[dict]] = {}
    for r in detail["results"]:
        by_device.setdefault(r["device_name"], []).append(r)

    # 设备顺序以批次里选的设备为准，纯结果里出现的设备（如已删除设备）追加在后面
    ordered: list[dict] = list(detail["devices"])
    seen = {d["name"] for d in ordered}
    for name in by_device:
        if name not in seen:
            ordered.append({"id": None, "name": name, "mgmt_ip": "", "vendor": "", "role": ""})
            seen.add(name)

    buf = io.BytesIO()
    written = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        used: dict[str, int] = {}
        for dev in ordered:
            text = _device_raw(by_device.get(dev["name"], []))
            if not text:
                # 没采到任何回显（不可达/无凭证）就不出空文件，免得整包交给厂商系统时
                # 出现 0 字节 txt 被当成解析失败
                continue
            base = safe_name(dev["name"])
            # 设备重名（台账允许）时补序号，避免 zip 内文件互相覆盖。
            # 文件名 = 设备名_日期.txt，如 sw1_20261204.txt
            used[base] = used.get(base, 0) + 1
            if used[base] > 1:
                base = f"{base}_{used[base]}"
            zf.writestr(f"{base}_{day}.txt", text)
            written += 1

    if not written:
        raise BizError(1001, "该批次没有采集到任何设备回显，无法打包下载")

    zh = f"巡检结果_批次{run_id}_{stamp}.zip"
    ascii_name = f"inspect-run{run_id}-{stamp}.zip"
    return buf.getvalue(), zh, ascii_name

