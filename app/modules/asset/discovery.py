"""设备纳管后自动采集：SSH 登录执行 display version，解析设备真实名称/型号/版本/序列号并回写。

设计要点：
- 设备名称、型号、版本、序列号都是机器才能确认的信息：台账里填的名称只是占位，
  纳管采集成功后统一同步为设备真实的 sysname/hostname（避免导入时乱填名称）。
- 采集失败不影响设备台账本身，仅记录到 note，可重试。
- 华为 VRP / 华三 Comware 回显格式不同，解析规则按厂商分别适配。
"""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime

from app.common.crypto import decrypt
from app.common.db import db_session
from app.config import settings
from app.drivers.cli_ssh import make_driver
from app.modules.asset.models import Device, DiscoveryRecord
from app.modules.cred.models import Credential

# 连接状态：online=采集成功 / error=已连通但采集失败 / offline=连不上 / unknown=从未检测
STATUS_OK = "online"
STATUS_ERROR = "error"
STATUS_OFFLINE = "offline"
STATUS_UNKNOWN = "unknown"
# 连接失败原因最长存 1000 字，避免把整屏回显塞进台账
MAX_ERROR_LEN = 1000


# ---------------- 回显解析 ----------------

def parse_version_output(output: str, vendor: str = "") -> dict[str, str]:
    """从 display version 回显中提取设备名/型号/版本/序列号。提取不到返回空串。"""
    result = {"hostname": "", "model": "", "version": "", "serial": ""}
    if not output:
        return result

    # 设备真实名称：华为/H3C 常见 "sysname XXX"、"hostname XXX"、"Device Name : XXX"
    # 放在最前，避免后面的型号正则把主机名里的字母数字误判为型号
    m = re.search(r"^\s*(?:sysname|hostname)\s+([A-Za-z0-9][A-Za-z0-9_.\-]{0,63})\s*$", output, re.I | re.M)
    if not m:
        m = re.search(r"(?:Device\s*Name|System\s*Name|Host\s*Name)\s*[:=]\s*([A-Za-z0-9][A-Za-z0-9_.\-]{0,63})", output, re.I)
    if m:
        name = m.group(1).strip()
        # 排除明显不是设备名的占位符
        if name.lower() not in ("none", "n/a", "unknown", "localhost"):
            result["hostname"] = name

    # 华为 VRP 典型回显：
    #   VRP (R) software, Version 5.170 (S5720 V500R005C00SPC200)
    #   HUAWEI S5720-36C-EI ...
    m = re.search(r"Version\s+([\d.]+)\s*\(([^)]*)\)", output, re.I)
    if m:
        result["version"] = m.group(1).strip()
        detail = m.group(2).strip()
        # 括号内常含型号，如 "S5720 V500R005C00SPC200"
        mm = re.search(r"\b([A-Z]{1,6}\d{3,5}[A-Z0-9-]*)\b", detail)
        if mm:
            result["model"] = mm.group(1).strip()
    if not result["version"]:
        # 版本号必须含数字，避免把回显命令 "include version" 里的 version 词误判为版本
        m = re.search(r"\bVersion\s+((?=[\d.]+)[\w.]+)", output, re.I)
        if m:
            result["version"] = m.group(1).strip()
    if not result["version"]:
        # 纯配置行 "version 7.1.070, Alpha 7170"（H3C）
        m = re.search(r"^\s*version\s+([\d][\w.]*)", output, re.I | re.M)
        if m:
            result["version"] = m.group(1).strip()
    # 型号：优先匹配 S 系列 / CE 系列 / USG 等常见命名
    if not result["model"]:
        # 剔除 sysname/hostname 行，避免设备名被误判为型号
        body_lines = [ln for ln in output.splitlines()
                      if not re.match(r"\s*(sysname|hostname)\b", ln, re.I)]
        body = "\n".join(body_lines)
        # 完整型号优先（带后缀的，如 S5720-36C-EI），取最长匹配
        candidates = re.findall(r"\b((?:S|CE|USG|AR|NE|LS|MS)[A-Z0-9-]{3,24})\b", body)
        if candidates:
            result["model"] = max(candidates, key=len).strip()
    # 序列号 / ESN：各厂商回显字段名差异很大，逐种形态尝试
    #   H3C  display device manuinfo -> DEVICE_SERIAL_NUMBER:DPPMWWB76
    #   华为 display esn             -> Chassis number : 2102352xxx
    #   通用 display version         -> Serial Number : xxx
    # 必须有冒号/等号分隔，避免把正文里的 "SN" 单词误当字段名。
    for pat in (
        r"DEVICE[_\s]?SERIAL[_\s]?NUMBER\s*[:：=]\s*([A-Z0-9][A-Z0-9-]{5,31})",
        r"SERIAL[_\s]?NUMBER\s*[:：=]\s*([A-Z0-9][A-Z0-9-]{5,31})",
        r"\bESN\s*[:：=]\s*([A-Z0-9][A-Z0-9-]{5,31})",
        r"Chassis\s*(?:serial\s*)?number\s*[:：=]\s*([A-Z0-9][A-Z0-9-]{5,31})",
        r"\bSN\s*[:：=]\s*([A-Z0-9][A-Z0-9-]{5,31})",
    ):
        m = re.search(pat, output, re.I)
        if m:
            cand = m.group(1).strip()
            # DEVICE_NAME:Simware 这类占位值不是序列号
            if cand.upper() not in ("SIMMARE", "SIMWARE", "NONE", "UNKNOWN", "DEFAULT"):
                result["serial"] = cand
                break

    # 华三 Comware 典型回显：
    #   Comware Software, Version 7.1.070, Release 6127P04
    #   H3C S6520-30C-EI-48S-AC
    if vendor == "h3c" or "comware" in output.lower():
        if not result["version"]:
            m = re.search(r"Version\s+([\d.]+)", output, re.I)
            if m:
                result["version"] = m.group(1).strip()
        if not result["model"]:
            m = re.search(r"\b((?:S|MSR|SR|LS|WX|SecPath)[A-Z0-9-]{3,20})\b", output)
            if m:
                result["model"] = m.group(1).strip()
    return result


