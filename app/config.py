"""全局配置：全部来自环境变量，提供安全默认值，dev/prod 通过 ENV 切换。"""
from __future__ import annotations

import os
from pathlib import Path

# 项目根目录（app/ 的上一级）
BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """加载 .env 到环境变量（外部已设置的优先），保证任意启动方式配置一致。"""
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


class Settings:
    """集中配置，实例在模块底部单例化。"""

    def __init__(self) -> None:
        # dev=开发（ sqlite + 明文令牌 + 重载），prod=生产（强制改密钥）
        self.ENV = _env("APP_ENV", "dev").lower()
        self.DEBUG = self.ENV == "dev"
        self.APP_NAME = "自助运维助手"
        self.VERSION = "0.1.0"

        # 数据库：默认 SQLite（Windows 版零依赖），Docker 版可通过 URL 切 PostgreSQL
        self.DATABASE_URL = _env("DATABASE_URL", f"sqlite:///{BASE_DIR / 'data' / 'ops.db'}")

        # 应用主密钥 KEK：生产必须显式设置，否则凭证明文风险
        self.MASTER_KEY = _env("APP_MASTER_KEY", "dev-only-master-key-change-me")
        # JWT 签名密钥
        self.JWT_SECRET = _env("APP_JWT_SECRET", "dev-only-jwt-secret-change-me")
        self.JWT_EXPIRE_MINUTES = int(_env("APP_JWT_EXPIRE_MINUTES", "480"))

        # 设备连接默认参数（对应文档 4.2 超时分层）
        self.DEVICE_CONNECT_TIMEOUT = int(_env("DEVICE_CONNECT_TIMEOUT", "30"))
        self.DEVICE_CMD_TIMEOUT = int(_env("DEVICE_CMD_TIMEOUT", "10"))
        self.DEVICE_JOB_TIMEOUT = int(_env("DEVICE_JOB_TIMEOUT", "300"))
        self.JOB_CONCURRENCY = int(_env("JOB_CONCURRENCY", "5"))
        self.DANGER_THRESHOLD = int(_env("DANGER_THRESHOLD", "20"))  # 批量超过 N 台二次确认

        # 设备驱动模式：mock（无真机演示）/ ssh（真实设备）
        self.DRIVER_MODE = _env("DRIVER_MODE", "mock").lower()

        # 文件存储目录
        self.DATA_DIR = BASE_DIR / "data"
        self.SNAPSHOT_DIR = BASE_DIR / "snapshots"
        self.REPORT_DIR = BASE_DIR / "reports"
        self.LOG_DIR = BASE_DIR / "logs"
        for d in (self.DATA_DIR, self.SNAPSHOT_DIR, self.REPORT_DIR, self.LOG_DIR):
            d.mkdir(parents=True, exist_ok=True)

        # 初始管理员
        self.INIT_ADMIN_USER = _env("INIT_ADMIN_USER", "admin")
        self.INIT_ADMIN_PASS = _env("INIT_ADMIN_PASS", "Admin@123456")
        # 演示数据开关：默认关闭，系统干净启动（只有管理员账号）
        # 需要开箱演示时设 SEED_DEMO=true
        self.SEED_DEMO = _env("SEED_DEMO", "false").lower() in ("1", "true", "yes", "on")
        # 内置模板库开关：默认开启。SNMP/SSH/配置/导入模板是平台基础能力，非演示数据
        self.SEED_TEMPLATES = _env("SEED_TEMPLATES", "true").lower() in ("1", "true", "yes", "on")

    def safe_check(self) -> list[str]:
        """生产环境安全检查，返回风险提示列表。"""
        warnings: list[str] = []
        if self.ENV == "prod":
            if self.MASTER_KEY == "dev-only-master-key-change-me":
                warnings.append("APP_MASTER_KEY 仍为默认值，凭证加密形同虚设，必须修改！")
            if self.JWT_SECRET == "dev-only-jwt-secret-change-me":
                warnings.append("APP_JWT_SECRET 仍为默认值，令牌可被伪造，必须修改！")
            if self.INIT_ADMIN_PASS == "Admin@123456":
                warnings.append("初始管理员密码仍为默认值，首次登录后必须修改！")
        return warnings


settings = Settings()
