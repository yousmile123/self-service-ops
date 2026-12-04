"""数据库会话：SQLAlchemy 2.x，SQLite 默认，可切 PostgreSQL。

SQLite 打开 WAL 与外键，避免作业引擎并发读写阻塞。
"""
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
    echo=False,
)

if settings.DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_pragma(dbapi_conn, _):  # type: ignore[no-untyped-def]
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()


class Base(DeclarativeBase):
    """所有模型基类。"""
    pass


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖注入：每请求一个会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def db_session() -> Generator[Session, None, None]:
    """作业引擎等后台任务用的独立会话上下文。"""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db() -> None:
    """建表。导入所有模型以确保元数据齐全。"""
    from app import models as _models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _ensure_columns()
    _shift_utc_timestamps()


def _ensure_columns() -> None:
    """存量库补列。新增字段时在这里追加，保证老库升级不丢数据。"""
    from sqlalchemy import inspect, text

    # (表名, 列名, 列定义)
    migrations = [
        ("template", "protected", "BOOLEAN DEFAULT FALSE"),  # 演示模板保护标记
        ("device", "last_check_at", "DATETIME"),               # 最近连接检测时间
        ("device", "last_error", "TEXT DEFAULT ''"),           # 最近连接失败原因
        ("device", "name_source", "VARCHAR(16) DEFAULT 'manual'"),  # 设备名来源：manual/collected/mock
        ("device", "asset_no", "VARCHAR(64) DEFAULT ''"),      # 资产编号（远程运维台账）
        ("device", "warranty_until", "VARCHAR(16) DEFAULT ''"),  # 维保到期日
        ("job", "confirm_expire_at", "VARCHAR(32) DEFAULT ''"),  # 下发确认令牌有效期
    ]
    inspector = inspect(engine)
    # 只处理已存在的表（新表 create_all 已建好，无需 ALTER）
    existing = set(inspector.get_table_names())
    for table, column, ddl in migrations:
        if table not in existing:
            continue
        cols = {c["name"] for c in inspector.get_columns(table)}
        if column not in cols:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


# 历史上 TimeMixin 用 SQLite CURRENT_TIMESTAMP（UTC）落库，导致页面时间早 8 小时。
# 这里做一次性修正：把这些表的 created_at/updated_at 平移到本地时区。
# job_log.created_at 由 Python 本地时间写入，不在修正范围内。
_UTC_DEFAULT_TABLES = [
    "device", "device_group", "credential", "template", "template_var", "template_category",
    "job", "job_item", "snapshot", "inspect_item", "inspect_tpl", "inspect_run",
    "inspect_result", "sys_user", "role", "audit_log", "ztp_rule", "ztp_bootstrap",
    "notify_channel", "compliance_baseline", "compliance_rule", "compliance_run",
    "compliance_result", "topo_link", "topo_node_pos", "discovery_record",
]


def _shift_utc_timestamps() -> None:
    """一次性把存量 UTC 时间修正为本地时间（幂等，用 schema_migration 打标记）。"""
    from datetime import datetime, timezone
    from sqlalchemy import inspect, text

    offset_min = round((datetime.now() - datetime.now(timezone.utc).replace(tzinfo=None))
                       .total_seconds() / 60)
    if offset_min == 0:
        return
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS schema_migration "
            "(name TEXT PRIMARY KEY, applied_at TEXT)"
        ))
        done = conn.execute(text(
            "SELECT 1 FROM schema_migration WHERE name = 'utc_to_local_v1'"
        )).fetchone()
        if done:
            return
        for table in _UTC_DEFAULT_TABLES:
            if table not in existing:
                continue
            cols = {c["name"] for c in inspector.get_columns(table)}
            if "created_at" not in cols:
                continue
            sets = [f"created_at = datetime(created_at, '{offset_min:+d} minutes')"]
            if "updated_at" in cols:
                sets.append(f"updated_at = datetime(updated_at, '{offset_min:+d} minutes')")
            conn.execute(text(f"UPDATE {table} SET {', '.join(sets)}"))
        conn.execute(text(
            "INSERT INTO schema_migration (name, applied_at) VALUES "
            "('utc_to_local_v1', datetime('now'))"
        ))
