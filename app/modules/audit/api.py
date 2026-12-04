"""权限与审计 API：登录、审计流水、用户管理。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.db import get_db
from app.common.errors import ok, page as page_resp, UNAUTHORIZED, BizError
from app.common.auth import (
    hash_password, verify_password, make_token, require_role, SysUser,
)
from app.modules.audit.models import SysUser as User
from app.modules.audit.core import write_audit, list_audit

router = APIRouter(prefix="/api", tags=["权限与审计"])


class LoginIn(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(data: LoginIn, req: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == data.username, User.active == True).first()
    if not user or not verify_password(data.password, user.password_hash):
        raise BizError(UNAUTHORIZED, "用户名或密码错误", 401)
    from datetime import datetime
    user.last_login = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.commit()
    write_audit(db, user.username, "login", "system", f"登录 IP={req.client.host if req.client else ''}")
    return ok({
        "token": make_token(user.username, user.role),
        "username": user.username, "display_name": user.display_name,
        "role": user.role,
    })


@router.get("/auth/me")
def me(user: SysUser = Depends(require_role("observer"))):
    return ok({"username": user.username, "display_name": user.display_name, "role": user.role})


@router.get("/audit-logs")
def audit_logs(action: str = "", user: str = "", keyword: str = "",
               page: int = 1, size: int = 20,
               db: Session = Depends(get_db), _=Depends(require_role("observer"))):
    items, total = list_audit(db, action, user, keyword, page, size)
    return page_resp([{
        "id": a.id, "user": a.user, "action": a.action, "target": a.target,
        "detail": a.detail, "ip": a.ip, "created": a.created,
    } for a in items], total, page, size)


@router.get("/users")
def list_users(db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    rows = db.query(User).order_by(User.id).all()
    return ok([{"id": u.id, "username": u.username, "display_name": u.display_name,
                "role": u.role, "active": u.active, "last_login": u.last_login} for u in rows])


class UserIn(BaseModel):
    username: str
    password: str = ""
    display_name: str = ""
    role: str = "operator"
    # None = 不改动（前端"停用账号"这类操作不带分组，用 [] 会把原分组清空）
    groups: list[int] | None = None
    active: bool = True


@router.post("/users")
def create_user(data: UserIn, db: Session = Depends(get_db),
                op=Depends(require_role("admin"))):
    if db.query(User).filter(User.username == data.username).first():
        raise BizError(1003, "用户名已存在")
    u = User(
        username=data.username, password_hash=hash_password(data.password or "ChangeMe@123"),
        display_name=data.display_name or data.username, role=data.role,
        groups=data.groups or [], active=data.active,
    )
    db.add(u)
    db.commit()
    write_audit(db, op.username, "user.create", data.username)
    return ok({"id": u.id}, "用户已创建")


@router.put("/users/{uid}")
def update_user(uid: int, data: UserIn, db: Session = Depends(get_db),
                op=Depends(require_role("admin"))):
    u = db.query(User).filter(User.id == uid).first()
    if not u:
        raise BizError(1002, "用户不存在")
    # 防把自己锁在门外：唯一的管理员不能被降级/停用，也不能操作自己。
    # 没有这道校验，管理员一不留神把自己改成观察者，系统就再也进不了设置页。
    losing_admin = u.role == "admin" and (data.role != "admin" or not data.active)
    if losing_admin:
        if u.id == op.id:
            raise BizError(1001, "不能降级或停用当前登录的账号，请让另一位管理员操作")
        active_admins = db.query(User).filter(
            User.role == "admin", User.active == True).count()
        if active_admins <= 1:
            raise BizError(1001, "系统至少需要保留一个启用的管理员账号")
    u.display_name = data.display_name or u.display_name
    u.role = data.role
    if data.groups is not None:
        u.groups = data.groups
    u.active = data.active
    if data.password:
        u.password_hash = hash_password(data.password)
    db.commit()
    write_audit(db, op.username, "user.update", u.username,
                f"role={u.role} active={u.active}" + ("（重置密码）" if data.password else ""))
    return ok(message="用户已更新")


@router.get("/registry")
def registry(_=Depends(require_role("observer"))):
    """能力注册表：供前端生成菜单。"""
    import yaml
    from pathlib import Path
    p = Path(__file__).resolve().parents[2] / "registry.yaml"
    with open(p, encoding="utf-8") as f:
        return ok(yaml.safe_load(f).get("capabilities", []))
