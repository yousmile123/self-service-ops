"""ZTP DHCP 引导配置生成（Option 66/67/43）。

产出三套服务端配置 + 两套设备侧引导脚本：
- ISC DHCP（dhcpd.conf，Linux/Docker 常用）
- Windows DHCP（PowerShell，Server 2012 R2+）
- dnsmasq（轻量网关/旁路 DHCP）
- 设备侧：python（通用/智能网卡）、vrp（华为）、comware（华三）

所有输出均为纯文本模板，生成后需按现场网段/接口/厂商实际参数核对再下发。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class DhcpParams:
    platform_url: str = "http://10.0.0.10:8000"  # 平台地址（Option 43 / 引导回连）
    server_ip: str = "10.0.0.10"  # DHCP/TFTP/HTTP 服务器地址（Option 66 的 IP 形式）
    subnet: str = "10.0.0.0"
    netmask: str = "255.255.255.0"
    gateway: str = "10.0.0.1"
    dns: str = "10.0.0.2"
    range_start: str = "10.0.0.100"
    range_end: str = "10.0.0.200"
    bootfile: str = "ztp/bootstrap.py"
    lease_seconds: int = 600
    bindings: list[dict] = field(default_factory=list)  # [{name, mac, ip}]

    @classmethod
    def from_dict(cls, data: dict) -> "DhcpParams":
        return cls(**{k: v for k, v in (data or {}).items() if k in cls.__dataclass_fields__})


def _safe(value: object) -> str:
    """防注入：去掉换行与双引号，避免拼接进配置时破坏语法。"""
    return re.sub(r"[\r\n\"']", "", str(value if value is not None else ""))


def _bindings(params: DhcpParams) -> list[dict]:
    out = []
    for b in params.bindings:
        if not isinstance(b, dict):
            continue
        if not b.get("mac"):
            continue
        out.append({
            "name": _safe(b.get("name") or "ztp-device"),
            "mac": _safe(b.get("mac")),
            "ip": _safe(b.get("ip") or ""),
        })
    return out


def generate_isc(params: DhcpParams) -> str:
    """ISC DHCP dhcpd.conf。"""
    p = params
    url = _safe(p.platform_url)
    boot = _safe(p.bootfile)
    lines = [
        "# 由自助运维平台生成 · ZTP Option 66/67/43 引导配置",
        "# 部署：/etc/dhcp/dhcpd.conf（ Debian/CentOS ），systemctl restart dhcpd",
        "ddns-update-style none;",
        "authoritative;",
        f"default-lease-time {int(p.lease_seconds)};",
        f"max-lease-time {int(p.lease_seconds) * 12};",
        "",
        "# Option 43 厂商子选项：引导服务地址（华为/华三可按需调整子选项编号）",
        "option space ztp-vendor;",
        "option ztp-vendor.bootstrap-url code 1 = text;",
        "option ztp-encapsulated code 43 = encapsulate ztp-vendor;",
        "",
        f"subnet {_safe(p.subnet)} netmask {_safe(p.netmask)} {{",
        f"  range dynamic-bootp {_safe(p.range_start)} {_safe(p.range_end)};",
        f"  option routers {_safe(p.gateway)};",
        f"  option domain-name-servers {_safe(p.dns)};",
        f"  next-server {_safe(p.server_ip)};",
        f'  option tftp-server-name "{url}";   # Option 66',
        f'  option bootfile-name "{boot}";     # Option 67',
        f'  filename "{boot}";',
        f'  option ztp-encapsulated {{ bootstrap-url "{url}"; }};  # Option 43',
        "}",
    ]
    for b in _bindings(p):
        lines += [
            "",
            f"host ztp-{b['name']} {{",
            f"  hardware ethernet {b['mac']};",
        ]
        if b["ip"]:
            lines.append(f"  fixed-address {b['ip']};")
        lines += [
            f'  option host-name "{b["name"]}";',
            "}",
        ]
    lines += [
        "",
        "# 验证：dhcpd -t -cf /etc/dhcp/dhcpd.conf",
        "# 客户端抓包：tcpdump -i eth0 port 67 or port 68 -vv",
    ]
    return "\n".join(lines) + "\n"


def generate_windows(params: DhcpParams) -> str:
    """Windows Server DHCP：PowerShell 脚本。"""
    p = params
    url = _safe(p.platform_url)
    boot = _safe(p.bootfile)
    lines = [
        "# 由自助运维平台生成 · Windows DHCP ZTP 引导配置",
        "# 以管理员身份运行于 DHCP 服务器（Server 2012 R2 / 2016 / 2019 / 2022）",
        "#requires -RunAsAdministrator",
        "",
        f"$ScopeId      = '{_safe(p.subnet)}'",
        f"$ServerIp     = '{_safe(p.server_ip)}'",
        f"$PlatformUrl  = '{url}'",
        f"$BootFile     = '{boot}'",
        f"$Router       = '{_safe(p.gateway)}'",
        f"$Dns          = '{_safe(p.dns)}'",
        f"$RangeStart   = '{_safe(p.range_start)}'",
        f"$RangeEnd     = '{_safe(p.range_end)}'",
        "",
        "Write-Host '== 清理旧引导选项 =='",
        "Get-DhcpServerv4OptionValue -ScopeId $ScopeId -OptionId 66 -ErrorAction SilentlyContinue |",
        "  Remove-DhcpServerv4OptionValue -Force -ErrorAction SilentlyContinue",
        "Get-DhcpServerv4OptionValue -ScopeId $ScopeId -OptionId 67 -ErrorAction SilentlyContinue |",
        "  Remove-DhcpServerv4OptionValue -Force -ErrorAction SilentlyContinue",
        "",
        "Write-Host '== 写入 Option 66 / 67 =='",
        "Add-DhcpServerv4OptionValue -ScopeId $ScopeId -OptionId 66 -Value $ServerIp -Force",
        "Add-DhcpServerv4OptionValue -ScopeId $ScopeId -OptionId 67 -Value $BootFile -Force",
        "# Option 43：厂商自定义引导地址，以十六进制 Vendor-Specific 形式写入",
        "$VendorHex = (($PlatformUrl.ToCharArray() | ForEach-Object {",
        "  '{0:X2}' -f [int][char]$_ }) -join '')",
        "Add-DhcpServerv4OptionValue -ScopeId $ScopeId -OptionId 43 -VendorClass 'Standard' -Value $VendorHex -Force -ErrorAction SilentlyContinue",
        "",
        "Write-Host '== 作用域参数（如已存在则跳过）=='",
        "if (-not (Get-DhcpServerv4Scope -ScopeId $ScopeId -ErrorAction SilentlyContinue)) {",
        "  Add-DhcpServerv4Scope -Name 'ZTP' -StartRange $RangeStart -EndRange $RangeEnd -SubnetMask '255.255.255.0'",
        "}",
        "Set-DhcpServerv4OptionValue -ScopeId $ScopeId -OptionId 3 -Value $Router",
        "Set-DhcpServerv4OptionValue -ScopeId $ScopeId -OptionId 6 -Value $Dns",
        "",
    ]
    bindings = _bindings(p)
    if bindings:
        lines += ["Write-Host '== 静态绑定（按序列号/MAC 固定开局配置）=='"]
        for b in bindings:
            lines += [
                f"Add-DhcpServerv4Reservation -ScopeId $ScopeId -ClientId '{b['mac']}' "
                f"-IPAddress '{b['ip']}' -Name '{b['name']}' -ErrorAction SilentlyContinue",
            ]
        lines.append("")
    lines += [
        "Write-Host '== 生效检查 =='",
        "Get-DhcpServerv4OptionValue -ScopeId $ScopeId | Where-Object { $_.OptionId -in 3,6,66,67 } | Format-Table -AutoSize",
        "",
        "# 客户端验证：ipconfig /renew 后抓取引导文件请求日志",
    ]
    return "\n".join(lines) + "\n"


def generate_dnsmasq(params: DhcpParams) -> str:
    """dnsmasq.conf 片段。"""
    p = params
    url = _safe(p.platform_url)
    lines = [
        "# 由自助运维平台生成 · dnsmasq ZTP 引导配置",
        "# 部署：/etc/dnsmasq.d/ztp.conf，systemctl restart dnsmasq",
        f"interface=eth0",
        "bind-dynamic",
        f"dhcp-range={_safe(p.range_start)},{_safe(p.range_end)},{_safe(p.netmask)},{int(p.lease_seconds)}s",
        f"dhcp-option=3,{_safe(p.gateway)}",
        f"dhcp-option=6,{_safe(p.dns)}",
        f"dhcp-option=66,\"{url}\"",
        f"dhcp-option=67,\"{_safe(p.bootfile)}\"",
        f"dhcp-boot={_safe(p.bootfile)},ztp,{_safe(p.server_ip)}",
        "log-dhcp",
    ]
    for b in _bindings(p):
        line = f"dhcp-host={b['mac']}"
        if b["ip"]:
            line += f",{b['ip']}"
        line += f",{b['name']}"
        lines.append(line)
    lines += [
        "",
        "# 验证：dnsmasq --test && tail -f /var/log/syslog | grep dhcp",
    ]
    return "\n".join(lines) + "\n"


def generate_device_script(target: str, platform_url: str, bootfile: str = "ztp/bootstrap.py") -> str:
    """生成设备侧引导脚本。"""
    url = _safe(platform_url)
    if target == "vrp":
        return f"""# 华为 VRP 零接触开局引导片段（按型号核对命令）
