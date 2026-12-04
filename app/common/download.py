"""下载响应工具：统一附件文件名编码。

浏览器对非 ASCII 文件名的处理不一致，这里同时给两套：
- ``filename=``：纯 ASCII 兜底名，给不认 RFC 5987 的老客户端；
- ``filename*=UTF-8''``：真正的中文名，Chrome / Edge / Firefox 都会优先用它。
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import quote

from fastapi.responses import Response

XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ZIP_MEDIA = "application/zip"
TEXT_MEDIA = "text/plain; charset=utf-8"

# 文件名里不能出现的字符（Windows 更严格），统一换成下划线
_ILLEGAL = re.compile(r'[\\/:*?"<>|\s]+')


def safe_name(name: str | None, fallback: str = "device") -> str:
    """把设备名等用户输入变成可安全用作文件名的片段。"""
    text = _ILLEGAL.sub("_", (name or "").strip()).strip("._")
    return text or fallback


def date_stamp(dt: datetime | None = None) -> str:
    """文件名里的日期段：YYYYMMDD。

    设备文本统一按「设备名_日期.txt」命名，例如 ``sw1_20261204.txt``——
    运维拿到文件一眼就知道是哪台设备、哪天的，不需要再猜快照号。
    """
    return (dt or datetime.now()).strftime("%Y%m%d")


def attachment(content: bytes, filename: str, media_type: str,
               ascii_name: str | None = None) -> Response:
    """构造附件下载响应。"""
    fallback = ascii_name
    if not fallback:
        fallback = filename.encode("ascii", "ignore").decode()
        fallback = re.sub(r"_+", "_", fallback).strip("_-.") or "download"
    disposition = (
        f'attachment; filename="{fallback}"; '
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )
    return Response(content=content, media_type=media_type,
                    headers={"Content-Disposition": disposition})
