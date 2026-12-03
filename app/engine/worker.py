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

        for stage_items in stages:
            sem = asyncio.Semaphore(concurrency)

            async def do_item(item_snapshot: dict) -> tuple[bool, str]:
                async with sem:
                    lock = await device_locks.acquire(item_snapshot["device_id"])
                    async with lock:
                        return await self._deploy_one(item_snapshot, commands_map, rollback_map)

            results = await asyncio.gather(*(do_item(i) for i in stage_items), return_exceptions=True)
            stage_ok = sum(1 for r in results if r is True)
            stage_fail = len(results) - stage_ok
            total_ok += stage_ok
            total_fail += stage_fail
            for r in results:
                breaker.record(r is True)
            await bus.publish(self.job_id, "progress", {
                "stage_ok": stage_ok, "stage_fail": stage_fail,
                "total_ok": total_ok, "total_fail": total_fail,
                "rate": round(breaker.rate, 3), "tripped": breaker.tripped,
            })
            # 第一段失败自动中止后续
            if stage_fail > 0 and stage_items is stages[0]:
                await bus.publish(self.job_id, "aborted", {"reason": "灰度首台失败，已自动中止"})
                break
            if breaker.tripped:
                await bus.publish(self.job_id, "aborted", {"reason": "失败率超过 30%，熔断中止"})
                break

        with db_session() as db:
            job = db.query(Job).filter(Job.id == self.job_id).first()
            job.success_count = total_ok
            job.fail_count = total_fail
            job.finished_at = _now()
            job.status = "success" if total_fail == 0 else ("failed" if total_ok == 0 else "partial")
            db.flush()
        await bus.publish(self.job_id, "done", {
            "success": total_ok, "failed": total_fail, "status": job.status,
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
            commands = commands_map.get(item["device_id"], [])
            if commands:
                await driver.run_many(["system-view", *commands, "quit"])
            # 3) 保存
            if any(c in ("save", "save force") or c.startswith("save") for c in commands):
                await driver.save_config()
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
            tpl = db.query(InspectTpl).filter(InspectTpl.id == run.tpl_id).first()
            item_ids = tpl.item_ids if tpl else []
            inspect_items = db.query(InspectItem).filter(InspectItem.id.in_(item_ids)).all()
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
                lock = await device_locks.acquire(s["device_id"])
                async with lock:
                    await self._inspect_one(s, inspect_items)

        await asyncio.gather(*(do_inspect(s) for s in snaps), return_exceptions=True)

        with db_session() as db:
            job = db.query(Job).filter(Job.id == self.job_id).first()
            run = db.query(InspectRun).filter(InspectRun.job_id == self.job_id).first()
            results = db.query(InspectResult).filter(InspectResult.run_id == run.id).all()
            run.normal = sum(1 for r in results if r.state == "normal")
            run.attention = sum(1 for r in results if r.state == "attention")
            run.abnormal = sum(1 for r in results if r.state == "abnormal")
            run.unreachable = sum(1 for r in results if r.state == "unreachable")
            run.status = "success"
            job.success_count = run.normal + run.attention
            job.fail_count = run.abnormal + run.unreachable
            job.status = "success" if run.unreachable == 0 else "partial"
            job.finished_at = _now()
            db.flush()
        await bus.publish(self.job_id, "done", {
            "normal": run.normal, "attention": run.attention,
            "abnormal": run.abnormal, "unreachable": run.unreachable,
        })

    async def _inspect_one(self, snap: dict, iitems: list) -> None:
        item_id = snap["id"]
        with db_session() as db:
            db.query(JobItem).filter(JobItem.id == item_id).update({"status": "running"})
            device = db.query(Device).filter(Device.id == snap["device_id"]).first()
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
                for cmd in ii.cmds:
                    r = await driver.run(cmd)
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
        """按巡检项判定规则给四态结论。"""
        rule = ii.judge_rule or {}
        import re
        state = "normal"
        value = ""
        message = ""
        # 阈值型：从回显提取百分比
        m = re.search(r"(\d+(?:\.\d+)?)\s*%", raw)
        if m and rule.get("type") == "threshold":
            val = float(m.group(1))
            value = f"{val}%"
            warn = rule.get("warn", 70)
            crit = rule.get("critical", 85)
            lower_is_better = rule.get("lower_is_better", True)  # CPU/内存越高越差
            if lower_is_better:
                state = "abnormal" if val >= crit else ("attention" if val >= warn else "normal")
            else:
                state = "abnormal" if val <= crit else ("attention" if val <= warn else "normal")
            message = f"实测 {val}%，阈值 warn={warn} critical={crit}"
        elif rule.get("type") == "presence":
            expect = rule.get("expect", "")
            found = expect in raw
            state = rule.get("normal_state", "normal") if found else rule.get("abnormal_state", "abnormal")
            value = "存在" if found else "缺失"
            message = f"期望包含 '{expect}'，{'已找到' if found else '未找到'}"
        elif rule.get("type") == "status":
            downs = re.findall(r"(\S+)\s+down", raw, re.I)
            if downs:
                state = "abnormal"
                value = f"down 端口 {len(downs)} 个"
                message = f"发现 down 端口: {', '.join(downs[:5])}"
            else:
                value = "全部 up"
                message = "接口状态正常"
        else:
            value = raw.strip().splitlines()[0][:64] if raw.strip() else ""
            message = "采集成功（自定义判定）"
        return state, value, message