# ---------------- 厂商识别 ----------------

def detect_vendor(output: str, fallback: str = "") -> str:
    """按设备回显判断真实厂商。

    台账里的厂商是人工填的，填错时会导致命令集/解析规则全错（例如把 H3C 当华为，
    `display current-configuration | include version` 采不到版本）。采集时以设备回显为准。
    """
    t = (output or "").lower()
    if not t:
        return fallback
    if "h3c comware" in t or "comware software" in t or "new h3c" in t:
        return "h3c"
    if ("huawei versatile routing platform" in t or "vrp (r) software" in t
            or "huawei technologies" in t):
        return "huawei"
    return fallback


def name_from_prompt(prompt: str) -> str:
    """从登录后的设备提示符提取设备名。

    设备没配 sysname 时，配置里没有 sysname 行，但提示符仍是它实际用的名字。
    只接受用户视图 `<name>`；配置视图 `[name]` 会被视图后缀污染（如 `[sw1-GE1/0/1]`），
    仅在明显不含视图后缀时才采用。
    """
    p = (prompt or "").strip()
    m = re.match(r"^<([A-Za-z0-9][A-Za-z0-9_.\-]{0,63})>$", p)
    if m:
        return m.group(1)
    m = re.match(r"^\[([A-Za-z0-9][A-Za-z0-9_.\-]{0,63})\]$", p)
    if m:
        name = m.group(1)
        # 排除带接口/视图特征的（GE/Vlanif/GigabitEthernet 等）
        if not re.search(r"(?i)(ge\d|gigabitethernet|vlanif|ethernet|serial\d|loopback|tunnel)", name):
            return name
    return ""


