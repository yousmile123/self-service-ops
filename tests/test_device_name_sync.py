"""设备名同步回归测试：乱填/导入的占位名，采集后同步为设备真实 sysname。

历史坑：平台曾在 DRIVER_MODE=mock 下把"按 IP 编的模拟名"写进台账，
用户看到"采集成功但设备名对不上"。本测试锁住两条线：
  1) 真实回显解析必须准确（H3C/华为/序列号/提示符兜底）；
  2) 模拟驱动绝不能改台账名称。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_device_name_sync.py

使用临时数据库，不触碰开发/生产环境的 data/ops.db。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_device_name_sync.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "false"
os.environ["DRIVER_MODE"] = "mock"

from app.modules.asset.discovery import (  # noqa: E402
    detect_vendor, is_default_name, name_from_prompt, parse_version_output,
)
from app.config import settings  # noqa: E402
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


# ---------------- 真实设备回显（从 H3C Comware 7 与华为 VRP 实录剪裁） ----------------

H3C_VERSION = """display version

H3C Comware Software, Version 7.1.070, Alpha 7170

Copyright (c) 2004-2022 New H3C Technologies Co., Ltd. All rights reserved.

H3C S6850 uptime is 0 weeks, 0 days, 3 hours, 37 minutes

Last reboot reason: User reboot

Boot image: flash:/s6850-cmw710-boot-t7064p15.bin
Boot image version: 7.1.070, Alpha 7170
Slot 1:
S6850 with 2 Processors
BOARD TYPE: S6850
Release Version: H3C S6850
Patch Version: None
"""

H3C_SYSNAME = """display current-configuration | include sysname

 sysname sw1

"""

H3C_MANUINFO = """display device manuinfo

 Slot 1 CPU 0:
