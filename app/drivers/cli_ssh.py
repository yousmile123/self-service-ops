"""真实 SSH CLI 驱动：交互式 shell 登录华为 / H3C。

登录链路（重构后）：
  1. asyncssh 建立传输层连接（按凭证端口/超时）
  2. invoke_shell 进入交互会话，而不是 exec 单命令
  3. 读初始 banner，等待厂商提示符（<HOST> / [HOST]）
  4. 关闭分页（华为 screen-length 0 temporary / H3C screen-length disable）
  5. 可选提权：华为 super / H3C enable，密码只写不回显日志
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
# 设备侧失败特征。缺一条就会被当成成功，尤其是只读账号的
# "Permission denied."——命令一条没进去，平台却报下发成功。
ERROR_MARKERS = (
    "Error:", "Error :", "Unrecognized command", "Wrong parameter", "Invalid input",
    "Permission denied", "Incomplete command", "Ambiguous command",
    "Too many parameters", "Not enough parameters", "Invalid parameter",
    "command not found", "Cannot find",
)
MORE_MARKERS = ("-- More --", "---- More ----", "--more--")


def device_error_reason(text: str) -> str:
    """把设备回显收敛成一句人能看懂的错误原因。

    以前统一返回「设备返回错误」，用户拿着这句话既不知道是语法错、
    权限不足还是命令不存在，只能猜。这里优先识别权限，其次取设备
    自己给出的 `% ...` 报错行原样透传。
    """
    body = text or ""
    if re.search(r"(?i)permission denied", body):
        return ("设备账号权限不足（Permission denied）：当前登录账号不能执行配置命令，"
                "请改用 network-admin 角色的账号，或为该账号配置提权密码")
    for line in body.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("%") and len(s) <= 200:
            return s
    for line in body.splitlines():
        s = line.strip()
        if any(m in s for m in ERROR_MARKERS) and len(s) <= 200:
            return s
    return "设备返回错误"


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
        # H3C Comware（如 HCL 模拟器）只支持 exec 通道，不支持交互式 shell；
        # 连接时若 shell 被设备立即关闭，自动回退到 exec 模式（每条命令独立连接）。
        self._exec_mode = False
        self._port = 22
        self._user = ""
        self._password = ""

    # ---------- 连接与登录 ----------
    async def connect(self, host: str, username: str, password: str, port: int = 22, **kw) -> bool:
        self.last_error = ""
        self._host = host
        self._port = port
        self._user = username
        self._password = password
        self._exec_mode = False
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
            # 交互式 shell 必须请求 PTY：H3C Comware（HCL 模拟器）在无 PTY 时
            # 会立即关闭 channel，导致误判为"不支持 shell"。带 term_type 后正常。
            # 若设备确实不支持 shell（极少数），再回退到 exec 独立连接模式。
            self._exec_mode = False
            try:
                self.writer, self.stdout, self.stderr = await asyncio.wait_for(
                    self.conn.open_session(term_type="xterm", encoding=None), timeout,
                )
                self.connected = True
                banner, _ = await self._read(timeout)
                await self._log("recv", banner[-3000:])
            except (asyncssh.Error, ConnectionError, BrokenPipeError, asyncio.TimeoutError) as shell_exc:
                await self._log("info", f"交互 shell 不可用（{type(shell_exc).__name__}），回退 exec 模式")
                # 彻底关闭废弃的 shell channel，否则 H3C 设备 channel 槽位被占，exec 会 ChannelOpenError
                for stream in (self.writer, self.stdout, self.stderr):
                    if stream is not None:
                        try:
                            stream.close()
                        except Exception:
                            pass
                self.writer = self.stdout = self.stderr = None
                await asyncio.sleep(0.3)  # 等设备释放 channel
                self._exec_mode = True
                self.connected = True
                # exec 模式探测：用短命令（| include 过滤避免分页），独立连接稳定
                probe = await self._run_exec(
                    "display current-configuration | include sysname", timeout=timeout,
                )
                if not (probe.output or "").strip():
                    self.last_error = f"SSH 已认证但设备不响应命令：{probe.error or '无回显'}"
                    log.warning(f"{self.last_error} @ {host}")
                    await self.close()
                    return False

            if not self._exec_mode:
                # 关闭分页：否则拉全量配置会卡在 More（exec 模式每条命令独立，无需）
                await self.run(self.profile.disable_pager_cmd, timeout=timeout)
                # 提权：华为 super / H3C enable（exec 模式权限由账号决定，跳过）
                if self._enable_password:
                    await self._try_enable(timeout)
            await self._log("info", f"SSH 会话已建立 {host}:{port}（用户 {username}，模式={'exec' if self._exec_mode else 'shell'}）")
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
        # 华为 VRP 和 H3C Comware 的提权命令都是 super（enable 是 Cisco 写法）。
        # 旧代码给 H3C 发 enable，设备必然回 Unrecognized，等于从来没提权成功过，
        # 只读账号（network-operator）下发时就会整片 Permission denied。
        # 这里先 super，设备不认识再退 enable，兼容个别改过的固件。
        for cmd in ("super", "enable"):
            await self._log("send", cmd)
            self.writer.write((cmd + "\n").encode("utf-8"))
            out, _ = await self._read(timeout, stop_on_confirm=False)
            if re.search(r"(?i)(password|口令)", out):
                # 密码只写不记录，避免泄露到作业日志
                self.writer.write((self._enable_password + "\n").encode("utf-8"))
                out2, _ = await self._read(timeout, stop_on_confirm=False)
                if re.search(r"(?i)(permission denied|unrecognized|wrong parameter|invalid input)", out2):
                    await self._log("info", "提权密码被拒绝，继续使用当前权限")
                else:
                    await self._log("info", "特权密码已提交，已提升权限")
                return
            if any(m in out for m in ERROR_MARKERS) or "Unrecognized" in out:
                continue  # 该设备不认这条提权命令，换下一条
            if not out.strip():
                return
        await self._log("info", "设备不支持 super/enable 提权，继续使用当前权限")

    # ---------- 读写与提示符 ----------
    def _adapt_command(self, command: str) -> str:
        """按厂商适配命令写法。

        H3C 的裸 `save` 会连续追问「是否保存」和「文件名」两步，模板里只写
        一行 save 时，交互会停在文件名提示上直到超时（现场表现就是
        「配置都下发成功了，最后 save 超时」）。`save force` 等价且无交互，
        所以模板保持一行 save，由驱动换成厂商推荐写法。
        """
        c = (command or "").strip()
        if self.vendor == "h3c" and re.fullmatch(r"(?i)save", c):
            return self.profile.save_cmd
        return command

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

            # 提示符判定看最后一个非空行：设备/PTY 常在提示符后补 \r\n，
            # 直接取 lines[-1] 会拿到空串，导致"设备明明回了却不认提示符"。
            lines = buf.splitlines()
            idx = len(lines) - 1
            while idx >= 0 and not lines[idx].strip():
                idx -= 1
            tail = lines[idx].strip() if idx >= 0 else ""
            if stop_on_confirm:
                for q, ans in self.profile.confirm_map.items():
                    if q in buf:
                        return buf, ans
            if PROMPT_TAIL.search(tail):
                self.last_prompt = tail  # 记住提示符：设备未配 sysname 时用它兜底设备名
                out = "\n".join(lines[:idx])
                return out, ""
            # 若确认提示出现在输出中间但末行是对话文本，继续读，避免误判

    # ---------- exec 模式（H3C Comware / 不支持 shell 的设备） ----------
    async def _new_exec_conn(self, timeout: int) -> asyncssh.SSHClientConnection:
        """exec 模式每条命令新建 SSH 连接。

        HCL/H3C Comware 的 SSH exec 通道复用有缓冲串扰（命令回显拼接错乱），
        且并发 channel 限制导致第二条命令 ChannelOpenError。每条命令独立连接
        是唯一稳定方案；模拟器环境连接开销可忽略。
        """
        return await asyncio.wait_for(
            asyncssh.connect(
                self._host, port=self._port, username=self._user, password=self._password,
                known_hosts=None, client_keys=[], encoding=None, connect_timeout=timeout,
            ), timeout,
        )

    async def _run_exec(self, command: str, timeout: int | None = None) -> CmdResult:
        """用独立 SSH 连接执行单条命令，避免 H3C exec 通道复用串扰。"""
        t0 = time.time()
        if not self.connected:
            return CmdResult(command, "", False, "SSH 会话未建立", 0.0)
        await self._log("send", command)
        timeout = timeout or settings.DEVICE_CMD_TIMEOUT
        conn = None
        try:
            conn = await self._new_exec_conn(timeout)
            result = await asyncio.wait_for(conn.run(command), timeout)
            out = self._decode(result.stdout or b"")
            err = self._decode(result.stderr or b"")
            text = out + ("\n" + err if err else "")
            ok = (result.exit_status == 0) and not any(m in text for m in ERROR_MARKERS)
            await self._log("recv", text[-6000:])
            return CmdResult(command, text, ok, "" if ok else device_error_reason(text), time.time() - t0)
        except asyncio.TimeoutError:
            return CmdResult(command, "", False, f"命令超时：{command}", time.time() - t0)
        except Exception as e:
            return CmdResult(command, "", False, f"{type(e).__name__}: {e}", time.time() - t0)
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    # ---------- 六方法 ----------
    async def run(self, command: str, timeout: int | None = None, raw: bool = False) -> CmdResult:
        command = self._adapt_command(command)
        if self._exec_mode:
            return await self._run_exec(command, timeout)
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
            return CmdResult(command, out, ok, "" if ok else device_error_reason(out), time.time() - t0)
        except asyncio.TimeoutError:
            return CmdResult(command, "", False, f"命令超时：{command}", time.time() - t0)
        except Exception as e:
            return CmdResult(command, "", False, f"{type(e).__name__}: {e}", time.time() - t0)

    async def run_many(self, commands: list[str]) -> list["CmdResult"]:
        """连续执行多条命令。

        保存类命令（save / write）要写 flash，真机常常 10 秒以上，
        默认超时会导致「配置已经进去了，只在最后一步 save 报超时」的假失败，
        所以单独放宽到 3 倍。
        """
        results: list[CmdResult] = []
        for cmd in commands:
            timeout = None
            if re.match(r"(?i)^\s*(save|write)\b", cmd or ""):
                timeout = settings.DEVICE_CMD_TIMEOUT * 3
            results.append(await self.run(cmd, timeout=timeout))
        return results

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
