"""批量下发回归测试：建作业 -> 预演 -> 确认 -> 执行 -> 明细/日志。

重点验证此前"下发不成功"的根因：
1. 模板自带 system-view / quit / save，引擎不再重复包装；
2. run_many 逐条检查命令结果，失败必须可见；
3. Mock 驱动的 ntp / snmp 命令能被正确解析，不再误报 "Unrecognized command"；
4. 设备名采集后同步为真实 sysname。

运行（项目根目录）：
    .venv/Scripts/python.exe tests/test_deploy_wizard.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DB = Path(tempfile.gettempdir()) / "ops_deploy_wizard.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(TMP_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DB.as_posix()}"
os.environ["SEED_DEMO"] = "true"
os.environ["DRIVER_MODE"] = "mock"

from fastapi.testclient import TestClient  # noqa: E402

from app.common.db import SessionLocal  # noqa: E402
from app.drivers.mock import MockDriver  # noqa: E402
from app.engine.worker import _normalize_commands, _is_save_cmd  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.asset.models import Device  # noqa: E402

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"{'OK  ' if condition else 'FAIL'} {label}" + (f"  {detail}" if detail else ""))
    if not condition:
        failures.append(f"{label}: {detail}")


def test_command_normalize() -> None:
    """模板自带 system-view/quit/save 时不再重复包装。"""
    cmds = ["system-view", "sysname SW-1", "vlan batch 10", "quit", "save"]
    out = _normalize_commands(cmds)
    check("命令规范化不重复 system-view", out.count("system-view") == 1, str(out))
    check("命令规范化保留 quit/save", "quit" in out and _is_save_cmd("save"))
    check("保存命令识别", _is_save_cmd("save force") and not _is_save_cmd("display"))


def test_mock_commands() -> None:
    """Mock 驱动应正确解析 ntp / snmp / 裸 snmp-agent，不再误报错误。"""
    import asyncio

    async def run() -> list:
        drv = MockDriver(vendor="huawei")
        await drv.connect("192.0.2.1", "admin", "admin")
        results = []
        for cmd in ["ntp-service unicast-server 10.1.1.1",
                    "snmp-agent", "snmp-agent community read public"]:
            results.append(await drv.run(cmd))
        await drv.close()
        return results

    rs = asyncio.run(run())
    check("Mock NTP 命令解析", rs[0].ok, rs[0].error)
    check("Mock 裸 snmp-agent 解析", rs[1].ok, rs[1].error)
    check("Mock SNMP community 解析", rs[2].ok, rs[2].error)


def main() -> int:
    test_command_normalize()
    test_mock_commands()

    with TestClient(app) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@123456"})
        h = {"Authorization": "Bearer " + login.json()["data"]["token"]}
        check("登录", login.status_code == 200)

        # 找一台已纳管设备（种子数据）
        assets = c.get("/api/assets?size=200", headers=h).json()["data"]["items"]
        managed = [a for a in assets if a.get("managed") and a.get("credential_id")]
        check("存在已纳管设备", len(managed) > 0, f"共 {len(managed)} 台")
        if not managed:
            return 1
        dev = managed[0]

        # 采集接口：Mock 按管理 IP 派生唯一 sysname，验证名称同步真实生效
        re = c.post(f"/api/assets/{dev['id']}/rediscover", headers=h)
        check("采集接口调用", re.status_code == 200, re.text[:200])
        info = re.json().get("data", {})
        check("采集返回真实设备名", bool(info.get("hostname")), str(info))
        tail = dev["mgmt_ip"].split(".")[-1].lstrip("0") or "1"
        check("设备名按真实回显同步", info.get("hostname") == f"SW-{tail.zfill(2)}",
              f"{info.get('hostname')} vs SW-{tail.zfill(2)}")
        time.sleep(0.3)

        # 创建下发作业：用基础网络配置模板，变量填全
        tpls = c.get("/api/templates?size=200", headers=h).json()["data"]
        if isinstance(tpls, dict):
            tpls = tpls.get("items", [])
        tpl = next((t for t in tpls if "基础网络配置" in t["name"]), None)
        check("找到下发模板", tpl is not None)
        if not tpl:
            return 1

        created = c.post("/api/jobs", headers=h, json={
            "type": "deploy", "template_id": tpl["id"],
            "device_ids": [dev["id"]], "variables": {
                "hostname": "SW-CORE-01", "vlan_id": 10,
                "ntp_server": "10.1.1.1", "snmp_community": "public",
            }, "concurrency": 1, "danger_enabled": True, "mode": "full",
        })
        check("作业创建", created.status_code == 202, created.text[:200])
        job_id = created.json()["data"]["job_id"]

        dry = c.post(f"/api/jobs/{job_id}/dryrun", headers=h)
        check("预演", dry.status_code == 200, dry.text[:200])
        token = dry.json()["data"]["token"]

        conf = c.post(f"/api/jobs/{job_id}/confirm", headers=h, json={"token": token})
        check("确认", conf.status_code == 200, conf.text[:200])
        exe = c.post(f"/api/jobs/{job_id}/execute", headers=h)
        check("执行提交", exe.status_code == 202, exe.text[:200])

        # 等待执行完成
        deadline = time.time() + 20
        detail = None
        while time.time() < deadline:
            detail = c.get(f"/api/jobs/{job_id}", headers=h).json()["data"]
            if detail["status"] in ("success", "failed", "partial", "aborted"):
                break
            time.sleep(0.3)

        check("作业执行完成", detail is not None and detail["status"] != "running",
              detail["status"] if detail else "no detail")
        check("作业成功", detail and detail["status"] == "success",
              f"status={detail['status'] if detail else '?'}")
        if detail:
            for it in detail["items"]:
                check(f"设备 {it['device_name']} 子项成功", it["status"] == "success",
                      it.get("error", ""))
                logs = c.get(f"/api/jobs/items/{it['id']}/logs", headers=h).json()["data"]
                err_logs = [lg for lg in logs if "Error:" in lg.get("content", "")]
                check("交互日志无设备报错", len(err_logs) == 0,
                      "; ".join(lg["content"][:80] for lg in err_logs[:3]))

        # 进度回放时间轴
        tl = c.get(f"/api/jobs/{job_id}/timeline", headers=h)
        check("回放时间轴接口", tl.status_code == 200, tl.text[:200])
        timeline = tl.json().get("data", [])
        check("回放含设备", len(timeline) == 1, str(len(timeline)))
        if timeline:
            check("回放含交互日志", len(timeline[0]["logs"]) > 0,
                  f"{len(timeline[0]['logs'])} 条")
            check("回放含配置命令", len(timeline[0]["commands"]) > 0,
                  f"{len(timeline[0]['commands'])} 条")

        # 删除执行记录（含级联清理）
        dres = c.delete(f"/api/jobs/{job_id}", headers=h)
        check("删除作业记录", dres.status_code == 200, dres.text[:200])
        check("删除后作业不存在",
              c.get(f"/api/jobs/{job_id}", headers=h).status_code != 200)
        jobs_after = c.get("/api/jobs", headers=h).json()["data"]["items"]
        check("列表已清理", all(j["id"] != job_id for j in jobs_after))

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
