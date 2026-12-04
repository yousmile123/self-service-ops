"""采集记录（数据留存 / 查看 / 下载）回归测试：

1. 采集成功后生成一条记录，含原始回显与解析结果
2. 采集失败同样留痕，记录失败原因
3. 记录列表 / 详情 / 下载 txt / 导出 CSV 四个接口可用
4. 备份快照清洗：去掉重复命令回显与分页噪音，保留分节标题
5. 时间写本地时间（不再比本地早 8 小时）

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_discovery_records.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_discovery_records.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "false"
os.environ["DRIVER_MODE"] = "mock"

from app.common.crypto import encrypt  # noqa: E402
from app.common.db import db_session, init_db  # noqa: E402
from app.config import settings  # noqa: E402
from app.modules.asset.discovery import collect_device, test_connection  # noqa: E402
from app.modules.asset.models import Device, DiscoveryRecord  # noqa: E402
from app.modules.backup.core import clean_snapshot  # noqa: E402
from app.modules.cred.models import Credential  # noqa: E402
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


def _seed_device(ip: str = "10.0.0.211", name: str = "乱填的名字") -> int:
    with db_session() as db:
        cred = Credential(
            name=f"cred-{ip}", username="admin",
            password_enc=encrypt("Admin@123456", settings.MASTER_KEY),
            enable_enc="", ssh_port=22, protocol_priority="cli",
        )
        db.add(cred)
        db.flush()
        d = Device(name=name, mgmt_ip=ip, vendor="huawei", role="access",
                   managed=True, online="unknown", credential_id=cred.id)
        db.add(d)
        db.flush()
        return d.id


def _records(device_id: int) -> list[DiscoveryRecord]:
    with db_session() as db:
        return (db.query(DiscoveryRecord)
                .filter(DiscoveryRecord.device_id == device_id)
                .order_by(DiscoveryRecord.id.desc()).all())


def test_success_creates_record():
    did = _seed_device("10.0.0.211", "随便乱填")
    result = collect_device(did, trigger="manual", operator="tester")
    assert result.get("ok") is True, result
    recs = _records(did)
    assert len(recs) == 1, len(recs)
    r = recs[0]
    assert r.status == "online", r.status
    assert r.trigger == "manual", r.trigger
    assert r.operator == "tester", r.operator
    assert r.parsed.get("hostname") == "SW-211", r.parsed  # 解析结果留痕
    assert "display version" in (r.raw_output or ""), r.raw_output[:200]
    assert len(r.raw_output) > 50, len(r.raw_output)


def test_failure_creates_record():
    with db_session() as db:  # 无凭证 -> 失败
        d = Device(name="无凭证", mgmt_ip="10.0.0.212", vendor="huawei", managed=False)
        db.add(d)
        db.flush()
        did = d.id
    collect_device(did)
    recs = _records(did)
    assert len(recs) == 1, len(recs)
    assert recs[0].status == "error", recs[0].status
    assert "凭证" in (recs[0].error or ""), recs[0].error


def test_test_connection_creates_record():
    did = _seed_device("10.0.0.213", "测试连接留痕")
    test_connection(did)
    recs = _records(did)
    assert any(r.trigger == "test" for r in recs), [r.trigger for r in recs]


def test_api_list_detail_export():
    did = _seed_device("10.0.0.214", "接口验证")
    collect_device(did, trigger="manual", operator="tester")
    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin@123456"}).json()["data"]["token"]
        h = {"Authorization": f"Bearer {token}"}

        listed = client.get("/api/assets/discoveries?size=50", headers=h).json()["data"]
        assert listed["total"] >= 1, listed
        row = [x for x in listed["items"] if x["device_id"] == did][0]
        assert row["status"] == "online", row
        assert row["raw_size"] > 0, row

        detail = client.get(f"/api/assets/discoveries/{row['id']}", headers=h).json()["data"]
        assert "display version" in detail["raw_output"], detail["raw_output"][:120]
        assert detail["parsed"]["model"], detail["parsed"]

        txt = client.get(f"/api/assets/discoveries/{row['id']}/export", headers=h)
        assert txt.status_code == 200, txt.status_code
        assert "attachment" in txt.headers.get("content-disposition", ""), txt.headers
        body = txt.content.decode("utf-8")
        assert "# 设备采集记录" in body and "display version" in body, body[:200]

        csv_resp = client.get("/api/assets/discoveries/export", headers=h)
        assert csv_resp.status_code == 200, csv_resp.status_code
        csv_body = csv_resp.content.decode("utf-8-sig")
        assert "采集时间" in csv_body and "设备名(采集)" in csv_body, csv_body[:200]


def test_clean_snapshot():
    raw = ("===== 运行配置 =====\n"
           "$ display current-configuration\n"
           "display current-configuration\n"
           "---- More ----\n"
           "#\n\n\n\n sysname H3C\n")
    out = clean_snapshot(raw)
    assert "===== 运行配置 =====" in out, out
    assert "$ display current-configuration" in out, out
    # 设备重复回显那行应被去掉：命令只出现一次
    assert out.count("display current-configuration") == 1, out
    assert "More" not in out, out
    assert "\n\n\n" not in out, out


def test_timestamps_are_local():
    did = _seed_device("10.0.0.215", "时间验证")
    collect_device(did)
    rec = _records(did)[0]
    assert rec.created_at is not None
    # created_at 与当前本地时间相差不应超过 5 分钟（防 UTC 偏移 8 小时）
    diff = abs(datetime.now() - rec.created_at)
    assert diff < timedelta(minutes=5), f"记录时间 {rec.created_at} 与本地 {datetime.now()} 相差 {diff}"


check("采集成功生成记录（原始回显+解析）", test_success_creates_record)
check("采集失败同样留痕", test_failure_creates_record)
check("连接测试留痕", test_test_connection_creates_record)
check("列表/详情/下载/导出接口", test_api_list_detail_export)
check("备份快照清洗", test_clean_snapshot)
check("时间写入本地时间", test_timestamps_are_local)

if failures:
    print("\n失败：\n" + "\n".join(failures))
    sys.exit(1)
print("\n全部通过")
