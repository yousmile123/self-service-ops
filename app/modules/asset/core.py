"""资源管理能力层：台账 CRUD、导入、分组、探测。"""
from __future__ import annotations

from sqlalchemy import or_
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
                 page: int = 1, size: int = 20) -> tuple[list[Device], int]:
    q = db.query(Device).filter(Device.deleted == False)
    if keyword:
        q = q.filter(or_(
            Device.name.contains(keyword), Device.mgmt_ip.contains(keyword),
            Device.serial.contains(keyword), Device.vendor.contains(keyword),
        ))
    if group_id:
        # group_ids 是 JSON 数组，SQLite/JSON 都做字符串包含近似匹配
        q = q.filter(Device.group_ids.contains(str(group_id)))
    total = q.count()
    items = q.order_by(Device.id.desc()).offset((page - 1) * size).limit(size).all()
    return items, total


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
    """Excel 批量导入：校验重复管理 IP 与序列号。"""
    ok, dup, errors = 0, [], []
    for idx, row in enumerate(rows, start=1):
        ip = row.get("mgmt_ip", "").strip()
        if not ip:
            errors.append(f"第 {idx} 行缺少管理 IP")
            continue
        if db.query(Device).filter(Device.mgmt_ip == ip, Device.deleted == False).first():
            dup.append(ip)
            continue
        serial = row.get("serial", "").strip()
        if serial and db.query(Device).filter(Device.serial == serial, Device.deleted == False).first():
            dup.append(f"序列号 {serial}")
            continue
        cid = resolve_device_credential(db, row)
        payload = _strip_inline(row)
        payload["credential_id"] = cid
        payload["managed"] = bool(cid)
        db.add(Device(**{k: v for k, v in payload.items() if hasattr(Device, k)}))
        ok += 1
    db.commit()
    return {"imported": ok, "duplicates": dup, "errors": errors}


def stats(db: Session) -> dict:
    total = db.query(Device).filter(Device.deleted == False).count()
    online = db.query(Device).filter(Device.deleted == False, Device.online == "online").count()
    managed = db.query(Device).filter(Device.deleted == False, Device.managed == True).count()
    huawei = db.query(Device).filter(Device.deleted == False, Device.vendor == "huawei").count()
    h3c = db.query(Device).filter(Device.deleted == False, Device.vendor == "h3c").count()
    return {
        "total": total, "online": online, "managed": managed,
        "offline": total - online, "huawei": huawei, "h3c": h3c,
        "online_rate": round(online / total * 100, 1) if total else 0,
    }
