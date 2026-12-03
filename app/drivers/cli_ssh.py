"""真实 SSH CLI 驱动：交互式 shell 登录华为 VRP / 华三 Comware。

登录链路（重构后）：
  1. asyncssh 建立传输层连接（按凭证端口/超时）
  2. invoke_shell 进入交互会话，而不是 exec 单命令
  3. 读初始 banner，等待厂商提示符（<HOST> / [HOST]）
  4. 关闭分页（华为 screen-length 0 temporary / 华三 screen-length disable）
  5. 可选提权：华为 super / 华三 enable，密码只写不回显日志
  6. 每条命令等待提示符结束，识别 [Y/N] 确认并自动应答
  7. 超时分层：连接超时 / 单命令超时 / 拉配置放宽 3 倍
  8. 编码 UTF-8 失败回退 GBK
  9. last_error 保留具体失败原因，供作业与试连接口透传
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import Callable

import asyncssh

from app.config import settings
from app.common.logger import log
from app.drivers.base import BaseDriver, CmdResult

# 提示符：<HUAWEI> / [HUAWEI] / H3C-01# / SW>
PROMPT_TAIL = re.compile(r"(?:<[^>#\r\n]{1,64}>|\[[^\]\r\n]{1,64}\]|[A-Za-z0-9_.\-]{1,64}[>#])\s*$")
ERROR_MARKERS = ("Error:", "Error :", "Unrecognized command", "Wrong parameter", "Invalid input")
MORE_MARKERS = ("-- More --", "---- More ----", "--more--")


class CliSshDriver(BaseDriver):
    def __init__(self, vendor: str = "huawei", on_log: Callable | None = None):
        super().__init__(vendor, on_log)
        self.conn: asyncssh.SSHClientConnection | None = None
        self.writer: asyncssh.SSHWriter | None = None
        self.stdout: asyncssh.SSHReader | None = None
        self.stderr: asyncssh.SSHReader | None = None
        self.last_error = ""
        self._enable_password = ""
        self._host = ""

    # ---------- 连接与登录 ----------
    async def connect(self, host: str, username: str, password: str, port: int = 22, **kw) -> bool:
        self.last_error = ""
        self._host = host
        timeout = int(kw.get("timeout") or settings.DEVICE_CONNECT_TIMEOUT)
        self._enable_password = str(kw.get("enable_password") or "")
        try:
            self.conn = await asyncio.wait_for(
                asyncssh.connect(
                    host, port=port, username=username, password=password,
                    known_hosts=None, client_keys=[], encoding=None,
                    connect_timeout=timeout,
                ),
                timeout=timeout,
            )
            # open_session 不传 command 即为交互式 shell；encoding=None 拿 bytes 自行处理 GBK 回退
            self.writer, self.stdout, self.stderr = await asyncio.wait_for(
                self.conn.open_session(encoding=None), timeout,
            )
            self.connected = True

            # 初始 banner + 提示符
            banner, _ = await self._read(timeout)
            await self._log("recv", banner[-3000:])

            # 关闭分页：否则拉全量配置会卡在 More
            await self.run(self.profile.disable_pager_cmd, timeout=timeout)

            # 提权：华为 super / 华三 enable
            if self._enable_password:
                await self._try_enable(timeout)

            await self._log("info", f"SSH 交互会话已建立 {host}:{port}（用户 {username}）")
            return True
        except asyncio.TimeoutError:
            self.last_error = f"SSH 登录超时（{timeout}s）：{host}:{port}"
            log.warning(self.last_error)
        except asyncssh.PermissionDenied:
            self.last_error = f"SSH 认证失败：用户名或密码错误（用户 {username}）"
            log.warning(f"{self.last_error} @ {host}")
        except asyncssh.Error as e:
            self.last_error = f"SSH 连接失败：{type(e).__name__}: {e}"
            log.warning(f"{self.last_error} @ {host}")
        except Exception as e:
            self.last_error = f"SSH 登录异常：{type(e).__name__}: {e}"
            log.warning(f"{self.last_error} @ {host}")
        await self.close()
        return False

    async def _try_enable(self, timeout: int) -> None:
        cmd = "super" if self.vendor == "huawei" else "enable"
        await self._log("send", cmd)
        self.writer.write((cmd + "\n").encode("utf-8"))
        out, _ = await self._read(timeout, stop_on_confirm=False)
        if re.search(r"(?i)(password|口令)", out):
            # 密码只写不记录，避免泄露到作业日志
            self.writer.write((self._enable_password + "\n").encode("utf-8"))
            await self._read(timeout, stop_on_confirm=False)
            await self._log("info", "特权密码已提交")
        elif any(m in out for m in ERROR_MARKERS):
            await self._log("info", f"设备不支持 {cmd} 提权，继续使用当前权限")

    # ---------- 读写与提示符 ----------
    @staticmethod
    def _decode(data: bytes | str) -> str:
        if isinstance(data, str):
            return data
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return data.decode("gbk", errors="replace")

    async def _read(self, timeout: int | None = None,
                    stop_on_confirm: bool = True) -> tuple[str, str]:
        """读到提示符结束；返回 (输出, 需要应答的确认词)。

        确认提示不视为命令结束，交由 run() 自动应答后继续读。
        """
        deadline = time.monotonic() + (timeout or settings.DEVICE_CMD_TIMEOUT)
        buf = ""
        while True:
            remain = deadline - time.monotonic()
            if remain <= 0:
                raise asyncio.TimeoutError("等待设备提示符超时")
            chunk = await asyncio.wait_for(self.stdout.read(65536), remain)
            if not chunk:
                raise ConnectionError("SSH 会话已关闭")
            buf += self._decode(chunk)

            # 分页：自动发空格继续
            if any(m in buf for m in MORE_MARKERS):
                self.writer.write(b" ")
                buf = re.sub(r"-{2,}\s*More\s*-{2,}", "", buf, flags=re.I)
                continue

            lines = buf.splitlines()
            tail = lines[-1].strip() if lines else ""
            if stop_on_confirm:
                for q, ans in self.profile.confirm_map.items():
                    if q in buf:
                        return buf, ans
            if PROMPT_TAIL.search(tail):
                out = "\n".join(lines[:-1])
                return out, ""
            # 若确认提示出现在输出中间但末行是对话文本，继续读，避免误判

    # ---------- 六方法 ----------
    async def run(self, command: str, timeout: int | None = None, raw: bool = False) -> CmdResult:
        t0 = time.time()
        if not self.writer or not self.connected:
            return CmdResult(command, "", False, "SSH 会话未建立", 0.0)
        await self._log("send", command)
        try:
            self.writer.write((command + "\n").encode("utf-8"))
            out, answer = await self._read(timeout)
            # 确认自动应答（最多 3 轮，防止死循环）
            for _ in range(3):
                if not answer:
                    break
                await self._log("send", answer)
                self.writer.write((answer + "\n").encode("utf-8"))
                nxt, answer = await self._read(timeout)
                out += "\n" + nxt
            await self._log("recv", out[-6000:])
            ok = not any(m in out for m in ERROR_MARKERS)
            return CmdResult(command, out, ok, "" if ok else "设备返回错误", time.time() - t0)
        except asyncio.TimeoutError:
            return CmdResult(command, "", False, f"命令超时：{command}", time.time() - t0)
        except Exception as e:
            return CmdResult(command, "", False, f"{type(e).__name__}: {e}", time.time() - t0)

    async def get_config(self) -> str:
        # 全量配置可能很大，放宽到 3 倍命令超时
        timeout = settings.DEVICE_CMD_TIMEOUT * 3
        cmd = "display current-configuration"
        r = await self.run(cmd, timeout=timeout)
        return r.output

    async def save_config(self) -> bool:
        r = await self.run(self.profile.save_cmd)
        return r.ok

    async def close(self) -> None:
        if self.writer:
            try:
                self.writer.close()
            except Exception:
                pass
            self.writer = None
            self.stdout = None
            self.stderr = None
        if self.conn:
            try:
                self.conn.close()
                await self.conn.wait_closed()
            except Exception:
                pass
            self.conn = None
        self.connected = False


def make_driver(vendor: str, on_log: Callable | None) -> BaseDriver:
    """按配置选择驱动模式。"""
    if settings.DRIVER_MODE == "mock":
        from app.drivers.mock import MockDriver
        return MockDriver(vendor=vendor, on_log=on_log)
    return CliSshDriver(vendor=vendor, on_log=on_log)