# 由 DHCP Option 66/67 指定引导地址：{url}
system-view
# 1) 保证管理口可达平台
interface Vlanif 1
 ip address dhcp-alloc
 quit
# 2) 通过 FTP/TFTP 拉取平台渲染的启动配置
ftp {_safe(url.replace('http://', '').replace('https://', '').split(':')[0])}
 get ztp/startup.cfg startup.cfg
 quit
# 3) 指定下次启动配置并重启生效
startup saved-configuration startup.cfg
quit
reboot
# 注意：真机 ZTP 通常由设备自动执行；此片段用于手工验证引导链路。
"""
    if target == "comware":
        return f"""# 华三 Comware 零接触开局引导片段（按型号核对命令）
# 由 DHCP Option 66/67 指定引导地址：{url}
system-view
interface Vlan-interface 1
 ip address dhcp-alloc
 quit
tftp {_safe(url.replace('http://', '').replace('https://', '').split(':')[0])} get ztp/startup.cfg startup.cfg
startup saved-configuration startup.cfg
quit
reboot
# 注意：H3C 部分机型需 option 43 携带引导 URL，具体子选项以设备手册为准。
"""
    # 默认 python：可运行于支持 Python 的 CPE/网关/智能网卡，用于验证回连闭环
    return f'''#!/usr/bin/env python3
"""ZTP 设备侧引导脚本：回连平台上报身份 -> 拉取渲染后的启动配置。

