"""基线判定引擎：把一条规则作用到设备配置文本，输出四态中的合规两态。

特点：
- 一次拉全量配置，所有规则在本地判定，避免逐规则 SSH 往返（文档 3.5 性能要点）。
- 判定规则是数据而非代码：presence / absence / regex / version_min。
- 结果保留命中行与修复命令，前端可直接展示「现状 vs 期望 vs 整改动作」。
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Verdict:
    state: str  # pass / fail
    actual: str
    message: str
    raw: str = ""


_VERSION_RE = re.compile(r"\bV?(\d+)(?:R(\d+))?(?:C(\d+))?\b", re.I)


def _version_key(text: str) -> tuple[int, ...]:
    m = _VERSION_RE.search(text or "")
    if not m:
        return (0,)
    return tuple(int(g or 0) for g in m.groups())


def evaluate(rule, config: str) -> Verdict:
    """按规则类型判定单条规则。"""
    expect = (rule.expect or "").strip()
    check = (rule.check_type or "presence").lower()
    text = config or ""
    lines = [ln.rstrip() for ln in text.splitlines()]

    if check == "presence":
        hit = [ln for ln in lines if expect and expect.lower() in ln.lower()]
        return Verdict(
            "pass" if hit else "fail",
            (hit[0].strip()[:200] if hit else "未找到"),
            f"期望配置包含「{expect}」，{'已找到' if hit else '未找到'}",
            "\n".join(hit[:3])[:2000],
        )

    if check == "absence":
        hit = [ln for ln in lines if expect and expect.lower() in ln.lower()]
        return Verdict(
            "fail" if hit else "pass",
            (hit[0].strip()[:200] if hit else "未发现禁用项"),
            f"期望配置不包含「{expect}」，{'发现违规配置' if hit else '未发现'}",
            "\n".join(hit[:3])[:2000],
        )

    if check == "regex":
        try:
            m = re.search(expect, text, re.I | re.M)
        except re.error as e:
            return Verdict("fail", "规则表达式错误", f"正则无效: {e}")
        return Verdict(
            "pass" if m else "fail",
            (m.group(0).strip()[:200] if m else "未匹配"),
            f"正则匹配「{expect}」，{'命中' if m else '未命中'}",
            (m.group(0)[:2000] if m else ""),
        )

    if check == "version_min":
        m = re.search(r"\bV?\d+R\d+\b", text, re.I)
        if not m:
            return Verdict("fail", "未采集到版本", "运行配置中未找到版本号，无法判定")
        actual_key = _version_key(m.group(0))
        want_key = _version_key(expect)
        # 补齐位数再比较，例如 (500,5) vs (500,5,0)
        n = max(len(actual_key), len(want_key))
        a = actual_key + (0,) * (n - len(actual_key))
        w = want_key + (0,) * (n - len(want_key))
        passed = a >= w
        return Verdict(
            "pass" if passed else "fail",
            m.group(0),
            f"实测版本 {m.group(0)}，最低要求 {expect}",
            m.group(0),
        )

    return Verdict("fail", "未知判定类型", f"不支持的 check_type: {check}")
