"""自助运维助手应用入口：装配路由、注册能力、启动任务引擎。"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings, BASE_DIR
from app.common.db import init_db, SessionLocal
from app.common.errors import BizError, biz_error_handler, ok
from app.common.logger import log
from app.common.auth import hash_password, verify_password
from app.modules.audit.models import SysUser

# 各能力模块路由
from app.modules.audit.api import router as audit_router
from app.modules.asset.api import router as asset_router
from app.modules.cred.api import router as cred_router
from app.modules.template.api import router as template_router
from app.modules.deploy.api import router as deploy_router
from app.modules.inspect.api import router as inspect_router
from app.modules.backup.api import router as backup_router
from app.modules.ztp.api import router as ztp_router
from app.modules.notify.api import router as notify_router
from app.modules.compliance.api import router as compliance_router
from app.modules.help.api import router as help_router
from app.modules.topo.api import router as topo_router
from app.modules.dashboard.api import router as dashboard_router


def seed_data() -> None:
    """初始化：建表 + 初始管理员 + 演示种子数据。"""
    init_db()
    db = SessionLocal()
    try:
        # 初始管理员：不存在则创建；dev 模式下若已存在但密码对不上（旧环境/旧哈希/改过配置）
        # 自动重置为文档中的默认密码，避免"开箱即用却登不上"。prod 模式绝不自动改密码。
        admin = db.query(SysUser).filter(SysUser.username == settings.INIT_ADMIN_USER).first()
        if not admin:
            db.add(SysUser(
                username=settings.INIT_ADMIN_USER,
                password_hash=hash_password(settings.INIT_ADMIN_PASS),
                display_name="系统管理员", role="admin", active=True,
            ))
            log.info(f"初始管理员已创建：{settings.INIT_ADMIN_USER}")
        elif settings.ENV == "dev" and not verify_password(settings.INIT_ADMIN_PASS, admin.password_hash):
            admin.password_hash = hash_password(settings.INIT_ADMIN_PASS)
            log.warning(
                f"[密码自愈] 检测到 {settings.INIT_ADMIN_USER} 的密码与默认密码不一致，"
                f"已在 dev 模式重置为 INIT_ADMIN_PASS。生产环境请关闭此行为。"
            )
        # 模板分组是模板中心的基础能力，始终幂等写入（内置分组可重命名、不可删除）。
        from app.modules.template.builtins import seed_builtin_categories
        n_cats = seed_builtin_categories(db)
        if n_cats:
            log.info(f"内置模板分组已写入 {n_cats} 个")
        # 内置模板库：与演示数据解耦，默认开启（SEED_TEMPLATES=true）。
        # 这些是平台基础能力（SNMP/SSH/配置/导入模板），不是假设备数据。
        if settings.SEED_TEMPLATES:
            from app.modules.template.builtins import seed_builtin_templates
            n = seed_builtin_templates(db)
            if n:
                log.info(f"内置模板库已写入 {n} 个模板")
        # 巡检脚本是巡检中心的核心能力数据，不依赖演示开关，始终幂等写入。
        from app.modules.inspect.builtins import seed_builtin_scripts
        n_scripts = seed_builtin_scripts(db)
        if n_scripts:
            log.info(f"内置巡检脚本已写入 {n_scripts} 条")
        # 开局模板与默认规则同样是快速开局的基础能力，不依赖演示开关。
        from app.modules.ztp.builtins import seed_builtin_ztp
        n_ztp = seed_builtin_ztp(db)
        if n_ztp:
            log.info(f"内置开局数据已写入 {n_ztp} 条")
        # 演示数据：默认关闭（SEED_DEMO=false），系统干净启动，只有管理员账号。
        # 需要开箱演示时在 .env 设 SEED_DEMO=true。
        if settings.SEED_DEMO:
            from app.modules.asset.models import Device as _Dev
            if db.query(_Dev).count() == 0:
                _seed_demo(db)
            from app.modules.compliance.core import seed_builtin_baselines
            seed_builtin_baselines(db)
            log.info("演示种子数据已写入（SEED_DEMO=true）")
        else:
            log.info("演示数据已关闭（SEED_DEMO=false），系统干净启动")
        db.commit()
    finally:
        db.close()


def _seed_demo(db) -> None:
    """演示数据：分组、设备、凭证、模板、巡检项、巡检模板。"""
    from app.modules.asset.models import Device, DeviceGroup
    from app.modules.cred.models import Credential
    from app.modules.template.models import Template
    from app.common.crypto import encrypt

    g1 = DeviceGroup(name="核心机房-A", dimension="room", description="A 机房核心区")
    g2 = DeviceGroup(name="业务系统-ERP", dimension="biz", description="ERP 业务系统")
    g3 = DeviceGroup(name="核心层", dimension="role", description="核心交换")
    db.add_all([g1, g2, g3])
    db.flush()

    cred = Credential(
        name="网络设备通用凭证", username="admin",
        password_enc=encrypt("Huawei@123", settings.MASTER_KEY),
        enable_enc="", ssh_port=22, protocol_priority="cli", timeout=30, retries=2,
    )
    db.add(cred)
    db.flush()

    devices = [
        Device(name="SW-CORE-01", mgmt_ip="10.0.0.11", vendor="huawei", model="S5720-36C-EI",
               version="V500R005", serial="210235A1", room="A机房", rack="A01", u_position="U12",
               role="core", biz_system="ERP", tags=["核心", "生产"], group_ids=[g1.id, g2.id, g3.id],
               owner="张工", credential_id=cred.id, managed=True, online="online"),
        Device(name="SW-ACC-01", mgmt_ip="10.0.0.12", vendor="huawei", model="S5735-24T4S",
               version="V500R005", serial="210235A2", room="A机房", rack="A02", u_position="U8",
               role="access", biz_system="ERP", tags=["接入"], group_ids=[g1.id, g2.id],
               owner="张工", credential_id=cred.id, managed=True, online="online"),
        Device(name="SW-ACC-02", mgmt_ip="10.0.0.13", vendor="h3c", model="S6520-30C-EI",
               version="V7.1.070", serial="210235A3", room="B机房", rack="B01", u_position="U6",
               role="access", biz_system="OA", tags=["接入", "备份"], group_ids=[g3.id],
               owner="李工", credential_id=cred.id, managed=True, online="online"),
        Device(name="SW-AGG-01", mgmt_ip="10.0.0.14", vendor="huawei", model="S5730-44C-HI",
               version="V500R005", serial="210235A4", room="B机房", rack="B02", u_position="U15",
               role="agg", biz_system="OA", tags=["汇聚"], group_ids=[g1.id],
               owner="李工", credential_id=cred.id, managed=False, online="offline"),
    ]
    db.add_all(devices)

    tmpl = Template(
        name="交换机开局基础配置", vendor="huawei", role="access", version=1,
        schema={
            "type": "object",
            "required": ["hostname", "vlan_id", "ntp_server"],
            "properties": {
                "hostname": {"type": "string"},
                "vlan_id": {"type": "integer"},
                "ntp_server": {"type": "string"},
                "snmp_community": {"type": "string"},
            },
        },
        body=(
            "system-view\n"
            "sysname {{ hostname }}\n"
            "vlan batch {{ vlan_id }}\n"
            "stelnet server enable\n"
            "ntp-service unicast-server {{ ntp_server }}\n"
            "snmp-agent community read {{ snmp_community | default('public') }}\n"
            "quit\nsave"
        ),
        rollback_body=(
            "system-view\n"
            "undo ntp-service unicast-server {{ ntp_server }}\n"
            "undo vlan {{ vlan_id }}\n"
            "quit"
        ),
        description="华为交换机开局：主机名/VLAN/SSH/NTP/SNMP",
        active=True,
    )
    db.add(tmpl)

    # 巡检脚本与模板由 seed_builtin_scripts() 统一写入，不随演示数据开关变化。
    log.info("演示种子数据已写入")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动：初始化数据 + 启动作业队列；关闭：清理。"""
    log.info(f"启动 {settings.APP_NAME} v{settings.VERSION} (ENV={settings.ENV}, DRIVER={settings.DRIVER_MODE})")
    for w in settings.safe_check():
        log.warning(f"[安全检查] {w}")
    seed_data()
    from app.engine.queue import queue, recover_stale_jobs
    # 上次进程退出时没跑完的作业不能永远停在"执行中"
    recover_stale_jobs()
    queue.start()
    yield
    await queue.stop()
    log.info("应用已停止")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.VERSION,
    description="面向华为 / H3C 网络设备的变更与巡检操作台",
    lifespan=lifespan,
)

