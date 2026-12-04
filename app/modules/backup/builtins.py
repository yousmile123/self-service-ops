"""内置备份内容项：一次备份可以选择采集哪些内容。

每个内容项 = 一组采集命令 + 说明。命令使用华为 VRP / H3C Comware 通用写法，
mock 驱动与真实 SSH 驱动均可执行。
"""
from __future__ import annotations

from typing import Any


BACKUP_ITEMS: list[dict[str, Any]] = [
    {
        "key": "running", "name": "运行配置", "default": True,
        "description": "当前生效的完整配置（display current-configuration），最常用，建议必选。",
        "cmds": ["display current-configuration"],
    },
    {
        "key": "startup", "name": "启动配置", "default": False,
        "description": "下次启动加载的保存配置（display saved-configuration），用于核对是否已保存。",
        "cmds": ["display saved-configuration"],
    },
    {
        "key": "version", "name": "版本信息", "default": False,
        "description": "设备型号、软件版本、补丁信息（display version）。",
        "cmds": ["display version"],
    },
    {
        "key": "interface", "name": "接口摘要", "default": False,
        "description": "各接口 UP/DOWN 状态与速率（display interface brief）。",
        "cmds": ["display interface brief"],
    },
    {
        "key": "routing", "name": "路由表", "default": False,
        "description": "当前路由表（display ip routing-table），便于故障回溯。",
        "cmds": ["display ip routing-table"],
    },
    {
        "key": "vlan", "name": "VLAN 配置", "default": False,
        "description": "VLAN 划分与端口归属（display vlan）。",
        "cmds": ["display vlan"],
    },
]

ITEM_BY_KEY = {item["key"]: item for item in BACKUP_ITEMS}


def list_backup_items() -> list[dict[str, Any]]:
    """前端展示用：内容项清单（含命令，便于用户核对将采集什么）。"""
    return [
        {
            "key": i["key"], "name": i["name"], "description": i["description"],
            "cmds": i["cmds"], "default": i["default"],
        }
        for i in BACKUP_ITEMS
    ]


def resolve_items(keys: list[str] | None) -> list[dict[str, Any]]:
    """按 key 解析内容项；传入空/非法时回退到默认项（运行配置）。"""
    if not keys:
        return [i for i in BACKUP_ITEMS if i["default"]]
    picked = [ITEM_BY_KEY[k] for k in keys if k in ITEM_BY_KEY]
    return picked or [i for i in BACKUP_ITEMS if i["default"]]


def build_section(items: list[dict[str, Any]], outputs: dict[str, list[str]]) -> str:
    """把多内容项采集结果拼成带分节的快照全文。"""
    parts: list[str] = []
    for item in items:
        parts.append(f"===== {item['name']} =====")
        for cmd, out in zip(item["cmds"], outputs.get(item["key"], [])):
            parts.append(f"$ {cmd}")
            parts.append(out.rstrip("\n") if out else "(无输出)")
        parts.append("")
    return "\n".join(parts).strip()
