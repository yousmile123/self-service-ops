"""资源台账字段与首页态势接口回归测试：

1. 新增设备可写入资产编号 / 维保到期（远程运维替代机房机柜字段）
2. 列表返回 asset_no / warranty_until / backup_at，且支持 status 状态筛选
3. 状态筛选 problem = 连接失败 + 采集异常，不含未检测
4. /api/dashboard/summary 一次返回设备态势、风险待办、作业、巡检、备份
5. 备份过的设备在首页不计入「未备份」

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_asset_dashboard.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_asset_dashboard.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "false"
os.environ["DRIVER_MODE"] = "mock"

from app.common.db import init_db, db_session  # noqa: E402
from app.modules.asset.models import Device  # noqa: E402
from app.modules.deploy.models import Snapshot  # noqa: E402

init_db()

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

failures: list[str] = []


def check(name: str, fn):
    try:
        fn()
        print(f"[PASS] {name}")
    except Exception as exc:
        failures.append(f"{name}: {exc}")
        print(f"[FAIL] {name}: {exc}")


def _seed(ip: str, name: str, online: str = "unknown") -> int:
    with db_session() as db:
        d = Device(name=name, mgmt_ip=ip, vendor="h3c", role="access", online=online)
        db.add(d)
        db.flush()
        return d.id


def main():
    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin@123456"}).json()["data"]["token"]
        h = {"Authorization": f"Bearer {token}"}
        ids = {}

        def create_with_asset_fields():
            r = client.post("/api/assets", headers=h, json={
                "name": "SW-ASSET-01", "mgmt_ip": "10.10.10.1", "vendor": "h3c",
                "asset_no": "ZC-2024-0001", "warranty_until": "2027-06-30",
                "biz_system": "办公网", "owner": "张三",
            })
            assert r.json()["code"] == 0, r.text
            ids["a"] = r.json()["data"]["id"]
            row = client.get("/api/assets?keyword=10.10.10.1", headers=h).json()["data"]["items"][0]
            assert row["asset_no"] == "ZC-2024-0001", row
            assert row["warranty_until"] == "2027-06-30", row
            assert row["biz_system"] == "办公网", row
            assert row["backup_at"] == "", row  # 还没备份

        check("新增设备写入资产编号/维保到期", create_with_asset_fields)

        def status_filter():
            _seed("10.10.10.2", "故障1", online="offline")
            _seed("10.10.10.3", "故障2", online="error")
            _seed("10.10.10.4", "新设备", online="unknown")
            off = client.get("/api/assets?status=offline", headers=h).json()["data"]
            assert [x["name"] for x in off["items"]] == ["故障1"], off
            prob = client.get("/api/assets?status=problem", headers=h).json()["data"]
            names = sorted(x["name"] for x in prob["items"])
            assert names == ["故障1", "故障2"], names  # 未检测不进来
            unk = client.get("/api/assets?status=unknown", headers=h).json()["data"]
            # 新增设备与「新设备」都还没检测过，属于同一状态
            assert sorted(x["name"] for x in unk["items"]) == ["SW-ASSET-01", "新设备"], unk

        check("状态筛选（含 problem 组合）", status_filter)

        def dashboard_shape():
            data = client.get("/api/dashboard/summary", headers=h).json()["data"]
            dev = data["devices"]
            assert dev["total"] == 4, dev
            assert dev["problem"] == 2, dev
            assert dev["unknown"] == 2, dev  # 新增设备默认未检测
            assert "backup_rate" in dev and "never_backed" in dev, dev
            assert len(data["risks"]["unreachable"]) == 2, data["risks"]
            assert data["risks"]["unmanaged_total"] == 4, data["risks"]  # 都没填 SSH 账号，全未纳管
            assert "recent" in data["jobs"], data["jobs"]
            assert "last" in data["backup"], data["backup"]
            assert data["vendor_dist"] and data["role_dist"], data

        check("首页 summary 结构完整", dashboard_shape)

        def backup_coverage():
            with db_session() as db:
                db.add(Snapshot(device_id=ids["a"], content="sysname SW-ASSET-01\n", reason="manual"))
            data = client.get("/api/dashboard/summary", headers=h).json()["data"]
            assert data["devices"]["backed_up"] == 1, data["devices"]
            assert data["devices"]["never_backed"] == 3, data["devices"]
            assert data["devices"]["backup_rate"] == 25.0, data["devices"]
            row = client.get("/api/assets?keyword=10.10.10.1", headers=h).json()["data"]["items"][0]
            assert row["backup_at"], row
            assert row["backup_size"] > 0, row

        check("备份覆盖与列表备份列联动", backup_coverage)

    print()
    if failures:
        print(f"失败 {len(failures)} 项")
        for f in failures:
            print(" -", f)
        sys.exit(1)
    print("全部通过")


if __name__ == "__main__":
    main()