app.add_exception_handler(BizError, biz_error_handler)


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    """兜底异常：统一返回 {code,message,data}。

    否则 FastAPI 默认返回 {"detail": "Internal Server Error"}，
    前端拿不到 message，只能弹一句"请求失败 (500)"，排障时完全没线索。
    """
    log.exception(f"未捕获异常 {request.method} {request.url.path}: {type(exc).__name__}: {exc}")
    detail = f"{type(exc).__name__}: {exc}" if settings.DEBUG else "服务器内部错误，请查看服务端日志"
    return JSONResponse(
        status_code=500,
        content={"code": 5000, "message": f"服务器内部错误（{detail}）", "data": None},
    )

# 注册能力路由
app.include_router(audit_router)
app.include_router(asset_router)
app.include_router(cred_router)
app.include_router(template_router)
app.include_router(deploy_router)
app.include_router(inspect_router)
app.include_router(backup_router)
app.include_router(ztp_router)
app.include_router(notify_router)
app.include_router(compliance_router)
app.include_router(help_router)
app.include_router(topo_router)
app.include_router(dashboard_router)


@app.get("/api/health")
def health():
    return ok({"status": "up", "version": settings.VERSION, "driver": settings.DRIVER_MODE})


@app.get("/api/config")
def public_config():
    """前端公开配置：驱动模式（决定 UI 提示）。"""
    return ok({"driver_mode": settings.DRIVER_MODE, "app_name": settings.APP_NAME,
               "version": settings.VERSION})


# 静态资源与 SPA 回退：前端构建产物放 web/dist
WEB_DIST = BASE_DIR / "web" / "dist"
if (WEB_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

# Web CHM 帮助页：单文件静态资源，供右上角“帮助”弹窗 iframe 内嵌。
# 构建产物优先，未构建时回退到 public 源目录，便于开发期直接联调。
HELP_DIR = WEB_DIST / "help" if (WEB_DIST / "help" / "index.html").exists() else BASE_DIR / "web" / "public" / "help"
if (HELP_DIR / "index.html").exists():
    app.mount("/help", StaticFiles(directory=HELP_DIR, html=True), name="help")


@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"code": 1002, "message": "接口不存在", "data": None})
    index = WEB_DIST / "index.html"
    if index.exists():
        # 入口页不缓存：每次构建后浏览器立即拿到新的 asset hash，不会停留在旧页面
        return FileResponse(index, headers={"Cache-Control": "no-cache, must-revalidate"})
    return JSONResponse(
        status_code=200,
        content={
            "code": 0,
            "message": "后端已运行。前端静态文件未构建，请先执行 web 目录下的 npm run build。",
            "data": {"api_docs": "/docs", "health": "/api/health"},
        },
    )
