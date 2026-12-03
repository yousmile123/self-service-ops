"""作业护栏：幂等去重、单设备锁、熔断（文档 4.3）。"""
from __future__ import annotations

import asyncio
import hashlib
import time
from dataclasses import dataclass, field


class DeviceLocks:
    """单设备互斥：同一设备同一时刻只允许一个会话。"""

    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}
        self._guard = asyncio.Lock()

    async def acquire(self, device_id: int) -> asyncio.Lock:
        async with self._guard:
            return self._locks.setdefault(device_id, asyncio.Lock())


def fingerprint(device_id: int, template_id: int | None, variables: dict) -> str:
    """幂等指纹：设备+模板+变量。"""
    raw = f"{device_id}|{template_id}|{sorted(variables.items())}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


@dataclass
class CircuitBreaker:
    """熔断器：同类失败率超阈值自动中止作业。"""

    threshold: float = 0.3
    min_samples: int = 3
    total: int = 0
    failed: int = 0
    tripped: bool = False

    def record(self, ok: bool) -> None:
        self.total += 1
        if not ok:
            self.failed += 1
        if self.total >= self.min_samples:
            rate = self.failed / self.total
            if rate > self.threshold:
                self.tripped = True

    @property
    def rate(self) -> float:
        return self.failed / self.total if self.total else 0.0


device_locks = DeviceLocks()
