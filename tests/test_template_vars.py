"""模板中心：自定义变量字段的创建、持久化、校验与预览闭环测试。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_template_vars.py

使用系统临时目录的独立数据库，不触碰 data/ops.db。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_template_vars_test.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "false"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.template.engine import validate_schema  # noqa: E402

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"{'OK  ' if condition else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not condition:
        failures.append(f"{label}: {detail}")


def main() -> int:
    custom_schema = {
        "type": "object",
        "required": ["site_id", "level"],
        "properties": {
            "site_id": {"type": "integer", "title": "站点编号", "minimum": 1},
            "level": {"type": "string", "title": "等级", "enum": ["A", "B"]},
            "enabled": {"type": "boolean", "title": "是否启用", "default": True},
            "name": {"type": "string", "title": "设备名", "pattern": "^[A-Z]+$", "minLength": 2},
        },
    }
    body = "system-view\nsysname {{ name }}\nvlan batch {{ site_id }}\n# {{ level }} {{ enabled }}\nquit"

    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        check("登录", login.status_code == 200)
        h = {"Authorization": "Bearer " + login.json()["data"]["token"]}

        created = c.post("/api/templates", headers=h, json={
            "name": "自定义变量字段测试", "category": "config", "vendor": "huawei", "role": "all",
            "schema": custom_schema, "body": body, "description": "字段自定义闭环",
        })
        check("创建自定义字段模板", created.status_code == 200 and created.json().get("code") == 0, created.text[:200])
        tid = created.json().get("data", {}).get("id")

        listed = c.get("/api/templates?category=config", headers=h).json()["data"]
        tpl = next((t for t in listed if t["id"] == tid), None)
        check("自定义字段持久化", bool(tpl) and set(tpl["schema"]["properties"]) == {"site_id", "level", "enabled", "name"})
        check("显示名与枚举持久化", bool(tpl) and tpl["schema"]["properties"]["level"]["title"] == "等级"
              and tpl["schema"]["properties"]["level"]["enum"] == ["A", "B"])

        preview = lambda variables: c.post(f"/api/templates/{tid}/preview", headers=h, json={"variables": variables})

        missing = preview({"level": "A", "name": "SWCORE"})
        check("必填字段校验", not missing.json()["data"]["ok"]
              and any("site_id" in e for e in missing.json()["data"]["errors"]), str(missing.json()["data"]["errors"]))

        bad_enum = preview({"site_id": "20", "level": "C", "name": "SWCORE"})
        check("枚举选项校验", not bad_enum.json()["data"]["ok"]
              and any("等级" in e for e in bad_enum.json()["data"]["errors"]), str(bad_enum.json()["data"]["errors"]))

        bad_pattern = preview({"site_id": "20", "level": "A", "name": "bad-name"})
        check("正则格式校验", not bad_pattern.json()["data"]["ok"]
              and any("设备名" in e for e in bad_pattern.json()["data"]["errors"]), str(bad_pattern.json()["data"]["errors"]))

        good = preview({"site_id": "20", "level": "A", "enabled": "true", "name": "SWCORE"})
        data = good.json()["data"]
        check("合法自定义变量可渲染", data["ok"] and any("vlan batch 20" in x for x in data["commands"]), str(data))

        # 字段改名 / 改类型 / 改默认值：更新后版本递增并立即生效
        renamed = dict(custom_schema)
        renamed["required"] = ["site_id", "priority"]
        renamed["properties"] = {
            "site_id": {"type": "integer", "title": "站点编号", "minimum": 1},
            "priority": {"type": "string", "title": "优先级", "enum": ["高", "低"]},
            "enabled": {"type": "boolean", "title": "是否启用", "default": False},
        }
        upd = c.put(f"/api/templates/{tid}", headers=h, json={
            "name": "自定义变量字段测试", "category": "config", "vendor": "huawei", "role": "all",
            "schema": renamed, "body": "system-view\nvlan batch {{ site_id }}\npriority is {{ priority }}\nquit",
        })
        check("更新自定义字段", upd.status_code == 200 and upd.json()["data"]["version"] == 2, upd.text[:200])

        after = c.get("/api/templates?category=config", headers=h).json()["data"]
        tpl2 = next(t for t in after if t["id"] == tid)
        check("字段改名生效", set(tpl2["schema"]["properties"]) == {"site_id", "priority", "enabled"}
              and tpl2["version"] == 2)

        renamed_ok = preview({"site_id": "30", "priority": "高"})
        check("改名后预览生效", renamed_ok.json()["data"]["ok"]
              and any("高" in x for x in renamed_ok.json()["data"]["commands"]), str(renamed_ok.json()["data"]))

        # 直接测引擎的数值范围 / 布尔字符串兼容
        range_errors = validate_schema(
            {"properties": {"n": {"type": "number", "minimum": 1, "maximum": 10}}}, {"n": "99"}
        )
        check("数字范围校验", any("不能大于" in e for e in range_errors), str(range_errors))
        bool_errors = validate_schema({"properties": {"flag": {"type": "boolean"}}}, {"flag": "false"})
        check("布尔字符串兼容", bool_errors == [], str(bool_errors))

        # 内置模板不被破坏
        builtins = c.get("/api/templates?category=snmp", headers=h).json()["data"]
        check("内置 SNMP 模板仍在", len(builtins) >= 2)

    print(f"\n通过 {len(failures) == 0}，失败 {len(failures)} 项")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
