"""统一错误码与异常：错误码分段 1xxx 参数 / 2xxx 权限 / 3xxx 设备 / 4xxx 作业。"""
from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class BizError(Exception):
    """业务异常，携带业务码与消息。"""

    def __init__(self, code: int, message: str, http_status: int = 400, data: Any = None):
        self.code = code
        self.message = message
        self.http_status = http_status
        self.data = data
        super().__init__(message)


# 参数类 1xxx
INVALID_PARAM = 1001
NOT_FOUND = 1002
DUPLICATE = 1003
VALIDATION = 1004
# 权限类 2xxx
UNAUTHORIZED = 2001
FORBIDDEN = 2002
NEED_CONFIRM = 2003
# 设备类 3xxx
DEVICE_UNREACHABLE = 3001
DEVICE_AUTH_FAILED = 3002
DEVICE_TIMEOUT = 3003
DEVICE_CMD_ERROR = 3004
# 作业类 4xxx
JOB_CONFLICT = 4001
JOB_ABORTED = 4002
JOB_FAILED = 4003


def ok(data: Any = None, message: str = "ok") -> dict:
    """统一成功响应。"""
    return {"code": 0, "message": message, "data": data}


def page(items: list, total: int, page_no: int, size: int) -> dict:
    """统一分页响应。"""
    return ok({"items": items, "total": total, "page": page_no, "size": size})


async def biz_error_handler(_: Request, exc: BizError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.http_status,
        content={"code": exc.code, "message": exc.message, "data": exc.data},
    )
