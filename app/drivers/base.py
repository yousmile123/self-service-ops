"""驱动基类：厂商抽象只暴露六个方法（文档 4.1）。

连接 / 执行单条 / 执行多条 / 拉全量配置 / 保存配置 / 断开。
所有厂商差异（提示符、分页、保存命令、确认提示）由 VendorProfile 承担。
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable

from app.config import settings
from app.common.logger import log


@dataclass
class CmdResult:
    command: str
    output: str
    ok: bool = True
    error: str = ""
    elapsed: float = 0.0


@dataclass
class VendorProfile:
    """厂商命令与提示符差异。"""
    name: str
    prompt_patterns: list[str]
    config_prompt: str
    disable_pager_cmd: str
    save_cmd: str
    confirm_map: dict[str, str] = field(default_factory=dict)
    rollback_prefix: str = "undo "

    def is_config_prompt(self, line: str) -> bool:
        return self.config_prompt in line


def get_vendor_profile(vendor: str) -> VendorProfile:
    """返回厂商命令画像。"""
    if vendor == "h3c":
        return VendorProfile(
            name="h3c",
            prompt_patterns=[r"<[^>]+>", r"\[[^\]]+\]"],
            config_prompt="]",
            disable_pager_cmd="screen-length disable",
            save_cmd="save force",
            confirm_map={"Are you sure": "y", "Continue?": "y", "This command will": "y"},
            rollback_prefix="undo ",
        )
    # 默认华为
    return VendorProfile(
        name="huawei",
        prompt_patterns=[r"<[^>]+>", r"\[[^\]]+\]"],
        config_prompt="]",
        disable_pager_cmd="screen-length 0 temporary",
        save_cmd="save",
        confirm_map={"Are you sure to continue?": "y", "Warning:": "y", "Continue?[Y/N]": "y"},
        rollback_prefix="undo ",
    )


class BaseDriver:
    """六方法驱动接口。所有驱动实现此接口。"""

    def __init__(self, vendor: str = "huawei", on_log: Callable | None = None):
        self.vendor = vendor
        self.profile = get_vendor_profile(vendor)
        self.on_log = on_log or (lambda direction, content: None)
        self.connected = False
        # 最近一次命令交互看到的设备提示符（如 <sw1> / [sw1]）。
        # 设备没配 sysname 时，提示符就是它实际使用的名字，可作为设备名兜底。
        self.last_prompt = ""
        self.last_error = ""

    async def _log(self, direction: str, content: str) -> None:
        result = self.on_log(direction, content)
        if inspect.isawaitable(result):
            await result

    async def connect(self, host: str, username: str, password: str, port: int = 22, **kw) -> bool:
        raise NotImplementedError

    async def run(self, command: str, timeout: int | None = None) -> CmdResult:
        """执行单条命令。"""
        raise NotImplementedError

    async def run_many(self, commands: list[str]) -> list[CmdResult]:
        """同一会话内连续执行多条命令（文档 3.5 性能要点）。"""
        results: list[CmdResult] = []
        for cmd in commands:
            results.append(await self.run(cmd))
        return results

    async def get_config(self) -> str:
        """拉全量配置。"""
        raise NotImplementedError

    async def save_config(self) -> bool:
        """保存配置。"""
        raise NotImplementedError

    async def close(self) -> None:
        raise NotImplementedError

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()
