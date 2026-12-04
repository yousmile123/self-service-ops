"""备份中心四步流程回归测试：选设备 -> 选内容 -> 执行 -> 查看/导出。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_backup_wizard.py

使用临时数据库，不触碰开发/生产环境的 data/ops.db。
"""
from __future__ import annotations

import io
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_backup_wizard.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "true"
# 测试必须固定驱动模式，不能继承开发者本机 .env（可能是 ssh 连真实设备）
os.environ["DRIVER_MODE"] = "mock"

from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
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
        check("登录", login.status_code == 200)

        # 第一步：设备清单
        devices = c.get("/api/assets?size=200", headers=h).json()["data"]["items"]
        check("设备清单可用", len(devices) >= 2, f"{len(devices)} 台")
        target = [d for d in devices if d.get("credential_id")][:2] or devices[:2]

        # 第二步：备份内容项
        items = c.get("/api/backup/items", headers=h).json()["data"]
        check("内容项清单", len(items) >= 6, f"{len(items)} 项")
        keys = {i["key"] for i in items}
        check("含运行配置/版本/接口", {"running", "version", "interface"}.issubset(keys))
        check("默认项标记", any(i["default"] and i["key"] == "running" for i in items))
        check("内容项带命令", all(i["cmds"] for i in items))

        # 第三步：按内容提交
        r = c.post("/api/backup/backup", headers=h, json={
            "device_ids": [d["id"] for d in target],
            "item_ids": ["running", "version", "interface"],
            "concurrency": 5,
        })
        check("提交备份作业", r.status_code == 202, r.text[:160])
        job_id = r.json()["data"]["job_id"]

        # 无设备拒绝
        bad = c.post("/api/backup/backup", headers=h, json={"device_ids": [], "item_ids": ["running"]})
        check("空设备被拒绝", bad.status_code == 400)

        # 轮询作业完成
        detail = None
        for _ in range(60):
            detail = c.get(f"/api/backup/jobs/{job_id}", headers=h).json()["data"]
            if detail["status"] not in ("pending", "running"):
                break
            time.sleep(0.15)
        check("作业已结束", detail["status"] in ("success", "partial", "failed"), detail["status"])
        check("作业内容项正确", detail["items"] == ["running", "version", "interface"], str(detail["items"]))
        check("作业内容项名称", "运行配置" in detail["item_names"], str(detail["item_names"]))
        check("进度为100%", detail["progress"] == 100, str(detail["progress"]))
        check("逐台结果齐全", len(detail["devices"]) == len(target))

        # 第四步：快照分节与查看
        snaps = c.get(f"/api/backup/snapshots?job_id={job_id}", headers=h).json()["data"]["items"]
        check("快照已生成", len(snaps) >= 1, f"{len(snaps)} 份")
        snap = snaps[0]
        check("快照带设备名", bool(snap.get("device_name")), str(snap.get("device_name")))
        check("快照列出内容项", len(snap["content_items"]) == 3, str(snap["content_items"]))
        full = c.get(f"/api/backup/snapshots/{snap['id']}", headers=h).json()["data"]
        check("全文含三个分节", all(x in full["content"] for x in ("运行配置", "版本信息", "接口摘要")))
        check("全文含采集命令", "display version" in full["content"])

        # 单快照下载
        dl = c.get(f"/api/backup/snapshots/{snap['id']}/export", headers=h)
        check("单快照下载", dl.status_code == 200 and len(dl.content) > 0, str(len(dl.content)))
        check("下载文件名", "attachment" in dl.headers.get("content-disposition", ""))

        # 批次 Excel 导出
        exp = c.get(f"/api/backup/export?job_id={job_id}", headers=h)
        check("批次导出", exp.status_code == 200 and len(exp.content) > 0, str(len(exp.content)))
        wb = load_workbook(io.BytesIO(exp.content))
        check("Excel 三个工作表", wb.sheetnames == ["备份汇总", "快照明细", "失败清单"], str(wb.sheetnames))
        ws = wb["备份汇总"]
        meta = {row[0].value: row[1].value for row in ws.iter_rows(min_row=2) if row[0].value}
        check("汇总含作业状态", meta.get("作业状态") in ("success", "partial", "failed"), str(meta.get("作业状态")))
        check("汇总含备份内容", "运行配置" in str(meta.get("备份内容", "")), str(meta.get("备份内容")))
        detail_ws = wb["快照明细"]
        check("明细有数据行", detail_ws.max_row >= 2, f"{detail_ws.max_row} 行")

        # 快照对比
        other = next((s for s in snaps if s["id"] != snap["id"]), None)
        if other:
            cmp = c.get(f"/api/backup/snapshots/{snap['id']}/compare?with_id={other['id']}", headers=h)
            check("快照对比", cmp.status_code == 200)
        else:
            check("快照对比", True, "仅一份快照，跳过")

        # 历史批次入口
        jobs = c.get("/api/backup/jobs", headers=h).json()["data"]["items"]
        check("历史批次可查", any(j["id"] == job_id for j in jobs))
        check("批次显示内容项", "运行配置" in str(next(j for j in jobs if j["id"] == job_id)["items"]))

        # 兼容：旧作业（无 item_ids / variables）默认采集运行配置
        old = c.post("/api/backup/backup", headers=h, json={
            "device_ids": [target[0]["id"]],
        })
        check("不传内容项仍可提交", old.status_code == 202, old.text[:120])
        old_id = old.json()["data"]["job_id"]
        for _ in range(60):
            od = c.get(f"/api/backup/jobs/{old_id}", headers=h).json()["data"]
            if od["status"] not in ("pending", "running"):
                break
            time.sleep(0.15)
        check("旧作业默认运行配置", od["items"] == ["running"], str(od["items"]))

    print("\n=== 失败项 ===", failures if failures else "无")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
