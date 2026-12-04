"""资源管理 API 路由。"""
from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.errors import ok, page as page_resp, BizError
from app.common.auth import current_user, require_role, SysUser
from app.modules.asset import core
from app.modules.asset import discovery
from app.modules.asset.models import Device, DiscoveryRecord, DeviceGroup
from app.modules.cred.models import Credential

router = APIRouter(prefix="/api/assets", tags=["资源管理"])


def _conn_fields(d: Device) -> dict:
    """连接状态字段：状态 / 最近检测时间 / 失败原因，供列表与详情共用。"""
    return {
        "online": d.online,
        "last_check_at": d.last_check_at.isoformat(timespec="seconds") if d.last_check_at else "",
        "last_error": d.last_error or "",
    }


class DeviceIn(BaseModel):
    name: str
    mgmt_ip: str
    oob_ip: str = ""
    vendor: str = "huawei"
    model: str = ""
    version: str = ""
    serial: str = ""
    asset_no: str = ""
    warranty_until: str = ""
    # 历史现场字段：前端不再录入，保留入参以兼容老接口调用
    room: str = ""
    rack: str = ""
    u_position: str = ""
    role: str = "access"
    biz_system: str = ""
    tags: list[str] = []
    group_ids: list[int] = []
    owner: str = ""
    credential_id: int | None = None
    # 直接登记 SSH 登录信息：创建/导入时自动生成凭证并加密入库
    credential_name: str = ""
    ssh_username: str = ""
    ssh_password: str = ""
    ssh_port: int = 22
    enable_password: str = ""
    ssh_timeout: int = 30
    ssh_retries: int = 2
    note: str = ""


@router.get("")
def list_devices(
    keyword: str = "", group_id: str | None = None, status: str = "", role: str = "",
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db), _: SysUser = Depends(current_user),
):
    # 前端筛选项未选时会传空串 group_id=，此处兼容空串/非数字，避免 422
    gid: int | None = None
    if group_id not in (None, "", "0"):
        try:
            gid = int(group_id)
        except (TypeError, ValueError):
            gid = None
    items, total = core.list_devices(db, keyword, gid, page, size, status=status, role=role)
    cred_ids = [d.credential_id for d in items if d.credential_id]
    cred_users = {c.id: c.username for c in db.query(Credential).filter(Credential.id.in_(cred_ids)).all()} if cred_ids else {}
    backups = core.latest_backup_map(db, [d.id for d in items])
    return page_resp([{
        "id": d.id, "name": d.name, "mgmt_ip": d.mgmt_ip, "vendor": d.vendor,
        "model": d.model, "version": d.version, "role": d.role,
        "asset_no": d.asset_no, "warranty_until": d.warranty_until,
        "tags": d.tags, "group_ids": d.group_ids, "owner": d.owner,
        "credential_id": d.credential_id, "credential_username": cred_users.get(d.credential_id, ""),
        "managed": d.managed,
        "serial": d.serial, "biz_system": d.biz_system, "name_source": d.name_source,
        "backup_at": backups.get(d.id, {}).get("backup_at", ""),
        "backup_size": backups.get(d.id, {}).get("backup_size", 0),
        **_conn_fields(d),
    } for d in items], total, page, size)


@router.get("/stats")
def device_stats(db: Session = Depends(get_db), _: SysUser = Depends(current_user)):
    return ok(core.stats(db))


@router.get("/groups")
def list_groups(db: Session = Depends(get_db), _: SysUser = Depends(current_user)):
    from app.modules.asset.models import DeviceGroup
    groups = db.query(DeviceGroup).order_by(DeviceGroup.id).all()
    return ok([{"id": g.id, "name": g.name, "dimension": g.dimension,
                "description": g.description} for g in groups])


@router.post("/groups")
def create_group(payload: dict, db: Session = Depends(get_db),
                 _: SysUser = Depends(require_role("operator"))):
    from app.modules.asset.models import DeviceGroup
    g = DeviceGroup(name=payload.get("name", ""), dimension=payload.get("dimension", "custom"),
                    description=payload.get("description", ""))
    db.add(g)
    db.commit()
    db.refresh(g)
    return ok({"id": g.id}, "分组已创建")


