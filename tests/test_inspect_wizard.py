"""巡检中心四步流程回归测试：选设备 -> 选脚本 -> 执行 -> 导出。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_inspect_wizard.py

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

TMP_DB = Path(tempfile.gettempdir()) / "ops_inspect_wizard.db"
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

        # 第一步数据：设备清单
        devices = c.get("/api/assets?size=200", headers=h).json()["data"]["items"]
        check("设备清单可用", len(devices) >= 2, f"{len(devices)} 台")
        device_ids = [devices[0]["id"], devices[1]["id"]]

        # 第二步数据：巡检脚本（带命令数与判定说明）
        scripts = c.get("/api/inspect/items", headers=h).json()["data"]
        check("脚本清单可用", len(scripts) >= 3, f"{len(scripts)} 项")
        check("脚本带命令数", all("cmd_count" in s for s in scripts))
        check("脚本带判定说明", all("judge_desc" in s for s in scripts))
        item_ids = [scripts[0]["id"], scripts[1]["id"]]

        # 校验：不选脚本不能提交
        bad = c.post("/api/inspect/runs", headers=h, json={"device_ids": device_ids})
        check("空脚本被拒绝", bad.status_code == 400 and "脚本" in bad.json()["message"])

        # 第三步：只选设备 + 脚本，不经模板提交
        submitted = c.post("/api/inspect/runs", headers=h, json={
            "device_ids": device_ids, "item_ids": item_ids, "concurrency": 5,
        })
        check("按脚本提交巡检", submitted.status_code == 202, submitted.text[:120])
        run_id = submitted.json()["data"]["run_id"]

        detail: dict = {}
        for _ in range(100):
            time.sleep(0.2)
            detail = c.get(f"/api/inspect/runs/{run_id}", headers=h).json()["data"]
            if detail["status"] not in ("pending", "running"):
                break
        check("巡检执行完成", detail.get("status") in ("success", "partial"), f"status={detail.get('status')}")
        check("详情含设备清单", len(detail.get("devices", [])) == 2)
        check("详情含脚本清单", len(detail.get("items", [])) == 2)
        check("详情含操作人", detail.get("operator") == "admin")
        check("结果数量正确", len(detail.get("results", [])) == 4,
              f"{len(detail.get('results', []))} 条（2 设备 × 2 脚本）")
        check("结果含原始回显", any(r.get("raw") for r in detail.get("results", [])))
        check("结果含采集时间", all(r.get("created_at") for r in detail.get("results", [])))

        # 第四步：导出巡检数据（文件名带批次号与时间戳）
        exported = c.get(f"/api/inspect/runs/{run_id}/export", headers=h)
        disp = exported.headers.get("content-disposition", "")
        check("Excel 导出响应", exported.status_code == 200
              and f"inspect-run{run_id}-" in disp and ".xlsx" in disp, disp)
        zipped = c.get(f"/api/inspect/runs/{run_id}/export-zip", headers=h)
        zdisp = zipped.headers.get("content-disposition", "")
        check("ZIP 导出响应", zipped.status_code == 200 and f"inspect-run{run_id}-" in zdisp
              and ".zip" in zdisp, zdisp)
        wb = load_workbook(io.BytesIO(exported.content))
        check("Excel 三个工作表", wb.sheetnames == ["巡检汇总", "巡检明细", "异常清单"], str(wb.sheetnames))
        check("汇总含批次信息", any(str(row[0]) == "巡检批次" for row in wb["巡检汇总"].iter_rows(values_only=True)))
        check("明细行数正确", wb["巡检明细"].max_row == 5, f"{wb['巡检明细'].max_row} 行（含表头）")
        states = {row[4] for row in wb["巡检明细"].iter_rows(min_row=2, values_only=True)}
        check("状态已中文化", states <= {"正常", "关注", "异常", "不可达"}, str(states))

        # HTML 报告兼容
        report = c.post(f"/api/inspect/runs/{run_id}/report", headers=h)
        check("HTML 报告生成", report.status_code == 200 and Path(report.json()["data"]["path"]).exists())

        # 兼容旧方式：仅传模板 ID
        tpls = c.get("/api/inspect/templates", headers=h).json()["data"]
        old = c.post("/api/inspect/runs", headers=h, json={
            "tpl_id": tpls[0]["id"], "device_ids": [device_ids[0]],
        })
        check("模板方式兼容", old.status_code == 202, old.text[:120])

    print("\n=== 失败项 ===", failures if failures else "无")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