DEFAULT_DEVICE_NAMES = {
    "h3c", "huawei", "switch", "router", "quidway", "device", "localhost", "local",
    "fw", "usg", "new", "system", "default", "none", "name",
}


def is_default_name(name: str) -> bool:
    """判断是否出厂默认设备名（H3C / Huawei / Switch01 等）。

    这类名字没有辨识度：多台未配 sysname 的设备采集后会全部同名，
    比用户乱填的占位名更难分辨，因此不应用它覆盖台账。
    """
    n = (name or "").strip().lower()
    if not n:
        return True
    if n in DEFAULT_DEVICE_NAMES:
        return True
    # H3C-1 / switch01 / router_2 这类默认命名
    return bool(re.fullmatch(r"(h3c|huawei|switch|router|quidway|device)[-_]?\d*", n))


# ---------------- 连接状态写回 ----------------

def _write_status(device_id: int, status: str, error: str = "", info: dict | None = None,
                  vendor: str = "", write_info: bool = True) -> None:
    """把最近一次连接/采集结果写回台账（成功清空错误，失败保留原因+时间）。

    write_info=False 用于模拟驱动：此时回显是平台编的，写进台账会让用户
    把假设备名当成真实 sysname（"采集了但名字对不上"的老问题就源于此）。
    """
    with db_session() as db:
        d = db.query(Device).filter(Device.id == device_id, Device.deleted == False).first()
        if not d:
            return
        d.online = status
        d.last_check_at = datetime.now()
        d.last_error = (error or "")[:MAX_ERROR_LEN]
        if status == STATUS_OK and info and write_info:
            # 台账里的名称只是导入/添加时的占位，采集成功后同步为设备真实名称
            if info.get("hostname"):
                d.name = info["hostname"]
                d.name_source = "collected"
            if info.get("model"):
                d.model = info["model"]
            if info.get("version"):
                d.version = info["version"]
            if info.get("serial"):
                d.serial = info["serial"]
            # 厂商填错会让命令集与解析规则全错，采集时以设备回显为准纠正
            if vendor and vendor != d.vendor:
                d.vendor = vendor


def _load_credential(device_id: int) -> tuple[dict, str]:
    """读取设备与凭证信息；返回 (连接参数, 错误信息)。"""
    with db_session() as db:
        d = db.query(Device).filter(Device.id == device_id, Device.deleted == False).first()
        if not d:
            return {}, "设备不存在"
        if not d.credential_id:
            return {}, "设备未绑定 SSH 凭证，无法连接"
        cred = db.query(Credential).filter(Credential.id == d.credential_id).first()
        if not cred:
            return {}, "凭证不存在"
        try:
            password = decrypt(cred.password_enc, settings.MASTER_KEY)
            enable = decrypt(cred.enable_enc, settings.MASTER_KEY)
        except Exception as exc:
            return {}, f"凭证解密失败：{exc}"
        return {
            "host": d.mgmt_ip, "vendor": d.vendor, "username": cred.username,
            "password": password, "enable": enable,
            "port": cred.ssh_port, "timeout": cred.timeout, "retries": cred.retries,
        }, ""


def _is_connect_error(msg: str) -> bool:
    """连接层失败（超时/拒绝/认证）判为 offline，命令层失败判为 error。"""
    markers = ("超时", "拒绝", "认证失败", "无法连接", "会话已关闭", "timed out",
               "refused", "unreachable", "PermissionDenied", "连接失败")
    return any(m in msg for m in markers)