# ---------- 采集记录（历史留痕：在线查看 + 下载）----------
# 注意：这些路由必须放在 /{device_id} 之前，否则 "discoveries" 会被当成 device_id 解析失败

def _rec_brief(r: DiscoveryRecord) -> dict:
    return {
        "id": r.id, "device_id": r.device_id, "device_name": r.device_name,
        "mgmt_ip": r.mgmt_ip, "vendor": r.vendor, "status": r.status,
        "elapsed": r.elapsed, "trigger": r.trigger, "operator": r.operator,
        "parsed": r.parsed or {},
        "raw_size": len(r.raw_output or ""),
        "error": r.error or "",
        "created_at": r.created_at.isoformat(timespec="seconds") if r.created_at else "",
    }


@router.get("/discoveries")
def list_discoveries(
    keyword: str = "", device_id: str | None = None, status: str = "",
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db), _: SysUser = Depends(current_user),
):
    """采集记录列表：按设备/IP/状态筛选，供"我的采集数据在哪"的直观入口。"""
    q = db.query(DiscoveryRecord)
    if keyword:
        like = f"%{keyword}%"
        q = q.filter((DiscoveryRecord.device_name.like(like)) | (DiscoveryRecord.mgmt_ip.like(like)))
    if device_id not in (None, "", "0"):
        try:
            q = q.filter(DiscoveryRecord.device_id == int(device_id))
        except (TypeError, ValueError):
            pass
    if status:
        q = q.filter(DiscoveryRecord.status == status)
    total = q.count()
    rows = q.order_by(DiscoveryRecord.id.desc()).offset((page - 1) * size).limit(size).all()
    return page_resp([_rec_brief(r) for r in rows], total, page, size)


@router.get("/discoveries/export")
def export_discoveries(
    keyword: str = "", device_id: str | None = None, status: str = "",
    db: Session = Depends(get_db), _: SysUser = Depends(current_user),
):
    """导出采集结果汇总 CSV（可直接用 Excel 打开）：设备/状态/解析字段/时间。"""
    q = db.query(DiscoveryRecord)
    if keyword:
        like = f"%{keyword}%"
        q = q.filter((DiscoveryRecord.device_name.like(like)) | (DiscoveryRecord.mgmt_ip.like(like)))
    if device_id not in (None, "", "0"):
        try:
            q = q.filter(DiscoveryRecord.device_id == int(device_id))
        except (TypeError, ValueError):
            pass
    if status:
        q = q.filter(DiscoveryRecord.status == status)
    rows = q.order_by(DiscoveryRecord.id.desc()).limit(5000).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["采集时间", "设备ID", "设备名", "管理IP", "厂商", "状态",
                     "设备名(采集)", "型号", "版本", "序列号", "耗时(s)", "触发方式", "操作人", "失败原因"])
    for r in rows:
        p = r.parsed or {}
        writer.writerow([
            r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            r.device_id, r.device_name, r.mgmt_ip, r.vendor, r.status,
            p.get("hostname", ""), p.get("model", ""), p.get("version", ""), p.get("serial", ""),
            r.elapsed, r.trigger, r.operator, r.error,
        ])
    # 加 BOM，Excel 直接双击不乱码
    data = ("\ufeff" + buf.getvalue()).encode("utf-8")
    name = f"discovery_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(content=data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/discoveries/{rid}")
def get_discovery(rid: int, db: Session = Depends(get_db), _: SysUser = Depends(current_user)):
    """采集记录详情：含完整原始回显，前端可直接全文查看。"""
    r = db.query(DiscoveryRecord).filter(DiscoveryRecord.id == rid).first()
    if not r:
        raise BizError(1002, "采集记录不存在")
    return ok({**_rec_brief(r), "raw_output": r.raw_output or ""})


