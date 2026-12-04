"""备份中心能力层：作业创建、进度、快照解析、数据导出。"""
from __future__ import annotations

import io
import re
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy.orm import Session

from app.common.errors import BizError, JOB_CONFLICT, NOT_FOUND
from app.models import Snapshot, ChangeSet, Device, Job, JobItem, JobLog
from app.modules.backup.builtins import resolve_items

REASON_CN = {
    "manual": "手工备份", "prechange": "变更前", "daily": "定时备份",
    "compliance": "合规检查", "auto": "自动",
}

_SPLIT_RE = re.compile(r"^=====\s*(.+?)\s*=====$")
# 分页提示符：华为 "---- More ----"、H3C 同款，及 Cobra 风格的 <--- More --->
_PAGER_RE = re.compile(r"-{2,}\s*More\s*-{2,}|<---\s*More\s*--->", re.I)


def clean_snapshot(content: str | None) -> str:
    """清洗备份全文，去掉设备回显噪音，便于阅读与直接回灌设备。

    处理项：
    - CRLF / 退格符（分页翻页残留）
    - 分页提示行（---- More ----）
    - 紧跟 "$ 命令" 之后设备重复回显的同名命令行
    - 连续 3 行以上的空行压缩为 1 行
    分节标题 "===== xxx =====" 与 "$ 命令" 保留，便于确认采集来源。
    """
    if not content:
        return ""
    text = content.replace("\r\n", "\n").replace("\r", "\n").replace("\b", "")
    out: list[str] = []
    prev_cmd: str | None = None
    blanks = 0
    for raw_line in text.split("\n"):
        line = raw_line.rstrip()
        if _PAGER_RE.search(line):
            continue
        if line.startswith("$ "):
            prev_cmd = line[2:].strip()
            out.append(line)
            blanks = 0
            continue
        # 设备把命令又回显一遍：\$ cmd 下一行是同一条命令，去掉，避免重复
        if prev_cmd and line.strip() == prev_cmd:
            prev_cmd = None
            continue
        if not line.strip():
            blanks += 1
            if blanks > 1:
                continue
        else:
            blanks = 0
        out.append(line)
    return "\n".join(out).strip()


def snapshot_items(content: str | None) -> list[str]:
    """从快照全文解析内容项标题（===== 运行配置 =====）。"""
    if not content:
        return []
    return [m.group(1) for line in content.splitlines()
            if (m := _SPLIT_RE.match(line.strip()))]


def create_backup(db: Session, payload: dict, username: str) -> dict:
    """创建备份作业：按所选设备 + 内容项。"""
    device_ids = payload.get("device_ids") or []
    if not device_ids and payload.get("group_ids"):
        for d in db.query(Device).filter(Device.deleted == False).all():  # noqa: E712
            if set(d.group_ids or []) & set(payload["group_ids"]):
                device_ids.append(d.id)
    device_ids = list(dict.fromkeys(int(x) for x in device_ids))
    devices = db.query(Device).filter(
        Device.id.in_(device_ids), Device.deleted == False  # noqa: E712
    ).all()
    if not devices:
        raise BizError(1001, "未选择有效设备，请先在资源管理添加或导入设备")

    items = resolve_items(payload.get("item_ids"))
    item_keys = [i["key"] for i in items]
    item_names = [i["name"] for i in items]

    try:
        concurrency = max(1, min(30, int(payload.get("concurrency", 10))))
    except (TypeError, ValueError):
        concurrency = 10

    job = Job(
        type="backup", status="pending", operator=username,
        device_count=len(devices), concurrency=concurrency,
        variables={"backup_items": item_keys, "backup_item_names": item_names},
    )
    db.add(job)
    db.flush()
    for d in devices:
        db.add(JobItem(job_id=job.id, device_id=d.id, device_name=d.name, mgmt_ip=d.mgmt_ip))
    db.commit()
    return {
        "job_id": job.id, "device_count": len(devices),
        "items": item_keys, "item_names": item_names,
    }


def job_detail(db: Session, job_id: int) -> dict:
    """备份作业详情：进度 + 逐台结果 + 快照。"""
    job = db.query(Job).filter(Job.id == job_id, Job.type == "backup").first()
    if not job:
        raise BizError(NOT_FOUND, "备份作业不存在")
    var = job.variables or {}
    items = db.query(JobItem).filter(JobItem.job_id == job_id).order_by(JobItem.id).all()
    snaps = db.query(Snapshot).filter(Snapshot.job_id == job_id).order_by(Snapshot.id).all()
    snap_by_dev: dict[int, list[Snapshot]] = {}
    for s in snaps:
        snap_by_dev.setdefault(s.device_id, []).append(s)

    device_rows = []
    for it in items:
        device_rows.append({
            "item_id": it.id, "device_id": it.device_id,
            "device_name": it.device_name, "mgmt_ip": it.mgmt_ip,
            "status": it.status, "error": it.error or "",
            "snapshots": [{
                "id": s.id, "reason": s.reason,
                "reason_label": REASON_CN.get(s.reason, s.reason),
                "items": snapshot_items(s.content), "size": len(s.content or ""),
                "created_at": s.created_at.isoformat() if s.created_at else "",
            } for s in snap_by_dev.get(it.device_id, [])],
        })

    total = job.device_count or len(items)
    done = (job.success_count or 0) + (job.fail_count or 0)
    return {
        "id": job.id, "status": job.status, "operator": job.operator,
        "device_count": total, "success_count": job.success_count or 0,
        "fail_count": job.fail_count or 0, "concurrency": job.concurrency,
        "items": var.get("backup_items", []), "item_names": var.get("backup_item_names", []),
        "created_at": job.created_at.isoformat() if job.created_at else "",
        "started_at": job.started_at or "", "finished_at": job.finished_at or "",
        "progress": round(done * 100 / total) if total else 0,
        "devices": device_rows,
    }


