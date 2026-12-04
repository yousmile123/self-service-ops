"""Mock 驱动：无需真机即可演示完整下发/巡检闭环。

模拟真实设备的提示符、分页、确认提示、配置存储与回显，用于 dev 演示与自动化测试。
设置 DRIVER_MODE=mock 启用（默认）。
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import Callable

from app.drivers.base import BaseDriver, CmdResult

# 演示模式下按命令族放行（正则，忽略大小写）。
# 每加一条都对应内置模板里真实出现的一类配置命令。
_CFG_CMD_PATTERNS = [
    r"^description\b",
    r"^acl\s+\S+",                                   # acl 2000 / acl number 2000 / acl basic 2001
    r"^rule\s+(permit|deny)\b",
    r"^snmp-agent\b",                                # v3 用户/视图/组/告警主机
    r"^ssh\s+(user|server)\b",
    r"^(local-user|password|service-type|authorization-attribute)\b",  # H3C aaa 视图
    r"^line\s+(vty|console|aux)\b",
    r"^(dns|info-center)\b",
    r"^(clock|ntp-service|ntp)\b",
    r"^(stp|bpdu|lldp)\b",
    r"^(dhcp|ip pool)\b",
    r"^(traffic|qos|mirroring-group|port-group)\b",
    r"^undo\s+\S+",
]


class MockDriver(BaseDriver):
    """内存模拟一台网络设备，配置状态在实例生命周期内保持。"""

    # 类级模拟配置库：按管理 IP 保存"设备当前配置"，让多次作业能看到真实 diff
    _device_state: dict[str, dict] = {}

    @staticmethod
    def _mock_sysname(host: str) -> str:
        """按管理 IP 派生稳定的模拟设备名，避免所有设备采集后都变成同一个名字。"""
        tail = host.strip().split(".")[-1]
        tail = re.sub(r"\D", "", tail) or "1"
        return f"SW-{tail.zfill(2)}"

    @classmethod
    def _state_for(cls, host: str) -> dict:
        def fresh() -> dict:
            name = cls._mock_sysname(host)
            return {
                "hostname": name,
                "sysname": name,
                "vlans": ["1", "10"],
                "interfaces": ["GE0/0/1", "GE0/0/2", "Vlanif10"],
                "ssh": False,
                "ntp": "",
                "snmp": "",
                "routes": ["0.0.0.0/0"],
                "raw_extra": "",
            }
        if host not in cls._device_state:
            cls._device_state[host] = fresh()
        return cls._device_state[host]

    def __init__(self, vendor: str = "huawei", on_log: Callable | None = None, host: str = ""):
        super().__init__(vendor, on_log)
        self.host = host or "127.0.0.1"
        self._cfg = self._state_for(self.host)
        self._mode = "user"  # user / system
        self._pending_confirm: str | None = None

    async def connect(self, host: str, username: str, password: str, port: int = 22, **kw) -> bool:
        self.host = host
        self._cfg = self._state_for(host)
        await self._log("info", f"[MOCK] 连接 {host}:{port} 用户={username}")
        await asyncio.sleep(0.15)
        if username == "wrong" or password == "wrong":
            await self._log("recv", "Authentication failed.")
            return False
        banner = f"\nInfo: The max number of VTY users is 5.\n<{self._cfg['hostname']}>"
        await self._log("recv", banner)
        self.connected = True
        return True

    async def run(self, command: str, timeout: int | None = None) -> CmdResult:
        t0 = time.time()
        cmd = command.strip()
        if not self.connected:
            return CmdResult(command, "", False, "未连接", 0)
        await self._log("send", cmd)
        await asyncio.sleep(0.05)

        # 关闭分页：模拟音响响应
        if "screen-length" in cmd:
            return self._result(command, "Info: The terminal screen length is set to 0.", time.time() - t0)

        # 确认提示应答
        if cmd.lower() in ("y", "yes"):
            self._pending_confirm = None
            return self._result(command, "Info: Operation succeeded.", time.time() - t0)

        # 进入系统视图
        if cmd in ("system-view", "sys"):
            self._mode = "system"
            prompt = f"[{self._cfg['hostname']}]"
            return self._result(command, f"Enter system view, return user view with Ctrl+Z.\n{prompt}", time.time() - t0)
        if cmd in ("quit", "q"):
            # 子视图（aaa / user-interface / 接口）退一层回系统视图，系统视图才退到用户视图
            if self._mode in ("aaa", "ui", "iface"):
                self._mode = "system"
                return self._result(command, f"[{self._cfg['hostname']}]", time.time() - t0)
            self._mode = "user"
            return self._result(command, f"<{self._cfg['hostname']}>", time.time() - t0)

        # 主机名 / sysname
        m = re.match(r"(?:sysname|hostname)\s+(\S+)", cmd)
        if m:
            self._cfg["hostname"] = m.group(1)
            self._cfg["sysname"] = m.group(1)
            return self._result(command, "", time.time() - t0)

        # VLAN
        # vlan batch 10 20 / vlan 10：已存在的 VLAN 也要返回成功（幂等），
        # 否则重复下发会被误判为 "Unrecognized command"，导致作业失败。
        m = re.match(r"vlan\s+(?:batch\s+)?(\d[\d\s,]*)", cmd)
        if m:
            for v in re.findall(r"\d+", m.group(1)):
                if v not in self._cfg["vlans"]:
                    self._cfg["vlans"].append(v)
            return self._result(command, "", time.time() - t0)

        # 接口
        m = re.match(r"interface\s+(\S+)", cmd)
        if m:
            iface = m.group(1)
            if iface not in self._cfg["interfaces"]:
                self._cfg["interfaces"].append(iface)
            self._mode = "iface"
            return self._result(command, f"[{self._cfg['hostname']}-{iface}]", time.time() - t0)

        # 回滚（undo xxx）：不模拟的话"一键回滚"在 mock 演示里必然全红
        if cmd.lower().startswith("undo "):
            rest = cmd[5:].strip()
            head = rest.split()[0] if rest.split() else ""
            if head in ("sysname", "hostname"):
                name = self._mock_sysname(self.host)
                self._cfg["hostname"] = self._cfg["sysname"] = name
            elif rest.startswith("vlan"):
                for v in re.findall(r"\d+", rest):
                    if v in self._cfg["vlans"] and v != "1":
                        self._cfg["vlans"].remove(v)
            elif rest.startswith("ntp"):
                self._cfg["ntp"] = ""
            elif rest.startswith("snmp"):
                self._cfg["snmp"] = ""
            elif rest.startswith("interface"):
                iface = rest.split(maxsplit=1)[-1]
                if iface in self._cfg["interfaces"]:
                    self._cfg["interfaces"].remove(iface)
            return self._result(command, "Info: The command is executed successfully.", time.time() - t0)

        # SSH / NTP / SNMP / 路由 等结构化配置
        if "stelnet server enable" in cmd or "ssh server enable" in cmd:
            self._cfg["ssh"] = True
            return self._result(command, "Info: Succeeded in starting the SSH server.", time.time() - t0)
        m = re.match(r"ntp-?service\s+(?:unicast-)?server\s+(\S+)", cmd)
        if m:
            self._cfg["ntp"] = m.group(1)
            return self._result(command, "", time.time() - t0)
        # 裸 snmp-agent：进入 SNMP 视图，真机不会报错
        if re.match(r"snmp-agent\s*$", cmd):
            return self._result(command, "", time.time() - t0)
        # snmp-agent community {read|write} <community>
        m = re.match(r"snmp-agent\s+community\s+(?:read|rw|write)\s+(\S+)", cmd, re.I)
        if m:
            self._cfg["snmp"] = m.group(1)
            return self._result(command, "", time.time() - t0)
        m = re.match(r"ip route-static\s+(\S+)", cmd)
        if m:
            self._cfg["routes"].append(m.group(1))
            return self._result(command, "", time.time() - t0)

        # 接口下配 IP（DHCP 或静态）。开局模板必用，不支持的话演示整条作业全红。
        m = re.match(r"ip address\s+(?!dhcp)(\S+)\s+(\S+)", cmd)
        if m:
            self._cfg.setdefault("ips", []).append(m.group(1))
            return self._result(command, "", time.time() - t0)
        if re.match(r"ip address\s+dhcp", cmd):
            return self._result(command, "", time.time() - t0)

        # aaa / local-user / user-interface：SSH 登录账号配置族
        if re.match(r"aaa\s*$", cmd):
            self._mode = "aaa"
            return self._result(command, f"[{self._cfg['hostname']}-aaa]", time.time() - t0)
        m = re.match(r"local-user\s+(\S+)\s+password\s+.*", cmd)
        if m:
            self._cfg.setdefault("local_users", []).append(m.group(1))
            return self._result(command, "Info: Add a new local user.", time.time() - t0)
        if re.match(r"local-user\s+\S+\s+(privilege|service-type|ftp-dir|level)", cmd):
            return self._result(command, "", time.time() - t0)
        m = re.match(r"user-interface\s+(.+)", cmd)
        if m:
            self._mode = "ui"
            return self._result(command, f"[{self._cfg['hostname']}-ui-vty0-4]", time.time() - t0)
        if re.match(r"(authentication-mode|protocol inbound|user privilege level|idle-timeout)", cmd):
            return self._result(command, "", time.time() - t0)
        # 退到用户视图 / 回退一层
        if cmd == "return":
            self._mode = "user"
            return self._result(command, f"<{self._cfg['hostname']}>", time.time() - t0)

        # 保存配置：模拟确认提示
        if cmd == self.profile.save_cmd or cmd.startswith("save"):
            self._pending_confirm = "Are you sure to continue?[Y/N]"
            return self._result(
                command,
                "Are you sure to continue?[Y/N]:",
                time.time() - t0,
            )

        # 拉配置。真实设备常配合 | include 过滤（H3C 长输出分页时尤甚），mock 也要支持，
        # 否则采集流程在 mock 模式下拿不到 sysname/version。
        if re.match(r"^(display|show).*(current-configuration|running-config|saved-configuration)", cmd, re.I):
            cfg = self.render_config()
            m = re.search(r"\|\s*include\s+(\S+)", cmd, re.I)
            if m:
                keyword = m.group(1)
                lines = [ln for ln in cfg.splitlines() if keyword.lower() in ln.lower()]
                return self._result(command, "\n".join(lines), time.time() - t0)
            return self._result(command, cfg, time.time() - t0)

        # 健康检查命令
        if re.search(r"(display|show).*(cpu|memory|mem)", cmd, re.I):
            return self._result(
                command,
                "CPU Usage: 23%  Memory Usage: 41%\n"
                "5sec: 25%   1min: 22%   5min: 20%",
                time.time() - t0,
            )
        if re.search(r"(display|show).*(interface|port).*(brief|status)", cmd, re.I):
            return self._result(
                command,
                "Interface      Status  Speed      Duplex\n"
                "GE0/0/1        up      1000M      full\n"
                "GE0/0/2        up      1000M      full\n"
                "Vlanif10       up      --         --",
                time.time() - t0,
            )
        if re.search(r"(display|show).*(version)", cmd, re.I):
            return self._result(
                command,
                f"Huawei Versatile Routing Platform Software\n"
                f"VRP (R) software, Version 5.170 (S5720 V500R005C00SPC200)\n"
                f"sysname {self._cfg['sysname']}",
                time.time() - t0,
            )
        if re.search(r"(display|show).*(lldp).*(neighbor)", cmd, re.I):
            return self._result(
                command,
                "Interface    Neighbor        Port\n"
                "GE0/0/1     SW-CORE-01      GE0/0/24\n"
                "GE0/0/2     SW-ACC-02       GE0/0/1",
                time.time() - t0,
            )
        if re.search(r"(display|show).*(ntp|snmp|acl|route|ospf|bgp|vlan)", cmd, re.I):
            return self._result(command, self._generic_show(cmd), time.time() - t0)

        # 常见配置命令族：演示模式下按前缀接受。
        # 不覆盖的话，内置的 ACL/SNMP/SSH 加固模板在 mock 下会整片报
        # "Unrecognized command"，新用户第一次下发就是全红，看起来像平台坏了。
        # 只放行成套的命令族，拼写错误（不在族里）仍然会报错，保留演示价值。
        if any(re.match(p, cmd) for p in _CFG_CMD_PATTERNS):
            return self._result(command, "", time.time() - t0)

        # 危险命令 reboot/reset 等（默认禁用，但 mock 仍可演示）
        if "reboot" in cmd or "reset" in cmd:
            return self._result(command, "Info: This command will reboot the device.", time.time() - t0)

        # 未知命令：模拟真实报错
        return self._result(
            command,
            f"            ^\nError: Unrecognized command found at '^' position.\n[{self._cfg['hostname']}]",
            time.time() - t0,
            "Unrecognized command",
        )

    def _generic_show(self, cmd: str) -> str:
        if "vlan" in cmd:
            return "VLAN ID  Status   Ports\n1        enable   --\n10       enable   GE0/0/1"
        if "ntp" in cmd:
            return f"NTP service: enable\nNTP server: {self._cfg['ntp'] or 'none'}"
        if "snmp" in cmd:
            return f"SNMP agent: enable\nCommunity: {self._cfg['snmp'] or 'none'}"
        if "route" in cmd:
            return "Destination/Mask   Proto  NextHop\n" + "\n".join(
                f"{r}   Static  0.0.0.0" for r in self._cfg["routes"]
            )
        if "ospf" in cmd:
            return "OSPF Process 1 with Router ID 1.1.1.1\nArea 0.0.0.0: 2 interfaces"
        if "acl" in cmd:
            return "acl number 2000\n rule 5 permit source 192.168.10.0 0.0.0.255"
        return "Info: The output is empty."

    def render_config(self) -> str:
        c = self._cfg
        lines = [
            "#",
            "sysname " + c["sysname"],
            "#",
            "vlan batch " + " ".join(c["vlans"]),
            "#",
        ]
        for iface in c["interfaces"]:
            if iface.startswith("Vlanif"):
                lines.append(f"interface {iface}\n ip address 192.168.{iface[6:]}.1 255.255.255.0")
        if c["ssh"]:
            lines += ["#", "stelnet server enable", "ssh server enable"]
        if c["ntp"]:
            lines += ["#", "ntp-service unicast-server " + c["ntp"]]
        if c["snmp"]:
            lines += ["#", "snmp-agent community read " + c["snmp"]]
        for r in c["routes"]:
            lines.append("ip route-static " + r + " 0.0.0.0")
        if c["raw_extra"]:
            lines.append(c["raw_extra"])
        lines.append("#")
        lines.append("return")
        return "\n".join(lines)

    def _result(self, command: str, output: str, elapsed: float, error: str = "") -> CmdResult:
        # 同步辅助方法，不能 await _log；日志已由 run() 的调用方按需记录
        return CmdResult(command, output, not error, error, elapsed)

    async def get_config(self) -> str:
        r = await self.run("display current-configuration")
        return r.output

    async def save_config(self) -> bool:
        r = await self.run(self.profile.save_cmd)
        if "Are you sure" in r.output:
            await self.run("y")
        return True

    async def close(self) -> None:
        self.connected = False
        await self._log("info", "[MOCK] 连接已断开")
