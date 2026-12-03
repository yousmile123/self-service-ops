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


class MockDriver(BaseDriver):
    """内存模拟一台网络设备，配置状态在实例生命周期内保持。"""

    # 类级模拟配置库：按管理 IP 保存"设备当前配置"，让多次作业能看到真实 diff
    _device_state: dict[str, dict] = {}

    def __init__(self, vendor: str = "huawei", on_log: Callable | None = None, host: str = ""):
        super().__init__(vendor, on_log)
        self.host = host or "127.0.0.1"
        self._cfg = self._device_state.setdefault(
            self.host,
            {
                "hostname": "SW-ACCESS-01",
                "sysname": "SW-ACCESS-01",
                "vlans": ["1", "10"],
                "interfaces": ["GE0/0/1", "GE0/0/2", "Vlanif10"],
                "ssh": False,
                "ntp": "",
                "snmp": "",
                "routes": ["0.0.0.0/0"],
                "raw_extra": "",
            },
        )
        self._mode = "user"  # user / system
        self._pending_confirm: str | None = None

    async def connect(self, host: str, username: str, password: str, port: int = 22, **kw) -> bool:
        self.host = host
        self._cfg = self._device_state.setdefault(host, self._cfg)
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
            self._mode = "user"
            return self._result(command, f"<{self._cfg['hostname']}>", time.time() - t0)

        # 主机名 / sysname
        m = re.match(r"(?:sysname|hostname)\s+(\S+)", cmd)
        if m:
            self._cfg["hostname"] = m.group(1)
            self._cfg["sysname"] = m.group(1)
            return self._result(command, "", time.time() - t0)

        # VLAN
        m = re.match(r"vlan\s+(?:batch\s+)?(\d+)", cmd)
        if m and m.group(1) not in self._cfg["vlans"]:
            self._cfg["vlans"].append(m.group(1))
            return self._result(command, "", time.time() - t0)

        # 接口
        m = re.match(r"interface\s+(\S+)", cmd)
        if m:
            iface = m.group(1)
            if iface not in self._cfg["interfaces"]:
                self._cfg["interfaces"].append(iface)
            return self._result(command, f"[{self._cfg['hostname']}-{iface}]", time.time() - t0)

        # SSH / NTP / SNMP / 路由 等结构化配置
        if "stelnet server enable" in cmd or "ssh server enable" in cmd:
            self._cfg["ssh"] = True
            return self._result(command, "Info: Succeeded in starting the SSH server.", time.time() - t0)
        m = re.match(r"ntp-service?\s+(?:unicast\s+)?server\s+(\S+)", cmd)
        if m:
            self._cfg["ntp"] = m.group(1)
            return self._result(command, "", time.time() - t0)
        m = re.match(r"snmp-agent\s+community\s+\S+\s+(?:read|rw)\s*(\S*)", cmd)
        if m:
            self._cfg["snmp"] = m.group(1) or "public"
            return self._result(command, "", time.time() - t0)
        m = re.match(r"ip route-static\s+(\S+)", cmd)
        if m:
            self._cfg["routes"].append(m.group(1))
            return self._result(command, "", time.time() - t0)

        # 保存配置：模拟确认提示
        if cmd == self.profile.save_cmd or cmd.startswith("save"):
            self._pending_confirm = "Are you sure to continue?[Y/N]"
            return self._result(
                command,
                "Are you sure to continue?[Y/N]:",
                time.time() - t0,
            )

        # 拉配置
        if cmd in ("display current-configuration", "display current-config", "show running-config"):
            return self._result(command, self.render_config(), time.time() - t0)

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
        self._log("recv", output)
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
