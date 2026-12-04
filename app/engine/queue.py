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
    """多消费者作业队列。

    并发度取 JOB_CONCURRENCY（默认 5）：一个批备份卡住时，巡检/下发仍能推进。
    每个消费者独立 try/except，异常必须把作业落到失败态，否则页面永远停在"执行中"。
    """

    def __init__(self) -> None:
        self._queue: asyncio.PriorityQueue | None = None
        self._tasks: list[asyncio.Task] = []
        # 用户点了「中止」的作业：消费者在开跑前、每台设备前都会检查这个集合，
        # 让正在执行的作业能尽快停下来，而不是必须等全部 30 台跑完。
        self._cancelled: set[int] = set()

    def request_cancel(self, job_id: int) -> None:
        self._cancelled.add(job_id)

    def is_cancelled(self, job_id: int) -> bool:
        return job_id in self._cancelled

    def clear_cancel(self, job_id: int) -> None:
        self._cancelled.discard(job_id)

    def start(self) -> None:
        if self._tasks:
            return
        from app.config import settings
        self._queue = asyncio.PriorityQueue()
        workers = max(1, int(settings.JOB_CONCURRENCY))
        self._tasks = [
            asyncio.create_task(self._loop(i + 1), name=f"job-queue-{i + 1}")
            for i in range(workers)
        ]
        log.info(f"作业队列已启动（{workers} 个消费者）")

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        self._tasks = []
        self._queue = None
        log.info("作业队列已停止")

    async def submit(self, job_id: int, job_type: str, priority: int = 5) -> None:
        if self._queue is None:
            self.start()
        assert self._queue is not None
        await self._queue.put(QueueItem(priority, job_id, job_type))
        log.info(f"作业入队 job_id={job_id} type={job_type} priority={priority}")

    async def _loop(self, worker_no: int = 1) -> None:
        assert self._queue is not None
        while True:
            item = await self._queue.get()
            try:
                log.info(f"[w{worker_no}] 开始执行作业 job_id={item.job_id} type={item.job_type}")
                await self._dispatch(item)
            except asyncio.CancelledError:
                await self._mark_failed(item.job_id, "服务停止，作业被中断（重启后可在配置下发重新执行）")
                raise
            except Exception as e:
                log.exception(f"作业 {item.job_id} 执行异常: {e}")
                await self._mark_failed(item.job_id, f"作业执行异常：{type(e).__name__}: {e}")
            finally:
                self._queue.task_done()

    async def _dispatch(self, item: QueueItem) -> None:
        try:
            await self._dispatch_inner(item)
        finally:
            # 无论正常结束还是异常，标记都要清掉，避免集合随作业数无限增长
            self.clear_cancel(item.job_id)

    async def _dispatch_inner(self, item: QueueItem) -> None:
        # 排队期间被用户中止：不必再连设备
        if self.is_cancelled(item.job_id):
            self.clear_cancel(item.job_id)
            await self._mark_aborted(item.job_id, "用户手动中止（尚未开始执行）")
            return
        worker = JobWorker(item.job_id)
        if item.job_type == "inspect":
            await worker.run_inspect()
        elif item.job_type in ("deploy", "rollback"):
            # 回滚作业同样走下发引擎：命令已按子项写入 job_item.commands。
            # 之前遗漏 rollback 分支，导致"一键回滚"创建的作业永远不执行。
            from app.engine.worker import _load_deploy_commands
            cmds, rollback = _load_deploy_commands(item.job_id)
            await worker.run_deploy(cmds, rollback)
        elif item.job_type == "backup":
            await self._run_backup(item.job_id)
        elif item.job_type == "compliance":
            await worker.run_compliance()
        else:
            await self._mark_failed(item.job_id, f"未知作业类型：{item.job_type}")

    async def _mark_aborted(self, job_id: int, reason: str) -> None:
        """作业被主动中止：未开始的子项标 skipped，已完成的保留结果。"""
        try:
            from app.common.db import db_session
            from app.models import Job, JobItem
            from app.common.sse import bus
            with db_session() as db:
                job = db.query(Job).filter(Job.id == job_id).first()
                if not job:
                    return
                job.status = "aborted"
                job.finished_at = _now_str()
                summary = job.summary if isinstance(job.summary, dict) else {}
                job.summary = {**summary, "abort_reason": reason}
                db.query(JobItem).filter(
                    JobItem.job_id == job_id,
                    JobItem.status.in_(["pending", "dryrun"]),
                ).update({"status": "skipped", "error": reason}, synchronize_session=False)
            await bus.publish(job_id, "aborted", {"reason": reason})
        except Exception:
            log.exception(f"标记作业中止时出错 job_id={job_id}")

    async def _mark_failed(self, job_id: int, reason: str) -> None:
        """兜底：任何未捕获异常/未知类型都要把作业和子项落到失败态。"""
        try:
            from app.common.db import db_session
            from app.models import Job, JobItem
            from app.common.sse import bus
            with db_session() as db:
                job = db.query(Job).filter(Job.id == job_id).first()
                if not job:
                    return
                job.status = "failed"
                job.finished_at = _now_str()
                if not job.fail_count:
                    job.fail_count = job.device_count or 0
                db.query(JobItem).filter(
                    JobItem.job_id == job_id,
                    JobItem.status.in_(["pending", "running", "dryrun"]),
                ).update({"status": "failed", "error": reason}, synchronize_session=False)
            await bus.publish(job_id, "aborted", {"reason": reason})
        except Exception:
            log.exception(f"标记作业失败时出错 job_id={job_id}")

    async def _run_backup(self, job_id: int) -> None:
        """批量备份：按所选内容项逐台采集，合并为带分节的快照。

        兼容旧作业：variables 中无 backup_items 时回退为仅采集运行配置。
        """
        from app.common.db import db_session
        from app.models import Job, JobItem
        from app.modules.backup.builtins import resolve_items
        from app.common.sse import bus

        with db_session() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                return
            items = db.query(JobItem).filter(JobItem.job_id == job_id).all()
            var = job.variables or {}
            if isinstance(var, str):  # 兼容旧数据：JSON 列里存过字符串
                import json as _json
                try:
                    var = _json.loads(var)
                except Exception:
                    var = {}
            backup_items = resolve_items(var.get("backup_items"))
            reason = "manual" if var.get("backup_items") else "daily"
            item_names = [i["name"] for i in backup_items]
            job.status = "running"
            job.started_at = _now_str()
            job.variables = {**var, "backup_item_names": item_names}
            total = len(items)
            # 把子项转成纯数据，避免跨会话持有 ORM 对象
            item_rows = [{"id": i.id, "device_id": i.device_id} for i in items]

        ok = fail = 0
        for it in item_rows:
            # 与下发/巡检共用单设备锁：同一台设备不允许并发会话，
            # 否则一边下发一边备份会读到半份配置、甚至挤掉对方 SSH 通道。
            from app.engine.guard import device_locks
            lock = await device_locks.acquire(it["device_id"])
            async with lock:
                await self._backup_one(it, backup_items, item_names, job_id, reason)
            with db_session() as db:
                row = db.query(JobItem).filter(JobItem.id == it["id"]).first()
                if row and row.status == "success":
                    ok += 1
                else:
                    fail += 1
            await bus.publish(job_id, "progress", {
                "done": ok + fail, "total": total,
                "percent": round((ok + fail) * 100 / total) if total else 100,
            })
        final_status = "success" if fail == 0 else ("partial" if ok else "failed")
        with db_session() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            job.success_count = ok
            job.fail_count = fail
            job.status = final_status
            job.finished_at = _now_str()
        await bus.publish(job_id, "done", {
            "status": final_status, "success": ok, "fail": fail,
        })

    async def _backup_one(self, it, backup_items: list[dict], item_names: list[str],
                          job_id: int, reason: str) -> None:
        """备份单台设备：采集所有内容项，合并成一个带分节的快照。

        任何一条采集命令失败都判该设备备份失败——否则快照里全是
        "[采集失败]" 却显示成功，用户以为备份好了。
        """
        from app.common.db import db_session
        from app.common.crypto import decrypt
        from app.config import settings
        from app.models import Device, JobItem, Snapshot, Credential
        from app.drivers.cli_ssh import make_driver
        from app.modules.backup.builtins import build_section
        from app.common.sse import bus

        with db_session() as db:
            dev = db.query(Device).filter(Device.id == it["device_id"]).first()
            if not dev:
                db.query(JobItem).filter(JobItem.id == it["id"]).update({
                    "status": "failed", "error": "设备已删除",
                })
                return
            dev_id, host, vendor = dev.id, dev.mgmt_ip, dev.vendor
            dev_name = dev.name
            cred = db.query(Credential).filter(Credential.id == dev.credential_id).first() if dev.credential_id else None
            cred_data = None
            if cred:
                cred_data = (
                    cred.username,
                    decrypt(cred.password_enc, settings.MASTER_KEY),
                    decrypt(cred.enable_enc, settings.MASTER_KEY),
                    cred.ssh_port, cred.timeout,
                )

        def _fail(error: str) -> None:
            with db_session() as db:
                db.query(JobItem).filter(JobItem.id == it["id"]).update({
                    "status": "failed", "error": error,
                })

        if not cred_data:
            err = "设备未绑定 SSH 凭证，无法备份"
            _fail(err)
            await bus.publish(job_id, "item", {
                "item_id": it["id"], "device": dev_name, "status": "failed", "error": err,
            })
            return
        username, password, enable, port, timeout = cred_data
        drv = make_driver(vendor, None)
        try:
            connected = await drv.connect(
                host, username, password, port, timeout=timeout, enable_password=enable,
            )
            if not connected:
                raise RuntimeError(getattr(drv, "last_error", "") or "备份 SSH 连接失败")
            timeout_long = settings.DEVICE_CMD_TIMEOUT * 3
            outputs: dict[str, list[str]] = {}
            failed_cmds: list[str] = []
            for bi in backup_items:
                outs = []
                for cmd in bi["cmds"]:
                    r = await drv.run(cmd, timeout=timeout_long)
                    outs.append(r.output if r.ok else f"[采集失败] {r.error}\n{r.output}")
                    if not r.ok:
                        failed_cmds.append(f"{cmd} → {r.error or '设备返回错误'}")
                outputs[bi["key"]] = outs
            if failed_cmds:
                raise RuntimeError(
                    f"{len(failed_cmds)} 条备份命令失败：" + "; ".join(failed_cmds[:5])
                )
            content = build_section(backup_items, outputs)
            with db_session() as db:
                db.add(Snapshot(
                    device_id=dev_id, job_id=job_id, content=content,
                    reason=reason, checksum=str(hash(content)),
                ))
                db.query(JobItem).filter(JobItem.id == it["id"]).update({"status": "success"})
            await bus.publish(job_id, "item", {
                "item_id": it["id"], "device": dev_name, "status": "success",
                "items": item_names,
            })
        except Exception as e:
            _fail(str(e))
            await bus.publish(job_id, "item", {
                "item_id": it["id"], "device": dev_name, "status": "failed", "error": str(e),
            })
        finally:
            await drv.close()