由 DHCP Option 67 指定本脚本路径（{_safe(bootfile)}）。
无第三方依赖，仅用标准库；真机按序列号获取方式调整 get_identity()。
"""
import json
import os
import ssl
import urllib.parse
import urllib.request

PLATFORM = "{url}"

def get_identity():
    def read(path):
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                return f.read().strip()
        except OSError:
            return ""
    return {{
        "serial": os.getenv("ZTP_SERIAL") or read("/sys/class/dmi/id/product_serial") or "UNKNOWN",
        "model": os.getenv("ZTP_MODEL") or read("/sys/class/dmi/id/product_name") or "UNKNOWN",
        "mac": os.getenv("ZTP_MAC") or read("/sys/class/net/eth0/address") or "",
    }}

def post_json(path, payload):
    req = urllib.request.Request(
        PLATFORM.rstrip("/") + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={{"Content-Type": "application/json"}},
        method="POST",
    )
    ctx = ssl.create_default_context()
    if PLATFORM.startswith("http://"):
        return json.loads(urllib.request.urlopen(req, timeout=10).read())
    return json.loads(urllib.request.urlopen(req, timeout=10, context=ctx).read())

def main():
    identity = get_identity()
    print("ZTP identity:", identity, flush=True)
    result = post_json("/api/ztp/bootstrap", identity)
    data = result.get("data", {{}})
    if not data.get("matched"):
        print("ZTP: 未匹配开局规则，转人工处理:", data.get("message"), flush=True)
        return 1
    config_url = PLATFORM.rstrip("/") + data["config_url"]
    with urllib.request.urlopen(config_url, timeout=15) as r:
        config = r.read().decode("utf-8", errors="replace")
    with open("/tmp/startup.cfg", "w", encoding="utf-8") as f:
        f.write(config)
    print("ZTP: 配置已下载到 /tmp/startup.cfg", flush=True)
    print(config[:1200], flush=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
'''
