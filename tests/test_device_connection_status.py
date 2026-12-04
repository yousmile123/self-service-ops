"""设备连接状态闭环回归测试：

1. 采集成功 -> online，清空失败原因，记录检测时间
2. 采集失败 -> error/offline，写入具体失败原因
3. test-connection 接口只测连接、不改名
4. 华为 VRP 真实回显（display version 不含 sysname）能解析出设备名
5. 列表/详情接口返回 last_check_at / last_error

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_device_connection_status.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_device_conn_status.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "false"
os.environ["DRIVER_MODE"] = "mock"

from app.common.db import init_db  # noqa: E402
from app.modules.asset.discovery import (  # noqa: E402
    parse_version_output, collect_device, test_connection,
    STATUS_OK, STATUS_ERROR, STATUS_OFFLINE,
)
from app.modules.asset.models import Device  # noqa: E402
from app.modules.cred.models import Credential  # noqa: E402
from app.common.crypto import encrypt  # noqa: E402
from app.config import settings  # noqa: E402
from app.common.db import db_session  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

init_db()

from app.main import app  # noqa: E402

failures: list[str] = []


def check(name: str, fn):
    try:
        fn()
        print(f"[PASS] {name}")
    except Exception as exc:
        failures.append(f"{name}: {exc}")
        print(f"[FAIL] {name}: {exc}")


def _seed_device(ip: str = "10.0.0.201", name: str = "乱填的名字") -> int:
    with db_session() as db:
        cred = Credential(
            name=f"cred-{ip}", username="admin",
            password_enc=encrypt("Admin@123456", settings.MASTER_KEY),
            enable_enc="", ssh_port=22, protocol_priority="cli",
        )
        db.add(cred)
        db.flush()
        d = Device(
            name=name, mgmt_ip=ip, vendor="huawei", role="access",
            managed=True, online="unknown", credential_id=cred.id,
        )
        db.add(d)
        db.flush()
        return d.id


def _get_state(device_id: int) -> dict:
    with db_session() as db:
        d = db.query(Device).filter(Device.id == device_id).first()
        return {
            "online": d.online,
            "last_error": d.last_error,
            "last_check_at": d.last_check_at,
            "name": d.name,
        }


def test_huawei_vrp_real_output():
    """真实华为 VRP：display version 不含 sysname，型号在 uptime 行。"""
    real = ("Huawei Versatile Routing Platform Software\n"
            "VRP (R) software, Version 5.170 (S5720 V500R005C00SPC200)\n"
            "Copyright (C) 2000-2015 Huawei Technologies Co., Ltd.\n\n"
            "S5720 uptime is 0 week, 0 day, 1 hour, 23 minutes")
    r = parse_version_output(real, "huawei")
    assert r["hostname"] == "", r  # version 回显本来就没有设备名
    assert r["version"] == "5.170", r
    assert r["model"] == "S5720", r

    # 从配置里单独过滤出的 sysname 行
    cfg = "sysname CORE-SW-01\ninterface Vlanif1\n#"
    r2 = parse_version_output(cfg, "huawei")
    assert r2["hostname"] == "CORE-SW-01", r2
    assert r2["model"] == "", r2  # 不能把 sysname 当型号


def test_mock_collect_success_writes_status():
    did = _seed_device("10.0.0.201", "随便乱填")
    result = collect_device(did)
    assert result.get("ok") is True, result
    assert result.get("status") == STATUS_OK, result
    assert result.get("simulated") is True, result   # 模拟采集要明确标记
    state = _get_state(did)
    assert state["online"] == STATUS_OK, state
    assert state["last_error"] == "", state
    assert state["last_check_at"] is not None, state
    # 模拟驱动的名字是平台编的，不允许覆盖台账（否则用户以为采到了真实 sysname）
    assert state["name"] == "随便乱填", state


def test_failed_collect_writes_error():
    """无凭证设备采集失败，状态必须落到 error 且带原因。"""
    with db_session() as db:
        d = Device(name="无凭证", mgmt_ip="10.0.0.202", vendor="huawei",
                   managed=False, online="unknown")
        db.add(d)
        db.flush()
        did = d.id
    result = collect_device(did)
    assert result.get("ok") is False, result
    assert result.get("status") == STATUS_ERROR, result
    state = _get_state(did)
    assert state["online"] == STATUS_ERROR, state
    assert "凭证" in state["last_error"], state
    assert state["last_check_at"] is not None, state


def test_test_connection_does_not_rename():
    did = _seed_device("10.0.0.203", "保持原名")
    result = test_connection(did)
    assert result.get("ok") is True, result
    assert result.get("status") == STATUS_OK, result
    assert "output" in result, result
    state = _get_state(did)
    assert state["name"] == "保持原名", state  # 测试连接不改名
    assert state["online"] == STATUS_OK, state


def test_api_returns_status_fields():
    did = _seed_device("10.0.0.204", "接口测试")
    collect_device(did)
    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin@123456"}).json()["data"]["token"]
        h = {"Authorization": f"Bearer {token}"}
        listed = client.get("/api/assets?keyword=10.0.0.204", headers=h).json()["data"]
        assert listed["items"], listed
        item = listed["items"][0]
        assert item["online"] == STATUS_OK, item
        assert "last_check_at" in item and item["last_check_at"], item
        assert "last_error" in item, item

        detail = client.get(f"/api/assets/{did}", headers=h).json()["data"]
        assert detail["online"] == STATUS_OK, detail
        assert detail["last_check_at"], detail

        # 测试连接接口
        r = client.post(f"/api/assets/{did}/test-connection", headers=h).json()
        assert r["data"]["ok"] is True, r

        stats = client.get("/api/assets/stats", headers=h).json()["data"]
        assert stats["online"] >= 1, stats
        assert "error" in stats and "offline" in stats and "unknown" in stats, stats


check("华为 VRP 真实回显解析", test_huawei_vrp_real_output)
check("采集成功写回 online/时间/清空错误", test_mock_collect_success_writes_status)
check("采集失败写回 error 与失败原因", test_failed_collect_writes_error)
check("测试连接只测连接不改设备名", test_test_connection_does_not_rename)
check("列表/详情/测试接口返回状态字段", test_api_returns_status_fields)

if failures:
    print("\n失败：\n" + "\n".join(failures))
    sys.exit(1)
print("\n全部通过")
