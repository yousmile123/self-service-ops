"""演示模式覆盖率回归：所有内置模板/巡检脚本的命令，mock 都必须认识。

为什么需要这个测试：
    平台默认 DRIVER_MODE=mock，新用户第一次点"下发"用的就是 mock。
    mock 不认某条命令就会返回 "Unrecognized command"，作业直接失败——
    用户看到的是"平台坏了"，其实是模拟设备不认识这条命令。
    之前就出现过内置"开局"模板 8 条命令全红、10 个内置模板里 7 个跑不通。

以后新增内置模板/巡检脚本，如果用了新的命令族，这里会立刻报出来，
提示去 app/drivers/mock.py 的 _CFG_CMD_PATTERNS 补一条。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_mock_coverage.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["DRIVER_MODE"] = "mock"
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.drivers.mock import MockDriver  # noqa: E402
from app.modules.inspect.builtins import BUILTIN_SCRIPTS  # noqa: E402
from app.modules.template.builtins import BUILTIN_TEMPLATES  # noqa: E402
from app.modules.template.engine import render  # noqa: E402

failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"{'OK  ' if ok else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not ok:
        failures.append(f"{label}: {detail}")


def defaults(schema: dict | None) -> dict:
    """按 schema 的默认值/类型造一套变量，保证模板能渲染。"""
    out: dict = {}
    for k, v in ((schema or {}).get("properties") or {}).items():
        if "default" in v:
            out[k] = v["default"]
        elif v.get("enum"):
            out[k] = v["enum"][0]
        elif v.get("type") == "integer":
            out[k] = 10
        elif v.get("type") == "boolean":
            out[k] = True
        elif "server" in k or "ip" in k or "host" in k:
            out[k] = "10.0.0.1"
        elif "mask" in k:
            out[k] = "255.255.255.0"
        elif "vlan" in k:
            out[k] = 10
        else:
            out[k] = f"demo-{k}"
    return out


async def _run_cmds(cmds: list[str], host: str, vendor: str) -> list[tuple[str, str]]:
    d = MockDriver(vendor=vendor, host=host)
    await d.connect(host, "admin", "demo")
    bad: list[tuple[str, str]] = []
    for c in cmds:
        r = await d.run(c)
        if not r.ok:
            bad.append((c, (r.error or r.output or "")[:60]))
    return bad


async def main() -> int:
    # ---- 1. 内置配置模板：渲染后的每条命令 mock 都要能执行 ----
    total_tpl_cmds = 0
    tpl_bad = 0
    for idx, t in enumerate(BUILTIN_TEMPLATES):
        try:
            cmds = render(t["body"], defaults(t.get("schema")))
        except Exception as e:
            check(f"渲染模板「{t['name']}」", False, f"{type(e).__name__}: {e}")
            continue
        total_tpl_cmds += len(cmds)
        bad = await _run_cmds(cmds, f"10.99.0.{idx + 1}", t.get("vendor", "huawei"))
        if bad:
            tpl_bad += len(bad)
            check(f"模板「{t['name']}」命令可执行", False,
                  f"{len(bad)}/{len(cmds)} 条不认识，如 {bad[0][0]!r}")
    check("内置配置模板全部可在演示模式下执行", tpl_bad == 0,
          f"{len(BUILTIN_TEMPLATES)} 个模板 / {total_tpl_cmds} 条命令 / {tpl_bad} 条不认识")

    # ---- 2. 内置巡检脚本：采集命令同样要能跑 ----
    item_bad = 0
    total_item_cmds = 0
    for idx, it in enumerate(BUILTIN_SCRIPTS):
        cmds = it.get("cmds") or []
        total_item_cmds += len(cmds)
        bad = await _run_cmds(cmds, f"10.99.1.{idx + 1}", it.get("vendor") or "huawei")
        if bad:
            item_bad += len(bad)
            check(f"巡检脚本「{it['name']}」命令可执行", False,
                  f"{len(bad)} 条不认识，如 {bad[0][0]!r}")
    check("内置巡检脚本全部可在演示模式下执行", item_bad == 0,
          f"{len(BUILTIN_SCRIPTS)} 个脚本 / {total_item_cmds} 条命令 / {item_bad} 条不认识")

    # ---- 3. 反面验证：拼错的命令必须仍然报错，不能被白名单放过 ----
    d = MockDriver(vendor="huawei", host="10.99.2.1")
    await d.connect("10.99.2.1", "admin", "demo")
    typo = await d.run("sysnmae SW-TYPO")
    check("拼错的命令仍然报错（白名单没有过宽）", not typo.ok, typo.output[:60])

    print("\n" + "=" * 50)
    if failures:
        print(f"FAIL 共 {len(failures)} 项：")
        for f in failures:
            print("  -", f)
        print("\n提示：把缺的命令族补到 app/drivers/mock.py 的 _CFG_CMD_PATTERNS")
        return 1
    print("PASS 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
