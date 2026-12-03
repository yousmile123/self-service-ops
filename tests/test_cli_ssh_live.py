"""本地假 SSH 服务器，实测交互式登录链路（不依赖真机）。

独立运行：.venv/Scripts/python.exe tests/test_cli_ssh_live.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import asyncssh

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

from app.drivers.cli_ssh import CliSshDriver  # noqa: E402

passed = 0
logs: list[tuple[str, str]] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    global passed
    if cond:
        passed += 1
        print(f"  OK  {label}")
    else:
        raise AssertionError(f"FAILED {label} {detail}")


async def handle_process(process: asyncssh.SSHServerProcess) -> None:
    """模拟 VRP 交互 shell：提示符、分页关闭、确认提示。"""
    process.stdout.write("Welcome\r\n<FAKE>\r\n")
    while True:
        line = await process.stdin.readline()
        if not line:
            break
        cmd = line.strip()
        if not cmd:
            process.stdout.write("<FAKE>\r\n")
            continue
        if cmd.startswith("screen-length"):
            process.stdout.write("<FAKE>\r\n")
        elif cmd == "display version":
            process.stdout.write("Huawei Versatile Routing Platform Software\r\n<FAKE>\r\n")
        elif cmd == "display current-configuration":
            process.stdout.write("sysname FAKE-SW\r\ninterface Vlanif1\r\n ip address 10.0.0.1 255.255.255.0\r\n<FAKE>\r\n")
        elif cmd == "save":
            process.stdout.write("Are you sure to continue?[Y/N]:")
        elif cmd in ("y", "n"):
            process.stdout.write("Saving the configuration...\r\n<FAKE>\r\n")
        else:
            process.stdout.write(f"{cmd}\r\n<FAKE>\r\n")
    process.exit(0)


async def on_log(direction: str, content: str) -> None:
    logs.append((direction, content))


class FakeSSHServer(asyncssh.SSHServer):
    def password_auth_supported(self) -> bool:
        return True

    async def validate_password(self, username: str, password: str) -> bool:
        return password == "right"


async def main() -> None:
    global passed
    key = asyncssh.generate_private_key("ssh-ed25519")
    listener = await asyncssh.listen(
        "127.0.0.1", 0, server_host_keys=[key],
        server_factory=FakeSSHServer,
        process_factory=handle_process,
    )
    port = listener.get_port()
    try:
        # 正确密码：完整交互链路
        driver = CliSshDriver("huawei", on_log=on_log)
        ok = await driver.connect("127.0.0.1", "admin", "right", port, timeout=10)
        check("交互式 SSH 登录成功", ok, driver.last_error)

        r = await driver.run("display version")
        check("命令执行拿到提示符前回显", r.ok and "Versatile" in r.output, r.output)

        sent = [c for d, c in logs if d == "send"]
        check("登录后自动关闭分页", "screen-length 0 temporary" in sent, str(sent[:5]))

        r2 = await asyncio.wait_for(driver.run("save"), 10)
        sent = [c for d, c in logs if d == "send"]
        check("确认提示自动应答 y", r2.ok and "y" in sent, str(sent))

        cfg = await asyncio.wait_for(driver.get_config(), 20)
        check("拉全量配置", "sysname FAKE-SW" in cfg, cfg[:200])
        await driver.close()
        check("关闭后状态复位", driver.connected is False)

        # 错误密码：具体错误信息透传
        logs.clear()
        bad = CliSshDriver("huawei", on_log=on_log)
        ok2 = await bad.connect("127.0.0.1", "admin", "wrong", port, timeout=10)
        check("错误密码登录失败", ok2 is False)
        check("失败原因透传", "认证失败" in bad.last_error, bad.last_error)
        await bad.close()
    finally:
        listener.close()
        await listener.wait_closed()

    print(f"\n全部通过：{passed} 项")


if __name__ == "__main__":
    asyncio.run(main())