def _now_str() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def recover_stale_jobs() -> int:
    """启动自愈：进程重启前没跑完的作业，不能永远停在"执行中"。

    返回被处理的作业数。子项标记为失败并给出可续跑的提示，
    用户点「续跑」即可只重跑未成功的设备，不必重建作业。
    """
    from app.common.db import db_session
    from app.models import Job, JobItem
    from app.modules.inspect.models import InspectRun

    fixed = 0
    try:
        with db_session() as db:
            stale = db.query(Job).filter(Job.status.in_(["running", "pending", "confirmed"])).all()
            for job in stale:
                if job.type in ("inspect", "compliance", "backup") and job.status == "pending":
                    # 尚未真正开始执行（排队中）的作业直接保留，交给队列重排即可
                    continue
                job.status = "aborted"
                job.finished_at = _now_str()
                db.query(JobItem).filter(
                    JobItem.job_id == job.id, JobItem.status == "running"
                ).update(
                    {"status": "failed", "error": "服务重启导致执行中断，可点「续跑」重试"},
                    synchronize_session=False,
                )
                for run in db.query(InspectRun).filter(
                    InspectRun.job_id == job.id, InspectRun.status == "running"
                ).all():
                    run.status = "aborted"
                fixed += 1
            # 预演后弃单（预览完关掉页面、不再执行）的作业会一直停在 dryrun，
            # 越积越多让人以为有任务在跑。超过 2 小时的有效期直接作废。
            from datetime import datetime, timedelta
            expire = (datetime.now() - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
            abandoned = db.query(Job).filter(
                Job.status == "dryrun", Job.created_at < expire
            ).all()
            for job in abandoned:
                job.status = "aborted"
                job.finished_at = _now_str()
                summary = job.summary if isinstance(job.summary, dict) else {}
                job.summary = {**summary, "abort_reason": "预演超过 2 小时未执行，已自动作废"}
                fixed += 1
        if fixed:
            log.warning(f"启动自愈：{fixed} 个未完成的作业已标记为中断（可在配置下发续跑）")
    except Exception:
        log.exception("启动自愈失败")
    return fixed


queue = JobQueue()
