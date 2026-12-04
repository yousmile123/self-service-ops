"""模板删除回归测试：内置模板可删、演示模板保护、种子不复活、历史引用可读。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_template_delete.py

使用临时数据库，不触碰开发/生产环境的 data/ops.db。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_template_delete.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "false"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.common.db import SessionLocal  # noqa: E402
from app.modules.template.builtins import DEMO_TEMPLATE_NAMES, seed_builtin_templates  # noqa: E402
from app.modules.template.core import get_template  # noqa: E402

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"{'OK  ' if condition else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not condition:
        failures.append(f"{label}: {detail}")


def main() -> int:
    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        h = {"Authorization": "Bearer " + login.json()["data"]["token"]}

        rows = c.get("/api/templates", headers=h).json()["data"]
        check("内置模板已种入", len(rows) >= 8, f"{len(rows)} 个")
        check("返回 protected 标记", all("protected" in t for t in rows))
        check("模板无重复", len({t["name"] for t in rows}) == len(rows))
        protected_names = {t["name"] for t in rows if t["protected"]}
        check("仅两个演示模板受保护", protected_names == DEMO_TEMPLATE_NAMES, str(protected_names))

        demo = next(t for t in rows if t["protected"])
        normal = next(t for t in rows if t["builtin"] and not t["protected"] and t["category"] == "config")

        # 演示模板拒绝删除
        r = c.delete(f"/api/templates/{demo['id']}", headers=h)
        check("演示模板删除被拒绝", r.status_code == 400, r.text[:120])
        check("演示模板仍在列表", demo["id"] in {
            t["id"] for t in c.get("/api/templates", headers=h).json()["data"]
        })

        # 内置模板可删除，分组计数同步
        cats_before = {x["key"]: x["count"] for x in c.get("/api/templates/categories", headers=h).json()["data"]}
        r = c.delete(f"/api/templates/{normal['id']}", headers=h)
        check("内置模板删除成功", r.status_code == 200, r.text[:120])
        left = c.get("/api/templates", headers=h).json()["data"]
        check("删除后列表不再显示", normal["id"] not in {t["id"] for t in left})
        cats_after = {x["key"]: x["count"] for x in c.get("/api/templates/categories", headers=h).json()["data"]}
        check("分组计数同步减少", cats_after[normal["category"]] == cats_before[normal["category"]] - 1,
              f"{cats_before[normal['category']]} -> {cats_after[normal['category']]}")

        # 重新启动种子：删掉的模板不能复活
        db = SessionLocal()
        added = seed_builtin_templates(db)
        db.close()
        check("种子不重复新增加", added == 0, f"added={added}")
        left_again = c.get("/api/templates", headers=h).json()["data"]
        check("删除的内置模板未复活", normal["id"] not in {t["id"] for t in left_again})
        check("演示模板仍保留", demo["id"] in {t["id"] for t in left_again})

        # 软删除数据行仍在，历史作业/脚本可按 ID 读到
        db = SessionLocal()
        archived = get_template(db, normal["id"])
        check("历史引用仍可读模板", archived is not None and archived.name == normal["name"])
        check("模板标记为不可用", archived is not None and archived.active is False)
        db.close()

        # 自定义模板同样可删
        created = c.post("/api/templates", headers=h, json={
            "name": "临时自定义模板", "category": "config", "body": "system-view\nquit",
        })
        check("新建自定义模板", created.status_code == 200, created.text[:120])
        tid = created.json()["data"]["id"]
        check("删除自定义模板", c.delete(f"/api/templates/{tid}", headers=h).status_code == 200)
        check("自定义模板已隐藏", tid not in {
            t["id"] for t in c.get("/api/templates", headers=h).json()["data"]
        })

    print("\n=== 失败项 ===", failures if failures else "无")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
