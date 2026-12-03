"""凭证管理 API。查看明文需二次确认并写审计（文档 3.2）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.common.db import get_db
from app.common.crypto import decrypt
from app.common.errors import ok
from app.common.auth import require_role
from app.modules.cred import core
from app.modules.audit.core import write_audit
from app.drivers.cli_ssh import CliSshDriver
from app.common.errors import BizError

router = APIRouter(prefix="/api/credentials", tags=["凭证管理"])


class CredIn(BaseModel):
    name: str
    username: str
    password: str = ""
    enable_password: str = ""
    ssh_port: int = 22
    protocol_priority: str = "cli"
    timeout: int = 30
    retries: int = 2
    note: str = ""


class TestIn(BaseModel):
    """试连：可用已存凭证，也可直接传待保存的账号密码（保存前验证）。"""
    host: str
    credential_id: int | None = None
    vendor: str = "huawei"
    username: str = ""
    password: str = ""
    enable_password: str = ""
    ssh_port: int = 22
    timeout: int = 15


@router.get("")
def list_creds(db: Session = Depends(get_db), _=Depends(require_role("operator"))):
    return ok(core.list_creds(db))


@router.post("/test")
async def test_connection(data: TestIn, db: Session = Depends(get_db),
                          user=Depends(require_role("operator"))):
    """真实 SSH 试连校验：始终使用 SSH 驱动，不受 DRIVER_MODE 影响。"""
    host = data.host.strip()
    if not host:
        raise BizError(1001, "请填写目标设备管理 IP")
    if data.credential_id:
        c = core.get_cred(db, data.credential_id)
        username = c.username
        password = decrypt(c.password_enc, settings.MASTER_KEY)
        enable = decrypt(c.enable_enc, settings.MASTER_KEY)
        port, timeout = c.ssh_port, c.timeout
    else:
        username, password, enable = data.username, data.password, data.enable_password
        port, timeout = data.ssh_port, data.timeout
    if not username or not password:
        raise BizError(1001, "请提供 SSH 用户名与密码，或选择已保存凭证")

    driver = CliSshDriver(vendor=data.vendor)
    try:
        connected = await driver.connect(
            host, username, password, port, timeout=timeout, enable_password=enable,
        )
        if not connected:
            write_audit(db, user.username, "credential.test", host, f"试连失败：{driver.last_error}")
            return ok({"ok": False, "error": driver.last_error or "SSH 连接失败"})
        result = await driver.run("display version", timeout=timeout)
        write_audit(db, user.username, "credential.test", host, "试连成功")
        return ok({
            "ok": True, "error": "", "output": result.output[:600],
        })
    finally:
        await driver.close()


@router.post("")
def create_cred(data: CredIn, db: Session = Depends(get_db), user=Depends(require_role("operator"))):
    c = core.create_cred(db, data.model_dump(), settings.MASTER_KEY)
    write_audit(db, user.username, "credential.create", c.name)
    return ok({"id": c.id}, "凭证已创建")


@router.put("/{cred_id}")
def update_cred(cred_id: int, data: CredIn, db: Session = Depends(get_db),
                user=Depends(require_role("operator"))):
    c = core.update_cred(db, cred_id, data.model_dump(), settings.MASTER_KEY)
    write_audit(db, user.username, "credential.update", c.name)
    return ok({"id": c.id}, "凭证已更新")


@router.get("/{cred_id}/reveal")
def reveal_cred(cred_id: int, x_confirm: str | None = Header(default=None),
                db: Session = Depends(get_db), user=Depends(require_role("admin"))):
    """查看明文：需 X-Confirm: true，且写审计。"""
    if x_confirm != "true":
        from app.common.errors import NEED_CONFIRM, BizError
        raise BizError(NEED_CONFIRM, "查看明文需二次确认（X-Confirm: true）", 428)
    c = core.get_cred(db, cred_id)
    write_audit(db, user.username, "credential.reveal", c.name, f"查看 {c.username} 明文口令")
    return ok({"username": c.username, "password": decrypt(c.password_enc, settings.MASTER_KEY)})
