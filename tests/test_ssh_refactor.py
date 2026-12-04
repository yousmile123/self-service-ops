"""SSH 登录链路重构验证：内联凭证落库、Excel 凭证列、试连接口。

独立运行：.venv/Scripts/python.exe tests/test_ssh_refactor.py
使用临时数据库，不污染本地 ops.db。
"""
from __future__ import annotations

import io
import os
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
TMP_DB = Path(tempfile.gettempdir()) / "ops_ssh_refactor_test.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ.setdefault("SEED_DEMO", "false")

sys.path.insert(0, str(BASE))

from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from app.main import app  # noqa: E402
from app.common.db import db_session  # noqa: E402
from app.common.crypto import decrypt  # noqa: E402
from app.models import Device, Credential  # noqa: E402
from app.modules.template.excel import build_device_import_template, DEVICE_COLUMNS  # noqa: E402
from app.drivers.base import CmdResult  # noqa: E402

passed = 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global passed
    if cond:
        passed += 1
        print(f"  OK  {label}")
    else:
        raise AssertionError(f"FAILED {label} {detail}")


def main() -> None:
    global passed
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        check("管理员登录", login.status_code == 200 and login.json()["code"] == 0, login.text[:200])
        token = login.json()["data"]["token"]
        H = {"Authorization": f"Bearer {token}"}

        # 1) Excel 模板含登录字段
        check("模板列定义含登录账号/密码/端口", {"ssh_username", "ssh_password", "ssh_port"} <= {c[1] for c in DEVICE_COLUMNS})
        check("模板不含自动采集字段", not ({"model", "version", "serial"} & {c[1] for c in DEVICE_COLUMNS}))
        xlsx = client.get("/api/templates/download/device-import", headers=H)
        check("Excel 模板下载 200", xlsx.status_code == 200, str(xlsx.status_code))
        wb = load_workbook(io.BytesIO(xlsx.content))
        headers = [c.value for c in wb["设备导入"][1]]
        check("Excel 表头含登录账号", "登录账号" in headers and "登录密码" in headers, str(headers))

        # 2) 带登录信息的一行可被解析
        ws = wb["设备导入"]
        # 新模板 7 列：设备名/管理IP/登录账号/登录密码/SSH端口/厂商/角色
        values = ["EXCEL-SW-01", "10.99.0.31", "exceladmin", "Excel@123", "22", "huawei", "核心"]
        for col, value in enumerate(values, start=1):
            ws.cell(row=3, column=col, value=value)
        buf = io.BytesIO()
        wb.save(buf)
        parsed = client.post("/api/templates/parse/device-import",
                             files={"file": ("devices.xlsx", buf.getvalue(),
                                             "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                             headers=H)
        check("Excel 解析接口 200", parsed.status_code == 200, parsed.text[:200])
        data = parsed.json()["data"]
        check("解析出 1 行有效设备", data["valid"] == 1, str(data["errors"]))
        row = data["rows"][0]
        check("解析保留登录账号/密码", row.get("ssh_username") == "exceladmin" and row.get("ssh_password") == "Excel@123", str(row))
        check("中文角色转 code", row.get("role") == "core", str(row))

        # 3) 单台新增：内联凭证加密落库 + managed 自动置位
        created = client.post("/api/assets", headers=H, json={
            "name": "INLINE-SW-01", "mgmt_ip": "10.99.0.11", "vendor": "huawei",
            "ssh_username": "admin", "ssh_password": "Pass@123", "ssh_port": 2222,
            "enable_password": "Enable@123", "credential_name": "inline-test-cred",
        })
        check("新增设备（内联凭证）200", created.status_code == 200, created.text[:200])
        with db_session() as db:
            dev = db.query(Device).filter(Device.mgmt_ip == "10.99.0.11").first()
            check("设备已落库", bool(dev))
            check("managed 自动置位", dev.managed is True)
            check("凭证已关联", bool(dev.credential_id))
            cred = db.query(Credential).filter(Credential.id == dev.credential_id).first()
            check("登录账号落库", cred.username == "admin" and cred.ssh_port == 2222)
            check("密码密文存储", "Pass@123" not in cred.password_enc and decrypt(cred.password_enc, __import__("app.config", fromlist=["settings"]).settings.MASTER_KEY) == "Pass@123")
            check("特权密码密文存储", bool(cred.enable_enc) and decrypt(cred.enable_enc, __import__("app.config", fromlist=["settings"]).settings.MASTER_KEY) == "Enable@123")
            dev_id = dev.id
        detail = client.get(f"/api/assets/{dev_id}", headers=H)
        check("设备详情返回登录账号", detail.json()["data"].get("credential_username") == "admin", detail.text[:200])

        # 4) 批量导入自动生成凭证
        imported_rows = [dict(row, name="IMPORT-SW-02", mgmt_ip="10.99.0.32")]
        imported = client.post("/api/assets/import", headers=H, json={"rows": imported_rows})
        check("批量导入 200", imported.status_code == 200, imported.text[:200])
        check("导入成功 1 台", imported.json()["data"]["imported"] == 1, imported.text[:200])
        with db_session() as db:
            dev2 = db.query(Device).filter(Device.mgmt_ip == "10.99.0.32").first()
            c2 = db.query(Credential).filter(Credential.id == dev2.credential_id).first()
            check("导入设备自动纳管", dev2.managed is True and c2.username == "exceladmin")
            check("导入密码已加密", "Excel@123" not in c2.password_enc)

        # 5) 试连接口：参数透传 + 结果结构（用假驱动避免真连）
        from unittest.mock import patch
        from app.modules import cred as cred_pkg

        class FakeDriver:
            last: "FakeDriver | None" = None

            def __init__(self, vendor: str = "huawei"):
                self.vendor = vendor
                self.last_error = ""
                FakeDriver.last = self

            async def connect(self, host, username, password, port=22, **kw):
                self.args = (host, username, password, port, kw)
                return True

            async def run(self, cmd, timeout=None):
                return CmdResult(cmd, "Huawei Versatile Routing Platform Software", True, "", 0.1)

            async def close(self):
                pass

        with patch.object(cred_pkg.api, "CliSshDriver", FakeDriver):
            result = client.post("/api/credentials/test", headers=H, json={
                "host": "10.99.0.11", "credential_id": cred.id, "vendor": "huawei",
            })
            check("试连接口 200", result.status_code == 200, result.text[:200])
            res = result.json()["data"]
            check("试连成功并回显", res.get("ok") is True and "Versatile" in res.get("output", ""), str(res))
            args = FakeDriver.last.args
            check("试连使用凭证账号与端口", args[1] == "admin" and args[3] == 2222, str(args))
            check("试连传入超时与提权密码", args[4].get("enable_password") == "Enable@123", str(args[4]))

        # 6) 未绑定凭证的设备不得被误判为纳管
        created2 = client.post("/api/assets", headers=H, json={"name": "NO-CRED", "mgmt_ip": "10.99.0.99"})
        check("无凭证设备可创建", created2.status_code == 200, created2.text[:200])
        with db_session() as db:
            d3 = db.query(Device).filter(Device.mgmt_ip == "10.99.0.99").first()
            check("无凭证设备未纳管", d3.managed is False)

    print(f"\n全部通过：{passed} 项")


if __name__ == "__main__":
    main()
