"""帮助中心 API：操作手册 Web CHM / PDF / CHM 的清单与下载。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.common.auth import require_role
from app.common.errors import ok
from app.common.logger import log

router = APIRouter(prefix="/api/help", tags=["帮助中心"])

BASE = Path(__file__).resolve().parents[3]
MANUAL_DIR = BASE / "docs" / "manual"

# key -> (显示名, 文件名, 说明, MIME)
FILES: dict[str, tuple[str, str, str, str]] = {
    "webchm": (
        "Web 版手册（网页 CHM）", "自助运维助手操作手册_WebCHM.html",
        "单文件离线帮助：左侧目录树 + 全文搜索 + 主题切换，双击即可打开",
        "text/html; charset=utf-8",
    ),
    "pdf": (
        "PDF 版手册", "自助运维助手操作手册.pdf",
        "A4 排版，适合打印与归档", "application/pdf",
    ),
    "chm": (
        "CHM 版手册", "自助运维助手操作手册.chm",
        "Windows 原生 HTML Help 帮助文件，双击打开", "application/octet-stream",
    ),
    "markdown": (
        "Markdown 源文件", "OPERATIONS_MANUAL.md",
        "手册源文件，可自行改写后再生成其他格式", "text/markdown; charset=utf-8",
    ),
    "ztp-guide": (
        "零配开局实施指南（网页版）", "零配开局实施指南_WebCHM.html",
        "端到端链路、支持矩阵、部署步骤、限制与验收清单，单文件离线可打开", "text/html; charset=utf-8",
    ),
    "ztp-guide-md": (
        "零配开局实施指南（Markdown）", "ZTP_GUIDE.md",
        "开局指南源文件，可按需改写", "text/markdown; charset=utf-8",
    ),
}


def _entry(key: str) -> tuple[str, str, str, str]:
    item = FILES.get(key)
    if not item:
        raise HTTPException(status_code=404, detail="未知的手册文件类型")
    return item


@router.get("/manifest")
def manifest(_=Depends(require_role("observer"))):
    """列出可下载的操作手册交付物（含可用性）。"""
    items = []
    for key, (name, filename, desc, mime) in FILES.items():
        path = MANUAL_DIR / filename
        items.append({
            "key": key, "name": name, "desc": desc, "mime": mime,
            "available": path.exists(),
            "size": path.stat().st_size if path.exists() else 0,
        })
    return ok(items)


@router.get("/download/{key}")
def download(key: str, _=Depends(require_role("observer"))):
    """下载指定格式的操作手册。"""
    name, filename, _desc, mime = _entry(key)
    path = MANUAL_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"{name} 尚未生成")
    log.info(f"下载操作手册: {name} by {_.username if hasattr(_, 'username') else 'unknown'}")
    return FileResponse(path, filename=filename, media_type=mime)
