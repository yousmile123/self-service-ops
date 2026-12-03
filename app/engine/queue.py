"""进程内作业队列：asyncio 队列 + 后台 worker（文档 2.4 任务选型）。

单机可跑，无需 Redis/Celery。人工即时作业优先于定时巡检。
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from app.common.logger import log
from app.engine.worker import JobWorker


@dataclass(order=True)
class QueueItem:
    priority: int  # 越小越优先
    job_id: int = 0
    job_type: str = "deploy"


class JobQueue:
    def __init__(self) -> None:
        self._queue: asyncio.PriorityQueue | None = None
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None:
            self._queue = asyncio.PriorityQueue()
            self._task = asyncio.create_task(self._loop(), name="job-queue")
            log.info("作业队列已启动")

    async def submit(self, job_id: int, job_type: str, priority: int = 5) -> None:
        if self._queue is None:
            self.start()
        assert self._queue is not None
        await self._queue.put(QueueItem(priority, job_id, job_type))
        log.info(f"作业入队 job_id={job_id} type={job_type} priority={priority}")

    async def _loop(self) -> None:
        assert self._queue is not None
        while True:
            item = await self._queue.get()
            try:
                log.info(f"开始执行作业 job_id={item.job_id} type={item.job_type}")
                worker = JobWorker(item.job_id)
                if item.job_type == "inspect":
                    await worker.run_inspect()
                elif item.job_type == "deploy":
                    # commands_map / rollback_map 从 job_item 读取
                    from app.engine.worker import _load_deploy_commands
                    cmds, rollback = _load_deploy_commands(item.job_id)
                    await worker.run_deploy(cmds, rollback)
                elif item.job_type == "backup":
                    await self._run_backup(item.job_id)
                elif item.job_type == "compliance":
                    await worker.run_compliance()
            except Exception as e:
                log.exception(f"作业 {item.job_id} 执行异常: {e}")
            finally:
                self._queue.task_done()

    async def _run_backup(self, job_id: int) -> None:
        """批量备份：逐台使用设备绑定的 SSH 凭证拉配置落快照。"""
        from app.common.db import db_session
        from app.common.crypto import decrypt
        from app.config import settings
        from app.models import Job, JobItem, Device, Snapshot, Credential
        from app.drivers.cli_ssh import make_driver
        with db_session() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            items = db.query(JobItem).filter(JobItem.job_id == job_id).all()
            job.status = "running"
            job.started_at = _now_str()
        ok = fail = 0
        for it in items:
            with db_session() as db:
                dev = db.query(Device).filter(Device.id == it.device_id).first()
                if not dev:
                    continue
                dev_id, host, vendor = dev.id, dev.mgmt_ip, dev.vendor
                cred = db.query(Credential).filter(Credential.id == dev.credential_id).first() if dev.credential_id else None
                cred_data = None
                if cred:
                    cred_data = (
                        cred.username,
                        decrypt(cred.password_enc, settings.MASTER_KEY),
                        decrypt(cred.enable_enc, settings.MASTER_KEY),
                        cred.ssh_port, cred.timeout,
                    )
            if not cred_data:
                with db_session() as db:
                    db.query(JobItem).filter(JobItem.id == it.id).update({
                        "status": "failed", "error": "设备未绑定 SSH 凭证，无法备份",
                    })
                fail += 1
                continue
            username, password, enable, port, timeout = cred_data
            drv = make_driver(vendor, None)
            connected = await drv.connect(
                host, username, password, port, timeout=timeout, enable_password=enable,
            )
            if connected:
                cfg = await drv.get_config()
                with db_session() as db:
                    db.add(Snapshot(device_id=dev_id, job_id=job_id, content=cfg,
                                    reason="daily", checksum=str(hash(cfg))))
                    db.query(JobItem).filter(JobItem.id == it.id).update({"status": "success"})
                ok += 1
            else:
                err = getattr(drv, "last_error", "") or "备份 SSH 连接失败"
                with db_session() as db:
                    db.query(JobItem).filter(JobItem.id == it.id).update({
                        "status": "failed", "error": err,
                    })
                fail += 1
            await drv.close()
        with db_session() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            job.success_count = ok
            job.fail_count = fail
            job.status = "success" if fail == 0 else "partial"
            job.finished_at = _now_str()


def _now_str() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


queue = JobQueue()
