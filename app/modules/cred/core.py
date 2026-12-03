"""凭证管理能力层：密文入库、脱敏展示、试连校验。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.common.crypto import encrypt, decrypt, mask
from app.common.errors import NOT_FOUND, BizError
from app.modules.cred.models import Credential


def list_creds(db: Session) -> list[dict]:
    rows = db.query(Credential).order_by(Credential.id.desc()).all()
    return [{
        "id": c.id, "name": c.name, "username": c.username,
        "password_mask": mask(decrypt(c.password_enc, __import__("app.config", fromlist=["settings"]).settings.MASTER_KEY)),
        "enable_set": bool(c.enable_enc), "ssh_port": c.ssh_port,
        "protocol_priority": c.protocol_priority, "timeout": c.timeout, "retries": c.retries,
    } for c in rows]


def get_cred(db: Session, cred_id: int) -> Credential:
    c = db.query(Credential).filter(Credential.id == cred_id).first()
    if not c:
        raise BizError(NOT_FOUND, "凭证不存在")
    return c


def create_cred(db: Session, data: dict, master_key: str) -> Credential:
    enc = encrypt(data.get("password", ""), master_key)
    enable_enc = encrypt(data.get("enable_password", ""), master_key)
    c = Credential(
        name=data.get("name", ""), username=data.get("username", ""),
        password_enc=enc, enable_enc=enable_enc,
        ssh_port=data.get("ssh_port", 22),
        protocol_priority=data.get("protocol_priority", "cli"),
        timeout=data.get("timeout", 30), retries=data.get("retries", 2),
        note=data.get("note", ""),
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def update_cred(db: Session, cred_id: int, data: dict, master_key: str) -> Credential:
    c = get_cred(db, cred_id)
    if "name" in data: c.name = data["name"]
    if "username" in data: c.username = data["username"]
    if data.get("password"): c.password_enc = encrypt(data["password"], master_key)
    if data.get("enable_password"): c.enable_enc = encrypt(data["enable_password"], master_key)
    for k in ("ssh_port", "protocol_priority", "timeout", "retries", "note"):
        if k in data and hasattr(c, k):
            setattr(c, k, data[k])
    db.commit()
    db.refresh(c)
    return c