@router.get("/discoveries/{rid}/export")
def export_discovery(rid: int, db: Session = Depends(get_db), _: SysUser = Depends(current_user)):
    """下载单条采集记录的原始回显（txt）。"""
    r = db.query(DiscoveryRecord).filter(DiscoveryRecord.id == rid).first()
    if not r:
        raise BizError(1002, "采集记录不存在")
    p = r.parsed or {}
    head = [
        f"# 设备采集记录 #{r.id}",
        f"# 采集时间：{r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else ''}",
        f"# 设备名称：{r.device_name}    管理IP：{r.mgmt_ip}    厂商：{r.vendor}",
        f"# 采集状态：{r.status}    耗时：{r.elapsed}s    触发：{r.trigger}    操作人：{r.operator or '-'}",
        f"# 解析结果：设备名={p.get('hostname','')} 型号={p.get('model','')} "
        f"版本={p.get('version','')} 序列号={p.get('serial','')}",
    ]
    if r.error:
        head.append(f"# 失败原因：{r.error}")
    text = "\n".join(head) + "\n\n" + (r.raw_output or "(无回显)")
    safe_ip = (r.mgmt_ip or "device").replace(":", "_")
    name = f"discovery_{safe_ip}_{r.id}.txt"
    return Response(content=text.encode("utf-8"), media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/export")
def export_assets(
    keyword: str = "", group_id: str | None = None, status: str = "", role: str = "",
    db: Session = Depends(get_db), _: SysUser = Depends(current_user),
):
    """导出台账 CSV（按当前筛选条件，最多 5000 行），可直接用 Excel 打开。"""
    gid: int | None = None
    if group_id not in (None, "", "0"):
        try:
            gid = int(group_id)
        except (TypeError, ValueError):
            gid = None
    items, _total = core.list_devices(db, keyword, gid, 1, 5000, status=status, role=role)
    cred_ids = [d.credential_id for d in items if d.credential_id]
    cred_users = ({c.id: c.username for c in db.query(Credential).filter(Credential.id.in_(cred_ids)).all()}
                  if cred_ids else {})
    backups = core.latest_backup_map(db, [d.id for d in items])
    groups = {g.id: g.name for g in db.query(DeviceGroup).all()}
    role_cn = {"core": "核心", "agg": "汇聚", "access": "接入", "security": "安全"}

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["设备名", "名称来源", "管理IP", "厂商", "型号", "版本", "序列号", "资产编号", "维保到期",
                "角色", "业务系统", "责任人", "分组", "标签", "连接状态", "最近检测时间",
                "失败原因", "是否纳管", "登录账号", "最近备份时间", "备份大小(字符)"])
    name_src_cn = {"collected": "设备采集", "manual": "人工填写", "mock": "模拟生成"}
    for d in items:
        bk = backups.get(d.id, {})
        w.writerow([
            d.name, name_src_cn.get(d.name_source or "manual", "人工填写"),
            d.mgmt_ip, d.vendor, d.model, d.version, d.serial,
            d.asset_no, d.warranty_until, role_cn.get(d.role, d.role),
            d.biz_system, d.owner,
            "|".join(groups.get(g, str(g)) for g in (d.group_ids or [])),
            "|".join(d.tags or []),
            {"online": "在线", "offline": "不可达", "error": "采集异常", "unknown": "未检测"}.get(d.online, d.online),
            d.last_check_at.strftime("%Y-%m-%d %H:%M:%S") if d.last_check_at else "",
            d.last_error or "",
            "是" if d.managed else "否",
            cred_users.get(d.credential_id, "") if d.credential_id else "",
            bk.get("backup_at", ""), bk.get("backup_size", 0),
        ])
    data = ("\ufeff" + buf.getvalue()).encode("utf-8")
    name = f"assets_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(content=data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{device_id}")
def get_device(device_id: int, db: Session = Depends(get_db), _: SysUser = Depends(current_user)):
    d = core.get_device(db, device_id)
    bk = core.latest_backup_map(db, [d.id]).get(d.id, {})
    return ok({
        "id": d.id, "name": d.name, "mgmt_ip": d.mgmt_ip, "oob_ip": d.oob_ip,
        "vendor": d.vendor, "model": d.model, "version": d.version, "serial": d.serial,
        "name_source": d.name_source,
        "asset_no": d.asset_no, "warranty_until": d.warranty_until,
        "room": d.room, "rack": d.rack, "u_position": d.u_position, "role": d.role,
        "biz_system": d.biz_system, "tags": d.tags, "group_ids": d.group_ids,
        "owner": d.owner, "credential_id": d.credential_id, "managed": d.managed,
        "credential_username": (db.query(Credential.username).filter(Credential.id == d.credential_id).scalar() if d.credential_id else ""),
        "backup_at": bk.get("backup_at", ""), "backup_size": bk.get("backup_size", 0),
        "snapshot_id": bk.get("snapshot_id"),
        "note": d.note, **_conn_fields(d),
    })