def _save_record(
    device_id: int, status: str, elapsed: float, parsed: dict,
    raw_output: str, error: str = "", trigger: str = "manual", operator: str = "",
    device_name: str = "",
) -> None:
    """保存一条采集记录（原始回显+解析结果），供平台查看与下载。

    device_name 传"采集前"的名称：记录里要能对照「采集前叫什么 → 采到什么」，
    否则改名后记录也变成新名，排查"名字对不上"时看不到任何线索。
    记录留存失败不影响采集主流程。
    """
    try:
        with db_session() as db:
            d = db.query(Device).filter(Device.id == device_id).first()
            rec = DiscoveryRecord(
                device_id=device_id,
                device_name=(device_name or (d.name if d else "")),
                mgmt_ip=(d.mgmt_ip if d else ""),
                vendor=(d.vendor if d else ""),
                status=status, elapsed=round(float(elapsed or 0), 2),
                trigger=trigger, operator=operator,
                parsed=parsed or {},
                raw_output=raw_output or "",
                error=(error or "")[:MAX_ERROR_LEN * 4],
            )
            db.add(rec)
            db.commit()
    except Exception:
        pass


def _merge_info(base: dict, extra: dict) -> dict:
    """把解析结果合并进 base：只用非空值覆盖，避免后一次解析把已拿到的字段冲掉。"""
    for k, v in (extra or {}).items():
        if v:
            base[k] = v
    return base


def _current_name(device_id: int) -> str:
    """采集前的台账名称，用于判断本次采集是否真的改名了。"""
    with db_session() as db:
        d = db.query(Device).filter(Device.id == device_id).first()
        return d.name if d else ""


def _fmt_raw(parts: list[tuple[str, str]]) -> str:
    """把「命令 + 回显」拼成可读、可直接下载的文本。"""
    chunks = []
    for cmd, out in parts:
        chunks.append(f"===== {cmd} =====")
        chunks.append((out or "").strip())
        chunks.append("")
    return "\n".join(chunks).strip() + "\n" if chunks else ""


# ---------------- 采集执行 ----------------

