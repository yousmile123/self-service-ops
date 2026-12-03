"""重置管理员密码为默认值（供 reset-password.bat 调用，也可直接 python reset_password.py）。"""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from app.config import settings
from app.common.db import SessionLocal
from app.modules.audit.models import SysUser
from app.common.auth import hash_password


def main() -> None:
    db = SessionLocal()
    try:
        admin = db.query(SysUser).filter(SysUser.username == settings.INIT_ADMIN_USER).first()
        new_hash = hash_password(settings.INIT_ADMIN_PASS)
        if admin:
            admin.password_hash = new_hash
            admin.active = True
        else:
            db.add(SysUser(
                username=settings.INIT_ADMIN_USER,
                password_hash=new_hash,
                display_name="System Administrator",
                role="admin",
                active=True,
            ))
        db.commit()
        print("[OK] reset:", settings.INIT_ADMIN_USER, "/", settings.INIT_ADMIN_PASS)
    except Exception as exc:
        print("[FAIL]", type(exc).__name__, exc)
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
