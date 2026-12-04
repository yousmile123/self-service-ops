"""作业工作器：执行批量下发 / 巡检 / 备份作业。

三段式变更（预演—执行—校验）+ 灰度 + 回滚 + 断点续跑 + 进度总线。
"""
from __future__ import annotations

import asyncio
import difflib
import json
from datetime import datetime
from typing import Callable

from sqlalchemy.orm import Session

from app.config import settings
from app.common.db import db_session
from app.common.logger import log
from app.common.sse import bus
from app.drivers.base import BaseDriver, CmdResult
from app.drivers.cli_ssh import make_driver
from app.engine.guard import CircuitBreaker, device_locks
from app.models import (
    Device, Credential, Template, Job, JobItem, JobLog, Snapshot,
    InspectItem, InspectTpl, InspectRun, InspectResult,
    ComplianceBaseline, ComplianceRule, ComplianceRun, ComplianceResult,
)
from app.common.crypto import decrypt
from app.modules.template.engine import (
    validate_schema, render, syntax_check, is_danger, make_rollback, unified_diff,
)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _cancel_requested(job_id: int) -> bool:
    """是否收到用户中止指令。延迟导入避免 queue ↔ worker 循环依赖。"""
    try:
        from app.engine.queue import queue
        return queue.is_cancelled(job_id)
    except Exception:
        return False


def _clear_cancel(job_id: int) -> None:
    try:
        from app.engine.queue import queue
        queue.clear_cancel(job_id)
    except Exception:
        pass


def _is_save_cmd(cmd: str) -> bool:
    """判断是否保存配置命令（华为 save / H3C save force）。"""
    c = cmd.strip().lower()
    return c in ("save", "save force") or c.startswith("save ")


def _adapt_inspect_cmd(cmd: str, vendor: str) -> str:
    """按设备厂商适配巡检命令。

    内置脚本以华为 VRP 命令编写，但用户常直接拿它巡检 H3C 设备。
    H3C Comware 部分命令不同，这里做等价替换，避免误报异常。
    """
    if vendor != "h3c":
        return cmd
    mapping = {
        "display memory-usage": "display memory",                          # H3C 无 memory-usage
        "display lldp neighbor brief": "display lldp neighbor-information list",
        "display current-configuration | include stelnet": "display current-configuration | include ssh",
    }
    return mapping.get(cmd.strip().lower(), cmd)


def _normalize_commands(commands: list[str]) -> list[str]:
    """规范化下发命令序列。

    模板正文已自带 system-view / quit / save，执行引擎不再重复包装，
    否则真机第二次 system-view、重复 save 会导致下发失败。
    同时过滤空行与注释行。
    """
    out: list[str] = []
    for c in commands or []:
        c = str(c).strip()
        if not c or c.startswith("#"):
            continue
        out.append(c)
    return out


def _load_deploy_commands(job_id: int) -> tuple[dict[int, list[str]], dict[int, list[str]]]:
    """从作业子项读取已渲染的命令与回滚命令（预演阶段写入）。"""
    import json
    commands: dict[int, list[str]] = {}
    rollback: dict[int, list[str]] = {}
    with db_session() as db:
        items = db.query(JobItem).filter(JobItem.job_id == job_id).all()
        for it in items:
            try:
                cmds = json.loads(it.commands) if isinstance(it.commands, str) else (it.commands or [])
            except Exception:
                cmds = []
            commands[it.device_id] = cmds
    return commands, rollback


async def _log_item(db: Session, item_id: int, seq: int, direction: str, content: str, job_id: int = 0) -> None:
    row = JobLog(job_item_id=item_id, seq=seq, direction=direction, content=content, created_at=_now())
    db.add(row)
    db.flush()
    await bus.publish(job_id, "log", {"item_id": item_id, "seq": seq, "direction": direction, "content": content})


