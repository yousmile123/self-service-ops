"""纯文本报表排版：中文按 2 个字符宽计算，保证等宽字体下表格能对齐。

Python 的 ``f"{s:<20}"`` 只按字符数补空格，一个汉字也当 1 个，
落到记事本/终端里整列就会歪。这里统一换成显示宽度。
"""
from __future__ import annotations

import unicodedata


def disp_width(text: str) -> int:
    """字符串的显示宽度（全角/宽字符计 2）。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def trunc(text: object, width: int) -> str:
    """按显示宽度截断，超出时以 … 收尾。"""
    s = "" if text is None else str(text)
    if disp_width(s) <= width:
        return s
    out, used = [], 0
    for ch in s:
        w = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if used + w > width - 1:
            break
        out.append(ch)
        used += w
    return "".join(out) + "…"


def pad(text: object, width: int) -> str:
    """按显示宽度右侧补空格（超宽则先截断）。"""
    s = trunc(text, width)
    return s + " " * max(0, width - disp_width(s))


def row(cells: list[object], widths: list[int]) -> str:
    """拼一行定宽表格。"""
    return "".join(pad(c, w) for c, w in zip(cells, widths))
