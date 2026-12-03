"""鉴权：JWT 登录、密码哈希、角色权限校验（对应文档 3.9 权限三层）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.config import settings
from app.common.db import get_db
from app.common.errors import FORBIDDEN, UNAUTHORIZED, BizError
from app.modules.audit.models import SysUser

# 直接用 bcrypt 原生 API，避免 passlib 与 bcrypt 版本组合的兼容坑
# （passlib 1.7.x + bcrypt 4/5 在部分环境下 verify 会静默失败）
ROLE_LEVEL = {"observer": 0, "operator": 1, "admin": 2}


def hash_password(raw: str) -> str:
    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(raw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(raw.encode("utf-8"), hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False


def make_token(username: str, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.JWT_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm="HS256")


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise BizError(UNAUTHORIZED, "登录已过期，请重新登录", 401)
    except jwt.InvalidTokenError:
        raise BizError(UNAUTHORIZED, "无效令牌", 401)


def current_user(
    authorization: str | None = Header(default=None),
    token: str | None = None,  # query 兜底：EventSource 无法自定义 Header
    db: Session = Depends(get_db),
) -> SysUser:
    """FastAPI 依赖：解析 Bearer 令牌，返回当前用户。"""
    raw_token = None
    if authorization and authorization.startswith("Bearer "):
        raw_token = authorization[7:]
    elif token:
        raw_token = token
    if not raw_token:
        raise BizError(UNAUTHORIZED, "未登录", 401)
    payload = decode_token(raw_token)
    user = db.query(SysUser).filter(SysUser.username == payload.get("sub")).first()
    if not user or not user.active:
        raise BizError(UNAUTHORIZED, "用户不存在或已禁用", 401)
    return user


def require_role(min_role: str):
    """角色门槛依赖工厂：observer < operator < admin。"""
    def checker(user: SysUser = Depends(current_user)) -> SysUser:
        if ROLE_LEVEL.get(user.role, -1) < ROLE_LEVEL[min_role]:
            raise BizError(FORBIDDEN, f"需要 {min_role} 及以上角色", 403)
        return user
    return checker
