"""合规基线能力层：基线/规则 CRUD、比对作业、结果聚合、HTML 报告。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.common.errors import NOT_FOUND, BizError
from app.config import settings
from app.models import (
    ComplianceBaseline, ComplianceRule, ComplianceRun, ComplianceResult,
    Device, Job, JobItem,
)

# 内置基线：开箱即可演示「采集配置 → 逐规则判定 → 差异 + 整改建议」闭环。
BUILTIN_BASELINES = [
    {
        "name": "等保2.0三级 · 网络设备安全加固",
        "category": "equal-protection",
        "vendor": "huawei",
        "version": "1.0",
        "description": "面向华为 VRP 交换机的等保三级基线：身份鉴别、访问控制、安全审计、时间同步",
        "rules": [
            {"name": "启用 SSH 加密远程登录", "check_type": "presence", "expect": "stelnet server enable",
             "severity": "high", "fix_command": "system-view\nstelnet server enable\nquit",
             "description": "禁止仅使用明文 Telnet 管理设备"},
            {"name": "关闭 Telnet 服务", "check_type": "absence", "expect": "telnet server enable",
             "severity": "high", "fix_command": "system-view\nundo telnet server enable\nquit",
             "description": "Telnet 明文传输，必须关闭"},
            {"name": "配置 NTP 时间同步", "check_type": "presence", "expect": "ntp-service unicast-server",
             "severity": "medium", "fix_command": "system-view\nntp-service unicast-server 10.0.0.1\nquit",
             "description": "审计日志依赖统一时间源"},
            {"name": "配置 SNMP 只读团体字", "check_type": "presence", "expect": "snmp-agent community read",
             "severity": "medium", "fix_command": "system-view\nsnmp-agent community read <自定义团体字>\nquit",
             "description": "监控采集需要只读 SNMP"},
            {"name": "SNMP 团体字不得为 public", "check_type": "absence", "expect": "snmp-agent community read public",
             "severity": "high", "fix_command": "system-view\nundo snmp-agent community read public\nsnmp-agent community read <自定义团体字>\nquit",
             "description": "默认团体字属于弱口令"},
            {"name": "存在默认路由", "check_type": "presence", "expect": "ip route-static 0.0.0.0",
             "severity": "low", "fix_command": "system-view\nip route-static 0.0.0.0 0.0.0.0 <网关>\nquit",
             "description": "管理流量需有可达出口"},
            {"name": "已设置设备主机名", "check_type": "regex", "expect": r"^sysname\s+\S+",
             "severity": "low", "fix_command": "system-view\nsysname <规范主机名>\nquit",
             "description": "主机名需符合资产命名规范"},
        ],
    },
    {
        "name": "华三 Comware 基础加固基线",
        "category": "hardening",
        "vendor": "h3c",
        "version": "1.0",
        "description": "面向华三 Comware 设备的基础安全检查（规则体系统一，命令按厂商适配）",
        "rules": [
            {"name": "启用 SSH 服务", "check_type": "presence", "expect": "ssh server enable",
             "severity": "high", "fix_command": "system-view\nssh server enable\nquit",
             "description": "远程管理必须加密"},
            {"name": "关闭 Telnet 服务", "check_type": "absence", "expect": "telnet server enable",
             "severity": "high", "fix_command": "system-view\nundo telnet server enable\nquit",
             "description": "Telnet 明文传输，必须关闭"},
            {"name": "配置 NTP 时间同步", "check_type": "presence", "expect": "ntp-service unicast-server",
             "severity": "medium", "fix_command": "system-view\nntp-service unicast-server 10.0.0.1\nquit",
             "description": "审计时间一致性"},
        ],
    },
]


def seed_builtin_baselines(db: Session) -> None:
    """写入内置基线（幂等：按名称判断）。"""
    for spec in BUILTIN_BASELINES:
        exists = db.query(ComplianceBaseline).filter(
            ComplianceBaseline.name == spec["name"]
        ).first()
        if exists:
            continue
        b = ComplianceBaseline(
            name=spec["name"], category=spec["category"], vendor=spec["vendor"],
            version=spec["version"], description=spec["description"],
            builtin=True, enabled=True,
        )
        db.add(b)
        db.flush()
        for r in spec["rules"]:
            db.add(ComplianceRule(baseline_id=b.id, enabled=True, **r))
    db.flush()


def list_baselines(db: Session) -> list[dict]:
    rows = db.query(ComplianceBaseline).order_by(ComplianceBaseline.id).all()
    out = []
    for b in rows:
        count = db.query(ComplianceRule).filter(
            ComplianceRule.baseline_id == b.id, ComplianceRule.enabled == True
        ).count()
        out.append({
            "id": b.id, "name": b.name, "category": b.category, "vendor": b.vendor,
            "version": b.version, "description": b.description,
            "builtin": b.builtin, "enabled": b.enabled, "rule_count": count,
        })
    return out


def create_baseline(db: Session, data: dict) -> ComplianceBaseline:
    b = ComplianceBaseline(
        name=data.get("name", ""), category=data.get("category", "custom"),
        vendor=data.get("vendor", "all"), version=data.get("version", "1.0"),
        description=data.get("description", ""), enabled=True,
    )
    db.add(b)
    db.commit()
    db.refresh(b)
    return b


def delete_baseline(db: Session, baseline_id: int) -> None:
    b = db.query(ComplianceBaseline).filter(ComplianceBaseline.id == baseline_id).first()
    if not b:
        raise BizError(NOT_FOUND, "基线不存在")
    if b.builtin:
        raise BizError(1001, "内置基线不可删除，可停用或复制后修改")
    db.query(ComplianceRule).filter(ComplianceRule.baseline_id == baseline_id).delete()
    db.delete(b)
    db.commit()


def toggle_baseline(db: Session, baseline_id: int, enabled: bool) -> None:
    b = db.query(ComplianceBaseline).filter(ComplianceBaseline.id == baseline_id).first()
    if not b:
        raise BizError(NOT_FOUND, "基线不存在")
    b.enabled = enabled
    db.commit()


def list_rules(db: Session, baseline_id: int | None = None) -> list[dict]:
    q = db.query(ComplianceRule)
    if baseline_id:
        q = q.filter(ComplianceRule.baseline_id == baseline_id)
    rows = q.order_by(ComplianceRule.baseline_id, ComplianceRule.id).all()
    return [{
        "id": r.id, "baseline_id": r.baseline_id, "name": r.name,
        "check_type": r.check_type, "expect": r.expect, "severity": r.severity,
        "fix_command": r.fix_command, "description": r.description, "enabled": r.enabled,
    } for r in rows]


def create_rule(db: Session, data: dict) -> ComplianceRule:
    r = ComplianceRule(
        baseline_id=data.get("baseline_id", 0), name=data.get("name", ""),
        check_type=data.get("check_type", "presence"), expect=data.get("expect", ""),
        severity=data.get("severity", "medium"), fix_command=data.get("fix_command", ""),
        description=data.get("description", ""), enabled=data.get("enabled", True),
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def delete_rule(db: Session, rule_id: int) -> None:
    r = db.query(ComplianceRule).filter(ComplianceRule.id == rule_id).first()
    if not r:
        raise BizError(NOT_FOUND, "规则不存在")
    db.delete(r)
    db.commit()


def create_run(db: Session, payload: dict, operator: str) -> dict:
    """创建基线比对作业：基线 + 目标设备 -> job / job_item / compliance_run。"""
    baseline = db.query(ComplianceBaseline).filter(
        ComplianceBaseline.id == payload.get("baseline_id")
    ).first()
    if not baseline:
        raise BizError(1001, "基线不存在")
    rules = db.query(ComplianceRule).filter(
        ComplianceRule.baseline_id == baseline.id, ComplianceRule.enabled == True
    ).count()
    if not rules:
        raise BizError(1001, "该基线没有启用中的检查规则")

    device_ids = list(payload.get("device_ids") or [])
    group_ids = list(payload.get("group_ids") or [])
    if not device_ids and group_ids:
        for d in db.query(Device).filter(Device.deleted == False).all():
            if set(d.group_ids or []) & set(group_ids):
                device_ids.append(d.id)
    devices = db.query(Device).filter(Device.id.in_(device_ids), Device.deleted == False).all()
    if not devices:
        raise BizError(1001, "未选择比对设备")

    job = Job(
        type="compliance", status="pending", operator=operator,
        device_count=len(devices), concurrency=min(30, max(1, payload.get("concurrency", 10))),
    )
    db.add(job)
    db.flush()
    run = ComplianceRun(
        job_id=job.id, baseline_id=baseline.id, baseline_name=baseline.name,
        scope=payload, status="pending", total=len(devices),
    )
    db.add(run)
    db.flush()
    for d in devices:
        db.add(JobItem(
            job_id=job.id, device_id=d.id, device_name=d.name,
            mgmt_ip=d.mgmt_ip, status="pending",
        ))
    db.commit()
    return {"job_id": job.id, "run_id": run.id, "device_count": len(devices), "rule_count": rules}


def list_runs(db: Session, page: int = 1, size: int = 20) -> tuple[list[ComplianceRun], int]:
    q = db.query(ComplianceRun)
    total = q.count()
    items = q.order_by(ComplianceRun.id.desc()).offset((page - 1) * size).limit(size).all()
    return items, total


def run_detail(db: Session, run_id: int) -> dict:
    run = db.query(ComplianceRun).filter(ComplianceRun.id == run_id).first()
    if not run:
        raise BizError(NOT_FOUND, "比对批次不存在")
    results = db.query(ComplianceResult).filter(ComplianceResult.run_id == run_id).all()
    return {
        "id": run.id, "job_id": run.job_id, "baseline_id": run.baseline_id,
        "baseline_name": run.baseline_name, "status": run.status, "total": run.total,
        "passed": run.passed, "failed": run.failed, "unreachable": run.unreachable,
        "score": run.score, "report_path": run.report_path,
        "created_at": run.created_at.isoformat() if run.created_at else "",
        "results": [{
            "id": r.id, "device_name": r.device_name, "rule_name": r.rule_name,
            "severity": r.severity, "state": r.state, "actual": r.actual,
            "message": r.message, "fix_command": r.fix_command,
        } for r in results],
    }


def generate_report(db: Session, run_id: int) -> str:
    """生成 HTML 合规报告：汇总 + 逐条差异与整改建议。"""
    from pathlib import Path
    from html import escape

    detail = run_detail(db, run_id)
    rows = "".join(
        f"<tr class='{r['state']}'><td>{escape(r['device_name'])}</td>"
        f"<td>{escape(r['rule_name'])}</td><td>{escape(r['severity'])}</td>"
        f"<td>{r['state']}</td><td>{escape(r['actual'])}</td>"
        f"<td>{escape(r['message'])}</td><td><code>{escape(r['fix_command'])}</code></td></tr>"
        for r in detail["results"]
    )
    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>合规基线比对报告 #{run_id}</title>
<style>
body{{font-family:-apple-system,"Segoe UI",sans-serif;margin:32px;color:#1f2733}}
h1{{font-size:22px}} .meta{{color:#6b7280;font-size:13px;margin-bottom:20px}}
.kpi{{display:flex;gap:12px;margin-bottom:24px}}
.kpi div{{border:1px solid #e5e8ef;border-radius:4px;padding:12px 20px;min-width:110px}}
.kpi b{{font-size:22px;display:block}} table{{border-collapse:collapse;width:100%;font-size:12px}}
th,td{{border:1px solid #e5e8ef;padding:6px 10px;text-align:left;vertical-align:top}}
th{{background:#f7f9fc}} code{{white-space:pre-wrap;color:#374151}}
tr.pass{{color:#2e9e5b}} tr.fail{{color:#d64545;font-weight:600}}
tr.unreachable{{color:#8b8b8b}}
</style></head><body>
<h1>合规基线比对报告 #{run_id}</h1>
<div class="meta">基线：{escape(detail['baseline_name'])} · 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S} · 设备 {detail['total']} 台</div>
<div class="kpi">
<div><b>{detail['score']}</b>合规得分</div><div><b>{detail['passed']}</b>通过</div>
<div><b>{detail['failed']}</b>不合规</div><div><b>{detail['unreachable']}</b>不可达</div>
</div>
<table><thead><tr><th>设备</th><th>检查项</th><th>等级</th><th>结论</th><th>实测</th><th>说明</th><th>整改建议</th></tr></thead>
<tbody>{rows}</tbody></table></body></html>"""
    path = Path(settings.REPORT_DIR) / f"compliance_{run_id}.html"
    path.write_text(html, encoding="utf-8")
    run = db.query(ComplianceRun).filter(ComplianceRun.id == run_id).first()
    run.report_path = str(path)
    db.commit()
    return str(path)
