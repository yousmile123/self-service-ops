"""模板渲染引擎：Jinja2 + JSON Schema 校验 + 结构化动作（文档 3.3）。

渲染前必过 Schema（缺字段直接拒绝），渲染后做语法自检，再生成 diff。
"""
from __future__ import annotations

import re
from typing import Any

from jinja2 import Environment, StrictUndefined, TemplateError

from app.common.errors import VALIDATION, BizError

_env = Environment(undefined=StrictUndefined, keep_trailing_newline=True)


def validate_schema(schema: dict, variables: dict) -> list[str]:
    """轻量 JSON Schema 校验：必填、类型、枚举、正则、长度/范围。

    支持自定义字段属性：title / type / required / default / enum / pattern /
    minLength / maxLength / minimum / maximum。未知变量仍按旧行为放行，
    避免历史作业因为模板新增字段而全部失败。
    """
    errors: list[str] = []
    required = schema.get("required", [])
    props = schema.get("properties", {})
    for key in required:
        if key not in variables or variables[key] in (None, ""):
            errors.append(f"缺少必填变量: {key}")

    for key, val in variables.items():
        spec = props.get(key)
        if not spec:
            continue
        label = spec.get("title") or key
        typ = spec.get("type", "string")

        if typ == "integer":
            if isinstance(val, bool) or not str(val).lstrip("-").isdigit():
                errors.append(f"变量 {label} 应为整数")
        elif typ == "number":
            try:
                float(val)
            except (TypeError, ValueError):
                errors.append(f"变量 {label} 应为数字")
        elif typ == "boolean":
            if not isinstance(val, bool) and str(val).strip().lower() not in {
                "true", "false", "1", "0", "yes", "no", "on", "off"
            }:
                errors.append(f"变量 {label} 应为布尔值")
        elif typ == "string" and not isinstance(val, str):
            errors.append(f"变量 {label} 应为字符串")

        enum_values = spec.get("enum")
        if enum_values and str(val) not in [str(x) for x in enum_values]:
            errors.append(f"变量 {label} 只能是: {', '.join(str(x) for x in enum_values)}")

        pattern = spec.get("pattern")
        if pattern and val not in (None, ""):
            try:
                if not re.search(pattern, str(val)):
                    errors.append(f"变量 {label} 格式不符合要求（{pattern}）")
            except re.error:
                pass  # 前端编辑时提示正则错误，这里不因管理员配置错误阻断渲染

        if isinstance(val, str):
            if "minLength" in spec and len(val) < int(spec["minLength"]):
                errors.append(f"变量 {label} 长度不能少于 {spec['minLength']}")
            if "maxLength" in spec and len(val) > int(spec["maxLength"]):
                errors.append(f"变量 {label} 长度不能超过 {spec['maxLength']}")
        if typ in ("integer", "number") and val not in (None, ""):
            try:
                number = float(val)
                if "minimum" in spec and number < float(spec["minimum"]):
                    errors.append(f"变量 {label} 不能小于 {spec['minimum']}")
                if "maximum" in spec and number > float(spec["maximum"]):
                    errors.append(f"变量 {label} 不能大于 {spec['maximum']}")
            except (TypeError, ValueError):
                pass
    return errors


def render(body: str, variables: dict) -> list[str]:
    """渲染 Jinja2 模板，返回命令列表（去空行、去注释）。"""
    try:
        tmpl = _env.from_string(body)
        text = tmpl.render(**variables)
    except TemplateError as e:
        raise BizError(VALIDATION, f"模板渲染失败: {e}")
    cmds = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        cmds.append(line)
    return cmds


def syntax_check(commands: list[str]) -> list[str]:
    """渲染后语法自检：括号配对、危险命令检测。"""
    warnings: list[str] = []
    for cmd in commands:
        if cmd.count("(") != cmd.count(")"):
            warnings.append(f"括号不配对: {cmd}")
    return warnings


# 危险命令只收真正会打断业务/清空配置的动作。
# save / undo 属于常规变更与回滚动作，模板几乎每条都带，不能算"危险"，
# 否则每次下发都要用户勾一次授权，最后大家只会无脑勾选。
DANGER_PATTERNS = re.compile(
    r"\b(reboot|reset\s+(?:saved-configuration|current-configuration)|"
    r"delete|format|shutdown|factory-default|clear\s+configuration)\b", re.I
)


def is_danger(commands: list[str]) -> list[str]:
    """检测危险命令。"""
    return [c for c in commands if DANGER_PATTERNS.search(c)]


def make_rollback(commands: list[str], rollback_body: str, variables: dict) -> list[str]:
    """生成回滚命令：优先用模板的结构化回滚正文，否则按命令生成 undo。

    undo 不能无脑拼参数：`sysname SW-1` 的回滚是 `undo sysname`，
    拼成 `undo sysname SW-1` 设备会直接报错，整台设备回滚失败。
    """
    if rollback_body.strip():
        return render(rollback_body, variables)
    # 回滚时以"不带参数的 undo"为准的命令关键字
    no_arg = re.compile(r"^(sysname|hostname|stelnet server enable|telnet server enable|"
                        r"ssh server enable|snmp-agent|info-center enable)\b", re.I)
    skip = re.compile(r"^(return|quit|system-view|save|display|undo)\b", re.I)
    undos: list[str] = []
    for cmd in commands:
        c = cmd.strip()
        if not c or skip.match(c):
            continue
        if no_arg.match(c):
            keyword = re.match(r"^(sysname|hostname|stelnet server enable|telnet server enable|"
                               r"ssh server enable|snmp-agent|info-center enable)", c, re.I).group(1)
            undos.append("undo " + keyword)
            continue
        if re.match(r"(vlan|interface|ip route|ntp|snmp|aaa|acl|local-user)", c, re.I):
            undos.append("undo " + c)
    return undos


def unified_diff(old: str, new: str, name: str = "config") -> str:
    """生成统一 diff 文本，供预演展示。"""
    import difflib
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"{name}.old",
            tofile=f"{name}.new",
            n=2,
        )
    )