class JobWorker:
    def __init__(self, job_id: int):
        self.job_id = job_id

    async def _make_driver(self, device: Device, item_id: int) -> tuple[BaseDriver | None, str]:
        """根据设备凭证建立 SSH 会话。返回 (驱动, 失败原因)。"""
        async def on_log(direction: str, content: str):
            with db_session() as db:
                item = db.query(JobItem).filter(JobItem.id == item_id).first()
                if item:
                    seq = db.query(JobLog).filter(JobLog.job_item_id == item_id).count() + 1
                    await _log_item(db, item_id, seq, direction, content, job_id=self.job_id)

        with db_session() as db:
            cred = db.query(Credential).filter(Credential.id == device.credential_id).first()
            if not cred:
                err = "设备未绑定 SSH 凭证，请先在资源管理中登记登录账号和密码"
                await bus.publish(self.job_id, "item", {
                    "item_id": item_id, "device": device.name, "status": "failed", "error": err,
                })
                return None, err
            try:
                password = decrypt(cred.password_enc, settings.MASTER_KEY)
                enable = decrypt(cred.enable_enc, settings.MASTER_KEY)
            except Exception as exc:
                err = f"凭证解密失败：{exc}（请检查 MASTER_KEY 配置）"
                await bus.publish(self.job_id, "item", {
                    "item_id": item_id, "device": device.name, "status": "failed", "error": err,
                })
                return None, err
            driver = make_driver(device.vendor, on_log)
            ok = await driver.connect(
                device.mgmt_ip, cred.username, password, cred.ssh_port,
                timeout=cred.timeout, retries=cred.retries, enable_password=enable,
            )
            if not ok:
                err = getattr(driver, "last_error", "") or "SSH 认证失败或设备不可达"
                await bus.publish(self.job_id, "item", {
                    "item_id": item_id, "device": device.name, "status": "failed", "error": err,
                })
                return None, err
            return driver, ""

    # ---------------- 批量下发 ----------------
    async def run_deploy(self, commands_map: dict[int, list[str]], rollback_map: dict[int, list[str]]) -> None:
        """执行下发作业：备份 -> 执行 -> 后校验。"""
        with db_session() as db:
            job = db.query(Job).filter(Job.id == self.job_id).first()
            if not job:
                return
            items = db.query(JobItem).filter(
                JobItem.job_id == self.job_id, JobItem.status.in_(["pending", "dryrun"])
            ).all()
            # 执行前统一回到 pending，避免预演状态挡住执行
            for it in items:
                it.status = "pending"
            device_ids = [i.device_id for i in items]
            devices = {d.id: d for d in db.query(Device).filter(Device.id.in_(device_ids)).all()}
            concurrency = job.concurrency
            job.status = "running"
            job.started_at = _now()
            db.flush()

        # 灰度：先 1 台，再 10%，再全量（每阶段成功才继续）
        stages = self._gray_stages(len(items), concurrency)
        breaker = CircuitBreaker(threshold=0.3, min_samples=3)
        total_ok = total_fail = 0
        aborted_reason = ""

        for stage_items in stages:
            # 每段开始前先看有没有被用户中止，避免把后面几十台也推下去
            if _cancel_requested(self.job_id):
                aborted_reason = "用户手动中止"
                await bus.publish(self.job_id, "aborted", {"reason": aborted_reason})
                break
            sem = asyncio.Semaphore(concurrency)

            async def do_item(item_snapshot: dict) -> tuple[bool, str]:
                async with sem:
                    # 单台执行前再判一次：中止后不再连新设备
                    if _cancel_requested(self.job_id):
                        return ("cancelled", item_snapshot["id"])
                    lock = await device_locks.acquire(item_snapshot["device_id"])
                    async with lock:
                        return await self._deploy_one(item_snapshot, commands_map, rollback_map)

            results = await asyncio.gather(*(do_item(i) for i in stage_items), return_exceptions=True)
            stage_ok = sum(1 for r in results if r is True)
            # 因中止而没执行的不算失败，否则放弃作业会把 fail_count 撑得很难看
            cancelled_n = sum(1 for r in results
                              if isinstance(r, tuple) and r and r[0] == "cancelled")
            stage_fail = len(results) - stage_ok - cancelled_n
            total_ok += stage_ok
            total_fail += stage_fail
            for r in results:
                breaker.record(r is True)
            await bus.publish(self.job_id, "progress", {
                "stage_ok": stage_ok, "stage_fail": stage_fail,
                "total_ok": total_ok, "total_fail": total_fail,
                "rate": round(breaker.rate, 3), "tripped": breaker.tripped,
            })
            # 第一段失败自动中止后续。只有确实还有后续设备没跑时才算「中止」；
            # 单台作业（或本来就一段）失败必须落 failed，否则用户看到
            # 「已中止：灰度首台失败」会以为是自己/平台把作业停了，其实只是下发失败。
            if stage_fail > 0 and stage_items is stages[0]:
                if len(stages) > 1:
                    aborted_reason = "灰度首台失败，已自动中止"
                    await bus.publish(self.job_id, "aborted", {"reason": aborted_reason})
                break
            if breaker.tripped:
                if len(stages) > 1:
                    aborted_reason = "失败率超过 30%，熔断中止"
                    await bus.publish(self.job_id, "aborted", {"reason": aborted_reason})
                break

        # 被中止的设备可能还停在 pending，落成 skipped 才能和"没跑"区分开
        if _cancel_requested(self.job_id):
            _clear_cancel(self.job_id)
            aborted_reason = aborted_reason or "用户手动中止"
            with db_session() as db:
                db.query(JobItem).filter(
                    JobItem.job_id == self.job_id, JobItem.status == "pending"
                ).update({"status": "skipped", "error": aborted_reason},
                         synchronize_session=False)
                db.flush()

        # 中止后没跑到的子项保持 pending（可「续跑」只补这部分），
        # 但作业状态必须是 aborted，不能显示成功。
        if aborted_reason:
            final_status = "aborted" if total_ok == 0 else "partial"
        else:
            final_status = "success" if total_fail == 0 else ("failed" if total_ok == 0 else "partial")
        with db_session() as db:
            job = db.query(Job).filter(Job.id == self.job_id).first()
            job.success_count = total_ok
            job.fail_count = total_fail
            job.finished_at = _now()
            job.status = final_status
            if aborted_reason:
                summary = dict(job.summary or {})
                summary["abort_reason"] = aborted_reason
                job.summary = summary
            db.flush()
        await bus.publish(self.job_id, "done", {
            "success": total_ok, "failed": total_fail, "status": final_status,
            "abort_reason": aborted_reason,
        })

    def _gray_stages(self, n: int, concurrency: int) -> list[list[dict]]:
        """把子项按 1台 -> 10% -> 全量 分段。"""
        with db_session() as db:
            items = db.query(JobItem).filter(
                JobItem.job_id == self.job_id, JobItem.status == "pending"
            ).order_by(JobItem.id).all()
            snaps = [{
                "id": i.id, "device_id": i.device_id, "device_name": i.device_name,
                "mgmt_ip": i.mgmt_ip, "vendor": "",
            } for i in items]
            for s in snaps:
                d = db.query(Device).filter(Device.id == s["device_id"]).first()
                if d:
                    s["vendor"] = d.vendor
        if n <= 1:
            return [snaps]
        first = [snaps[0]]
        ten_pct = snaps[1: max(2, n // 10 + 1)]
        rest = snaps[max(2, n // 10 + 1):]
        stages = [first]
        if ten_pct:
            stages.append(ten_pct)
        if rest:
            stages.append(rest)
        return stages

    async def _deploy_one(self, item: dict, commands_map: dict, rollback_map: dict) -> bool:
        """单台下发：备份 -> 执行命令 -> 保存 -> 后校验 -> 写状态。"""
        item_id = item["id"]
        with db_session() as db:
            db.query(JobItem).filter(JobItem.id == item_id).update({"status": "running"})
            device = db.query(Device).filter(Device.id == item["device_id"]).first()

        if not device:
            # 作业排队期间设备被删除：直接落失败，否则子项永远停在 running
            with db_session() as db:
                db.query(JobItem).filter(JobItem.id == item_id).update({
                    "status": "failed", "error": "设备已删除，作业未执行",
                })
            await bus.publish(self.job_id, "item", {
                "item_id": item_id, "device": item["device_name"],
                "status": "failed", "error": "设备已删除",
            })
            return False

        driver, driver_err = await self._make_driver(device, item_id)
        if not driver:
            # 凭证缺失/认证失败：落 failed 并透传具体原因，否则作业项假死在 running
            with db_session() as db:
                db.query(JobItem).filter(JobItem.id == item_id).update({
                    "status": "failed", "error": driver_err or "凭证缺失或设备认证失败",
                })
            return False
        ok = True
        error = ""
        try:
            # 1) 变更前备份
            current = await driver.get_config()
            with db_session() as db:
                snap = Snapshot(
                    device_id=device.id, job_id=self.job_id, content=current,
                    reason="prechange", checksum=str(hash(current)),
                )
                db.add(snap)
                db.flush()
                db.query(JobItem).filter(JobItem.id == item_id).update({"snapshot_id": snap.id})

            # 2) 执行命令
            # 模板正文通常已自带 system-view / quit / save，不能重复包装，
            # 否则真机上第二次进系统视图、重复 save 会导致命令报错或作业卡死。
            commands = _normalize_commands(commands_map.get(item["device_id"], []))
            if commands:
                results = await driver.run_many(commands)
                # 逐条检查：任一条失败即判本次下发失败，并把具体命令与错误透传
                bad = [r for r in results if not r.ok]
                if bad:
                    # 权限不足优先单独成句：只读账号会同时刷出 Permission denied 和
                    # 一串 Unrecognized，逐条罗列反而看不清根因。
                    perm = [r for r in bad if "权限不足" in (r.error or "")]
                    if perm:
                        raise RuntimeError(
                            f"{len(perm)} 条命令被设备拒绝：{perm[0].error}"
                            f"（首条失败：{perm[0].command}）"
                        )
                    # 同一原因只报一次，否则同一句错误会重复打印 5 遍
                    reasons = {r.error or "设备返回错误" for r in bad}
                    if len(reasons) == 1:
                        raise RuntimeError(
                            f"{len(bad)} 条命令执行失败，原因一致：{reasons.pop()}"
                            f"（首条失败：{bad[0].command}）"
                        )
                    detail = "; ".join(
                        f"{r.command} → {r.error or '设备返回错误'}" for r in bad[:5]
                    )
                    raise RuntimeError(f"{len(bad)} 条命令执行失败：{detail}")
                await bus.publish(self.job_id, "item", {
                    "item_id": item_id, "device": item["device_name"],
                    "status": "running", "phase": "commands", "done": len(commands),
                })
            # 3) 保存：仅当模板未显式写 save 时才自动保存，避免重复 save
            if not any(_is_save_cmd(c) for c in commands):
                saved = await driver.save_config()
                if not saved:
                    raise RuntimeError("配置保存失败（save 命令未成功）")
            # 4) 后校验 diff
            after = await driver.get_config()
            diff = unified_diff(current, after, device.name)
            with db_session() as db:
                db.query(JobItem).filter(JobItem.id == item_id).update({
                    "status": "success", "diff": diff[:8000], "commands": json.dumps(commands, ensure_ascii=False),
                })
            await bus.publish(self.job_id, "item", {
                "item_id": item_id, "device": item["device_name"], "status": "success",
            })
        except Exception as e:
            ok = False
            error = str(e)
            log.exception(f"deploy item {item_id} failed")
        finally:
            await driver.close()
        if not ok:
            with db_session() as db:
                db.query(JobItem).filter(JobItem.id == item_id).update({
                    "status": "failed", "error": error,
                })
            await bus.publish(self.job_id, "item", {
                "item_id": item_id, "device": item["device_name"], "status": "failed", "error": error,
            })
        return ok

    # ---------------- 批量巡检 ----------------
    async def run_inspect(self) -> None:
        with db_session() as db:
            job = db.query(Job).filter(Job.id == self.job_id).first()
            if not job:
                return
            run = db.query(InspectRun).filter(InspectRun.job_id == self.job_id).first()
            if not run:
                return
            # 优先按本次所选脚本执行（四步向导）；旧批次 scope 无脚本时回退到模板。
            scope = run.scope or {}
            item_ids = scope.get("item_ids") or []
            if not item_ids:
                tpl = db.query(InspectTpl).filter(InspectTpl.id == run.tpl_id).first()
                item_ids = tpl.item_ids if tpl else []
            inspect_items = db.query(InspectItem).filter(InspectItem.id.in_(item_ids)).all()
            if not inspect_items:
                run.status = "failed"
                job.status = "failed"
                job.finished_at = _now()
                db.commit()  # 提前 return 时 contextmanager 不会走到隐式提交
                await bus.publish(self.job_id, "done", {"error": "巡检脚本不存在，作业未执行"})
                return
            items = db.query(JobItem).filter(JobItem.job_id == self.job_id, JobItem.status == "pending").all()
            snaps = [{"id": i.id, "device_id": i.device_id, "device_name": i.device_name,
                      "mgmt_ip": i.mgmt_ip, "vendor": ""} for i in items]
            for s in snaps:
                d = db.query(Device).filter(Device.id == s["device_id"]).first()
                if d:
                    s["vendor"] = d.vendor
            concurrency = job.concurrency
            job.status = "running"
            run.status = "running"
            db.flush()

        # 每次连接把该模板所有命令在一个会话内连续执行（文档 3.5 性能要点）
        sem = asyncio.Semaphore(concurrency)

        async def do_inspect(s: dict) -> None:
            async with sem:
                if _cancel_requested(self.job_id):
                    return
                lock = await device_locks.acquire(s["device_id"])
                async with lock:
                    await self._inspect_one(s, inspect_items)

        await asyncio.gather(*(do_inspect(s) for s in snaps), return_exceptions=True)

        with db_session() as db:
            job = db.query(Job).filter(Job.id == self.job_id).first()
            run = db.query(InspectRun).filter(InspectRun.job_id == self.job_id).first()
            results = db.query(InspectResult).filter(InspectResult.run_id == run.id).all()

            # 劣化标记：与本设备同脚本的上一次结果比，状态变差即为劣化。
            # 之前 degraded 字段永远是 False，"是否劣化"列形同摆设。
            sev = {"normal": 0, "attention": 1, "abnormal": 2, "unreachable": 3}
            for r in results:
                prev = (db.query(InspectResult)
                        .filter(InspectResult.device_id == r.device_id,
                                InspectResult.item_id == r.item_id,
                                InspectResult.run_id != run.id,
                                InspectResult.id < r.id)
                        .order_by(InspectResult.id.desc()).first())
                if prev and sev.get(r.state, 0) > sev.get(prev.state, 0):
                    r.degraded = True

            run.normal = sum(1 for r in results if r.state == "normal")
            run.attention = sum(1 for r in results if r.state == "attention")
            run.abnormal = sum(1 for r in results if r.state == "abnormal")
            run.unreachable = sum(1 for r in results if r.state == "unreachable")
            # 一台都没连上时不能写 success，否则首页看起来"巡检正常"
            if not results:
                run.status = "failed"
            elif run.unreachable >= run.total > 0:
                run.status = "failed"
            elif run.abnormal or run.unreachable:
                run.status = "partial"
            else:
                run.status = "success"

            job.success_count = run.normal + run.attention
            job.fail_count = run.abnormal + run.unreachable
            if run.status == "failed":
                job.status = "failed"
            elif run.abnormal or run.unreachable:
                job.status = "partial"
            else:
                job.status = "success"
            job.finished_at = _now()
            # 未执行到的子项（中途异常/取消）不能留 pending
            db.query(JobItem).filter(
                JobItem.job_id == self.job_id, JobItem.status.in_(["pending", "running"])
            ).update({"status": "failed", "error": "巡检未执行完成"}, synchronize_session=False)
            db.flush()
        await bus.publish(self.job_id, "done", {
            "normal": run.normal, "attention": run.attention,
            "abnormal": run.abnormal, "unreachable": run.unreachable,
            "status": job.status,
        })

    async def _inspect_one(self, snap: dict, iitems: list) -> None:
        item_id = snap["id"]
        with db_session() as db:
            db.query(JobItem).filter(JobItem.id == item_id).update({"status": "running"})
            device = db.query(Device).filter(Device.id == snap["device_id"]).first()
        if not device:
            with db_session() as db:
                run = db.query(InspectRun).filter(InspectRun.job_id == self.job_id).first()
                if run:
                    db.add(InspectResult(
                        run_id=run.id, device_id=snap["device_id"], device_name=snap["device_name"],
                        item_id=0, item_name="设备存在性", state="unreachable",
                        message="设备已删除，巡检未执行",
                    ))
                db.query(JobItem).filter(JobItem.id == item_id).update({
                    "status": "failed", "error": "设备已删除",
                })
            return
        driver, driver_err = await self._make_driver(device, item_id)
        if not driver:
            with db_session() as db:
                run = db.query(InspectRun).filter(InspectRun.job_id == self.job_id).first()
                db.add(InspectResult(
                    run_id=run.id, device_id=device.id, device_name=device.name,
                    item_id=0, item_name="设备连通性", state="unreachable",
                    message=driver_err or "设备不可达或认证失败",
                ))
                db.query(JobItem).filter(JobItem.id == item_id).update({
                    "status": "failed", "error": driver_err or "设备不可达或认证失败",
                })
            return
        try:
            with db_session() as db:
                run = db.query(InspectRun).filter(InspectRun.job_id == self.job_id).first()
            for ii in iitems:
                outputs = []
                for raw_cmd in ii.cmds or []:
                    adapted = _adapt_inspect_cmd(raw_cmd, getattr(device, "vendor", ""))
                    r = await driver.run(adapted)
                    outputs.append(r.output)
                raw = "\n".join(outputs)
                state, value, message = self._judge(ii, raw)
                with db_session() as db:
                    db.add(InspectResult(
                        run_id=run.id, device_id=device.id, device_name=device.name,
                        item_id=ii.id, item_name=ii.name, state=state,
                        value=value[:128], raw=raw[:4000], message=message,
                    ))
            with db_session() as db:
                db.query(JobItem).filter(JobItem.id == item_id).update({"status": "success"})
            await bus.publish(self.job_id, "item", {
                "item_id": item_id, "device": snap["device_name"], "status": "success",
            })
        except Exception as e:
            log.exception(f"inspect item {item_id} failed")
            with db_session() as db:
                run = db.query(InspectRun).filter(InspectRun.job_id == self.job_id).first()
                if run:
                    db.add(InspectResult(
                        run_id=run.id, device_id=device.id, device_name=device.name,
                        item_id=0, item_name="脚本执行异常", state="abnormal",
                        message=f"采集过程异常：{e}",
                    ))
                db.query(JobItem).filter(JobItem.id == item_id).update({
                    "status": "failed", "error": str(e),
                })
            await bus.publish(self.job_id, "item", {
                "item_id": item_id, "device": snap["device_name"],
                "status": "failed", "error": str(e),
            })
        finally:
            await driver.close()

    # ---------------- 合规基线比对 ----------------
    async def run_compliance(self) -> None:
        """拉全量配置一次，逐规则比对，落结果 + 快照。"""
        from app.modules.compliance.engine import evaluate

        with db_session() as db:
            job = db.query(Job).filter(Job.id == self.job_id).first()
            run = db.query(ComplianceRun).filter(ComplianceRun.job_id == self.job_id).first()
            if not job or not run:
                return
            rules = db.query(ComplianceRule).filter(
                ComplianceRule.baseline_id == run.baseline_id,
                ComplianceRule.enabled == True,
            ).order_by(ComplianceRule.id).all()
            items = db.query(JobItem).filter(
                JobItem.job_id == self.job_id, JobItem.status == "pending"
            ).all()
            snaps = [{"id": i.id, "device_id": i.device_id, "device_name": i.device_name,
                      "mgmt_ip": i.mgmt_ip} for i in items]
            concurrency = job.concurrency
            job.status = "running"
            job.started_at = _now()
            run.status = "running"
            db.flush()

        sem = asyncio.Semaphore(concurrency)

        async def do_one(s: dict) -> None:
            async with sem:
                lock = await device_locks.acquire(s["device_id"])
                async with lock:
                    await self._compliance_one(s, rules, evaluate)

        await asyncio.gather(*(do_one(s) for s in snaps), return_exceptions=True)

        with db_session() as db:
            run = db.query(ComplianceRun).filter(ComplianceRun.job_id == self.job_id).first()
            job = db.query(Job).filter(Job.id == self.job_id).first()
            results = db.query(ComplianceResult).filter(ComplianceResult.run_id == run.id).all()
            passed = sum(1 for r in results if r.state == "pass")
            failed = sum(1 for r in results if r.state == "fail")
            unreachable = sum(1 for r in results if r.state == "unreachable")
            run.passed = passed
            run.failed = failed
            run.unreachable = unreachable
            run.total = len(snaps)
            run.score = round(100 * passed / max(1, passed + failed))
            run.status = "success"
            job.success_count = passed
            job.fail_count = failed + unreachable
            job.status = "success" if not failed and not unreachable else (
                "partial" if passed else "failed"
            )
            job.finished_at = _now()
            db.flush()
            final_status = job.status
        await bus.publish(self.job_id, "done", {
            "status": final_status, "passed": passed, "failed": failed,
            "unreachable": unreachable, "score": run.score,
        })

    async def _compliance_one(self, snap: dict, rules: list, evaluate) -> None:
        item_id = snap["id"]
        with db_session() as db:
            db.query(JobItem).filter(JobItem.id == item_id).update({"status": "running"})
            device = db.query(Device).filter(Device.id == snap["device_id"]).first()
            run = db.query(ComplianceRun).filter(ComplianceRun.job_id == self.job_id).first()

        driver, driver_err = await self._make_driver(device, item_id)
        if not driver:
            with db_session() as db:
                for r in rules:
                    db.add(ComplianceResult(
                        run_id=run.id, device_id=device.id, device_name=device.name,
                        rule_id=r.id, rule_name=r.name, severity=r.severity,
                        state="unreachable", actual="设备不可达",
                        message=f"{driver_err or 'SSH 认证失败或设备不可达'}，未执行基线检查",
                        fix_command=r.fix_command,
                    ))
                db.query(JobItem).filter(JobItem.id == item_id).update({
                    "status": "failed", "error": driver_err or "设备不可达",
                })
            await bus.publish(self.job_id, "item", {
                "item_id": item_id, "device": snap["device_name"],
                "status": "failed", "error": driver_err or "设备不可达",
            })
            return

        try:
            config = await driver.get_config()
            with db_session() as db:
                db.add(Snapshot(
                    device_id=device.id, job_id=self.job_id, content=config,
                    reason="compliance", checksum=str(hash(config)),
                ))
            verdicts = [(r, evaluate(r, config)) for r in rules]
            with db_session() as db:
                for r, v in verdicts:
                    db.add(ComplianceResult(
                        run_id=run.id, device_id=device.id, device_name=device.name,
                        rule_id=r.id, rule_name=r.name, severity=r.severity,
                        state=v.state, actual=v.actual[:255], message=v.message,
                        fix_command=r.fix_command, raw=v.raw[:4000],
                    ))
                db.query(JobItem).filter(JobItem.id == item_id).update({"status": "success"})
            passed = sum(1 for _, v in verdicts if v.state == "pass")
            await bus.publish(self.job_id, "item", {
                "item_id": item_id, "device": snap["device_name"], "status": "success",
                "passed": passed, "failed": len(verdicts) - passed,
            })
        except Exception as e:
            log.exception(f"compliance item {item_id} failed")
            with db_session() as db:
                db.query(JobItem).filter(JobItem.id == item_id).update({
                    "status": "failed", "error": str(e),
                })
        finally:
            await driver.close()

    @staticmethod
    def _judge(ii, raw: str) -> tuple[str, str, str]:
        """按巡检项判定规则给四态结论。

        支持类型（judge_rule.type）：
        - threshold：从回显提取数值/百分比与阈值比较；可用 pattern 指定提取正则
        - presence / absence：期望字符串存在 / 不存在
        - status：检查 down 端口
        - regex：自定义正则命中即正常（可选 expect）
        - 空规则：只采集不判定（normal，但说明写清楚）

        之前非前三类全部落到"自定义判定"并恒为 normal，用户自建的
        regex/数值类脚本即使设备明显异常也永远显示正常，是漏报的来源。
        """
        import re

        rule = ii.judge_rule or {}
        rtype = str(rule.get("type") or "").strip().lower()
        raw = raw or ""
        state, value, message = "normal", "", ""

        def _extract(default: str = "") -> str:
            """按 extract/pattern 正则从回显提取展示值。"""
            pat = rule.get("extract") or rule.get("pattern")
            if pat:
                try:
                    m = re.search(pat, raw, re.I | re.M)
                    if m:
                        return m.group(1) if m.groups() else m.group(0)
                except re.error:
                    pass
            return default

        if rtype == "threshold":
            # 优先按 pattern 精确提取；否则取回显中最大的百分比（最坏值），
            # 比"第一个百分比"更接近真实结论（多核 CPU / 多内存池场景）。
            num = None
            pat = rule.get("pattern")
            if pat:
                try:
                    m = re.search(pat, raw, re.I | re.M)
                    if m:
                        num = float(m.group(1) if m.groups() else m.group(0))
                except (re.error, ValueError):
                    num = None
            if num is None:
                nums = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", raw)]
                num = max(nums) if nums else None
            if num is None:
                return "attention", "", "未从回显中提取到数值，需人工确认"

            warn = float(rule.get("warn", 70))
            crit = float(rule.get("critical", 85))
            lower_is_better = bool(rule.get("lower_is_better", True))
            value = _extract(f"{num:g}%")
            if lower_is_better:
                state = "abnormal" if num >= crit else ("attention" if num >= warn else "normal")
            else:
                state = "abnormal" if num <= crit else ("attention" if num <= warn else "normal")
            message = f"实测 {value}，阈值 warn={warn:g} / critical={crit:g}"

        elif rtype in ("presence", "contains"):
            expect = str(rule.get("expect", ""))
            found = bool(expect) and expect in raw
            state = rule.get("normal_state", "normal") if found else rule.get("abnormal_state", "abnormal")
            value = "存在" if found else "缺失"
            message = f"期望包含 '{expect}'，{'已找到' if found else '未找到'}"

        elif rtype in ("absence", "not_contains"):
            expect = str(rule.get("expect", ""))
            hit = bool(expect) and expect in raw
            state = rule.get("abnormal_state", "abnormal") if hit else rule.get("normal_state", "normal")
            value = "存在" if hit else "不存在"
            message = f"期望不包含 '{expect}'，{'发现违规配置' if hit else '未发现'}"

        elif rtype == "status":
            # 只看接口行：形如 "GE1/0/1  up  ..." / "GE1/0/1  down  ..."
            downs = re.findall(r"^\s*(\S+)\s+down\b", raw, re.I | re.M)
            if downs:
                state = "abnormal"
                value = f"down 端口 {len(downs)} 个"
                message = f"发现 down 端口: {', '.join(downs[:8])}"
            else:
                value = "全部 up"
                message = "未发现 down 端口"

        elif rtype == "regex":
            pat = str(rule.get("expect") or rule.get("pattern") or "")
            if not pat:
                state, message = "attention", "规则缺少正则表达式"
            else:
                try:
                    m = re.search(pat, raw, re.I | re.M)
                    state = "normal" if m else rule.get("abnormal_state", "abnormal")
                    value = (m.group(0)[:64] if m else "未匹配")
                    message = f"正则「{pat}」{'命中' if m else '未命中'}"
                except re.error as e:
                    state, message = "attention", f"正则表达式无效：{e}"

        elif rtype in ("number", "numeric"):
            num = None
            pat = rule.get("pattern")
            try:
                m = re.search(pat, raw, re.I | re.M) if pat else None
                if m:
                    num = float(m.group(1) if m.groups() else m.group(0))
            except (re.error, ValueError):
                num = None
            if num is None:
                state, message = "attention", "未提取到数值"
            else:
                warn = float(rule.get("warn", 0))
                crit = float(rule.get("critical", 0))
                value = f"{num:g}"
                if num >= crit:
                    state = "abnormal"
                elif num >= warn:
                    state = "attention"
                message = f"实测 {value}，阈值 warn={warn:g} / critical={crit:g}"

        elif not rtype:
            value = raw.strip().splitlines()[0][:64] if raw.strip() else ""
            message = "仅采集，未配置判定规则"

        else:
            # 配了类型但引擎不认识：提示为"关注"而不是假装正常
            value = raw.strip().splitlines()[0][:64] if raw.strip() else ""
            state = "attention"
            message = f"未知判定类型 '{rtype}'，请检查脚本配置（支持 threshold/presence/absence/status/regex/number）"

        return state, value, message
