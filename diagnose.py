"""登录问题一键诊断：输出启动链路的关键状态，定位"默认密码登不上"的根因。

用法：双击 diagnose.bat 或执行  python diagnose.py
"""
from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))


def line(title: str) -> None:
    print(f"\n{'=' * 60}\n  {title}\n{'=' * 60}")


def main() -> None:
    line("1. 运行环境")
    print(f"  Python: {sys.version.split()[0]}  ({sys.executable})")
    try:
        import bcrypt
        import jwt
        import sqlalchemy
        import fastapi
        print(f"  fastapi={fastapi.__version__} sqlalchemy={sqlalchemy.__version__} "
              f"bcrypt={bcrypt.__version__} PyJWT={jwt.__version__}")
    except Exception as e:
        print(f"  [错误] 依赖缺失: {e}")

    line("2. 配置 (.env)")
    env_file = BASE / ".env"
    example = BASE / ".env.example"
    print(f"  .env: {'存在' if env_file.exists() else '缺失'}"
          f"   .env.example: {'存在' if example.exists() else '缺失'}")
    if not env_file.exists() and example.exists():
        print("  -> 提示：start-windows.bat 首次启动会自动复制，无需手动处理")
    from app.config import settings
    print(f"  APP_ENV={settings.ENV}  DRIVER_MODE={settings.DRIVER_MODE}")
    print(f"  DATABASE_URL={settings.DATABASE_URL}")
    print(f"  INIT_ADMIN_USER={settings.INIT_ADMIN_USER}")
    print(f"  INIT_ADMIN_PASS={settings.INIT_ADMIN_PASS}")

    line("3. 数据库与账号")
    from app.common.db import SessionLocal
    from app.modules.audit.models import SysUser
    from app.common.auth import verify_password
    db = SessionLocal()
    try:
        users = db.query(SysUser).all()
        if not users:
            print("  [异常] 用户表为空 —— 服务首次启动会自动建管理员")
        for u in users:
            print(f"  用户: {u.username}  角色={u.role}  启用={u.active}"
                  f"  默认密码校验={'通过' if verify_password(settings.INIT_ADMIN_PASS, u.password_hash) else '失败'}"
                  f"  hash前12位={u.password_hash[:12]}")
    except Exception as e:
        print(f"  [错误] 读取用户失败: {e}")
    finally:
        db.close()

    # SQLite WAL 状态（数据可能留在 -wal 里，单独复制 ops.db 会丢）
    db_path = BASE / "data" / "ops.db"
    if db_path.exists():
        print(f"  主库大小: {db_path.stat().st_size} B")
        wal = db_path.with_name("ops.db-wal")
        if wal.exists():
            print(f"  WAL 大小: {wal.stat().st_size} B  "
                  f"{'-> 注意：大量数据在 WAL 中，复制项目时请一并复制 -wal/-shm 或先停服务' if wal.stat().st_size > 4096 else ''}")

    line("4. 端口 8000")
    s = socket.socket()
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", 8000))
        print("  [占用] 8000 端口已有服务在监听 —— 若双击 bat 后登录不对，"
              "很可能浏览器打开的是之前启动的旧实例")
    except OSError:
        print("  [空闲] 8000 端口可用")
    finally:
        s.close()

    line("5. 建议")
    print("  若上面显示'默认密码校验=失败'，执行 reset-password.bat 一键重置。")
    print("  若显示'端口占用'，先关闭旧服务（任务管理器结束 python.exe），再启动。")
    print("  若用户表为空或数据库异常，删除 data/ops.db* 后重新启动即可重建。")


if __name__ == "__main__":
    main()
