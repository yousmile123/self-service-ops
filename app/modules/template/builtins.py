"""内置模板库：SNMP / SSH 远程登录 / 配置下发 / 导入模板说明。

与演示数据（SEED_DEMO）解耦：内置模板是平台的基础能力库，由 SEED_TEMPLATES 控制（默认开启）。
每个模板都是真实可用的命令集，厂商适配华为 VRP / 华三 Comware。
"""
from __future__ import annotations

from typing import Any


def _schema(props: dict[str, dict], required: list[str] | None = None) -> dict:
    """构造 JSON Schema，省去重复代码。"""
    return {
        "type": "object",
        "required": required or list(props.keys()),
        "properties": props,
    }


S = {"type": "string"}
I = {"type": "integer"}


BUILTIN_TEMPLATES: list[dict[str, Any]] = [
    # ============ SNMP ============
    {
        "name": "SNMP v3 安全加固（华为 VRP）",
        "category": "snmp", "vendor": "huawei", "role": "all",
        "description": "创建 SNMPv3 用户与组，启用认证+加密，关闭明文团体字。需填 snmp_user/auth_pass/priv_pass。",
        "schema": _schema({
            "snmp_user": {"type": "string", "description": "SNMPv3 用户名"},
            "auth_pass": {"type": "string", "description": "认证密码（HMAC-SHA2-256）"},
            "priv_pass": {"type": "string", "description": "加密密码（AES-256）"},
            "manager_ip": {"type": "string", "description": "允许访问的网管服务器 IP"},
        }),
        "body": (
            "system-view\n"
            "snmp-agent\n"
            "snmp-agent sys-info version v3\n"
            "snmp-agent mib-view included ops-view iso\n"
            "snmp-agent group v3 {{ snmp_user }} privacy read-view ops-view\n"
            "snmp-agent usm-user v3 {{ snmp_user }} group {{ snmp_user }}\n"
            "snmp-agent usm-user v3 {{ snmp_user }} authentication-mode sha2-256 {{ auth_pass }}\n"
            "snmp-agent usm-user v3 {{ snmp_user }} privacy-mode aes256 {{ priv_pass }}\n"
            "snmp-agent acl 2000\n"
            "acl 2000\n"
            "rule permit source {{ manager_ip }} 0\n"
            "quit\n"
            "undo snmp-agent community public\n"
            "undo snmp-agent community private\n"
            "quit\nsave"
        ),
        "rollback_body": (
            "system-view\n"
            "acl 2000\n"
            "undo rule permit source {{ manager_ip }} 0\n"
            "quit\n"
            "undo snmp-agent usm-user v3 {{ snmp_user }}\n"
            "undo snmp-agent group v3 {{ snmp_user }}\n"
            "quit"
        ),
    },
    {
        "name": "SNMP v2c 只读团体字（华三 Comware）",
        "category": "snmp", "vendor": "h3c", "role": "all",
        "description": "配置只读团体字并限制来源 ACL，适用于监控采集场景（生产建议优先 v3）。",
        "schema": _schema({
            "community": S, "manager_ip": S,
        }),
        "body": (
            "system-view\n"
            "snmp-agent\n"
            "snmp-agent sys-info version v2c\n"
            "acl number 2000\n"
            "rule permit source {{ manager_ip }} 0\n"
            "quit\n"
            "snmp-agent community read {{ community }} acl 2000\n"
            "snmp-agent target-host trap address udp-domain {{ manager_ip }} params securityname {{ community }} v2c\n"
            "quit\nsave"
        ),
        "rollback_body": "system-view\nundo snmp-agent community read {{ community }}\nquit",
    },
    # ============ SSH 远程登录 ============
    {
        "name": "SSH 远程登录加固（华为 VRP）",
        "category": "ssh", "vendor": "huawei", "role": "all",
        "description": "创建管理员用户、启用 Stelnet（仅 v2）、关闭 Telnet、配置 ACL 限制来源。",
        "schema": _schema({
            "admin_user": S, "admin_pass": S, "manager_ip": S,
        }),
        "body": (
            "system-view\n"
            "aaa\n"
            "local-user {{ admin_user }} password irreversible-cipher {{ admin_pass }}\n"
            "local-user {{ admin_user }} privilege level 15\n"
            "local-user {{ admin_user }} service-type ssh\n"
            "quit\n"
            "stelnet server enable\n"
            "ssh user {{ admin_user }}\n"
            "ssh user {{ admin_user }} authentication-type password\n"
            "ssh user {{ admin_user }} service-type stelnet\n"
            "ssh server compatible-ssh1x disable\n"
            "acl 2001\n"
            "rule permit source {{ manager_ip }} 0\n"
            "quit\n"
            "user-interface vty 0 4\n"
            "authentication-mode aaa\n"
            "protocol inbound ssh\n"
            "acl 2001 inbound\n"
            "quit\n"
            "undo telnet server enable\n"
            "quit\nsave"
        ),
        "rollback_body": (
            "system-view\n"
            "telnet server enable\n"
            "user-interface vty 0 4\n"
            "protocol inbound telnet\n"
            "quit\n"
            "undo local-user {{ admin_user }}\n"
            "quit"
        ),
    },
    {
        "name": "SSH 远程登录加固（华三 Comware）",
        "category": "ssh", "vendor": "h3c", "role": "all",
        "description": "创建 SSH 用户、启用 SSH 服务、禁用 Telnet、配置 VTY 只走 SSH。",
        "schema": _schema({
            "admin_user": S, "admin_pass": S, "manager_ip": S,
        }),
        "body": (
            "system-view\n"
            "local-user {{ admin_user }} class manage\n"
            "password hash {{ admin_pass }}\n"
            "service-type ssh\n"
            "authorization-attribute user-role network-admin\n"
            "quit\n"
            "ssh server enable\n"
            "ssh user {{ admin_user }} service-type stelnet\n"
            "ssh user {{ admin_user }} authentication-type password\n"
            "acl basic 2001\n"
            "rule permit source {{ manager_ip }} 0\n"
            "quit\n"
            "line vty 0 4\n"
            "authentication-mode scheme\n"
            "protocol inbound ssh\n"
            "acl 2001 inbound\n"
            "quit\n"
            "undo telnet server enable\n"
            "quit\nsave"
        ),
        "rollback_body": (
            "system-view\n"
            "telnet server enable\n"
            "line vty 0 4\n"
            "protocol inbound telnet\n"
            "quit\n"
            "undo local-user {{ admin_user }} class manage\n"
            "quit"
        ),
    },
    # ============ 配置下发 ============
    {
        "name": "基础网络配置（华为 VRP）",
        "category": "config", "vendor": "huawei", "role": "access",
        "description": "开局基础：主机名、管理 VLAN、NTP、SNMP 只读、保存配置。",
        "schema": _schema({
            "hostname": S, "vlan_id": I, "ntp_server": S, "snmp_community": S,
        }),
        "body": (
            "system-view\n"
            "sysname {{ hostname }}\n"
            "vlan batch {{ vlan_id }}\n"
            "stelnet server enable\n"
            "ntp-service unicast-server {{ ntp_server }}\n"
            "snmp-agent\n"
            "snmp-agent community read {{ snmp_community }}\n"
            "quit\nsave"
        ),
        "rollback_body": (
            "system-view\n"
            "undo ntp-service unicast-server {{ ntp_server }}\n"
            "undo snmp-agent community read {{ snmp_community }}\n"
            "undo vlan {{ vlan_id }}\n"
            "quit"
        ),
    },
    {
        "name": "接口描述批量标注（华为 VRP）",
        "category": "config", "vendor": "huawei", "role": "all",
        "description": "批量给物理接口写 description，便于端口溯源。",
        "schema": _schema({
            "interface": S, "description": S,
        }),
        "body": (
            "system-view\n"
            "interface {{ interface }}\n"
            "description {{ description }}\n"
            "quit\n"
            "quit\nsave"
        ),
        "rollback_body": "system-view\ninterface {{ interface }}\nundo description\nquit\nquit",
    },
    {
        "name": "ACL 封禁来源 IP（华为 VRP）",
        "category": "config", "vendor": "huawei", "role": "all",
        "description": "在指定 ACL 追加 deny 规则，用于临时封禁；可一键回滚。",
        "schema": _schema({
            "acl_number": I, "block_ip": S,
        }),
        "body": (
            "system-view\n"
            "acl {{ acl_number }}\n"
            "rule deny source {{ block_ip }} 0\n"
            "quit\n"
            "quit\nsave"
        ),
        "rollback_body": (
            "system-view\n"
            "acl {{ acl_number }}\n"
            "undo rule deny source {{ block_ip }} 0\n"
            "quit\nquit"
        ),
    },
    # ============ 导入模板（Excel 说明）============
    {
        "name": "设备批量导入模板（Excel 列定义）",
        "category": "import", "vendor": "all", "role": "all",
        "description": "设备导入 Excel 的列定义与填写规范。在「资源管理」页下载空白模板，填写后用「Excel 导入」上传。",
        "schema": _schema({
            "name": {"type": "string", "description": "设备名称（必填）"},
            "mgmt_ip": {"type": "string", "description": "管理 IP（必填，唯一）"},
            "vendor": {"type": "string", "description": "厂商 huawei/h3c"},
            "model": {"type": "string", "description": "型号"},
            "role": {"type": "string", "description": "角色 core/agg/access"},
            "room": {"type": "string", "description": "机房"},
            "owner": {"type": "string", "description": "维护人"},
        }),
        "body": "# 请在「资源管理」页点击「下载导入模板」获取 Excel 文件\n# 填写完成后用「Excel 导入」上传，系统自动校验并写入",
        "rollback_body": "",
    },
]


def seed_builtin_templates(db) -> int:
    """写入内置模板（幂等：按 name 判断已存在则跳过）。返回新增数量。"""
    from app.modules.template.models import Template

    added = 0
    for item in BUILTIN_TEMPLATES:
        exists = db.query(Template).filter(
            Template.name == item["name"], Template.builtin.is_(True)
        ).first()
        if exists:
            continue
        db.add(Template(
            name=item["name"],
            category=item["category"],
            builtin=True,
            vendor=item["vendor"],
            role=item["role"],
            version=1,
            schema=item["schema"],
            body=item["body"],
            rollback_body=item["rollback_body"],
            description=item["description"],
            active=True,
        ))
        added += 1
    if added:
        db.commit()
    return added