def delete_job(db: Session, job_id: int) -> dict:
    """删除一批备份记录：作业、逐台结果、行级日志、该批快照与变更集。

    运行中的备份不允许删除——后台任务还在采配置，删了会写回孤儿快照。
    """
    job = db.query(Job).filter(Job.id == job_id, Job.type == "backup").first()
    if not job:
        raise BizError(NOT_FOUND, "备份批次不存在")
    if job.status in ("pending", "running"):
        raise BizError(JOB_CONFLICT, "备份正在执行，不能删除；请等它跑完再删")

    item_ids = [i.id for i in db.query(JobItem).filter(JobItem.job_id == job_id).all()]
    counts = {"items": len(item_ids), "logs": 0, "snapshots": 0, "changesets": 0}
    if item_ids:
        counts["logs"] = db.query(JobLog).filter(
            JobLog.job_item_id.in_(item_ids)).delete(synchronize_session=False)
    counts["snapshots"] = db.query(Snapshot).filter(
        Snapshot.job_id == job_id).delete(synchronize_session=False)
    counts["changesets"] = db.query(ChangeSet).filter(
        ChangeSet.job_id == job_id).delete(synchronize_session=False)
    db.query(JobItem).filter(JobItem.job_id == job_id).delete(synchronize_session=False)
    db.delete(job)
    db.commit()
    return counts


def build_export(db: Session, job_id: int | None = None, device_id: int | None = None) -> bytes:
    """导出备份数据为 Excel：汇总 / 快照明细 / 失败清单。

    注意：Excel 单单元格上限 32767 字符，超长配置截断并标注，避免文件损坏。
    """
    q = db.query(Snapshot)
    if job_id:
        q = q.filter(Snapshot.job_id == job_id)
    if device_id:
        q = q.filter(Snapshot.device_id == device_id)
    snaps = q.order_by(Snapshot.id.desc()).all()
    devices = {d.id: d for d in db.query(Device).all()}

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

    # Sheet 1：汇总
    ws = wb.active
    ws.title = "备份汇总"
    ws.append(["项目", "内容"])
    meta = [
        ("备份批次", f"#{job_id}" if job_id else "全部"),
        ("导出范围", f"设备 #{device_id}" if device_id else "全部设备"),
        ("快照数量", len(snaps)),
        ("设备数量", len({s.device_id for s in snaps})),
        ("说明", "配置全文见「快照明细」；失败设备见「失败清单」"),
    ]
    if job_id:
        job = db.query(Job).filter(Job.id == job_id).first()
        if job:
            meta.insert(1, ("作业状态", job.status))
            meta.insert(2, ("操作人", job.operator))
            meta.insert(3, ("备份内容", "、".join((job.variables or {}).get("backup_item_names", []))))
            meta.insert(4, ("成功/失败", f"{job.success_count or 0} / {job.fail_count or 0}"))
    for k, v in meta:
        ws.append([k, v])
    style_header(ws, 2)
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 60

    # Sheet 2：快照明细
    ws2 = wb.create_sheet("快照明细")
    headers = ["序号", "设备名称", "管理IP", "快照ID", "备份类型", "内容项",
               "校验值", "字节数", "采集时间", "配置全文"]
    ws2.append(headers)
    MAX_CELL = 32000
    for n, s in enumerate(snaps, 1):
        dev = devices.get(s.device_id)
        content = s.content or ""
        truncated = len(content) > MAX_CELL
        if truncated:
            content = content[:MAX_CELL] + "\n\n[已截断：配置超过 Excel 单元格上限，完整内容请在平台查看或下载单快照]"
        ws2.append([
            n, dev.name if dev else f"#{s.device_id}", dev.mgmt_ip if dev else "",
            s.id, REASON_CN.get(s.reason, s.reason), "、".join(snapshot_items(s.content)),
            s.checksum or "", len(s.content or ""),
            s.created_at.strftime("%Y-%m-%d %H:%M:%S") if s.created_at else "", content,
        ])
    style_header(ws2, len(headers))
    for col, w in zip("ABCDEFGHIJ", (6, 18, 16, 10, 12, 24, 18, 10, 20, 100)):
        ws2.column_dimensions[col].width = w
    for row in ws2.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    # Sheet 3：失败清单（仅备份作业）
    ws3 = wb.create_sheet("失败清单")
    ws3.append(["序号", "设备名称", "管理IP", "状态", "失败原因"])
    failed = []
    if job_id:
        failed = db.query(JobItem).filter(
            JobItem.job_id == job_id, JobItem.status == "failed"
        ).all()
    for n, it in enumerate(failed, 1):
        ws3.append([n, it.device_name, it.mgmt_ip, it.status, it.error or ""])
    if not failed:
        ws3.append(["—", "无失败设备", "", "", ""])
    style_header(ws3, 5)
    for col, w in zip("ABCDE", (6, 20, 16, 10, 60)):
        ws3.column_dimensions[col].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def snapshot_filename(dev_name: str | None, device_id: int, sid: int, created_at) -> str:
    """单份快照的文件名：设备名 + 采集日期，如 ``sw1_20261204.txt``。

    和 ZIP 包内的命名保持一致——运维看到文件名就知道是哪台设备、哪天的配置。
    """
    from app.common.download import safe_name

    day = created_at.strftime("%Y%m%d") if created_at else datetime.now().strftime("%Y%m%d")
    return f"{safe_name(dev_name, f'device-{device_id}')}_{day}.txt"