async def _collect_async(device_id: int, trigger: str = "manual", operator: str = "") -> dict:
    """异步采集单个设备：任何结果都写回连接状态，并留存一条采集记录。"""
    params, err = _load_credential(device_id)
    if err:
        _write_status(device_id, STATUS_ERROR, err)
        _save_record(device_id, STATUS_ERROR, 0.0, {}, "", err, trigger, operator)
        return {"ok": False, "status": STATUS_ERROR, "error": err}

    driver = make_driver(params["vendor"], None)
    started = time.monotonic()
    parts: list[tuple[str, str]] = []  # 命令 -> 原始回显，用于留存与下载
    try:
        connected = await driver.connect(
            params["host"], params["username"], params["password"], params["port"],
            timeout=params["timeout"], retries=params["retries"], enable_password=params["enable"],
        )
        if not connected:
            reason = getattr(driver, "last_error", "") or "SSH 连接失败"
            _write_status(device_id, STATUS_OFFLINE, reason)
            _save_record(device_id, STATUS_OFFLINE, time.monotonic() - started, {}, "", reason, trigger, operator)
            return {"ok": False, "status": STATUS_OFFLINE, "error": reason}

        info = {"hostname": "", "model": "", "version": "", "serial": ""}
        vendor = params["vendor"]
        timeout = params["timeout"]
        # 模拟驱动的回显是平台编的：可以演示流程，但绝不能写进台账，
        # 否则用户会看到"采集成功、名字却对不上"（DRIVER_MODE=mock 的老坑）。
        simulated = settings.DRIVER_MODE == "mock"

        # ---- 1. display version：主要信息源，同时用来识别真实厂商 ----
        ver_out = ""
        try:
            r = await driver.run("display version", timeout=timeout)
            ver_out = r.output or ""
            parts.append(("display version", ver_out))
        except Exception:
            pass
        detected = detect_vendor(ver_out)
        if detected:
            vendor = detected  # 台账厂商填错时，以设备回显为准纠正
            if detected != driver.vendor:
                # 后续命令的提示符/分页/保存差异都挂在 profile 上，识别后立即切换
                from app.drivers.base import get_vendor_profile
                driver.vendor = detected
                driver.profile = get_vendor_profile(detected)
        info = _merge_info(info, parse_version_output(ver_out, vendor))

        # display version 被分页截断或不支持时，用短命令补齐型号/版本
        for cmd, field in (
            ("display device", "model"),
            ("display version | include Release", "model"),
            ("display current-configuration | include version", "version"),
        ):
            if info[field]:
                continue
            try:
                r = await driver.run(cmd, timeout=timeout)
                parts.append((cmd, r.output or ""))
                got = parse_version_output(r.output or "", vendor).get(field, "")
                if got:
                    info[field] = got
            except Exception:
                continue

        # ---- 2. 设备名：配置里的 sysname 是最权威来源 ----
        if not info["hostname"]:
            for cmd in ("display current-configuration | include sysname",
                        "display current-configuration | include hostname"):
                try:
                    r = await driver.run(cmd, timeout=timeout)
                    parts.append((cmd, r.output or ""))
                    found = parse_version_output(r.output or "", vendor)["hostname"]
                    if found:
                        info["hostname"] = found
                        break
                except Exception:
                    continue

        # 设备没配 sysname（配置里没有 sysname 行）时，退回登录后的提示符 <sw1>：
        # 提示符就是设备实际在用的名字，比台账里人工填的占位名可靠。
        if not info["hostname"]:
            info["hostname"] = name_from_prompt(getattr(driver, "last_prompt", ""))

        # ---- 3. 序列号：不在配置文件里，各厂商命令不同 ----
        if not info["serial"]:
            serial_cmds = (("display device manuinfo",) if vendor == "h3c"
                           else ("display esn", "display device manuinfo"))
            for cmd in serial_cmds:
                try:
                    r = await driver.run(cmd, timeout=timeout)
                    parts.append((cmd, r.output or ""))
                    got = parse_version_output(r.output or "", vendor).get("serial", "")
                    if got:
                        info["serial"] = got
                        break
                except Exception:
                    continue

        # 出厂默认名没有辨识度：不覆盖台账（否则多台设备会全部同名，更难分辨）
        name_is_default = is_default_name(info["hostname"])
        if name_is_default:
            info["hostname"] = ""

        elapsed = round(time.monotonic() - started, 2)
        raw = _fmt_raw(parts)
        # 采集到任意有效信息才算成功（至少设备名/型号/版本之一）
        if not (info["hostname"] or info["model"] or info["version"]):
            reason = "SSH 已连接，但未从设备回显解析出设备名/型号/版本"
            _write_status(device_id, STATUS_ERROR, reason)
            _save_record(device_id, STATUS_ERROR, elapsed, info, raw, reason, trigger, operator)
            return {"ok": False, "status": STATUS_ERROR, "error": reason, "elapsed": elapsed}

        old_name = _current_name(device_id)
        _write_status(device_id, STATUS_OK, "", info, vendor=vendor, write_info=not simulated)
        _save_record(device_id, STATUS_OK, elapsed, info, raw, "", trigger, operator,
                     device_name=old_name)
        return {
            "ok": True, "status": STATUS_OK, "elapsed": elapsed, **info,
            "simulated": simulated,
            "vendor_detected": vendor,
            "old_name": old_name,
            "name_default": name_is_default,
            "name_changed": (not simulated and bool(info["hostname"])
                             and info["hostname"] != old_name),
            "note": "" if not simulated else "当前为模拟驱动（DRIVER_MODE=mock），"
                                            "设备名/型号/版本由平台模拟生成，未连接真实设备，不会写入台账",
        }
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}"
        status = STATUS_OFFLINE if _is_connect_error(reason) else STATUS_ERROR
        _write_status(device_id, status, reason)
        _save_record(device_id, status, time.monotonic() - started, {}, _fmt_raw(parts), reason, trigger, operator)
        return {"ok": False, "status": status, "error": reason}
    finally:
        try:
            await driver.close()
        except Exception:
            pass


