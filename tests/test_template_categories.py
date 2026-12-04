"""模板分组 CRUD 回归测试：新建、重命名、移动模板、删除转移。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_template_categories.py

使用临时数据库，不触碰开发/生产环境的 data/ops.db。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_template_categories.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "true"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"{'OK  ' if condition else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not condition:
        failures.append(f"{label}: {detail}")


def main() -> int:
    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        h = {"Authorization": "Bearer " + login.json()["data"]["token"]}

        cats = c.get("/api/templates/categories", headers=h).json()["data"]
        check("内置分组存在", len(cats) >= 4, str([x["key"] for x in cats]))
        check("分组含真实数量", all("count" in x for x in cats))
        config_key = next(x["key"] for x in cats if x["key"] == "config")

        # 新建分组（用户场景：增加"巡检模板"分组）
        created = c.post("/api/templates/categories", headers=h, json={
            "name": "巡检模板", "key": "inspect", "description": "巡检相关模板",
        })
        check("新建分组", created.status_code == 200, created.text[:120])
        cat_id = created.json()["data"]["id"]
        dup = c.post("/api/templates/categories", headers=h, json={"name": "巡检模板", "key": "inspect"})
        check("重复分组被拒绝", dup.status_code == 400)
        bad = c.post("/api/templates/categories", headers=h, json={"name": "非法", "key": "Bad Key"})
        check("非法标识被拒绝", bad.status_code == 400)
        auto = c.post("/api/templates/categories", headers=h, json={"name": "临时分组"})
        check("标识可自动生成", auto.status_code == 200 and auto.json()["data"]["key"].startswith("cat_"))

        # 重命名（内置分组也要能改名）
        builtin_id = next(x["id"] for x in cats if x["key"] == "config")
        renamed = c.put(f"/api/templates/categories/{builtin_id}", headers=h,
                        json={"name": "配置下发（改名测试）"})
        check("内置分组可重命名", renamed.status_code == 200, renamed.text[:120])
        cats2 = c.get("/api/templates/categories", headers=h).json()["data"]
        check("改名后 key 不变", any(x["key"] == config_key and x["name"] == "配置下发（改名测试）" for x in cats2))
        c.put(f"/api/templates/categories/{builtin_id}", headers=h, json={"name": "配置下发"})

        # 模板归入新分组
        tpl = c.post("/api/templates", headers=h, json={
            "name": "分组测试模板", "category": "inspect", "body": "display version",
        })
        check("模板可归入新分组", tpl.status_code == 200, tpl.text[:120])
        tpl_id = tpl.json()["data"]["id"]
        inspect_tpls = c.get("/api/templates?category=inspect", headers=h).json()["data"]
        check("按新分组筛选模板", len(inspect_tpls) == 1, f"{len(inspect_tpls)} 个")
        cats3 = c.get("/api/templates/categories", headers=h).json()["data"]
        check("分组计数更新", next(x["count"] for x in cats3 if x["key"] == "inspect") == 1)

        # 删除内置分组被拒绝
        blocked = c.delete(f"/api/templates/categories/{builtin_id}", headers=h)
        check("内置分组不可删除", blocked.status_code == 400)

        # 删除自定义分组并转移模板
        deleted = c.delete(f"/api/templates/categories/{cat_id}?move_to=config", headers=h)
        check("删除分组并转移模板", deleted.status_code == 200
              and deleted.json()["data"]["moved"] == 1, deleted.text[:160])
        moved = c.get("/api/templates?category=config", headers=h).json()["data"]
        check("模板已转移", any(t["id"] == tpl_id for t in moved))
        cats4 = c.get("/api/templates/categories", headers=h).json()["data"]
        check("分组已移除", not any(x["key"] == "inspect" for x in cats4))

    print("\n=== 失败项 ===", failures if failures else "无")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