def build_job_zip(db: Session, job_id: int) -> tuple[bytes, str, str]:
    """把一次备份作业的全部快照打包成 ZIP：每台设备每份配置一个 .txt。

    返回 (zip 字节, 中文文件名, ASCII 兜底文件名)。
    """
    import zipfile

    from app.common.download import safe_name
    from app.common.textfmt import row as trow

    job = db.query(Job).filter(Job.id == job_id, Job.type == "backup").first()
    if not job:
        raise BizError(NOT_FOUND, "备份批次不存在")
    items = db.query(JobItem).filter(JobItem.job_id == job_id).order_by(JobItem.id).all()
    snaps = db.query(Snapshot).filter(Snapshot.job_id == job_id).order_by(Snapshot.id).all()
    snap_by_dev: dict[int, list[Snapshot]] = {}
    for s in snaps:
        snap_by_dev.setdefault(s.device_id, []).append(s)
    devices = {d.id: d for d in db.query(Device).all()}

    job_stamp = (job.created_at or datetime.now()).strftime("%Y%m%d-%H%M%S")
    # 设备文本按「设备名_日期.txt」命名，日期取批次采集日期
    job_day = (job.created_at or datetime.now()).strftime("%Y%m%d")
    item_names = (job.variables or {}).get("backup_item_names", [])

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        widths = [5, 26, 18, 8, 7, 9]
        summary = [
            f"备份批次 #{job.id} · {(job.created_at.strftime('%Y-%m-%d %H:%M:%S') if job.created_at else '—')}",
            f"操作人：{job.operator or '—'} · 内容项：{'、'.join(item_names) or '运行配置'}",
            f"设备 {job.device_count or len(items)} 台：成功 {job.success_count or 0}"
            f" / 失败 {job.fail_count or 0}",
            "",
            trow(["序号", "设备名称", "管理IP", "状态", "快照", "字节"], widths),
            "-" * sum(widths),
        ]
        for n, it in enumerate(items, 1):
            size = sum(len(s.content or "") for s in snap_by_dev.get(it.device_id, []))
            summary.append(trow([
                n, it.device_name, it.mgmt_ip or "—",
                "成功" if it.status == "success" else "失败",
                len(snap_by_dev.get(it.device_id, [])), size,
            ], widths))
            if it.status == "failed" and it.error:
                summary.append(f"      失败原因：{it.error[:100]}")
        summary.append("")
        summary.append("说明：每台设备按快照各一个 .txt，内容为清洗后的配置全文，可直接回灌设备。")
        zf.writestr(f"00-备份汇总_{job_day}.txt", "\n".join(summary) + "\n")

        used: dict[str, int] = {}
        for it in items:
            dev = devices.get(it.device_id)
            name = it.device_name or (dev.name if dev else f"device-{it.device_id}")
            for s in snap_by_dev.get(it.device_id, []):
                base = safe_name(name, f"device-{it.device_id}")
                clean = clean_snapshot(s.content)
                if not clean:
                    continue
                # 同一台设备同一天有多份快照时补序号，避免 zip 内互相覆盖
                used[base] = used.get(base, 0) + 1
                tail = "" if used[base] == 1 else f"_{used[base]}"
                fname = f"{base}_{job_day}{tail}.txt"
                zf.writestr(fname, clean)

    # 中文名里的「备份」+ 批次 + 时间，下载下来一眼能认出是哪一批
    zh = f"配置备份_批次{job_id}_{job_stamp}.zip"
    return buf.getvalue(), zh, f"backup-job{job_id}-{job_stamp}.zip"