@router.post("")
def create_device(data: DeviceIn, db: Session = Depends(get_db),
                  _: SysUser = Depends(require_role("operator"))):
    d = core.create_device(db, data.model_dump())
    # 纳管成功（有凭证）后后台自动采集型号/版本/序列号，不阻塞响应
    if d.managed:
        discovery.schedule_collect([d.id])
    return ok({"id": d.id}, "设备已创建" if not d.managed else "设备已创建，正在自动采集设备信息")


@router.put("/{device_id}")
def update_device(device_id: int, data: DeviceIn, db: Session = Depends(get_db),
                  _: SysUser = Depends(require_role("operator"))):
    d = core.update_device(db, device_id, data.model_dump(exclude_unset=True))
    # 若本次补了凭证且尚未采集过型号，后台触发采集
    if d.managed and not d.model:
        discovery.schedule_collect([d.id])
    return ok({"id": d.id}, "设备已更新，正在自动采集设备信息" if d.managed and not d.model else "设备已更新")


@router.delete("/{device_id}")
def delete_device(device_id: int, db: Session = Depends(get_db),
                  _: SysUser = Depends(require_role("operator"))):
    core.delete_device(db, device_id)
    return ok(message="设备已软删除")


@router.post("/{device_id}/test-connection")
def test_connection(device_id: int, db: Session = Depends(get_db),
                    user: SysUser = Depends(require_role("operator"))):
    """只测 SSH 连接（不采集/不改名），结果写回在线状态与失败原因。"""
    d = core.get_device(db, device_id)
    if not d.managed:
        raise BizError(1001, "设备未纳管，请先登记 SSH 登录信息")
    result = discovery.test_connection(device_id, operator=getattr(user, "username", ""))
    if result.get("ok"):
        return ok(result, f"连接成功（{result.get('elapsed', 0)}s）")
    return ok(result, "连接失败：" + result.get("error", "未知原因"))


@router.post("/rediscover")
def rediscover_batch(payload: dict, db: Session = Depends(get_db),
                     user: SysUser = Depends(require_role("operator"))):
    """批量重新采集：一次把多台（或全部已纳管）设备的真实信息刷一遍。

    后台串行执行，立即返回提交数量——几十台设备同步等待会拖垮浏览器。
    """
    ids = [int(i) for i in (payload.get("device_ids") or []) if str(i).isdigit()]
    q = db.query(Device).filter(Device.deleted == False, Device.managed == True)
    if ids:
        q = q.filter(Device.id.in_(ids))
    target = [d.id for d in q.all()]
    if not target:
        raise BizError(1001, "没有可采集的设备（需先绑定 SSH 凭证完成纳管）")
    discovery.schedule_collect(target)
    return ok({"submitted": len(target)},
              f"已提交 {len(target)} 台设备后台采集，稍后刷新查看结果")


@router.post("/{device_id}/rediscover")
def rediscover(device_id: int, db: Session = Depends(get_db),
               user: SysUser = Depends(require_role("operator"))):
    """手动重新采集：同步设备真实名称(sysname)与型号/版本/序列号（采集失败后重试）。"""
    d = core.get_device(db, device_id)
    if not d.managed:
        raise BizError(1001, "设备未纳管，请先登记 SSH 登录信息")
    result = discovery.collect_device(device_id, trigger="manual",
                                      operator=getattr(user, "username", ""))
    if not result.get("ok"):
        # 返回体带上 status，前端可立即刷新状态列看到失败原因
        return ok(result, "采集失败：" + result.get("error", ""))
    return ok(result, "采集完成")


@router.post("/import")
def import_devices(payload: dict, db: Session = Depends(get_db),
                   _: SysUser = Depends(require_role("operator"))):
    rows = payload.get("rows", [])
    result = core.bulk_import(db, rows)
    # 只对纳管成功的设备后台采集
    if result.get("managed_ids"):
        discovery.schedule_collect(result["managed_ids"])
        result.pop("managed_ids", None)
    return ok(result)
