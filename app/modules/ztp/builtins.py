"""内置开局模板与默认开局规则：快速开局的基础能力数据，不依赖演示开关。

按名称幂等写入；用户已修改的同名数据不会被覆盖。开局模板属于平台基础能力，
可在模板中心查看/编辑/删除；删除后按名称不再重建，避免"删了又复活"。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Template, ZtpRule

BUILTIN_ZTP_TEMPLATE = {
    "name": "交换机开局基础配置",
    "category": "config",
    "vendor": "huawei",
    "role": "access",
    "description": "零配开局默认模板：主机名、管理 VLAN、SSH 登录、NTP、SNMP；变量可在开局时覆盖",
    "schema": {
        "type": "object",
        "properties": {
            "hostname": {"type": "string", "title": "设备主机名", "description": "由回连序列号自动生成，可覆盖"},
            "vlan_id": {"type": "integer", "title": "管理 VLAN", "default": 10},
            "ntp_server": {"type": "string", "title": "NTP 服务器", "default": "10.0.0.1"},
            "snmp_community": {"type": "string", "title": "SNMP 只读团体字", "default": "public"},
        },
        "required": ["hostname"],
    },
    # 可选变量一律用 Jinja default，保证开局回连与下发作业两条链路都能渲染。
    "body": "\n".join([
        "sysname {{ hostname }}",
        "vlan batch {{ vlan_id | default(10) }}",
        "interface Vlanif {{ vlan_id | default(10) }}",
        " ip address dhcp-alloc",
        " quit",
        "stelnet server enable",
        "aaa",
        " local-user ztpadmin password irreversible-cipher Admin@123456",
        " local-user ztpadmin privilege level 15",
        " local-user ztpadmin service-type ssh",
        " quit",
        "user-interface vty 0 4",
        " authentication-mode aaa",
        " protocol inbound ssh",
        " quit",
        "ntp-service unicast-server {{ ntp_server | default('10.0.0.1') }}",
        "snmp-agent",
        "snmp-agent community read cipher {{ snmp_community | default('public') }}",
    ]),
    "rollback_body": "\n".join([
        "undo snmp-agent community read cipher {{ snmp_community | default('public') }}",
        "undo ntp-service unicast-server {{ ntp_server | default('10.0.0.1') }}",
        "undo stelnet server enable",
    ]),
}

BUILTIN_ZTP_RULE = {
    "name": "接入交换机自动开局",
    "match_type": "serial_prefix",
    "match_value": "210235A",
    "priority": 10,
    "enabled": True,
    "var_group": "",
}


def seed_builtin_ztp(db: Session) -> int:
    """写入开局模板 + 默认规则，返回新增对象数量。

    模板：按 name + builtin 匹配（含软删除行），已删除/已存在的都不重建。
    规则：按 name 匹配；仅当库中没有任何规则时才补默认规则，避免覆盖用户自定义规则。
    """
    added = 0
    tpl = db.query(Template).filter(
        Template.name == BUILTIN_ZTP_TEMPLATE["name"],
        Template.builtin.is_(True),
    ).first()
    if not tpl:
        tpl = Template(**BUILTIN_ZTP_TEMPLATE, builtin=True, version=1, active=True)
        db.add(tpl)
        db.flush()
        added += 1

    if db.query(ZtpRule).count() == 0:
        db.add(ZtpRule(**BUILTIN_ZTP_RULE, template_id=tpl.id))
        added += 1

    if added:
        db.commit()
    return added
