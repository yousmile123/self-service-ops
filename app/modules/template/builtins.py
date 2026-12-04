"""内置模板库：SNMP / SSH 远程登录 / 配置下发 / 导入模板说明。

与演示数据（SEED_DEMO）解耦：内置模板是平台的基础能力库，由 SEED_TEMPLATES 控制（默认开启）。
每个模板都是真实可用的命令集，厂商适配华为 / H3C。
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
        "name": "SNMP v3 安全加固（华为）",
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
        "name": "SNMP v2c 只读团体字（H3C）",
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
        "name": "SSH 远程登录加固（华为）",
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
        "name": "SSH 远程登录加固（H3C）",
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
        "name": "基础网络配置（华为）",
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
        "name": "接口描述批量标注（华为）",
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
        "name": "ACL 封禁来源 IP（华为）",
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
    # ============ 快速开局（ZTP 回连 / 下发作业通用）============
    {
        "name": "接入交换机快速开局（华为）",
        "category": "config", "vendor": "huawei", "role": "access",
        "description": "新接入交换机零配开局：主机名、管理 VLAN、SSH 远程登录、NTP、SNMP。所有可选变量带默认值，开局回连与下发作业均可直接渲染。",
        "schema": _schema({
            "hostname": {"type": "string", "title": "设备主机名", "description": "开局时可用序列号自动生成"},
            "vlan_id": {"type": "integer", "title": "管理 VLAN", "default": 10},
            "ntp_server": {"type": "string", "title": "NTP 服务器", "default": "10.0.0.1"},
            "snmp_community": {"type": "string", "title": "SNMP 只读团体字", "default": "public"},
        }, ["hostname"]),
        "body": (
            "system-view\n"
            "sysname {{ hostname | default('SW-ZTP') }}\n"
            "vlan batch {{ vlan_id | default(10) }}\n"
            "interface Vlanif {{ vlan_id | default(10) }}\n"
            " ip address dhcp-alloc\n"
            " quit\n"
            "stelnet server enable\n"
            "aaa\n"
            " local-user ztpadmin password irreversible-cipher Admin@123456\n"
            " local-user ztpadmin privilege level 15\n"
            " local-user ztpadmin service-type ssh\n"
            " quit\n"
            "user-interface vty 0 4\n"
            " authentication-mode aaa\n"
            " protocol inbound ssh\n"
            " quit\n"
            "ntp-service unicast-server {{ ntp_server | default('10.0.0.1') }}\n"
            "snmp-agent\n"
            "snmp-agent community read cipher {{ snmp_community | default('public') }}\n"
            "return\nsave"
        ),
        "rollback_body": (
            "system-view\n"
            "undo snmp-agent community read cipher {{ snmp_community | default('public') }}\n"
            "undo ntp-service unicast-server {{ ntp_server | default('10.0.0.1') }}\n"
            "undo stelnet server enable\n"
            "return"
        ),
    },
    {
        "name": "安全设备快速开局（华为）",
        "category": "config", "vendor": "huawei", "role": "security",
        "description": "防火墙/安全设备开局：管理口地址、网关、SSH 登录、DNS/NTP、日志主机与基础 ACL。变量均有默认值，可直接用于开局或下发。",
        "schema": _schema({
            "hostname": {"type": "string", "title": "设备主机名"},
            "mgmt_ip": {"type": "string", "title": "管理口 IP", "default": "10.0.0.254"},
            "gateway": {"type": "string", "title": "默认网关", "default": "10.0.0.1"},
            "dns_server": {"type": "string", "title": "DNS 服务器", "default": "10.0.0.2"},
            "ntp_server": {"type": "string", "title": "NTP 服务器", "default": "10.0.0.1"},
            "log_host": {"type": "string", "title": "日志主机", "default": "10.0.0.20"},
        }, ["hostname"]),
        "body": (
            "system-view\n"
            "sysname {{ hostname | default('FW-ZTP') }}\n"
            "interface GigabitEthernet0/0/0\n"
            " ip address {{ mgmt_ip | default('10.0.0.254') }} 255.255.255.0\n"
            " quit\n"
            "ip route-static 0.0.0.0 0.0.0.0 {{ gateway | default('10.0.0.1') }}\n"
            "dns server {{ dns_server | default('10.0.0.2') }}\n"
            "stelnet server enable\n"
            "aaa\n"
            " local-user ztpadmin password irreversible-cipher Admin@123456\n"
            " local-user ztpadmin privilege level 15\n"
            " local-user ztpadmin service-type ssh\n"
            " quit\n"
            "user-interface vty 0 4\n"
            " authentication-mode aaa\n"
            " protocol inbound ssh\n"
            " quit\n"
            "ntp-service unicast-server {{ ntp_server | default('10.0.0.1') }}\n"
            "info-center loghost {{ log_host | default('10.0.0.20') }}\n"
            "acl 3000\n"
            " rule permit ip\n"
            " quit\n"
            "return\nsave"
        ),
        "rollback_body": (
            "system-view\n"
            "undo info-center loghost {{ log_host | default('10.0.0.20') }}\n"
            "undo ntp-service unicast-server {{ ntp_server | default('10.0.0.1') }}\n"
            "undo stelnet server enable\n"
            "undo acl 3000\n"
            "return"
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


# 演示模板：仅保留两个，用于展示「变量怎么写 / 回滚怎么配 / Schema 字段怎么定义」，
# 始终不可删除；其余内置模板都是可删可改的能力样例。
DEMO_TEMPLATE_NAMES = {
    "接口描述批量标注（华为）",       # 2 个变量 + 回滚命令的最小完整示例
    "设备批量导入模板（Excel 列定义）",  # JSON Schema 字段定义与导入说明示例
}


def seed_builtin_templates(db) -> int:
    """幂等写入内置模板；已删除的不再复活，历史重复种子自动清理。

    - 按 name + builtin 匹配：存在即跳过新增（软删除的行也算存在，避免删了又被种回来）
    - 兼容老库：把重复的内置模板软删除，只保留一条
    - 兼容老库：同步 protected 标记，让两个演示模板立刻获得保护
    """
    from app.modules.template.models import Template

    added = 0
    changed = False
    for item in BUILTIN_TEMPLATES:
        name = item["name"]
        protected = name in DEMO_TEMPLATE_NAMES
        rows = db.query(Template).filter(
            Template.name == name, Template.builtin.is_(True)
        ).order_by(Template.id).all()
        if not rows:
            db.add(Template(
                name=name,
                category=item["category"],
                builtin=True,
                protected=protected,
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
            continue
        # 保留一条可见记录（优先最早仍启用的），重复的历史种子软删除
        active_rows = [r for r in rows if r.active]
        keep = active_rows[0] if active_rows else rows[0]
        for r in rows:
            if r is not keep and r.active:
                r.active = False
                changed = True
        if bool(keep.protected) != protected:
            keep.protected = protected
            changed = True
    if added or changed:
        db.commit()
    return added


# 内置模板分组：key 与模板 category 值一一对应，按名称幂等写入，可重命名但不可删除。
BUILTIN_CATEGORIES = [
    ("config", "配置下发", "带变量的结构化命令模板", 10),
    ("snmp", "SNMP", "SNMP v2c/v3 采集与加固模板", 20),
    ("ssh", "SSH 远程登录", "Stelnet/SSH 服务与用户配置", 30),
    ("import", "导入模板", "Excel 导入格式说明与下载", 40),
]


def seed_builtin_categories(db) -> int:
    """写入内置模板分组（按 key 幂等），并为存量自定义分类补建分组。返回新增数量。"""
    from app.modules.template.models import Template, TemplateCategory

    added = 0
    existing = {c.key for c in db.query(TemplateCategory).all()}
    for key, name, desc, order in BUILTIN_CATEGORIES:
        if key in existing:
            continue
        db.add(TemplateCategory(
            key=key, name=name, description=desc,
            builtin=True, sort_order=order,
        ))
        existing.add(key)
        added += 1
    # 存量库兼容：模板里已有但分组表缺失的 category 自动补建，避免老模板无分组可见。
    for (cat,) in db.query(Template.category).distinct().all():
        if not cat or cat in existing:
            continue
        db.add(TemplateCategory(
            key=cat, name=cat, description="存量模板分组（自动归入）",
            builtin=False, sort_order=200,
        ))
        existing.add(cat)
        added += 1
    if added:
        db.commit()
    return added
