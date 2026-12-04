"""配置下发列表范围回归：巡检/备份作业不再混进「配置下发」。

需求背景：作业中心的定位就是批量下发配置，巡检进度归巡检中心、备份进度归备份中心，
不应在同一张列表里混排。列表接口支持 `?type=deploy,rollback` 多类型过滤。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_job_scope.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_job_scope.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "true"
os.environ["DRIVER_MODE"] = "mock"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"{'OK  ' if cond else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not cond:
        failures.append(f"{label}: {detail}")


def job_ids(c: TestClient, h: dict, query: str) -> set[int]:
    items = c.get(f"/api/jobs?{query}&size=200", headers=h).json()["data"]["items"]
    return {j["id"] for j in items}


def main() -> int:
    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        h = {"Authorization": "Bearer " + login.json()["data"]["token"]}
        check("登录", login.status_code == 200, login.text[:120])

        devices = c.get("/api/assets?size=200", headers=h).json()["data"]["items"]
        check("设备清单可用", bool(devices), f"{len(devices)} 台")
        device_ids = [d["id"] for d in devices[:1]]

        # ---- 造三类作业：备份 / 巡检 / 下发 ----
        rb = c.post("/api/backup/backup", headers=h, json={
            "device_ids": device_ids, "item_ids": ["running"], "concurrency": 2,
        })
        check("创建备份作业", rb.status_code == 202, rb.text[:120])
        backup_job = rb.json()["data"]["job_id"]

        items = c.get("/api/inspect/items", headers=h).json()["data"]
        ri = c.post("/api/inspect/runs", headers=h, json={
            "device_ids": device_ids, "item_ids": [items[0]["id"]], "concurrency": 2,
        })
        check("创建巡检批次", ri.status_code in (200, 202), ri.text[:120])
        inspect_job = ri.json()["data"]["job_id"]

        tpls = c.get("/api/templates", headers=h).json()["data"]
        tpl_id = (tpls[0]["id"] if tpls else 0)
        rd = c.post("/api/jobs", headers=h, json={
            "type": "deploy", "template_id": tpl_id, "device_ids": device_ids,
            "variables": {}, "concurrency": 2, "mode": "full",
        })
        deploy_created = rd.status_code == 202
        deploy_job = rd.json()["data"]["job_id"] if deploy_created else None
        check("创建下发作业", deploy_created, rd.text[:120])

        # ---- 过滤断言 ----
        scope = job_ids(c, h, "type=deploy,rollback")
        check("下发列表不含备份作业", backup_job not in scope, f"备份 #{backup_job}")
        check("下发列表不含巡检作业", inspect_job not in scope, f"巡检 #{inspect_job}")
        if deploy_job:
            check("下发列表包含下发作业", deploy_job in scope, f"下发 #{deploy_job}")

        only_inspect = job_ids(c, h, "type=inspect")
        check("单类型过滤只看巡检", only_inspect == {inspect_job}, str(sorted(only_inspect)))

        only_backup = job_ids(c, h, "type=backup")
        check("单类型过滤只看备份", only_backup == {backup_job}, str(sorted(only_backup)))

        # 未传 type 时保持兼容：仍能拿到全部类型的作业
        all_ids = job_ids(c, h, "status=")
        check("不传 type 仍返回全部作业",
              {backup_job, inspect_job}.issubset(all_ids), str(sorted(all_ids)))

    print("\n" + "=" * 50)
    if failures:
        print(f"FAIL 共 {len(failures)} 项：")
        for f in failures:
            print("  -", f)
        return 1
    print("PASS 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
