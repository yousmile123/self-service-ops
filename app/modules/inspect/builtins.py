"""内置巡检脚本：巡检中心的核心能力数据，开箱即用，不依赖演示数据开关。

每个脚本 = 一组采集命令 + 判定规则；内置脚本按名称幂等写入，用户可自行修改。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

BUILTIN_SCRIPTS: list[dict] = [
    {
        "name": "CPU 与内存利用率", "vendor": "huawei", "category": "health",
        "cmds": ["display cpu-usage", "display memory-usage"],
        "parse_rule": {"type": "regex"},
        "judge_rule": {"type": "threshold", "warn": 70, "critical": 85, "lower_is_better": True},
        "description": "采集 CPU/内存利用率，超过 70% 关注、85% 异常",
    },
    {
        "name": "接口状态", "vendor": "huawei", "category": "interface",
        "cmds": ["display interface brief"],
        "parse_rule": {"type": "table"},
        "judge_rule": {"type": "status"},
        "description": "检查是否存在 down 端口",
    },
    {
        "name": "SSH 服务状态", "vendor": "huawei", "category": "compliance",
        "cmds": ["display current-configuration | include stelnet"],
        "parse_rule": {"type": "text"},
        "judge_rule": {"type": "presence", "expect": "stelnet server enable", "normal_state": "normal"},
        "description": "合规基线：必须开启 SSH 服务",
    },
    {
        "name": "软件版本", "vendor": "huawei", "category": "health",
        "cmds": ["display version"],
        "parse_rule": {"type": "text"},
        "judge_rule": {"type": "presence", "expect": "Version", "normal_state": "normal"},
        "description": "采集版本信息（华为 VRP / 华三 Comware 回显均含 Version）",
    },
    {
        "name": "LLDP 邻居", "vendor": "huawei", "category": "interface",
        "cmds": ["display lldp neighbor brief"],
        "parse_rule": {"type": "text"},
        "judge_rule": {"type": "presence", "expect": "GE0/0", "normal_state": "normal"},
        "description": "采集链路邻居，核对拓扑连接",
    },
    {
        "name": "设备运行时间", "vendor": "huawei", "category": "health",
        "cmds": ["display version"],
        "parse_rule": {"type": "text"},
        "judge_rule": {"type": "presence", "expect": "uptime", "normal_state": "normal"},
        "description": "采集设备连续运行时长，辅助判断近期是否重启",
    },
]

BUILTIN_TPLS: list[dict] = [
    {
        "name": "标准巡检脚本集", "role": "access",
        "scripts": ["CPU 与内存利用率", "接口状态", "SSH 服务状态", "软件版本", "LLDP 邻居"],
        "description": "开箱即用的常用巡检组合，可在向导第二步一键载入",
    },
]


def seed_builtin_scripts(db: Session) -> int:
    """写入内置巡检脚本与模板（按名称幂等），返回新增数量。"""
    from app.modules.inspect.models import InspectItem, InspectTpl

    added = 0
    ids: dict[str, int] = {}
    for item in BUILTIN_SCRIPTS:
        exists = db.query(InspectItem).filter(InspectItem.name == item["name"]).first()
        if exists:
            ids[item["name"]] = exists.id
            continue
        row = InspectItem(
            name=item["name"], vendor=item["vendor"], category=item["category"],
            cmds=item["cmds"], parse_rule=item["parse_rule"],
            judge_rule=item["judge_rule"], description=item["description"],
        )
        db.add(row)
        db.flush()
        ids[item["name"]] = row.id
        added += 1
    for tpl in BUILTIN_TPLS:
        exists = db.query(InspectTpl).filter(InspectTpl.name == tpl["name"]).first()
        if exists:
            continue
        db.add(InspectTpl(
            name=tpl["name"], role=tpl["role"],
            item_ids=[ids[n] for n in tpl["scripts"] if n in ids],
            description=tpl["description"],
        ))
        added += 1
    return added
