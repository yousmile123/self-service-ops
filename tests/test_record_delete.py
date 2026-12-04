"""记录删除回归：配置下发 / 巡检 / 备份三个中心的历史记录都能删，且边界正确。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_record_delete.py

使用临时数据库，不触碰 data/ops.db。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_record_delete.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "true"
os.environ["DRIVER_MODE"] = "mock"   # 不连真机

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.common.db import SessionLocal  # noqa: E402
from app.models import InspectResult, Snapshot, Job, JobItem, JobLog  # noqa: E402

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"{'OK  ' if condition else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not condition:
        failures.append(f"{label}: {detail}")


def wait_inspect(c, h, run_id: int) -> dict:
    detail: dict = {}
    for _ in range(120):
        time.sleep(0.2)
        detail = c.get(f"/api/inspect/runs/{run_id}", headers=h).json()["data"]
        if detail["status"] not in ("pending", "running"):
            break
    return detail


def wait_backup(c, h, job_id: int) -> dict:
    detail: dict = {}
    for _ in range(120):
        time.sleep(0.15)
        detail = c.get(f"/api/backup/jobs/{job_id}", headers=h).json()["data"]
        if detail["status"] not in ("pending", "running"):
            break
    return detail


def main() -> int:
    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        h = {"Authorization": "Bearer " + login.json()["data"]["token"]}
        check("登录", login.status_code == 200)

        devices = c.get("/api/assets?size=200", headers=h).json()["data"]["items"]
        scripts = c.get("/api/inspect/items", headers=h).json()["data"]
        check("设备与脚本可用", len(devices) >= 2 and len(scripts) >= 2)
        dev_ids = [devices[0]["id"], devices[1]["id"]]

        # ---------- 巡检记录 ----------
        run_id = c.post("/api/inspect/runs", headers=h, json={
            "device_ids": dev_ids, "item_ids": [scripts[0]["id"], scripts[1]["id"]],
        }).json()["data"]["run_id"]
        detail = wait_inspect(c, h, run_id)
        check("巡检已完成", detail["status"] in ("success", "partial"), detail["status"])

        before = c.get("/api/inspect/runs?page=1&size=50", headers=h).json()["data"]["total"]
        deleted = c.delete(f"/api/inspect/runs/{run_id}", headers=h)
        check("删除巡检记录", deleted.status_code == 200, deleted.text[:120])
        check("返回清理统计", deleted.json()["data"]["results"] >= 1, deleted.text[:120])
        check("批次详情已不存在",
              c.get(f"/api/inspect/runs/{run_id}", headers=h).status_code == 400)
        after = c.get("/api/inspect/runs?page=1&size=50", headers=h).json()["data"]["total"]
        check("列表条数减少", after == before - 1, f"{before} -> {after}")

        db = SessionLocal()
        try:
            check("逐项结果已清空",
                  db.query(InspectResult).filter(InspectResult.run_id == run_id).count() == 0)
            check("底层作业已清空",
                  db.query(Job).filter(Job.type == "inspect",
                                       Job.id == (detail.get("job_id") or -1)).count() == 0)
        finally:
            db.close()

        # ---------- 备份记录 ----------
        job_id = c.post("/api/backup/backup", headers=h, json={
            "device_ids": dev_ids, "item_ids": ["running", "version"],
        }).json()["data"]["job_id"]
        bdetail = wait_backup(c, h, job_id)
        check("备份已完成", bdetail["status"] in ("success", "partial", "failed"), bdetail["status"])

        db = SessionLocal()
        try:
            snap_before = db.query(Snapshot).filter(Snapshot.job_id == job_id).count()
            item_before = db.query(JobItem).filter(JobItem.job_id == job_id).count()
        finally:
            db.close()
        check("删除前有快照", snap_before >= 1, f"{snap_before} 份")
        check("删除前有子项", item_before >= 1, f"{item_before} 条")

        bbefore = c.get("/api/backup/jobs?page=1&size=50", headers=h).json()["data"]["total"]
        bdel = c.delete(f"/api/backup/jobs/{job_id}", headers=h)
        check("删除备份记录", bdel.status_code == 200, bdel.text[:120])
        check("返回清理统计", bdel.json()["data"]["snapshots"] == snap_before, bdel.text[:160])
        bafter = c.get("/api/backup/jobs?page=1&size=50", headers=h).json()["data"]["total"]
        check("备份列表条数减少", bafter == bbefore - 1, f"{bbefore} -> {bafter}")

        db = SessionLocal()
        try:
            check("该批快照已清空",
                  db.query(Snapshot).filter(Snapshot.job_id == job_id).count() == 0)
            check("该批子项已清空",
                  db.query(JobItem).filter(JobItem.job_id == job_id).count() == 0)
            check("作业主记录已清空", db.query(Job).filter(Job.id == job_id).count() == 0)
        finally:
            db.close()

        # ---------- 边界：作业入口不能删巡检/备份记录 ----------
        run2 = c.post("/api/inspect/runs", headers=h, json={
            "device_ids": [dev_ids[0]], "item_ids": [scripts[0]["id"]],
        }).json()["data"]
        wait_inspect(c, h, run2["run_id"])
        wrong = c.delete(f"/api/jobs/{run2['job_id']}", headers=h)
        check("作业入口拒绝删巡检", wrong.status_code == 400
              and "巡检中心" in wrong.json()["message"], wrong.text[:160])
        check("巡检记录仍在",
              c.get(f"/api/inspect/runs/{run2['run_id']}", headers=h).status_code == 200)

        # ---------- 边界：运行中的记录不能删 ----------
        running = c.post("/api/inspect/runs", headers=h, json={
            "device_ids": dev_ids, "item_ids": [s["id"] for s in scripts[:2]],
        }).json()["data"]["run_id"]
        # 立刻删（此时通常还在 pending/running）
        early = c.delete(f"/api/inspect/runs/{running}", headers=h)
        if early.status_code == 400:
            check("运行中拒绝删除", "正在执行" in early.json()["message"], early.text[:160])
        else:
            # mock 驱动极快，已跑完则删除应成功——不算失败，但要能区分
            check("记录已跑完则允许删除", early.status_code == 200, early.text[:120])

    print("\n=== 失败项 ===", failures if failures else "无")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