async def _test_async(device_id: int, trigger: str = "test", operator: str = "") -> dict:
    """只测 SSH 是否可登录并能执行命令，不采集/不改名，同样写回状态并留存记录。"""
    params, err = _load_credential(device_id)
    if err:
        _write_status(device_id, STATUS_ERROR, err)
        _save_record(device_id, STATUS_ERROR, 0.0, {}, "", err, trigger, operator)
        return {"ok": False, "status": STATUS_ERROR, "error": err}

    driver = make_driver(params["vendor"], None)
    started = time.monotonic()
    try:
        connected = await driver.connect(
            params["host"], params["username"], params["password"], params["port"],
            timeout=params["timeout"], retries=params["retries"], enable_password=params["enable"],
        )
        if not connected:
            reason = getattr(driver, "last_error", "") or "SSH 连接失败"
            _write_status(device_id, STATUS_OFFLINE, reason)
            _save_record(device_id, STATUS_OFFLINE, time.monotonic() - started, {}, "", reason, trigger, operator)
            return {"ok": False, "status": STATUS_OFFLINE, "error": reason}
        # 跑一条只读命令确认设备响应。H3C 用 | include 短命令避免长输出卡分页；
        # 华为用 display version（shell 模式下无分页问题）。
        probe_cmd = ("display current-configuration | include sysname"
                     if params["vendor"] == "h3c" else "display version")
        r = await driver.run(probe_cmd, timeout=params["timeout"])
        elapsed = round(time.monotonic() - started, 2)
        raw = _fmt_raw([(probe_cmd, r.output or "")])
        if not (r.output or "").strip():
            reason = r.error or "设备未返回命令回显"
            _write_status(device_id, STATUS_ERROR, reason)
            _save_record(device_id, STATUS_ERROR, elapsed, {}, raw, reason, trigger, operator)
            return {"ok": False, "status": STATUS_ERROR, "error": reason, "elapsed": elapsed}
        preview = " | ".join(
            ln.strip() for ln in r.output.splitlines() if ln.strip()
        )[:300]
        _write_status(device_id, STATUS_OK, "")
        _save_record(device_id, STATUS_OK, elapsed, {}, raw, "", trigger, operator)
        return {"ok": True, "status": STATUS_OK, "elapsed": elapsed, "output": preview}
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}"
        status = STATUS_OFFLINE if _is_connect_error(reason) else STATUS_ERROR
        _write_status(device_id, status, reason)
        _save_record(device_id, status, time.monotonic() - started, {}, "", reason, trigger, operator)
        return {"ok": False, "status": status, "error": reason}
    finally:
        try:
            await driver.close()
        except Exception:
            pass


def collect_device(device_id: int, trigger: str = "manual", operator: str = "") -> dict:
    """同步入口：供同步 API 调用，在新事件循环里执行采集。"""
    try:
        return asyncio.run(_collect_async(device_id, trigger, operator))
    except RuntimeError:
        # 已在事件循环中（异步上下文），退回后台线程
        import threading
        box: dict = {}

        def runner():
            box.update(asyncio.run(_collect_async(device_id, trigger, operator)))

        t = threading.Thread(target=runner, daemon=True)
        t.start()
        t.join(timeout=20)
        return box or {"ok": False, "error": "采集超时"}


def test_connection(device_id: int, operator: str = "") -> dict:
    """同步入口：只测连接并写回状态，不改设备台账信息。"""
    try:
        return asyncio.run(_test_async(device_id, "test", operator))
    except RuntimeError:
        import threading
        box: dict = {}

        def runner():
            box.update(asyncio.run(_test_async(device_id, "test", operator)))

        t = threading.Thread(target=runner, daemon=True)
        t.start()
        t.join(timeout=20)
        return box or {"ok": False, "status": STATUS_OFFLINE, "error": "连接测试超时"}


def schedule_collect(device_ids: list[int]) -> None:
    """后台批量调度：用线程跑采集，不阻塞 API 响应。"""
    if not device_ids:
        return

    def runner():
        for did in device_ids:
            try:
                collect_device(did, trigger="batch")
            except Exception:
                pass

    import threading
    threading.Thread(target=runner, daemon=True, name="device-discovery").start()
