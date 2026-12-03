"""SSE 进度总线：作业进度/行级日志推送，支持断线按 last_event_id 续推（文档 4.3/7）。"""
from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from fastapi.responses import StreamingResponse


@dataclass
class JobStream:
    events: list[dict] = field(default_factory=list)
    subscribers: list[asyncio.Queue] = field(default_factory=list)
    done: bool = False


class ProgressBus:
    def __init__(self) -> None:
        self._streams: dict[int, JobStream] = defaultdict(JobStream)
        self._lock = asyncio.Lock()

    def _stream(self, job_id: int) -> JobStream:
        return self._streams[job_id]

    async def publish(self, job_id: int, event: str, data: Any) -> None:
        """发布事件：落列表供续推，同时推给所有订阅者。"""
        async with self._lock:
            st = self._stream(job_id)
            msg = {"id": len(st.events) + 1, "event": event, "data": data}
            st.events.append(msg)
            if event in ("done", "aborted"):
                st.done = True
            for q in list(st.subscribers):
                try:
                    q.put_nowait(msg)
                except asyncio.QueueFull:
                    pass

    async def stream_response(self, job_id: int, last_event_id: int = 0):
        """生成 SSE 流。先补发历史事件，再实时推送。"""
        st = self._stream(job_id)

        async def gen():
            # 续推：从 last_event_id 之后开始补历史
            for msg in st.events[last_event_id:]:
                yield self._format(msg)
            if st.done:
                return
            q: asyncio.Queue = asyncio.Queue(maxsize=1000)
            st.subscribers.append(q)
            try:
                while True:
                    try:
                        msg = await asyncio.wait_for(q.get(), timeout=15)
                        yield self._format(msg)
                        if msg["event"] in ("done", "aborted"):
                            break
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                if q in st.subscribers:
                    st.subscribers.remove(q)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @staticmethod
    def _format(msg: dict) -> str:
        return (
            f"id: {msg['id']}\n"
            f"event: {msg['event']}\n"
            f"data: {json.dumps(msg['data'], ensure_ascii=False)}\n\n"
        )


bus = ProgressBus()
