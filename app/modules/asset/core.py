"""资源管理能力层：台账 CRUD、导入、分组、探测。"""
from __future__ import annotations

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.common.errors import DUPLICATE, NOT_FOUND, BizError
from app.common.crypto import encrypt
from app.config import settings
from app.modules.asset.models import Device, DeviceGroup
from app.modules.cred.models import Credential

# 内联 SSH 凭证字段：不属于 Device 表，创建/导入时转成 Credential 记录
INLINE_CRED_FIELDS = (
    "credential_name", "ssh_username", "ssh_password", "ssh_port",
    "enable_password", "ssh_timeout", "ssh_retries",
)


def _strip_inline(data: dict) -> dict:
    return {k: v for k, v in data.items() if k not in INLINE_CRED_FIELDS}


def resolve_device_credential(db: Session, data: dict, old_credential_id: int | None = None) -> int | None:
    """解析设备登记的登录信息，落 Credential（明文只加密后入库）。

    优先级：显式 credential_id > 内联账号密码 > 保留设备原凭证。
    返回凭证 ID；调用方负责 commit。
    """
    raw_cid = data.get("credential_id")
    if raw_cid:
        try:
            cid = int(raw_cid)
        except (TypeError, ValueError):
            raise BizError(NOT_FOUND, "凭证 ID 格式错误")
        if not db.query(Credential).filter(Credential.id == cid).first():
            raise BizError(NOT_FOUND, f"凭证 #{cid} 不存在")
        return cid

    username = str(data.get("ssh_username") or "").strip()
    password = str(data.get("ssh_password") or "")
    if not username or not password:
        return old_credential_id

    name = str(data.get("credential_name") or "").strip() or f"{data.get('name') or 'device'}-ssh"
    try:
        port = int(data.get("ssh_port") or 22)
        timeout = int(data.get("ssh_timeout") or 30)
        retries = int(data.get("ssh_retries") or 2)
    except (TypeError, ValueError):
        raise BizError(DUPLICATE, "SSH 端口/超时/重试必须为数字")

    if old_credential_id:
        c = db.query(Credential).filter(Credential.id == old_credential_id).first()
        if c:
            c.name = name
            c.username = username
            c.password_enc = encrypt(password, settings.MASTER_KEY)
            if data.get("enable_password"):
                c.enable_enc = encrypt(str(data["enable_password"]), settings.MASTER_KEY)
            c.ssh_port, c.timeout, c.retries = port, timeout, retries
            db.flush()
            return c.id

    c = Credential(
        name=name, username=username,
        password_enc=encrypt(password, settings.MASTER_KEY),
        enable_enc=encrypt(str(data.get("enable_password") or ""), settings.MASTER_KEY),
        ssh_port=port, protocol_priority="cli", timeout=timeout, retries=retries,
        note="设备纳管时登记",
    )
    db.add(c)
    db.flush()
    return c.id


def list_devices(db: Session, keyword: str = "", group_id: int | None = None,
                 page: int = 1, size: int = 20, status: str = "",
                 role: str = "") -> tuple[list[Device], int]:
    q = db.query(Device).filter(Device.deleted == False)
    if keyword:
        q = q.filter(or_(
            Device.name.contains(keyword), Device.mgmt_ip.contains(keyword),
            Device.serial.contains(keyword), Device.vendor.contains(keyword),
            Device.asset_no.contains(keyword),
        ))
    if group_id:
        # group_ids 是 JSON 数组。直接用 contains("1") 会把分组 12/21 也匹配进来，
        # 这里按 JSON 文本的四种边界精确匹配（兼容带空格/不带空格的序列化）。
        from sqlalchemy import String, cast
        g = int(group_id)
        col = cast(Device.group_ids, String)
        patterns = [f"[{g}]", f"[{g},", f", {g}]", f", {g},", f",{g}]", f",{g},"]
        q = q.filter(or_(*[col.like(p) for p in patterns]))
    if status:
        # 状态筛选：online/offline/error/unknown；ping_unreachable 为常用组合（连不上 + 解析异常）
        status_map = {
            "online": [Device.online == "online"],
            "offline": [Device.online == "offline"],
            "error": [Device.online == "error"],
            "unknown": [Device.online == "unknown"],
            "problem": [Device.online.in_(["offline", "error"])],
            "unhealthy": [Device.online != "online"],
        }
        if status in status_map:
            q = q.filter(*status_map[status])
    if role:
        q = q.filter(Device.role == role)
    total = q.count()
    items = q.order_by(Device.id.desc()).offset((page - 1) * size).limit(size).all()
    return items, total


def latest_backup_map(db: Session, device_ids: list[int]) -> dict[int, dict]:
    """每台设备最近一次配置快照：时间 + 大小，用于列表「备份」列判断是否有可下载配置。

    只查快照的元信息，不读 content，避免列表被大字段拖慢。
    """
    from app.modules.deploy.models import Snapshot

    if not device_ids:
        return {}
    rows = (db.query(Snapshot.device_id, func.max(Snapshot.id).label("sid"))
            .filter(Snapshot.device_id.in_(device_ids))
            .group_by(Snapshot.device_id).all())
    sid_map = {r.device_id: r.sid for r in rows}
    if not sid_map:
        return {}
    snaps = db.query(Snapshot).filter(Snapshot.id.in_(list(sid_map.values()))).all()
    out: dict[int, dict] = {}
    for s in snaps:
        out[s.device_id] = {
            "snapshot_id": s.id,
            "backup_at": s.created_at.strftime("%Y-%m-%d %H:%M") if s.created_at else "",
            "backup_size": len(s.content or ""),
        }
    return out