DEVICE_ID:Slot ID:1
DEVICE_NAME:Simware
DEVICE_SERIAL_NUMBER:DPPMWWB76
MAC_ADDRESS:18-3a-4c-a7-01-04
MANUFACTURING_DATE:2014-7-16
VENDOR_NAME:H3C
"""

HUAWEI_VERSION = """display version
Huawei Versatile Routing Platform Software
VRP (R) software, Version 5.170 (S5720 V500R005C00SPC200)
Copyright (C) 2000-2020 HUAWEI Technologies Co., Ltd.
HUAWEI S5720-36C-EI Routing Switch uptime is 12 weeks, 3 days
"""

HUAWEI_ESN = """display esn
Chassis number           : 2102353216P0K5000123
"""


def test_parse_real_h3c():
    r = parse_version_output(H3C_VERSION, "h3c")
    assert r["model"] == "S6850", r          # 真实型号，不能是 S5720 之类旧值
    assert r["version"] == "7.1.070", r
    r2 = parse_version_output(H3C_SYSNAME, "h3c")
    assert r2["hostname"] == "sw1", r2        # 回显行首有空格
    r3 = parse_version_output(H3C_MANUINFO, "h3c")
    assert r3["serial"] == "DPPMWWB76", r3


def test_parse_real_huawei():
    r = parse_version_output(HUAWEI_VERSION, "huawei")
    assert r["model"] == "S5720", r
    assert r["version"] == "5.170", r
    r2 = parse_version_output(HUAWEI_ESN, "huawei")
    assert r2["serial"] == "2102353216P0K5000123", r2


def test_detect_vendor_corrects_mislabel():
    # 台账把 H3C 填成华为时，采集必须以回显为准纠正，否则命令集/解析全错
    assert detect_vendor(H3C_VERSION, "huawei") == "h3c"
    assert detect_vendor(HUAWEI_VERSION, "h3c") == "huawei"
    assert detect_vendor("garbage output", "h3c") == "h3c"   # 识别不出时保留原值


def test_name_from_prompt():
    assert name_from_prompt("<sw1>") == "sw1"
    assert name_from_prompt("[sw1]") == "sw1"
    # 配置视图带接口后缀，不能当成设备名
    assert name_from_prompt("[sw1-GigabitEthernet1/0/1]") == ""
    assert name_from_prompt("") == ""


def test_mock_collect_does_not_rename():
    """模拟驱动采集：状态可以更新，但名称/型号绝不能被编造的模拟值覆盖。"""
    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin@123456"}).json()["data"]["token"]
        h = {"Authorization": f"Bearer {token}"}

        r = client.post("/api/assets", headers=h, json={
            "name": "业务自填名-核心交换", "mgmt_ip": "10.0.0.21", "vendor": "h3c",
            "role": "core", "credential_name": "测试凭证",
            "ssh_username": "admin", "ssh_password": "Admin@123456",
        })
        assert r.status_code == 200, r.text
        did = r.json()["data"]["id"]

        r = client.post(f"/api/assets/{did}/rediscover", headers=h)
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data.get("simulated") is True, data        # 明确标记是模拟采集

        got = client.get(f"/api/assets/{did}", headers=h).json()["data"]
        assert got["name"] == "业务自填名-核心交换", got    # 名称没有被 SW-21 覆盖
        assert got["name_source"] == "manual", got


def test_collected_writeback_renames():
    """真实采集写回：改名 + 标记来源 + 纠正填错的厂商。"""
    from app.common.db import db_session
    from app.modules.asset.discovery import _write_status
    from app.modules.asset.models import Device

    with TestClient(app) as client:  # 触发建表
        token = client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin@123456"}).json()["data"]["token"]
        h = {"Authorization": f"Bearer {token}"}
        did = client.post("/api/assets", headers=h, json={
            "name": "乱填的名字", "mgmt_ip": "10.0.0.22", "vendor": "huawei",
        }).json()["data"]["id"]

    _write_status(did, "online", "", {"hostname": "core-sw-01", "model": "S6850",
                                      "version": "7.1.070", "serial": "DPPMWWB76"},
                  vendor="h3c")
    with db_session() as db:
        d = db.query(Device).filter(Device.id == did).first()
        assert d.name == "core-sw-01", d.name
        assert d.name_source == "collected", d.name_source
        assert d.vendor == "h3c", d.vendor      # 台账原填 huawei，被回显纠正
        assert d.model == "S6850" and d.serial == "DPPMWWB76", (d.model, d.serial)


def test_default_name_not_used():
    """出厂默认名没有辨识度：不能拿它覆盖台账，否则多台设备会全部同名。"""
    assert is_default_name("H3C") is True
    assert is_default_name("Huawei") is True
    assert is_default_name("switch01") is True
    assert is_default_name("router_2") is True
    assert is_default_name("") is True
    assert is_default_name("sw1") is False
    assert is_default_name("core-sw-01") is False


def test_batch_rediscover_endpoint():
    """批量采集：一次提交所有已纳管设备，不应逐台点。"""
    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin@123456"}).json()["data"]["token"]
        h = {"Authorization": f"Bearer {token}"}
        # 自建一台已纳管设备，避免依赖其它用例的执行顺序
        created = client.post("/api/assets", headers=h, json={
            "name": "批量设备", "mgmt_ip": "10.0.0.31", "vendor": "h3c",
            "credential_name": "批量凭证", "ssh_username": "admin", "ssh_password": "Admin@123456",
        })
        assert created.status_code == 200, created.text
        r = client.post("/api/assets/rediscover", headers=h, json={"device_ids": []})
        assert r.status_code == 200, r.text
        assert r.json()["data"]["submitted"] >= 1, r.text


check("批量采集接口可用", test_batch_rediscover_endpoint)
check("出厂默认名不覆盖台账", test_default_name_not_used)
check("H3C 真实回显：型号/版本/设备名/序列号", test_parse_real_h3c)
check("华为真实回显：型号/版本/ESN", test_parse_real_huawei)
check("厂商填错时按回显纠正", test_detect_vendor_corrects_mislabel)
check("提示符兜底设备名（排除接口视图）", test_name_from_prompt)
check("模拟驱动采集不改台账名称", test_mock_collect_does_not_rename)
check("真实采集写回：改名 + 来源标记 + 厂商纠正", test_collected_writeback_renames)

if failures:
    print("\n失败：\n" + "\n".join(failures))
    sys.exit(1)
print("\n全部通过")
