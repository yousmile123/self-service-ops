"""拓扑模块回归测试：LLDP 解析、去重、自环过滤、图谱与坐标 API。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_topo_lldp.py

使用临时数据库，不触碰开发/生产环境的 data/ops.db。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_topo_lldp.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "true"
os.environ["DRIVER_MODE"] = "mock"

from app.modules.topo.core import parse_lldp  # noqa: E402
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


def test_parse():
    huawei = """Local Intf      Neighbor Dev          Neighbor Intf       Exptime(s)
GE0/0/1         SW-CORE-01            GE0/0/24            105
GE0/0/2         SW-ACC-02             GE0/0/1             98"""
    rows = parse_lldp(huawei)
    assert len(rows) == 2
    assert rows[0] == {"local_port": "GE0/0/1", "peer_name": "SW-CORE-01", "peer_port": "GE0/0/24"}

    h3c = """Chassis ID           System Name     Interface        Port ID
00e0-fc12-3456       SW-CORE-01      GE1/0/1          GE1/0/24"""
    assert parse_lldp(h3c) == [{"local_port": "GE1/0/1", "peer_name": "SW-CORE-01", "peer_port": "GE1/0/24"}]

    mock = """Interface    Neighbor        Port
GE0/0/1     SW-CORE-01      GE0/0/24
GE0/0/2     SW-ACC-02       GE0/0/1
GE0/0/1     SW-CORE-01      GE0/0/24"""
    assert len(parse_lldp(mock)) == 2, "重复行应去重"
    assert parse_lldp("") == []
    assert parse_lldp("Error: Unrecognized command") == []


def test_api():
    # 用 with 触发 lifespan：建表 + 种子数据
    with TestClient(app) as client:
        _run_api(client)


def _run_api(client):
    token = client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"}).json()["data"]["token"]
    h = {"Authorization": f"Bearer {token}"}

    # SEED_DEMO 种子里已有 4 台设备且带凭证，直接采集。
    # 采集接口已改为后台执行（202 + submitted/running），因为几十台设备
    # 同步采集会让浏览器等好几分钟甚至 504。这里改成提交后轮询图谱。
    r = client.post("/api/topo/collect", headers=h, json={"device_ids": []})
    assert r.status_code in (200, 202), r.text
    data = r.json()["data"]
    assert data["submitted"] >= 1, data

    deadline = time.time() + 40
    g = client.get("/api/topo/graph", headers=h).json()["data"]
    while time.time() < deadline:
        g = client.get("/api/topo/graph", headers=h).json()["data"]
        if g["stats"]["links"] >= 1:
            break
        time.sleep(0.4)
    assert g["stats"]["devices"] >= 4, g["stats"]
    assert g["stats"]["links"] >= 1, g["stats"]
    # 自环应被过滤、链路应去重
    for l in g["links"]:
        if l["source"] == "lldp":
            assert l["local_device_id"] != l["peer_device_id"], l
    keys = [(l["local_device_id"], l["local_port"], l["peer_name"], l["peer_port"]) for l in g["links"]]
    assert len(keys) == len(set(keys)), "链路不应重复"

    r = client.put("/api/topo/positions", headers=h, json={
        "items": [{"device_id": 1, "x": 800, "y": 150}]})
    assert r.json()["data"]["saved"] == 1
    g = client.get("/api/topo/graph", headers=h).json()["data"]
    node = next(n for n in g["nodes"] if n["id"] == 1)
    assert node["x"] == 800 and node["y"] == 150

    # 手工链路选了对端设备但不填名称：后端应自动补全，图谱应显示台账名称
    r = client.post("/api/topo/links", headers=h, json={
        "local_device_id": 1, "local_port": "GE0/0/3", "peer_device_id": 2,
        "peer_port": "GE0/0/1", "status": "up"})
    assert r.status_code == 200, r.text
    g = client.get("/api/topo/graph", headers=h).json()["data"]
    assert g["stats"]["manual_links"] == 1
    manual = next(l for l in g["links"] if l["source"] == "manual")
    peer2 = next(n for n in g["nodes"] if n["id"] == 2)
    assert manual["peer_name"] == peer2["name"], "应自动补全对端设备名称"

    r = client.post("/api/topo/positions/reset", headers=h)
    assert r.status_code == 200
    g = client.get("/api/topo/graph", headers=h).json()["data"]
    node = next(n for n in g["nodes"] if n["id"] == 1)
    assert node["x"] is None, "重置后应恢复自动布局"


check("LLDP 三种格式解析与去重", test_parse)
check("拓扑 API 采集/图谱/坐标/手工链路", test_api)

if failures:
    print("\n失败：\n" + "\n".join(failures))
    sys.exit(1)
print("\n全部通过")