def backup_coverage(db: Session) -> dict:
    """备份覆盖率：已备份设备数 / 有效设备总数。"""
    from app.modules.deploy.models import Snapshot

    total = db.query(Device).filter(Device.deleted == False).count()
    backed = (db.query(func.count(func.distinct(Snapshot.device_id)))
              .join(Device, Device.id == Snapshot.device_id)
              .filter(Device.deleted == False).scalar()) or 0
    return {
        "backed_up": backed,
        "never_backed": max(total - backed, 0),
        "backup_rate": round(backed / total * 100, 1) if total else 0,
    }


def get_device(db: Session, device_id: int) -> Device:
    d = db.query(Device).filter(Device.id == device_id, Device.deleted == False).first()
    if not d:
        raise BizError(NOT_FOUND, "设备不存在")
    return d


def create_device(db: Session, data: dict) -> Device:
    if db.query(Device).filter(Device.mgmt_ip == data["mgmt_ip"], Device.deleted == False).first():
        raise BizError(DUPLICATE, f"管理 IP {data['mgmt_ip']} 已存在")
    cid = resolve_device_credential(db, data)
    payload = _strip_inline(data)
    payload["credential_id"] = cid
    payload["managed"] = bool(cid)  # 有可登录凭证才算纳管
    d = Device(**{k: v for k, v in payload.items() if hasattr(Device, k)})
    db.add(d)
    db.commit()
    db.refresh(d)
    return d


def update_device(db: Session, device_id: int, data: dict) -> Device:
    d = get_device(db, device_id)
    if "mgmt_ip" in data and data["mgmt_ip"] != d.mgmt_ip:
        if db.query(Device).filter(Device.mgmt_ip == data["mgmt_ip"],
                                   Device.id != device_id, Device.deleted == False).first():
            raise BizError(DUPLICATE, f"管理 IP {data['mgmt_ip']} 已存在")
    old_cid = d.credential_id
    cid = resolve_device_credential(db, data, old_cid)
    payload = _strip_inline(data)
    payload["credential_id"] = cid
    # 人工改名后名称来源要回到"手填"，否则"已采集"角标会撒谎
    if data.get("name") and data["name"] != d.name:
        payload["name_source"] = "manual"
    if cid != old_cid or "credential_id" in data:
        payload["managed"] = bool(cid)
    for k, v in payload.items():
        if hasattr(d, k):
            setattr(d, k, v)
    db.commit()
    db.refresh(d)
    return d


def delete_device(db: Session, device_id: int) -> None:
    """软删除：保留历史作业与快照，避免审计断链。"""
    d = get_device(db, device_id)
    d.deleted = True
    db.commit()


def bulk_import(db: Session, rows: list[dict]) -> dict:
    """Excel 批量导入：校验重复管理 IP；账号密码缺失的行仅建台账不纳管。"""
    ok, dup, errors, managed_ids = 0, [], [], []
    seen: set[str] = set()  # 同一份文件内重复的 IP 也要拦，否则会建出两台同 IP 的设备
    for idx, row in enumerate(rows, start=1):
        ip = str(row.get("mgmt_ip") or "").strip()
        if not ip:
            errors.append(f"第 {idx} 行缺少管理 IP")
            continue
        if ip in seen:
            dup.append(f"{ip}（文件内重复）")
            continue
        if db.query(Device).filter(Device.mgmt_ip == ip, Device.deleted == False).first():
            dup.append(ip)
            continue
        seen.add(ip)
        cid = resolve_device_credential(db, row)
        payload = _strip_inline(row)
        # 只保留 Device 模型有的字段，过滤 _hint 等解析辅助字段
        payload = {k: v for k, v in payload.items() if hasattr(Device, k)}
        payload["credential_id"] = cid
        payload["managed"] = bool(cid)
        d = Device(**payload)
        db.add(d)
        db.flush()  # 拿 id，供采集调度
        if cid:
            managed_ids.append(d.id)
        ok += 1
    db.commit()
    return {"imported": ok, "duplicates": dup, "errors": errors, "managed_ids": managed_ids}


def stats(db: Session) -> dict:
    base = db.query(Device).filter(Device.deleted == False)
    total = base.count()
    online = base.filter(Device.online == "online").count()
    error = base.filter(Device.online == "error").count()
    offline = base.filter(Device.online == "offline").count()
    unknown = base.filter(Device.online == "unknown").count()
    managed = base.filter(Device.managed == True).count()
    huawei = base.filter(Device.vendor == "huawei").count()
    h3c = base.filter(Device.vendor == "h3c").count()
    other = base.filter(Device.vendor.notin_(["huawei", "h3c"])).count()
    return {
        "total": total, "online": online, "error": error, "offline": offline,
        "unknown": unknown, "managed": managed,
        "huawei": huawei, "h3c": h3c, "other": other,
        # 在线率分母只算"检测过"的设备，从未检测的不拉低比率
        "online_rate": round(online / (total - unknown) * 100, 1) if total > unknown else 0,
        # 待处理：连不上 + 连通但采集异常（脱离"未检测"单列，避免把新设备算成故障）
        "problem": offline + error,
        **backup_coverage(db),
    }
